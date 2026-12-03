"""Environment tính tiền đơn hàng; chạy được với Python standard library."""

import argparse
import json
import random
import sys
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Item:
    name: str
    quantity: int
    unit_price: int


@dataclass(frozen=True)
class Order:
    task_id: str
    level: str
    items: tuple[Item, ...]
    discount_percent: int
    discount_min_subtotal: int
    shipping_fee: int
    free_shipping_threshold: int | None


def generate_order(seed: int, level: str = "medium") -> Order:
    if type(seed) is not int or seed < 0:
        raise ValueError("seed must be a non-negative integer")
    if level not in ("easy", "medium", "hard"):
        raise ValueError("level must be easy, medium or hard")
    rng = random.Random(seed)
    count = rng.randint(2, 3) if level == "easy" else rng.randint(3, 6)
    items = tuple(
        Item(f"SP{i + 1}", rng.randint(1, 5), rng.randint(1001, 99999))
        for i in range(count)
    )
    percent = 0 if level == "easy" else rng.choice((5, 7, 10, 12, 15, 20))
    minimum = rng.choice((200000, 500000, 800000)) if level == "hard" else 0
    threshold = rng.choice((300000, 600000, 900000)) if level == "hard" else None
    return Order(
        task_id=f"order-v1-{level}-{seed}",
        level=level,
        items=items,
        discount_percent=percent,
        discount_min_subtotal=minimum,
        shipping_fee=rng.choice((15000, 25000, 35000)),
        free_shipping_threshold=threshold,
    )


def reference_answer(order: Order) -> int:
    """Tính đáp án chuẩn bằng số nguyên, không dùng floating point."""
    subtotal = sum(item.quantity * item.unit_price for item in order.items)
    discount = 0
    if subtotal >= order.discount_min_subtotal:
        # Làm tròn HALF_UP số tiền giảm: 0.5 VND được làm tròn lên.
        discount = (subtotal * order.discount_percent + 50) // 100
    net = subtotal - discount
    free = order.free_shipping_threshold is not None and net >= order.free_shipping_threshold
    return net + (0 if free else order.shipping_fee)


def make_prompt(order: Order) -> str:
    items = "\n".join(
        f"- {item.name}: số lượng {item.quantity}, đơn giá {item.unit_price} VND."
        for item in order.items
    )
    shipping_rule = (
        "Không áp dụng miễn ship."
        if order.free_shipping_threshold is None
        else f"Miễn ship nếu tiền hàng SAU giảm giá >= {order.free_shipping_threshold} VND."
    )
    return (
        f"Tính tổng tiền phải trả cho đơn hàng sau:\n{items}\n"
        f"Giảm {order.discount_percent}% nếu tổng tiền hàng TRƯỚC giảm giá "
        f">= {order.discount_min_subtotal} VND; nếu không đủ điều kiện thì giảm 0 VND.\n"
        "Tính tiền giảm trên tổng tiền hàng, làm tròn tiền giảm đến VND gần nhất; "
        "đúng 0.5 VND thì làm tròn lên. Sau đó trừ tiền giảm.\n"
        f"Phí ship gốc: {order.shipping_fee} VND. {shipping_rule}\n"
        "Tổng phải trả = tiền hàng sau giảm giá + phí ship thực tế.\n"
        'Chỉ trả một JSON object có đúng một field "answer", giá trị là integer '
        'không âm, ví dụ {"answer": 125000}. Không giải thích, không Markdown, '
        "không field trùng, không dùng string, boolean, số thập phân hoặc ký pháp mũ."
    )


class OrderEnvironment:
    """Một episode gồm reset(seed, level) và một action nộp đáp án JSON."""

    def __init__(self) -> None:
        self._order: Order | None = None
        self.done = False
        self.trajectory: list[dict] = []

    def reset(self, seed: int = 0, level: str = "medium") -> dict:
        order = generate_order(seed, level)
        self._order = order
        self.done = False
        self.trajectory = []
        return {"task": asdict(order), "prompt": make_prompt(order)}

    def step(self, action: str) -> dict:
        from verifier import verify

        if self._order is None:
            raise RuntimeError("Call reset() before step()")
        if self.done:
            raise RuntimeError("Episode finished; call reset() for another attempt")
        result = verify(self._order, action)
        self.done = True
        record = {
            "task_id": self._order.task_id,
            "action": action,
            "verdict": result.verdict,
            "reason": result.reason,
            "reward": int(result.verdict == "PASS"),
            "done": True,
        }
        self.trajectory.append(record.copy())
        return record


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Xem đề hoặc chấm một đáp án đơn hàng")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--level", choices=("easy", "medium", "hard"), default="medium")
    parser.add_argument("--answer", help="Raw JSON output cần chấm; dùng - để đọc stdin")
    args = parser.parse_args()
    env = OrderEnvironment()
    observation = env.reset(args.seed, args.level)
    print(json.dumps(observation, ensure_ascii=False, indent=2))
    if args.answer is not None:
        action = sys.stdin.read() if args.answer == "-" else args.answer
        print(json.dumps(env.step(action), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
