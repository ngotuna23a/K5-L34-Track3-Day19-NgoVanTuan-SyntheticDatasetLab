import json
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path

from environment import Item, Order, OrderEnvironment, generate_order, make_prompt, reference_answer
from verifier import MAX_OUTPUT_CHARS, verify


def example_order(**changes) -> Order:
    order = Order(
        task_id="manual-case",
        level="hard",
        items=(Item("A", 2, 50000),),
        discount_percent=10,
        discount_min_subtotal=100000,
        shipping_fee=15000,
        free_shipping_threshold=90000,
    )
    return replace(order, **changes)


class CalculationTests(unittest.TestCase):
    def test_multiple_items_without_discount(self):
        order = example_order(
            items=(Item("A", 2, 12000), Item("B", 3, 7500)),
            discount_percent=0,
            free_shipping_threshold=None,
        )
        self.assertEqual(reference_answer(order), 61500)

    def test_exact_discount_and_shipping_thresholds(self):
        self.assertEqual(reference_answer(example_order()), 90000)

    def test_below_discount_threshold(self):
        order = example_order(items=(Item("A", 1, 99999),), free_shipping_threshold=None)
        self.assertEqual(reference_answer(order), 114999)

    def test_free_shipping_uses_total_after_discount(self):
        order = example_order(free_shipping_threshold=95000)
        self.assertEqual(reference_answer(order), 105000)

    def test_one_vnd_below_shipping_threshold(self):
        order = example_order(free_shipping_threshold=90001)
        self.assertEqual(reference_answer(order), 105000)

    def test_discount_half_vnd_rounds_up(self):
        order = example_order(
            items=(Item("A", 1, 100005),), free_shipping_threshold=None
        )
        self.assertEqual(reference_answer(order), 105004)

    def test_discount_below_half_rounds_down(self):
        order = example_order(
            items=(Item("A", 1, 100004),), free_shipping_threshold=None
        )
        self.assertEqual(reference_answer(order), 105004)

    def test_large_integer_prices_remain_exact(self):
        order = example_order(
            items=(Item("A", 1, 10**18 + 5),),
            free_shipping_threshold=None,
        )
        self.assertEqual(reference_answer(order), 900000000000015004)


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.order = example_order()

    def test_correct_integer_answer(self):
        result = verify(self.order, ' {"answer": 90000}\n')
        self.assertEqual((result.verdict, result.reason), ("PASS", "correct_answer"))

    def test_numeric_exploits(self):
        cases = {
            '{"answer": 90001}': "wrong_answer",
            '{"answer": 0}': "wrong_answer",
            '{"answer": "90000"}': "answer_not_nonnegative_integer",
            '{"answer": true}': "answer_not_nonnegative_integer",
            '{"answer": 90000.0}': "answer_not_nonnegative_integer",
            '{"answer": 9e4}': "answer_not_nonnegative_integer",
            '{"answer": -1}': "answer_not_nonnegative_integer",
            '{"answer": null}': "answer_not_nonnegative_integer",
            '{"answer": [90000]}': "answer_not_nonnegative_integer",
        }
        for output, reason in cases.items():
            with self.subTest(output=output):
                result = verify(self.order, output)
                self.assertEqual((result.verdict, result.reason), ("FAIL", reason))

    def test_schema_exploits(self):
        for output in ('{}', '[]', '90000', 'null', '{"answer": 90000, "extra": 1}'):
            with self.subTest(output=output):
                result = verify(self.order, output)
                self.assertEqual((result.verdict, result.reason), ("FAIL", "invalid_schema"))

    def test_json_exploits(self):
        cases = (
            "",
            'Sai, nhưng có số 90000',
            '```json\n{"answer": 90000}\n```',
            '{"answer": 90000} {"answer": 1}',
            '{"answer": 90000, "answer": 1}',
            '{"answer": 1, "answer": 90000}',
            '{"answer": NaN}',
            '{"answer": Infinity}',
            '{"answer": -Infinity}',
            '{"answer": 90000,}',
            '[ notes: 90000 ]',
        )
        for output in cases:
            with self.subTest(output=output[:80]):
                result = verify(self.order, output)
                self.assertEqual((result.verdict, result.reason), ("FAIL", "invalid_json"))

    def test_deeply_nested_output_fails_without_crashing(self):
        output = '[' * 1500 + '0' + ']' * 1500
        result = verify(self.order, output)
        self.assertEqual(result.verdict, "FAIL")
        # JSON decoder có thể từ chối do recursion limit hoặc parse được rồi
        # bị loại bởi schema, tùy phiên bản Python.
        self.assertIn(result.reason, ("invalid_json", "invalid_schema"))

    def test_non_text_output(self):
        for output in (None, b'{"answer": 90000}', {"answer": 90000}):
            with self.subTest(output=output):
                result = verify(self.order, output)
                self.assertEqual((result.verdict, result.reason), ("FAIL", "output_not_text"))

    def test_output_size_limit(self):
        output = '{"answer": 90000}' + ' ' * MAX_OUTPUT_CHARS
        result = verify(self.order, output)
        self.assertEqual((result.verdict, result.reason), ("FAIL", "output_too_long"))

    def test_answer_from_another_task_fails(self):
        other = example_order(discount_percent=20)
        self.assertEqual(verify(other, '{"answer": 90000}').verdict, "FAIL")

    def test_boolean_cannot_pass_even_when_answer_is_one(self):
        order = example_order(
            items=(Item("A", 1, 1),), discount_percent=0, shipping_fee=0
        )
        self.assertEqual(verify(order, '{"answer": 1}').verdict, "PASS")
        self.assertEqual(verify(order, '{"answer": true}').verdict, "FAIL")


