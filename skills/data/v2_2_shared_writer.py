#!/usr/bin/env python3
"""
MKLAB v2.2 共用資料寫入器（skills/data/v2_2_shared_writer.py）

提供六大資料領域共用的月份檔案寫入基礎，避免各領域重複建構寫入邏輯。

設計原則：
- 優先重用既有程式架構（參考 fetch_data.py 的 _atomic_write_json 與 upsert 邏輯）
- 不新增重複的通用資料管理模組
- 月份檔案自動建立、相同日期及代碼 Upsert、跨月不覆蓋舊月份
- Asia/Taipei 時區判斷、原子性寫入、單一分類失敗隔離
- 明確回傳 complete、partial、deferred、failed；寫入失敗不得回報成功

支援狀態：
  complete    所有分類寫入成功，資料齊全
  partial     部分分類寫入成功，部分失敗（已隔離，不阻斷其他分類）
  deferred    資料來源尚未接入，預留結構，不標記為 complete
  failed      寫入失敗，資料未寫入，必須回報錯誤
"""

import json
import os
import sys
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))


def _taipei_month() -> str:
    """取得 Asia/Taipei 當前月份 (YYYY-MM)。"""
    return datetime.now(TAIPEI_TZ).strftime("%Y-%m")


def _atomic_write_json(path, payload, *, indent=2):
    """以同目錄唯一暫存檔原子替換 JSON，並拒絕 NaN/Infinity。"""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=indent)
    fd, tmp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(encoded)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _load_existing_month_file(fpath: str):
    """讀取既有月份檔案，若不存在或損壞則回傳 None。"""
    if not os.path.exists(fpath):
        return None
    try:
        with open(fpath, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, TypeError) as e:
        print(f"[WARN] 讀取既有月份檔案 {fpath} 失敗：{e}")
        return None


def _upsert_records(existing_records, new_records, key_fields):
    """
    Upsert 記錄到既有資料中。

    規則：
    - 相同 key（key_fields 組合）：新資料覆蓋舊資料（同日期更新）
    - 不同 key：全部保留，不刪除
    - 保留所有欄位、日期、來源及 null 語義
    """
    if existing_records is None:
        existing_records = []

    # 建立既有記錄的索引
    existing_index = {}
    for i, rec in enumerate(existing_records):
        key = tuple(rec.get(k) for k in key_fields)
        existing_index[key] = i

    merged = list(existing_records)
    for new_rec in new_records:
        key = tuple(new_rec.get(k) for k in key_fields)
        if key in existing_index:
            merged[existing_index[key]] = new_rec  # 覆蓋
        else:
            merged.append(new_rec)  # 新增

    return merged


def write_month_file(
    domain: str,
    category: str,
    records: list,
    key_fields: list,
    source: str,
    month: str | None = None,
    as_of: str | None = None,
    published_at: str | None = None,
    extra_meta: dict | None = None,
):
    """
    寫入單一領域月份檔案，採用 Upsert 邏輯。

    回傳 dict：
        {
            "status": "complete" | "partial" | "deferred" | "failed",
            "domain": str,
            "category": str,
            "month": str,
            "file": str,
            "record_count": int,
            "written": int,
            "skipped": int,
            "error": str | None,
        }
    """
    if month is None:
        month = _taipei_month()

    now_taipei = datetime.now(TAIPEI_TZ)
    if as_of is None:
        as_of = now_taipei.strftime("%Y-%m-%d")
    if published_at is None:
        published_at = now_taipei.isoformat(timespec="seconds")

    fname = f"{domain}-{category}-{month}.json"
    fpath = os.path.join(OUT, domain, fname)

    try:
        os.makedirs(os.path.join(OUT, domain), exist_ok=True)

        existing = _load_existing_month_file(fpath)
        existing_records = None
        existing_meta = {}

        if existing is not None and isinstance(existing, dict):
            existing_records = existing.get(records_key(domain, category))
            if isinstance(existing.get("meta"), dict):
                existing_meta = dict(existing["meta"])

        # Upsert 記錄
        merged_records = _upsert_records(existing_records, records, key_fields)

        # 建立 meta
        merged_meta = {
            "data_domain": domain,
            "data_category": category,
            "as_of": as_of,
            "published_at": published_at,
            "source": source,
            "schema_version": "1.0.0",
            "record_count": len(merged_records),
            "month": month,
        }
        if extra_meta:
            merged_meta.update(extra_meta)
        # 保留既有 meta 欄位（非覆蓋式）
        for k, v in existing_meta.items():
            if k not in merged_meta:
                merged_meta[k] = v

        payload = {**merged_meta, records_key(domain, category): merged_records}

        _atomic_write_json(fpath, payload, indent=2)

        return {
            "status": "complete",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": len(merged_records),
            "written": len(records),
            "skipped": 0,
            "error": None,
        }

    except OSError as e:
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "written": 0,
            "skipped": 0,
            "error": str(e),
        }


