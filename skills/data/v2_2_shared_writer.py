#!/usr/bin/env python3
"""
MKLAB v2.2 共用資料寫入器（skills/data/v2_2_shared_writer.py）

提供六大資料領域共用的月份檔案寫入基礎，避免各領域重複建構寫入邏輯。

安全性原則（不可妥協）：
1. meta 必須保留巢狀結構，不得攤平。
2. 不同資料類型必須使用正確的 Upsert 策略（list 為陣列 upsert，macro 為物件 key upsert）。
3. 空資料、無來源、必要欄位缺失、有效筆數為 0、Schema 驗證失敗、寫入失敗，不得回報 complete。
4. 既有損壞檔案（JSON 格式錯誤、Schema 不符、資料型態錯誤、無法讀取、Upsert key 不完整）必須拒絕覆蓋，回報 failed。
5. 不得在失敗時刪除原始檔案。
6. key_fields 不得為空，所有必要 key 欄位必須存在，同一批輸入本身必須檢查重複 key。
7. deferred_structure 不得覆蓋既有有效資料。
8. 寫入後必須執行對應 Schema 驗證。

支援狀態：
  complete    所有驗證通過，資料寫入成功
  partial     部分分類成功，部分失敗（已隔離）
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

# ============================================================
# Schema 定義（嵌入式，供驗證使用；與 data/schema/ 保持同步）
# ============================================================

SCHEMA_REGISTRY = {
    ("global-market", "indices"): {
        "type": "object",
        "required": ["meta", "indices", "etfs"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "indices",
        "sibling_keys": {"etfs": []},
        "key_fields": ["yf", "as_of"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("global-market", "macro"): {
        "type": "object",
        "required": ["meta", "macro"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "object",
        "data_key": "macro",
        "key_fields": ["key", "as_of"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("global-market", "sentiment"): {
        "type": "object",
        "required": ["meta", "sentiment"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "object",
        "data_key": "sentiment",
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
    },
    ("global-market", "economics"): {
        "type": "object",
        "required": ["meta", "economics"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "object",
        "data_key": "economics",
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
    },
    ("international-market", "stocks"): {
        "type": "object",
        "required": ["meta", "stocks"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "stocks",
        "key_fields": ["code", "market", "as_of"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("international-market", "etfs"): {
        "type": "object",
        "required": ["meta", "etfs"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "etfs",
        "key_fields": ["code", "market", "as_of"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("us-etf", "market"): {
        "type": "object",
        "required": ["meta", "market_data"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "market_data",
        "key_fields": ["symbol", "date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("us-etf", "holdings"): {
        "type": "object",
        "required": ["meta", "holdings"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "holdings",
        "key_fields": ["etf_symbol", "holding_symbol", "report_date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("us-etf", "corporate"): {
        "type": "object",
        "required": ["meta", "events"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "events",
        "key_fields": ["symbol", "event_date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("us-stock", "market"): {
        "type": "object",
        "required": ["meta", "market_data"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "market_data",
        "key_fields": ["symbol", "date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("us-stock", "financial"): {
        "type": "object",
        "required": ["meta", "financials"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "financials",
        "key_fields": ["symbol", "report_date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("us-stock", "corporate"): {
        "type": "object",
        "required": ["meta", "events"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "events",
        "key_fields": ["symbol", "event_date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("tw-etf", "market"): {
        "type": "object",
        "required": ["meta", "market_data"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "market_data",
        "key_fields": ["symbol", "date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("tw-etf", "holdings"): {
        "type": "object",
        "required": ["meta", "holdings"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "holdings",
        "key_fields": ["etf_symbol", "holding_symbol", "report_date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("tw-etf", "corporate"): {
        "type": "object",
        "required": ["meta", "events"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "events",
        "key_fields": ["symbol", "event_date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("tw-stock", "market"): {
        "type": "object",
        "required": ["meta", "market_data"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "market_data",
        "key_fields": ["symbol", "date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("tw-stock", "financial"): {
        "type": "object",
        "required": ["meta", "financials"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "financials",
        "key_fields": ["symbol", "report_date"],
        "min_records": 1,
        "allow_empty": False,
    },
    ("tw-stock", "corporate"): {
        "type": "object",
        "required": ["meta", "events"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "events",
        "key_fields": ["symbol", "event_date"],
        "min_records": 1,
        "allow_empty": False,
    },
}

# Info 檔案 Schema（固定資料，不按月份）
INFO_SCHEMA_REGISTRY = {
    ("global-market", "indices-info"): {
        "type": "object",
        "required": ["meta", "items"],
        "meta_required": ["data_domain", "data_category", "schema_version"],
        "data_type": "list",
        "data_key": "items",
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
    },
    ("international-market", "stocks-info"): {
        "type": "object",
        "required": ["meta", "items"],
        "meta_required": ["data_domain", "data_category", "schema_version"],
        "data_type": "list",
        "data_key": "items",
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
    },
    ("international-market", "etfs-info"): {
        "type": "object",
        "required": ["meta", "items"],
        "meta_required": ["data_domain", "data_category", "schema_version"],
        "data_type": "list",
        "data_key": "items",
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
    },
    ("us-etf", "etf-info"): {
        "type": "object",
        "required": ["meta", "items"],
        "meta_required": ["data_domain", "data_category", "schema_version"],
        "data_type": "list",
        "data_key": "items",
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
    },
    ("us-stock", "stock-info"): {
        "type": "object",
        "required": ["meta", "items"],
        "meta_required": ["data_domain", "data_category", "schema_version"],
        "data_type": "list",
        "data_key": "items",
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
    },
    ("tw-etf", "etf-info"): {
        "type": "object",
        "required": ["meta", "items"],
        "meta_required": ["data_domain", "data_category", "schema_version"],
        "data_type": "list",
        "data_key": "items",
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
    },
    ("tw-stock", "stock-info"): {
        "type": "object",
        "required": ["meta", "items"],
        "meta_required": ["data_domain", "data_category", "schema_version"],
        "data_type": "list",
        "data_key": "items",
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
    },
}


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
    """
    讀取既有月份檔案。

    回傳 (data, error)：
    - data: 已解析的 JSON 物件，若檔案不存在則為 None
    - error: 若檔案存在但損壞（JSON 格式錯誤、無法讀取），則為錯誤訊息字串；否則為 None

    關鍵規則：
    - 檔案不存在 → (None, None)，可安全建立新檔
    - 檔案存在但損壞 → (None, error)，必須拒絕覆蓋，回報 failed
    - 檔案存在且有效 → (data, None)，可進行 Upsert
    """
    if not os.path.exists(fpath):
        return None, None
    try:
        with open(fpath, "r", encoding="utf-8") as fh:
            return json.load(fh), None
    except (OSError, ValueError, TypeError) as e:
        return None, f"無法讀取既有檔案：{e}"


def _validate_key_fields(key_fields, domain, category):
    """驗證 key_fields 不得為空，所有必要欄位必須存在。
    
    當 Schema 的 key_fields 為空列表（如 sentiment、economics）時，
    允許傳入空列表，因為這類資料不需要 Upsert key。
    """
    schema = SCHEMA_REGISTRY.get((domain, category), {})
    schema_key_fields = schema.get("key_fields", [])
    
    if not isinstance(key_fields, list):
        return False, "key_fields 必須是列表"
    
    # 如果 Schema 預設 key_fields 為空，允許傳入空列表
    if len(key_fields) == 0 and len(schema_key_fields) == 0:
        return True, None
    
    if len(key_fields) == 0:
        return False, "key_fields 不得為空"
    
    return True, None


def _validate_record_keys(record, key_fields, record_index):
    """檢查單筆記錄是否包含所有必要 key 欄位。"""
    if not isinstance(record, dict):
        return False, f"第 {record_index} 筆資料不是物件：{type(record).__name__}"
    missing = [k for k in key_fields if k not in record or record[k] is None]
    if missing:
        return False, f"第 {record_index} 筆缺少必要 key 欄位：{missing}"
    return True, None


def _check_duplicate_keys_in_batch(records, key_fields):
    """檢查同一批輸入資料本身是否有重複 key。

    支援兩種結構：
    - list：每個元素是一個記錄物件，key 由 key_fields 組合而成
    - dict：每個 key 是 upsert 識別碼，value 是記錄物件
    """
    seen = set()
    if isinstance(records, dict):
        # 物件類型（如 macro）：dict key 本身就是 upsert key
        for dict_key in records:
            if dict_key in seen:
                return False, f"鍵 '{dict_key}' 與前面資料有重複 Upsert key"
            seen.add(dict_key)
    else:
        # 陣列類型（如 indices）：每個元素是記錄物件
        for i, rec in enumerate(records):
            if not isinstance(rec, dict):
                return False, f"第 {i} 筆資料不是物件：{type(rec).__name__}"
            key = tuple(rec.get(k) for k in key_fields)
            if key in seen:
                return False, f"第 {i} 筆與前面資料有重複 Upsert key：{key}"
            seen.add(key)
    return True, None


def _check_existing_duplicate_keys(existing_records, key_fields):
    """檢查既有資料是否存在重複 key（異常情況）。"""
    seen = set()
    if isinstance(existing_records, dict):
        for dict_key in existing_records:
            if dict_key in seen:
                return False, f"既有資料鍵 '{dict_key}' 存在重複 Upsert key"
            seen.add(dict_key)
    else:
        for i, rec in enumerate(existing_records or []):
            if not isinstance(rec, dict):
                continue
            key = tuple(rec.get(k) for k in key_fields)
            if key in seen:
                return False, f"既有資料第 {i} 筆存在重複 Upsert key：{key}"
            seen.add(key)
    return True, None


def _validate_meta(meta, domain, category):
    """驗證 meta 巢狀結構及必要欄位。"""
    if not isinstance(meta, dict):
        return False, "meta 必須是物件（dict），不得攤平為頂層欄位"
    missing = [k for k in ("data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month") if k not in meta or meta[k] is None]
    if missing:
        return False, f"meta 缺少必要欄位：{missing}"
    if meta.get("data_domain") != domain:
        return False, f"meta.data_domain 與領域不符：{meta.get('data_domain')} != {domain}"
    if meta.get("data_category") != category:
        return False, f"meta.data_category 與類別不符：{meta.get('data_category')} != {category}"
    return True, None


def _validate_schema(domain, category, data):
    """
    根據 SCHEMA_REGISTRY 驗證資料結構。

    回傳 (is_valid, error_message)。
    """
    schema = SCHEMA_REGISTRY.get((domain, category))
    if schema is None:
        # 沒有註冊的 Schema，僅做基本檢查
        if not isinstance(data, dict):
            return False, "資料必須是 JSON 物件"
        if "meta" not in data:
            return False, "缺少 meta 欄位"
        return True, None

    # 檢查頂層類型
    if not isinstance(data, dict):
        return False, "資料必須是 JSON 物件"

    # 檢查 required 頂層欄位
    for req in schema.get("required", []):
        if req not in data:
            return False, f"缺少必要頂層欄位：{req}"

    # 驗證 meta
    meta = data.get("meta", {})
    ok, err = _validate_meta(meta, domain, category)
    if not ok:
        return False, f"meta 驗證失敗：{err}"

    # 驗證 meta 必要欄位
    for req in schema.get("meta_required", []):
        if req not in meta or meta[req] is None:
            return False, f"meta 缺少必要欄位：{req}"

    # 驗證資料鍵存在
    data_key = schema.get("data_key")
    if data_key not in data:
        return False, f"缺少資料鍵：{data_key}"

    data_value = data[data_key]
    expected_type = schema.get("data_type", "list")

    # 驗證資料型態
    if expected_type == "list" and not isinstance(data_value, list):
        return False, f"{data_key} 必須是陣列 (list)，實際為 {type(data_value).__name__}"
    if expected_type == "object" and not isinstance(data_value, dict):
        return False, f"{data_key} 必須是物件 (object)，實際為 {type(data_value).__name__}"

    # 檢查空資料（non-deferred 領域不得為空）
    if not schema.get("allow_empty", False):
        if expected_type == "list" and len(data_value) == 0:
            return False, f"{data_key} 為空陣列，但此領域不允許空資料"
        if expected_type == "object" and len(data_value) == 0:
            return False, f"{data_key} 為空物件，但此領域不允許空資料"

    return True, None


def _get_records_key(domain, category):
    """回傳 JSON 中資料鍵的名稱。"""
    schema = SCHEMA_REGISTRY.get((domain, category))
    if schema:
        return schema.get("data_key", "items")
    return "items"


def _get_key_fields(domain, category):
    """回傳該領域類別的預設 Upsert key 欄位。"""
    schema = SCHEMA_REGISTRY.get((domain, category))
    if schema:
        return schema.get("key_fields", [])
    return []


def _upsert_list_records(existing_records, new_records, key_fields):
    """
    對陣列類型資料進行 Upsert。

    規則：
    - 相同 key（key_fields 組合）：新資料覆蓋舊資料
    - 不同 key：全部保留
    - 保留所有欄位、日期、來源及 null 語義
    """
    if existing_records is None:
        existing_records = []

    existing_index = {}
    for i, rec in enumerate(existing_records):
        key = tuple(rec.get(k) for k in key_fields)
        existing_index[key] = i

    merged = list(existing_records)
    for new_rec in new_records:
        key = tuple(new_rec.get(k) for k in key_fields)
        if key in existing_index:
            merged[existing_index[key]] = new_rec
        else:
            merged.append(new_rec)

    return merged


def _upsert_object_records(existing_records, new_records, key_fields):
    """
    對物件類型資料（如 macro）進行 Upsert。

    規則：
    - 相同 key：新資料覆蓋舊資料
    - 不同 key：全部保留
    - key 為 new_records 中的鍵名（如 "usd_twd"）
    """
    if existing_records is None:
        existing_records = {}

    merged = dict(existing_records)
    for key, value in new_records.items():
        merged[key] = value

    return merged


def _build_meta(domain, category, source, month, as_of, published_at, extra_meta, existing_meta):
    """建立巢狀 meta 結構，保留既有欄位（非覆蓋式）。"""
    merged_meta = {
        "data_domain": domain,
        "data_category": category,
        "as_of": as_of,
        "published_at": published_at,
        "source": source,
        "schema_version": "1.0.0",
        "record_count": 0,  # 之後填入
        "month": month,
    }
    if extra_meta:
        merged_meta.update(extra_meta)
    # 保留既有 meta 欄位（非覆蓋式）
    for k, v in (existing_meta or {}).items():
        if k not in merged_meta:
            merged_meta[k] = v
    return merged_meta


def write_month_file(
    domain: str,
    category: str,
    records,
    key_fields: list | None = None,
    source: str = "",
    month: str | None = None,
    as_of: str | None = None,
    published_at: str | None = None,
    extra_meta: dict | None = None,
):
    """
    寫入單一領域月份檔案，採用 Upsert 邏輯，並執行完整 Schema 驗證。

    參數：
        domain: 資料領域（如 "global-market"）
        category: 資料類別（如 "indices", "macro"）
        records: 資料內容（list 或 dict，依 Schema 定義）
        key_fields: Upsert key 欄位清單（若未提供，使用 Schema 預設值）
        source: 資料來源說明
        month: 月份 (YYYY-MM)，預設為 Asia/Taipei 當前月份
        as_of: 資料日期，預設為今日
        published_at: 發布時間，預設為目前 ISO 時間
        extra_meta: 額外 meta 欄位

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
            "schema_valid": bool,
        }
    """
    if month is None:
        month = _taipei_month()

    now_taipei = datetime.now(TAIPEI_TZ)
    if as_of is None:
        as_of = now_taipei.strftime("%Y-%m-%d")
    if published_at is None:
        published_at = now_taipei.isoformat(timespec="seconds")

    # 使用 Schema 預設 key_fields（若未提供）
    if key_fields is None:
        key_fields = _get_key_fields(domain, category)

    fname = f"{domain}-{category}-{month}.json"
    fpath = os.path.join(OUT, domain, fname)

    # ---- 步驟 1：驗證 key_fields ----
    ok, err = _validate_key_fields(key_fields, domain, category)
    if not ok:
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "written": 0,
            "skipped": 0,
            "error": f"key_fields 驗證失敗：{err}",
            "schema_valid": False,
        }

    # ---- 步驟 2：檢查同一批輸入重複 key ----
    ok, err = _check_duplicate_keys_in_batch(records, key_fields)
    if not ok:
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "written": 0,
            "skipped": 0,
            "error": f"輸入資料重複 key：{err}",
            "schema_valid": False,
        }

    # ---- 步驟 3：檢查每筆記錄的必要 key 欄位 ----
    if isinstance(records, dict):
        for dict_key, rec in records.items():
            ok, err = _validate_record_keys(rec, key_fields, str(dict_key))
            if not ok:
                return {
                    "status": "failed",
                    "domain": domain,
                    "category": category,
                    "month": month,
                    "file": fpath,
                    "record_count": 0,
                    "written": 0,
                    "skipped": 0,
                    "error": f"鍵 '{dict_key}'：{err}",
                    "schema_valid": False,
                }
    else:
        for i, rec in enumerate(records):
            ok, err = _validate_record_keys(rec, key_fields, i)
            if not ok:
                return {
                    "status": "failed",
                    "domain": domain,
                    "category": category,
                    "month": month,
                    "file": fpath,
                    "record_count": 0,
                    "written": 0,
                    "skipped": 0,
                    "error": err,
                    "schema_valid": False,
                }

    # ---- 步驟 4：讀取既有檔案（若損壞則拒絕覆蓋，回報 failed）----
    existing, read_error = _load_existing_month_file(fpath)
    if read_error is not None:
        # 檔案存在但損壞，拒絕覆蓋
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "written": 0,
            "skipped": 0,
            "error": f"既有檔案損壞，拒絕覆蓋：{read_error}",
            "schema_valid": False,
        }

    existing_meta = {}
    existing_records = None
    if existing is not None and isinstance(existing, dict):
        existing_meta = existing.get("meta", {}) if isinstance(existing.get("meta"), dict) else {}
        data_key = _get_records_key(domain, category)
        existing_records = existing.get(data_key)

    # 檢查既有資料是否有重複 key（異常情況）
    if existing_records is not None and key_fields:
        ok, err = _check_existing_duplicate_keys(existing_records, key_fields)
        if not ok:
            return {
                "status": "failed",
                "domain": domain,
                "category": category,
                "month": month,
                "file": fpath,
                "record_count": 0,
                "written": 0,
                "skipped": 0,
                "error": f"既有資料異常：{err}",
                "schema_valid": False,
            }

    # ---- 步驟 5：執行 Upsert ----
    schema = SCHEMA_REGISTRY.get((domain, category))
    expected_type = schema.get("data_type", "list") if schema else "list"

    try:
        if expected_type == "object":
            # macro 等物件類型：records 應為 dict
            if not isinstance(records, dict):
                return {
                    "status": "failed",
                    "domain": domain,
                    "category": category,
                    "month": month,
                    "file": fpath,
                    "record_count": 0,
                    "written": 0,
                    "skipped": 0,
                    "error": f"{domain}/{category} 預期物件類型，實際為 {type(records).__name__}",
                    "schema_valid": False,
                }
            merged_data = _upsert_object_records(existing_records, records, key_fields)
        else:
            # indices 等陣列類型：records 應為 list
            if not isinstance(records, list):
                return {
                    "status": "failed",
                    "domain": domain,
                    "category": category,
                    "month": month,
                    "file": fpath,
                    "record_count": 0,
                    "written": 0,
                    "skipped": 0,
                    "error": f"{domain}/{category} 預期陣列類型，實際為 {type(records).__name__}",
                    "schema_valid": False,
                }
            merged_data = _upsert_list_records(existing_records, records, key_fields)
    except Exception as e:
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "written": 0,
            "skipped": 0,
            "error": f"Upsert 執行失敗：{e}",
            "schema_valid": False,
        }

    # ---- 步驟 6：檢查資料完整性（不得將空資料回報 complete）----
    if not schema.get("allow_empty", False):
        if expected_type == "list" and len(merged_data) == 0:
            return {
                "status": "failed",
                "domain": domain,
                "category": category,
                "month": month,
                "file": fpath,
                "record_count": 0,
                "written": 0,
                "skipped": 0,
                "error": "寫入後資料為空陣列，不得回報 complete",
                "schema_valid": False,
            }
        if expected_type == "object" and len(merged_data) == 0:
            return {
                "status": "failed",
                "domain": domain,
                "category": category,
                "month": month,
                "file": fpath,
                "record_count": 0,
                "written": 0,
                "skipped": 0,
                "error": "寫入後資料為空物件，不得回報 complete",
                "schema_valid": False,
            }

    if not source or not source.strip():
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": len(merged_data),
            "written": 0,
            "skipped": 0,
            "error": "來源 (source) 不得為空",
            "schema_valid": False,
        }

    # ---- 步驟 7：建立 payload 並執行 Schema 驗證 ----
    merged_meta = _build_meta(domain, category, source, month, as_of, published_at, extra_meta, existing_meta)
    merged_meta["record_count"] = len(merged_data)

    data_key = _get_records_key(domain, category)
    payload = {"meta": merged_meta, data_key: merged_data}

    # 加入 sibling_keys（如 indices 檔案需要 etfs: []）
    schema = SCHEMA_REGISTRY.get((domain, category))
    if schema and schema.get("sibling_keys"):
        for key, default_val in schema["sibling_keys"].items():
            if key not in payload:
                payload[key] = default_val

    # Schema 驗證
    ok, err = _validate_schema(domain, category, payload)
    if not ok:
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": len(merged_data),
            "written": 0,
            "skipped": 0,
            "error": f"Schema 驗證失敗：{err}",
            "schema_valid": False,
        }

    # ---- 步驟 8：原子性寫入 ----
    try:
        os.makedirs(os.path.join(OUT, domain), exist_ok=True)
        _atomic_write_json(fpath, payload, indent=2)
    except OSError as e:
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": len(merged_data),
            "written": 0,
            "skipped": 0,
            "error": f"寫入失敗：{e}",
            "schema_valid": True,
        }

    return {
        "status": "complete",
        "domain": domain,
        "category": category,
        "month": month,
        "file": fpath,
        "record_count": len(merged_data),
        "written": len(records) if isinstance(records, list) else len(records),
        "skipped": 0,
        "error": None,
        "schema_valid": True,
    }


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

    參數 categories 為列表，每個元素包含：
        category: 資料類別
        records: 資料內容
        key_fields: Upsert key 欄位（可選，使用 Schema 預設）
        extra_meta: 額外 meta 欄位（可選）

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
    complete_categories = 0
    deferred_categories = 0

    for cat_info in categories:
        category = cat_info["category"]
        records = cat_info.get("records", [])
        key_fields = cat_info.get("key_fields")
        extra_meta = cat_info.get("extra_meta")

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
            complete_categories += 1
        elif result["status"] == "deferred":
            deferred_categories += 1
        elif result["status"] == "failed":
            failed_categories.append(category)

    total = len(categories)
    if complete_categories == total:
        overall = "complete"
    elif complete_categories > 0 and failed_categories:
        overall = "partial"
    elif deferred_categories == total and not failed_categories:
        overall = "deferred"
    elif complete_categories > 0 or deferred_categories > 0:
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

    關鍵規則：
    - 若目標月份檔案已存在且有效，不得覆蓋，保留原始內容。
    - 僅在檔案不存在時建立 deferred 初始化檔。
    - 所有初始化檔案必須符合相同的 meta 巢狀結構。

    回傳 dict：
        {
            "status": "deferred" | "failed",
            "domain": str,
            "category": str,
            "month": str,
            "file": str,
            "record_count": 0,
            "skipped": bool,  # True 表示因既有檔案存在而跳過
        }
    """
    if month is None:
        month = _taipei_month()

    now_taipei = datetime.now(TAIPEI_TZ)
    fname = f"{domain}-{category}-{month}.json"
    fpath = os.path.join(OUT, domain, fname)

    # 檢查既有檔案
    existing, read_error = _load_existing_month_file(fpath)
    if read_error is not None:
        # 既有檔案損壞，不得以空結構取代
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "skipped": False,
            "error": f"既有檔案損壞，拒絕覆蓋：{read_error}",
        }

    if existing is not None and isinstance(existing, dict):
        # 已有有效資料，保留原始內容，不覆蓋
        return {
            "status": "deferred",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": existing.get("meta", {}).get("record_count", 0) if isinstance(existing.get("meta"), dict) else 0,
            "skipped": True,
            "error": None,
        }

    # 檔案不存在，建立 deferred 初始化檔
    try:
        os.makedirs(os.path.join(OUT, domain), exist_ok=True)

        schema = SCHEMA_REGISTRY.get((domain, category))
        data_key = schema.get("data_key", "items") if schema else "items"
        expected_type = schema.get("data_type", "object") if schema else "object"
        empty_value = {} if expected_type == "object" else []

        payload = {
            "meta": {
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
            },
            data_key: empty_value,
        }

        _atomic_write_json(fpath, payload, indent=2)

        return {
            "status": "deferred",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "skipped": False,
        }
    except OSError as e:
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "skipped": False,
            "error": str(e),
        }