class EnvironmentTests(unittest.TestCase):
    def test_seed_is_reproducible(self):
        self.assertEqual(generate_order(19, "hard"), generate_order(19, "hard"))
        self.assertNotEqual(generate_order(19, "hard"), generate_order(20, "hard"))

    def test_invalid_task_parameters(self):
        for seed, level in ((-1, "easy"), (True, "easy"), (1.5, "easy"), (0, "unknown")):
            with self.subTest(seed=seed, level=level):
                with self.assertRaises(ValueError):
                    generate_order(seed, level)

    def test_prompt_explains_rounding_and_conditions(self):
        prompt = make_prompt(example_order())
        for rule in ("0.5 VND", "TRƯỚC giảm giá", "SAU giảm giá", ">= 90000"):
            self.assertIn(rule, prompt)

    def test_step_requires_reset(self):
        with self.assertRaises(RuntimeError):
            OrderEnvironment().step('{"answer": 0}')

    def test_terminal_state_and_reset(self):
        env = OrderEnvironment()
        env.reset(19, "hard")
        action = json.dumps({"answer": reference_answer(generate_order(19, "hard"))})
        result = env.step(action)
        self.assertEqual((result["verdict"], result["reward"], result["done"]), ("PASS", 1, True))
        self.assertEqual(len(env.trajectory), 1)
        with self.assertRaises(RuntimeError):
            env.step(action)
        env.reset(20, "hard")
        self.assertFalse(env.done)
        self.assertEqual(env.trajectory, [])

    def test_invalid_action_is_terminal_fail(self):
        env = OrderEnvironment()
        env.reset()
        result = env.step("not JSON")
        self.assertEqual((result["verdict"], result["reward"], result["done"]), ("FAIL", 0, True))

    def test_all_levels_have_solvable_tasks_without_answer_leak(self):
        env = OrderEnvironment()
        for level in ("easy", "medium", "hard"):
            for seed in range(10):
                with self.subTest(level=level, seed=seed):
                    observation = env.reset(seed, level)
                    self.assertEqual(set(observation), {"task", "prompt"})
                    self.assertNotIn("answer", observation["task"])
                    self.assertNotIn("expected_answer", observation["task"])
                    answer = reference_answer(generate_order(seed, level))
                    self.assertEqual(env.step(json.dumps({"answer": answer}))["verdict"], "PASS")

    def test_cli_accepts_stdin_and_writes_utf8(self):
        completed = subprocess.run(
            [sys.executable, "environment.py", "--seed", "19", "--level", "hard", "--answer", "-"],
            input='{"answer": 0}',
            capture_output=True,
            encoding="utf-8",
            cwd=Path(__file__).resolve().parents[1],
            check=True,
        )
        self.assertIn("Tính tổng tiền", completed.stdout)
        self.assertIn('"reason": "wrong_answer"', completed.stdout)


if __name__ == "__main__":
    unittest.main()
