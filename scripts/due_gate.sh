#!/usr/bin/env bash
# daily-update.yml 五個資料 job 共用的到期判斷函式；由各 job 的 due-gate step 以 source 載入。
# 呼叫端先設 DUE=""；add 直接列入任務，ckd 先問 update_state.py 是否到期。
add(){ DUE="$DUE $1"; }
# exit 0=到期、1=未到期、2+=檢查器異常。異常時 fail-open 執行更新，
# 絕不可把 checker error 靜默當成 NOT-DUE，避免過期行情被永久跳過。
ckd(){
  local rc=0
  if python scripts/update_state.py check "$1"; then
    add "$1"
  else
    rc=$?
    if [[ "$rc" -ne 1 ]]; then
      echo "::warning::due-gate 檢查 $1 失敗（exit=$rc），採 fail-open 執行更新"
      add "$1"
    fi
  fi
}
