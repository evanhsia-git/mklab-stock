#!/usr/bin/env bash
# 取得推送鎖之後，把工作樹換到當下最新的 origin/main（daily-update 各資料 job 共用）。
set -euo pipefail
git fetch --no-tags origin refs/heads/main:refs/remotes/origin/main
git checkout -B main refs/remotes/origin/main
HEAD_SHA="$(git rev-parse HEAD)"
MAIN_SHA="$(git rev-parse refs/remotes/origin/main)"
if [[ "$HEAD_SHA" == "$MAIN_SHA" ]]; then MATCH=yes; else MATCH=no; fi
echo "HEAD=$HEAD_SHA | origin/main=$MAIN_SHA | 一致=$MATCH"
