#!/usr/bin/env python3
"""美國總經：FOMC 利率決議與 CPI → data/global-market/{fomc,cpi}/，下次時間 → data/reference/us-macro-calendar.json

來源都是官方、免金鑰：
- 聯準會：會議行事曆（fomccalendars.htm）與每次會議的聲明頁。
- 美國勞工統計局（BLS）：公開 API v1。年增率用未季調指數、月增率用季調指數，由指數換算並四捨五入到 0.1，與新聞稿算法相同。
  官方沒有公布的月份（例如 2025-10）指數是「-」，相關的年增、月增率一律留空，不補值。
BLS 官網擋 GitHub 讀取公布時程，因此 CPI 公布時間人工登記在 us-macro-calendar.json 的 cpi；用完前 QA 會警告。
解析結果有任何疑慮就中止，保留既有檔案。

用法：python skills/data/fetch_us_macro.py
"""
import datetime as dt
import html
import json
import os
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_months  # noqa: E402
import rolling_month  # noqa: E402
import v2_2_shared_writer as writer  # noqa: E402

FED = "https://www.federalreserve.gov"
FOMC_SOURCE = f"美國聯準會 FOMC 會議行事曆與聲明（{FED}/monetarypolicy/fomccalendars.htm）"
BLS_API = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
CPI_SOURCE = f"美國勞工統計局 CPI-U（{BLS_API}）"
HEADERS = {"User-Agent": "mklab-stock-updater/1.0"}
NEW_YORK = ZoneInfo("America/New_York")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
KEEP_MEETINGS = 10
KEEP_MONTHS = 13
# 代號 → (未季調系列, 季調系列)；分項只顯示年增率，不抓季調
CPI_SERIES = {
    "us_cpi": ("CUUR0000SA0", "CUSR0000SA0"),
    "us_cpi_core": ("CUUR0000SA0L1E", "CUSR0000SA0L1E"),
    "us_cpi_energy": ("CUUR0000SA0E", None),
    "us_cpi_food": ("CUUR0000SAF1", None),
    "us_cpi_shelter": ("CUUR0000SAH1", None),
    "us_cpi_transport_services": ("CUUR0000SAS4", None),
    "us_cpi_medical_services": ("CUUR0000SAM2", None),
    "us_cpi_apparel": ("CUUR0000SAA", None),
    "us_cpi_new_vehicles": ("CUUR0000SETA01", None),
    "us_cpi_used_vehicles": ("CUUR0000SETA02", None),
}
CPI_REQUIRED = ("us_cpi", "us_cpi_core")


def calendar_path():
    return os.path.join(writer.OUT, "reference", "us-macro-calendar.json")


def load_calendar():
    with open(calendar_path(), encoding="utf-8") as f:
        return json.load(f)


def taipei_time(day, hour, minute=0):
    """美東當地時間 → 台灣時間 YYYY-MM-DDTHH:MM+08:00（自動處理夏令時間）。"""
    moment = dt.datetime.combine(day, dt.time(hour, minute), tzinfo=NEW_YORK)
    return moment.astimezone(market_months.TAIPEI).isoformat(timespec="minutes")


# ---------- FOMC ----------

def plain_text(page):
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", page))
    return re.sub(r"\s+", " ", re.sub("[\u2010-\u2015\u2212]", "-", text))


def parse_calendar(page):
    """會議行事曆 → (已有聲明的會議日 [date], 會議 [{start, end, projections}])，依日期排序。"""
    statements, meetings = set(), []
    parts = re.split(r"(\d{4}) FOMC Meetings", page)
    for year, body in zip(map(int, parts[1::2]), parts[2::2]):
        for block in re.split(r'fomc-meeting__month', body)[1:]:
            names = re.search(r"<strong>([A-Za-z/ ]+)</strong>", block)
            days = re.search(r'fomc-meeting__date[^>]*>\s*(\d{1,2})(?:-(\d{1,2}))?(\*?)\s*([^<]*)<', block)
            if not names or not days:
                raise ValueError(f"{year} 年會議行事曆格式改變")
            link = re.search(r"Statement:</strong>.*?/monetary(\d{8})a\.htm", block, re.S)
            if link:
                statements.add(dt.datetime.strptime(link[1], "%Y%m%d").date())
            if days[4].strip() or not days[2]:
                continue  # 書面表決、臨時會議不是排定的兩天會議
            months = [next(i for i, m in enumerate(MONTHS, 1) if m.startswith(n.strip()[:3]))
                      for n in names[1].split("/")]
            meetings.append({"start": dt.date(year, months[0], int(days[1])).isoformat(),
                             "end": dt.date(year, months[-1], int(days[2])).isoformat(),
                             "projections": bool(days[3])})
    meetings.sort(key=lambda m: m["end"])
    if not statements or not meetings:
        raise ValueError("會議行事曆讀不到會議或聲明")
    for m in meetings:
        if (dt.date.fromisoformat(m["end"]) - dt.date.fromisoformat(m["start"])).days != 1:
            raise ValueError(f"會議日期不合理：{m}")
    return sorted(statements), meetings


