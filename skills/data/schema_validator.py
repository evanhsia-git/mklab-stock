#!/usr/bin/env python3
'''schema_validator.py - JSON-only database Schema validation and Manifest management (Phase 3B-0).

Supports a JSON Schema Draft 2020-12 subset using only the Python standard library:
type / required / properties / additionalProperties / enum / const / pattern /
minimum / maximum / minItems / maxItems / minLength / maxLength / items / $ref.
Unsupported keywords (oneOf, anyOf, allOf, if/then/else, uniqueItems, multipleOf...) raise
SchemaUnsupportedKeywordError instead of being silently ignored.

Manifest (Phase 3B-0):
- Directory whitelist: with the production root "data", ONLY files under DB_PREFIXES
  (data/master|prices|fundamentals|valuations|etf|indicators|events|metadata/) are indexed.
  Old-structure dirs (data/history/, data/kline/, data/us/, data/*.json top-level) are never indexed.
- Entry semantics: records = total data rows; symbols = unique symbol count;
  date_from/date_to = earliest/latest data date (null when a dataset does not define them).
- check_manifest re-computes stats from disk and fails on any mismatch (no silent ignore).

Usage:
    python3 skills/data/schema_validator.py --schema data/schema/price.schema.json --file X.json
    python3 skills/data/schema_validator.py build-manifest --root data --output data/tmp/<stage>/manifest.json
    python3 skills/data/schema_validator.py check-manifest --root data --manifest data/tmp/<stage>/manifest.json
'''
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCHEMA_DIR = os.path.join(BASE, "data", "schema")
BASE_MANIFEST = os.path.join(BASE, "data", "manifest.json")
# 新結構目錄白名單（正式 root="data" 時，僅索引這些前綴下的 .json；舊資料目錄一律不索引）
DB_PREFIXES = ("data/master/", "data/prices/", "data/fundamentals/", "data/valuations/",
               "data/etf/", "data/indicators/", "data/events/", "data/metadata/")
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\+\d{2}:\d{2}|Z)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SUPPORTED_KEYWORDS = {
    "type", "required", "properties", "additionalProperties", "enum", "const",
    "pattern", "minimum", "maximum", "minItems", "maxItems", "minLength",
    "maxLength", "items", "prefixItems", "$ref",
}
UNSUPPORTED_KEYWORDS = (
    "not", "dependencies",
    "dependentRequired", "dependentSchemas", "contains",
    "unevaluatedItems", "unevaluatedProperties", "multipleOf",
    "uniqueItems",
)
# 2026-12-05 最小擴充（ETF B 方案統一 Schema 需求，證據見報告 §Validator 擴充）：
# oneOf/anyOf/allOf/if/then/else/propertyNames/exclusiveMinimum 由支援集移入實作；
# not/dependencies/dependent*/contains/unevaluated*/multipleOf/uniqueItems 維持 fail-closed。


class SchemaUnsupportedKeywordError(ValueError):
    '''Phase 2.1: fail loudly on unsupported JSON Schema keywords.'''


def _resolve(ref, root):
    assert ref.startswith("#/$defs/"), f"Only supports #/$defs/ refs: {ref}"
    node = root
    for part in ref[2:].split("/"):
        node = node[part]
    return node


