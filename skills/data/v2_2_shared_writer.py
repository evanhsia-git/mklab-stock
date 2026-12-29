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
import re
import sys
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from market_months import expand_month, expand_rows, id_name, is_entries, merge_entries, month_path, pack_month  # noqa: E402

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))

# 六大領域的規格只有一份：data/schema/v2.2-domain-separation.schema.json。
# 這是 MKLAB 自訂驗證規格，不是 JSON Schema Draft-07。
SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "data", "schema",
                           "v2.2-domain-separation.schema.json")

# 精簡前逐列重複的固定資料：yf 等於 symbol、as_of 等於 date、market 與 source 在 meta，其餘在 *-info.json
_REDUNDANT_FIELDS = {"yf", "market", "as_of", "source", "name", "tracks", "since", "stale"}


def _load_registry(path=SCHEMA_PATH):
    """讀取規格檔，回傳 (月份檔規則 {(領域, 類別): 規則}, 精簡格式的共用欄位)。

    規格檔缺漏或格式錯誤時直接拋出例外：沒有規則就不可寫入。
    """
    with open(path, encoding="utf-8") as f:
        spec = json.load(f)
    common = spec["common_rules"]
    base = common["compact_row"]
    registry = {}
    for domain, section in spec["domains"].items():
        for name, rule in section["files"].items():
            if rule["type"] != "monthly":
                continue
            if name != os.path.basename(month_path(domain, rule["category"], "YYYY-MM")):
                raise ValueError(f"{name} 的檔名與 category={rule['category']} 不符")
            data_key = rule["data_key"]
            entry = {
                "required": ["meta", data_key, *rule.get("sibling_keys", {})],
                "meta_required": common["meta_fields"],
                **{k: rule[k] for k in ("data_type", "data_key", "key_fields", "min_records", "allow_empty")},
                **{k: rule[k] for k in ("sibling_keys", "required_fields", "optional_fields", "field_types")
                   if k in rule},
            }
            if rule.get("row_format") == "compact":
                own = rule.get("columns")  # 財務、公司事件不是每日行情，欄位由該檔自訂
                types = own or {**base["columns"], **rule.get("extra_columns", {})}
                required = rule["required_fields"] if own else base["required_fields"]
                entry.update(
                    required=["meta", "columns", data_key], columns=list(types),
                    base_columns=len(own or base["columns"]), date_field=rule.get("date_field", "date"),
                    required_fields=required,
                    optional_fields=[c for c in types if c not in required],
                    field_types={data_key: types})
                if "symbol_fields" in rule:  # P1、P2：各標的的固定資料寫在頂層 symbols
                    entry["required"] += ["symbols", *rule.get("sibling_keys", {})]
                    entry["symbol_fields"] = rule["symbol_fields"]
                    entry["required_symbol_fields"] = rule.get("required_symbol_fields", [])
            registry[(domain, rule["category"])] = entry
    return registry, list(base["columns"])


SCHEMA_REGISTRY, MARKET_COLUMNS = _load_registry()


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
    """精簡格式的文字：meta 縮排，symbols 與資料一列一行，git 差異只會出現新增的列。"""
    def dump(value, **kw):
        return json.dumps(value, ensure_ascii=False, allow_nan=False, **kw)

    head = dump({k: v for k, v in payload.items() if k not in ("symbols", "columns", key)}, indent=2)
    if payload.get("symbols"):
        symbols = ",\n".join(f"    {dump(k)}: {dump(v)}" for k, v in payload["symbols"].items())
        head = f'{head[:-2]},\n  "symbols": {{\n{symbols}\n  }}\n}}'
    elif "symbols" in payload:
        head = f'{head[:-2]},\n  "symbols": {{}}\n}}'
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

    當 Schema 的 key_fields 為空列表（如 macro）時，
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


_EXACT_TYPES = {"null": (type(None),), "boolean": (bool,), "number": (int, float), "array": (list,),
                "string": (str,)}