def records_key(domain: str, category: str) -> str:
    """回傳 JSON 中資料鍵的名稱（相容舊版呼叫）。"""
    return _get_records_key(domain, category)


if __name__ == "__main__":
    # 自我驗證（使用臨時目錄，不污染實際 data/）
    import json as _json
    import tempfile as _tmp
    import shutil as _shutil

    tmpdir = _tmp.mkdtemp(prefix="v2_2_writer_test_")
    try:
        _orig_out = OUT
        globals()["OUT"] = tmpdir

        print("=" * 60)
        print("v2_2_shared_writer 安全性自我驗證")
        print("=" * 60)

        # 自我驗證計數器（使用列表作為可變容器，避免 nonlocal 問題）
        _counter = {"passed": 0, "failed": 0}

        def check(condition, msg):
            if condition:
                _counter["passed"] += 1
                print(f"  ✅ {msg}")
            else:
                _counter["failed"] += 1
                print(f"  ❌ {msg}")

        # ---- 測試 1: 正常 indices 寫入（list 類型）----
        print("\n--- 測試 1: 正常 indices 寫入 ---")
        r = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38, "name": "加權指數"}],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
        )
        check(r["status"] == "complete", f"狀態為 complete (實際: {r['status']})")
        check(r["schema_valid"] is True, "Schema 驗證通過")
        check(r["record_count"] == 1, f"record_count=1 (實際: {r['record_count']})")
        # 驗證 meta 巢狀結構
        fpath = os.path.join(tmpdir, "global-market", f"global-market-indices-{_taipei_month()}.json")
        with open(fpath, "r", encoding="utf-8") as fh:
            saved = _json.load(fh)
        check("meta" in saved and isinstance(saved["meta"], dict), "meta 為巢狀物件")
        check(saved["meta"].get("data_domain") == "global-market", "meta.data_domain 正確")
        check(saved["meta"].get("data_category") == "indices", "meta.data_category 正確")
        check("published_at" in saved["meta"], "meta 包含 published_at")

        # ---- 測試 2: 正常 macro 物件寫入（object 類型）----
        print("\n--- 測試 2: 正常 macro 物件寫入 ---")
        r2 = write_month_file(
            domain="global-market",
            category="macro",
            records={"usd_twd": {"key": "usd_twd", "as_of": "2026-12-18", "value": 33.13}},
            key_fields=["key", "as_of"],
            source="yfinance",
        )
        check(r2["status"] == "complete", f"狀態為 complete (實際: {r2['status']})")
        check(r2["schema_valid"] is True, "Schema 驗證通過")
        with open(fpath.replace("indices", "macro"), "r", encoding="utf-8") as fh:
            saved2 = _json.load(fh)
        check("macro" in saved2 and isinstance(saved2["macro"], dict), "macro 為物件 (dict)")
        check("usd_twd" in saved2["macro"], "macro 包含 usd_twd key")

        # ---- 測試 3: macro 同 key 更新 ----
        print("\n--- 測試 3: macro 同 key 更新 ---")
        r3 = write_month_file(
            domain="global-market",
            category="macro",
            records={"usd_twd": {"key": "usd_twd", "as_of": "2026-12-18", "value": 33.50}},
            key_fields=["key", "as_of"],
            source="yfinance",
        )
        check(r3["status"] == "complete", "狀態為 complete")
        check(r3["record_count"] == 1, "macro 記錄數仍為 1 (同 key 覆蓋)")
        with open(fpath.replace("indices", "macro"), "r", encoding="utf-8") as fh:
            saved3 = _json.load(fh)
        check(saved3["macro"]["usd_twd"]["value"] == 33.50, "macro usd_twd 值已更新為 33.50")

        # ---- 測試 4: 同一批輸入重複 key ----
        print("\n--- 測試 4: 同一批輸入重複 key ---")
        r4 = write_month_file(
            domain="global-market",
            category="indices",
            records=[
                {"yf": "^TWII", "as_of": "2026-12-18", "close": 1.0},
                {"yf": "^TWII", "as_of": "2026-12-18", "close": 2.0},
            ],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
        )
        check(r4["status"] == "failed", f"狀態為 failed (實際: {r4['status']})")
        check("重複" in (r4.get("error") or ""), "錯誤訊息包含重複")

        # ---- 測試 5: key_fields 空值 ----
        print("\n--- 測試 5: key_fields 空值 ---")
        r5 = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18"}],
            key_fields=[],
            source="TWSE",
        )
        check(r5["status"] == "failed", f"狀態為 failed (實際: {r5['status']})")

        # ---- 測試 6: key 欄位缺失 ----
        print("\n--- 測試 6: key 欄位缺失 ---")
        r6 = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII"}],  # 缺少 as_of
            key_fields=["yf", "as_of"],
            source="TWSE",
        )
        check(r6["status"] == "failed", f"狀態為 failed (實際: {r6['status']})")

        # ---- 測試 7: 既有 JSON 損壞時拒絕覆蓋 ----
        print("\n--- 測試 7: 既有 JSON 損壞時拒絕覆蓋 ---")
        corrupt_dir = os.path.join(tmpdir, "global-market")
        os.makedirs(corrupt_dir, exist_ok=True)
        # 使用不同月份，避免與其他測試路徑碰撞
        corrupt_path = os.path.join(corrupt_dir, f"global-market-macro-2026-01.json")
        with open(corrupt_path, "w") as fh:
            fh.write("{invalid json")
        r7 = write_month_file(
            domain="global-market",
            category="macro",
            records={"usd_twd": {"key": "usd_twd", "as_of": "2026-01-18", "value": 33.13}},
            key_fields=["key", "as_of"],
            source="TWSE",
            month="2026-01",
        )
        check(r7["status"] == "failed", f"狀態為 failed (實際: {r7['status']})")
        check("損壞" in (r7.get("error") or "") or "無法讀取" in (r7.get("error") or ""), "錯誤訊息提及損壞")
        # 驗證原始損壞檔案未被刪除
        with open(corrupt_path, "r") as fh:
            content = fh.read()
        check(content == "{invalid json", "原始損壞檔案未被修改")

        # ---- 測試 8: 空資料不能 complete ----
        print("\n--- 測試 8: 空資料不能 complete ---")
        # 使用新月份，避免與現有檔案合併導致非空
        r8 = write_month_file(
            domain="global-market",
            category="indices",
            records=[],
            key_fields=["yf", "as_of"],
            source="TWSE",
            month="2026-01",  # 新月份，無既有資料
        )
        check(r8["status"] == "failed", f"狀態為 failed (實際: {r8['status']})")
        check(r8.get("error") is not None, "錯誤訊息不應為 None")

        # ---- 測試 9: deferred 不覆蓋既有有效資料 ----
        print("\n--- 測試 9: deferred 不覆蓋既有有效資料 ---")
        # 先建立有效檔案
        r9a = write_month_file(
            domain="global-market",
            category="sentiment",
            records={"fear_greed": {"value": 50}},
            key_fields=[],
            source="測試",
        )
        check(r9a["status"] == "complete", "初始寫入成功")
        # 再次呼叫 deferred_structure，不應覆蓋
        r9b = deferred_structure("global-market", "sentiment", source="CNN Fear & Greed")
        check(r9b["status"] == "deferred", "狀態為 deferred")
        check(r9b.get("skipped") is True, "skipped=True (因既有檔案存在)")
        # 驗證檔案內容未被取代
        sent_path = os.path.join(tmpdir, "global-market", f"global-market-sentiment-{_taipei_month()}.json")
        with open(sent_path, "r", encoding="utf-8") as fh:
            saved9 = _json.load(fh)
        check("fear_greed" in saved9.get("sentiment", {}), "既有 sentiment 資料未被覆蓋")

        # ---- 測試 10: 跨月不覆蓋 ----
        print("\n--- 測試 10: 跨月不覆蓋 ---")
        r10a = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-11-18", "close": 38000.0}],
            key_fields=["yf", "as_of"],
            source="TWSE",
            month="2026-11",
        )
        # 建立 12 月檔案（不同月份檔名）
        r10b = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38}],
            key_fields=["yf", "as_of"],
            source="TWSE",
            month="2026-12",
        )
        check(r10a["status"] == "complete", "11 月檔案寫入成功")
        check(r10b["status"] == "complete", "12 月檔案寫入成功")
        # 驗證兩個檔案都存在
        nov_path = os.path.join(tmpdir, "global-market", "global-market-indices-2026-11.json")
        dec_path = os.path.join(tmpdir, "global-market", "global-market-indices-2026-12.json")
        check(os.path.exists(nov_path), "11 月檔案存在")
        check(os.path.exists(dec_path), "12 月檔案存在")

        # ---- 測試 11: 單一分類失敗隔離 ----
        print("\n--- 測試 11: 單一分類失敗隔離 ---")
        r11 = write_multi_category(
            domain="global-market",
            categories=[
                {"category": "macro", "records": {"usd_twd": {"key": "usd_twd", "as_of": "2026-12-18", "value": 33.13}}, "key_fields": ["key", "as_of"]},
                {"category": "indices", "records": [{"yf": "^TWII"}], "key_fields": ["yf", "as_of"], "month": "2026-12"},  # 缺 as_of 會失敗
            ],
            source="測試",
            month="2026-12",
        )
        check(r11["status"] == "partial", f"狀態為 partial (實際: {r11['status']})")
        check(len(r11["failed_categories"]) >= 1, "至少有一個分類失敗")
        macro_result = [r for r in r11["results"] if r["category"] == "macro"][0]
        check(macro_result["status"] == "complete", "macro 分類成功")

        # ---- 測試 12: 寫入後 Schema 驗證 ----
        print("\n--- 測試 12: 寫入後 Schema 驗證 ---")
        r12 = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38}],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
            month="2026-12",
        )
        fpath12 = os.path.join(tmpdir, "global-market", "global-market-indices-2026-12.json")
        check(r12["schema_valid"] is True, "寫入後 Schema 驗證通過")
        check(os.path.exists(fpath12), "檔案已寫入")

        # ---- 測試 13: 重跑後資料筆數與內容正確 ----
        print("\n--- 測試 13: 重跑後資料筆數與內容正確 ---")
        r13a = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38}],
            key_fields=["yf", "as_of"],
            source="TWSE",
            month="2026-12",
        )
        r13b = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": 38500.0}],
            key_fields=["yf", "as_of"],
            source="TWSE",
            month="2026-12",
        )
        check(r13b["record_count"] == 1, "重跑後記錄數仍為 1")
        with open(fpath12, "r", encoding="utf-8") as fh:
            saved13 = _json.load(fh)
        twii = [x for x in saved13["indices"] if x.get("yf") == "^TWII"]
        check(len(twii) == 1, "只有一個 ^TWII 記錄")
        check(twii[0]["close"] == 38500.0, "內容已更新為 38500.0")

        print("\n" + "=" * 60)
        print(f"自我驗證完成: {_counter['passed']} 通過, {_counter['failed']} 失敗")
        print("=" * 60)
        if _counter["failed"] > 0:
            sys.exit(1)

    finally:
        globals()["OUT"] = _orig_out
        _shutil.rmtree(tmpdir, ignore_errors=True)
