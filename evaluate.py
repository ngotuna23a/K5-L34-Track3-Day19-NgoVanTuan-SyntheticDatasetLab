"""Chấm lại raw responses, lọc dataset và đếm số liệu mà không gọi API."""

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
import json
from pathlib import Path
import sys

from environment import Item, Order
from generate import latest_events, load_run, read_jsonl, write_json
from verifier import verify


def extract_output(response: dict) -> str:
    parts = []
    for block in response["content"]:
        if not isinstance(block, dict):
            raise ValueError("Invalid response content block")
        if block.get("type") == "text":
            if not isinstance(block.get("text"), str):
                raise ValueError("Text content block must contain a string")
            parts.append(block["text"])
    return "".join(parts)


def evaluate_run(folder: Path) -> dict:
    manifest, tasks = load_run(folder)
    events = read_jsonl(folder / "raw.jsonl")
    latest = latest_events(events, tasks)
    accepted, rejected, errors = [], [], []
    reasons = Counter()
    task_verdicts = defaultdict(set)
    usage = Counter()
    missing_usage = 0
    # Token/chi phí tính trên tất cả response đã lưu, kể cả trước một lần resume.
    for event in events:
        if "response" in event:
            recorded_usage = event["response"].get("usage", {})
            if not all(type(recorded_usage.get(key)) is int and recorded_usage[key] >= 0
                       for key in ("input_tokens", "output_tokens")):
                missing_usage += 1
                continue
            for key in manifest["pricing_usd_per_million"]:
                value = recorded_usage.get(key, 0)
                if type(value) is not int or value < 0:
                    raise ValueError("Invalid usage metadata")
                usage[key] += value
    for task in tasks:
        event = latest.get(task["record_id"])
        if event is None:
            continue
        if "api_error" in event:
            errors.append({**task, **event, "verdict": "ERROR", "reason": event["api_error"]})
            continue
        response = event["response"]
        if (response.get("type") != "message" or response.get("role") != "assistant"
                or not isinstance(response.get("content"), list)
                or response.get("model") != manifest["request_config"]["model"]):
            raise ValueError("Response metadata does not match the configured Claude model")
        output = extract_output(response)
        order_data = task["task"]
        order = Order(**{**order_data, "items": tuple(Item(**item) for item in order_data["items"])})
        result = asdict(verify(order, output))
        if response.get("stop_reason") != "end_turn":
            result = {"verdict": "FAIL", "reason": "response_not_complete"}
        sample = {**task, "source": "anthropic_api", "output": output,
                  "response_id": response.get("id"), "model": response["model"],
                  "created_at": event["created_at"], "usage": response.get("usage", {}), **result}
        (accepted if result["verdict"] == "PASS" else rejected).append(sample)
        reasons[result["reason"]] += 1
        task_verdicts[order.task_id].add(result["verdict"])
    completed = len(accepted) + len(rejected)
    summary = {
        "status": "complete" if completed == len(tasks) else ("partial" if events else "prepared"),
        "model": manifest["request_config"]["model"],
        "planned_samples": len(tasks),
        "completed_responses": completed,
        "accepted": len(accepted),
        "rejected": len(rejected),
        "api_errors_current": len(errors),
        "not_attempted": len(tasks) - len(latest),
        "request_events_logged": len(events),
        "api_error_events_logged": sum("api_error" in event for event in events),
        "pass_rate": len(accepted) / completed if completed else None,
        "tasks_with_both_pass_and_fail": sum(v == {"PASS", "FAIL"} for v in task_verdicts.values()),
        "reasons": dict(sorted(reasons.items())),
        "usage": dict(usage),
        "responses_missing_usage": missing_usage,
        "cost_usd_from_logged_usage": round(sum(
            usage[key] * rate / 1_000_000
            for key, rate in manifest["pricing_usd_per_million"].items()
        ), 9) if not missing_usage else None,
        "cost_note": "Ước tính theo usage đã lưu và giá trong run.json; không phải hóa đơn. Lỗi mạng có thể không có usage.",
    }
    for name, rows in (("accepted", accepted), ("rejected", rejected), ("errors", errors)):
        (folder / f"{name}.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
        )
    write_json(folder / "summary.json", summary)
    return summary


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Chấm lại và thống kê, không gọi API")
    parser.add_argument("--run", type=Path, default=Path("data/pilot"))
    args = parser.parse_args()
    try:
        print(json.dumps(evaluate_run(args.run), ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
