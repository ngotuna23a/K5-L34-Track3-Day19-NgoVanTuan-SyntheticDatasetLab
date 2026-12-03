"""Tổng hợp dataset offline, giữ provenance và loại mẫu trùng."""

import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import sys

from evaluate import evaluate_run
from generate import load_run, read_jsonl, write_json


def build_dataset(folders: list[Path], output: Path) -> dict:
    if not folders or len({folder.resolve() for folder in folders}) != len(folders):
        raise ValueError("Provide non-empty, distinct source runs")
    if output.resolve() in {folder.resolve() for folder in folders}:
        raise ValueError("Output directory must differ from source runs")
    accepted, rejected, sources = [], [], []
    seen_prompts, seen_rejected = set(), set()
    usage = Counter()
    cost = Decimal(0)
    unknown_cost = False
    for folder in folders:
        summary = evaluate_run(folder)
        if summary["status"] != "complete":
            raise ValueError(f"Incomplete source run: {folder}")
        manifest, _ = load_run(folder)
        sources.append({"path": folder.as_posix(), **summary,
                        "task_config": manifest["task_config"],
                        "request_config": manifest["request_config"]})
        usage.update(summary["usage"])
        if summary["cost_usd_from_logged_usage"] is None:
            unknown_cost = True
        else:
            cost += Decimal(str(summary["cost_usd_from_logged_usage"]))
        for name, target, seen in (("accepted", accepted, seen_prompts),
                                   ("rejected", rejected, seen_rejected)):
            for row in read_jsonl(folder / f"{name}.jsonl"):
                # PASS cùng prompt có cùng đáp án chuẩn; giữ output gốc đầu tiên.
                key = row["prompt"] if name == "accepted" else (row["prompt"], row["output"])
                if key in seen:
                    continue
                seen.add(key)
                target.append({**row, "sample_id": f"{folder.as_posix()}::{row['record_id']}",
                               "source_run": folder.as_posix(),
                               "generation_config": manifest["request_config"]})
    summary = {
        "source_runs": sources,
        "completed_responses": sum(source["completed_responses"] for source in sources),
        "accepted_responses": sum(source["accepted"] for source in sources),
        "rejected_responses": sum(source["rejected"] for source in sources),
        "accepted_unique_prompts": len(accepted),
        "rejected_unique_outputs": len(rejected),
        "api_error_events_logged": sum(source["api_error_events_logged"] for source in sources),
        "usage": dict(usage),
        "cost_usd_from_logged_usage": None if unknown_cost else float(cost),
        "deduplication": "PASS: one original output per prompt. FAIL: one original output per (prompt, output).",
        "cost_note": "Usage includes all logged source responses before deduplication; not an invoice.",
    }
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in (("accepted", accepted), ("rejected", rejected)):
        (output / f"{name}.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
        )
    write_json(output / "summary.json", summary)
    return summary


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Tổng hợp và loại trùng dataset, không gọi API")
    parser.add_argument("--runs", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, default=Path("data/final"))
    args = parser.parse_args()
    try:
        summary = build_dataset(args.runs, args.out)
        print(json.dumps({key: value for key, value in summary.items() if key != "source_runs"}, indent=2))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
