"""Response API trong tests đều là fixture, chỉ ghi vào thư mục tạm."""

from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from environment import Item, Order, generate_order, reference_answer
from build_dataset import build_dataset
from evaluate import evaluate_run, extract_output
from generate import APIError, MODEL, load_api_key, load_run, prepare_run, read_jsonl, request_claude, run_requests, write_json
from verifier import verify


def fixture_response(output: str, **changes) -> dict:
    return {
        "id": "fixture-only-not-a-live-response",
        "type": "message", "role": "assistant", "model": MODEL,
        "content": [{"type": "text", "text": output}],
        "stop_reason": "end_turn", "usage": {"input_tokens": 100, "output_tokens": 10},
        **changes,
    }


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name) / "pilot"
        self.answer = json.dumps({"answer": reference_answer(generate_order(0, "hard"))})

    def run_fixture(self, client):
        with redirect_stdout(StringIO()):
            return run_requests(self.folder, "fixture-key-not-a-secret", interval=0, client=client)

    def test_end_to_end_filter_and_recount(self):
        prepare_run(self.folder, count=1, attempts=3)
        client = Mock(side_effect=[
            fixture_response(self.answer), fixture_response('{"answer": 0}'), fixture_response("not JSON")
        ])
        self.assertTrue(self.run_fixture(client))
        summary = evaluate_run(self.folder)
        self.assertEqual(summary["status"], "complete")
        self.assertEqual((summary["accepted"], summary["rejected"], summary["api_errors_current"]), (1, 2, 0))
        self.assertAlmostEqual(summary["pass_rate"], 1 / 3)
        self.assertEqual(summary["tasks_with_both_pass_and_fail"], 1)
        self.assertEqual(summary["usage"]["input_tokens"], 300)
        self.assertAlmostEqual(summary["cost_usd_from_logged_usage"], 0.00045)
        self.assertEqual(len(read_jsonl(self.folder / "accepted.jsonl")), 1)
        self.assertEqual(len(read_jsonl(self.folder / "rejected.jsonl")), 2)
        # Re-evaluation không dùng mạng và tạo lại cùng kết quả từ raw log.
        with patch("generate.urlopen", side_effect=AssertionError("No API calls allowed")):
            self.assertEqual(evaluate_run(self.folder), summary)
        raw_text = (self.folder / "raw.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("fixture-key-not-a-secret", raw_text)

    def test_api_error_is_separate_and_resume_only_retries_missing_response(self):
        prepare_run(self.folder, count=1, attempts=2)
        client = Mock(side_effect=[fixture_response(self.answer), APIError("http_429")])
        self.assertFalse(self.run_fixture(client))
        partial = evaluate_run(self.folder)
        self.assertEqual((partial["accepted"], partial["rejected"], partial["api_errors_current"]), (1, 0, 1))
        self.assertEqual(partial["pass_rate"], 1.0)
        self.assertEqual(partial["status"], "partial")
        resumed = Mock(return_value=fixture_response(self.answer))
        self.assertTrue(self.run_fixture(resumed))
        resumed.assert_called_once()
        summary = evaluate_run(self.folder)
        self.assertEqual((summary["completed_responses"], summary["accepted"]), (2, 2))
        self.assertEqual((summary["api_error_events_logged"], summary["api_errors_current"]), (1, 0))
        self.assertEqual(summary["request_events_logged"], 3)
        skipped = Mock(side_effect=AssertionError("Completed responses must not be requested again"))
        self.assertTrue(self.run_fixture(skipped))
        skipped.assert_not_called()

    def test_preparation_has_no_fake_model_outputs_or_answer_leak(self):
        prepare_run(self.folder)
        summary = evaluate_run(self.folder)
        self.assertEqual(summary["status"], "prepared")
        self.assertEqual((summary["planned_samples"], summary["not_attempted"]), (30, 30))
        self.assertEqual(summary["completed_responses"], 0)
        self.assertIsNone(summary["pass_rate"])
        self.assertFalse((self.folder / "raw.jsonl").exists())
        for task in read_jsonl(self.folder / "tasks.jsonl"):
            self.assertNotIn("answer", task["task"])
            self.assertNotIn("expected_answer", task)
        self.assertEqual(read_jsonl(self.folder / "accepted.jsonl"), [])

    def test_scaled_prices_make_a_reproducible_solvable_task(self):
        manifest = prepare_run(self.folder, count=1, attempts=3, start_seed=15,
                               level="easy", price_divisor=1000)
        _, tasks = load_run(self.folder)
        data = tasks[0]["task"]
        order = Order(**{**data, "items": tuple(Item(**item) for item in data["items"])})
        # Seed 15: 1*69 + 1*21 + 15 ship, tính độc lập từ input đã chia.
        self.assertEqual(verify(order, '{"answer": 105}').verdict, "PASS")
        self.assertEqual(verify(order, '{"answer": 106}').verdict, "FAIL")
        self.assertEqual(manifest["task_config"]["price_divisor"], 1000)
        self.assertEqual(len({task["task"]["task_id"] for task in tasks}), 1)
        self.assertNotEqual(order.task_id, generate_order(15, "easy").task_id)
        self.assertNotIn("answer", data)

    def test_invalid_price_divisor_creates_no_run(self):
        with self.assertRaisesRegex(ValueError, "price-divisor"):
            prepare_run(self.folder, price_divisor=0)
        self.assertFalse(self.folder.exists())

    def test_structured_output_request_only_constrains_format(self):
        manifest = prepare_run(self.folder, count=1, attempts=1, level="easy", json_output=True)
        config = manifest["request_config"]
        mock_response = BytesIO(json.dumps(fixture_response(self.answer)).encode("utf-8"))
        with patch("generate.urlopen", return_value=mock_response) as mocked:
            request_claude("fixture prompt", config, "fixture-key")
        body = json.loads(mocked.call_args.args[0].data)
        schema = body["output_config"]["format"]["schema"]
        self.assertEqual(schema["properties"], {"answer": {"type": "integer"}})
        self.assertEqual(schema["required"], ["answer"])
        self.assertFalse(schema["additionalProperties"])
        self.assertNotIn("expected_answer", body)

    def test_thinking_budget_leaves_room_for_final_json(self):
        manifest = prepare_run(self.folder, count=1, attempts=1, json_output=True, thinking=True)
        config = manifest["request_config"]
        self.assertEqual(config["thinking"]["type"], "enabled")
        self.assertGreaterEqual(config["thinking"]["budget_tokens"], 1024)
        self.assertGreater(config["max_tokens"], config["thinking"]["budget_tokens"])
        self.assertIn("output_config", config)

    def test_refuses_to_overwrite_existing_run(self):
        prepare_run(self.folder, count=1, attempts=1)
        original = (self.folder / "tasks.jsonl").read_bytes()
        with self.assertRaises(FileExistsError):
            prepare_run(self.folder)
        self.assertEqual((self.folder / "tasks.jsonl").read_bytes(), original)

    def test_changed_task_file_is_rejected_before_api_call(self):
        prepare_run(self.folder, count=1, attempts=1)
        with (self.folder / "tasks.jsonl").open("a", encoding="utf-8") as stream:
            stream.write("\n")
        client = Mock()
        with self.assertRaisesRegex(ValueError, "tasks.jsonl changed"):
            self.run_fixture(client)
        client.assert_not_called()

    def test_git_checkout_line_endings_preserve_fingerprint(self):
        prepare_run(self.folder, count=1, attempts=1)
        path = self.folder / "tasks.jsonl"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        manifest, tasks = load_run(self.folder)
        self.assertEqual(len(tasks), manifest["planned_samples"])

    def test_changed_source_fingerprint_is_rejected(self):
        manifest = prepare_run(self.folder, count=1, attempts=1)
        manifest["source_sha256"]["verifier.py"] = "changed"
        write_json(self.folder / "run.json", manifest)
        with self.assertRaisesRegex(ValueError, "verifier.py changed"):
            load_run(self.folder)

    def test_invalid_log_is_not_silently_discarded(self):
        prepare_run(self.folder, count=1, attempts=1)
        (self.folder / "raw.jsonl").write_text('{"record_id":', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid JSON"):
            evaluate_run(self.folder)

    def test_truncated_correct_json_is_rejected(self):
        prepare_run(self.folder, count=1, attempts=1)
        self.run_fixture(Mock(return_value=fixture_response(self.answer, stop_reason="max_tokens")))
        summary = evaluate_run(self.folder)
        self.assertEqual((summary["accepted"], summary["rejected"]), (0, 1))
        self.assertEqual(summary["reasons"], {"response_not_complete": 1})

    def test_model_metadata_mismatch_is_rejected(self):
        prepare_run(self.folder, count=1, attempts=1)
        self.run_fixture(Mock(return_value=fixture_response(self.answer, model="another-model")))
        with self.assertRaisesRegex(ValueError, "configured Claude model"):
            evaluate_run(self.folder)

    def test_missing_usage_does_not_become_zero_cost(self):
        prepare_run(self.folder, count=1, attempts=1)
        self.run_fixture(Mock(return_value=fixture_response(self.answer, usage={})))
        summary = evaluate_run(self.folder)
        self.assertIsNone(summary["cost_usd_from_logged_usage"])
        self.assertEqual(summary["responses_missing_usage"], 1)

    def test_missing_key_never_calls_api(self):
        prepare_run(self.folder, count=1, attempts=1)
        client = Mock()
        with self.assertRaisesRegex(ValueError, "Missing ANTHROPIC_API_KEY"):
            run_requests(self.folder, "", interval=0, client=client)
        client.assert_not_called()
        self.assertFalse((self.folder / "raw.jsonl").exists())

    def test_only_text_blocks_become_verifier_input(self):
        response = fixture_response(self.answer, content=[
            {"type": "thinking", "thinking": "fixture"},
            {"type": "text", "text": '{"answer":'},
            {"type": "text", "text": ' 90000}'},
        ])
        self.assertEqual(extract_output(response), '{"answer": 90000}')


class DatasetBuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.folders = [root / "first", root / "second"]
        self.output = root / "final"
        answer = json.dumps({"answer": reference_answer(generate_order(0, "hard"))})
        for folder, responses in zip(self.folders, (
                [fixture_response(answer), fixture_response('{"answer": 0}')],
                [fixture_response(answer)])):
            prepare_run(folder, count=1, attempts=len(responses))
            with redirect_stdout(StringIO()):
                run_requests(folder, "fixture-key", interval=0, client=Mock(side_effect=responses))

    def test_build_deduplicates_pass_prompts_and_preserves_source_output(self):
        before = [(folder / "raw.jsonl").read_bytes() for folder in self.folders]
        with patch("generate.urlopen", side_effect=AssertionError("No API calls allowed")):
            summary = build_dataset(self.folders, self.output)
        self.assertEqual((summary["completed_responses"], summary["accepted_responses"],
                          summary["rejected_responses"]), (3, 2, 1))
        accepted = read_jsonl(self.output / "accepted.jsonl")
        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(read_jsonl(self.output / "rejected.jsonl")), 1)
        source = read_jsonl(self.folders[0] / "accepted.jsonl")[0]
        self.assertEqual(accepted[0]["output"], source["output"])
        self.assertEqual(accepted[0]["source_run"], self.folders[0].as_posix())
        self.assertEqual(accepted[0]["generation_config"]["model"], MODEL)
        self.assertAlmostEqual(summary["cost_usd_from_logged_usage"], 0.00045)
        self.assertEqual(before, [(folder / "raw.jsonl").read_bytes() for folder in self.folders])

    def test_duplicate_source_runs_are_not_counted_twice(self):
        with self.assertRaisesRegex(ValueError, "distinct"):
            build_dataset([self.folders[0], self.folders[0]], self.output)

    def test_build_cannot_overwrite_source_run(self):
        with self.assertRaisesRegex(ValueError, "differ"):
            build_dataset(self.folders, self.folders[0])


class EnvKeyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env_path = Path(self.temp.name) / ".env"
        environment = patch.dict("os.environ", {}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def test_env_file_formats_and_windows_bom(self):
        cases = (
            "# Comment\nANTHROPIC_API_KEY=fixture-value\n",
            'ANTHROPIC_API_KEY = "fixture-value" # comment\n',
            "ANTHROPIC_API_KEY='fixture-value'\n",
            "ANTHROPIC_API_KEY=fixture-value # comment\n",
        )
        for content in cases:
            with self.subTest(content=content):
                self.env_path.write_text(content, encoding="utf-8-sig")
                self.assertEqual(load_api_key(self.env_path), "fixture-value")

    def test_environment_variable_takes_precedence(self):
        self.env_path.write_text('ANTHROPIC_API_KEY="unfinished', encoding="utf-8")
        with patch.dict("os.environ", {"ANTHROPIC_API_KEY": " environment-value "}):
            self.assertEqual(load_api_key(self.env_path), "environment-value")

    def test_missing_or_empty_key_returns_empty(self):
        self.assertEqual(load_api_key(self.env_path), "")
        for content in ("ANTHROPIC_API_KEY=\n", "ANTHROPIC_API_KEY= # comment\n",
                        "# ANTHROPIC_API_KEY=commented\n", "OTHER_VAR=value\n"):
            with self.subTest(content=content):
                self.env_path.write_text(content, encoding="utf-8")
                self.assertEqual(load_api_key(self.env_path), "")

    def test_invalid_quoting_error_does_not_include_value(self):
        for value in ('"fixture-private-value', '"fixture-private-value" trailing-text'):
            with self.subTest(value=value):
                self.env_path.write_text(f"ANTHROPIC_API_KEY={value}", encoding="utf-8")
                with self.assertRaises(ValueError) as caught:
                    load_api_key(self.env_path)
                self.assertEqual(str(caught.exception), "Invalid ANTHROPIC_API_KEY quoting in .env")

    def test_default_env_path_is_next_to_script(self):
        self.env_path.write_text("ANTHROPIC_API_KEY=fixture-value\n", encoding="utf-8")
        with patch("generate.__file__", str(self.env_path.with_name("generate.py"))):
            self.assertEqual(load_api_key(), "fixture-value")


class APIClientTests(unittest.TestCase):
    def test_http_request_sends_prompt_without_reference_answer(self):
        response = fixture_response('{"answer": 1}')
        mock_response = BytesIO(json.dumps(response).encode("utf-8"))
        with patch("generate.urlopen", return_value=mock_response) as mocked:
            actual = request_claude("fixture prompt", {"model": MODEL, "max_tokens": 128}, "fixture-key")
        self.assertEqual(actual, response)
        request = mocked.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(body["messages"], [{"role": "user", "content": "fixture prompt"}])
        self.assertNotIn("expected_answer", body)
        self.assertNotIn("fixture-key", request.full_url)

    def test_http_error_does_not_expose_key_or_error_body(self):
        error = HTTPError("https://api.anthropic.com/v1/messages", 401,
                          "fixture-secret-must-not-be-logged", {}, None)
        with patch("generate.urlopen", side_effect=error):
            with self.assertRaises(APIError) as caught:
                request_claude("prompt", {"model": MODEL}, "fixture-secret")
        self.assertEqual(str(caught.exception), "http_401")

    def test_network_error_is_not_a_model_answer(self):
        with patch("generate.urlopen", side_effect=URLError("fixture-private-detail")):
            with self.assertRaisesRegex(APIError, "^network_error$"):
                request_claude("prompt", {"model": MODEL}, "fixture-key")


if __name__ == "__main__":
    unittest.main()
