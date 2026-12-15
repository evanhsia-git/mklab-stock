#!/usr/bin/env python3
"""Fail-closed classifier for daily-update retry eligibility.

Only explicit transient network/upstream failures are retryable. Unknown,
data-quality, schema, QA, code, auth, and permission failures are not.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

# Explicit allowlist: require a recognizable transient failure signature.
TRANSIENT_PATTERNS = (
    re.compile(r"\b(?:ConnectionResetError|ConnectionAbortedError|ConnectionRefusedError)\b", re.I),
    re.compile(r"\b(?:ConnectTimeout|ReadTimeout|TimeoutError)\b", re.I),
    re.compile(r"Temporary failure in name resolution", re.I),
    re.compile(r"Name or service not known", re.I),
    re.compile(r"\bHTTP(?:Error)?\s*[:=]?\s*(?:429|500|502|503|504)\b", re.I),
    re.compile(r"\b(?:status|status_code|status code)\s*[:=]?\s*(?:429|500|502|503|504)\b", re.I),
    re.compile(r"\b(?:502 Bad Gateway|503 Service Unavailable|504 Gateway Timeout)\b", re.I),
)

# Any permanent/unsafe marker vetoes retry, even if another log line looks transient.
PERMANENT_PATTERNS = (
    re.compile(r"JSONDecodeError|json\.decoder|Expecting value", re.I),
    re.compile(r"Schema|schema validation|contract violation", re.I),
    re.compile(r"qa_gate|QA Gate|Quality Gate|ci_qa_verdict", re.I),
    re.compile(r"AssertionError|SyntaxError|TypeError|NameError|ImportError|ModuleNotFoundError", re.I),
    re.compile(r"PermissionError|permission denied|HTTP(?:Error)?\s*[:=]?\s*(?:400|401|403|404)", re.I),
    re.compile(r"金融|資料一致性|價格異常|數值異常|資料品質", re.I),
)


RETRYABLE_EXCEPTION_NAMES = {
    "ConnectionResetError", "ConnectionAbortedError", "ConnectionRefusedError",
    "ConnectTimeout", "ReadTimeout", "TimeoutError", "NewConnectionError",
    "MaxRetryError", "ProtocolError",
}


def classify(text: str) -> str:
    if not text or not text.strip():
        return "UNKNOWN"
    if any(pattern.search(text) for pattern in PERMANENT_PATTERNS):
        return "NON_RETRYABLE"
    exception_names = re.findall(
        r"(?m)^\\s*(?:[A-Za-z_][\\w.]*\\.)?([A-Za-z_]\\w*(?:Error|Exception))\\s*:", text)
    if any(name not in RETRYABLE_EXCEPTION_NAMES and name != "HTTPError"
           for name in exception_names):
        return "NON_RETRYABLE"
    if any(name == "HTTPError" for name in exception_names) and not re.search(
            r"HTTP(?:Error)?\\s*[:=]?\\s*(?:429|500|502|503|504)\\b", text, re.I):
        return "NON_RETRYABLE"
    if any(pattern.search(text) for pattern in TRANSIENT_PATTERNS):
        return "TRANSIENT"
    return "UNKNOWN"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log-file", required=True)
    args = parser.parse_args()
    try:
        content = Path(args.log_file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        print("UNKNOWN")
        return 0
    print(classify(content))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
