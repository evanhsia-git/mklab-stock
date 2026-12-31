#!/usr/bin/env python3
"""自選股示警：每日資料更新後，依使用者的規則檢查收盤資料，發送 Telegram 與 Email。

規則放在 GitHub Secret `ALERT_RULES`（自選股頁產生），不放進公開儲存庫。
公開儲存庫的 Actions 日誌任何人都看得到，因此本程式只印數量與發送狀態，
永不印出代號、價格、規則或收件人。

用法：
    python3 scripts/alerts.py --state STATE.json          # 每日檢查
    python3 scripts/alerts.py --test                      # 寄出目前狀態，不更新紀錄
    python3 scripts/alerts.py --state STATE.json --dry-run

設定格式、GitHub Secret 名稱與限制見 docs/ALERTS.md。
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import hmac
import json
import math
import os
import re
import smtplib
import subprocess
import sys
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_pages  # noqa: E402
import stock_list  # noqa: E402  # build_pages 已把 skills/data 加進路徑
import telegram_notify  # noqa: E402

SYM_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,11}$")
STALE_DAYS = 14      # 最新收盤日超過這麼久的標的（停牌、下市）不再判斷
CATCH_UP_BARS = 5    # 漏跑時最多往回補看幾個交易日
SITE_NOTE = "以收盤資料判斷，非盤中即時，僅供參考，非投資建議。"


class RulesError(ValueError):
    """ALERT_RULES 無法解讀。訊息不得包含規則內容。"""


def _price(value):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise RulesError("目標價與停損價必須是大於 0 的數字")
    return float(value)


def parse_rules(text):
    """回傳 {"salt", "price": [(代號, "target"|"stop", 價格)], "strategy", "screen", "daily",
    "watch", "holdings", "loss"}。"""
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        raise RulesError("不是有效的 JSON，請回自選股頁重新複製整段文字") from None
    if not isinstance(doc, dict) or doc.get("v") != 1 or not isinstance(doc.get("price", {}), dict):
        raise RulesError("格式不符，請回自選股頁重新複製整段文字")
    rules = []
    for sym, cond in doc.get("price", {}).items():
        if not SYM_RE.match(sym) or not isinstance(cond, dict):
            raise RulesError("有無法辨識的股票代號或條件")
        for kind in ("target", "stop"):
            price = _price(cond.get(kind))
            if price is not None:
                rules.append((sym, kind, price))
    strategy, screen, daily = doc.get("strategy", []), doc.get("screen", []), doc.get("daily", {})
    if not isinstance(strategy, list) or not isinstance(screen, list) or not isinstance(daily, dict):
        raise RulesError("格式不符，請回自選股頁重新複製整段文字")
    for s in strategy:
        if not (isinstance(s, dict) and SYM_RE.match(str(s.get("sym", ""))) and isinstance(s.get("key"), str)
                and isinstance(s.get("params"), dict)):
            raise RulesError("有無法辨識的策略條件")
    for s in screen:
        if not (isinstance(s, dict) and isinstance(s.get("name"), str) and isinstance(s.get("f"), dict)):
            raise RulesError("有無法辨識的選股條件")
    watch, holdings, loss = doc.get("watch", []), doc.get("holdings", []), _price(doc.get("loss"))
    if not isinstance(watch, list) or not all(isinstance(s, str) and SYM_RE.match(s) for s in watch) \
            or not isinstance(holdings, list):
        raise RulesError("有無法辨識的股票代號")
    for h in holdings:
        if not (isinstance(h, dict) and SYM_RE.match(str(h.get("sym", ""))) and _price(h.get("cost"))):
            raise RulesError("持股資料無法辨識")
    return {"salt": str(doc.get("salt", "")), "price": rules, "strategy": strategy, "screen": screen,
            "daily": daily, "watch": watch, "holdings": holdings, "loss": loss or 10.0}


def signals(rules, root=ROOT):
    """用網站同一份 JavaScript 計算策略訊號與選股名單（scripts/alert_signals.js）。"""
    if not rules["strategy"] and not rules["screen"]:
        return {"strategy": [], "screen": []}
    # 台股 K 線檔不含成交量；與回測頁取同一來源（美股 K 線本身就有）
    volume = {}
    wanted = {r["sym"] for r in rules["strategy"] if r["key"] == "volume" and not r["sym"][:1].isalpha()}
    if wanted:
        every = build_pages.tw_volume(root)
        volume = {sym: every.get(sym, {}) for sym in wanted}
    payload = json.dumps({"strategy": rules["strategy"], "screen": rules["screen"], "volume": volume})
    try:
        done = subprocess.run(["node", str(ROOT / "scripts" / "alert_signals.js"), str(root)], input=payload,
                              capture_output=True, text=True, timeout=300, check=True)
        return json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        # 錯誤輸出可能含代號，只印類別
        print(f"::warning::策略與選股計算失敗（{type(exc).__name__}），本次略過")
        return None


ACT = {"buy": "🟢 買進訊號", "sell": "🔴 賣出訊號"}


def secret_key(salt, *parts):
    text = json.dumps(parts, sort_keys=True, ensure_ascii=False)
    return hmac.new(salt.encode(), text.encode(), hashlib.sha256).hexdigest()[:24]


def evaluate_strategy(rules, computed, state, names, *, today):
    lines, new_state = [], {}
    for rule, res in zip(rules["strategy"], computed):
        key = secret_key(rules["salt"], "strategy", rule["sym"], rule["key"], rule["params"])
        prev, bars = state.get(key), res.get("bars") or []
        if not bars or (today - dt.date.fromisoformat(bars[-1]["d"])).days > STALE_DAYS:
            if prev:
                new_state[key] = prev
            continue
        fresh = [b for b in bars if b["d"] > prev["date"]] if prev else bars[-1:]
        on = prev["on"] if prev else None
        for b in fresh:
            if b["act"] and b["act"] != on:
                lines.append(f"{label(rule['sym'], names)}\n{ACT[b['act']]}：{res['label']}，"
                             f"收盤 {fmt(b['c'])}（{b['d']}）")
            on = b["act"]
        new_state[key] = {"date": bars[-1]["d"], "on": on}
    return lines, new_state


def evaluate_screen(rules, computed, state, names):
    """選股條件：第一次回報目前名單，之後回報新符合的股票。
    只盯自選股（scope=watch）時，範圍限自選股，不再符合的也回報。"""
    lines, new_state = [], {}
    for rule, res in zip(rules["screen"], computed):
        only_watch = rule.get("scope") == "watch"
        key = secret_key(rules["salt"], "screen", rule["f"], *(["watch"] if only_watch else []))
        prev, date, members = state.get(key), res.get("date"), res.get("members") or []
        if not date or (prev and date <= prev["date"]):
            if prev:
                new_state[key] = prev
            continue
        if only_watch:
            members = [s for s in members if s in set(rules["watch"])]
        hashed = {sym: secret_key(rules["salt"], sym) for sym in members}
        before = set(prev["members"]) if prev else set()
        fresh = [s for s in members if hashed[s] not in before]
        scope = "（自選股）" if only_watch else ""
        if fresh:
            head = f"新符合 {len(fresh)} 檔" if prev else f"目前符合 {len(fresh)} 檔"
            lines.append(f"🔎 選股「{rule['name']}」{scope}{head}（{date}）\n{listed(fresh, names)}")
        if only_watch:
            # 只看目前仍在自選股的代號：從自選股移除的不算「不再符合」
            left = [s for s in rules["watch"] if s not in members and secret_key(rules["salt"], s) in before]
            if left:
                lines.append(f"🚪 選股「{rule['name']}」（自選股）不再符合 {len(left)} 檔（{date}）\n{listed(left, names)}")
        new_state[key] = {"date": date, "members": sorted(hashed.values())}
    return lines, new_state


def listed(syms, names, limit=15):
    more = f"…等 {len(syms)} 檔" if len(syms) > limit else ""
    return "、".join(label(s, names) for s in syms[:limit]) + more


def daily_strategy(rules, computed, state, names):
    """每日策略結果：台股、美股各在行情日期前進時寄一次。"""
    lines, new_state = [], {}
    if not rules["daily"].get("strategy"):
        return lines, new_state
    for market, title in (("TW", "台股"), ("US", "美股")):
        key = f"daily-strategy-{market}"
        rows, dates = [], []
        for rule, res in zip(rules["strategy"], computed["strategy"]):
            if (rule["sym"][:1].isalpha()) != (market == "US") or not res.get("bars"):
                continue
            b = res["bars"][-1]
            dates.append(b["d"])
            rows.append(f"{label(rule['sym'], names)}｜{res['label']}：{ACT.get(b['act'], '無訊號')}，收盤 {fmt(b['c'])}")
        if market == "TW":
            for rule, res in zip(rules["screen"], computed["screen"]):
                if res.get("date"):
                    dates.append(res["date"])
                    rows.append(f"選股「{rule['name']}」符合 {len(res['members'])} 檔：{listed(res['members'], names, 8)}")
        if not dates:
            continue
        date = max(dates)
        if date > state.get(key, ""):
            lines.append("\n".join([f"📋 每日策略結果・{title}（{date}）", *rows]))
        new_state[key] = max(date, state.get(key, ""))
    return lines, new_state


def evaluate_all(rules, state, *, root=ROOT, today=None):
    today = today or dt.datetime.now(dt.timezone.utc).date()
    import alert_risk  # 延後載入：alert_risk 也使用本模組的函式
    lines, new_state = evaluate(rules, state, root=root, today=today)
    more, part = alert_risk.evaluate(rules, state, root=root, today=today)
    lines += more
    new_state.update(part)
    computed = signals(rules, root)
    if computed is None:
        # 保留原本的策略紀錄，下次再算
        return lines, {**state, **new_state}
    names = load_names(root)
    for more, part in (evaluate_strategy(rules, computed["strategy"], state, names, today=today),
                       evaluate_screen(rules, computed["screen"], state, names),
                       daily_strategy(rules, computed, state, names)):
        lines += more
        new_state.update(part)
    return lines, new_state


def load_bars(sym, root=ROOT):
    """回傳 [(日期, 最高, 最低, 收盤)]，舊到新；沒有資料回傳空清單。台股代號以數字開頭。"""
    folder = ("data", "us", "kline") if sym[:1].isalpha() else ("data", "kline")
    try:
        rows = json.loads((root.joinpath(*folder) / f"{sym}.json").read_text(encoding="utf-8"))["rows"]
    except (OSError, ValueError, KeyError):
        return []
    bars = []
    for r in rows:
        if len(r) > 4 and r[4]:
            close = float(r[4])
            bars.append((str(r[0]), float(r[2] or close), float(r[3] or close), close))
    return bars


def load_names(root=ROOT):
    names = {}
    try:
        for s in stock_list.load(root)["stocks"]:
            names.setdefault(s["sym"], s.get("name") or "")
    except (OSError, ValueError, KeyError, TypeError):
        pass
    for rel, key in (("data/us/us-stocks.json", "stocks"), ("data/us/us-etfs.json", "etfs")):
        try:
            for s in json.loads((root / rel).read_text(encoding="utf-8"))[key]:
                names.setdefault(s["sym"], s.get("name") or "")
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return names


def action_dates(root=ROOT):
    """{代號: {分割、減資等事件的恢復交易日}}；這些日子的價格不能直接和舊的目標價比。"""
    out = {}
    try:
        actions = json.loads((root / "data" / "corporate-actions.json").read_text(encoding="utf-8"))["actions"]
    except (OSError, ValueError, KeyError):
        return out
    for a in actions:
        if a.get("resume_date"):
            out.setdefault(str(a.get("sym")), set()).add(str(a["resume_date"]))
    return out


def rule_key(salt, sym, kind, price):
    return hmac.new(salt.encode(), f"{sym}|{kind}|{price!r}".encode(), hashlib.sha256).hexdigest()[:24]


def reached(kind, price, bar):
    _, high, low, _ = bar
    return high >= price if kind == "target" else low <= price


def fmt(n):
    return f"{n:,.2f}".rstrip("0").rstrip(".")


def label(sym, names):
    name = names.get(sym, "")
    return f"{sym} {name}".strip()


def evaluate(rules, state, *, root=ROOT, today=None):
    """回傳 (通知文字清單, 新紀錄)。

    每條規則在達到時通知一次；回到條件外之後再次達到，才會再通知。
    """
    today = today or dt.datetime.now(dt.timezone.utc).date()
    names, actions = load_names(root), action_dates(root)
    lines, new_state = [], {}
    for sym, kind, price in rules["price"]:
        key = rule_key(rules["salt"], sym, kind, price)
        prev = state.get(key)
        bars = load_bars(sym, root)
        if not bars or (today - dt.date.fromisoformat(bars[-1][0])).days > STALE_DAYS:
            if prev:
                new_state[key] = prev
            continue
        if prev:
            fresh = [b for b in bars if b[0] > prev["date"]][-CATCH_UP_BARS:]
            on = bool(prev["on"])
        else:
            fresh, on = bars[-1:], False
        hit = None
        for bar in fresh:
            now = reached(kind, price, bar)
            if now and not on:
                hit = bar
            on = now
        new_state[key] = {"date": bars[-1][0], "on": on}
        if hit:
            date, high, low, close = hit
            what = (f"🎯 達目標價 {fmt(price)}（當日最高 {fmt(high)}" if kind == "target"
                    else f"🛑 觸停損價 {fmt(price)}（當日最低 {fmt(low)}")
            line = f"{label(sym, names)}\n{what}，收盤 {fmt(close)}，{date}）"
            if date in actions.get(sym, ()):
                line += "\n⚠️ 這天是分割或減資後恢復交易日，請重新確認設定的價格"
            lines.append(line)
    return lines, new_state


def status_lines(rules, *, root=ROOT):
    """測試用：每條規則目前的收盤價與是否達到。"""
    names, lines = load_names(root), []
    on = [text for key, text in (("strategy", "每日策略結果"), ("watch", "清單摘要"), ("risk", "異常風險"),
                                 ("etf", "ETF 成分股"), ("env", "產業與大盤")) if rules["daily"].get(key)]
    if rules["holdings"]:
        on.append(f"持股風險（{len(rules['holdings'])} 檔）")
    if on:
        lines.append("已開啟：" + "、".join(on))
    for sym, kind, price in rules["price"]:
        bars = load_bars(sym, root)
        word = "目標價" if kind == "target" else "停損價"
        if not bars:
            lines.append(f"{label(sym, names)}：{word} {fmt(price)}（查無行情資料）")
            continue
        mark = "已達到" if reached(kind, price, bars[-1]) else "未達到"
        lines.append(f"{label(sym, names)}：{word} {fmt(price)}，收盤 {fmt(bars[-1][3])}（{bars[-1][0]}，{mark}）")
    computed = signals(rules, root)
    if computed is None:
        return lines + ["策略與選股條件計算失敗"]
    for rule, res in zip(rules["strategy"], computed["strategy"]):
        bars = res.get("bars")
        now = f"{ACT.get(bars[-1]['act'], '無訊號')}（{bars[-1]['d']}）" if bars else res.get("error", "查無行情資料")
        lines.append(f"{label(rule['sym'], names)}｜{res.get('label') or rule['key']}：{now}")
    for rule, res in zip(rules["screen"], computed["screen"]):
        lines.append(f"選股「{rule['name']}」符合 {len(res['members'])} 檔：{listed(res['members'], names, 8)}")
    return lines


# ------------------------------------------------------------- 發送 ----

def send_email(subject, body, env, smtp_factory=smtplib.SMTP_SSL):
    """回傳 SENT / SKIPPED / FAILED。例外只回報類別，避免訊息帶出帳號或收件人。"""
    user = (env.get("ALERT_EMAIL_USER") or "").strip()
    password = (env.get("ALERT_EMAIL_PASSWORD") or "").replace(" ", "")
    if not user or not password:
        return "SKIPPED"
    msg = EmailMessage()
    msg["Subject"], msg["From"] = subject, user
    msg["To"] = (env.get("ALERT_EMAIL_TO") or "").strip() or user
    msg.set_content(body)
    try:
        host = (env.get("ALERT_SMTP_HOST") or "").strip() or "smtp.gmail.com"
        with smtp_factory(host, 465, timeout=30) as smtp:
            smtp.login(user, password)
            smtp.send_message(msg)
        return "SENT"
    except Exception as exc:  # noqa: BLE001
        print(f"::warning::Email 發送失敗（{type(exc).__name__}）")
        return "FAILED"


def send_telegram(body, env):
    result = telegram_notify.send(body, config=telegram_notify.load_config(env))
    if result.status == "FAILED":
        print(f"::warning::Telegram 發送失敗（{telegram_notify.mask_secret(result.detail)}）")
    return result.status


def deliver(title, lines, env):
    body = "\n\n".join([title, *lines, SITE_NOTE])
    results = {"telegram": send_telegram(body, env), "email": send_email(title, body, env)}
    print("發送結果：" + "、".join(f"{k}={v}" for k, v in results.items()))
    return results


def _read_state(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def run(argv=None, env=None, root=ROOT):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--state", help="已通知紀錄（JSON）")
    ap.add_argument("--test", action="store_true", help="寄出目前狀態，不更新紀錄")
    ap.add_argument("--dry-run", action="store_true", help="不發送、不更新紀錄")
    args = ap.parse_args(argv)
    env = os.environ if env is None else env

    text = (env.get("ALERT_RULES") or "").strip()
    if not text:
        print("未設定 ALERT_RULES，略過示警")
        return 0
    try:
        rules = parse_rules(text)
    except RulesError as exc:
        print("::warning::ALERT_RULES 無法解讀，未檢查任何條件")
        if not args.dry_run:
            deliver("⚠️ MKLAB-STOCK 示警設定有誤", [str(exc)], env)
        return 0
    print(f"讀到到價 {len(rules['price'])}、策略 {len(rules['strategy'])}、選股 {len(rules['screen'])} 條條件")

    if args.test:
        results = deliver("🧪 MKLAB-STOCK 示警測試", status_lines(rules, root=root) or ["目前沒有任何條件"], env)
        return 0 if "SENT" in results.values() and "FAILED" not in results.values() else 1

    state = _read_state(args.state) if args.state else {}
    lines, new_state = evaluate_all(rules, state, root=root)
    print(f"要發送的段落：{len(lines)}")
    if args.dry_run:
        return 0
    if lines and "SENT" not in deliver("🔔 MKLAB-STOCK 示警", lines, env).values():
        print("::warning::沒有任何管道送達，保留原紀錄，下次更新再試")
        return 0
    if args.state:
        Path(args.state).write_text(json.dumps(new_state, separators=(",", ":")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(run())
