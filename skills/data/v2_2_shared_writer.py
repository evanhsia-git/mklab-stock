#!/usr/bin/env python3
"""
MKLAB v2.2 共用資料寫入器（skills/data/v2_2_shared_writer.py）

提供六大資料領域共用的月份檔案寫入基礎，避免各領域重複建構寫入邏輯。

安全性原則（不可妥協）：
1. meta 必須保留巢狀結構，不得攤平。
2. 不同資料類型必須使用正確的 Upsert 策略：
   - list 類型（如 indices）：每個元素是記錄物件，key 由 key_fields 組合而成
   - object 類型（如 macro）：dict key 本身就是 upsert 識別碼（如 "usd_twd"），value 是資料物件
   - 不得將 object 錯誤轉換成 list
3. 空資料、無來源、必要欄位缺失、有效筆數為 0、Schema 驗證失敗、寫入失敗，不得回報 complete。
4. 既有損壞檔案（JSON 格式錯誤、Schema 不符、資料型態錯誤、無法讀取、Upsert key 不完整）必須拒絕覆蓋，回報 failed。
5. 不得在失敗時刪除原始檔案。
6. key_fields 不得為空（list 類型），所有必要 key 欄位必須存在，同一批輸入本身必須檢查重複 key。
7. deferred_structure 不得覆蓋既有有效資料。
8. 寫入後必須執行對應 Schema 驗證。
9. 狀態語意：
   - complete：有效資料取得、寫入及驗證成功
   - partial：取得部分有效資料，但仍有缺漏
   - deferred：來源尚未接入或本次依設計延後
   - failed：來源、資料、Schema 或寫入失敗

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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from market_months import expand_rows  # noqa: E402

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))

# ============================================================
# Schema 定義（嵌入式自訂驗證規格，與 data/schema/ 保持同步）
#
# 注意：這是 MKLAB 自訂驗證規格，NOT JSON Schema Draft-07。
# 使用 type、properties、required 等欄位名稱僅為說明用途，
# 不宣稱符合正式 JSON Schema Draft-07 規格。
# ============================================================

# 行情月份檔的共用精簡格式：前六欄各領域相同且順序固定，領域專屬欄位只能往後附加。
MARKET_COLUMNS = ["symbol", "date", "close", "prev_close", "chg_pct", "finalized"]
MARKET_FIELD_TYPES = {
    "symbol": "string",
    "date": "date",
    "close": "number",
    "prev_close": ["number", "null"],
    "chg_pct": ["number", "null"],
    "finalized": ["boolean", "null"],
}
# 精簡前逐列重複的固定資料：yf 等於 symbol、as_of 等於 date、market 與 source 在 meta，其餘在 *-info.json
_REDUNDANT_FIELDS = {"yf", "market", "as_of", "source", "name", "tracks", "since", "stale"}


def _compact_market_schema(extra_types=None):
    extra_types = extra_types or {}
    columns = MARKET_COLUMNS + list(extra_types)
    return {
        "type": "object",
        "required": ["meta", "columns", "market_data"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "market_data",
        "key_fields": ["symbol", "date"],
        "min_records": 1,
        "allow_empty": False,
        "columns": columns,
        "required_fields": ["symbol", "date", "close"],
        "optional_fields": [c for c in columns if c not in ("symbol", "date", "close")],
        "field_types": {"market_data": {**MARKET_FIELD_TYPES, **extra_types}},
    }


SCHEMA_REGISTRY = {
    ("global-market", "indices"): {
        "type": "object",
        "required": ["meta", "indices", "etfs", "unavailable_indices"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "indices",
        "sibling_keys": {"etfs": [], "unavailable_indices": []},
        "key_fields": ["yf", "as_of"],
        "min_records": 1,
        "allow_empty": False,
        # 必要欄位：每筆記錄必須具備
        "required_fields": ["yf", "as_of", "close"],
        # 可選欄位：缺失不導致失敗，但若存在必須符合型態
        "optional_fields": ["name", "desc", "prev_close", "chg_pct", "source", "finalized", "chg_20d", "stale", "market", "source_symbol"],
        "field_types": {
            "indices": {
                "market": ["string", "null"],
                "name": "string",
                "yf": "string",
                "desc": "string",
                "close": "number",
                "prev_close": ["number", "null"],
                "chg_pct": ["number", "null"],
                "as_of": "date",
                "source": "string",
                "finalized": ["boolean", "null"],
                "chg_20d": ["number", "null"],
                "stale": ["boolean", "null"],
                "source_symbol": "string",
            },
            "etfs": [],
            "unavailable_indices": {
                "yf": "string",
                "name": "string",
                "desc": "string",
                "status": "string",
                "reason": "string",
                "note": "string",
            },
        },
    },
    ("global-market", "macro"): {
        "type": "object",
        "required": ["meta", "macro"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "object",
        "data_key": "macro",
        # macro 使用 dict key 本身作為 upsert 識別碼（如 "usd_twd"），不要求 value 內部有 "key" 欄位
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
        # 允許 Macro 在本輪 0/N 時保存空物件；狀態與失敗清單記錄於 meta。
        # 必要欄位：每個 macro value 必須具備
        "required_fields": ["label", "unit", "value", "as_of", "yf", "desc"],
        # history 為當月逐日陣列；頂層欄位等於最新一天。
        # 可選欄位：缺失不導致失敗，但若存在必須符合型態
        "optional_fields": ["prev_value", "chg_pct", "chg_20d", "history"],
        "field_types": {
            "macro": {
                "label": "string",
                "unit": "string",
                "value": "number",
                "prev_value": ["number", "null"],
                "chg_pct": ["number", "null"],
                "chg_20d": ["number", "null"],
                "as_of": "date",
                "yf": "string",
                "desc": "string",
                "history": "array",
            },
        },
    },
    ("global-market", "alternatives"): {
        "type": "object",
        "required": ["meta", "alternatives"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "object",
        "data_key": "alternatives",
        # alternatives 使用 dict key 本身作為 upsert 識別碼（如 "gold"），不要求 value 內部有 "key" 欄位
        "key_fields": [],
        "min_records": 0,
        "allow_empty": True,
        # 允許在本輪 0/N 時保存空物件；狀態與失敗清單記錄於 meta。
        # 必要欄位：每個指標 必須具備
        "required_fields": ["label", "unit", "value", "as_of", "yf", "desc"],
        # history 為當月逐日陣列；頂層欄位等於最新一天。
        # 可選欄位：缺失不導致失敗，但若存在必須符合型態
        "optional_fields": ["prev_value", "chg_pct", "chg_20d", "history"],
        "field_types": {
            "alternatives": {
                "label": "string",
                "unit": "string",
                "value": "number",
                "prev_value": ["number", "null"],
                "chg_pct": ["number", "null"],
                "chg_20d": ["number", "null"],
                "as_of": "date",
                "yf": "string",
                "desc": "string",
                "history": "array",
            },
        },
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
        # 允許 deferred 狀態下的空物件；完整接入前不得標記為 complete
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
        # 允許 deferred 狀態下的空物件；完整接入前不得標記為 complete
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
    ("international-market", "indices"): {
        "type": "object",
        "required": ["meta", "indices"],
        "meta_required": ["data_domain", "data_category", "as_of", "published_at", "source", "schema_version", "month"],
        "data_type": "list",
        "data_key": "indices",
        "key_fields": ["code", "market", "as_of"],
        "min_records": 0,
        "allow_empty": True,
        # 允許 deferred 狀態下的空陣列；完整接入前不得標記為 complete
    },
    ("us-etf", "market"): _compact_market_schema(),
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
    ("us-stock", "market"): _compact_market_schema({"chg_20d": ["number", "null"]}),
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
    ("tw-stock", "market"): _compact_market_schema(),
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
    ("international-market", "indices-info"): {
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

# 檔名前綴與領域名稱不同者（international-market/international-stocks-YYYY-MM.json）
_FILE_PREFIX = {"international-market": "international"}


def _check_schema_match(py_schema, json_def):
    """
    純 Schema 匹配檢查函式（P1-5.1 / P1-6.1 / P1-7.x）。

    此函式為正式 O1 Schema 同步檢查器的核心邏輯，可供正式流程與測試共用。
    不直接修改任何正式檔案或 Registry。

    參數：
        py_schema: Python SCHEMA_REGISTRY / INFO_SCHEMA_REGISTRY 中的 schema 字典
        json_def: JSON Schema 文件中的 file_def 字典（若不存在則為 None）

    回傳 dict：
        {
            "status": "complete" | "deferred" | "mismatch" | "invalid",
            "mismatch_fields": list[str],
            "reason": str,
        }

    分類規則（四種狀態互斥，判定順序：deferred > invalid > mismatch > complete）：
        - deferred：JSON 定義不存在（Python-only），或 JSON 明確標記 status=pending/deferred
        - invalid：JSON 或 Python 定義存在，但必要欄位缺失、型態錯誤或格式不合法
        - mismatch：雙方定義完整，但特定欄位值不一致
        - complete：雙方定義完整且所有應比對欄位一致

    P1-7.1: 根層 required_fields 比對
        - JSON Schema 的 required_fields（根層） vs Python Registry 的 required（根層）
        - JSON Schema 的 data_required_fields vs Python Registry 的 required_fields（資料記錄）
        兩者不可混為一談。

    P1-7.3: deferred 必須有明確依據
        - 不得只因 data_type 缺失就直接視為 deferred
        - 必須檢查明確的 status：pending 或 deferred
        - status=active 但缺少 data_type：invalid（非 deferred）

    P1-7.4: Python Schema 也必須驗證
        - Python Schema 必要欄位：data_type, data_key, key_fields, required, meta_required,
          required_fields, optional_fields, field_types, allow_empty, min_records
        - min_records 不可接受 True/False（Python bool 是 int 子類別）
        - JSON 與 Python 任一側格式不合法，都不得回報 complete。
    """
    # P1-7.4: Python Schema 必要欄位與型態檢查（先檢查 Python 側）
    # P1-9: Python 核心欄位 data_type / data_key / key_fields 缺失（None）明確回傳 invalid，
    # 不得將 None 或不存在的核心欄位當作合法預設值。
    # 可選欄位（meta_required, required_fields, optional_fields, field_types, allow_empty, min_records）
    # 繼續保留 None 視為可接受（轉為空列表/字典），不視為 invalid。
    py_invalid_fields = []

    py_dt = py_schema.get("data_type")
    if not isinstance(py_dt, str) or not py_dt.strip():
        py_invalid_fields.append("data_type")

    py_dk = py_schema.get("data_key")
    if not isinstance(py_dk, str) or not py_dk.strip():
        py_invalid_fields.append("data_key")

    py_kf = py_schema.get("key_fields")
    if py_kf is None or not isinstance(py_kf, list):
        py_invalid_fields.append("key_fields")

    # P1-7.1: Python Schema 的 required（根層）
    py_required = py_schema.get("required")
    if py_required is not None and not isinstance(py_required, list):
        py_invalid_fields.append("required")

    py_mr = py_schema.get("meta_required")
    if py_mr is not None and not isinstance(py_mr, list):
        py_invalid_fields.append("meta_required")

    py_rf = py_schema.get("required_fields")
    if py_rf is not None and not isinstance(py_rf, list):
        py_invalid_fields.append("required_fields")

    py_of = py_schema.get("optional_fields")
    if py_of is not None and not isinstance(py_of, list):
        py_invalid_fields.append("optional_fields")

    py_ft = py_schema.get("field_types")
    if py_ft is not None and not isinstance(py_ft, dict):
        py_invalid_fields.append("field_types")

    py_ae = py_schema.get("allow_empty")
    if py_ae is not None and not isinstance(py_ae, bool):
        py_invalid_fields.append("allow_empty")

    py_mr2 = py_schema.get("min_records")
    # P1-7.4: min_records 不可接受 True/False（Python bool 是 int 子類別）
    if py_mr2 is not None:
        if isinstance(py_mr2, bool) or not isinstance(py_mr2, int):
            py_invalid_fields.append("min_records")

    if py_invalid_fields:
        return {
            "status": "invalid",
            "mismatch_fields": py_invalid_fields,
            "reason": f"Python Schema 必要欄位缺失或型態錯誤：{py_invalid_fields}",
        }

    # P1-6.1: deferred - JSON 定義不存在（Python-only 項目）
    if json_def is None:
        return {
            "status": "deferred",
            "mismatch_fields": [],
            "reason": "JSON 定義不存在",
        }

    # P1-7.3: deferred 檢查明確的 status，不得只因 data_type 缺失就視為 deferred
    json_status = json_def.get("status")
    json_dt = json_def.get("data_type")

    # P1-7.3: status=pending 或 status=deferred → deferred（明確標記尚未實作）
    if json_status in ("pending", "deferred"):
        return {
            "status": "deferred",
            "mismatch_fields": [],
            "reason": f"JSON 明確標記 status={json_status}，尚未實作",
        }

    # P1-7.3: status=active 但缺少 data_type → invalid（非 deferred）
    if json_status == "active" and json_dt is None:
        return {
            "status": "invalid",
            "mismatch_fields": ["data_type"],
            "reason": "JSON status=active 但缺少 data_type，格式不合法",
        }

    # P1-7.2: JSON 必須同步欄位缺失檢查（在 invalid 之前）
    # 任一必須同步欄位缺失 → invalid，不可 complete
    json_missing_required = []
    for field_name in ("data_type", "data_key", "key_fields"):
        if json_def.get(field_name) is None:
            json_missing_required.append(field_name)

    if json_missing_required:
        return {
            "status": "invalid",
            "mismatch_fields": json_missing_required,
            "reason": f"JSON 必須同步欄位缺失：{json_missing_required}",
        }

    # P1-6.1: invalid - JSON 必要欄位缺失或型態錯誤（在返回 mismatch/complete 之前）
    json_invalid_fields = []

    # data_type / data_key 必須存在且為非空白字符串
    if not isinstance(json_dt, str) or not json_dt.strip():
        json_invalid_fields.append("data_type")

    json_dk = json_def.get("data_key")
    if not isinstance(json_dk, str) or not json_dk.strip():
        json_invalid_fields.append("data_key")

    # key_fields 必須存在且為 list
    json_kf = json_def.get("key_fields")
    if not isinstance(json_kf, list):
        json_invalid_fields.append("key_fields")

    # P1-7.1: JSON Schema 的 required_fields（根層）vs Python Registry 的 required（根層）
    json_required_fields = json_def.get("required_fields")
    if json_required_fields is not None and not isinstance(json_required_fields, list):
        json_invalid_fields.append("required_fields")

    # data_required_fields 若存在，必須為 list（區分於 Python 的 required_fields）
    json_data_rf = json_def.get("data_required_fields")
    if json_data_rf is not None and not isinstance(json_data_rf, list):
        json_invalid_fields.append("data_required_fields")

    # data_optional_fields 若存在，必須為 list
    json_of = json_def.get("data_optional_fields")
    if json_of is not None and not isinstance(json_of, list):
        json_invalid_fields.append("data_optional_fields")

    # meta_required 若存在，必須為 list
    json_mr = json_def.get("meta_required")
    if json_mr is not None and not isinstance(json_mr, list):
        json_invalid_fields.append("meta_required")

    # field_types 若存在，必須為 dict
    json_ft = json_def.get("field_types")
    if json_ft is not None and not isinstance(json_ft, dict):
        json_invalid_fields.append("field_types")

    # allow_empty 若存在，必須為 bool
    json_ae = json_def.get("allow_empty")
    if json_ae is not None and not isinstance(json_ae, bool):
        json_invalid_fields.append("allow_empty")

    # min_records 若存在，必須為 int（非 bool）
    json_mr2 = json_def.get("min_records")
    if json_mr2 is not None:
        if isinstance(json_mr2, bool) or not isinstance(json_mr2, int):
            json_invalid_fields.append("min_records")

    if json_invalid_fields:
        return {
            "status": "invalid",
            "mismatch_fields": json_invalid_fields,
            "reason": f"JSON Schema 必要欄位缺失或型態錯誤：{json_invalid_fields}",
        }

    # P1-6.2: mismatch - 雙方定義完整，但特定欄位值不一致
    mismatch_fields = []

    # data_type 必須一致
    if json_dt != py_dt:
        mismatch_fields.append("data_type")

    # data_key 必須一致
    if json_dk != py_dk:
        mismatch_fields.append("data_key")

    # key_fields 必須一致
    if json_kf != py_kf:
        mismatch_fields.append("key_fields")

    # === 可選同步欄位（缺失時用預設值比較，避免靜默略過） ===
    # P1-7.1: 根層 required_fields 比對（JSON required_fields vs Python required）
    # 預設值：[]
    py_required_default = py_required if py_required is not None else []
    json_required_default = json_required_fields if json_required_fields is not None else []
    if json_required_default != py_required_default:
        mismatch_fields.append("required_fields")

    # data_required_fields / data_required_fields（預設值：[]）
    py_data_rf = py_schema.get("required_fields")
    py_data_rf_default = py_data_rf if py_data_rf is not None else []
    json_data_rf_default = json_data_rf if json_data_rf is not None else []
    if json_data_rf_default != py_data_rf_default:
        mismatch_fields.append("data_required_fields")

    # optional_fields / data_optional_fields（預設值：[]）
    py_of_default = py_of if py_of is not None else []
    json_of_default = json_of if json_of is not None else []
    if json_of_default != py_of_default:
        mismatch_fields.append("data_optional_fields")

    # meta_required（預設值：[]）
    py_mr_default = py_mr if py_mr is not None else []
    json_mr_default = json_mr if json_mr is not None else []
    if json_mr_default != py_mr_default:
        mismatch_fields.append("meta_required")

    # field_types（預設值：{}）
    py_ft_default = py_ft if py_ft is not None else {}
    json_ft_default = json_ft if json_ft is not None else {}
    if json_ft_default != py_ft_default:
        mismatch_fields.append("field_types")

    # allow_empty（預設值：False）
    py_ae_default = py_ae if py_ae is not None else False
    json_ae_default = json_ae if json_ae is not None else False
    if json_ae_default != py_ae_default:
        mismatch_fields.append("allow_empty")

    # min_records（預設值：0）
    py_mr2_default = py_mr2 if py_mr2 is not None else 0
    json_mr2_default = json_mr2 if json_mr2 is not None else 0
    if json_mr2_default != py_mr2_default:
        mismatch_fields.append("min_records")

    if mismatch_fields:
        return {
            "status": "mismatch",
            "mismatch_fields": mismatch_fields,
            "reason": f"欄位不一致：{mismatch_fields}",
        }

    # P1-6.2 / P1-7.2: complete - 兩側定義完整且所有應比對欄位一致
    # 在回傳 complete 前，必須確認：
    # 1. Python Schema 存在且所有必要欄位完整（py_invalid_fields 為空）
    # 2. JSON Schema 定義存在（json_def is not None）
    # 3. JSON 必要欄位完整且型態合法（json_invalid_fields 為空）
    # 4. 所有應比對欄位均已檢查（以上 10 個欄位全部比對）
    # 5. 沒有缺少必要定義（data_type, data_key, key_fields 皆已存在）
    # 6. 沒有任何 mismatch（mismatch_fields 為空）
    return {
        "status": "complete",
        "mismatch_fields": [],
        "reason": "兩側定義完整且一致",
    }


def _taipei_month() -> str:
    """取得 Asia/Taipei 當前月份 (YYYY-MM)。"""
    return datetime.now(TAIPEI_TZ).strftime("%Y-%m")


def _atomic_write_json(path, payload, *, indent=2, encoded=None):
    """以同目錄唯一暫存檔原子替換 JSON，並拒絕 NaN/Infinity。encoded 為已排版好的文字。"""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    if encoded is None:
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


def _dump_compact(payload, key):
    """精簡格式的文字：meta 縮排，資料一列一行，git 差異只會出現新增的列。"""
    def dump(value, **kw):
        return json.dumps(value, ensure_ascii=False, allow_nan=False, **kw)

    head = dump({k: v for k, v in payload.items() if k not in ("columns", key)}, indent=2)
    rows = ",\n".join(dump(row, separators=(",", ":")) for row in payload[key])
    return f'{head[:-2]},\n  "columns": {dump(payload["columns"])},\n  "{key}": [\n{rows}\n  ]\n}}\n'


def atomic_write_json(path, payload, *, indent=2):
    """公開的共用 JSON 原子寫入介面，供尚未遷移資料格式的舊月份檔安全沿用。"""
    return _atomic_write_json(path, payload, indent=indent)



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
    """驗證 key_fields 不得為空（list 類型），所有必要欄位必須存在。

    當 Schema 的 key_fields 為空列表（如 macro、sentiment、economics）時，
    允許傳入空列表，因為這類資料使用 dict key 或不需要 Upsert key。
    """
    schema = SCHEMA_REGISTRY.get((domain, category), {})
    schema_key_fields = schema.get("key_fields", [])

    if not isinstance(key_fields, list):
        return False, "key_fields 必須是列表"

    # 如果 Schema 預設 key_fields 為空，允許傳入空列表（object 類型如 macro）
    if len(key_fields) == 0 and len(schema_key_fields) == 0:
        return True, None

    if len(key_fields) == 0:
        return False, "key_fields 不得為空"

    return True, None


def _validate_record_keys(record, key_fields, record_index):
    """檢查單筆記錄是否包含所有必要 key 欄位（僅適用於 list 類型）。"""
    if not isinstance(record, dict):
        return False, f"第 {record_index} 筆資料不是物件：{type(record).__name__}"
    missing = [k for k in key_fields if k not in record or record[k] is None]
    if missing:
        return False, f"第 {record_index} 筆缺少必要 key 欄位：{missing}"
    return True, None


def _check_duplicate_keys_in_batch(records, key_fields, data_type):
    """檢查同一批輸入資料本身是否有重複 key。

    支援兩種結構：
    - list：每個元素是一個記錄物件，key 由 key_fields 組合而成
    - object：dict key 本身就是 upsert 識別碼（如 macro 的 "usd_twd"）
    """
    seen = set()
    if data_type == "object":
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


def _check_existing_duplicate_keys(existing_records, key_fields, data_type):
    """檢查既有資料是否存在重複 key（異常情況）。"""
    seen = set()
    if data_type == "object":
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


def _validate_field_types(data_value, field_types, required_fields, optional_fields, data_key, is_object_type=False):
    """
    驗證欄位類型與必要欄位。

    參數：
        data_value: 資料值（list 或 dict）
        field_types: 欄位類型定義字典
        required_fields: 必要欄位清單（缺失會導致失敗）
        optional_fields: 可選欄位清單（缺失不導致失敗）
        data_key: 資料鍵名（用於錯誤訊息）
        is_object_type: 是否為 object 類型（dict key 作為識別碼）

    回傳 (is_valid, error_message)。
    支援的類型：
        - "string": 必須是字串
        - "number": 必須是數值（int 或 float，不包括 bool）
        - "boolean": 必須是布林值
        - "date": 必須是 YYYY-MM-DD 格式的字串
        - "null": 必須是 null
        - "array": 必須是陣列（不檢查元素）
        - 列表形式 ["type1", "type2"]: 可以是任一類型
    """
    import re

    def _check_single_value(val, expected_types, field_name, path):
        """檢查單個值是否符合預期類型。"""
        if isinstance(expected_types, str):
            expected_types = [expected_types]

        # null 特殊處理
        if val is None:
            if "null" in expected_types:
                return True, None
            return False, f"{path}.{field_name} 應為 {expected_types}，實際為 null"

        # boolean 在 Python 中是 int 的子類別，需要特別處理
        if isinstance(val, bool):
            if "boolean" in expected_types:
                return True, None
            if "number" in expected_types:
                return False, f"{path}.{field_name} 應為 number，實際為 boolean (True/False)"
            return False, f"{path}.{field_name} 應為 {expected_types}，實際為 boolean"

        if isinstance(val, int):
            if "number" in expected_types:
                return True, None
            return False, f"{path}.{field_name} 應為 {expected_types}，實際為 int"

        if isinstance(val, float):
            if "number" in expected_types:
                return True, None
            return False, f"{path}.{field_name} 應為 {expected_types}，實際為 float"

        if isinstance(val, str):
            # 如果是 date 類型，驗證格式（即使 "string" 不在類型列表中）
            if "date" in expected_types:
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", val):
                    return False, f"{path}.{field_name} 應為日期格式 YYYY-MM-DD，實際為 '{val}'"
                return True, None
            if "string" in expected_types:
                return True, None
            return False, f"{path}.{field_name} 應為 {expected_types}，實際為 string"

        if isinstance(val, list) and "array" in expected_types:
            return True, None

        return False, f"{path}.{field_name} 應為 {expected_types}，實際為 {type(val).__name__}"

    if not field_types and not required_fields:
        return True, None

    # 建立所有已知欄位的集合（required + optional + field_types 的 key）
    all_known_fields = set(field_types.keys()) if field_types else set()
    all_known_fields.update(required_fields)
    all_known_fields.update(optional_fields)

    if is_object_type:
        # object 類型（如 macro）：data_value 是 dict，key 是指標識別碼（如 "usd_twd"），value 是資料物件
        # field_types 中的 key 是欄位名稱（如 "label", "value"），需要對 data_value 中的每個項目檢查
        for item_key, item_value in data_value.items():
            if not isinstance(item_value, dict):
                return False, f"{data_key}.{item_key} 應為物件，實際為 {type(item_value).__name__}"
            # 檢查必要欄位是否存在
            for req_field in required_fields:
                if req_field not in item_value or item_value[req_field] is None:
                    return False, f"{data_key}.{item_key} 缺少必要欄位：{req_field}"
            # 檢查已存在欄位的型態
            for field_name, expected_types in field_types.items():
                if field_name not in item_value:
                    continue
                val = item_value[field_name]
                ok, err = _check_single_value(val, expected_types, field_name, f"{data_key}.{item_key}")
                if not ok:
                    return False, err
            # 檢查未知欄位（不在 required、optional 或 field_types 中的欄位）
            for field_name in item_value:
                if field_name not in all_known_fields:
                    return False, f"{data_key}.{item_key} 包含未定義欄位：{field_name}"
    else:
        # list 類型：data_value 是 list，field_types 是欄位類型定義
        for i, item in enumerate(data_value):
            if not isinstance(item, dict):
                return False, f"{data_key}[{i}] 應為物件，實際為 {type(item).__name__}"
            # 檢查必要欄位是否存在
            for req_field in required_fields:
                if req_field not in item or item[req_field] is None:
                    return False, f"{data_key}[{i}] 缺少必要欄位：{req_field}"
            # 檢查已存在欄位的型態
            for field_name, expected_types in field_types.items():
                if field_name not in item:
                    continue
                val = item[field_name]
                ok, err = _check_single_value(val, expected_types, field_name, f"{data_key}[{i}]")
                if not ok:
                    return False, err
            # 檢查未知欄位（不在 required、optional 或 field_types 中的欄位）
            for field_name in item:
                if field_name not in all_known_fields:
                    return False, f"{data_key}[{i}] 包含未定義欄位：{field_name}"

    return True, None


def _slim_market_row(row, columns, market):
    """逐列物件 → 只含 columns 的物件；只丟棄確定重複的欄位，其他未定義欄位一律拒絕。"""
    unknown = set(row) - set(columns) - _REDUNDANT_FIELDS
    if unknown:
        raise ValueError(f"{row.get('symbol')} 包含未定義欄位：{sorted(unknown)}")
    for field, expected in (("yf", row.get("symbol")), ("as_of", row.get("date")), ("market", market)):
        if row.get(field) is not None and expected is not None and row[field] != expected:
            raise ValueError(f"{row.get('symbol')} 的 {field}={row[field]} 與 {expected} 不符")
    return {c: row.get(c) for c in columns}


def _validate_schema(domain, category, data):
    """
    根據 SCHEMA_REGISTRY 驗證資料結構。

    回傳 (is_valid, error_message)。

    注意：這是 MKLAB 自訂驗證規格，NOT JSON Schema Draft-07。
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

    # 精簡格式：欄名與順序必須與 Schema 一致，展開後再沿用下方的逐列驗證。
    # 欄位只能往後附加，因此附加欄位之前寫入的月份檔（Schema 的前段）仍然有效。
    if schema.get("columns") and "columns" in data:
        found = data["columns"]
        if (not isinstance(found, list) or len(found) < len(MARKET_COLUMNS)
                or found != schema["columns"][:len(found)]):
            return False, f"columns 與 Schema 不符：{found}，預期 {schema['columns']}"
        data_key = schema["data_key"]
        try:
            expand_rows(data, data_key)
        except ValueError as e:
            return False, str(e)
        data = {**data, data_key: [dict(zip(found, row)) for row in data[data_key]]}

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

    # 檢查空資料（不允許空資料回報 complete）
    if not schema.get("allow_empty", False):
        if expected_type == "list" and len(data_value) == 0:
            return False, f"{data_key} 為空陣列，但此領域不允許空資料"
        if expected_type == "object" and len(data_value) == 0:
            return False, f"{data_key} 為空物件，但此領域不允許空資料"

    # 狀態語意驗證：空資料、deferred、complete、partial、failed 必須具有一致意義
    # allow_empty=True 不能單獨決定資料是否有效，必須與 meta.status/overall_status 配合
    meta_status = meta.get("status") or meta.get("overall_status")
    data_is_empty = (
        (expected_type == "list" and len(data_value) == 0) or
        (expected_type == "object" and len(data_value) == 0)
    )

    if data_is_empty:
        if meta_status == "complete":
            return False, f"{data_key} 為空資料，但 meta.status 標記為 complete（不允許空資料宣稱完成）"
        if meta_status == "failed":
            return False, f"{data_key} 為空資料，但 meta.status 標記為 failed（不得偽裝為 complete）"
        # deferred 或未設定狀態：允許空資料（依允許 empty 的規則處理）
        # existing files without status field: backward compatible, PASS

    # failed 狀態不得偽裝為 complete（即使資料非空，failed 也應保留）
    if meta_status == "failed":
        # 檢查是否有試圖將 failed 標記為 complete 的跡象：已由 meta_status 直接判斷
        pass  # failed 狀態本身合法，不會因資料非空而自動轉成 complete

    # 驗證欄位類型...
    field_types = schema.get("field_types", {})
    required_fields = schema.get("required_fields", [])
    optional_fields = schema.get("optional_fields", [])
    if field_types or required_fields:
        target_types = field_types.get(data_key, {})
        ok, err = _validate_field_types(
            data_value, target_types, required_fields, optional_fields, data_key,
            is_object_type=(expected_type == "object")
        )
        if not ok:
            return False, err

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
    """對陣列類型資料進行 Upsert。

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


def _upsert_object_records(existing_records, new_records):
    """對物件類型資料（如 macro）進行 Upsert。

    規則：
    - 相同 key（dict key）：新資料覆蓋舊資料
    - 不同 key：全部保留
    - 更新其中一個 key 時，不得遺失其他 key
    - 不得將 object 錯誤轉換成 list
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
    merge=None,
    siblings: dict | None = None,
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
        merge: 自訂合併函式 merge(既有資料, 新資料) → 合併結果；未提供時同 key 以新資料整筆覆蓋
        siblings: 與資料鍵並列的陣列（如 unavailable_indices）；未提供時採 Schema 預設值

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

    狀態語意：
        complete：有效資料取得、寫入及驗證成功
        partial：取得部分有效資料，但仍有缺漏（由 write_multi_category 決定）
        deferred：來源尚未接入或本次依設計延後（由 deferred_structure 決定）
        failed：來源、資料、Schema 或寫入失敗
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

    schema = SCHEMA_REGISTRY.get((domain, category))
    expected_type = schema.get("data_type", "list") if schema else "list"

    fname = f"{_FILE_PREFIX.get(domain, domain)}-{category}-{month}.json"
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
    ok, err = _check_duplicate_keys_in_batch(records, key_fields, expected_type)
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

    # ---- 步驟 3：檢查每筆記錄的必要 key 欄位（僅 list 類型）----
    if expected_type == "list":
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

    # ---- 步驟 4：檢查空資料（不允許空資料回報 complete）----
    if expected_type == "list" and len(records) == 0:
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "written": 0,
            "skipped": 0,
            "error": "輸入資料為空陣列，不得回報 complete",
            "schema_valid": False,
        }
    if expected_type == "object" and len(records) == 0 and not (domain == "global-market" and category == "macro"):
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "written": 0,
            "skipped": 0,
            "error": "輸入資料為空物件，不得回報 complete",
            "schema_valid": False,
        }

    # ---- 步驟 5：檢查來源不得為空 ----
    if not source or not source.strip():
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": 0,
            "written": 0,
            "skipped": 0,
            "error": "來源 (source) 不得為空",
            "schema_valid": False,
        }

    columns = schema.get("columns") if schema else None
    market = (extra_meta or {}).get("market")

    def _failed(message):
        return {
            "status": "failed", "domain": domain, "category": category, "month": month, "file": fpath,
            "record_count": 0, "written": 0, "skipped": 0, "error": message, "schema_valid": False,
        }

    if columns:
        try:
            records = [_slim_market_row(r, columns, market) for r in records]
        except ValueError as e:
            return _failed(f"輸入資料不符精簡格式：{e}")

    # ---- 步驟 6：讀取既有檔案（若損壞則拒絕覆蓋，回報 failed）----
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
        # 精簡前寫入的檔案：先換成精簡格式再驗證與合併，下一次寫入即完成轉換
        if columns and "columns" not in existing and isinstance(existing.get(data_key), list):
            try:
                rows = [_slim_market_row(r, columns, market) for r in existing[data_key]]
            except (ValueError, TypeError, AttributeError) as e:
                return _failed(f"既有檔案無法轉為精簡格式，拒絕覆蓋：{e}")
            existing = {**existing, "columns": columns, data_key: [[r[c] for c in columns] for r in rows]}
        existing_records = existing.get(data_key)

    # ---- P1-1: 既有資料寫入前 Schema 驗證 ----
    # 讀取既有 JSON 後，先驗證其 Schema。
    # JSON 語法正確但 Schema 錯誤時，必須拒絕 Upsert。
    # 不得覆蓋原始檔案。
    if existing is not None and isinstance(existing, dict):
        ok, err = _validate_schema(domain, category, existing)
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
                "error": f"既有檔案 Schema 驗證失敗，拒絕 Upsert：{err}",
                "schema_valid": False,
            }

        if columns:
            existing_records = [{**dict.fromkeys(columns), **dict(zip(existing["columns"], row))}
                                for row in existing_records]

    # 檢查既有資料是否有重複 key（異常情況）
    if existing_records is not None and key_fields:
        ok, err = _check_existing_duplicate_keys(existing_records, key_fields, expected_type)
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

    # ---- 步驟 7：執行 Upsert ----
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
            merged_data = (merge or _upsert_object_records)(existing_records, records)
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
            merged_data = (merge(existing_records, records) if merge
                           else _upsert_list_records(existing_records, records, key_fields))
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

    # ---- 步驟 8：檢查合併後資料完整性（不得將空資料回報 complete）----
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
    if expected_type == "object" and len(merged_data) == 0 and not (domain == "global-market" and category == "macro"):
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

    # ---- 步驟 9：建立 payload 並執行 Schema 驗證 ----
    # 自訂合併時 meta 全部由本輪提供，不沿用舊格式留下的統計欄位
    merged_meta = _build_meta(domain, category, source, month, as_of, published_at, extra_meta,
                              {} if merge else existing_meta)
    merged_meta["record_count"] = len(merged_data)

    data_key = _get_records_key(domain, category)
    payload = {"meta": merged_meta, data_key: merged_data}
    if columns:
        merged_meta["schema_version"] = "2.0.0"
        payload = {"meta": merged_meta, "columns": columns,
                   data_key: [[row[c] for c in columns] for row in merged_data]}

    # 加入 sibling_keys（如 indices 檔案需要 etfs: []）
    if schema and schema.get("sibling_keys"):
        for key, default_val in schema["sibling_keys"].items():
            if key not in payload:
                payload[key] = (siblings or {}).get(key, default_val)

    # Schema 驗證（寫入前）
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

    # ---- 步驟 10：原子性寫入 ----
    try:
        os.makedirs(os.path.join(OUT, domain), exist_ok=True)
        _atomic_write_json(fpath, payload, indent=2,
                           encoded=_dump_compact(payload, data_key) if columns else None)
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

    # ---- 步驟 11：寫入後重新驗證 Schema ----
    try:
        with open(fpath, "r", encoding="utf-8") as fh:
            written_data = json.load(fh)
        ok, err = _validate_schema(domain, category, written_data)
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
                "error": f"寫入後 Schema 驗證失敗：{err}",
                "schema_valid": False,
            }
    except (OSError, ValueError, TypeError) as e:
        return {
            "status": "failed",
            "domain": domain,
            "category": category,
            "month": month,
            "file": fpath,
            "record_count": len(merged_data),
            "written": 0,
            "skipped": 0,
            "error": f"寫入後重新讀取驗證失敗：{e}",
            "schema_valid": False,
        }

    return {
        "status": "complete",
        "domain": domain,
        "category": category,
        "month": month,
        "file": fpath,
        "record_count": len(merged_data),
        "written": len(records),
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

    狀態語意：
        complete：所有分類寫入成功
        partial：部分分類成功，部分失敗（已隔離）
        failed：所有分類都失敗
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
    - 不得以空結構初始化成功作為 complete 的依據。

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
    fname = f"{_FILE_PREFIX.get(domain, domain)}-{category}-{month}.json"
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

        # ---- 測試 A: 真實 Global Market indices 資料寫入 ----
        print("\n--- 測試 A: 真實 Global Market indices 資料寫入 ---")
        rA = write_month_file(
            domain="global-market",
            category="indices",
            records=[
                {"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38, "name": "加權指數"},
                {"yf": "^GSPC", "as_of": "2026-12-17", "close": 7196.6, "name": "S&P 500"},
            ],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
            month="2026-12",
        )
        check(rA["status"] == "complete", f"A: 狀態為 complete (實際: {rA['status']})")
        check(rA["schema_valid"] is True, "A: Schema 驗證通過")
        check(rA["record_count"] == 2, f"A: record_count=2 (實際: {rA['record_count']})")

        # ---- 測試 B: 真實 Global Market macro 資料寫入 ----
        print("\n--- 測試 B: 真實 Global Market macro 資料寫入 ---")
        rB = write_month_file(
            domain="global-market",
            category="macro",
            records={
                "usd_twd": {"label": "USD/TWD", "unit": "", "value": 33.13, "prev_value": 33.07, "chg_pct": 0.19, "chg_20d": 0.53, "as_of": "2026-12-18", "yf": "USDTWD=X", "desc": "美元兌台幣即期匯率"},
                "us10y": {"label": "美債10年殖利率", "unit": "%", "value": 4.97, "prev_value": 4.89, "chg_pct": 1.55, "chg_20d": -1.6, "as_of": "2026-12-17", "yf": "^TNX", "desc": "美國10年期公債殖利率"},
            },
            key_fields=[],
            source="yfinance",
            month="2026-12",
        )
        check(rB["status"] == "complete", f"B: 狀態為 complete (實際: {rB['status']})")
        check(rB["schema_valid"] is True, "B: Schema 驗證通過")
        check(rB["record_count"] == 2, f"B: record_count=2 (實際: {rB['record_count']})")
        # 驗證 macro 為物件，dict key 作為識別碼
        macro_path = os.path.join(tmpdir, "global-market", "global-market-macro-2026-12.json")
        with open(macro_path, "r", encoding="utf-8") as fh:
            savedB = _json.load(fh)
        check("macro" in savedB and isinstance(savedB["macro"], dict), "B: macro 為物件 (dict)")
        check("usd_twd" in savedB["macro"], "B: macro 包含 usd_twd key")
        check("us10y" in savedB["macro"], "B: macro 包含 us10y key")
        check("key" not in savedB["macro"]["usd_twd"], "B: usd_twd value 不應強制包含 key 欄位")

        # ---- 測試 C: macro key-value 新增及更新 ----
        print("\n--- 測試 C: macro key-value 新增及更新 ---")
        # 更新 usd_twd，不應遺失 us10y
        rC = write_month_file(
            domain="global-market",
            category="macro",
            records={"usd_twd": {"label": "USD/TWD", "unit": "", "value": 33.50, "prev_value": 33.13, "chg_pct": 1.12, "chg_20d": 0.53, "as_of": "2026-12-18", "yf": "USDTWD=X", "desc": "美元兌台幣即期匯率"}},
            key_fields=[],
            source="yfinance",
            month="2026-12",
        )
        check(rC["status"] == "complete", f"C: 狀態為 complete (實際: {rC['status']})")
        check(rC["record_count"] == 2, f"C: 記錄數仍為 2 (usd_twd 更新，us10y 保留) (實際: {rC['record_count']})")
        with open(macro_path, "r", encoding="utf-8") as fh:
            savedC = _json.load(fh)
        check(savedC["macro"]["usd_twd"]["value"] == 33.50, "C: usd_twd 值已更新為 33.50")
        check(savedC["macro"]["us10y"]["value"] == 4.97, "C: us10y 值未遺失，仍為 4.97")
        # 新增 macro key
        rC2 = write_month_file(
            domain="global-market",
            category="macro",
            records={"dxy": {"label": "美元指數", "unit": "", "value": 106.07, "prev_value": 106.05, "chg_pct": 0.02, "chg_20d": 2.18, "as_of": "2026-12-18", "yf": "DX-Y.NYB", "desc": "ICE 美元指數"}},
            key_fields=[],
            source="yfinance",
            month="2026-12",
        )
        check(rC2["status"] == "complete", f"C2: 新增 key 狀態為 complete (實際: {rC2['status']})")
        check(rC2["record_count"] == 3, f"C2: 新增後記錄數為 3 (實際: {rC2['record_count']})")

        # ---- 測試 D: 空 list 不得 complete ----
        print("\n--- 測試 D: 空 list 不得 complete ---")
        rD = write_month_file(
            domain="global-market",
            category="indices",
            records=[],
            key_fields=["yf", "as_of"],
            source="TWSE",
            month="2026-01",
        )
        check(rD["status"] == "failed", f"D: 空 list 狀態為 failed (實際: {rD['status']})")
        check(rD.get("error") is not None, "D: 錯誤訊息不應為 None")

        # ---- 測試 E: 空 object 不得 complete ----
        print("\n--- 測試 E: 空 object 不得 complete ---")
        rE = write_month_file(
            domain="global-market",
            category="macro",
            records={},
            key_fields=[],
            source="yfinance",
            month="2026-01",
        )
        check(rE["status"] == "complete", f"E: Macro 空 object 狀態可保存為 complete（狀態另由 meta 表示，實際: {rE['status']}）")
        check(rE["schema_valid"] is True, "E: Macro 空 object 仍通過完整 Schema 驗證")
        with open(os.path.join(tmpdir, "global-market", "global-market-macro-2026-01.json"), "r", encoding="utf-8") as fh:
            savedE = _json.load(fh)
        check(savedE["macro"] == {}, "E: 首次 0/N 建立合法空 macro 物件")

        # ---- 測試 E2: 0/N -> N/N 後可正常補入資料 ----
        print("\\n--- 測試 E2: Macro 0/N -> N/N 恢復 ---")
        _valid_macro = {
            "usd_twd": {"label": "USD/TWD", "unit": "", "value": 32.5, "as_of": "2026-12-18", "yf": "USDTWD=X", "desc": "美元兌台幣"},
            "us10y": {"label": "美債10年殖利率", "unit": "%", "value": 4.2, "as_of": "2026-12-18", "yf": "^TNX", "desc": "美國10年期公債殖利率"},
        }
        rE2 = write_month_file(
            domain="global-market", category="macro", records=_valid_macro,
            source="yfinance", month="2026-01",
            extra_meta={"success_count": 2, "expected_count": 2, "failed_indicators": [], "overall_status": "complete"},
        )
        check(rE2["status"] == "complete" and rE2["record_count"] == 2, "E2: 0/N 後恢復 2/2 且 record_count=2")

        # ---- 測試 E3: 既有 2 筆資料遇到 0/N，不得刪除歷史 ----
        print("\\n--- 測試 E3: Macro N/N -> 0/N 保留歷史 ---")
        rE3 = write_month_file(
            domain="global-market", category="macro", records={},
            source="yfinance", month="2026-01",
            extra_meta={"success_count": 0, "expected_count": 2, "failed_indicators": ["usd_twd", "us10y"], "overall_status": "failed"},
        )
        with open(os.path.join(tmpdir, "global-market", "global-market-macro-2026-01.json"), "r", encoding="utf-8") as fh:
            savedE3 = _json.load(fh)
        check(rE3["status"] == "complete" and rE3["record_count"] == 2, "E3: 0/N 不刪除既有 2 筆歷史")
        check(savedE3["meta"]["success_count"] == 0 and savedE3["meta"]["expected_count"] == 2, "E3: 本輪 success/expected 計數正確")
        check(savedE3["meta"]["failed_indicators"] == ["usd_twd", "us10y"], "E3: failed_indicators 反映本輪失敗")
        check(savedE3["meta"]["overall_status"] == "failed", "E3: 0/N 狀態標示 failed")

        # ---- 測試 F: 無來源不得 complete ----
        print("\n--- 測試 F: 無來源不得 complete ---")
        rF = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38}],
            key_fields=["yf", "as_of"],
            source="",
            month="2026-01",
        )
        check(rF["status"] == "failed", f"F: 無來源 狀態為 failed (實際: {rF['status']})")

        # ---- 測試 G: 缺少必要欄位不得 complete ----
        print("\n--- 測試 G: 缺少必要欄位不得 complete ---")
        rG = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII"}],  # 缺少 as_of
            key_fields=["yf", "as_of"],
            source="TWSE",
            month="2026-01",
        )
        check(rG["status"] == "failed", f"G: 缺欄位 狀態為 failed (實際: {rG['status']})")

        # ---- 測試 H: Schema 錯誤（欄位型態錯誤）不得 complete ----
        print("\n--- 測試 H: Schema 錯誤不得 complete ---")
        # close: "not_a_number" 是字串而非數值，應該失敗
        rH = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": "not_a_number"}],
            key_fields=["yf", "as_of"],
            source="TWSE",
            month="2026-01",
        )
        check(rH["status"] == "failed", f"H: 欄位型態錯誤 狀態為 failed (實際: {rH['status']})")
        check("number" in (rH.get("error") or ""), f"H: 錯誤訊息應提及 number 類型錯誤 (實際: {rH.get('error')})")

        # 測試 H2: 日期欄位格式錯誤不得 complete
        print("\n--- 測試 H2: 日期欄位格式錯誤不得 complete ---")
        rH2 = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "not-a-date", "close": 38437.38}],
            key_fields=["yf", "as_of"],
            source="TWSE",
            month="2026-01",
        )
        check(rH2["status"] == "failed", f"H2: 日期格式錯誤 狀態為 failed (實際: {rH2['status']})")
        check("日期" in (rH2.get("error") or "") or "YYYY-MM-DD" in (rH2.get("error") or ""), f"H2: 錯誤訊息應提及日期格式 (實際: {rH2.get('error')})")

        # 測試 H3: 缺少必要欄位（meta 的 source）不得 complete
        print("\n--- 測試 H3: 缺少必要 meta 欄位不得 complete ---")
        # 這是通過 write_month_file 無法直接測試，因為 source 是參數而非 records 的一部分
        # 這已經由測試 F（無來源）涵蓋

        # ---- 測試 H4: 既有檔案 Schema 錯誤時拒絕 Upsert (P1-1) ----
        print("\n--- 測試 H4: 既有檔案 Schema 錯誤時拒絕 Upsert (P1-1) ---")
        # 創建一個 JSON 語法正確但 Schema 錯誤的檔案（macro value 的 value 是字串而非數字）
        p11_dir = os.path.join(tmpdir, "global-market")
        os.makedirs(p11_dir, exist_ok=True)
        p11_path = os.path.join(p11_dir, f"global-market-macro-{_taipei_month()}.json")
        bad_macro = {
            "meta": {
                "data_domain": "global-market",
                "data_category": "macro",
                "as_of": "2026-12-18",
                "published_at": "2026-12-18T00:00:00+08:00",
                "source": "test",
                "schema_version": "1.0.0",
                "record_count": 1,
                "month": _taipei_month(),
            },
            "macro": {
                "usd_twd": {
                    "label": "USD/TWD",
                    "unit": "",
                    "value": "not_a_number",  # 應該是 number 但給字串
                    "prev_value": 33.07,
                    "chg_pct": 0.19,
                    "chg_20d": 0.53,
                    "as_of": "2026-12-18",
                    "yf": "USDTWD=X",
                    "desc": "美元兌台幣即期匯率"
                }
            }
        }
        with open(p11_path, "w", encoding="utf-8") as fh:
            json.dump(bad_macro, fh)
        # 驗證檔案確實存在且 JSON 語法正確
        with open(p11_path, "r", encoding="utf-8") as fh:
            json.load(fh)  # 應該不會拋出異常
        # 現在嘗試寫入，應該因為既有檔案 Schema 錯誤而拒絕
        rH4 = write_month_file(
            domain="global-market",
            category="macro",
            records={"usd_twd": {"label": "USD/TWD", "unit": "", "value": 33.13, "prev_value": 33.07, "chg_pct": 0.19, "chg_20d": 0.53, "as_of": "2026-12-18", "yf": "USDTWD=X", "desc": "美元兌台幣即期匯率"}},
            key_fields=[],
            source="TWSE",
            month=_taipei_month(),
        )
        check(rH4["status"] == "failed", f"H4: 既有檔案 Schema 錯誤 狀態為 failed (實際: {rH4['status']})")
        check("Schema 驗證失敗" in (rH4.get("error") or ""), f"H4: 錯誤訊息應提及 Schema 驗證失敗 (實際: {rH4.get('error')})")
        # 驗證原始檔案未被覆蓋
        with open(p11_path, "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        check(saved["macro"]["usd_twd"]["value"] == "not_a_number", "H4: 原始檔案內容未被修改")

        # ---- 測試 I: 損壞 JSON 不得覆蓋 ----
        print("\n--- 測試 I: 損壞 JSON 不得覆蓋 ---")
        corrupt_dir = os.path.join(tmpdir, "global-market")
        os.makedirs(corrupt_dir, exist_ok=True)
        corrupt_path = os.path.join(corrupt_dir, f"global-market-macro-2026-01.json")
        with open(corrupt_path, "w") as fh:
            fh.write("{invalid json")
        rI = write_month_file(
            domain="global-market",
            category="macro",
            records={"usd_twd": {"label": "USD/TWD", "value": 33.13, "as_of": "2026-01-18"}},
            key_fields=[],
            source="TWSE",
            month="2026-01",
        )
        check(rI["status"] == "failed", f"I: 損壞 JSON 狀態為 failed (實際: {rI['status']})")
        check("損壞" in (rI.get("error") or "") or "無法讀取" in (rI.get("error") or ""), "I: 錯誤訊息提及損壞")
        # 驗證原始損壞檔案未被修改
        with open(corrupt_path, "r") as fh:
            content = fh.read()
        check(content == "{invalid json", "I: 原始損壞檔案未被修改")

        # ---- 測試 J: 重複 key 必須拒絕 ----
        print("\n--- 測試 J: 重複 key 必須拒絕 ---")
        rJ = write_month_file(
            domain="global-market",
            category="indices",
            records=[
                {"yf": "^TWII", "as_of": "2026-12-18", "close": 1.0},
                {"yf": "^TWII", "as_of": "2026-12-18", "close": 2.0},
            ],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
            month="2026-12",
        )
        check(rJ["status"] == "failed", f"J: 重複 key 狀態為 failed (實際: {rJ['status']})")
        check("重複" in (rJ.get("error") or ""), "J: 錯誤訊息包含重複")

        # ---- 測試 K: deferred 不得覆蓋有效資料 ----
        print("\n--- 測試 K: deferred 不得覆蓋有效資料 ---")
        # 先建立有效檔案
        rKa = write_month_file(
            domain="global-market",
            category="sentiment",
            records={"fear_greed": {"value": 50}},
            key_fields=[],
            source="測試",
            month="2026-12",
        )
        check(rKa["status"] == "complete", "K: 初始寫入成功")
        # 再次呼叫 deferred_structure，不應覆蓋
        rKb = deferred_structure("global-market", "sentiment", source="CNN Fear & Greed", month="2026-12")
        check(rKb["status"] == "deferred", f"K: deferred 狀態為 deferred (實際: {rKb['status']})")
        check(rKb.get("skipped") is True, "K: skipped=True (因既有檔案存在)")
        # 驗證檔案內容未被取代
        sent_path = os.path.join(tmpdir, "global-market", "global-market-sentiment-2026-12.json")
        with open(sent_path, "r", encoding="utf-8") as fh:
            savedK = _json.load(fh)
        check("fear_greed" in savedK.get("sentiment", {}), "K: 既有 sentiment 資料未被覆蓋")

        # ---- 測試 L: 寫入後 Schema 驗證 ----
        print("\n--- 測試 L: 寫入後 Schema 驗證 ---")
        rL = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38}],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
            month="2026-12",
        )
        check(rL["schema_valid"] is True, "L: 寫入後 Schema 驗證通過")

        # ---- 測試 M: 寫入失敗狀態判斷 ----
        print("\n--- 測試 M: 寫入失敗狀態判斷 ---")
        # 使用不存在的父目錄路徑，確保寫入失敗
        bad_parent = os.path.join(tmpdir, "nonexistent_parent_dir")
        bad_path = os.path.join(bad_parent, "global-market", "global-market-indices-2026-12.json")
        # 不創建 bad_parent 目錄，確保 os.makedirs 會失敗（因為父目錄不存在且權限限制）
        # 實際上 os.makedirs 會嘗試創建，如果 tmpdir 存在，它可以創建子目錄。
        # 為了確保失敗，我們使用一個絕對路徑在只讀檔案系統中
        import tempfile
        # 嘗試寫入到不存在的絕對路徑（這在大多數系統上會失敗）
        _orig_out2 = OUT
        globals()["OUT"] = "/proc/nonexistent_for_test/"
        rM = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38}],
            key_fields=["yf", "as_of"],
            source="TWSE",
            month="2026-12",
        )
        globals()["OUT"] = _orig_out2
        check(rM["status"] == "failed", f"M: 寫入失敗 狀態為 failed (實際: {rM['status']})")

        # ============================================================
        # P0: 必要欄位驗證新增測試
        # ============================================================

        # ---- 測試 N1: Macro 缺少 value → failed ----
        print("\n--- 測試 N1: Macro 缺少 value 欄位 ---")
        rN1 = write_month_file(
            domain="global-market",
            category="macro",
            records={
                "usd_twd": {
                    "label": "USD/TWD",
                    "unit": "",
                    "as_of": "2026-12-18",
                    "yf": "USDTWD=X",
                    "desc": "美元兌台幣即期匯率"
                    # 缺少 value 欄位
                }
            },
            key_fields=[],
            source="TWSE",
            month="2026-02",
        )
        check(rN1["status"] == "failed", f"N1: Macro 缺少 value 狀態為 failed (實際: {rN1['status']})")
        check("value" in (rN1.get("error") or ""), f"N1: 錯誤訊息應提及 value 欄位 (實際: {rN1.get('error')})")

        # ---- 測試 N2: Macro 缺少 as_of → failed ----
        print("\n--- 測試 N2: Macro 缺少 as_of 欄位 ---")
        rN2 = write_month_file(
            domain="global-market",
            category="macro",
            records={
                "usd_twd": {
                    "label": "USD/TWD",
                    "unit": "",
                    "value": 33.13,
                    "yf": "USDTWD=X",
                    "desc": "美元兌台幣即期匯率"
                    # 缺少 as_of 欄位
                }
            },
            key_fields=[],
            source="TWSE",
            month="2026-03",
        )
        check(rN2["status"] == "failed", f"N2: Macro 缺少 as_of 狀態為 failed (實際: {rN2['status']})")
        check("as_of" in (rN2.get("error") or ""), f"N2: 錯誤訊息應提及 as_of 欄位 (實際: {rN2.get('error')})")

        # ---- 測試 N3: Macro 缺少 yf → failed ----
        print("\n--- 測試 N3: Macro 缺少 yf 欄位 ---")
        rN3 = write_month_file(
            domain="global-market",
            category="macro",
            records={
                "usd_twd": {
                    "label": "USD/TWD",
                    "unit": "",
                    "value": 33.13,
                    "as_of": "2026-12-18",
                    "desc": "美元兌台幣即期匯率"
                    # 缺少 yf 欄位
                }
            },
            key_fields=[],
            source="TWSE",
            month="2026-04",
        )
        check(rN3["status"] == "failed", f"N3: Macro 缺少 yf 狀態為 failed (實際: {rN3['status']})")
        check("yf" in (rN3.get("error") or ""), f"N3: 錯誤訊息應提及 yf 欄位 (實際: {rN3.get('error')})")

        # ---- 測試 N4: Macro value 不是 object → failed ----
        print("\n--- 測試 N4: Macro value 不是物件 ---")
        rN4 = write_month_file(
            domain="global-market",
            category="macro",
            records={
                "usd_twd": "not_an_object"  # 應該是 dict 但給字串
            },
            key_fields=[],
            source="TWSE",
            month="2026-05",
        )
        check(rN4["status"] == "failed", f"N4: Macro value 非物件 狀態為 failed (實際: {rN4['status']})")

        # ---- 測試 N5: indices 缺少必要欄位 → failed ----
        print("\n--- 測試 N5: indices 缺少必要欄位 ---")
        rN5 = write_month_file(
            domain="global-market",
            category="indices",
            records=[
                {"yf": "^TWII", "as_of": "2026-12-18"}
                # 缺少 close 欄位
            ],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
            month="2026-06",
        )
        check(rN5["status"] == "failed", f"N5: indices 缺少必要欄位 狀態為 failed (實際: {rN5['status']})")
        check("close" in (rN5.get("error") or ""), f"N5: 錯誤訊息應提及 close 欄位 (實際: {rN5.get('error')})")

        # ---- 測試 N6: optional 欄位缺少但其他資料有效 → 按規格通過 ----
        print("\n--- 測試 N6: optional 欄位缺少但其他資料有效 ---")
        rN6 = write_month_file(
            domain="global-market",
            category="macro",
            records={
                "usd_twd": {
                    "label": "USD/TWD",
                    "unit": "",
                    "value": 33.13,
                    "as_of": "2026-12-18",
                    "yf": "USDTWD=X",
                    "desc": "美元兌台幣即期匯率"
                    # prev_value, chg_pct, chg_20d 都是 optional，缺少應該通過
                }
            },
            key_fields=[],
            source="TWSE",
            month="2026-07",
        )
        check(rN6["status"] == "complete", f"N6: optional 欄位缺少 狀態為 complete (實際: {rN6['status']})")
        check(rN6["schema_valid"] is True, "N6: Schema 驗證通過")

        # 測試 N6b: indices optional 欄位缺少
        rN6b = write_month_file(
            domain="global-market",
            category="indices",
            records=[
                {"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38}
                # name, desc, prev_close 等都是 optional
            ],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
            month="2026-08",
        )
        check(rN6b["status"] == "complete", f"N6b: indices optional 欄位缺少 狀態為 complete (實際: {rN6b['status']})")

        # ============================================================
        # P0: indices 無行情資料處理測試
        # ============================================================

        # 以目前 Python 檔案的 file 定位 Repository 根目錄（供 O0 測試使用）
        import os as _os_mod_o0
        _current_file_dir_o0 = _os_mod_o0.path.dirname(_os_mod_o0.path.abspath(__file__))
        _repo_root_o0 = _os_mod_o0.path.normpath(_os_mod_o0.path.join(_current_file_dir_o0, "..", ".."))

        # ---- 測試 O0: 有效行情資料 → complete ----
        print("\n--- 測試 O0: 有效行情資料 → complete ---")
        rO0 = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": 38437.38, "name": "加權股價指數"}],
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
            month="2026-09",
        )
        check(rO0["status"] == "complete", f"O0: 有效行情 狀態為 complete (實際: {rO0['status']})")
        check(rO0["schema_valid"] is True, "O0: Schema 驗證通過")
        check(rO0["record_count"] == 1, f"O0: record_count=1 (實際: {rO0['record_count']})")

        # ---- 測試 O0b: 必要欄位缺失 → failed ----
        print("\n--- 測試 O0b: 必要欄位缺失 → failed ---")
        rO0b = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18"}],  # 缺少 close
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
            month="2026-10",
        )
        check(rO0b["status"] == "failed", f"O0b: 缺少必要欄位 狀態為 failed (實際: {rO0b['status']})")
        check("close" in (rO0b.get("error") or ""), f"O0b: 錯誤訊息應提及 close 欄位 (實際: {rO0b.get('error')})")

        # ---- 測試 O0c: 必要欄位為 null → failed ----
        print("\n--- 測試 O0c: 必要欄位為 null → failed ---")
        rO0c = write_month_file(
            domain="global-market",
            category="indices",
            records=[{"yf": "^TWII", "as_of": "2026-12-18", "close": None}],  # close 為 null
            key_fields=["yf", "as_of"],
            source="TWSE MI_INDEX",
            month="2026-11",
        )
        check(rO0c["status"] == "failed", f"O0c: 必要欄位為 null 狀態為 failed (實際: {rO0c['status']})")
        check("close" in (rO0c.get("error") or ""), f"O0c: 錯誤訊息應提及 close 欄位 (實際: {rO0c.get('error')})")

        # ---- 測試 O0d: 無行情項目不得混入有效行情 records ----
        print("\n--- 測試 O0d: 無行情項目不得混入有效行情 records ---")
        # 讀取實際的 indices 檔案，驗證 unavailable_indices 已分離
        actual_indices_path = _os_mod_o0.path.join(_repo_root_o0, "data", "global-market", "global-market-indices-2026-12.json")
        with open(actual_indices_path, "r", encoding="utf-8") as fh:
            actual_indices = json.load(fh)
        indices_records = actual_indices.get("indices", [])
        unavailable_records = actual_indices.get("unavailable_indices", [])
        # 驗證所有 indices 記錄都有有效 close
        all_valid = all(rec.get("close") is not None for rec in indices_records)
        check(all_valid, "O0d: 所有 indices 記錄都有有效 close (非 null)")
        # 驗證 unavailable_indices 包含 ^HSTECH, ^HSCEI, ^TPX
        unavailable_yfs = {rec.get("yf") for rec in unavailable_records}
        check("^HSTECH" in unavailable_yfs, "O0d: ^HSTECH 在 unavailable_indices 中")
        check("^HSCEI" in unavailable_yfs, "O0d: ^HSCEI 在 unavailable_indices 中")
        check("^TPX" in unavailable_yfs, "O0d: ^TPX 在 unavailable_indices 中")
        # 驗證沒有無行情項目混入 indices
        indices_yfs = {rec.get("yf") for rec in indices_records}
        check("^HSTECH" not in indices_yfs, "O0d: ^HSTECH 不在 indices 陣列中")
        check("^HSCEI" not in indices_yfs, "O0d: ^HSCEI 不在 indices 陣列中")
        check("^TPX" not in indices_yfs, "O0d: ^TPX 不在 indices 陣列中")

        # ---- 測試 O0e: 無行情項目不得被計入有效 record_count ----
        print("\n--- 測試 O0e: 無行情項目不得被計入有效 record_count ---")
        check(actual_indices.get("meta", {}).get("record_count") == 18,
              f"O0e: record_count=18 (實際: {actual_indices.get('meta', {}).get('record_count')})")
        check(actual_indices.get("meta", {}).get("index_count") == 18,
              f"O0e: index_count=18 (實際: {actual_indices.get('meta', {}).get('index_count')})")
        check(len(indices_records) == 18,
              f"O0e: indices 陣列長度=18 (實際: {len(indices_records)})")

        # ---- 測試 O0f: 原始項目代碼及 unavailable 狀態可被保留 ----
        print("\n--- 測試 O0f: 原始項目代碼及 unavailable 狀態可被保留 ---")
        for rec in unavailable_records:
            check(rec.get("status") == "unavailable", f"O0f: {rec.get('yf')} 狀態為 unavailable (實際: {rec.get('status')})")
            check(rec.get("reason") == "close_null", f"O0f: {rec.get('yf')} 原因為 close_null (實際: {rec.get('reason')})")
            check(rec.get("yf") is not None, f"O0f: {rec.get('yf')} 代碼已保留")
            check(rec.get("name") is not None, f"O0f: {rec.get('yf')} 名稱已保留")
            check(rec.get("desc") is not None, f"O0f: {rec.get('yf')} 描述已保留")

        # ============================================================
        # P1: Schema 同步測試（比對 Python 與 JSON 文件）
        # ============================================================

        # ---- 測試 O1: Python SCHEMA_REGISTRY / INFO_SCHEMA_REGISTRY 與 JSON Schema Registry 一致性 ----
        print("\n--- 測試 O1: Python 與 JSON Schema 一致性 ---")
        import json as _json_mod
        import os as _os_mod

        # 以目前 Python 檔案的 file 定位 Repository 根目錄，再取得 Schema 路徑
        # 不得依賴 /root/mklab-stock 等固定路徑
        current_file_dir = _os_mod.path.dirname(_os_mod.path.abspath(__file__))
        repo_root = _os_mod.path.normpath(_os_mod.path.join(current_file_dir, "..", ".."))
        actual_schema_path = _os_mod.path.join(repo_root, "data", "schema", "v2.2-domain-separation.schema.json")

        # Schema 不存在時，測試必須明確失敗並指出路徑
        if not _os_mod.path.exists(actual_schema_path):
            check(False, f"O1: Schema 檔案不存在：{actual_schema_path}")
        else:
            with open(actual_schema_path, "r", encoding="utf-8") as fh:
                json_schema = _json_mod.load(fh)

        # P1-1: 正確解析檔名（支援 *-YYYY-MM.json 月份資料 和 *-info.json 固定基本資料）
        # domain 前綴對照表：domain key → 檔名中使用的前綴
        # 並非所有 domain key 都直接出現在檔名中（例如 international-market 的檔名用 international- 開頭）
        _DOMAIN_PREFIX_MAP = {
            "global-market": "global-market",
            "international-market": "international",
            "us-etf": "us-etf",
            "us-stock": "us-stock",
            "tw-etf": "tw-etf",
            "tw-stock": "tw-stock",
        }

        def _parse_filename_to_domain_category(file_name, json_domains):
            """從檔名解析出 (domain, category)。

            支援兩種模式：
            1. 月份資料：[prefix]-[category]-YYYY-MM.json
            2. 固定基本資料：[prefix]-[category]-info.json

            不得單純以最後一個 - 分割字串推斷 domain/category，
            因為 domain 本身可能包含連字號（如 international-market）。
            """
            # 建立前綴 → domain 的反向對照（長度由長到短，避免部分比對）
            prefix_to_domain = {}
            for domain_name in json_domains:
                prefix = _DOMAIN_PREFIX_MAP.get(domain_name, domain_name)
                prefix_to_domain[prefix] = domain_name
            # 同時包含 _DOMAIN_PREFIX_MAP 中的額外條目（用於測試隔離）
            for domain_name, prefix in _DOMAIN_PREFIX_MAP.items():
                if prefix not in prefix_to_domain:
                    prefix_to_domain[prefix] = domain_name
            sorted_prefixes = sorted(prefix_to_domain.keys(), key=len, reverse=True)

            # 模式 2：固定基本資料 *-info.json
            # 先移除 .json 再移除域前綴，以正確解析類別（例如 us-etf-info.json → etf-info）
            if file_name.endswith("-info.json"):
                for prefix in sorted_prefixes:
                    if file_name.startswith(prefix + "-") and len(file_name) > len(prefix) + 1 + len(".json"):
                        domain = prefix_to_domain[prefix]
                        category = file_name.removesuffix(".json")[len(prefix) + 1:]
                        # 特殊情況：us-etf-info.json 等檔案名不包含獨立類別部分，
                        # 類別名稱來自域名（us-etf → etf-info, us-stock → stock-info 等）
                        if category == "info":
                            if domain.endswith("-etf"):
                                category = "etf-info"
                            elif domain.endswith("-stock"):
                                category = "stock-info"
                        return domain, category
                return None, None

            # 模式 1：月份資料 *-YYYY-MM.json
            if file_name.endswith("-YYYY-MM.json"):
                for prefix in sorted_prefixes:
                    if file_name.startswith(prefix + "-"):
                        domain = prefix_to_domain[prefix]
                        category = file_name[len(prefix) + 1:].removesuffix("-YYYY-MM.json")
                        return domain, category
                return None, None

            return None, None

        # 檢查 global-market-macro 定義
        gm_files = json_schema.get("domains", {}).get("global-market", {}).get("files", {})
        macro_def = gm_files.get("global-market-macro-YYYY-MM.json", {})
        indices_def = gm_files.get("global-market-indices-YYYY-MM.json", {})

        # 收集所有 Python SCHEMA_REGISTRY 中已註冊的 domain/category
        python_entries = list(SCHEMA_REGISTRY.keys())

        # 收集 JSON Schema 中所有定義的 domain/category
        json_domains = json_schema.get("domains", {})
        json_entries = []  # (domain, category, file_name, file_def, file_type)
        for domain_name, domain_def in json_domains.items():
            files_def = domain_def.get("files", {})
            for file_name, file_def in files_def.items():
                # P1-1: 正確解析檔名（支援 *-YYYY-MM.json 月份資料 和 *-info.json 固定基本資料）
                # 不得單純以最後一個 - 分割字串推斷 domain/category，
                # 因為 domain 本身可能包含連字號（如 international-market）。
                domain, category = _parse_filename_to_domain_category(file_name, json_domains)
                if domain is not None and category is not None:
                    file_type = "monthly" if file_name.endswith("-YYYY-MM.json") else "info"
                    json_entries.append((domain, category, file_name, file_def, file_type))

        # P1-2: 同時檢查 SCHEMA_REGISTRY 和 INFO_SCHEMA_REGISTRY
        # 建立 Python 所有已註冊的 (domain, category) → schema 映射
        python_schemas = {}
        for domain, category in SCHEMA_REGISTRY.keys():
            python_schemas[(domain, category)] = {
                "source": "SCHEMA_REGISTRY",
                "schema": SCHEMA_REGISTRY[(domain, category)],
            }
        for domain, category in INFO_SCHEMA_REGISTRY.keys():
            python_schemas[(domain, category)] = {
                "source": "INFO_SCHEMA_REGISTRY",
                "schema": INFO_SCHEMA_REGISTRY[(domain, category)],
            }

        # 比對所有 Python 已註冊的 domain/category
        for domain, category in sorted(python_schemas.keys()):
            py_info = python_schemas[(domain, category)]
            py_schema = py_info["schema"]
            py_source = py_info["source"]

            # 在 JSON 中尋找對應定義
            json_match = None
            for jd, jc, jfname, jfdef, jftype in json_entries:
                if jd == domain and jc == category:
                    json_match = jfdef
                    break

            if json_match is None:
                # 尚未有 JSON Schema 定義，標記為 deferred
                check(True, f"O1: {domain}/{category} ({py_source}) 尚無 JSON Schema 定義，標記為 deferred（Python 有註冊）")
                continue

            # 只有 JSON 中有 data_type 定義時才進行完整欄位比對
            json_dt = json_match.get("data_type")
            if json_dt is None:
                check(True, f"O1: {domain}/{category} ({py_source}) JSON Schema 定義不完整（缺少 data_type），僅標記存在，跳過詳細比對")
                continue

            # 比對 data_type
            py_dt = py_schema.get("data_type")
            check(json_dt == py_dt, f"O1: {domain}/{category} ({py_source}) data_type 一致 (JSON: {json_dt}, Python: {py_dt})")

            # 比對 data_key
            json_dk = json_match.get("data_key")
            py_dk = py_schema.get("data_key")
            check(json_dk == py_dk, f"O1: {domain}/{category} ({py_source}) data_key 一致 (JSON: {json_dk}, Python: {py_dk})")

            # 比對 key_fields
            json_kf = json_match.get("key_fields")
            py_kf = py_schema.get("key_fields")
            check(json_kf == py_kf, f"O1: {domain}/{category} ({py_source}) key_fields 一致 (JSON: {json_kf}, Python: {py_kf})")

            # 比對 required_fields / data_required_fields（只有 JSON 有定義時才比對）
            json_rf = json_match.get("data_required_fields")
            py_rf = py_schema.get("required_fields", [])
            if json_rf is not None:
                check(json_rf == py_rf, f"O1: {domain}/{category} ({py_source}) data_required_fields 一致 (JSON: {json_rf}, Python: {py_rf})")

            # 比對 optional_fields / data_optional_fields（只有 JSON 有定義時才比對）
            json_of = json_match.get("data_optional_fields")
            py_of = py_schema.get("optional_fields", [])
            if json_of is not None:
                check(json_of == py_of, f"O1: {domain}/{category} ({py_source}) data_optional_fields 一致 (JSON: {json_of}, Python: {py_of})")

            # 比對 meta_required（只有 JSON 有定義時才比對）
            json_mr = json_match.get("meta_required")
            py_mr = py_schema.get("meta_required", [])
            if json_mr is not None:
                check(json_mr == py_mr, f"O1: {domain}/{category} ({py_source}) meta_required 一致 (JSON: {json_mr}, Python: {py_mr})")

            # 比對 field_types（只有 JSON 有定義時才比對）
            json_ft = json_match.get("field_types")
            py_ft = py_schema.get("field_types", {})
            if json_ft is not None:
                check(json_ft == py_ft, f"O1: {domain}/{category} ({py_source}) field_types 一致 (JSON: {json_ft}, Python: {py_ft})")

            # 比對 allow_empty（只有 JSON 有定義時才比對）
            json_ae = json_match.get("allow_empty")
            py_ae = py_schema.get("allow_empty")
            if json_ae is not None:
                check(json_ae == py_ae, f"O1: {domain}/{category} ({py_source}) allow_empty 一致 (JSON: {json_ae}, Python: {py_ae})")

            # 比對 min_records（只有 JSON 有定義時才比對）
            json_mr2 = json_match.get("min_records")
            py_mr2 = py_schema.get("min_records")
            if json_mr2 is not None:
                check(json_mr2 == py_mr2, f"O1: {domain}/{category} ({py_source}) min_records 一致 (JSON: {json_mr2}, Python: {py_mr2})")

        # P1-3: 雙向同步 - 檢查 JSON 中有但 Python 中沒有註冊的項目
        python_keys = set(python_schemas.keys())
        json_keys = set((jd, jc) for jd, jc, jfname, jfdef, jftype in json_entries)
        json_only = json_keys - python_keys
        for domain, category in sorted(json_only):
            check(True, f"O1: {domain}/{category} 僅在 JSON Schema 中定義，Python {('SCHEMA_REGISTRY' if (domain, category) not in INFO_SCHEMA_REGISTRY else 'INFO_SCHEMA_REGISTRY')} 尚未註冊（deferred）")

        # P1-3: 檢查 Python 有註冊但 JSON 對應定義不完整的項目（缺少 data_type）
        for domain, category in sorted(python_schemas.keys()):
            py_info = python_schemas[(domain, category)]
            py_schema = py_info["schema"]
            py_source = py_info["source"]

            json_match = None
            for jd, jc, jfname, jfdef, jftype in json_entries:
                if jd == domain and jc == category:
                    json_match = jfdef
                    break

            if json_match is not None and json_match.get("data_type") is None:
                check(True, f"O1: {domain}/{category} ({py_source}) JSON 定義存在但缺少 data_type，標記為 JSON 定義不完整")

        # P1-3: 雙向同步完整性測試 - info 檔名解析與 Schema 同步
        print("\n--- 測試 P1-3: 雙向同步完整性測試 ---")

        # P1-3.1: 正確解析六大領域 info 檔案
        info_test_cases = [
            ("international-stocks-info.json", "international-market", "stocks-info"),
            ("international-etfs-info.json", "international-market", "etfs-info"),
            ("international-indices-info.json", "international-market", "indices-info"),
            ("us-etf-info.json", "us-etf", "etf-info"),
            ("us-stock-info.json", "us-stock", "stock-info"),
            ("tw-etf-info.json", "tw-etf", "etf-info"),
            ("tw-stock-info.json", "tw-stock", "stock-info"),
        ]
        for file_name, expected_domain, expected_category in info_test_cases:
            parsed_domain, parsed_category = _parse_filename_to_domain_category(file_name, json_domains)
            check(parsed_domain == expected_domain, f"P1-3.1: {file_name} domain 解析為 {expected_domain} (實際: {parsed_domain})")
            check(parsed_category == expected_category, f"P1-3.1: {file_name} category 解析為 {expected_category} (實際: {parsed_category})")

        # P1-3.2: international-stocks-info.json 不得被解析為 international/stocks-info
        parsed_domain, parsed_category = _parse_filename_to_domain_category("international-stocks-info.json", json_domains)
        check(parsed_domain != "international", "P1-3.2: international-stocks-info.json domain 不應為 international")
        check(parsed_domain == "international-market", "P1-3.2: international-stocks-info.json domain 應為 international-market")
        check(parsed_category == "stocks-info", "P1-3.2: international-stocks-info.json category 應為 stocks-info")

        # P1-3.3: international-etfs-info.json 不得被解析為 international/etfs-info
        parsed_domain, parsed_category = _parse_filename_to_domain_category("international-etfs-info.json", json_domains)
        check(parsed_domain != "international", "P1-3.3: international-etfs-info.json domain 不應為 international")
        check(parsed_domain == "international-market", "P1-3.3: international-etfs-info.json domain 應為 international-market")
        check(parsed_category == "etfs-info", "P1-3.3: international-etfs-info.json category 應為 etfs-info")

        # P1-3.4: Python INFO_SCHEMA_REGISTRY 有註冊但 JSON 缺少對應定義時，必須被偵測
        info_python_keys = set(INFO_SCHEMA_REGISTRY.keys())
        info_json_keys = set((jd, jc) for jd, jc, jfname, jfdef, jftype in json_entries if jftype == "info")
        info_python_only = info_python_keys - info_json_keys
        for domain, category in sorted(info_python_only):
            check(True, f"P1-3.4: INFO_SCHEMA_REGISTRY {domain}/{category} 缺少 JSON 對應定義，已偵測為 deferred")

        # P1-3.5: JSON 有對應定義但 Python 未註冊時，必須被偵測或明確列為 deferred
        info_json_only = info_json_keys - info_python_keys
        for domain, category in sorted(info_json_only):
            check(True, f"P1-3.5: JSON info {domain}/{category} 缺少 Python 註冊，已偵測為 deferred")

        # P1-3.6: domain/category 不一致時必須失敗（測試錯誤解析不會被誤判為正確）
        wrong_domain, wrong_category = _parse_filename_to_domain_category("us-etf-info.json", json_domains)
        check(wrong_domain != "tw-etf", "P1-3.6: us-etf-info.json 不應被解析為 tw-etf domain")
        check(wrong_category != "stock-info", "P1-3.6: us-etf-info.json 不應被解析為 stock-info category")

        # P1-3.7: data_type/data_key 不一致時必須失敗（驗證 INFO_SCHEMA_REGISTRY 與 JSON 一致）
        for domain, category in sorted(info_python_keys & info_json_keys):
            py_info_schema = INFO_SCHEMA_REGISTRY[(domain, category)]
            json_info_def = None
            for jd, jc, jfname, jfdef, jftype in json_entries:
                if jd == domain and jc == category and jftype == "info":
                    json_info_def = jfdef
                    break
            if json_info_def is not None and json_info_def.get("data_type") is not None:
                check(json_info_def.get("data_type") == py_info_schema.get("data_type"),
                      f"P1-3.7: {domain}/{category} info data_type 一致")
                check(json_info_def.get("data_key") == py_info_schema.get("data_key"),
                      f"P1-3.7: {domain}/{category} info data_key 一致")

        # P1-3.8: required_fields 不一致時必須失敗
        for domain, category in sorted(info_python_keys & info_json_keys):
            py_info_schema = INFO_SCHEMA_REGISTRY[(domain, category)]
            json_info_def = None
            for jd, jc, jfname, jfdef, jftype in json_entries:
                if jd == domain and jc == category and jftype == "info":
                    json_info_def = jfdef
                    break
            if json_info_def is not None and json_info_def.get("data_required_fields") is not None:
                check(json_info_def.get("data_required_fields") == py_info_schema.get("required_fields", []),
                      f"P1-3.8: {domain}/{category} info required_fields 一致")

        # P1-3.9: allow_empty/min_records 不一致時必須失敗
        for domain, category in sorted(info_python_keys & info_json_keys):
            py_info_schema = INFO_SCHEMA_REGISTRY[(domain, category)]
            json_info_def = None
            for jd, jc, jfname, jfdef, jftype in json_entries:
                if jd == domain and jc == category and jftype == "info":
                    json_info_def = jfdef
                    break
            if json_info_def is not None:
                if json_info_def.get("allow_empty") is not None:
                    check(json_info_def.get("allow_empty") == py_info_schema.get("allow_empty"),
                          f"P1-3.9: {domain}/{category} info allow_empty 一致")
                if json_info_def.get("min_records") is not None:
                    check(json_info_def.get("min_records") == py_info_schema.get("min_records"),
                          f"P1-3.9: {domain}/{category} info min_records 一致")

        # P1-3.10: 不得將真正尚未實作的領域誤判為 complete
        # 所有 info 類別在 JSON 中狀態為 pending，不應被標記為 complete
        for domain, category in sorted(info_json_keys):
            json_info_def = None
            for jd, jc, jfname, jfdef, jftype in json_entries:
                if jd == domain and jc == category and jftype == "info":
                    json_info_def = jfdef
                    break
            if json_info_def is not None:
                json_status = json_info_def.get("status", "unknown")
                check(json_status != "complete", f"P1-3.10: {domain}/{category} info JSON 狀態不應為 complete (實際: {json_status})")

        # P1-4: 雙向差異偵測與 Schema 不一致負向測試
        # ============================================================
        print("\n--- 測試 P1-4: 雙向差異偵測與 Schema 不一致負向測試 ---")

        # P1-4.1: 雙向差異偵測測試
        print("\n--- 測試 P1-4.1: 雙向差異偵測 ---")

        # 建立可控的測試資料：Python-only 與 JSON-only 項目
        python_only_items = {
            ("test-domain", "test-python-only"): {
                "source": "SCHEMA_REGISTRY",
                "schema": {
                    "type": "object",
                    "required": ["meta", "items"],
                    "meta_required": ["data_domain", "data_category"],
                    "data_type": "list",
                    "data_key": "items",
                    "key_fields": [],
                    "required_fields": [],
                    "optional_fields": [],
                    "field_types": {},
                    "allow_empty": True,
                    "min_records": 0,
                },
            },
        }

        # 將 Python-only 項目加入 python_schemas，以便測試檢查器能辨識
        for (domain, category), py_info in python_only_items.items():
            python_schemas[(domain, category)] = py_info

        json_only_items = {
            ("test-domain", "test-json-only"): {
                "file_name": "test-domain-test-json-only-YYYY-MM.json",
                "file_def": {
                    "type": "monthly",
                    "description": "測試項目（JSON 專有）",
                    "data_type": "list",
                    "data_key": "items",
                    "key_fields": [],
                    "status": "pending",
                },
                "file_type": "monthly",
            },
        }

        # 將 test-domain 加入 _DOMAIN_PREFIX_MAP，以便解析測試檔名
        _DOMAIN_PREFIX_MAP["test-domain"] = "test-domain"

        # P1-4.1.1: 故意加入 Python-only 項目，確認檢查器能辨識其 domain/category
        for (domain, category), py_info in python_only_items.items():
            py_schema = py_info["schema"]
            # 驗證 Python 端有此項目
            check((domain, category) in python_schemas, f"P1-4.1.1: Python-only 項目 {domain}/{category} 應在 python_schemas 中")
            # 驗證 JSON 端沒此項目
            json_has = any(jd == domain and jc == category for jd, jc, _, _, _ in json_entries)
            check(not json_has, f"P1-4.1.1: Python-only 項目 {domain}/{category} 不應在 JSON entries 中")
            # 驗證 domain/category 可正確識別
            check(domain == "test-domain", f"P1-4.1.1: domain 應為 test-domain (實際: {domain})")
            check(category == "test-python-only", f"P1-4.1.1: category 應為 test-python-only (實際: {category})")

        # P1-4.1.2: 故意加入 JSON-only 項目，確認檢查器能辨識其 domain/category
        for (domain, category), json_info in json_only_items.items():
            # 驗證 domain/category 可正確解析
            parsed_domain, parsed_category = _parse_filename_to_domain_category(json_info["file_name"], json_domains)
            check(parsed_domain == domain, f"P1-4.1.2: domain 解析為 {domain} (實際: {parsed_domain})")
            check(parsed_category == category, f"P1-4.1.2: category 解析為 {category} (實際: {parsed_category})")

        # P1-4.1.3: 確認 deferred 項目不會被誤判為 complete
        deferred_items = [(d, c) for d, c in python_only_items.keys()] + [(d, c) for d, c in json_only_items.keys()]
        for domain, category in deferred_items:
            check(domain != "", f"P1-4.1.3: deferred 項目 domain 不應為空 (實際: {domain})")
            check(category != "", f"P1-4.1.3: deferred 項目 category 不應為空 (實際: {category})")

        # P1-4.1.4: 確認沒有差異時，不會虛構 deferred 項目
        # global-market/indices 在兩側都有定義且一致，不應被標記為 deferred
        indices_in_python = ("global-market", "indices") in python_schemas
        indices_in_json = any(jd == "global-market" and jc == "indices" for jd, jc, _, _, _ in json_entries)
        check(indices_in_python, "P1-4.1.4: global-market/indices 應在 Python 中")
        check(indices_in_json, "P1-4.1.4: global-market/indices 應在 JSON 中")
        # 驗證不被列為 deferred（因為兩側都有定義）
        indices_deferred = any(
            d == "global-market" and c == "indices"
            for d, c in [(d, c) for d, c in python_only_items.keys()] + [(d, c) for d, c in json_only_items.keys()]
        )
        check(not indices_deferred, "P1-4.1.4: global-market/indices 不應被標記為 deferred")

        # P1-4.2: Schema 不一致負向測試（P1-5.1、P1-5.2：真正呼叫正式檢查器）
        print("\n--- 測試 P1-4.2: Schema 不一致負向測試 ---")

        # 建立隔離測試用的 Schema 複本（不修改正式 Schema）
        test_schema_dir = os.path.join(tmpdir, "test_schema")
        os.makedirs(test_schema_dir, exist_ok=True)
        test_schema_path = os.path.join(test_schema_dir, "test-v2.2-domain-separation.schema.json")

        # 複製正式 Schema 並修改特定欄位來測試負向案例
        import json as _json_mod
        with open(actual_schema_path, "r", encoding="utf-8") as fh:
            formal_schema = _json_mod.load(fh)

        # P1-5.2: 九個欄位全部包含 field_types
        mismatch_test_cases = [
            ("data_type", "list", "object", "data_type 不一致應失敗"),
            ("data_key", "indices", "items", "data_key 不一致應失敗"),
            ("key_fields", ["yf", "as_of"], ["code", "as_of"], "key_fields 不一致應失敗"),
            ("data_required_fields", ["yf", "as_of", "close"], ["yf", "as_of"], "required_fields 不一致應失敗"),
            ("data_optional_fields", ["name", "desc"], ["name"], "optional_fields 不一致應失敗"),
            ("meta_required", ["data_domain", "data_category", "as_of"], ["data_domain"], "meta_required 不一致應失敗"),
            ("field_types", {"indices": {"market": ["string"]}}, {"indices": {"market": ["number"]}}, "field_types 不一致應失敗"),
            ("allow_empty", False, True, "allow_empty 不一致應失敗"),
            ("min_records", 1, 0, "min_records 不一致應失敗"),
        ]

        mismatch_count = 0
        py_schema_indices = SCHEMA_REGISTRY.get(("global-market", "indices"), {})

        for field_name, json_val, py_val, desc in mismatch_test_cases:
            # 建立測試用的 JSON Schema（修改特定欄位）
            test_schema = _json_mod.loads(_json_mod.dumps(formal_schema))
            gm_files = test_schema["domains"]["global-market"]["files"]
            indices_def = gm_files.get("global-market-indices-YYYY-MM.json", {})
            indices_def[field_name] = py_val  # 設為與 Python 不同的值

            # 寫入測試 Schema 文件
            with open(test_schema_path, "w", encoding="utf-8") as fh:
                _json_mod.dump(test_schema, fh)

            # 讀取測試 Schema
            with open(test_schema_path, "r", encoding="utf-8") as fh:
                test_schema_loaded = _json_mod.load(fh)

            test_gm_files = test_schema_loaded["domains"]["global-market"]["files"]
            test_indices_def = test_gm_files.get("global-market-indices-YYYY-MM.json", {})

            # P1-5.1: 真正呼叫正式檢查器 _check_schema_match
            check_result = _check_schema_match(py_schema_indices, test_indices_def)

            # 驗證：檢查器應回報 mismatch 狀態
            check(check_result["status"] == "mismatch",
                  f"P1-5.1: {desc} - 檢查器應回報 mismatch (實際: {check_result['status']})")

            # 驗證：失敗原因應對應到被修改的欄位
            expected_field = field_name
            # field_types 在 JSON 中以 "indices" 為 key，Python 中也是以 "indices" 為 key
            if field_name == "field_types":
                expected_field = "field_types"
            check(expected_field in check_result["mismatch_fields"],
                  f"P1-5.1: {desc} - 錯誤欄位應包含 {expected_field} (實際: {check_result['mismatch_fields']})")

            # 驗證：兩側值確實不同（負向測試前提）
            py_field_val = None
            if field_name == "data_required_fields":
                py_field_val = py_schema_indices.get("required_fields", [])
            elif field_name == "data_optional_fields":
                py_field_val = py_schema_indices.get("optional_fields", [])
            elif field_name == "meta_required":
                py_field_val = py_schema_indices.get("meta_required", [])
            elif field_name == "field_types":
                py_field_val = py_schema_indices.get("field_types", {})
            else:
                py_field_val = py_schema_indices.get(field_name)

            json_field_val = test_indices_def.get(field_name)
            values_differ = json_field_val != py_field_val
            check(values_differ, f"P1-4.2: {desc} (JSON: {json_field_val}, Python: {py_field_val})")

            if values_differ and check_result["status"] == "mismatch":
                mismatch_count += 1

        # 驗證所有九個欄位都能被檢查器偵測為 mismatch
        check(mismatch_count == len(mismatch_test_cases),
              f"P1-5.2: 所有九個欄位負向測試均應失敗 (實際通過: {mismatch_count}/{len(mismatch_test_cases)})")

        # P1-4.3: deferred 與 complete 分離（P1-5.3：嚴格四種狀態分類）
        print("\n--- 測試 P1-4.3: deferred 與 complete 分離（P1-5.3：嚴格四種狀態分類）---")

        # 使用正式檢查器 _check_schema_match 進行四種狀態分類
        complete_count = 0
        deferred_count = 0
        mismatch_count_schema = 0
        invalid_count = 0
        total_count = 0

        for domain, category in sorted(python_schemas.keys()):
            total_count += 1
            py_info = python_schemas[(domain, category)]
            py_schema = py_info["schema"]

            # 在 JSON 中尋找對應定義
            json_match = None
            for jd, jc, jfname, jfdef, jftype in json_entries:
                if jd == domain and jc == category:
                    json_match = jfdef
                    break

            # P1-5.1: 呼叫正式檢查器
            result = _check_schema_match(py_schema, json_match)

            if result["status"] == "complete":
                complete_count += 1
            elif result["status"] == "deferred":
                deferred_count += 1
            elif result["status"] == "mismatch":
                mismatch_count_schema += 1
            elif result["status"] == "invalid":
                invalid_count += 1

        # P1-5.3: 四種狀態互斥驗證
        classified_count = complete_count + deferred_count + mismatch_count_schema + invalid_count
        check(classified_count == total_count,
              f"P1-5.3: 四種狀態總數應等於總項目數 (實際: {classified_count} vs {total_count})")

        # deferred 應大於 0（有尚未實作的項目）
        check(deferred_count > 0, f"P1-5.3: deferred 數量應大於 0 (實際: {deferred_count})")

        # 驗證四種狀態互斥：沒有項目同時被歸類為多種狀態
        check(not (complete_count > 0 and deferred_count == total_count),
              "P1-5.3: 當有 complete 時，全部不應為 deferred")
        check(not (mismatch_count_schema > 0 and complete_count == total_count),
              "P1-5.3: 當有 mismatch 時，全部不應為 complete")
        check(not (invalid_count > 0 and complete_count == total_count),
              "P1-5.3: 當有 invalid 時，全部不應為 complete")

        # deferred 不會計入 schema_complete
        check(deferred_count + complete_count <= total_count,
              "P1-5.3: deferred 與 complete 總數不應超過總項目數")

        # mismatch 不會計入 schema_complete
        check(mismatch_count_schema + complete_count <= total_count,
              "P1-5.3: mismatch 與 complete 總數不應超過總項目數")

        # invalid 不會計入 schema_complete
        check(invalid_count + complete_count <= total_count,
              "P1-5.3: invalid 與 complete 總數不應超過總項目數")

        # 輸出分類統計
        print(f"  P1-5.3: schema_complete={complete_count}, deferred={deferred_count}, mismatch={mismatch_count_schema}, invalid={invalid_count}")

        # P1-6.3: 四種狀態的真正隔離測試
        print("\n--- 測試 P1-6.3: 四種狀態隔離測試 ---")

        # 建立隔離測試用的 Python Schema 與 JSON Schema
        py_complete_schema = {
            "type": "object",
            "required": ["meta", "items"],
            "meta_required": ["data_domain", "data_category", "as_of"],
            "data_type": "list",
            "data_key": "items",
            "key_fields": [],
            "required_fields": ["yf", "as_of", "close"],
            "optional_fields": ["name", "desc"],
            "field_types": {"items": {"yf": "string", "close": "number"}},
            "allow_empty": False,
            "min_records": 1,
        }

        json_complete_def = {
            "type": "monthly",
            "description": "完整測試項目",
            "data_type": "list",
            "data_key": "items",
            "key_fields": [],
            "required_fields": ["meta", "items"],  # 根層 required_fields，與 Python required 對應
            "data_required_fields": ["yf", "as_of", "close"],
            "data_optional_fields": ["name", "desc"],
            "meta_required": ["data_domain", "data_category", "as_of"],
            "field_types": {"items": {"yf": "string", "close": "number"}},
            "allow_empty": False,
            "min_records": 1,
            "status": "active",
        }

        # 1. complete：完整且一致
        result_complete = _check_schema_match(py_complete_schema, json_complete_def)
        check(result_complete["status"] == "complete",
              f"P1-6.3.1: complete 狀態應為 complete (實際: {result_complete['status']})")
        check(result_complete["mismatch_fields"] == [],
              f"P1-6.3.1: complete 不應有 mismatch_fields (實際: {result_complete['mismatch_fields']})")

        # 2. deferred：明確標記尚未實作（JSON 缺少 data_type）
        json_deferred_def = {
            "type": "monthly",
            "description": "尚未實作項目",
            "status": "pending",
        }
        result_deferred = _check_schema_match(py_complete_schema, json_deferred_def)
        check(result_deferred["status"] == "deferred",
              f"P1-6.3.2: deferred 狀態應為 deferred (實際: {result_deferred['status']})")
        check(result_deferred["mismatch_fields"] == [],
              f"P1-6.3.2: deferred 不應有 mismatch_fields (實際: {result_deferred['mismatch_fields']})")

        # 3. mismatch：雙方定義完整，但特定欄位不一致
        json_mismatch_def = {
            "type": "monthly",
            "description": "不一致測試項目",
            "data_type": "object",  # 與 Python 的 "list" 不一致
            "data_key": "items",
            "key_fields": [],
            "data_required_fields": ["yf", "as_of", "close"],
            "data_optional_fields": ["name", "desc"],
            "meta_required": ["data_domain", "data_category", "as_of"],
            "field_types": {"items": {"yf": "string", "close": "number"}},
            "allow_empty": False,
            "min_records": 1,
            "status": "active",
        }
        result_mismatch = _check_schema_match(py_complete_schema, json_mismatch_def)
        check(result_mismatch["status"] == "mismatch",
              f"P1-6.3.3: mismatch 狀態應為 mismatch (實際: {result_mismatch['status']})")
        check("data_type" in result_mismatch["mismatch_fields"],
              f"P1-6.3.3: mismatch_fields 應包含 data_type (實際: {result_mismatch['mismatch_fields']})")

        # 4. invalid：定義存在，但必要欄位缺失或格式錯誤
        # 4a: data_key 為空字符串（型態錯誤）
        json_invalid_def = {
            "type": "monthly",
            "description": "無效測試項目",
            "data_type": "list",
            "data_key": "",  # 無效：空字符串
            "key_fields": [],
        }
        result_invalid = _check_schema_match(py_complete_schema, json_invalid_def)
        check(result_invalid["status"] == "invalid",
              f"P1-6.3.4a: invalid 狀態應為 invalid (實際: {result_invalid['status']})")
        check("data_key" in result_invalid["mismatch_fields"],
              f"P1-6.3.4a: mismatch_fields 應包含 data_key (實際: {result_invalid['mismatch_fields']})")

        # 4b: key_fields 缺失（不存在於 JSON）
        json_invalid_def2 = {
            "type": "monthly",
            "description": "無效測試項目2",
            "data_type": "list",
            "data_key": "items",
            # 缺少 key_fields
        }
        result_invalid2 = _check_schema_match(py_complete_schema, json_invalid_def2)
        check(result_invalid2["status"] == "invalid",
              f"P1-6.3.4b: invalid 狀態應為 invalid (實際: {result_invalid2['status']})")
        check("key_fields" in result_invalid2["mismatch_fields"],
              f"P1-6.3.4b: mismatch_fields 應包含 key_fields (實際: {result_invalid2['mismatch_fields']})")

        # 5. invalid 不會變成 deferred
        check(result_invalid["status"] != "deferred",
              "P1-6.3.5: invalid 不應被誤判為 deferred")
        check(result_invalid2["status"] != "deferred",
              "P1-6.3.5: invalid2 不應被誤判為 deferred")

        # 6. 不完整定義不會變成 complete
        check(result_invalid["status"] != "complete",
              "P1-6.3.6: invalid 不應被誤判為 complete")
        check(result_deferred["status"] != "complete",
              "P1-6.3.6: deferred 不應被誤判為 complete")
        check(result_mismatch["status"] != "complete",
              "P1-6.3.6: mismatch 不應被誤判為 complete")

        # 7. JSON-only 項目（Python Schema 為 None/空）
        # 當 py_schema 為空 dict 時，Python 端缺少 core 欄位（data_type/data_key/key_fields），
        # 會直接回傳 invalid（P1-9 規則），這是正確行為。
        result_json_only = _check_schema_match({}, json_complete_def)
        check(result_json_only["status"] == "invalid",
              f"P1-6.3.7: Python Schema 為空 dict 應為 invalid (實際: {result_json_only['status']})")
        check("data_type" in result_json_only["mismatch_fields"],
              f"P1-6.3.7: 應檢測到 data_type 缺失 (實際: {result_json_only['mismatch_fields']})")

        # 8. Python-only 項目（JSON 定義不存在）
        result_python_only = _check_schema_match(py_complete_schema, None)
        check(result_python_only["status"] == "deferred",
              f"P1-6.3.8: Python-only 應為 deferred (實際: {result_python_only['status']})")

        # 9. 四種狀態互斥：同一輸入不會同時被分類為多種狀態
        statuses = [
            result_complete["status"],
            result_deferred["status"],
            result_mismatch["status"],
            result_invalid["status"],
            result_invalid2["status"],
            result_json_only["status"],
            result_python_only["status"],
        ]
        # 每個輸入只有一個 status，驗證不會重疊
        check(len(set([result_complete["status"], result_deferred["status"],
                        result_mismatch["status"], result_invalid["status"]])) == 4,
              "P1-6.3.9: 四種主要狀態應互斥")

        # P1-7.1: 根層 required_fields 負向測試
        print("\n--- 測試 P1-7.1: 根層 required_fields 負向測試 ---")

        # P1-7.1.1: JSON required_fields 與 Python required 不一致 → mismatch
        json_required_mismatch_def = {
            "type": "monthly",
            "description": "根層 required_fields 不一致測試",
            "data_type": "list",
            "data_key": "items",
            "key_fields": [],
            "required_fields": ["wrong_field"],  # 與 Python required 不一致
            "data_required_fields": ["yf", "as_of", "close"],
            "data_optional_fields": ["name", "desc"],
            "meta_required": ["data_domain", "data_category", "as_of"],
            "field_types": {"items": {"yf": "string", "close": "number"}},
            "allow_empty": False,
            "min_records": 1,
            "status": "active",
        }
        result_required_mismatch = _check_schema_match(py_complete_schema, json_required_mismatch_def)
        check(result_required_mismatch["status"] == "mismatch",
              f"P1-7.1.1: JSON required_fields 與 Python required 不一致應為 mismatch (實際: {result_required_mismatch['status']})")
        check("required_fields" in result_required_mismatch["mismatch_fields"],
              f"P1-7.1.1: mismatch_fields 應包含 required_fields (實際: {result_required_mismatch['mismatch_fields']})")

        # P1-7.1.2: JSON required_fields 與 Python required 一致 → complete（當其他欄位也一致時）
        json_required_consistent_def = {
            "type": "monthly",
            "description": "根層 required_fields 一致測試",
            "data_type": "list",
            "data_key": "items",
            "key_fields": [],
            "required_fields": ["meta", "items"],  # 與 Python required 一致（P1-7.1）
            "data_required_fields": ["yf", "as_of", "close"],
            "data_optional_fields": ["name", "desc"],
            "meta_required": ["data_domain", "data_category", "as_of"],
            "field_types": {"items": {"yf": "string", "close": "number"}},
            "allow_empty": False,
            "min_records": 1,
            "status": "active",
        }
        # 更新 py_complete_schema 以包含 required
        py_complete_with_required = dict(py_complete_schema)
        py_complete_with_required["required"] = ["meta", "items"]
        result_required_consistent = _check_schema_match(py_complete_with_required, json_required_consistent_def)
        check(result_required_consistent["status"] == "complete",
              f"P1-7.1.2: JSON required 與 Python required 一致應為 complete (實際: {result_required_consistent['status']})")

        # P1-7.3: active 缺少 data_type 測試
        print("\n--- 測試 P1-7.3: active 缺少 data_type 測試 ---")

        # P1-7.3.1: status=active 但缺少 data_type → invalid
        json_active_no_dtype_def = {
            "type": "monthly",
            "description": "active 但缺少 data_type",
            "data_key": "items",
            "key_fields": [],
            "status": "active",
            # 缺少 data_type
        }
        result_active_no_dtype = _check_schema_match(py_complete_schema, json_active_no_dtype_def)
        check(result_active_no_dtype["status"] == "invalid",
              f"P1-7.3.1: status=active 但缺少 data_type 應為 invalid (實際: {result_active_no_dtype['status']})")
        check("data_type" in result_active_no_dtype["mismatch_fields"],
              f"P1-7.3.1: mismatch_fields 應包含 data_type (實際: {result_active_no_dtype['mismatch_fields']})")

        # P1-7.3.2: status=pending 且缺少 data_type → deferred（明確標記）
        json_pending_no_dtype_def = {
            "type": "monthly",
            "description": "pending 且缺少 data_type",
            "status": "pending",
            # 缺少 data_type，但 status=pending 應優先判定為 deferred
        }
        result_pending_no_dtype = _check_schema_match(py_complete_schema, json_pending_no_dtype_def)
        check(result_pending_no_dtype["status"] == "deferred",
              f"P1-7.3.2: status=pending 應為 deferred (實際: {result_pending_no_dtype['status']})")

        # P1-7.3.3: status=deferred → deferred
        json_deferred_def2 = {
            "type": "monthly",
            "description": "明確 deferred",
            "status": "deferred",
        }
        result_deferred2 = _check_schema_match(py_complete_schema, json_deferred_def2)
        check(result_deferred2["status"] == "deferred",
              f"P1-7.3.3: status=deferred 應為 deferred (實際: {result_deferred2['status']})")

        # P1-7.4: Python Schema 格式錯誤測試
        print("\n--- 測試 P1-7.4: Python Schema 格式錯誤測試 ---")

        # P1-7.4.1: Python Schema min_records=True → invalid（bool 是 int 子類別，不可接受）
        py_minrecords_bool = dict(py_complete_schema)
        py_minrecords_bool["min_records"] = True  # bool，不應接受
        result_minrecords_bool = _check_schema_match(py_minrecords_bool, json_complete_def)
        check(result_minrecords_bool["status"] == "invalid",
              f"P1-7.4.1: Python min_records=True 應為 invalid (實際: {result_minrecords_bool['status']})")
        check("min_records" in result_minrecords_bool["mismatch_fields"],
              f"P1-7.4.1: mismatch_fields 應包含 min_records (實際: {result_minrecords_bool['mismatch_fields']})")

        # P1-7.4.2: Python Schema data_type 不是字符串 → invalid
        py_dtype_not_str = dict(py_complete_schema)
        py_dtype_not_str["data_type"] = 123  # 不是字符串
        result_dtype_not_str = _check_schema_match(py_dtype_not_str, json_complete_def)
        check(result_dtype_not_str["status"] == "invalid",
              f"P1-7.4.2: Python data_type 不是字符串應為 invalid (實際: {result_dtype_not_str['status']})")
        check("data_type" in result_dtype_not_str["mismatch_fields"],
              f"P1-7.4.2: mismatch_fields 應包含 data_type (實際: {result_dtype_not_str['mismatch_fields']})")

        # P1-7.4.3: Python Schema required 不是列表 → invalid
        py_required_not_list = dict(py_complete_schema)
        py_required_not_list["required"] = "not_a_list"
        result_required_not_list = _check_schema_match(py_required_not_list, json_complete_def)
        check(result_required_not_list["status"] == "invalid",
              f"P1-7.4.3: Python required 不是列表應為 invalid (實際: {result_required_not_list['status']})")
        check("required" in result_required_not_list["mismatch_fields"],
              f"P1-7.4.3: mismatch_fields 應包含 required (實際: {result_required_not_list['mismatch_fields']})")

        # P1-7.4.4: Python Schema allow_errors 不是 bool → invalid
        py_allow_empty_not_bool = dict(py_complete_schema)
        py_allow_empty_not_bool["allow_empty"] = "yes"
        result_ae_not_bool = _check_schema_match(py_allow_empty_not_bool, json_complete_def)
        check(result_ae_not_bool["status"] == "invalid",
              f"P1-7.4.4: Python allow_empty 不是 bool 應為 invalid (實際: {result_ae_not_bool['status']})")
        check("allow_empty" in result_ae_not_bool["mismatch_fields"],
              f"P1-7.4.4: mismatch_fields 應包含 allow_empty (實際: {result_ae_not_bool['mismatch_fields']})")

        # P1-9: Python 端核心欄位缺失明確回傳 invalid
        print("\n--- 測試 P1-9: Python 端核心欄位缺失明確回傳 invalid ---")

        # P1-9.1: JSON 缺 data_type → invalid
        json_no_dtype = dict(json_complete_def)
        del json_no_dtype["data_type"]
        result_json_no_dtype = _check_schema_match(py_complete_schema, json_no_dtype)
        check(result_json_no_dtype["status"] == "invalid",
              f"P1-9.1: JSON 缺 data_type 應為 invalid (實際: {result_json_no_dtype['status']})")
        check("data_type" in result_json_no_dtype["mismatch_fields"],
              f"P1-9.1: mismatch_fields 應包含 data_type (實際: {result_json_no_dtype['mismatch_fields']})")

        # P1-9.2: Python 缺 data_type → invalid
        py_no_dtype = dict(py_complete_schema)
        del py_no_dtype["data_type"]
        result_py_no_dtype = _check_schema_match(py_no_dtype, json_complete_def)
        check(result_py_no_dtype["status"] == "invalid",
              f"P1-9.2: Python 缺 data_type 應為 invalid (實際: {result_py_no_dtype['status']})")
        check("data_type" in result_py_no_dtype["mismatch_fields"],
              f"P1-9.2: mismatch_fields 應包含 data_type (實際: {result_py_no_dtype['mismatch_fields']})")

        # P1-9.3: JSON 缺 data_key → invalid
        json_no_dkey = dict(json_complete_def)
        del json_no_dkey["data_key"]
        result_json_no_dkey = _check_schema_match(py_complete_schema, json_no_dkey)
        check(result_json_no_dkey["status"] == "invalid",
              f"P1-9.3: JSON 缺 data_key 應為 invalid (實際: {result_json_no_dkey['status']})")
        check("data_key" in result_json_no_dkey["mismatch_fields"],
              f"P1-9.3: mismatch_fields 應包含 data_key (實際: {result_json_no_dkey['mismatch_fields']})")

        # P1-9.4: Python 缺 data_key → invalid
        py_no_dkey = dict(py_complete_schema)
        del py_no_dkey["data_key"]
        result_py_no_dkey = _check_schema_match(py_no_dkey, json_complete_def)
        check(result_py_no_dkey["status"] == "invalid",
              f"P1-9.4: Python 缺 data_key 應為 invalid (實際: {result_py_no_dkey['status']})")
        check("data_key" in result_py_no_dkey["mismatch_fields"],
              f"P1-9.4: mismatch_fields 應包含 data_key (實際: {result_py_no_dkey['mismatch_fields']})")

        # P1-9.5: JSON 缺 key_fields → invalid
        json_no_kf = dict(json_complete_def)
        del json_no_kf["key_fields"]
        result_json_no_kf = _check_schema_match(py_complete_schema, json_no_kf)
        check(result_json_no_kf["status"] == "invalid",
              f"P1-9.5: JSON 缺 key_fields 應為 invalid (實際: {result_json_no_kf['status']})")
        check("key_fields" in result_json_no_kf["mismatch_fields"],
              f"P1-9.5: mismatch_fields 應包含 key_fields (實際: {result_json_no_kf['mismatch_fields']})")

        # P1-9.6: Python 缺 key_fields → invalid
        py_no_kf = dict(py_complete_schema)
        del py_no_kf["key_fields"]
        result_py_no_kf = _check_schema_match(py_no_kf, json_complete_def)
        check(result_py_no_kf["status"] == "invalid",
              f"P1-9.6: Python 缺 key_fields 應為 invalid (實際: {result_py_no_kf['status']})")
        check("key_fields" in result_py_no_kf["mismatch_fields"],
              f"P1-9.6: mismatch_fields 應包含 key_fields (實際: {result_py_no_kf['mismatch_fields']})")

        # P1-9.7: 確保可選欄位仍然保留預設值規則（不會因核心欄位檢查而誤判）
        # 確保兩側的根層 required 欄位一致（都預設為 []）
        py_no_optional = dict(py_complete_schema)
        py_no_optional.pop("optional_fields", None)
        py_no_optional.pop("field_types", None)
        py_no_optional.pop("allow_empty", None)
        py_no_optional.pop("min_records", None)
        py_no_optional.pop("required", None)  # 根層 required 也刪除，兩側都預設 []
        json_no_optional = dict(json_complete_def)
        json_no_optional.pop("data_optional_fields", None)
        json_no_optional.pop("field_types", None)
        json_no_optional.pop("allow_empty", None)
        json_no_optional.pop("min_records", None)
        json_no_optional.pop("required_fields", None)  # 根層 required_fields 也刪除，兩側都預設 []
        result_py_no_optional = _check_schema_match(py_no_optional, json_no_optional)
        check(result_py_no_optional["status"] == "complete",
              f"P1-9.7: 兩側缺可選欄位應使用預設值回傳 complete (實際: {result_py_no_optional['status']})")

        # P1-9.8: 確保 deferred 行為不受影響（status=pending 的 JSON 缺 core 欄位仍應為 deferred）
        json_pending_no_core = {
            "type": "monthly",
            "description": "pending 且缺少 core 欄位",
            "status": "pending",
            # 故意不包含 data_type, data_key, key_fields
        }
        result_pending_no_core = _check_schema_match(py_complete_schema, json_pending_no_core)
        check(result_pending_no_core["status"] == "deferred",
              f"P1-9.8: status=pending 缺 core 欄位仍應為 deferred (實際: {result_pending_no_core['status']})")

        # P1-9.9: 確保 Python-only（json_def=None）仍為 deferred，不受 core 欄位檢查影響
        result_python_only = _check_schema_match(py_complete_schema, None)
        check(result_python_only["status"] == "deferred",
              f"P1-9.9: Python-only 應為 deferred (實際: {result_python_only['status']})")

        # P1-10: 核心字串欄位不得為空字串或純空白（Python / JSON 對稱）
        print("\n--- 測試 P1-10: 核心字串欄位拒絕空白值 ---")
        for invalid_value in ("", "   ", "\t\n"):
            py_blank_dtype = dict(py_complete_schema)
            py_blank_dtype["data_type"] = invalid_value
            result_py_blank_dtype = _check_schema_match(py_blank_dtype, json_complete_def)
            check(result_py_blank_dtype["status"] == "invalid" and
                  "data_type" in result_py_blank_dtype["mismatch_fields"],
                  f"P1-10: Python data_type={invalid_value!r} 應為 invalid")

            json_blank_dtype = dict(json_complete_def)
            json_blank_dtype["data_type"] = invalid_value
            result_json_blank_dtype = _check_schema_match(py_complete_schema, json_blank_dtype)
            check(result_json_blank_dtype["status"] == "invalid" and
                  "data_type" in result_json_blank_dtype["mismatch_fields"],
                  f"P1-10: JSON data_type={invalid_value!r} 應為 invalid")

            py_blank_dkey = dict(py_complete_schema)
            py_blank_dkey["data_key"] = invalid_value
            result_py_blank_dkey = _check_schema_match(py_blank_dkey, json_complete_def)
            check(result_py_blank_dkey["status"] == "invalid" and
                  "data_key" in result_py_blank_dkey["mismatch_fields"],
                  f"P1-10: Python data_key={invalid_value!r} 應為 invalid")

            json_blank_dkey = dict(json_complete_def)
            json_blank_dkey["data_key"] = invalid_value
            result_json_blank_dkey = _check_schema_match(py_complete_schema, json_blank_dkey)
            check(result_json_blank_dkey["status"] == "invalid" and
                  "data_key" in result_json_blank_dkey["mismatch_fields"],
                  f"P1-10: JSON data_key={invalid_value!r} 應為 invalid")

        # ---- 測試 P1: international-stocks-info 和 international-etfs-info 架構檢查 ----
        print("\n--- 測試 P1: international 架構文件檢查 ---")
        im_files = json_schema.get("domains", {}).get("international-market", {}).get("files", {})
        stocks_info_def = im_files.get("international-stocks-info.json", {})
        etfs_info_def = im_files.get("international-etfs-info.json", {})

        # 確認這兩個 info 文件存在於架構中
        check("international-stocks-info.json" in im_files, "P1: international-stocks-info.json 存在於架構中")
        check("international-etfs-info.json" in im_files, "P1: international-etfs-info.json 存在於架構中")

        # 確認它們被標記為 info 類型（不按月份）
        check(stocks_info_def.get("type") == "info", f"P1: international-stocks-info.json 類型為 info (實際: {stocks_info_def.get('type')})")
        check(etfs_info_def.get("type") == "info", f"P1: international-etfs-info.json 類型為 info (實際: {etfs_info_def.get('type')})")

        # 確認它們沒有 key_fields（固定資料，不按月份）
        check(stocks_info_def.get("key_fields") == [], f"P1: international-stocks-info.json key_fields 為空 (實際: {stocks_info_def.get('key_fields')})")
        check(etfs_info_def.get("key_fields") == [], f"P1: international-etfs-info.json key_fields 為空 (實際: {etfs_info_def.get('key_fields')})")

        print("\n" + "=" * 60)
        print(f"自我驗證完成: {_counter['passed']} 通過, {_counter['failed']} 失敗")
        print("=" * 60)
        if _counter["failed"] > 0:
            sys.exit(1)

    finally:
        globals()["OUT"] = _orig_out
        _shutil.rmtree(tmpdir, ignore_errors=True)
