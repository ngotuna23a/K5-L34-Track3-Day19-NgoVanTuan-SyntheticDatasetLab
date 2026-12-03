"""Chuẩn bị pilot và gọi Claude API bằng Python standard library."""

import argparse
from dataclasses import asdict, replace
import getpass
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from environment import generate_order, make_prompt

MODEL = "claude-haiku-4-5-20251001"
ENDPOINT = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"


class APIError(Exception):
    """Chỉ chứa mã lỗi an toàn để ghi log, không chứa key hay HTTP body."""


def load_api_key(env_path: Path | None = None) -> str:
    """Ưu tiên environment variable, sau đó đọc key từ .env cạnh script."""
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if key:
        return key
    env_path = env_path if env_path is not None else Path(__file__).with_name(".env")
    if not env_path.exists():
        return ""
    key = ""
    for line in env_path.read_text(encoding="utf-8-sig").splitlines():
        name, separator, value = line.strip().partition("=")
        if not separator or name.strip() != "ANTHROPIC_API_KEY":
            continue
        value = value.strip()
        if value.startswith(("'", '"')):
            closing = value.find(value[0], 1)
            trailing = value[closing + 1:].strip()
            if closing < 0 or (trailing and not trailing.startswith("#")):
                raise ValueError("Invalid ANTHROPIC_API_KEY quoting in .env")
            key = value[1:closing].strip()
        else:
            key = "" if value.startswith("#") else value.split(" #", 1)[0].strip()
    return key


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise ValueError(f"Invalid JSON: {path.name}, line {number}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"Expected object: {path.name}, line {number}")
        rows.append(row)
    return rows


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def text_sha256(path: Path) -> str:
    """Chuẩn hóa newline để Git checkout LF/CRLF vẫn tái kiểm chứng được."""
    return hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()


def prepare_run(folder: Path, count: int = 10, attempts: int = 3,
                start_seed: int = 0, level: str = "hard", json_output: bool = False,
                thinking: bool = False, price_divisor: int = 1) -> dict:
    if count < 1 or attempts < 1 or start_seed < 0:
        raise ValueError("count/attempts must be positive; start-seed must be non-negative")
    if price_divisor < 1:
        raise ValueError("price-divisor must be a positive integer")
    tasks = []
    for seed in range(start_seed, start_seed + count):
        order = generate_order(seed, level)
        if price_divisor != 1:
            order = replace(
                order,
                task_id=f"{order.task_id}-price-divisor-{price_divisor}",
                items=tuple(replace(item, unit_price=max(1, item.unit_price // price_divisor))
                            for item in order.items),
                shipping_fee=order.shipping_fee // price_divisor,
                discount_min_subtotal=order.discount_min_subtotal // price_divisor,
                free_shipping_threshold=(None if order.free_shipping_threshold is None
                                         else order.free_shipping_threshold // price_divisor),
            )
        observation = {"task": asdict(order), "prompt": make_prompt(order)}
        for attempt in range(1, attempts + 1):
            tasks.append({
                "record_id": f"{observation['task']['task_id']}-attempt-{attempt}",
                "task_seed": seed,
                "attempt": attempt,
                **observation,
            })
    content = "".join(json.dumps(task, ensure_ascii=False) + "\n" for task in tasks)
    request_config = {"model": MODEL, "max_tokens": 128, "thinking": {"type": "disabled"}}
    if thinking:
        request_config.update(max_tokens=1536, thinking={"type": "enabled", "budget_tokens": 1024})
    if json_output:
        request_config["output_config"] = {"format": {
            "type": "json_schema",
            "schema": {
                "type": "object", "properties": {"answer": {"type": "integer"}},
                "required": ["answer"], "additionalProperties": False,
            },
        }}
    manifest = {
        "schema_version": 1,
        "provider": "anthropic",
        "created_at": utc_now(),
        "python_version": sys.version.split()[0],
        "endpoint": ENDPOINT,
        "api_version": API_VERSION,
        "request_config": request_config,
        "task_config": {"count": count, "attempts": attempts, "start_seed": start_seed,
                        "level": level, "price_divisor": price_divisor},
        "planned_samples": len(tasks),
        "tasks_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "source_sha256": {
            name: text_sha256(Path(__file__).with_name(name))
            for name in ("environment.py", "verifier.py")
        },
        "pricing_usd_per_million": {
            "input_tokens": 1.0, "output_tokens": 5.0,
            "cache_creation_input_tokens": 1.25, "cache_read_input_tokens": 0.1,
        },
        "pricing_checked_date": "2026-12-03",
        "pricing_source": "https://platform.claude.com/docs/en/about-claude/pricing",
    }
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "tasks.jsonl").write_text(content, encoding="utf-8", newline="")
    write_json(folder / "run.json", manifest)
    return manifest


def load_run(folder: Path) -> tuple[dict, list[dict]]:
    manifest = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1 or manifest.get("provider") != "anthropic":
        raise ValueError("Unsupported run format")
    if manifest.get("endpoint") != ENDPOINT or manifest.get("api_version") != API_VERSION:
        raise ValueError("Unexpected API endpoint/version")
    for name in ("environment.py", "verifier.py"):
        fingerprint = text_sha256(Path(__file__).with_name(name))
        if manifest["source_sha256"].get(name) != fingerprint:
            raise ValueError(f"{name} changed since preparation; use a new run directory")
    if text_sha256(folder / "tasks.jsonl") != manifest["tasks_sha256"]:
        raise ValueError("tasks.jsonl changed; use a new run directory")
    tasks = read_jsonl(folder / "tasks.jsonl")
    if len(tasks) != manifest["planned_samples"] or len({t["record_id"] for t in tasks}) != len(tasks):
        raise ValueError("Task count or record IDs do not match manifest")
    return manifest, tasks


def latest_events(events: list[dict], tasks: list[dict]) -> dict[str, dict]:
    allowed = {task["record_id"] for task in tasks}
    latest = {}
    for event in events:
        if event.get("record_id") not in allowed:
            raise ValueError("raw.jsonl contains an unknown record_id")
        if ("response" in event) == ("api_error" in event):
            raise ValueError("Each event must contain response OR api_error")
        if "response" in event and not isinstance(event["response"], dict):
            raise ValueError("Response must be an object")
        latest[event["record_id"]] = event
    return latest


def request_claude(prompt: str, config: dict, api_key: str) -> dict:
    body = {**config, "messages": [{"role": "user", "content": prompt}]}
    request = Request(
        ENDPOINT,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"content-type": "application/json", "x-api-key": api_key,
                 "anthropic-version": API_VERSION},
        method="POST",
    )
    try:
        with urlopen(request, timeout=45) as response:
            result = json.load(response)
    except HTTPError as exc:
        raise APIError(f"http_{exc.code}") from None
    except (URLError, TimeoutError, OSError):
        raise APIError("network_error") from None
    except (ValueError, RecursionError):
        raise APIError("invalid_api_json") from None
    if not isinstance(result, dict) or result.get("type") != "message":
        raise APIError("invalid_api_response")
    return result


def run_requests(folder: Path, api_key: str, interval: float = 2.0,
                 client=request_claude) -> bool:
    if not api_key or not api_key.strip():
        raise ValueError("Missing ANTHROPIC_API_KEY; fill .env or use --prompt-key in your Terminal")
    if interval < 0:
        raise ValueError("interval must be non-negative")
    manifest, tasks = load_run(folder)
    latest = latest_events(read_jsonl(folder / "raw.jsonl"), tasks)
    pending = [task for task in tasks if "response" not in latest.get(task["record_id"], {})]
    # Ghi ngay từng response. Resume chỉ gọi lại lượt chưa có response.
    with (folder / "raw.jsonl").open("a", encoding="utf-8") as stream:
        for index, task in enumerate(pending):
            if index:
                time.sleep(interval)
            event = {"record_id": task["record_id"], "created_at": utc_now()}
            try:
                event["response"] = client(task["prompt"], manifest["request_config"], api_key)
            except APIError as exc:
                event["api_error"] = str(exc)
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")
            stream.flush()
            print(f"{task['record_id']}: {event.get('api_error', 'response_saved')}", flush=True)
            if "api_error" in event:
                # Không retry ngầm; dừng cả khi hết credit/quota để giữ log và chi phí rõ ràng.
                return False
    return True


def main() -> None:
    from evaluate import evaluate_run

    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Pilot Claude Haiku: sinh → chấm → lọc")
    parser.add_argument("--out", type=Path, default=Path("data/pilot"))
    parser.add_argument("--prepare-only", action="store_true", help="Chỉ chuẩn bị đề, không gọi API")
    parser.add_argument("--resume", action="store_true", help="Dùng lại cấu hình và đề đã lưu")
    parser.add_argument("--prompt-key", action="store_true", help="Nhập API key ẩn, chỉ giữ trong RAM")
    parser.add_argument("--count", type=int, default=None)
    parser.add_argument("--attempts", type=int, default=None)
    parser.add_argument("--start-seed", type=int, default=None)
    parser.add_argument("--level", choices=("easy", "medium", "hard"), default=None)
    parser.add_argument("--json-output", action="store_true", help="Yêu cầu API trả JSON theo schema")
    parser.add_argument("--thinking", action="store_true", help="Bật suy luận, budget 1024 tokens, max output 1536")
    parser.add_argument("--price-divisor", type=int, default=None,
                        help="Chia các khoản tiền cho hệ số nguyên để điều chỉnh độ khó")
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()
    try:
        if args.interval < 0:
            raise ValueError("interval must be non-negative")
        if args.resume:
            if args.json_output or args.thinking or any(value is not None for value in (
                    args.count, args.attempts, args.start_seed, args.level, args.price_divisor)):
                raise ValueError("With --resume, omit task options; saved configuration is used")
            manifest, _ = load_run(args.out)
        else:
            manifest = prepare_run(
                args.out,
                count=10 if args.count is None else args.count,
                attempts=3 if args.attempts is None else args.attempts,
                start_seed=0 if args.start_seed is None else args.start_seed,
                level=args.level or "hard",
                json_output=args.json_output,
                thinking=args.thinking,
                price_divisor=1 if args.price_divisor is None else args.price_divisor,
            )
        if args.prepare_only:
            print(f"Prepared {manifest['planned_samples']} prompts. API calls: 0. Directory: {args.out}")
            return
        if args.prompt_key:
            if not sys.stdin.isatty():
                raise ValueError("Run --prompt-key in your interactive Terminal to enter the key privately")
            api_key = getpass.getpass("Anthropic API key (hidden): ").strip()
        else:
            api_key = load_api_key()
        complete = False
        try:
            complete = run_requests(args.out, api_key, args.interval)
        finally:
            summary = evaluate_run(args.out)
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        if not complete:
            raise SystemExit("Run stopped after API error; resolve it and use --resume")
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Stopped. Saved responses are preserved; use --resume.\n")


if __name__ == "__main__":
    main()