def percent(text):
    """聲明的利率寫法「3-3/4」「4」「1/4」→ 小數。"""
    m = re.fullmatch(r"(?:(\d+)-)?(\d+)/(\d+)|(\d+)", text)
    if not m:
        raise ValueError(f"無法解析利率「{text}」")
    return float(m[4]) if m[4] else int(m[1] or 0) + int(m[2]) / int(m[3])


def parse_dissent(text):
    """「Voting against … were」之後的文字 → [([姓氏], 主張)]；看不懂主張時只寫「反對」。"""
    groups = []
    for part in re.split(r"; and |; ", text):
        who, _, view = part.partition(", who ")
        move = re.match(r"preferred to (raise|lower) the target range for the federal funds rate by (\S+) percentage point", view)
        if move:
            stance = f"主張{'升息' if move[1] == 'raise' else '降息'} {percent(move[2]) / 0.25:g} 碼"
        elif re.match(r"preferred (?:no change to|to maintain) the target range", view):
            stance = "主張維持利率"
        else:
            stance = "反對"
        groups.append(([name.split()[-1] for name in re.split(r",? and |, ", who) if name.strip()], stance))
    return groups


def parse_statement(page, day):
    """聲明頁 → 一列決議；讀不到利率決定或票數時拋出 ValueError。"""
    text = plain_text(page)
    rate = r"(\d+(?:-\d+/\d+)?|\d+/\d+)"
    m = re.search(r"Committee decided to (maintain|raise|lower|increase|decrease|reduce) the target range for the federal funds rate "
                  rf"(?:by {rate} percentage points? to|at) {rate} to {rate} percent", text)
    if not m:
        raise ValueError(f"{day} 的聲明讀不到利率決定")
    lower, upper = percent(m[3]), percent(m[4])
    change = 0.0 if m[1] == "maintain" else percent(m[2] or "") * (1 if m[1] in ("raise", "increase") else -1)
    against = re.search(r"Voting against [^.]*? (?:was|were) (.+?)\.? (?:For media inquiries|Implementation Note|Last Update)", text)
    groups = parse_dissent(against[1]) if against else []
    named = sum(len(names) for names, _ in groups)
    vote = re.search(r"by an? (\d+) ?- ?(\d+) vote", text)
    if vote:
        votes_for, votes_against = int(vote[1]), int(vote[2])
    else:  # 2026 年 6 月以前的聲明沒有寫票數，由名單計算
        voters = re.search(r"Voting for the monetary policy action were (.+?)\. (?:Voting against|For media|Implementation)", text)
        if not voters:
            raise ValueError(f"{day} 的聲明讀不到票數")
        votes_for, votes_against = len(voters[1].split(";")), named
    # 姓名與票數對不上時只留票數，不寫可能錯誤的說明
    dissent = "；".join(f"{'、'.join(names)} {stance}" for names, stance in groups) if groups and named == votes_against else None
    row = {"symbol": "us_fomc", "date": day.isoformat(), "lower": lower, "upper": upper, "change": change,
           "votes_for": votes_for, "votes_against": votes_against, "dissent": dissent}
    check_meetings([row])
    return row