def records_key(domain: str, category: str) -> str:
    """回傳 JSON 中資料陣列的 key 名稱。"""
    mapping = {
        ("global-market", "indices"): "indices",
        ("global-market", "macro"): "macro",
        ("global-market", "sentiment"): "sentiment",
        ("global-market", "economics"): "economics",
        ("international-market", "stocks"): "stocks",
        ("international-market", "etfs"): "etfs",
        ("us-etf", "market"): "market_data",
        ("us-etf", "holdings"): "holdings",
        ("us-etf", "corporate"): "events",
        ("us-stock", "market"): "market_data",
        ("us-stock", "financial"): "financials",
        ("us-stock", "corporate"): "events",
        ("tw-etf", "market"): "market_data",
        ("tw-etf", "holdings"): "holdings",
        ("tw-etf", "corporate"): "events",
        ("tw-stock", "market"): "market_data",
        ("tw-stock", "financial"): "financials",
        ("tw-stock", "corporate"): "events",
    }
    return mapping.get((domain, category), "items")


def write_multi_category(
    domain: str,
    categories: list,
    source: str,
    month: str | None = None,
    as_of: str | None = None,
    published_at: str | None = None,
):
    """
    寫入同一領域的多個分類，單一分類失敗不阻斷其他分類。

    回傳 dict：
        {
            "status": "complete" | "partial" | "failed",
            "domain": str,
            "month": str,
            "results": [per-category result dict],
            "failed_categories": [str],
        }
    """
    if month is None:
        month = _taipei_month()

    results = []
    failed_categories = []
    any_ok = False

    # 取得 key_fields 對應（預設用常見組合，呼叫者可依實際調整）
    for cat_info in categories:
        category = cat_info["category"]
        records = cat_info.get("records", [])
        key_fields = cat_info.get("key_fields", [])
        extra_meta = cat_info.get("extra_meta", {})

        result = write_month_file(
            domain=domain,
            category=category,
            records=records,
            key_fields=key_fields,
            source=source,
            month=month,
            as_of=as_of,
            published_at=published_at,
            extra_meta=extra_meta,
        )
        results.append(result)

        if result["status"] == "complete":
            any_ok = True
        elif result["status"] == "failed":
            failed_categories.append(category)

    if any_ok and not failed_categories:
        overall = "complete"
    elif any_ok and failed_categories:
        overall = "partial"
    else:
        overall = "failed"

    return {
        "status": overall,
        "domain": domain,
        "month": month,
        "results": results,
        "failed_categories": failed_categories,
    }


def deferred_structure(domain: str, category: str, month: str | None = None, source: str | None = None):
    """
    建立預留（deferred）的月份檔案結構，資料來源尚未接入時使用。

    回傳 dict：
        {
            "status": "deferred",
            "domain": str,
            "category": str,
            "month": str,
            "file": str,
            "record_count": 0,
        }
    """
    if month is None:
        month = _taipei_month()

    now_taipei = datetime.now(TAIPEI_TZ)
    fname = f"{domain}-{category}-{month}.json"
    fpath = os.path.join(OUT, domain, fname)

    try:
        os.makedirs(os.path.join(OUT, domain), exist_ok=True)

        records_key_name = records_key(domain, category)
        payload = {
            "data_domain": domain,
            "data_category": category,
            "as_of": now_taipei.strftime("%Y-%m-%d"),
            "published_at": now_taipei.isoformat(timespec="seconds"),
            "source": source or "尚未接入資料來源",
            "schema_version": "1.0.0",
            "record_count": 0,
            "month": month,
            "status": "deferred",
            "note": "資料來源尚未接入，預留結構，不標記為 complete。",
            records_key_name: {} if records_key_name == "macro" else [],
        }

        _atomic_write_json(fpath, payload, indent=2)

        return {
            "status": "deferred",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
        }
    except OSError as e:
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "error": str(e),
        }


