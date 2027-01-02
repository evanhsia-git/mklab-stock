#!/usr/bin/env python3
"""Build the static GitHub Pages site and generate a public PBKDF2 verifier.

The verifier is not server-side access control. It only gates the download UI.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "data"))

import build_summary  # noqa: E402
import price_history
import stock_list  # noqa: E402
import valuation_history
import web_from_months  # noqa: E402

OUTPUT = Path(os.environ.get("PAGES_OUTPUT_DIR", ROOT.parent / (ROOT.name + "-pages-site"))).resolve()
ITERATIONS = 600_000
SALT_BYTES = 16
KEY_BYTES = 32
MIN_PASSWORD_LENGTH = 12
# Repository data that no page reads (checked 2026-12-22). A page that starts
# fetching one of these must remove it from this list first.
MARKET_CLOSES_START = "2025-08-01"  # 台股全市場快照的起始日
UNPUBLISHED_DATA = ("data/tmp", "data/prices", "data/us/kline", "data/raw", "data/history",
                    "data/tw-stock-twse/shareholders", "data/tw-stock-twse/valuation")



def _parse_audit_date(value: object) -> datetime:
    """Parse an ISO audit date/timestamp as Taipei-aware datetime."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing audit date")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo("Asia/Taipei"))
    return parsed


def build_audit_status(data_dir: Path, now: datetime | None = None,
                       max_age_days: int = 7) -> dict:
    """Build a conservative, build-time snapshot of database audit completeness."""
    built_at = now or datetime.now(ZoneInfo("Asia/Taipei"))
    if built_at.tzinfo is None:
        built_at = built_at.replace(tzinfo=ZoneInfo("Asia/Taipei"))
    result = {
        "schema_version": "1.0.0",
        "status": "unknown",
        "total": None,
        "open": None,
        "pending_verification": None,
        "resolved": None,
        "suspended": None,
        "deferred": None,
        "audit_cutoff": None,
        "generated_at": None,
        "audited_at": None,
        "built_at": built_at.isoformat(timespec="seconds"),
        "stale_after_days": max_age_days,
        "reason": "稽核資料尚未完成驗證",
    }
    try:
        gaps_doc = json.loads((data_dir / "gaps.json").read_text(encoding="utf-8"))
        coverage_doc = json.loads((data_dir / "coverage.json").read_text(encoding="utf-8"))
        if not isinstance(gaps_doc, dict) or not isinstance(gaps_doc.get("gaps"), list):
            raise ValueError("gaps.json schema mismatch")
        if not isinstance(coverage_doc, dict) or not isinstance(coverage_doc.get("coverage"), list):
            raise ValueError("coverage.json schema mismatch")
        if not coverage_doc["coverage"]:
            raise ValueError("coverage.json has no audit records")

        gap_cutoff = gaps_doc.get("audit_cutoff")
        coverage_cutoff = coverage_doc.get("audit_cutoff")
        if not isinstance(gap_cutoff, str) or gap_cutoff != coverage_cutoff:
            raise ValueError("audit cutoff mismatch")
        cutoff_at = _parse_audit_date(gap_cutoff)
        generated_at = _parse_audit_date(gaps_doc.get("generated_at"))
        audited_at = _parse_audit_date(coverage_doc.get("audited_at"))
        if cutoff_at.date() > built_at.date():
            raise ValueError("audit cutoff is in the future")
        if generated_at > built_at + timedelta(days=1) or audited_at > built_at + timedelta(days=1):
            raise ValueError("audit timestamp is in the future")

        counts = {"open": 0, "pending_verification": 0, "resolved": 0, "suspended": 0, "deferred": 0}
        for gap in gaps_doc["gaps"]:
            if not isinstance(gap, dict):
                raise ValueError("gap entry is not an object")
            status = str(gap.get("status") or "").strip().lower()
            if status not in counts:
                raise ValueError("unknown gap status")
            # 尚未證實的候選（status=open）算「待驗證」，不算「需要修復（已確認缺漏）」
            if status == "open" and str(gap.get("verification_status") or "").lower() in ("candidate", "pending_verification"):
                status = "pending_verification"
            counts[status] += 1

        result.update({
            "total": len(gaps_doc["gaps"]),
            **counts,
            "audit_cutoff": gap_cutoff,
            "generated_at": gaps_doc["generated_at"],
            "audited_at": coverage_doc["audited_at"],
        })
        age_days = (built_at.date() - cutoff_at.date()).days
        generated_age = built_at - max(generated_at, audited_at)
        if age_days > max_age_days or generated_age > timedelta(days=max_age_days):
            result.update(status="stale", reason=f"稽核資料超過 {max_age_days} 天未更新")
        elif counts["open"] or counts["pending_verification"] or counts["deferred"]:
            result.update(status="attention", reason="稽核完成，但仍有待處理、待驗證或暫緩項目")
        else:
            result.update(status="clear", reason="稽核完成，沒有未結案缺口")
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        result.update(status="unknown", reason="稽核資料缺失、格式錯誤或日期不一致")
    return result


