#!/usr/bin/env python3
"""Telegram 告警內容與去重鍵（取代把整份稽核 JSON 直接送出）。

用法：
  python3 scripts/watchdog_telegram.py summary --kind audit|check --input FILE --run-url URL
  python3 scripts/watchdog_telegram.py key     --kind audit|check --input FILE

設計：
  - summary 只輸出摘要：狀態、主要異常（最多 10 筆）、警示數量、Run 連結。完整資料留在 Job Summary／Artifact。
  - 訊息上限 3500 字元（Telegram 上限 4096）。
  - check 的去重鍵 = classes＋exit_code＋ISO 週次；同一狀況每週最多通知一次。
    無法解析 JSON 時退回「exit_code＋ISO 週次」，仍不會每日洗版。
  - audit 的去重鍵 = 最新一筆異常班次＋監控失敗內容；舊班次移出回看範圍不會重新通知。
"""
import datetime as dt
import hashlib
import json
import sys

MAX_CHARS = 3500
MAX_ITEMS = 10


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    try:
        return json.loads(text)
    except ValueError:
        pass
    # 容忍 stderr 等雜訊：取第一個 "{" 到最後一個 "}" 之間的 JSON
    i, j = text.find("{"), text.rfind("}")
    if 0 <= i < j:
        try:
            return json.loads(text[i:j + 1])
        except ValueError:
            return None
    return None


def _week():
    y, w, _ = dt.date.today().isocalendar()
    return f"{y}-W{w:02d}"


SHIFT_NAMES = {
    "30 22 * * 1-5": "美股／全球早班",
    "30 9 * * 1-5": "台股行情主班",
    "15 11 * * 1-5": "主班漏跑檢查（不更新資料）",
    "30 10 * * 6,0": "週末週期任務",
    "0 13 * * *": "到期補跑",
    "0 15 * * 1-5": "最終補跑",
    "0 1 1 * *": "每月缺口核實",
}
CLASS_NAMES = {
    "RUN_FAILED": "已啟動但有工作失敗",
    "MISSING": "逾 12 小時未啟動",
    "OUT_OF_WINDOW": "啟動時間異常",
    "MONITORING_FAILURE": "無法判斷",
}


def _item(x):
    at = str(x.get("expected_at", ""))[5:16].replace("T", " ")
    name = SHIFT_NAMES.get(x.get("schedule"), x.get("schedule"))
    return f"• {at} {name}：{CLASS_NAMES.get(x.get('classification'), x.get('classification'))}"


def audit_summary(d, run_url):
    lines = ["mklab daily-update 排程監控異常"]
    inc = d.get("schedule_incidents") or []
    if not inc:
        lines += [f"status: {d.get('status')}（exit {d.get('exit_code')}）", str(d.get("summary", ""))]
    else:
        lines.append(f"近 3 天有 {len(inc)} 個班次尚未補救（台北時間，新到舊）：")
        inc = sorted(inc, key=lambda x: str(x.get("expected_at")), reverse=True)
        lines += [_item(x) for x in inc[:MAX_ITEMS]]
        if len(inc) > MAX_ITEMS:
            lines.append(f"…另有 {len(inc) - MAX_ITEMS} 筆")
    warn = d.get("schedule_warnings") or []
    if warn:
        lines.append(f"次要班次警示 {len(warn)} 筆（不計入異常）")
    if d.get("monitoring_failures"):
        lines.append(f"監控失敗 {len(d['monitoring_failures'])} 筆")
    lines.append(f"Run：{run_url}")
    return _cap("\n".join(lines))


def audit_key(d):
    if not d:
        return hashlib.sha256(f"unparsed|{_week()}".encode()).hexdigest()[:24]
    inc = d.get("schedule_incidents") or []
    latest = max((f"{x.get('expected_at')}|{x.get('schedule')}|{x.get('classification')}" for x in inc), default="")
    basis = json.dumps([latest, sorted(str(x) for x in d.get("monitoring_failures") or [])], ensure_ascii=False)
    return hashlib.sha256(basis.encode()).hexdigest()[:24]


def check_summary(d, raw_text, run_url):
    lines = ["mklab watchdog 異常"]
    if d:
        lines.append(f"exit {d.get('exit_code')}　分類：{', '.join(d.get('classes') or []) or '—'}")
        payload = d.get("lines") or []
        lines += [str(x) for x in payload[:15]]
    else:
        tail = [ln for ln in (raw_text or "").splitlines() if ln.strip()][-15:]
        lines += tail
    lines.append(f"Run：{run_url}")
    return _cap("\n".join(lines))


def check_key(d, raw_text):
    week = _week()
    if d:
        basis = json.dumps({"c": sorted(d.get("classes") or []), "e": d.get("exit_code")}, sort_keys=True)
    else:
        basis = "unparsed"  # 不用內容雜湊，避免每次輸出微變就重新通知
    return hashlib.sha256(f"{basis}|{week}".encode()).hexdigest()[:24]


def _cap(text):
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 20] + "\n…（已截斷）"


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    cmd = argv[1]
    opts = dict(zip(argv[2::2], argv[3::2]))
    kind = opts.get("--kind", "audit")
    path = opts.get("--input", "")
    raw = None
    d = _load(path)
    if d is None:
        try:
            raw = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            raw = ""
    if cmd == "summary":
        run_url = opts.get("--run-url", "")
        if kind == "audit":
            if d is None:
                print(_cap(f"mklab daily-update 排程監控異常（稽核輸出無法解析）\nRun：{run_url}"))
            else:
                print(audit_summary(d, run_url))
        else:
            print(check_summary(d, raw, run_url))
        return 0
    if cmd == "key":
        print(audit_key(d) if kind == "audit" else check_key(d, raw))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
