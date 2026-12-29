#!/usr/bin/env bash
# 資料班次提交前的檢查。用法：ci_job_gate.sh <mode> [qa_gate 參數...]
# 之後會推送（main 且非 dry-run）：這裡只做掃描與判定；完整回歸由 ci_commit_push.sh
#   在推送前以 qa_gate.py --gate 執行，沒通過就推不出去，因此不在同一班跑兩次。
# 不會推送（dry-run 或非 main 分支）：沒有第二道，這裡跑完整閘門。
set -euo pipefail
mode=$1
shift
if [[ "$mode" != "dry-run" && "${GITHUB_REF_NAME:-}" == "main" ]]; then
  rm -f qa-result.json  # 舊報告不得被當成本次結果
  scan=0
  python skills/qa-gate/qa_gate.py --json qa-result.json "$@" || scan=$?
  python scripts/ci_qa_verdict.py qa-result.json  # 失敗即中止
  exit "$scan"
else
  python skills/qa-gate/qa_gate.py --gate "$@"
fi
