#!/usr/bin/env python3
"""Fail-closed classifier for daily-update retry eligibility.

Only explicit transient network/upstream failures are retryable. Unknown,
data-quality, schema, QA, code, auth, and permission failures are not.
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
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
        r"\b(?:[A-Za-z_][\w.]*\.)?([A-Za-z_]\w*(?:Error|Exception))\s*:", text)
    if any(name not in RETRYABLE_EXCEPTION_NAMES and name != "HTTPError"
           for name in exception_names):
        return "NON_RETRYABLE"
    if any(name == "HTTPError" for name in exception_names) and not re.search(
            r"HTTP(?:Error)?\s*[:=]?\s*(?:429|500|502|503|504)\b", text, re.I):
        return "NON_RETRYABLE"
    if any(pattern.search(text) for pattern in TRANSIENT_PATTERNS):
        return "TRANSIENT"
    return "UNKNOWN"


def decode_job_log(raw_path: str | Path, log_path: str | Path) -> str:
    """Decode GitHub Actions job logs (ZIP or plain text) without accepting empty output."""
    raw_path = Path(raw_path)
    log_path = Path(log_path)
    raw = raw_path.read_bytes()
    if zipfile.is_zipfile(raw_path):
        with zipfile.ZipFile(raw_path) as archive:
            names = sorted(
                name for name in archive.namelist()
                if name.lower().endswith((".txt", ".log"))
            )
            text = "\\n".join(
                archive.read(name).decode("utf-8", errors="replace")
                for name in names
            )
    else:
        text = raw.decode("utf-8", errors="replace")
    if not text.strip():
        raise ValueError("job logs content is empty or has no readable log entries")
    log_path.write_text(text, encoding="utf-8")
    return text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log-file")
    parser.add_argument("--decode-job-log", nargs=2, metavar=("RAW", "OUTPUT"))
    args = parser.parse_args()
    if args.decode_job_log:
        try:
            decode_job_log(*args.decode_job_log)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            print(f"job log decode failed: {exc}", file=sys.stderr)
            return 1
        print("DECODED")
        return 0
    if not args.log_file:
        parser.error("one of --log-file or --decode-job-log is required")
    try:
        content = Path(args.log_file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        print("UNKNOWN")
        return 0
    print(classify(content))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
