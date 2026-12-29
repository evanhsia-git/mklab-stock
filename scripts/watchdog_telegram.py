#!/usr/bin/env python3
"""Telegram 告警內容與去重鍵（取代把整份稽核 JSON 直接送出）。

用法：
  python3 scripts/watchdog_telegram.py summary --kind audit|check --input FILE --run-url URL
  python3 scripts/watchdog_telegram.py key     --kind audit|check --input FILE

設計：
  - 訊息給人看：不出現 cron、欄位名或分類代碼。完整資料留在 Job Summary／Artifact。
  - audit 以「哪類資料、為什麼、恢復了沒」分組，不逐班列出同一原因。
  - check_report 同時供 watchdog 文字模式（VPS 看門狗）與 Telegram 使用，兩邊文字一致。
  - 訊息上限 3500 字元（Telegram 上限 4096）。
  - check 的去重鍵 = classes＋exit_code＋ISO 週次；同一狀況每週最多通知一次。
    無法解析 JSON 時退回「exit_code＋ISO 週次」，仍不會每日洗版。
  - audit 的去重鍵 = 最新一筆異常班次＋監控失敗內容；舊班次移出回看範圍不會重新通知。
"""
import datetime as dt
import hashlib
import json
import re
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


DATA_JOBS = {
    "tw-stock": "台股個股",
    "tw-etf": "台股 ETF",
    "us-stock": "美股個股",
    "us-etf": "美股 ETF",
    "global-market": "全球指數與總經",
}
JOB_NAMES = {
    **DATA_JOBS,
    "schedule-guard": "班次時段檢查",
    "schedule-miss-audit": "漏班檢查",
    "retry-or-report": "每日稽核與重試",
    "p3-untreaded-audit": "資料缺口核實",
    "follow-up": "啟動網站部署與通知",
}
CONCLUSION_NAMES = {
    "success": "成功", "failure": "失敗", "timed_out": "執行逾時", "cancelled": "已取消",
    "skipped": "未執行", "startup_failure": "無法啟動", "NOT_FOUND": "查不到結果",
}
FAILED = ("failure", "timed_out", "startup_failure")


def job_name(name):
    return JOB_NAMES.get(name, name)


def failure_reason(step, conclusion="failure"):
    """失敗步驟名稱 → 白話原因；沒有對應說明時保留步驟名稱。"""
    step = str(step or "")
    if conclusion == "timed_out":
        return "執行逾時"
    if step.startswith("QA 閘門"):
        return "資料檢查沒通過，這次的資料沒有發布"
    if "推送" in step:
        return "更新結果沒能存回 GitHub"
    if step.startswith("安裝"):
        return "執行環境安裝失敗"
    return f"在「{step.split('（')[0]}」這一步失敗" if step else "失敗，原因請看詳情"


def _shift(x):
    at = str(x.get("expected_at", ""))[5:16].replace("T", " ")
    return f"{at} {SHIFT_NAMES.get(x.get('schedule'), x.get('schedule'))}"


def _item(x):
    return f"• {_shift(x)}：{CLASS_NAMES.get(x.get('classification'), x.get('classification'))}"


def _failed_jobs(incidents, runs):
    """失敗班次依工作合併：[{name, reason, count, latest, recovered}]，以及查不到工作明細的班次。

    recovered：watchdog 已確認該工作在失敗之後又成功（班次的 open_jobs 都不含它）。
    """
    by_id = {str(r.get("run_id")): r for r in runs}
    grouped, unknown = {}, []
    for inc in incidents:  # 新到舊，第一次遇到的即最近一次失敗
        jobs = (by_id.get(str(inc.get("run_id"))) or {}).get("jobs") or []
        failed = [j for j in jobs if j.get("conclusion") in FAILED]
        if not failed:
            unknown.append(inc)
        for job in failed:
            entry = grouped.setdefault(job["name"], {
                "name": job["name"], "reason": failure_reason((job.get("failed_steps") or [""])[0], job["conclusion"]),
                "count": 0, "latest": inc, "recovered": True})
            entry["count"] += 1
            if job["name"] in inc.get("open_jobs", [job["name"]]):
                entry["recovered"] = False
    return list(grouped.values()), unknown