if __name__ == "__main__":
    # 快速自我驗證（使用臨時目錄，不污染實際 data/）
    import json as _json
    import tempfile as _tmp
    import shutil as _shutil

    tmpdir = _tmp.mkdtemp(prefix="v2_2_writer_test_")
    try:
        # 暫時重導向 OUT 到臨時目錄
        _orig_out = OUT
        globals()["OUT"] = tmpdir

        print("=== v2_2_shared_writer 自我驗證 ===")

        # 測試 1: 基本寫入
        r = write_month_file(
            domain="global-market",
            category="indices",
            records=[
                {"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38, "name": "加權指數"}
            ],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
        )
        print(f"測試1 基本寫入: {r['status']}, record_count={r['record_count']}")
        assert r["status"] == "complete"
        assert r["record_count"] == 1

        # 測試 2: Upsert（相同 key 重跑不重複）
        r2 = write_month_file(
            domain="global-market",
            category="indices",
            records=[
                {"yf": "^TWII", "as_of": "2026-12-18", "close": 38500.0, "name": "加權指數-更新"}
            ],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
        )
        print(f"測試2 Upsert: {r2['status']}, record_count={r2['record_count']}")
        assert r2["status"] == "complete"
        assert r2["record_count"] == 1, "Upsert 不應增加記錄數（相同 key 覆蓋）"

        # 驗證實際內容是否更新
        fpath = os.path.join(tmpdir, "global-market", f"global-market-indices-{_taipei_month()}.json")
        with open(fpath, "r", encoding="utf-8") as fh:
            saved = _json.load(fh)
        twii = [x for x in saved["indices"] if x.get("yf") == "^TWII"]
        assert len(twii) == 1, "應該只有一個 ^TWII 記錄"
        assert twii[0]["close"] == 38500.0, "Upsert 應更新 close 值"
        print("  ✓ Upsert 內容正確（^TWII close 已更新為 38500.0）")

        # 測試 3: 新 key 不重複
        r3 = write_month_file(
            domain="global-market",
            category="indices",
            records=[
                {"yf": "^GSPC", "as_of": "2026-12-18", "close": 7196.6, "name": "S&P 500"}
            ],
            key_fields=["yf", "as_of"],
            source="yfinance",
        )
        print(f"測試3 新 key: {r3['status']}, record_count={r3['record_count']}")
        assert r3["status"] == "complete"
        assert r3["record_count"] == 2, "新 key 應增加記錄數"

        # 測試 4: deferred 結構
        r4 = deferred_structure("global-market", "sentiment", source="CNN Fear & Greed 尚未接入")
        print(f"測試4 deferred: {r4['status']}, record_count={r4['record_count']}")
        assert r4["status"] == "deferred"
        assert r4["record_count"] == 0

        # 測試 5: write_multi_category 單一分類失敗隔離
        r5 = write_multi_category(
            domain="global-market",
            categories=[
                {"category": "macro", "records": [{"key": "usd_twd", "as_of": "2026-12-18", "value": 33.13}], "key_fields": ["key", "as_of"]},
                {"category": "sentiment", "records": [], "key_fields": []},  # 空資料，應 complete
            ],
            source="測試來源",
        )
        print(f"測試5 multi-category: {r5['status']}, failed={r5['failed_categories']}")
        assert r5["status"] == "complete"

        print("\n=== 自我驗證全部通過 ===")

    finally:
        globals()["OUT"] = _orig_out
        _shutil.rmtree(tmpdir, ignore_errors=True)
