#!/usr/bin/env bash
# 同步 quality_sentinel.py 主檔（repo）→ ~/.hermes/scripts/ 執行副本。
#
# 2026-12-05 A＋ 方案定點小修：消除主檔/副本人工同步失效
# （實績：副本曾落後主檔 10 天——12-04 主檔的告警修復未到達執行中的看門狗）。
#
# 用法：
#   scripts/sync_quality_sentinel.sh            # 同步（冪等）
#   scripts/sync_quality_sentinel.sh --check    # 只檢查漂移（exit 1 = 漂移）
#
# Hermes cronjob 7ad116fa5fe3（每日 22:00 台北哨兵班）以 ~/.hermes/scripts/ 下的
# 真實複本執行（traversal 防護拒絕 symlink）——本腳本由每日 21:55 的同步班呼叫，
# 確保哨兵永遠執行最新主檔。
set -euo pipefail

MASTER="$(cd "$(dirname "$0")/.." && pwd)/scripts/quality_sentinel.py"
COPY="$HOME/.hermes/scripts/quality_sentinel.py"

if [ ! -f "$MASTER" ]; then
  echo "❌ 主檔不存在: $MASTER"
  exit 1
fi

if [ "${1:-}" = "--check" ]; then
  if diff -q "$MASTER" "$COPY" >/dev/null 2>&1; then
    echo "✓ 哨兵副本已同步"
    exit 0
  fi
  echo "⚠️ 哨兵副本與主檔漂移: $COPY（請執行 scripts/sync_quality_sentinel.sh）"
  exit 1
fi

mkdir -p "$(dirname "$COPY")"
install -m 755 "$MASTER" "$COPY"
if diff -q "$MASTER" "$COPY" >/dev/null; then
  echo "✅ 哨兵副本已同步: $COPY"
else
  echo "❌ 同步失敗（install 後仍有差異）"
  exit 1
fi