# v2.2 六大領域目標檔案（使用者 2026-12-22 確認的樹狀圖）：領域 → (名稱, [(分類, 是否為月份檔)])
DOMAIN_FILES = {
    "global-market": ("P1 國際總體市場", [("indices", True), ("macro", True), ("alternatives", True)]),
    "international-market": ("P2 國際股票及 ETF", [("indices", True), ("stocks", True), ("etfs", True)]),
    **{domain: (label, [("info", False), ("market", True), (extra, True), ("corporate", True)])
       for domain, label, extra in (
           ("us-etf", "P3 美國 ETF", "holdings"), ("us-stock", "P4 美國個股", "financial"),
           ("tw-etf", "P5 台灣 ETF", "holdings"), ("tw-stock-twse", "P6 台灣上市個股", "financial"))},
}


def build_domain_status(data_dir: Path) -> list[dict]:
    """盤點六大領域目標檔案：以檔內實際筆數判定，不採信檔案自述的狀態。

    state：ready 有資料／empty 空殼／missing 尚未建立／invalid 無法讀取。"""
    domains = []
    for domain, (label, categories) in DOMAIN_FILES.items():
        prefix = "international" if domain == "international-market" else domain
        files = []
        for category, monthly in categories:
            base = f"{prefix}-{category}"
            folder = f"{domain}/{category}" if monthly else domain  # 月份檔依類別放子資料夾，info 在外層
            found = sorted((data_dir / folder).glob(f"{base}-[0-9][0-9][0-9][0-9]-[0-9][0-9].json"
                                                    if monthly else f"{base}.json"))
            entry = {"category": category, "state": "missing", "records": None, "as_of": None,
                     "path": f"data/{folder}/{base}{'-YYYY-MM' if monthly else ''}.json"}
            if found:
                entry["path"] = f"data/{folder}/{found[-1].name}"
                try:
                    doc = json.loads(found[-1].read_text(encoding="utf-8"))
                    rows = max((len(v) for k, v in doc.items()
                                if k not in ("meta", "columns", "symbols") and isinstance(v, (list, dict))),
                               default=0)
                    entry.update(state="ready" if rows else "empty", records=rows,
                                 as_of=str((doc.get("meta") or {}).get("as_of") or "")[:10] or None)
                except (OSError, UnicodeError, ValueError, AttributeError):
                    entry["state"] = "invalid"
            files.append(entry)
        domains.append({"domain": domain, "label": label, "files": files,
                        "ready": sum(f["state"] == "ready" for f in files), "total": len(files)})
    return domains


def write_audit_status(output_dir: Path) -> dict:
    """Write the build-time audit snapshot into the Pages data payload."""
    status = build_audit_status(ROOT / "data")
    status["domains"] = build_domain_status(ROOT / "data")
    target = output_dir / "data" / "build-audit-status.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return status


def ignore_unpublished(directory: str, names: list[str]) -> set[str]:
    """copytree filter: drop caches and the directories in UNPUBLISHED_DATA."""
    ignored = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")(directory, names)
    return ignored | {name for name in names if Path(directory, name) in
                      {ROOT / rel for rel in UNPUBLISHED_DATA}}


def tw_volume(root: Path) -> dict[str, dict[str, int]]:
    """台股各代號逐日成交量（股）：行情月份檔（官方成交股數）優先，沒有的日期取 data/history 快照與官方補充檔。示警也用這份。"""
    volume: dict[str, dict[str, int]] = {}
    extra = root / "data" / "reference" / "official-volume-supplement.json"
    if extra.is_file():
        doc = json.loads(extra.read_text(encoding="utf-8"))
        for sym, values in doc["stocks"].items():
            volume[sym] = {day: v for day, v in zip(doc["dates"], values) if v is not None}
    for path in (root / "data" / "history").glob("2*.json"):
        day = f"{path.stem[:4]}-{path.stem[4:6]}-{path.stem[6:8]}"
        for row in json.loads(path.read_text(encoding="utf-8")).get("stocks", []):
            if row.get("volume") is not None:
                volume.setdefault(row["stock_id"], {})[day] = int(row["volume"])
    for day, rows in stock_list.snapshots("2025-07-14", root).items():
        for sym, row in rows.items():
            if row.get("volume") is not None:
                volume.setdefault(sym, {})[day] = int(row["volume"])
    return volume