def catch_up_message(shift, now):
    """GitHub 到現在都沒啟動某班次、看門狗代為啟動時的通知。"""
    minutes = max(0, int((now - shift).total_seconds() // 60))
    name = "週末週期任務" if (shift.hour, shift.minute) == (18, 30) else {
        (6, 30): "美股／全球早班", (17, 30): "台股行情主班",
        (21, 0): "到期補跑", (23, 0): "最終補跑"}.get((shift.hour, shift.minute), "資料更新")
    late = f"{minutes // 60} 小時 {minutes % 60} 分" if minutes >= 60 else f"{minutes} 分"
    return ("⏰ GitHub 排程沒有準時啟動\n"
            f"{shift:%m-%d %H:%M} 的{name}已超過 {late}還沒開始，看門狗已代為啟動。\n"
            "不用手動處理，更新完成後網站會自動部署。")


def audit_summary(d, run_url):
    inc = sorted(d.get("schedule_incidents") or [], key=lambda x: str(x.get("expected_at")), reverse=True)
    failed, others = _failed_jobs([x for x in inc if x.get("classification") == "RUN_FAILED"],
                                  d.get("runs") or [])
    others = sorted(others + [x for x in inc if x.get("classification") != "RUN_FAILED"],
                    key=lambda x: str(x.get("expected_at")), reverse=True)
    order = list(JOB_NAMES)
    failed.sort(key=lambda e: order.index(e["name"]) if e["name"] in order else len(order))
    pending = [e for e in failed if not e["recovered"]]
    # 時段檢查失敗會讓整班不更新，與資料工作同列；其餘輔助工作不影響行情。
    data = [e for e in pending if e["name"] in DATA_JOBS or e["name"] not in JOB_NAMES
            or e["name"] == "schedule-guard"]
    helper = [e for e in pending if e not in data]
    recovered = [e for e in failed if e["recovered"]]

    def entry_line(e):
        return (f"• {job_name(e['name'])}：{e['reason']}"
                f"（近 3 天失敗 {e['count']} 次，最近一次是 {_shift(e['latest'])}）")

    if data:
        lines = ["⚠️ mklab 每日更新：" + "、".join(job_name(e["name"]) for e in data) + "還沒更新成功"]
    elif others:
        lines = ["⚠️ mklab 每日更新：有班次需要確認"]
    elif failed:
        lines = ["ℹ️ mklab 每日更新：行情資料目前正常"]
    else:
        lines = ["⚠️ mklab 每日更新：這次無法完成排程檢查"]
    for title, rows in (
        ("還沒更新成功：", [entry_line(e) for e in data]),
        ("班次狀況（台北時間）：", [_item(x) for x in others[:MAX_ITEMS]]
         + ([f"…另有 {len(others) - MAX_ITEMS} 個班次"] if len(others) > MAX_ITEMS else [])),
        ("輔助工作失敗（不影響行情）：", [entry_line(e) for e in helper]),
    ):
        if rows:
            lines += ["", title, *rows]
    if recovered:
        lines += ["", "曾經失敗、之後已恢復：" + "、".join(job_name(e["name"]) for e in recovered)]
    if d.get("monitoring_failures"):
        lines += ["", f"另有 {len(d['monitoring_failures'])} 筆執行紀錄讀不到，結果可能不完整"]
    lines += ["", f"詳情：{run_url}"]
    return _cap("\n".join(lines))


def audit_key(d):
    if not d:
        return hashlib.sha256(f"unparsed|{_week()}".encode()).hexdigest()[:24]
    inc = d.get("schedule_incidents") or []
    latest = max((f"{x.get('expected_at')}|{x.get('schedule')}|{x.get('classification')}" for x in inc), default="")
    basis = json.dumps([latest, sorted(str(x) for x in d.get("monitoring_failures") or [])], ensure_ascii=False)
    return hashlib.sha256(basis.encode()).hexdigest()[:24]


# 看門狗內部用語 → 白話；依序套用。
CHECK_TERMS = [
    (r"NEEDS_REVIEW (\d+) 檔（[^）]*）[:：]\s*", r"\1 檔資料不足，需要人工確認："),
    (r"（成熟度豁免，[^）]*）", ""),
    (r"停更告警（[^）]*）：線上 as_of=([\d-]+)，已 (\d+) 個工作日未推進.*", r"資料停在 \1，已 \2 個交易日沒有更新"),
    (r"資料錯誤：|MONITORING FAILURE:\s*", ""),
    (r"MONITORING:\s*", ""),
    (r"TWSE 官方", "證交所官方"),
    (r"（不(?:得當|誤判)資料錯誤）|，未以日曆日替代（不當資料錯誤）", ""),
    (r"TWSE ?(?!\d)", "上市"),
    (r"TPEX ?(?!\d)", "上櫃"),
    (r"UNKNOWN source", "市場別不明"),
    (r"meta\.count", "檔案記載的檔數"),
    (r"price_asof", "行情日期"),
    (r"(?:meta\.)?as_of", "資料日期"),
]
# 重新整理後已由摘要呈現、或只供除錯的行。
CHECK_SKIP = re.compile(r"^(mklab-stock 資料檢查｜|price_asof 分布：|來源公告日：|\S+ 同來源 \d+ 個 price_asof)")


def _plain_check_line(text):
    text = re.sub(r"\[((?:'[^']*'(?:, )?)*)\]", lambda m: "、".join(re.findall(r"'([^']*)'", m.group(1))), text)
    for pattern, repl in CHECK_TERMS:
        text = re.sub(pattern, repl, text)
    return text.strip()


def check_report(d):
    """watchdog 三模式的 JSON 結果 → 給人看的文字行。"""
    checks = d.get("checks") or {}
    groups = {"需要處理：": [], "需要留意：": [], "其他說明：": []}
    raw = [str(x).strip().replace("\ufe0f", "") for x in d.get("lines") or []]
    stopped = any(x.startswith("🔴 停更告警") for x in raw)
    for line in raw:
        mark, body = (line[0], line[1:].strip()) if line[:1] in "❌🔴🛑⚠ℹ✅" else ("", line)
        if not body or CHECK_SKIP.match(body) or (stopped and body.startswith("資料落後 ")):
            continue
        key = "需要處理：" if mark in tuple("❌🔴🛑") else "需要留意：" if mark == "⚠" else "其他說明："
        text = f"• {_plain_check_line(body)}"
        if text not in groups[key]:
            groups[key].append(text)

    icon = "❌" if groups["需要處理："] else "⚠️" if groups["需要留意："] else "✅"
    lines = [f"{icon} mklab-stock 資料檢查"]
    fresh = checks.get("freshness") or {}
    if fresh.get("online_asof"):
        gap = fresh.get("workday_gap")
        state = ("無法判斷是否落後" if gap is None else "已是最新" if gap <= 0 else f"落後 {gap} 個交易日")
        lines.append(f"網站上的台股資料：{fresh['online_asof']}（{state}）")
    count = sum(((checks.get("maturity") or {}).get("counts") or {}).values())
    if count:
        lines.append(f"檢查檔數：{count}")
    sources = [f"{name} {(checks.get('sources') or {}).get(key)}"
               for key, name in (("TWSE", "上市"), ("TPEX", "上櫃")) if (checks.get("sources") or {}).get(key)]
    if sources:
        lines.append("官方最新公告日：" + "、".join(sources))
    if any("MONITORING_FAILURE" in str(c) for c in d.get("classification") or []):
        lines.append("這次檢查沒有完成，無法判斷資料是否正確")
    elif not groups["需要處理："]:
        lines.append("沒有發現資料錯誤")
    for title, rows in groups.items():
        if rows:
            lines += ["", title, *rows]
    return lines


def check_summary(d, raw_text, run_url):
    if d:
        lines = check_report(d)
    else:
        lines = ["❌ mklab-stock 資料檢查沒有完成，最後的輸出：",
                 *[ln for ln in (raw_text or "").splitlines() if ln.strip()][-15:]]
    lines += ["", f"詳情：{run_url}"]
    return _cap("\n".join(lines))


def check_key(d, raw_text):
    week = _week()
    if d:
        basis = json.dumps({"c": sorted(d.get("classification") or []), "e": d.get("exit_code")}, sort_keys=True)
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
                print(_cap(f"⚠️ mklab 每日更新：排程檢查沒有完成，結果無法讀取\n詳情：{run_url}"))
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