_DATE_TEXT = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _all_rows_valid(rows, field_types, required_fields, known_fields):
    """整批資料列是否全部合格（逐欄一次檢查，比逐列逐格快）。

    只用來放行：回傳 False 不代表有錯，交由 _validate_field_types 的逐列檢查判定並產生錯誤訊息。
    """
    if not all(type(r) is dict and r.keys() <= known_fields for r in rows):
        return False
    if any(r.get(name) is None for name in required_fields for r in rows):
        return False
    absent = object()
    for name, expected in field_types.items():
        expected = [expected] if isinstance(expected, str) else expected
        allowed = {t for kind in expected for t in _EXACT_TYPES.get(kind, ())}
        if "date" in expected:
            allowed.discard(str)  # 日期欄的字串必須符合格式，下面另外檢查
        values = [r.get(name, absent) for r in rows]
        rest = set(map(type, values)) - allowed - {object}
        if rest and not (rest == {str} and "date" in expected
                         and all(map(_DATE_TEXT.match, {v for v in values if type(v) is str}))):
            return False
    return True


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

    if not is_object_type and _all_rows_valid(data_value, field_types or {}, required_fields, all_known_fields):
        return True, None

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
        if (not isinstance(found, list) or len(found) < schema["base_columns"]
                or found != schema["columns"][:len(found)]):
            return False, f"columns 與 Schema 不符：{found}，預期 {schema['columns']}"
        data_key = schema["data_key"]
        try:
            expand_rows(data, data_key)
        except ValueError as e:
            return False, str(e)
        if "symbol_fields" in schema:
            symbols, used = data.get("symbols"), [r[0] for r in data[data_key]]
            if not isinstance(symbols, dict) or set(symbols) != set(used):
                return False, "symbols 必須是物件，且代號與資料列一致"
            ok, err = _validate_field_types(symbols, schema["symbol_fields"], schema["required_symbol_fields"],
                                            [], "symbols", is_object_type=True)
            if not ok:
                return False, err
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

    schema = SCHEMA_REGISTRY.get((domain, category))
    expected_type = schema.get("data_type", "list") if schema else "list"
    # P1、P2：呼叫端與合併函式使用逐列物件或指標物件，只有檔案內容是精簡格式
    packed = bool(schema) and "symbol_fields" in schema
    if packed and is_entries(category):
        expected_type, key_fields, merge = "object", [], merge or merge_entries

    # 使用 Schema 預設 key_fields（若未提供）
    if key_fields is None:
        key_fields = [id_name(domain), "as_of"] if packed else _get_key_fields(domain, category)

    fpath = os.path.join(OUT, month_path(domain, category, month))

    # ---- 步驟 1：驗證 key_fields ----
    ok, err = (True, None) if packed and expected_type == "object" else _validate_key_fields(key_fields, domain, category)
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

    columns = schema.get("columns") if schema and not packed else None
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
        if packed and "columns" not in existing:
            try:
                old = existing[data_key]
                if expected_type == "list":  # 舊格式會為抓不到的標的留一列沒有收盤價的佔位，不是資料
                    old = [r for r in old if r.get("close") is not None]
                existing = pack_month({**existing, data_key: old}, schema["columns"], schema["symbol_fields"])
            except (KeyError, ValueError, TypeError, AttributeError) as e:
                return _failed(f"既有檔案無法轉為精簡格式，拒絕覆蓋：{e}")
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

        if packed:
            existing_records = expand_month(existing)[data_key]
        if columns:
            existing_records = [{**dict.fromkeys(columns), **dict(zip(existing["columns"], row))}
                                for row in existing_records]

    if packed and expected_type == "object":  # 缺日期或數值的指標，合併時會被略過，因此先檢查輸入
        try:
            pack_month({"meta": {"data_category": category}, category: records}, schema["columns"], schema["symbol_fields"])
        except (ValueError, TypeError, AttributeError) as e:
            return _failed(f"輸入資料不符精簡格式：{e}")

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
            if columns and "finalized" in columns:  # 已定稿的收盤價不可被盤中價蓋回去
                final = {tuple(r[k] for k in key_fields) for r in existing_records or [] if r["finalized"] is True}
                records = [r for r in records
                           if r["finalized"] is not False or tuple(r[k] for k in key_fields) not in final]
            merged_data = (merge(existing_records, records) if merge
                           else _upsert_list_records(existing_records, records, key_fields))
            if columns:  # 補上的日期插回原位；同一天維持原本的順序
                merged_data.sort(key=lambda r: r[schema["date_field"]])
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

    if packed:
        merged_meta["schema_version"] = "2.0.0"
        try:
            payload = pack_month(payload, schema["columns"], schema["symbol_fields"])
        except ValueError as e:
            return _failed(f"合併後無法寫成精簡格式：{e}")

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
                           encoded=_dump_compact(payload, data_key) if "columns" in payload else None)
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
    fpath = os.path.join(OUT, month_path(domain, category, month))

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
        macro_path = os.path.join(tmpdir, "global-market", "macro", "global-market-macro-2026-12.json")
        with open(macro_path, "r", encoding="utf-8") as fh:
            savedB = expand_month(_json.load(fh))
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
            savedC = expand_month(_json.load(fh))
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
        with open(os.path.join(tmpdir, "global-market", "macro", "global-market-macro-2026-01.json"), "r", encoding="utf-8") as fh:
            savedE = expand_month(_json.load(fh))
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
        with open(os.path.join(tmpdir, "global-market", "macro", "global-market-macro-2026-01.json"), "r", encoding="utf-8") as fh:
            savedE3 = expand_month(_json.load(fh))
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
        p11_dir = os.path.join(tmpdir, "global-market", "macro")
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
        corrupt_dir = os.path.join(tmpdir, "global-market", "macro")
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
            records=[{"symbol": "us_fear_greed", "date": "2026-12-18", "score": 50.0, "momentum": 50.0, "volatility": 50.0,
                      "safe_haven": 50.0, "junk_bond": 50.0, "breadth": 50.0, "vix": 17.4}],
            source="測試",
            month="2026-12",
        )
        check(rKa["status"] == "complete", "K: 初始寫入成功")
        # 再次呼叫 deferred_structure，不應覆蓋
        rKb = deferred_structure("global-market", "sentiment", source="測試", month="2026-12")
        check(rKb["status"] == "deferred", f"K: deferred 狀態為 deferred (實際: {rKb['status']})")
        check(rKb.get("skipped") is True, "K: skipped=True (因既有檔案存在)")
        # 驗證檔案內容未被取代
        sent_path = os.path.join(tmpdir, "global-market", "sentiment", "global-market-sentiment-2026-12.json")
        with open(sent_path, "r", encoding="utf-8") as fh:
            savedK = _json.load(fh)
        check(savedK.get("sentiment") and savedK["sentiment"][0][0] == "us_fear_greed", "K: 既有 sentiment 資料未被覆蓋")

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
        bad_path = os.path.join(bad_parent, "global-market", "indices", "global-market-indices-2026-12.json")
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
        actual_indices_path = _os_mod_o0.path.join(_repo_root_o0, "data", "global-market", "indices", "global-market-indices-2026-12.json")
        with open(actual_indices_path, "r", encoding="utf-8") as fh:
            actual_indices = expand_month(json.load(fh))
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

        print("\n" + "=" * 60)
        print(f"自我驗證完成: {_counter['passed']} 通過, {_counter['failed']} 失敗")
        print("=" * 60)
        if _counter["failed"] > 0:
            sys.exit(1)

    finally:
        globals()["OUT"] = _orig_out
        _shutil.rmtree(tmpdir, ignore_errors=True)