def check_meetings(rows):
    """決議的一致性：區間寬度 0.25、票數合理、前後兩次的利率相接；不符時拋出 ValueError。QA 也用這一份。"""
    for r in rows:
        if abs(r["upper"] - r["lower"] - 0.25) > 1e-9 or not 0 <= r["lower"] < 20 or r["change"] * 4 % 1:
            raise ValueError(f"FOMC {r['date']} 的利率區間不合理：{r['lower']}～{r['upper']}，變動 {r['change']}")
        if not 7 <= r["votes_for"] + r["votes_against"] <= 12 or r["votes_for"] <= r["votes_against"]:
            raise ValueError(f"FOMC {r['date']} 的票數不合理：{r['votes_for']} 比 {r['votes_against']}")
    for older, newer in zip(rows, rows[1:]):
        if newer["date"] <= older["date"] or abs(older["upper"] + newer["change"] - newer["upper"]) > 1e-9:
            raise ValueError(f"FOMC {newer['date']} 的利率與前一次 {older['date']} 接不起來")


def get_text(url):
    reply = requests.get(url, headers=HEADERS, timeout=60)
    reply.raise_for_status()
    return reply.content.decode("utf-8")


def fetch_fomc(known):
    """known 是已存的決議；聲明不會事後修改，已存的不重抓。回傳 (決議列, 會議)。"""
    statements, meetings = parse_calendar(get_text(f"{FED}/monetarypolicy/fomccalendars.htm"))
    saved = {r["date"]: r for r in known}
    rows = [saved.get(day.isoformat()) or
            parse_statement(get_text(f"{FED}/newsevents/pressreleases/monetary{day:%Y%m%d}a.htm"), day)
            for day in statements[-KEEP_MEETINGS:]]
    check_meetings(rows)
    return rows, meetings


def save_meetings(meetings, now):
    """今年起的會議寫入行事曆；內容沒變時不改檔。"""
    doc = load_calendar()
    fomc = [{**m, "at": taipei_time(dt.date.fromisoformat(m["end"]), 14)}
            for m in meetings if m["end"][:4] >= now.strftime("%Y")]
    if not fomc:
        raise ValueError("會議行事曆沒有今年的會議")
    if doc["fomc"] == fomc:
        return "unchanged"
    doc["fomc"] = fomc
    writer.atomic_write_json(calendar_path(), doc)
    return "complete"


def update_fomc(now):
    known = known_rows("fomc", now)
    rows, meetings = fetch_fomc(known)
    status = rolling_month.save("fomc", rows, source=FOMC_SOURCE, now=now, note="date 為決議日（美國日期），利率為目標區間。")
    save_meetings(meetings, now)
    last = rows[-1]
    print(f"[us-macro] FOMC {status}：最新 {last['date']} {last['lower']:.2f}～{last['upper']:.2f}%")
    return status


# ---------- CPI ----------

def rate(new, old):
    """兩個指數 → 變動率（%，小數 1 位，四捨五入）；任一缺值回傳 None。"""
    if new is None or old is None:
        return None
    value = (Decimal(new) / Decimal(old) - 1) * 100
    return float(value.quantize(Decimal("0.1"), ROUND_HALF_UP)) + 0.0


def parse_bls(doc):
    """BLS API 回應 → {系列: {YYYY-MM: 指數字串或 None}}。"""
    if doc.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(f"BLS API 未回傳資料：{doc.get('message')}")
    found = {}
    for series in doc["Results"]["series"]:
        found[series["seriesID"]] = {
            f"{d['year']}-{d['period'][1:]}": None if d["value"].strip() == "-" else str(Decimal(d["value"].replace(",", "")))
            for d in series["data"] if re.fullmatch(r"M(0[1-9]|1[0-2])", d["period"])}
    return found


def shift(month, back):
    n = int(month[:4]) * 12 + int(month[5:]) - 1 - back
    return f"{n // 12}-{n % 12 + 1:02d}"