def add_tw_volume(output_dir: Path) -> int:
    """在網站輸出的 data/kline/*.json 每列末端加上成交量（股），供回測頁的成交量策略使用。

    儲存庫的 K 線檔不變。來源為 data/history 每日快照，快照沒有收錄的日期取官方補充檔；都沒有時為 null。
    """
    volume = tw_volume(ROOT)
    count = 0
    for path in (output_dir / "data" / "kline").glob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        if not doc.get("rows"):
            continue
        days = volume.get(path.stem, {})
        doc["fields"] = ["date", "open", "high", "low", "close", "volume"]
        doc["rows"] = [[*row[:5], days.get(row[0])] for row in doc["rows"]]
        path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        count += 1
    return count


def write_us_ohlc(output_dir: Path) -> int:
    """由年度股價檔產生美股逐檔日線 data/us/ohlc/{代號}.json，供回測頁使用。

    rows 與 data/kline/ 網站輸出同格式：[日期, 開, 高, 低, 收, 成交量]。
    只寫入網站輸出，不存進儲存庫。價格已含來源的分割還原，不含股息。
    """
    series: dict[str, dict[str, list]] = {}
    for path in sorted((ROOT / "data" / "prices" / "us").glob("*.json")):
        for sym, rows in json.loads(path.read_text(encoding="utf-8"))["stocks"].items():
            series.setdefault(sym, {}).update({r[0]: r[1:6] for r in rows if r[4]})
    target = output_dir / "data" / "us" / "ohlc"
    target.mkdir(parents=True, exist_ok=True)
    for sym, bars in series.items():
        rows = [[day, *(v and round(v, 4) for v in bars[day])] for day in sorted(bars)]
        # 來源只回溯還原最近一年；分割後，更早的列仍是舊股數基準，接縫處會出現倍數跳動，捨棄較早的部分
        try:
            window = json.loads((ROOT / "data" / "us" / "kline" / f"{sym}.json").read_text(encoding="utf-8"))["rows"]
            seam = next((i for i, r in enumerate(rows) if r[0] >= window[0][0]), 0)
        except (OSError, ValueError, KeyError, IndexError):
            seam = 0
        if seam and not 0.67 < rows[seam][4] / rows[seam - 1][4] < 1.5:
            rows = rows[seam:]
        if rows:
            (target / f"{sym}.json").write_text(
                json.dumps({"sym": sym, "asof": rows[-1][0], "currency": "USD", "rows": rows},
                           separators=(",", ":")), encoding="utf-8")
    return len(series)


