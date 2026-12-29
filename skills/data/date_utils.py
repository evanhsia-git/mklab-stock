#!/usr/bin/env python3
'''date_utils.py - Phase 3B-0 日期正規化與來源追溯（provenance）。

規則（Phase 3B-0 任務書第四節）：
1. 輸出日期一律 YYYY-MM-DD。
2. 支援原始 YYYYMMDD 與 YYYY-MM-DD 兩種輸入；其他格式視為非法 → fail-loud。
3. 缺少 trade_date 時，僅能在「來源檔名日期格式合法」的前提下使用檔名日期（fallback），
   且必須記錄推導情況——不得將推導日期偽裝成原始來源日期。
4. trade_date 存在且正規化後與檔名日期衝突 → fail-loud（不得靜默擇一）。
5. 本模組唯讀：不修改任何原始舊資料。

provenance 欄位（可序列化 dict）：
- source_field: "trade_date" | "filename"        （日期值的宣告來源）
- mode: "normalized_source_field" | "filename_fallback"
- raw_value: 原始欄位值（原樣，可能是 "20250801"、null 或其他）
- normalized: "YYYY-MM-DD"
- note: 人讀補充（如 "trade_date 缺/null，以檔名日期為準"）
'''
import gzip
import json
import os
import re
from datetime import date, datetime, timezone  # P2：date 用於真實日曆驗證

