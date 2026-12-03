"""Verifier độc lập với model; không thực thi nội dung output."""

import json
from dataclasses import dataclass

from environment import Order, reference_answer

MAX_OUTPUT_CHARS = 4096


@dataclass(frozen=True)
class VerificationResult:
    verdict: str
    reason: str


def _unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")


def verify(order: Order, output: str) -> VerificationResult:
    if not isinstance(output, str):
        return VerificationResult("FAIL", "output_not_text")
    if len(output) > MAX_OUTPUT_CHARS:
        return VerificationResult("FAIL", "output_too_long")
    try:
        parsed = json.loads(
            output, object_pairs_hook=_unique_object, parse_constant=_reject_constant
        )
    except (ValueError, RecursionError):
        return VerificationResult("FAIL", "invalid_json")
    if type(parsed) is not dict or set(parsed) != {"answer"}:
        return VerificationResult("FAIL", "invalid_schema")
    if type(parsed["answer"]) is not int or parsed["answer"] < 0:
        return VerificationResult("FAIL", "answer_not_nonnegative_integer")
    if parsed["answer"] != reference_answer(order):
        return VerificationResult("FAIL", "wrong_answer")
    return VerificationResult("PASS", "correct_answer")