def build_cpi(found):
    """最近 13 個月的 [{symbol, date, index, yoy, mom}]，依月份、代號排序。"""
    need = [s for pair in CPI_SERIES.values() for s in pair if s]
    lacking = [s for s in need if not found.get(s)]
    if lacking:
        raise ValueError(f"BLS 缺少系列：{lacking}")
    latest = max(found["CUUR0000SA0"])
    behind = [s for s in need if max(found[s]) != latest or found[s][latest] is None]
    if behind:
        raise ValueError(f"最新月份 {latest} 尚未齊全：{behind}")
    rows = []
    for back in range(KEEP_MONTHS - 1, -1, -1):
        month = shift(latest, back)
        for symbol, (raw, adjusted) in CPI_SERIES.items():
            index, sa = found[raw], found.get(adjusted) or {}
            if month not in index or shift(month, 12) not in index:
                raise ValueError(f"{raw} 缺少 {month} 或前一年同月")
            rows.append({"symbol": symbol, "date": f"{month}-01",
                         "index": None if index[month] is None else float(index[month]),
                         "yoy": rate(index[month], index[shift(month, 12)]),
                         "mom": rate(sa.get(month), sa.get(shift(month, 1)))})
    check_cpi(rows)
    return rows


def check_cpi(rows):
    """CPI 的一致性：每月各項齊全、月份連續、最新年增率可由存檔指數重算；不符時拋出 ValueError。QA 也用這一份。"""
    by_month = {}
    for r in rows:
        by_month.setdefault(r["date"][:7], {})[r["symbol"]] = r
    months = sorted(by_month)
    if [shift(months[-1], i) for i in range(len(months) - 1, -1, -1)] != months or len(rows) != len(months) * len(CPI_SERIES):
        raise ValueError(f"CPI 月份不連續或項目不齊：{months[:1]}～{months[-1:]}")
    if any(set(items) != set(CPI_SERIES) for items in by_month.values()):
        raise ValueError("CPI 項目與設定不符")
    for month, items in by_month.items():
        before = by_month.get(shift(month, 12))
        for symbol, r in items.items():
            limit = 15 if symbol in CPI_REQUIRED else 100
            if any(r[k] is not None and abs(r[k]) > limit for k in ("yoy", "mom")) or (r["index"] or 1) <= 0:
                raise ValueError(f"{symbol} {month} 的數值不合理：{r}")
            if before and rate(*(None if x["index"] is None else str(x["index"]) for x in (r, before[symbol]))) != r["yoy"]:
                raise ValueError(f"{symbol} {month} 的年增率與指數不符")
    if any(by_month[months[-1]][s]["yoy"] is None and by_month[months[-1]][s]["index"] is None for s in CPI_REQUIRED):
        raise ValueError(f"CPI 最新月份 {months[-1]} 沒有指數")


def cpi_due(latest, calendar, now):
    """已登記的公布時間到了、而手上沒有該月數據時才查詢（BLS 免金鑰的每日次數有限）。時程用完時一律查詢。"""
    released = [c["month"] for c in calendar if dt.datetime.fromisoformat(c["at"]) <= now]
    if latest is None or not calendar or len(released) == len(calendar):
        return True
    return bool(released) and max(released) > latest


def update_cpi(now):
    known = known_rows("cpi", now)
    latest = known[-1]["date"][:7] if known else None
    if not cpi_due(latest, load_calendar()["cpi"], now):
        print(f"[us-macro] CPI 已是最新（{latest}），下次公布前不查詢")
        return "unchanged"
    series = [s for pair in CPI_SERIES.values() for s in pair if s]
    reply = requests.post(BLS_API, headers=HEADERS, timeout=60, json={
        "seriesid": series, "startyear": str(now.year - 3), "endyear": str(now.year)})
    reply.raise_for_status()
    rows = build_cpi(parse_bls(reply.json()))
    status = rolling_month.save("cpi", rows, source=CPI_SOURCE, now=now,
                                note="date 為資料所屬月份的第一天。yoy 為未季調年增率、mom 為季調月增率；官方沒有數據的月份為 null。")
    print(f"[us-macro] CPI {status}：最新 {rows[-1]['date'][:7]}")
    return status


# ---------- 共用 ----------

def known_rows(category, now):
    month = now.strftime("%Y-%m")
    return (rolling_month.load_rows(category, month)
            or rolling_month.load_rows(category, market_months.previous_month(month)))


def main(now=None):
    now = now or dt.datetime.now(market_months.TAIPEI)
    failed = False
    for name, update in (("FOMC", update_fomc), ("CPI", update_cpi)):
        try:
            failed |= update(now) == "failed"
        except (requests.RequestException, OSError, ValueError, KeyError, TypeError, ArithmeticError) as e:
            print(f"[us-macro] {name} 更新失敗，保留既有資料：{e}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
