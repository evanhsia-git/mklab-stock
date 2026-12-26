#!/usr/bin/env bash
# 把本班執行過的任務寫進 update_state。用法：ci_record_state.sh <succeeded|failed> [task...]
set -euo pipefail
status=$1
shift
for t in "$@"; do
  if [[ "$status" == "succeeded" && "$t" == "tw-etf-holdings" ]]; then
    python scripts/update_state.py holdings-finalize
  else
    python scripts/update_state.py record "$t" --status "$status"
  fi
done