def write_market_closes(output_dir: Path) -> dict[str, int]:
    """把各市場全部標的的收盤價整理成一檔 data/market-closes/{tw,us}.json，供強勢股輪動回測一次讀取。

    只寫入網站輸出。stocks 為 {代號: 與 dates 對齊的實際收盤價}，沒有成交的日期為 null；etf 列出 ETF 的代號；
    actions 為還原所需的事件，格式與個股檔相同。
    """
    try:
        names = {r["sym"]: r["name"] for r in stock_list.load(ROOT)["stocks"]}
    except (OSError, ValueError, KeyError):
        names = {}
    target = output_dir / "data" / "market-closes"
    target.mkdir(parents=True, exist_ok=True)
    counts = {}
    for market, domains in (("tw", ("tw-stock-twse", "tw-etf")), ("us", ("us-stock", "us-etf"))):
        closes, actions, etf = {}, {}, []
        for domain in domains:
            series = price_history.load_rows(domain, ROOT)
            found = {sym: {r[0]: r[4] for r in rows if r[0] >= MARKET_CLOSES_START} for sym, rows in series.items()}
            found = {sym: days for sym, days in found.items() if days}
            closes.update(found)
            actions.update((s, a) for s, a in price_history.load_actions(domain, series, ROOT).items() if s in found)
            if domain.endswith("etf"):
                etf = sorted(found)
        dates = sorted({day for days in closes.values() for day in days})
        doc = {
            "dates": dates, "etf": etf, "names": {s: names[s] for s in closes if s in names} if market == "tw" else {},
            "stocks": {s: [days.get(d) for d in dates] for s, days in sorted(closes.items())}, "actions": actions,
        }
        (target / f"{market}.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        counts[market] = len(closes)
    return counts


def build_admin_auth(password: str) -> dict:
    """Return the public verifier, or a disabled marker without a usable password."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return {"enabled": False}
    salt = secrets.token_bytes(SALT_BYTES)
    verifier = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, ITERATIONS, dklen=KEY_BYTES
    )
    return {
        "algorithm": "PBKDF2-HMAC-SHA256",
        "iterations": ITERATIONS,
        "salt": salt.hex(),
        "verifier": verifier.hex(),
    }


def main() -> None:
    # Optional: without a usable password only the admin download section is off.
    password = os.environ.get("ADMIN_PASSWORD", "")

    if OUTPUT == ROOT or ROOT in OUTPUT.parents:
        raise SystemExit("PAGES_OUTPUT_DIR must not be the repository root or a child of it.")

    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    OUTPUT.mkdir(parents=True)

    # Publish only the static website payload. Never copy repository tooling,
    # tests, plans, or CI configuration into the public Pages artifact.
    for item in ROOT.iterdir():
        if item.is_file() and item.suffix.lower() == ".html":
            shutil.copy2(item, OUTPUT / item.name)
        elif item.is_dir() and item.name in {"assets", "data", "vendor"}:
            shutil.copytree(item, OUTPUT / item.name, ignore=ignore_unpublished)
        elif item.is_file() and item.name in {"rss.xml", "robots.txt", "sitemap.xml", "CNAME", "app.webmanifest"}:
            shutil.copy2(item, OUTPUT / item.name)

    required = (
        OUTPUT / "index.html",
        OUTPUT / "app.webmanifest",
        OUTPUT / "mklab-stock-status.html",
        OUTPUT / "assets" / "css" / "mklab-theme.css",
        OUTPUT / "assets" / "js" / "mklab-core.js",
        OUTPUT / "assets" / "js" / "table-views.js",
        OUTPUT / "data" / "stocks.json",
    )
    missing = [str(path.relative_to(OUTPUT)) for path in required if not path.is_file()]
    if missing:
        raise SystemExit("Pages website payload is incomplete: " + ", ".join(missing))
    forbidden = ("scripts", "skills", "tests", "docs", ".github", *UNPUBLISHED_DATA)
    leaked = [name for name in forbidden if (OUTPUT / name).exists()]
    if leaked:
        raise SystemExit("Non-website repository content found in Pages output: " + ", ".join(leaked))

    print(f"TW daily volume added: {add_tw_volume(OUTPUT)} symbols.")
    print(f"US OHLC series: {write_us_ohlc(OUTPUT)} symbols.")
    print(f"Market closes: {write_market_closes(OUTPUT)}.")
    print(f"Per-symbol history: {price_history.write_site(OUTPUT, ROOT)}.")
    print(f"Summaries: {build_summary.write_site(str(OUTPUT))} files.")
    print(f"Valuation bands: {valuation_history.write_site(OUTPUT, str(ROOT))} symbols.")
    print(f"From month files: {web_from_months.write_site(OUTPUT, str(ROOT))}.")
    subprocess.run(["node", str(Path(__file__).with_name("build_strategy_signals.js")), str(OUTPUT)], check=True)
    audit_status = write_audit_status(OUTPUT)
    print(f"Build-time audit status: {audit_status['status']} ({audit_status['reason']}).")

    auth = build_admin_auth(password)
    auth_path = OUTPUT / "assets" / "admin-auth.json"
    auth_path.parent.mkdir(parents=True, exist_ok=True)
    auth_path.write_text(json.dumps(auth, separators=(",", ":")) + "\n", encoding="utf-8")
    (OUTPUT / ".nojekyll").touch()

    html = (OUTPUT / "mklab-stock-status.html").read_text(encoding="utf-8")
    if re.search(r"\bconst\s+ADMIN_PASSWORD\s*=", html):
        raise SystemExit("Build output unexpectedly contains a hard-coded ADMIN_PASSWORD.")
    if "assets/admin-auth.json" not in html:
        raise SystemExit("Status page does not load the generated verifier.")
    if auth.get("enabled") is False:
        reason = "is shorter than %d characters" % MIN_PASSWORD_LENGTH if password else "is not set"
        print(f"::warning::ADMIN_PASSWORD {reason}; the admin download section is disabled.")
        print(f"Built Pages site at {OUTPUT}; admin download section disabled.")
    else:
        print(f"Built Pages site at {OUTPUT}; generated salted verifier ({ITERATIONS} PBKDF2 iterations).")


if __name__ == "__main__":
    main()