_COMPACT_RE = re.compile(r"^\d{8}$")
_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ProvenanceLog:
    '''Phase 3B-0 補強：日期推導 provenance 的獨立稽核紀錄（JSONL、append-only、原子寫入）。

    正式價格 JSON 保持精簡（provenance 不寫入資料檔）；推導紀錄落獨立稽核檔，
    保存：來源檔案、原始日期值（raw_value）、推導日期（normalized）、推導方式
    （mode: filename_fallback / normalized_source_field）與原因（note/reason）。
    遷移後可追溯（如 20261123.json 這類缺少 trade_date 的案例）。
    '''

    FIELDS = ("source_file", "source_field", "mode", "raw_value", "normalized", "note")

    def __init__(self, path):
        self.path = path

    def append(self, provenance, source_file, reason=None):
        '''把 derive_row_date 的 provenance dict 加上來源檔案與時間後寫入 JSONL（原子 append）。'''
        rec = {"recorded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00"),
               "source_file": source_file,
               "source_field": provenance["source_field"],
               "mode": provenance["mode"],
               "raw_value": provenance["raw_value"],
               "normalized": provenance["normalized"],
               "note": provenance.get("note", "")}
        if reason:
            rec["reason"] = reason
        # raw_value 允許 None（來源本就缺值，null 也是要保存的事實）；其餘欄位不得缺失
        missing = [k for k in ("recorded_at", "source_file", "source_field", "mode", "normalized", "note")
                   if rec.get(k) is None]
        if missing:
            raise InvalidDateError(f"provenance 紀錄欄位缺失（不得遺失）: {missing}")
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
        return rec

    def append_record(self, record, required=()):
        '''Phase 3B-2A 缺陷修復 D3：通用 JSONL 稽核紀錄（append-only、原子 append）。
        供價格歷史修正等非「日期推導」的稽核沿用同一檔案管理（不另建框架）。
        record 必須 JSON 可序列化；required 列出的鍵存在且值非 None，缺者 raise（不得遺失）。'''
        for k in required:
            if k not in record or record[k] is None:
                raise InvalidDateError(f"稽核紀錄缺少必要欄位 {k}（不得遺失）")
        try:
            line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError) as ex:
            raise InvalidDateError(f"稽核紀錄不可序列化（fail-loud）: {ex}") from ex
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        return record

    def load(self):
        '''讀回全部紀錄；檔案不存在 → 空清單；單行損壞 → raise（稽核檔不容損壞靜默）。'''
        if not os.path.exists(self.path):
            return []
        out = []
        opener = gzip.open if self.path.endswith(".gz") else open  # 輪替前的舊檔以 gzip 保存
        with opener(self.path, "rt", encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError as ex:
                    raise InvalidDateError(f"provenance 稽核檔第 {i} 行損壞（fail-loud）: {ex}") from ex
        return out

    def query(self, source_file=None, mode=None):
        '''按來源檔案／推導方式追溯；20261123.json 案例用 query(source_file=...)。'''
        return [r for r in self.load()
                if (source_file is None or r.get("source_file") == source_file)
                and (mode is None or r.get("mode") == mode)]


class InvalidDateError(ValueError):
    '''Phase 3B-0: 非法日期或日期來源衝突時 fail-loud。'''


def _valid_iso(s):
    if not _ISO_RE.match(s):
        return False
    y, m, d = int(s[0:4]), int(s[5:7]), int(s[8:10])
    if not 1900 <= y <= 2100:
        return False
    try:
        date(y, m, d)  # P2：標準日曆驗證（閏年、月日長度）——02-30、04-31 等不存在日期一律 False
        return True
    except ValueError:
        return False


def normalize_date(value):
    '''YYYYMMDD 或 YYYY-MM-DD → YYYY-MM-DD；其他一律 raise InvalidDateError（fail-loud）。'''
    if not isinstance(value, str):
        raise InvalidDateError(f"日期非字串：{value!r}")
    s = value.strip()
    if _ISO_RE.match(s):
        if not _valid_iso(s):
            raise InvalidDateError(f"非法日期（月日超出範圍）：{value!r}")
        return s
    if _COMPACT_RE.match(s):
        iso = f"{s[0:4]}-{s[4:6]}-{s[6:8]}"
        if not _valid_iso(iso):
            raise InvalidDateError(f"非法日期（月日超出範圍）：{value!r}")
        return iso
    raise InvalidDateError(f"不支援的日期格式（僅接受 YYYYMMDD / YYYY-MM-DD）：{value!r}")


def normalize_filename_date(filename_stem):
    '''由檔名主檔名（如 20250801）取得日期；不合法 → fail-loud。'''
    return normalize_date(filename_stem)


def derive_row_date(filename_stem, trade_date_raw, context=""):
    '''由（檔名, trade_date 原始值）推導資料日期，回傳 (date, provenance_dict)。

    規則：
    - trade_date_raw 為 None/空字串 → 使用檔名日期（filename_fallback），記錄 note。
    - trade_date_raw 可正規化：
        * 正規化結果 == 檔名日期 → normalized_source_field（正常路徑）。
        * 正規化結果 != 檔名日期 → raise InvalidDateError（衝突，fail-loud，不得靜默擇一）。
    - trade_date_raw 非法（非空但無法正規化）→ raise InvalidDateError。
    - 檔名日期不合法 → raise InvalidDateError（無論 trade_date 是否存在）。
    '''
    fname_date = normalize_filename_date(filename_stem)  # 非法即 raise
    if trade_date_raw is None or (isinstance(trade_date_raw, str) and not trade_date_raw.strip()):
        prov = {"source_field": "filename", "mode": "filename_fallback",
                "raw_value": trade_date_raw, "normalized": fname_date,
                "note": "trade_date 缺/null，以檔名日期為準（規則允許之 fallback，已記錄推導）"}
        if context:
            prov["context"] = context
        return fname_date, prov
    td = normalize_date(trade_date_raw)  # 非法即 raise
    if td != fname_date:
        raise InvalidDateError(
            f"日期來源衝突（fail-loud）：檔名日期={fname_date} vs trade_date 正規化={td}"
            f"（raw={trade_date_raw!r}）{('，' + context) if context else ''}；不得靜默擇一")
    prov = {"source_field": "trade_date", "mode": "normalized_source_field",
            "raw_value": trade_date_raw, "normalized": td, "note": "與檔名日期一致"}
    if context:
        prov["context"] = context
    return td, prov