def validate(instance, schema, root=None, path="$"):
    errs = []
    root = root if root is not None else schema
    for k in schema:
        if k.startswith("$") or k.startswith("x-"):
            continue
        if k in UNSUPPORTED_KEYWORDS:
            raise SchemaUnsupportedKeywordError(f"{path}: unsupported keyword: {k}")
    if "$ref" in schema:
        return validate(instance, _resolve(schema["$ref"], root), root, path)
    # ── 2026-12-05 最小擴充：組合式關鍵字（純增量；見 UNSUPPORTED_KEYWORDS 上方註記）──
    if "allOf" in schema:
        for sub in schema["allOf"]:
            errs.extend(validate(instance, sub, root, path))
    if "anyOf" in schema:
        if not any(not validate(instance, sub, root, path) for sub in schema["anyOf"]):
            errs.append(f"{path}: anyOf 無一分支通過")
    if "oneOf" in schema:
        passed = sum(1 for sub in schema["oneOf"] if not validate(instance, sub, root, path))
        if passed != 1:
            errs.append(f"{path}: oneOf 應恰好命中 1 個分支，實際 {passed}")
    if "if" in schema:
        cond_ok = not validate(instance, schema["if"], root, path)
        if cond_ok and "then" in schema:
            errs.extend(validate(instance, schema["then"], root, path))
        if not cond_ok and "else" in schema:
            errs.extend(validate(instance, schema["else"], root, path))
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            errs.append(f"{path}: {instance} <= exclusiveMinimum {schema['exclusiveMinimum']}")
        if "exclusiveMaximum" in schema and instance >= schema["exclusiveMaximum"]:
            errs.append(f"{path}: {instance} >= exclusiveMaximum {schema['exclusiveMaximum']}")
    if isinstance(instance, dict) and "propertyNames" in schema:
        for key in instance:
            errs.extend(validate(key, schema["propertyNames"], root, f"{path}:key:{key}"))
    t = schema.get("type")
    if t:
        types = t if isinstance(t, list) else [t]
        ok = False
        for tt in types:
            if tt == "object" and isinstance(instance, dict):
                ok = True
            elif tt == "array" and isinstance(instance, list):
                ok = True
            elif tt == "string" and isinstance(instance, str):
                ok = True
            elif tt == "integer" and isinstance(instance, int) and not isinstance(instance, bool):
                ok = True
            elif tt == "number" and isinstance(instance, (int, float)) and not isinstance(instance, bool):
                ok = True
            elif tt == "boolean" and isinstance(instance, bool):
                ok = True
            elif tt == "null" and instance is None:
                ok = True
        if not ok:
            return [f"{path}: type should be {t}, actual {type(instance).__name__}"]
    if "const" in schema and instance != schema["const"]:
        errs.append(f"{path}: const should be {schema['const']!r}, actual {instance!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errs.append(f"{path}: value {instance!r} not in enum {schema['enum']}")
    if isinstance(instance, str):
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errs.append(f"{path}: not matching pattern {schema['pattern']}")
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errs.append(f"{path}: length {len(instance)} < minLength {schema['minLength']}")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            errs.append(f"{path}: length {len(instance)} > maxLength {schema['maxLength']}")
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errs.append(f"{path}: {instance} < minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errs.append(f"{path}: {instance} > maximum {schema['maximum']}")
    if isinstance(instance, dict):
        for k in schema.get("required", []):
            if k not in instance:
                errs.append(f"{path}: missing required field {k}")
        props = schema.get("properties", {})
        for k, v in instance.items():
            if k in props:
                errs.extend(validate(v, props[k], root, f"{path}.{k}"))
            elif isinstance(schema.get("additionalProperties"), dict):
                errs.extend(validate(v, schema["additionalProperties"], root, f"{path}.{k}"))
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}: undefined field {k}")
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errs.append(f"{path}: {len(instance)} items < minItems {schema['minItems']}")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errs.append(f"{path}: {len(instance)} items > maxItems {schema['maxItems']}")
        prefix = schema.get("prefixItems")  # Draft 2020-12：位置 Tuple（P1 修正；舊 items 陣列語法升級）
        if isinstance(prefix, list):
            for i, v in enumerate(instance):
                if i < len(prefix):
                    errs.extend(validate(v, prefix[i], root, f"{path}[{i}]"))
        item_schema = schema.get("items")
        if item_schema is False:
            # items:false：prefixItems 之外的位置一律非法（列寬超出 Tuple 定義）
            start = len(prefix) if isinstance(prefix, list) else 0
            for i in range(start, len(instance)):
                errs.append(f"{path}[{i}]: extra item beyond prefixItems/{start} columns")
        elif isinstance(item_schema, list):
            # 舊版（Draft 07 風格）items 陣列 Tuple 語意——保留以相容既有測試 fixture
            for i, v in enumerate(instance):
                if i < len(item_schema):
                    errs.extend(validate(v, item_schema[i], root, f"{path}[{i}]"))
        elif item_schema:
            for i, v in enumerate(instance):
                errs.extend(validate(v, item_schema, root, f"{path}[{i}]"))
    return errs


def load_schema(name):
    with open(os.path.join(SCHEMA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ── Phase 3B-0 補強：資料集統計規則表（records fail-closed）──
# 每個白名單資料集的 records/symbols/date 計算規則；值 None＝該資料集尚未定義規則
# （production 出現檔案即 raise，不得以 null 掩蓋）。規則對應 data/schema/*.schema.json。
STATS_RULES = {
    "prices":       {"key": "stocks",       "shape": "dict_rows"},     # stocks: dict sym -> [[date,o,h,l,c,v],...]
    "master":       {"key": "stocks",       "shape": "list_of_dict"},  # stocks: [{sym,name,market,...},...]
    "fundamentals": {"key": "fundamentals", "shape": "dict_rows_obj"}, # fundamentals: dict sym -> [{period,eps,...},...]
    "valuations":   {"key": "valuations",   "shape": "dict_rows_arr"}, # valuations: dict sym -> [[date,pe,pb,dy],...]
    "etf":          {"key": "etfs",         "shape": "dict_obj"},      # etfs: dict sym -> {asof, items:[...], ...}
    "indicators":   None,
    "events":       None,
    "metadata":     None,
}
KNOWN_DATASETS = tuple(STATS_RULES)


def _stats_by_shape(d, rule):
    '''依規則計算統計；形態不符 raise ValueError（fail-loud，不以 null 掩蓋）。'''
    key, shape = rule["key"], rule["shape"]
    v = d.get(key)
    stats = {"records": None, "symbols": None, "date_from": None, "date_to": None}  # type: dict
    if shape == "dict_rows":  # prices: sym -> list of [date, ...]
        if not isinstance(v, dict) or not v or not all(isinstance(r, list) for s in v.values() for r in s):
            raise ValueError(f"prices 形態不符：{key} 應為 dict sym -> list of rows")
        stats["records"] = sum(len(rows) for rows in v.values())
        stats["symbols"] = len(v)
        if stats["records"]:
            cand = [rows[0][0] for rows in v.values() if rows] + [rows[-1][0] for rows in v.values() if rows]
            cand = [x for x in cand if isinstance(x, str) and DATE_RE.match(x)]
            if cand:
                stats["date_from"], stats["date_to"] = min(cand), max(cand)
    elif shape == "list_of_dict":  # master: [{sym,...},...]
        if not isinstance(v, list) or not v or not all(isinstance(r, dict) for r in v):
            raise ValueError(f"master 形態不符：{key} 應為 array of objects")
        stats["records"] = len(v)
        syms = {str(r["sym"]) for r in v if r.get("sym") is not None}
        if len(syms) != len(v):
            raise ValueError("master 存在缺 sym 或重複 sym 的記錄")
        stats["symbols"] = len(syms)
    elif shape == "dict_rows_obj":  # fundamentals: sym -> [{period,...},...]
        if not isinstance(v, dict) or not v or not all(isinstance(r, list) for r in v.values()):
            raise ValueError(f"fundamentals 形態不符：{key} 應為 dict sym -> list of objects")
        stats["records"] = sum(len(rows) for rows in v.values())
        stats["symbols"] = len(v)  # period 非交易日，date_from/to 維持 null
    elif shape == "dict_rows_arr":  # valuations: sym -> [[date,pe,pb,dy],...]
        if not isinstance(v, dict) or not v or not all(isinstance(r, list) for s in v.values() for r in s):
            raise ValueError(f"valuations 形態不符：{key} 應為 dict sym -> list of arrays")
        stats["records"] = sum(len(rows) for rows in v.values())
        stats["symbols"] = len(v)
        if stats["records"]:
            cand = [rows[0][0] for rows in v.values() if rows] + [rows[-1][0] for rows in v.values() if rows]
            cand = [x for x in cand if isinstance(x, str) and DATE_RE.match(x)]
            if cand:
                stats["date_from"], stats["date_to"] = min(cand), max(cand)
    elif shape == "dict_obj":  # etf: sym -> {asof, items, ...}
        if not isinstance(v, dict) or not v or not all(isinstance(r, dict) for r in v.values()):
            raise ValueError(f"etf 形態不符：{key} 應為 dict sym -> object")
        stats["records"] = sum(len(r.get("items") or []) for r in v.values())  # 持股列數
        stats["symbols"] = len(v)
        asofs = [r["asof"] for r in v.values()
                 if isinstance(r.get("asof"), str) and DATE_RE.match(r["asof"])]
        if asofs:
            stats["date_from"], stats["date_to"] = min(asofs), max(asofs)
    return stats


def _dataset_stats(path, dataset=None):
    '''Phase 3B-0 補強: compute manifest stats from a data file.
    records = total data rows; symbols = unique symbol count;
    date_from/date_to = earliest/latest data date (null only when the dataset truly
    has no dates). dataset given (production) -> strict rule dispatch: unknown dataset
    or shape mismatch raises (fail-closed, never null-masked). dataset None (test
    roots/fixtures) -> infer by top-level shape, unknown shapes yield null.'''
    with open(path, encoding="utf-8") as f:
        d = json.load(f)  # parse failure raises -> fail-loud
    if dataset is not None:
        rule = STATS_RULES.get(dataset, False)
        if rule is False:
            raise ValueError(f"資料集 {dataset!r} 未登錄於 STATS_RULES（fail-closed）")
        if rule is None:
            raise ValueError(f"資料集 {dataset!r} 尚未定義統計規則（fail-closed）")
        return _stats_by_shape(d, rule)
    # 測試 root：依 top-level 形態推斷（fixture 相容），無法判定 → null 不填造
    stocks = d.get("stocks") if isinstance(d, dict) else None
    if isinstance(stocks, dict) and all(isinstance(rows, list) for rows in stocks.values()) \
            and all(isinstance(r, list) for rows in stocks.values() for r in rows):
        return _stats_by_shape(d, {"key": "stocks", "shape": "dict_rows"})
    if isinstance(stocks, list):
        return _stats_by_shape(d, {"key": "stocks", "shape": "list_of_dict"})
    if isinstance(d.get("fundamentals"), dict):
        return _stats_by_shape(d, {"key": "fundamentals", "shape": "dict_rows_obj"})
    if isinstance(d.get("valuations"), dict):
        return _stats_by_shape(d, {"key": "valuations", "shape": "dict_rows_arr"})
    if isinstance(d.get("etfs"), dict):
        return _stats_by_shape(d, {"key": "etfs", "shape": "dict_obj"})
    return {"records": None, "symbols": None, "date_from": None, "date_to": None}


def audit_manifest_stats_rules(manifest_doc):
    '''QA Gate 契約：每個 entry 的資料集必須已有明確統計規則，且 status=valid 者
    records 不得為 null。回傳問題清單（空＝通過）。'''
    problems = []
    for ds, mkts in manifest_doc.get("markets", {}).items():
        for _market, files in mkts.items():
            for _fn, e in files.items():
                rel = e.get("path", "")
                parts = rel.split("/")
                ds_name = parts[1] if len(parts) > 2 else ds
                if ds_name not in STATS_RULES or STATS_RULES.get(ds_name) is None:
                    problems.append(f"{rel}: 資料集 {ds_name!r} 無明確統計規則")
                if e.get("status") == "valid" and e.get("records") is None:
                    problems.append(f"{rel}: records=null 不得為 valid（fail-closed）")
    return problems


def _is_production_root(root):
    return root.strip("/") == "data"


def _iter_whitelisted(base, root):
    '''Yield (rel_path, full_path) of indexable .json files.
    Production root "data": only DB_PREFIXES whitelist. Other roots: the named root itself.'''
    if _is_production_root(root):
        for prefix in DB_PREFIXES:
            d = os.path.join(base, prefix)
            if not os.path.isdir(d):
                continue
            for dirpath, _dn, filenames in os.walk(d):
                for fn in sorted(filenames):
                    if fn.endswith(".json") and fn != "manifest.json":
                        rel = os.path.relpath(os.path.join(dirpath, fn), base).replace(os.sep, "/")
                        yield rel, os.path.join(dirpath, fn)
    else:
        root_dir = os.path.join(base, root)
        if not os.path.isdir(root_dir):
            return
        for dirpath, _dn, filenames in os.walk(root_dir):
            for fn in sorted(filenames):
                if fn.endswith(".json") and fn != "manifest.json":
                    rel = os.path.relpath(os.path.join(dirpath, fn), base).replace(os.sep, "/")
                    yield rel, os.path.join(dirpath, fn)


def build_manifest(root="data", out_path=None, base=None):
    '''Build manifest.json (atomic write).
    Production root "data": index ONLY whitelisted new-structure dirs (DB_PREFIXES);
    old data (data/history/, data/kline/, data/us/, data/*.json) is never indexed.
    base=None -> repo root; test fixtures may pass an explicit base (mock repo).'''
    BASE_R = base or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if out_path is None:
        out_path = os.path.join(BASE_R, "data", "manifest.json")
    markets = {}
    for rel, full in _iter_whitelisted(BASE_R, root):
        if _is_production_root(root):
            parts = rel.split("/")  # data/<dataset>/<market>/<file>.json
            ds, market = parts[1], parts[2] if len(parts) > 3 else ""
            stats = _dataset_stats(full, dataset=ds)  # production: strict rules, fail-closed
        else:
            root_prefix = root.rstrip("/") + "/"
            after_root = rel[len(root_prefix):]
            parts = after_root.split("/")
            ds, market = parts[0], parts[1] if len(parts) > 1 else ""
            stats = _dataset_stats(full)  # test roots: shape inference
        year_file = parts[-1]
        year = int(year_file.replace(".json", "")) if year_file.endswith(".json") and year_file[:-5].isdigit() else None
        entry = {"path": rel, "size_bytes": os.path.getsize(full),
                 "sha256": sha256_file(full), "records": stats["records"],
                 "symbols": stats["symbols"],
                 "status": "provisional",
                 "last_updated": datetime.now(timezone.utc).strftime("%Y-%m-%d")}
        if stats["date_from"]:
            entry["date_from"] = stats["date_from"]
        if stats["date_to"]:
            entry["date_to"] = stats["date_to"]
        if year:
            entry["year"] = year
        markets.setdefault(ds, {}).setdefault(market, {})[os.path.basename(rel)] = entry
    doc = {"manifest_version": "1.0", "schema_version": "1.0.0",
           "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
           "markets": markets}
    tmp_path = out_path + ".tmp"
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
    os.replace(tmp_path, out_path)
    return doc


def check_manifest(manifest_path=None, root="data", base=None):
    '''Validate manifest: schema, path exists, SHA-256, size, records/symbols/dates
    (recomputed from disk, mismatch = error), QA status, unregistered files within
    whitelisted dirs only. No silent ignores.
    Fail-closed (Phase 3B-0 補強): production recompute uses strict dataset rules;
    records=null with status=valid is rejected.'''
    BASE_R = base or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if manifest_path is None:
        manifest_path = os.path.join(BASE_R, root, "manifest.json")
    errs = []
    with open(manifest_path, encoding="utf-8") as f:
        man = json.load(f)
    v_errs = validate(man, load_schema("manifest.schema.json"))
    errs.extend(f"manifest schema: {e}" for e in v_errs)
    base = BASE_R
    seen = set()
    for ds, mkts in man.get("markets", {}).items():
        for market, files in mkts.items():
            for fn, e in files.items():
                rel = e["path"]
                seen.add(rel)
                full = os.path.join(base, rel)
                if not os.path.exists(full):
                    errs.append(f"Path does not exist: {rel}")
                    continue
                actual = sha256_file(full)
                if actual != e["sha256"]:
                    errs.append(f"SHA-256 mismatch: {rel}")
                if os.path.getsize(full) != e["size_bytes"]:
                    errs.append(f"size mismatch: {rel}")
                if e.get("status") not in ("valid", "provisional"):
                    errs.append(f"QA failed/unconfirmed: {rel} status={e.get('status')}")
                # fail-closed: 資料集未定義統計規則（僅 production root），或 records=null 卻標 valid → 拒絕
                _ds_name = None
                if _is_production_root(root):
                    _ds_name = rel.split("/")[1] if rel.startswith("data/") and len(rel.split("/")) > 2 else None
                    if _ds_name is None or _ds_name not in STATS_RULES or STATS_RULES.get(_ds_name) is None:
                        errs.append(f"資料集 {_ds_name!r} 無明確統計規則（fail-closed）: {rel}")
                if e.get("status") == "valid" and e.get("records") is None:
                    errs.append(f"records=null 不得為 valid（fail-closed）: {rel}")
                # Phase 3B-0: recompute stats and compare (records/symbols/date_from/date_to)
                try:
                    stats = _dataset_stats(full, dataset=_ds_name if _is_production_root(root) else None)
                except Exception as ex:
                    errs.append(f"stats recompute failed: {rel}: {ex}")
                    continue
                for k in ("records", "symbols", "date_from", "date_to"):
                    if e.get(k) != stats[k]:
                        errs.append(f"{k} mismatch: {rel}: manifest={e.get(k)!r} disk={stats[k]!r}")
    # unregistered files: scan whitelisted dirs only (production) or the named test root
    for rel, _full in _iter_whitelisted(base, root):
        if rel not in seen:
            errs.append(f"Unregistered official data file: {rel}")
    return errs


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="JSON Schema validation and Manifest management")
    ap.add_argument("--schema")
    ap.add_argument("--file")
    ap.add_argument("--root", default="data", help="data root directory (default data)")
    ap.add_argument("--output", default=None, help="manifest output path")
    ap.add_argument("--manifest", default=None, help="manifest path for check-manifest (default <root>/manifest.json)")
    ap.add_argument("cmd", nargs="?", choices=["build-manifest", "check-manifest"])
    a = ap.parse_args()
    if a.schema and a.file:
        with open(a.file, encoding="utf-8") as f:
            inst = json.load(f)
        errs = validate(inst, load_schema(os.path.basename(a.schema)))
        if errs:
            print("\n".join(errs)); sys.exit(1)
        print(f"OK: {a.file} passed {os.path.basename(a.schema)}")
    elif a.cmd == "build-manifest":
        doc = build_manifest(root=a.root, out_path=a.output)
        n = sum(len(files) for mkts in doc["markets"].values() for files in mkts.values())
        print(f"manifest.json: {n} files indexed (root={a.root})")
    elif a.cmd == "check-manifest":
        errs = check_manifest(manifest_path=a.manifest, root=a.root)
        if errs:
            print("\n".join(errs)); sys.exit(1)
        print("OK: manifest validation passed (schema/path/SHA/size/records/symbols/dates/unregistered)")
