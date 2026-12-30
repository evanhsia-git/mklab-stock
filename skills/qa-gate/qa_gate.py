#!/usr/bin/env python3
"""
mklab-stock QA Gate — 品質門禁（零依賴、純 Python）

檢查群組（依序）：
  一、Python 語法與受控匯入         二、股票與行情資料、月份檔、公司行為登記
  三、JSON Schema                    四、HTML 結構（沿用 check_html_health.StructureChecker）
  五、CSS 主題／語法／自訂屬性       六、DataTable 欄位、pagerId、JS 語法
  七、內部連結

用法：
  qa_gate.py --json <path>           唯讀掃描（qa-gate.yml 使用）
  qa_gate.py --gate                  完整閘門：掃描 → verdict → 回歸測試
  qa_gate.py --freshness [paths..]   唯讀日期防回退判定（不寫檔）
  qa_gate.py --recover [paths..]     兩階段資料恢復（寫入＋stage，須授權流程呼叫）
退出碼：0 = ALLOW DEPLOY，1 = BLOCK DEPLOY
"""
import ast
import datetime as dt
import functools
import glob
import gzip
import hashlib
import importlib.util
import json
import math
import multiprocessing
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import List

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")

# 匯入順序與原版一致（scripts 最後插入 → 優先權最高）
for _p in (os.path.join(ROOT, "skills", "data"), os.path.join(ROOT, "skills", "qa-gate"), SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import v2_2_shared_writer  # noqa: E402  # 月份檔 Schema 的唯一驗證實作
import fetch_business_signal  # noqa: E402  # 景氣燈號與分數區間的對應
import fetch_us_sentiment  # noqa: E402  # 美股恐懼與貪婪的指標項目
import fetch_us_macro  # noqa: E402  # FOMC、CPI 的一致性規則
import market_months  # noqa: E402  # P1／P2 月檔的讀取規則（與讀取端共用）

try:
    import corporate_actions  # 公司行為單一邏輯源（skills/data）
    _CA_IMPORT_ERROR = None
except Exception as _e:  # pragma: no cover
    corporate_actions = None
    _CA_IMPORT_ERROR = str(_e)

try:
    from check_html_health import StructureChecker as _Health
    _HEALTH_IMPORT_ERROR = None
except Exception as _e:  # pragma: no cover
    _Health = None
    _HEALTH_IMPORT_ERROR = str(_e)

# 報告完整性契約的單一真相源在 scripts/ci_qa_verdict.py；此處只匯入、不複製。
from ci_qa_verdict import (SCHEMA_VERSION, EXPECTED_CHECKS_TOTAL, REQUIRED_CHECKS,  # noqa: E402
                          CONDITIONAL_CHECK_SLACK, effective_check_count)

# ------------------------------------------------------------
# 常數
# ------------------------------------------------------------
DATE_FIELDS = ("as_of", "asof", "date", "last_updated", "updated", "updated_at")
FRESHNESS_DEFAULT_PATHS = ("data/stocks.json", "data/industry.json")

_COMPACT_DATE = re.compile(r"[0-9]{8}")
_ISO_DATE = re.compile(r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})")
_ISO_DATETIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}"
    r"(?::[0-9]{2}(?:\.(?:[0-9]{3}|[0-9]{6}))?)?"
    r"(?:Z|[+-][0-9]{2}:[0-9]{2})?"
)
_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_CSS_EQ_RE = re.compile(r"(?<!\[)\b([a-zA-Z-]{3,})=(?![\"'])([a-zA-Z0-9#.%\-]+)(?=[;\s}])")
_VAR_DEF_RE = re.compile(r"(--[a-zA-Z0-9-]+)\s*:")
_VAR_USE_RE = re.compile(r"var\(\s*(--[a-zA-Z0-9-]+)")
_INLINE_HARD_RE = re.compile(r'style=["\'][^\'"]*(?<!-)(?:color|background|font-size|font-family)\s*:', re.I)
_INLINE_VAR_DEF_RE = re.compile(r'style="[^"]*(--[a-zA-Z0-9-]+)\s*:')
_JS_VAR_DEF_RE = re.compile(r'style=\\?["\'][^"\']*?(--[a-zA-Z0-9-]+)\s*:')
_JS_SETPROP_RE = re.compile(r'style\.setProperty\(\s*[\'"](--[a-zA-Z0-9-]+)')
_COLUMNS_RE = re.compile(r"const COLUMNS\s*=\s*\{(.*?)\n\s*\};", re.S)
_COLUMN_KEY_RE = re.compile(r"^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*:\s*\{", re.M)
_COLS_RE = re.compile(r"cols\s*:\s*\[([^\]]*)\]")
_COLDEF_FLAT_RE = re.compile(r"\b(?:COL_DEFAULT|baseCols|VAL_COLS)\s*=\s*\[([^\]]*)\]")
_COLDEF_GROUPS_RE = re.compile(r"\bCOL_GROUPS\s*=\s*\[(.*?)\];", re.S)
_COLGROUP_PAIR_RE = re.compile(r"\[\s*['\"]([a-zA-Z_][a-zA-Z0-9_]*)['\"]\s*,")
_CONCAT_COLS_RE = re.compile(r"\.concat\(\s*\[([^\]]*)\]\s*\)")
_COL_NAME_RE = re.compile(r"['\"]([a-zA-Z_][a-zA-Z0-9_]*)['\"]")
_PAGER_ID_RE = re.compile(r"pagerId\s*:\s*['\"]([a-zA-Z0-9_-]+)['\"]")
_CLASS_RE = re.compile(r'class=["\']([^"\']*)["\']')
_SCRIPT_BLOCK_RE = re.compile(r"<script>(.*?)</script>", re.S)
_RES_RE = re.compile(r'(?:href|src)=["\']([^"\']+)["\']')
_REQ_NAME_RE = re.compile(r"[=<>!\[]")

PY_FILES = [
    "skills/data/fetch_data.py",
    "skills/data/fetch_us_data.py",
    "skills/data/fetch_us_universe.py",
    "skills/data/build_digest.py",
    "skills/data/backfill_digest.py",
    "skills/data/data_rules.py",
    "skills/data/append_prices.py",
    "skills/data/sanitize_snapshot.py",
    "skills/data/compute_indicators.py",
    "skills/qa-gate/check_html_health.py",
    "skills/qa-gate/qa_gate.py",
]

# (檔案, WARN_KB, ERROR_KB)：WARN≈現況+30%，ERROR≈+60%
BUDGETS = [
    ("data/stocks.json", 1500, 2000),
    ("data/official-fundamentals.json", 1500, 2200),
    ("data/market-extras.json", 1200, 1800),
    ("data/twii-long.json", 500, 800),
    ("data/etf-holdings.json", 1250, 1800),  # 2026-12-23：過期的前 10 大改為有基準日的前 100 大
    ("data/us/us-stocks.json", 650, 800),
    ("data/us/us-etfs.json", 150, 250),
    ("data/etf-price-history-bfill.json", 3400, 4500),
    ("data/tw-signals.json", 220, 300),
]
UNREGISTERED_BIG_KB = 800

# ------------------------------------------------------------
# 基礎工具
# ------------------------------------------------------------
def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _opt_json(rel):
    fp = os.path.join(ROOT, rel)
    return _read_json(fp) if os.path.exists(fp) else None


def _num(v):
    """有限的 int/float（排除 bool、NaN、±inf）。"""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _stock_rows(doc):
    """stocks.json 可能是 {"meta":…,"stocks":[…]}、{"data":[…]} 或裸陣列。"""
    if isinstance(doc, dict):
        for key in ("stocks", "data"):
            if key in doc:
                return doc[key]
    return doc


@functools.lru_cache(maxsize=None)
def _schema_validator():
    """schema_validator 模組只載入一次（只快取模組本身，不快取任何資料）。"""
    path = os.path.join(ROOT, "skills", "data", "schema_validator.py")
    spec = importlib.util.spec_from_file_location("_schema_validator_qa", path)
    assert spec is not None and spec.loader is not None, "schema_validator.py spec 載入失敗"
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ------------------------------------------------------------
# 資料新鮮度守門（Data Protection v2.1）：防回退 + 兩階段恢復
# ------------------------------------------------------------
def normalize_date(value):
    """回傳有效日期的 ISO 格式（YYYY-MM-DD），否則 None。"""
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        if _COMPACT_DATE.fullmatch(text):
            return dt.date(int(text[:4]), int(text[4:6]), int(text[6:])).isoformat()
        m = _ISO_DATE.fullmatch(text)
        if m:
            return dt.date(*map(int, m.groups())).isoformat()
        if _ISO_DATETIME.fullmatch(text):
            return dt.datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None
    return None


def extract_date(raw):
    """JSON（bytes）的權威日期。meta.<field> 優先；第一個命中欄位無效即回 None（後段不得掩蓋壞日期）。"""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(doc, dict):
        return None
    for container in (doc.get("meta"), doc):
        if not isinstance(container, dict):
            continue
        for key in DATE_FIELDS:
            if key in container:
                return normalize_date(container[key])
    return None


def _git(*args):
    return subprocess.run(["git", *args], capture_output=True)


def _resolve_commit(ref, optional=False):
    r = _git("rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if r.returncode == 0:
        return r.stdout.decode("utf-8").strip()
    if optional:
        print(f"[freshness] WARNING: unavailable optional ref {ref}", file=sys.stderr)
        return None
    raise RuntimeError(f"Cannot resolve {ref}: {r.stderr.decode('utf-8', errors='replace').strip()}")


def _read_blob(ref, path):
    """回傳 ref 下 path 的原始位元組；ref 為 None 或檔案不存在時回 None。"""
    if ref is None:
        return None
    listing = _git("ls-tree", "-z", ref, "--", path)
    if listing.returncode != 0:
        raise RuntimeError(f"ls-tree {ref}:{path} failed")
    if not listing.stdout:
        return None
    blob = _git("show", f"{ref}:{path}")
    if blob.returncode != 0:
        raise RuntimeError(f"show {ref}:{path} failed")
    return blob.stdout


def _safe_target(path):
    """回傳位於 ROOT 內、且路徑上沒有 symlink 的絕對路徑；否則拋 RuntimeError。"""
    if not path or path.startswith("-") or Path(path).is_absolute() or ".." in Path(path).parts:
        raise RuntimeError(f"Invalid repository path: {path}")
    root = Path(ROOT).resolve()
    cand = root / path
    node = cand
    while node != root and root in node.parents:  # 逐層檢查，任何一層是 symlink 即拒絕
        if node.is_symlink():
            raise RuntimeError(f"Refusing symlink in recovery path: {path}")
        node = node.parent
    resolved = cand.resolve()
    if resolved == root:
        raise RuntimeError(f"Invalid repository path: {path}")
    if not resolved.is_relative_to(root):
        raise RuntimeError(f"Recovery path escapes repository: {path}")
    return resolved


def plan_recovery(paths):
    """Phase 1（唯讀）：決定每個路徑、驗證每份替換內容，不寫任何檔案。"""
    refs = {"HEAD@{1}": _resolve_commit("HEAD@{1}", optional=True),
            "origin/main": _resolve_commit("origin/main", optional=True)}
    restores = []  # (path, 要寫入的位元組, 已驗證日期)
    root = Path(ROOT).resolve()
    for path in dict.fromkeys(paths):
        target = _safe_target(path)
        rel = target.relative_to(root).as_posix()
        try:
            working = target.read_bytes()
        except OSError as exc:
            raise RuntimeError(f"Cannot read {path}: {exc}") from exc

        candidates = {"working": working}
        for label, ref in refs.items():
            blob = _read_blob(ref, rel)
            if blob is not None:
                candidates[label] = blob

        dates = {label: extract_date(raw) for label, raw in candidates.items()}
        for label, value in dates.items():
            if value is None:
                print(f"[freshness] WARNING: {path}: invalid date/JSON in {label}", file=sys.stderr)
        valid = {label: value for label, value in dates.items() if value is not None}
        if not valid:
            raise RuntimeError(f"{path}: no valid dated candidate")

        best = max(valid, key=valid.get)  # 同分時 working 優先（max 回傳第一個最大鍵）
        print(f"[freshness] {path}: {dates}; selected {best}")
        if best != "working":
            restores.append((target, candidates[best], valid[best]))
    return restores


def _atomic_write(target: Path, data: bytes):
    """同目錄唯一暫存檔寫入後 os.replace：要嘛舊檔、要嘛新檔，不會留下半寫入的檔案。

    暫存檔以 tempfile.mkstemp() 在 target.parent 建立（O_EXCL 唯一命名），
    不使用可預測的固定名稱——避免預先植入同名 symlink 時 write 跟隨它寫到 ROOT 外。
    例外時清理暫存檔；成功後暫存檔即被原子替換為正式目標，不殘留。
    """
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent),
                                    prefix=target.name + ".", suffix=".qa-recover.tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, target)
    finally:
        try:
            if tmp.is_symlink() or tmp.exists():
                tmp.unlink()
        except FileNotFoundError:
            pass


def apply_recovery(restores):
    """Phase 2：寫入並 stage 已驗證的替換內容（只 stage 本次恢復的檔案）。

    任一步失敗：還原所有已改動檔案的原始位元組，並取消本次 stage，不留半套狀態。
    """
    root = Path(ROOT).resolve()
    rels = []
    for target, raw, expected in restores:  # 全部驗證完才開始寫入
        safe = _safe_target(target.relative_to(root).as_posix())
        if safe != target or extract_date(raw) != expected:
            raise RuntimeError(f"Recovery verification failed: {target}")
        rels.append(target.relative_to(root).as_posix())

    # 不得污染使用者既有 staged 狀態：目標檔案已有 staged 變更時拒絕（fail closed）。
    # 否則成功路徑的 git add 會覆寫其 index 內容、失敗路徑的 git reset 會不可逆遺失之。
    for rel in rels:
        if _git("diff", "--cached", "--quiet", "--", rel).returncode != 0:
            raise RuntimeError(
                f"Refusing recovery: {rel} has staged changes; "
                "commit or stash them first (recovery must not overwrite the index)")

    originals, staged = [], []
    try:
        for target, raw, _ in restores:
            originals.append((target, target.read_bytes()))
            _atomic_write(target, raw)
        for rel in rels:
            if _git("add", "--", rel).returncode != 0:
                raise RuntimeError(f"git add {rel} failed")
            staged.append(rel)
    except Exception:
        for target, orig in originals:
            _atomic_write(target, orig)
        if staged:
            _git("reset", "-q", "--", *staged)
        raise


# ------------------------------------------------------------
# 報告模型
# ------------------------------------------------------------
_SEVERITY = ("PASS", "WARNING", "ERROR")


@dataclass
class Check:
    cat: str
    name: str
    status: str = "PASS"
    detail: str = ""
    fix: str = ""
    loc: str = ""

    def _set(self, status, detail="", fix="", loc=""):
        """同一項目只升級、不降級：先記錄的 ERROR／WARNING 不會被後面的 ok() 蓋掉；同級訊息合併。"""
        old, new = _SEVERITY.index(self.status), _SEVERITY.index(status)
        if new > old:
            self.status, self.detail, self.fix, self.loc = status, detail, fix, loc
        elif new == old:
            self.detail = "；".join(x for x in (self.detail, detail) if x)
            self.fix, self.loc = self.fix or fix, self.loc or loc
        return self

    def ok(self, detail=""):
        return self._set("PASS", detail)

    def warn(self, detail, fix="", loc=""):
        return self._set("WARNING", detail, fix, loc)

    def error(self, detail, fix="", loc=""):
        return self._set("ERROR", detail, fix, loc)


checks: List[Check] = []
executed_names: set = set()


def add(c: Check):
    # 重複 name 視為湊數（報告完整性契約）：立即失敗，不產出報告。
    if c.name in executed_names:
        raise RuntimeError(f"duplicate check name: {c.name}")
    executed_names.add(c.name)
    checks.append(c)


@contextmanager
def checking(cat, name, loc="", fix="", on_fail="error"):
    """一個檢查項目：區塊內發生例外時記為 on_fail（預設 ERROR），結束時登記到報告。"""
    c = Check(cat, name)
    try:
        yield c
    except Exception as e:
        getattr(c, on_fail)(f"檢查失敗: {type(e).__name__}: {e}", fix, loc)
    add(c)


# ------------------------------------------------------------
# 公司行為輔助
# ------------------------------------------------------------
def _ca_problems(a: dict) -> List[str]:
    """登記條目缺少的必要欄位（空清單＝完整）。"""
    probs = []
    if not str(a.get("source") or "").strip():
        probs.append("source")
    # capital_reduction＝減資（彌補虧損或現金退還股款）、stock_dividend＝無償配股；四種都要有換發比率
    if a.get("type") not in ("split", "reverse_split", "capital_reduction", "stock_dividend"):
        probs.append("type")
    try:
        ratio = float(a.get("ratio") or a.get("implied_ratio") or 0)
    except (TypeError, ValueError):
        ratio = 0
    if ratio <= 0:
        probs.append("ratio")
    if not str(a.get("resume_date") or "").strip():
        probs.append("resume_date")
    return probs


def _ca_explains_move(ca, chg):
    """登記的公司行為能否解釋這筆 >30% 的單日漲跌（唯一豁免判準，純函式）。

    ratio 語意為「新股／舊股」：事件後理論倍數 = 1 / ratio。
    有現金退還（減資）時理論值需扣掉退還款，無法精確驗證，不予豁免。
    容許誤差 ±10%（漲跌停、復牌當日行情造成的偏離）。
    """
    if not isinstance(ca, dict) or ca.get("cash_refund"):
        return False
    try:
        ratio = float(ca["ratio"])
        factor = 1.0 + float(chg) / 100.0
    except (KeyError, TypeError, ValueError):
        return False
    if ratio <= 0 or factor <= 0:
        return False
    return abs(factor * ratio - 1.0) <= 0.10


def _move_reason(ca, quantified):
    if quantified and ca.get("cash_refund"):
        return "現金減資無法自動驗證，需人工確認"
    if quantified:
        return "公司行為比率與漲跌不符"
    if ca:
        return "公司行為尚未量化（無 ratio）"
    return "無公司行為登記"


# ------------------------------------------------------------
# 行情 OHLC 掃描（唯讀，可單元測試）
# ------------------------------------------------------------
def scan_prices(root):
    """data/prices/{tw,us}/*.json 每檔只讀一次，同時完成 Schema、OHLC 邏輯與最新日期（唯讀）。

    - Schema：price.schema.json 只規範型別與日期格式，因此每檔以「日期＋各欄型別」相同的列取一列代表送驗
    - OHLC 全 0＝無成交（allzero）；全 0 卻有成交量 → zero_vol；含 null＝停牌，跳過
    - 邏輯違反取五項偏差的最大值：<1% → micro；>=1% → macro
    """
    sv = _schema_validator()
    schema = sv.load_schema("price.schema.json")
    out = {"total": 0, "macro": [], "structural": [], "schema": [], "zero_vol": [],
           "micro": 0, "allzero": 0, "single_zero": 0, "last": {"tw": {}, "us": {}}}
    for mkt in ("tw", "us"):
        last = out["last"][mkt]
        for fp in sorted(glob.glob(os.path.join(root, "data", "prices", mkt, "*.json"))):
            name = f"{mkt}/{os.path.basename(fp)}"
            try:
                doc = _read_json(fp)
                stocks = doc["stocks"].items()
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
                out["structural"].append(f"{name}: 解析失敗 {type(e).__name__} {e}")
                continue
            seen, sample = set(), {}
            for sym, rows in stocks:
                if not isinstance(rows, list):
                    sample[sym] = rows
                    continue
                if rows and isinstance(rows[-1], list) and rows[-1]:
                    last[sym] = max(str(rows[-1][0]), last.get(sym, ""))
                for row in rows:
                    out["total"] += 1
                    shape = (row[0] if row and isinstance(row[0], str) else None, *map(type, row)) \
                        if isinstance(row, list) else type(row)
                    if shape not in seen:
                        seen.add(shape)
                        sample.setdefault(sym, []).append(row)
                    if not isinstance(row, list) or len(row) < 6:
                        out["structural"].append(f"{mkt}/{sym}: 列結構不足 {str(row)[:40]}")
                        continue
                    _scan_row(out, mkt, sym, row)
            out["schema"] += [f"{name} {e}" for e in sv.validate({**doc, "stocks": sample}, schema)[:3]]
    return out


def _scan_row(out, mkt, sym, row):
    day, o, h, lo, cl, vol = row[:6]
    if None in (o, h, lo, cl):
        if any(v == 0 for v in (o, h, lo, cl)) and not any((o, h, lo, cl)) and vol:
            out["zero_vol"].append(f"{mkt}/{sym}@{day}")
        if any(v is not None and not _num(v) for v in (o, h, lo, cl)):
            out["structural"].append(f"{mkt}/{sym}@{day}: 非數字值 {(o, h, lo, cl)}")
        return
    if not (_num(o) and _num(h) and _num(lo) and _num(cl)):
        out["structural"].append(f"{mkt}/{sym}@{day}: 非數字值 {(o, h, lo, cl)}")
        return
    if o and h and lo and cl:
        if lo <= o <= h and lo <= cl <= h:
            return
    elif not (o or h or lo or cl):
        out["allzero"] += 1
        if vol:
            out["zero_vol"].append(f"{mkt}/{sym}@{day}")
        return
    else:
        out["single_zero"] += 1
    dev = max(100.0 if h < lo else 0.0,
              *(((lo - v) / lo * 100 if lo else 100.0) if v < lo else 0.0 for v in (cl, o)),
              *(((v - h) / h * 100 if h else 100.0) if v > h else 0.0 for v in (cl, o)))
    if dev >= 1.0:
        out["macro"].append(f"{mkt}/{sym}@{day} C={cl} L={lo} H={h} O={o} ({dev:.2f}%)")
    elif dev > 0:
        out["micro"] += 1


# ============================================================
# 各檢查群組
# ============================================================
# ------------------------------------------------------------
# 受控匯入探針（P0-1）
# ------------------------------------------------------------
# 子進程執行被測模組的頂層程式碼，audit hook 阻擋寫檔／檔案系統變更／網路／程序建立。
# 必須用子進程：sys.addaudithook 不可卸除，若在主進程安裝會污染整個 QA 執行。
# 任一環節失敗（逾時、進程非零退出、輸出不可解析）一律回傳失敗，絕不假 PASS。
# 範圍說明（誠實揭露）：audit hook 是縱深防禦，不是完整安全沙箱——
# ctypes 直接 syscall、C 擴充模組私有路徑、或不觸發 listed audit events 的操作
# 無法保證全數攔截；它攔截的是 CPython 路徑上常見的 mutating 操作與程序建立，
# 並以「失敗即判 ERROR」確保不確定時不假 PASS。正常模組讀檔不受影響
# （open 僅阻擋含 w/a/x/+ 的模式；探針以 -B 執行避免寫入 .pyc）。
_IMPORT_PROBE_CODE = r'''
import importlib.util, json, sys, traceback

_BLOCKED_FS = frozenset((
    "os.remove", "os.unlink", "os.rename", "os.mkdir", "os.rmdir",
    "os.chmod", "os.chown", "os.lchmod", "os.link", "os.symlink",
    "os.truncate", "os.mknod", "os.utime",
))
_BLOCKED_PROCESS = frozenset((
    "subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn",
    "os.fork", "os.forkpty", "pty.spawn",
))

def _hook(event, args):
    if event == "open":
        mode = args[1] or ""
        if any(c in str(mode) for c in "wax+"):
            raise PermissionError("BLOCKED_WRITE: " + str(args[0]))
    elif event.startswith("socket."):
        raise PermissionError("BLOCKED_NETWORK: " + event)
    elif event in _BLOCKED_FS:
        raise PermissionError("BLOCKED_FS: " + event)
    elif event in _BLOCKED_PROCESS or event.startswith("os.exec") or event.startswith("os.spawn"):
        raise PermissionError("BLOCKED_PROCESS: " + event)

sys.addaudithook(_hook)
try:
    spec = importlib.util.spec_from_file_location("_qa_import_probe", sys.argv[1])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    print(json.dumps({"ok": True}))
except BaseException as exc:
    print(json.dumps({"ok": False,
                      "error": f"{type(exc).__name__}: {exc}",
                      "tb": traceback.format_exc(limit=3)}))
'''
_IMPORT_PROBE_TIMEOUT = 60


def _controlled_import(abs_path):
    """子進程受控匯入單一模組檔案。回傳 (ok, detail)；任何不確定一律失敗（fail closed）。"""
    try:
        r = subprocess.run(
            [sys.executable, "-B", "-c", _IMPORT_PROBE_CODE, abs_path],
            capture_output=True, text=True, timeout=_IMPORT_PROBE_TIMEOUT, cwd=ROOT)
    except subprocess.TimeoutExpired:
        return False, f"受控匯入逾時（{_IMPORT_PROBE_TIMEOUT}s）"
    if r.returncode != 0:
        return False, f"探針進程退出碼 {r.returncode}：" + (r.stderr or r.stdout).strip()[-300:]
    try:
        out = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError, AttributeError):
        return False, "探針輸出無法解析：" + repr(r.stdout[-200:])
    if out.get("ok") is True:
        return True, ""
    return False, ((out.get("error") or "unknown") + "\n" + (out.get("tb") or ""))[:600]


def _python_files():
    return sorted(p for d in ("skills/data", "skills/qa-gate", "scripts") for p in glob.glob(os.path.join(ROOT, d, "*.py")))


def _sec_python():
    """一、Python：全部腳本的語法，以及核心模組的受控匯入（頂層不得寫檔／連網／開子程序）。"""
    with checking("Python", "Python 語法", fix="修正語法錯誤") as c:
        files = _python_files()
        for path in files:
            try:
                ast.parse(_read(path), path)
            except SyntaxError as e:
                c.error(f"{os.path.relpath(path, ROOT)}:{e.lineno} {e.msg}", "修正語法錯誤", path)
        c.ok(f"{len(files)} 個檔案")
    with checking("Python", "Python 核心模組匯入") as c:
        for pf in PY_FILES:
            ok, detail = _controlled_import(os.path.join(ROOT, pf))
            if not ok:
                c.error(f"{pf}：{detail}", "修正模組匯入錯誤（受控匯入：不得在頂層寫檔／連網／開子進程）", pf)
        c.ok(f"{len(PY_FILES)} 個模組")


def _nullkey(v):
    """meta 序列化後物件鍵為字串，None 以 'null' 表示（#313）。"""
    return "null" if v is None else v


def _check_budgets():
    """資料檔案大小預算。ETF 持股以壓縮後大小判斷 WARN（前端傳輸量），其餘用原始大小。"""
    with checking("CI", "資料檔案大小預算（膨脹監控）") as c:
        for rel, warn_kb, err_kb in BUDGETS:
            fp = os.path.join(ROOT, rel)
            if not os.path.exists(fp):
                c.warn(f"{rel} 不存在（預算 {warn_kb}KB 未生效）")
                continue
            raw_kb = warn_size = os.path.getsize(fp) / 1024
            if rel == "data/etf-holdings.json":
                warn_size = len(gzip.compress(Path(fp).read_bytes())) / 1024
            msg = f"{rel}: {raw_kb:.0f} KB（WARN {warn_kb}／ERROR {err_kb}）"
            if raw_kb > err_kb:
                c.error(f"{msg}——超 ERROR 預算，需瘦身或重新評估預算", "", rel)
            elif warn_size > warn_kb:
                c.warn(f"{msg}——超 WARN 預算，膨脹趨勢需關注")
            else:
                c.ok(msg)
        registered = {rel for rel, _, _ in BUDGETS}
        for f in glob.glob(os.path.join(ROOT, "data", "*.json")):
            rel, size_kb = os.path.relpath(f, ROOT), os.path.getsize(f) / 1024
            if rel not in registered and size_kb > UNREGISTERED_BIG_KB:
                c.warn(f"{rel}: {size_kb:.0f} KB 未登記預算——加入 BUDGETS 以納入監控")


def _sec_data():
    """二、資料完整性（stocks／行情／公司行為）。回傳 (stocks_data, rows)。"""
    stocks_path = os.path.join(ROOT, "data", "stocks.json")
    ca_path = os.path.join(ROOT, "data", "corporate-actions.json")
    try:
        stocks_data = _read_json(stocks_path)
    except (OSError, ValueError) as e:
        # 無法解析時不產出報告（main 會捕捉並以非零退出）
        raise RuntimeError(f"無法讀取 data/stocks.json: {e}")
    rows = _stock_rows(stocks_data)

    # 代號唯一
    with checking("Data", "股票代號唯一", stocks_path, fix="修復 JSON") as c:
        codes = [k for k in (s.get("code") or s.get("sym") for s in rows) if k]
        if len(codes) != len(set(codes)):
            dup = {k for k, n in Counter(codes).items() if n > 1}
            c.error(f"重複代號: {dup}", "去重", stocks_path)
        else:
            c.ok(f"{len(codes)} 檔唯一")

    # 髒值：null 是合法的「缺資料」；真正的髒值是 NaN/Infinity、空字串、字串 "-"
    with checking("Data", "無髒值 (NaN/null/undefined/Infinity/空字串/非法'-')", stocks_path) as c:
        dirty, nulls = [], 0
        for s in rows:
            for k, v in s.items():
                if v is None:
                    nulls += 1
                elif v == "" or v == "-" or (isinstance(v, float) and not math.isfinite(v)):
                    dirty.append(f"{s.get('sym', '?')}.{k}={v!r}")
        if dirty:
            c.warn("; ".join(dirty[:10]), "確認資料源是否涵蓋該標的；缺資料請用 null，不要用空字串或 '-'", stocks_path)
        else:
            c.ok(f"無髒值（另有 {nulls} 個 null 欄位＝缺資料，前端顯示「-」）")

    # 資料品質規則（skills/data/data_rules.py）：每條規則對應一次真實事故
    try:
        import data_rules as _dr
        issues = _dr.validate_snapshot(stocks_data, _opt_json("data/us/us-stocks.json"),
                                       _opt_json("data/us/us-etfs.json"),
                                       _opt_json("data/etf-holdings.json"),
                                       _opt_json("data/etf-meta.json"))
        if not issues:
            add(Check("Data", "資料品質規則（單位/股本/EPS-PE/日期/美股）").ok("全部通過"))
        for it in issues:
            ck = Check("Data", f"[{it['code']}] {it['msg'][:60]}")
            if it["level"] == "ERROR":
                ck.error(it["msg"], "依 skills/data/data_rules.py 的規則修正資料後重跑", "data/stocks.json")
            else:
                ck.warn(it["msg"], "確認後納入改善計畫", "data/stocks.json")
            add(ck)
    except Exception as e:
        add(Check("Data", "資料品質規則").error(f"規則檢查失敗: {e}", "修復 data_rules.py", "skills/data/data_rules.py"))

    _sec_manifest()
    _sec_prices()
    _sec_history_parallel()

    # OHLC 合理性（快照）
    with checking("Data", "OHLC 合理性 (L<=O,C<=H, H>=L, 價格>0, 成交量>=0, 市值>0)", stocks_path) as c:
        bad, checked = [], 0
        for s in rows:
            o, hi, lo, cl = s.get("open"), s.get("high"), s.get("low"), s.get("price")
            vol, mc = s.get("volume"), s.get("market_cap")
            if not all(_num(x) for x in (o, hi, lo, cl)):
                continue  # 停牌／無成交：OHLC 為 null，屬合法狀態
            checked += 1
            if not (hi >= lo and lo <= o <= hi and lo <= cl <= hi and cl > 0):
                bad.append(s.get("sym"))
            elif _num(vol) and vol < 0:
                bad.append(s.get("sym"))
            elif _num(mc) and mc <= 0:
                bad.append(s.get("sym"))
        if bad:
            c.error(f"OHLC 異常 {len(bad)} 檔: {bad[:10]}", "修正來源資料，不得發布", stocks_path)
        else:
            c.ok(f"{checked} 檔有效 OHLC 全部合理")

    _sec_abnormal_moves(rows, stocks_path)
    _sec_python_deps()
    _check_budgets()
    _sec_meta_and_freshness(stocks_data, rows, stocks_path)
    _sec_corporate_actions(rows, ca_path)
    return stocks_data, rows


def _sec_digest_provenance(stocks_data):
    """驗證本次重建 Digest 的來源雜湊與台股官方收盤定稿證據。"""
    c = Check("Data", "Digest 官方收盤定稿與 indices.json SHA256")
    try:
        as_of = normalize_date((stocks_data or {}).get("meta", {}).get("as_of"))
        if not as_of:
            c.error("stocks.json meta.as_of 無效，無法核對 Digest 日期", "", "data/stocks.json")
            add(c)
            return
        digest_path = os.path.join(ROOT, "data", "digest", f"digest-{as_of[:7]}.json")
        month_digests = _read_json(digest_path).get("digests") or {} if os.path.isfile(digest_path) else {}
        digest = month_digests.get(as_of.replace("-", ""))
        if digest is None:
            c.error(f"本次行情已重建 Digest，但 {digest_path} 缺少 {as_of}", "重新執行 build_digest.py", digest_path)
            add(c)
            return
        indices_path = os.path.join(ROOT, "data", "indices.json")
        with open(indices_path, "rb") as f:
            indices_raw = f.read()
        indices_sha = hashlib.sha256(indices_raw).hexdigest()
        indices = json.loads(indices_raw.decode("utf-8"))
        provenance = digest.get("source_provenance")
        errors = []
        if digest.get("date") != as_of:
            errors.append(f"Digest date={digest.get('date')} != stocks as_of={as_of}")
        if not isinstance(provenance, dict):
            errors.append("缺少 source_provenance")
        else:
            if provenance.get("indices_sha256") != indices_sha:
                errors.append("indices.json SHA256 與 Digest provenance 不一致")
            if provenance.get("indices_meta_as_of") != (indices.get("meta") or {}).get("as_of"):
                errors.append("indices meta.as_of 與 Digest provenance 不一致")
        market = digest.get("market")
        market_ok = (
            isinstance(market, dict)
            and market.get("source") == "TWSE MI_INDEX"
            and market.get("finalized") is True
            and str(market.get("as_of") or "")[:10] == as_of
            and _num(market.get("close")) and market.get("close") > 0
            and _num(market.get("chg_pct"))
        )
        calendar = _opt_json("data/reference/trade-calendar.json") or {}
        tw_calendar = calendar.get("tw") or {}
        is_trading_day = as_of in set(tw_calendar.get("trading_days") or [])
        if is_trading_day and not market_ok:
            errors.append(f"{as_of} 為交易日，但 Digest market 缺少同日 TWSE finalized 收盤")
        if market is not None and not market_ok:
            errors.append("Digest market 存在，但來源／日期／定稿狀態／數值不合格")
        if isinstance(provenance, dict):
            expected = {
                "taiex_as_of": market.get("as_of") if isinstance(market, dict) else None,
                "taiex_source": market.get("source") if isinstance(market, dict) else None,
                "taiex_finalized": market.get("finalized") is True if isinstance(market, dict) else False,
            }
            for key, value in expected.items():
                if provenance.get(key) != value:
                    errors.append(f"source_provenance.{key} 與 Digest market 不一致")
        if errors:
            c.error("；".join(errors), "確認全球市場更新完成後重建 Digest；不得以 yfinance 或跨日舊值替代", digest_path)
        else:
            c.ok(f"Digest {as_of}；indices SHA256={indices_sha[:12]}…；"
                 + ("同日官方收盤 finalized" if is_trading_day else "非交易日／日曆未列交易日"))
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError) as e:
        c.error(f"Digest provenance 核驗失敗：{e}", "修復來源檔案後重新產生 Digest", "data/digest/")
    add(c)


# ===== Phase C-3：新月份檔優先讀取輔助（qa-gate 專用）=====
_TAIPEI = dt.timezone(dt.timedelta(hours=8))


def _load_json_file(rel_path: str) -> dict | None:
    """讀取 JSON 檔案，失敗回 None。"""
    full = os.path.join(ROOT, rel_path)
    try:
        with open(full, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _load_compact_month(rel_path: str, domain: str, category: str = "market"):
    """讀取精簡格式的月份檔；以 Shared Writer 的 Schema 驗證後展開，回傳 (逐列物件文件, 錯誤或 None)。"""
    raw = _load_json_file(rel_path)
    valid, error = v2_2_shared_writer._validate_schema(domain, category, raw)
    if not valid:
        return None, f"{domain} 月份檔不符 v2.2 Schema：{error}"
    return (market_months.expand_rows if category == "market" else market_months.expand_month)(raw), None


def _is_us_etf_yf(yf: str) -> bool:
    """判斷 yf 代號是否屬於美國 ETF（純英文字母，無交易所後綴）。
    
    美國 ETF 代號如 SPY, IVV, VOO, QQQ 等不帶交易所後綴。
    不得將「無後綴」直接視為 US，必須確認是純字母代號。
    """
    if not isinstance(yf, str) or not yf:
        return False
    # 排除有交易所後綴的國際 ETF
    _intl_suffixes = (".SS", ".SZ", ".HK", ".T", ".DE", ".L", ".PA", ".TW", ".TWO")
    if any(yf.endswith(s) for s in _intl_suffixes):
        return False
    # 必須是純英文字母代號
    return yf.isascii() and yf.isalpha()


# P1／P2 月檔：(領域, 類別（也是資料鍵）, 是否必備)。不必備者缺漏只警告：
# alternatives 缺漏時讀取端會改用 macro 舊格式或 indices.json；國際個股網站尚未使用。
_P1P2_FILES = (
    ("global-market", "indices", True),
    ("global-market", "macro", True),
    ("global-market", "alternatives", False),
    ("international-market", "indices", True),
    ("international-market", "etfs", True),
    ("international-market", "stocks", False),
)


def _p1p2_expected(config: dict) -> dict:
    """依 indices-config.json 列出每個月檔應有的代號。"""
    markets = config.get("markets") or []
    intl = [m for m in markets if m.get("market") not in ("TW", "US")]
    macro = config.get("macro") or []
    return {
        ("global-market", "indices"): {i["yf"] for m in markets for i in m.get("indices") or []},
        ("global-market", "macro"): {i["id"] for i in macro if i.get("group") != "alternatives"},
        ("global-market", "alternatives"): {i["id"] for i in macro if i.get("group") == "alternatives"},
        **{("international-market", k): {i["yf"] for m in intl for i in m.get(k) or []} for k in ("indices", "etfs", "stocks")},
    }


def _p1p2_points(doc: dict, data_key: str) -> list:
    """把展開後的月檔攤平為 (代號, 日期, 數值)；macro 類取 history。"""
    data = doc[data_key]
    if isinstance(data, dict):
        return [(k, p.get("as_of"), p.get("value")) for k, e in data.items() for p in e["history"]]
    return [(market_months.canonical_key(r), r.get("as_of"), r.get("close")) for r in data]


def _p1p2_doc_errors(doc, domain: str, category: str, data_key: str, month: str, today: str) -> list:
    """結構與型別已由 _load_compact_month() 依 Schema 驗證，這裡檢查內容。"""
    meta, data = doc["meta"], doc[data_key]
    is_object = market_months.is_entries(category)
    if not data:
        return [f"{data_key} 為空"]
    points = _p1p2_points(doc, data_key)
    errors = [f"meta.{k} 為 {meta.get(k)}，預期 {want}" for k, want in (
        ("data_domain", domain), ("data_category", category), ("month", month), ("record_count", len(points)))
        if meta.get(k) != want]
    keys = [(k, d) for k, d, _ in points]
    if len(keys) != len(set(keys)):
        errors.append("同一標的同一天出現重複資料")
    bad_date = sorted({f"{k} {d}" for k, d, _ in points if not str(d or "").startswith(month) or str(d) > today})
    if bad_date:
        errors.append(f"日期不屬於 {month} 或晚於今天：{bad_date[:5]}")
    bad_value = [f"{k} {d}" for k, d, v in points if (
        isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or (not is_object and v <= 0))]
    if bad_value:
        errors.append(f"數值無效：{bad_value[:5]}")
    if domain == "international-market":
        wrong = [market_months.canonical_key(r) for r in data if r.get("market") not in ("CN", "HK", "JP", "KR", "EU")]
        if wrong:
            errors.append(f"市場分類無效：{wrong[:5]}")
    return errors


def _latest_rolling_rows(category, label, now) -> tuple:
    """「每個月份檔都帶最近一段期間」的類別：讀本月檔，沒有就讀上個月，回傳 (資料列, errors, warns)。"""
    month = now.strftime("%Y-%m")
    for m in (month, market_months.previous_month(month)):
        rel = os.path.join("data", market_months.month_path("global-market", category, m))
        if os.path.isfile(os.path.join(ROOT, rel)):
            break
    else:
        return [], [], [f"沒有可用的{label}月檔"]
    raw = _load_json_file(rel)
    valid, error = v2_2_shared_writer._validate_schema("global-market", category, raw)
    if not valid:
        return [], [f"{label}月檔不符 v2.2 Schema：{error}"], []
    return market_months.expand_rows(raw, category)[category], [], []


def _sentiment_findings(now) -> tuple:
    """美股恐懼與貪婪（本站自算）：分數等於各項平均、日期遞增；過舊只警告。"""
    rows, errors, warns = _latest_rolling_rows("sentiment", "美股恐懼與貪婪", now)
    if not rows:
        return errors, warns
    for r in rows:
        parts = [r[name] for name in fetch_us_sentiment.COMPONENTS]
        if not all(0 <= v <= 100 for v in parts) or abs(sum(parts) / len(parts) - r["score"]) > 0.051 or r["vix"] <= 0:
            errors.append(f"美股恐懼與貪婪 {r['date']} 的分數與各項指標不符")
    days = [r["date"] for r in rows]
    if days != sorted(set(days)) or days[-1] > now.strftime("%Y-%m-%d"):
        errors.append(f"美股恐懼與貪婪的日期重複、順序錯誤或在未來：{days[-3:]}")
    if days[-1] < (now - dt.timedelta(days=7)).strftime("%Y-%m-%d"):
        warns.append(f"美股恐懼與貪婪停在 {days[-1]}")
    return errors, warns


def _economics_findings(now) -> tuple:
    """景氣對策信號月檔：分數與官方燈號一致、月份連續。每月才發布一次，過舊只警告。"""
    rows, errors, warns = _latest_rolling_rows("economics", "景氣對策信號", now)
    if not rows:
        return errors, warns
    month = now.strftime("%Y-%m")
    days = [r["date"] for r in rows]
    errors = [f"景氣對策信號 {r['date']} 的分數 {r['score']} 與燈號「{r['signal']}」不符"
              for r in rows if fetch_business_signal.signal_of(r["score"]) != r["signal"]]
    if any(market_months.previous_month(b[:7]) != a[:7] for a, b in zip(days, days[1:])) or days[-1][:7] >= month:
        errors.append(f"景氣對策信號月份不連續或晚於上個月：{days}")
    # 上個月的分數本月下旬才發布，因此最新一筆最多落後兩個月
    oldest = market_months.previous_month(market_months.previous_month(month))
    return errors, [f"景氣對策信號停在 {days[-1][:7]}"] if days[-1][:7] < oldest else []


def _futures_findings(now) -> tuple:
    """台指期、富台指月檔：Schema、日期與價格合理；超過 10 天沒有新資料只警告。"""
    errors, latest = [], {}
    pattern = market_months.month_path("global-market", "futures", "????-??")
    for path in sorted(glob.glob(os.path.join(ROOT, "data", pattern))):
        name, raw = os.path.basename(path), _load_json_file(os.path.relpath(path, ROOT))
        valid, error = v2_2_shared_writer._validate_schema("global-market", "futures", raw)
        if not valid:
            errors.append(f"{name} 不符 v2.2 Schema：{error}")
            continue
        rows = market_months.expand_rows(raw, "futures")["futures"]
        keys = [(r["symbol"], r["date"]) for r in rows]
        if len(keys) != len(set(keys)) or any(not r["date"].startswith(raw["meta"]["month"]) for r in rows):
            errors.append(f"{name} 有重複或不屬於該月份的資料")
        if any(r["symbol"] not in ("TX", "TWN") or r["close"] <= 0 or r["date"] > now.strftime("%Y-%m-%d") for r in rows):
            errors.append(f"{name} 有未知代號、非正數價格或未來日期")
        for symbol, day in keys:
            latest[symbol] = max(day, latest.get(symbol, ""))
    stale_before = (now - dt.timedelta(days=10)).strftime("%Y-%m-%d")
    warns = [f"{symbol} 期貨停在 {latest.get(symbol, '（沒有資料）')}"
             for symbol in ("TX", "TWN") if latest.get(symbol, "") < stale_before]
    return errors, warns


def _margin_findings(now) -> tuple:
    """上市融資融券合計月檔：Schema、日期與數值合理；超過 10 天沒有新資料只警告。"""
    errors, latest = [], ""
    pattern = market_months.month_path("global-market", "margin", "????-??")
    for path in sorted(glob.glob(os.path.join(ROOT, "data", pattern))):
        name, raw = os.path.basename(path), _load_json_file(os.path.relpath(path, ROOT))
        valid, error = v2_2_shared_writer._validate_schema("global-market", "margin", raw)
        if not valid:
            errors.append(f"{name} 不符 v2.2 Schema：{error}")
            continue
        rows = market_months.expand_rows(raw, "margin")["margin"]
        days = [r["date"] for r in rows]
        if len(days) != len(set(days)) or any(not d.startswith(raw["meta"]["month"]) for d in days):
            errors.append(f"{name} 有重複或不屬於該月份的資料")
        if any(r["symbol"] != "tw_margin_twse" or min(r["margin_amount"], r["margin_lots"], r["short_lots"]) <= 0
               or r["date"] > now.strftime("%Y-%m-%d") for r in rows):
            errors.append(f"{name} 有未知代號、非正數餘額或未來日期")
        latest = max([latest, *days])
    stale_before = (now - dt.timedelta(days=10)).strftime("%Y-%m-%d")
    return errors, [f"融資融券合計停在 {latest or '（沒有資料）'}"] if latest < stale_before else []


def _us_macro_findings(now) -> tuple:
    """FOMC 決議與 CPI：規則與抓取程式共用；已公布卻還沒更新、CPI 時程快用完時只警告。"""
    errors, warns, latest = [], [], {}
    for category, label, check in (("fomc", "FOMC 決議", fetch_us_macro.check_meetings),
                                   ("cpi", "美國 CPI", fetch_us_macro.check_cpi)):
        rows, found_errors, found_warns = _latest_rolling_rows(category, label, now)
        errors += found_errors
        warns += found_warns
        if not rows:
            continue
        latest[category] = rows[-1]["date"]
        try:
            check(rows)
        except ValueError as e:
            errors.append(str(e))
        if rows[-1]["date"] > now.strftime("%Y-%m-%d"):
            errors.append(f"{label}的日期在未來：{rows[-1]['date']}")
    calendar = _load_json_file(os.path.join("data", "reference", "us-macro-calendar.json"))
    if calendar is None:
        return errors, [*warns, "沒有可用的 FOMC 與 CPI 時程檔 us-macro-calendar.json"]
    try:
        # 公布後給一天緩衝，讓下一班更新有機會抓到
        due = {key: [i for i in calendar[key] if dt.datetime.fromisoformat(i["at"]) + dt.timedelta(days=1) <= now]
               for key in ("fomc", "cpi")}
        if "fomc" in latest and due["fomc"] and due["fomc"][-1]["end"] > latest["fomc"]:
            warns.append(f"FOMC 決議停在 {latest['fomc']}")
        if "cpi" in latest and due["cpi"] and due["cpi"][-1]["month"] > latest["cpi"][:7]:
            warns.append(f"美國 CPI 停在 {latest['cpi'][:7]}")
        if len(calendar["cpi"]) - len(due["cpi"]) < 2:
            warns.append("CPI 公布時程快用完，請依勞工統計局時程補登 data/reference/us-macro-calendar.json")
    except (KeyError, TypeError, ValueError) as e:
        errors.append(f"us-macro-calendar.json 格式錯誤：{e!r}")
    return errors, warns


def _p1p2_findings(now=None):
    """檢查 P1／P2 月檔，回傳 (errors, warns, notes)。

    這道閘門由所有資料 job 共用，但月檔只由 global-market job 產生，且各市場開市日不同（元旦當天只有加密貨幣）。
    因此月初與讀取端一樣合併上個月一起看，不要求本月檔已經齊全。
    """
    now = now or dt.datetime.now(_TAIPEI)
    today, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    stale_before = (now - dt.timedelta(days=10)).strftime("%Y-%m-%d")
    expected = _p1p2_expected(_load_json_file(os.path.join("data", "indices-config.json")) or {})
    errors, warns, notes = [], [], []
    for domain, category, required in _P1P2_FILES:
        data_key = category
        name = os.path.basename(market_months.month_path(domain, category, ""))[:-6]
        docs = []
        for m in market_months.months_to_read(month, now):
            rel = os.path.join("data", market_months.month_path(domain, category, m))
            if not os.path.isfile(os.path.join(ROOT, rel)):
                continue
            doc, invalid = _load_compact_month(rel, domain, category)
            found = [invalid] if invalid else _p1p2_doc_errors(doc, domain, category, data_key, m, today)
            errors += [f"{name}-{m}：{e}" for e in found]
            if not found:
                docs.append(doc)
        if not docs:
            (errors if required else warns).append(f"沒有可用的 {name} 月檔")
            continue
        latest = {}
        for doc in docs:
            for key, day, _ in _p1p2_points(doc, data_key):
                latest[key] = max(day, latest.get(key, ""))
        if not market_months.is_entries(category):
            skipped = market_months.skipped_previous([r for d in docs for r in d[data_key]])
            if skipped:
                warns.append(f"{name} 昨收不是前一交易日：{skipped[:5]}")
        want = expected[(domain, category)]
        known_failed = set(docs[0]["meta"].get("failed_indicators") or [])
        known_failed |= {u.get("yf") for u in docs[0].get("unavailable_indices") or []}
        lacking = want - set(latest) - known_failed
        if lacking:
            # 只缺少數標的時警告即可，不因單一來源問題擋下其他五個領域的更新
            (errors if required and len(lacking) * 2 > len(want) else warns).append(f"{name} 缺少 {sorted(lacking)}")
        stale = sorted(k for k, d in latest.items() if k in want and d < stale_before)
        if stale:
            warns.append(f"{name} 超過 10 天沒有新資料：{stale}")
        notes.append(f"{name} {len(want & set(latest))}/{len(want)} 檔、{sum(len(_p1p2_points(d, data_key)) for d in docs)} 筆")
    for findings in (_economics_findings, _sentiment_findings, _us_macro_findings, _futures_findings,
                     _margin_findings):
        found_errors, found_warns = findings(now)
        errors += found_errors
        warns += found_warns
    # 月份檔必須在類別子資料夾，放在外層的檔案沒有程式會讀
    misplaced = sorted(os.path.basename(p) for domain in {d for d, _ in v2_2_shared_writer.SCHEMA_REGISTRY}
                       for p in glob.glob(os.path.join(ROOT, "data", domain, "*-????-??.json")))
    if misplaced:
        errors.append(f"月份檔沒有放在類別子資料夾：{misplaced[:5]}")
    # indices.json 仍是所有讀取端的備援，不可刪除或清空
    if not (_load_json_file(os.path.join("data", "indices.json")) or {}).get("indices"):
        errors.append("備援檔 data/indices.json 不存在或沒有指數")
    return errors, warns, notes


def _sec_p1p2_monthly_files():
    """驗證 P1／P2 月檔（逐日累積）的結構、對帳、涵蓋與新鮮度。"""
    with checking("Data", "P1/P2 新月份檔存在與內容正確性", "data/") as c:
        errors, warns, notes = _p1p2_findings()
        if errors:
            c.error("；".join(errors), "檢查 fetch_data.py run_indices() 與 global-market job", "data/")
        elif warns:
            c.warn("；".join(warns))
        else:
            c.ok("；".join(notes))


_DOMAIN_LABEL = {"tw-etf": "台股 ETF", "tw-stock-twse": "台灣上市個股", "us-etf": "美股 ETF", "us-stock": "美股個股"}


def _month_errors(doc, domain: str, category: str, month: str) -> list:
    """行情／持股月檔的共通結構、代號歸屬、日期與唯一性，回傳錯誤清單。"""
    data_key, sym_key, date_key = (("holdings", "etf_symbol", "report_date") if category == "holdings"
                                   else ("market_data", "symbol", "date"))
    if not isinstance(doc, dict) or not isinstance(doc.get("meta"), dict):
        return [f"{category} 根節點或 meta 不是 object"]
    meta, rows = doc["meta"], doc.get(data_key)
    errors = [f"{category} meta.{k}={meta.get(k)}，預期 {v}" for k, v in
              (("data_domain", domain), ("data_category", category), ("month", month)) if meta.get(k) != v]
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        return errors + [f"{category} 沒有資料列或列不是物件"]
    count = meta.get("record_count")
    if type(count) is not int or count != len(rows):
        errors.append(f"{category} record_count={count}，實際 {len(rows)}")
    owns = {"tw-etf": market_months.is_tw_etf, "tw-stock-twse": market_months.is_tw_stock, "us-etf": _is_us_etf_yf}.get(
        domain, lambda s: isinstance(s, str) and bool(s.strip()) and not market_months.is_tw_yf(s))
    bad_symbol = sorted({str(r.get(sym_key)) for r in rows if not owns(r.get(sym_key))})
    if bad_symbol:
        errors.append(f"{category} 混入非{_DOMAIN_LABEL[domain]}代號：{bad_symbol[:10]}")
    # 交易日不會晚於台北今日與 meta.as_of；行情列必須屬於該月份檔
    limit = dt.datetime.now(_TAIPEI).date().isoformat()
    if domain == "us-stock":
        as_of = normalize_date(str(meta.get("as_of") or "")[:10])
        if as_of is None:
            errors.append(f"meta.as_of 缺失或格式錯誤：{meta.get('as_of')}")
        limit = min(limit, as_of or "")
    bad_date = {f"{r.get(sym_key)}({r.get(date_key) or '缺日期'})" for r in rows
                if not r.get(date_key) or normalize_date(r[date_key]) != r[date_key] or r[date_key] > limit
                or (category == "market" and r[date_key][:7] != month)}
    if bad_date:
        errors.append(f"{category} 日期無效：{sorted(bad_date)[:10]}")
    keys = [(r.get(sym_key), r.get("holding_symbol"), r.get(date_key)) for r in rows]
    if len(keys) != len(set(keys)):
        errors.append(f"{category} 有 {len(keys) - len(set(keys))} 列重複")
    return errors


def _us_etf_month_errors(doc, category: str, month: str) -> list:
    return _month_errors(doc, "us-etf", category, month)


def _tw_market_findings(domain: str, month: str):
    """台股 ETF、上市個股的基本資料與行情月檔（算法相同），回傳 (errors, warns, 摘要)。"""
    items = (_load_json_file(os.path.join("data", domain, f"{domain}-info.json")) or {}).get("items") or []
    errors, warns = [], []
    if not items or len({i.get("sym") for i in items}) != len(items):
        errors.append(f"{domain}-info.json 沒有資料或有重複代號")
    errors += _past_market_errors(domain, month)
    path = os.path.join(ROOT, "data", market_months.month_path(domain, "market", month))
    if not os.path.isfile(path):
        return errors, [f"{month} 行情月檔尚未產生（當月第一個交易日收盤後才會建立）"], ""
    doc, schema_error = _load_compact_month(path, domain)
    if found := [schema_error] if schema_error else _month_errors(doc, domain, "market", month):
        return errors + found, warns, ""
    rows = doc["market_data"]
    latest = max(r["date"] for r in rows)
    errors += _tw_market_errors(rows, latest)
    snapshots = [n for n in sorted(os.listdir(os.path.join(ROOT, "data", "history"))) if re.fullmatch(r"\d{8}\.json", n)]
    if snapshots and snapshots[-1][:8] > latest.replace("-", ""):
        warns.append(f"行情停在 {latest}，每日快照已到 {snapshots[-1][:8]}")
    traded = {r["symbol"] for r in rows}
    lacking = sorted(i["sym"] for i in items if i.get("sym") not in traded)
    if len(lacking) * 10 > len(items):
        warns.append(f"本月沒有行情：{len(lacking)} 檔，例 {lacking[:5]}")
    if domain == "tw-stock-twse":  # 官方估值通常當晚公布，隔天仍缺才提醒
        no_valuation = sorted({r["date"] for r in rows} - {r["date"] for r in rows if r.get("pb") is not None} - {latest})
        if no_valuation:
            warns.append(f"缺少官方本益比等估值：{no_valuation[:5]}")
    return errors, warns, f"基本資料 {len(items)} 檔；行情 {len(traded)} 檔、{len(rows)} 列，最新 {latest}"


def _report(c, errors: list, warns: list, note: str, script: str, folder: str):
    if errors:
        c.error("；".join(errors), f"檢查 {script} 的輸出", folder)
    elif warns:
        c.warn("；".join(warns))
    else:
        c.ok(note)


def _check_tw_etf(c, month: str):
    """P5 台股 ETF：基本資料、行情、持股、配息與分割，結果記入 c。"""
    import data_rules
    errors, warns, note = _tw_market_findings("tw-etf", month)
    errors += (_event_month_errors("tw-etf", "holdings", "report_date", "etf_symbol")
               + _event_month_errors("tw-etf", "corporate", "event_date"))
    funds = (_load_json_file(os.path.join(ROOT, "data", "etf-holdings.json")) or {}).get("holdings") or {}
    wrong = sorted(k for k, v in funds.items() if data_rules.clean_holding_items(v.get("items"), v.get("src")) != v.get("items"))
    if wrong:
        errors.append(f"etf-holdings.json 有期貨口數或重複期貨 {len(wrong)} 檔，例 {wrong[:5]}（重跑 sanitize_snapshot.py）")
    _report(c, errors, warns, note, "tw_etf_months.py", "data/tw-etf/")


def _check_tw_stock(c, month: str):
    """P6 台灣上市個股：基本資料、行情、財務與公司事件，結果記入 c。"""
    errors, warns, note = _tw_market_findings("tw-stock-twse", month)
    shape = (_event_month_errors("tw-stock-twse", "financial", "report_date")
             + _event_month_errors("tw-stock-twse", "corporate", "event_date")
             + _event_month_errors("tw-stock-twse", "shareholders", "date"))
    errors += shape
    if not shape:
        rows = {k: _all_rows("tw-stock-twse", k, key) for k, key in (("financial", "financials"), ("corporate", "events"))}
        errors += _tw_financial_errors(rows["financial"])
        found, missing = _tw_action_findings(rows["corporate"])
        errors += found
        if missing:
            warns.append(f"官方已有、公司行為登記表沒有的事件 {len(missing)} 筆（還原報酬率會不準），例 {missing[:5]}")
    _report(c, errors, warns, note, "tw_stock_months.py", "data/tw-stock-twse/")


def _all_rows(domain: str, category: str, key: str) -> list:
    """某類別所有月份檔的逐列資料；呼叫前須先通過 _event_month_errors。"""
    paths = sorted(glob.glob(os.path.join(ROOT, "data", market_months.month_path(domain, category, "????-??"))))
    return [r for p in paths for r in market_months.expand_rows(_load_json_file(p), key)[key]]


def _tw_financial_errors(rows: list) -> list:
    """上市個股財務：資產等於負債加權益，月營收不可大於累計營收過多（欄位錯位時會不成立）。"""
    bad = [f"{r['symbol']} {r['report_date']} 資產不等於負債加權益" for r in rows
           if None not in (r["total_assets"], r["total_liabilities"], r["equity"])
           and abs(r["total_assets"] - r["total_liabilities"] - r["equity"]) > 2]
    bad += [f"{r['symbol']} {r['report_date']} 一月的當月與累計營收不同" for r in rows
            if r["report_date"][5:7] == "01" and r["revenue_month"] != r["revenue_cum"]]
    return [f"財務數值不一致 {len(bad)} 筆：{bad[:5]}"] if bad else []


_TW_ACTION_TYPES = {"stock_dividend": "stock_dividend", "capital_reduction": "capital_reduction", "split": "split",
                    "reverse_split": "split"}


def _tw_action_findings(events: list):
    """公司事件與公司行為登記表（還原報酬率使用）互相核對：(比例不同, 登記表缺少的事件)。"""
    actions = (_load_json_file(os.path.join(ROOT, "data", "corporate-actions.json")) or {}).get("actions") or []
    registry = {(str(a["sym"]), a.get("resume_date"), _TW_ACTION_TYPES[a["type"]]): a.get("ratio") for a in actions
                if a.get("status") == "done" and a.get("type") in _TW_ACTION_TYPES}
    first = min((k[1] for k in registry if k[2] == "stock_dividend"), default="")
    errors, missing = [], []
    for e in events:
        if e["event_type"] not in ("stock_dividend", "capital_reduction", "split"):
            continue
        key = (e["symbol"], e["event_date"], e["event_type"])
        if key not in registry:
            missing += [" ".join(key)] if e["event_date"] >= first else []
        elif registry[key] and abs(registry[key] / e["value"] - 1) > 0.001:
            errors.append(f"{' '.join(key)} 官方比例 {e['value']}，登記表 {registry[key]}")
    return ([f"公司事件比例不一致：{errors[:5]}"] if errors else []), missing


def _ohlc_errors(rows: list) -> list:
    """開盤與收盤價必須在當天高低價之內，成交量不可為負；沒有開高低量的列不檢查。"""
    return [f"{r['symbol']} {r['date']} 開高低收或成交量不合理" for r in rows
            if (r.get("high") and r.get("low") and not all(r["low"] <= p <= r["high"] for p in (r["close"], r.get("open")) if p))
            or (r.get("volume") or 0) < 0]


def _past_market_errors(domain: str, current: str) -> list:
    """current 以外的行情月檔。月檔是歷史行情的正本，每次都檢查格式、日期、漲跌幅與高低價。"""
    pattern = os.path.join(ROOT, "data", market_months.month_path(domain, "market", "????-??"))
    jobs = [(domain, path) for path in sorted(glob.glob(pattern)) if os.path.basename(path)[-12:-5] != current]
    return [error for found in _map_processes(_past_month_errors, jobs) for error in found]


def _past_month_errors(job: tuple) -> list:
    """單一歷史行情月檔的檢查；job = (領域, 路徑)。"""
    domain, path = job
    month = os.path.basename(path)[-12:-5]
    doc, schema_error = _load_compact_month(path, domain)
    found = [schema_error] if schema_error else _month_errors(doc, domain, "market", month)
    if not found:
        rows = doc["market_data"]
        found = [f"{r['symbol']} {r['date']} 收盤無效或漲跌幅與昨收不符" for r in rows
                 if not _num(r["close"]) or r["close"] <= 0
                 or r["prev_close"] and abs((r["close"] / r["prev_close"] - 1) * 100 - (r["chg_pct"] or 0)) > 0.02]
        found += _ohlc_errors(rows)
    return [f"{month} 行情月檔：{found[:5]}"] if found else []


def _map_processes(func, jobs: list) -> list:
    """多核心時分行程執行，結果順序與 jobs 相同；任何一件丟出例外都照樣往外丟，不略過。

    單核心、工作很少、系統沒有 fork，或 func 無法以名稱傳給子行程時，改為逐一執行。
    """
    workers = min(4, os.cpu_count() or 1)
    module = sys.modules.get(func.__module__)
    if (workers < 2 or len(jobs) <= workers or "fork" not in multiprocessing.get_all_start_methods()
            or getattr(module, func.__name__, None) is not func):
        return [func(job) for job in jobs]
    with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("fork")) as pool:
        return list(pool.map(func, jobs, chunksize=4))


def _lacking_ohlcv(rows: list) -> list:
    """最新交易日以前仍沒有成交量的列（當晚沒抓到，隔天會補）；停止交易的少數代號不提醒。"""
    latest = max(r["date"] for r in rows)
    lacking = [f"{r['symbol']} {r['date']}" for r in rows if r["date"] < latest and r.get("volume") is None]
    return lacking if len(lacking) * 100 > len(rows) else []


def _tw_market_errors(rows: list, latest: str) -> list:
    """台股行情：價格與漲跌幅自洽，最新一天與每日快照一致。"""
    bad = []
    for r in rows:
        close, prev, chg = r["close"], r["prev_close"], r["chg_pct"]
        if not _num(close) or close <= 0:
            bad.append(f"{r['symbol']} {r['date']} close={close}")
        elif prev and abs((close / prev - 1) * 100 - (chg or 0)) > 0.02:
            bad.append(f"{r['symbol']} {r['date']} 漲跌幅 {chg}% 與昨收不符")
    bad += _ohlc_errors(rows)
    snapshot = _load_json_file(os.path.join(ROOT, "data", "history", f"{latest.replace('-', '')}.json")) or {}
    official = {s.get("stock_id"): s.get("close") for s in snapshot.get("stocks") or []}
    bad += [f"{r['symbol']} {latest} 收盤 {r['close']}，快照為 {official[r['symbol']]}" for r in rows
            if r["date"] == latest and r["symbol"] in official and official[r["symbol"]] != r["close"]]
    return [f"行情數值不一致：{bad[:10]}"] if bad else []


def _weekday_gap(source_date: str, today: dt.date) -> int:
    """source_date 之後、到台北昨日為止經過幾個工作日（美東交易日在台北隔日凌晨才收盤）。"""
    day, gap = dt.date.fromisoformat(source_date) + dt.timedelta(days=1), 0
    while day < today:
        gap, day = gap + (day.weekday() < 5), day + dt.timedelta(days=1)
    return gap


def _check_us_stock_month(c, month: str):
    """P4 美股個股行情月檔，結果記入 c。"""
    path = os.path.join(ROOT, "data", market_months.month_path("us-stock", "market", month))
    if not os.path.isfile(path):
        c.warn(f"{month} 月檔缺失（仍可由 us-stocks.json 讀取）")
        return
    doc, schema_error = _load_compact_month(path, "us-stock")
    errors = [schema_error] if schema_error else _month_errors(doc, "us-stock", "market", month)
    if not errors:
        rows = doc["market_data"]
        # 月檔保留已移出母體的個股歷史，母體只對照最新一天
        latest = max(r["date"] for r in rows)
        symbols = {r["symbol"] for r in rows if r["date"] == latest}
        bad_close = [r["symbol"] for r in rows if not _num(r.get("close")) or r["close"] <= 0]
        if bad_close:
            errors.append(f"close 數值無效：{bad_close[:10]}")
        elif bad_price := _ohlc_errors(rows):
            errors.append(f"行情數值不一致：{bad_price[:10]}")
        if no_volume := _lacking_ohlcv(rows):
            c.warn(f"{len(no_volume)} 列沒有開高低量，例 {no_volume[:5]}")
        # 母體讀不到時 fail-closed：對照檢查不得靜默略過
        for rel, key, label, wrong in (("us-etfs.json", "etfs", "混入 ETF 代號", symbols.intersection),
                                       ("us-stocks.json", "stocks", "代號不在母體", symbols.difference)):
            src = _load_json_file(os.path.join(ROOT, "data", "us", rel))
            bad = wrong({x.get("sym") for x in src.get(key) or []}) if src else None
            if bad is None:
                errors.append(f"無法讀取 {rel}，對照檢查無法完成")
            elif bad:
                errors.append(f"{label}（{rel}）：{sorted(bad)[:10]}")
        source, today = str(doc["meta"].get("source_date"))[:10], dt.datetime.now(_TAIPEI).date()
        if normalize_date(source) != source or source > today.isoformat():
            errors.append(f"來源日期缺失、格式錯誤或晚於今天：{doc['meta'].get('source_date')}")
        elif (gap := _weekday_gap(source, today)) > 3:
            errors.append(f"來源日期 {source} 落後 {gap} 個工作日，資料過舊")
        elif gap:
            c.warn(f"來源日期 {source} 落後 {gap} 個工作日（假日寬限）")
        # 估值無法回補，來源欄位改名或限流而大量缺值時要能發現（正常約 100%／94%／92% 有值）
        today_rows = [r for r in rows if r["date"] == source]
        lost = [k for k in ("market_cap_musd", "pe", "pb")
                if sum(r.get(k) is not None for r in today_rows) < 0.8 * len(today_rows)]
        if lost:
            c.warn(f"{source} 的估值大量缺值：{'、'.join(lost)}")
    if errors:
        c.error("；".join(errors), "以 fetch_us_stock_market.py 重新寫入", path)
    else:
        c.ok(f"{len(symbols)} 檔個股")


def _event_month_errors(domain: str, category: str, date_field: str, symbol_field: str = "symbol") -> list:
    """財務、持股、公司事件月檔：欄位型別依 Schema，另查歸屬月份、重複與其他市場的代號。"""
    errors, today = [], dt.datetime.now(_TAIPEI).date().isoformat()
    rule = v2_2_shared_writer.SCHEMA_REGISTRY[(domain, category)]
    etfs = {e.get("sym") for e in (_load_json_file(os.path.join(ROOT, "data", "us", "us-etfs.json")) or {}).get("etfs") or []}
    for path in sorted(glob.glob(os.path.join(ROOT, "data", market_months.month_path(domain, category, "????-??")))):
        name = os.path.basename(path)[:-5]
        raw = _load_json_file(path)
        valid, error = v2_2_shared_writer._validate_schema(domain, category, raw)
        if not valid:
            errors.append(f"{name} 不符 v2.2 Schema：{error}")
            continue
        rows = market_months.expand_rows(raw, rule["data_key"])[rule["data_key"]]
        if raw["meta"]["month"] != name[-7:] or raw["meta"].get("record_count") != len(rows):
            errors.append(f"{name} meta 的月份或筆數與內容不符")
        if len({tuple(r[k] for k in rule["key_fields"]) for r in rows}) != len(rows):
            errors.append(f"{name} 有重複列")
        bad = [f"{r[symbol_field]} {r[date_field]}" for r in rows if r[date_field][:7] != name[-7:] or r[date_field] > today]
        if bad:
            errors.append(f"{name} 日期不屬於該月或晚於今天：{bad[:5]}")
        symbols = {r[symbol_field] for r in rows}
        owns = {"us-etf": _is_us_etf_yf, "tw-etf": market_months.is_tw_etf, "tw-stock-twse": market_months.is_tw_stock}
        mixed = sorted(symbols & etfs if domain == "us-stock" else {s for s in symbols if not owns[domain](s)})
        if mixed:
            errors.append(f"{name} 混入{' ETF' if domain == 'us-stock' else f'非{_DOMAIN_LABEL[domain]}代號'}：{mixed[:5]}")
    return errors


def _check_us_stock(c, month: str):
    """P4 美股個股：財務與公司事件月檔、行情月檔，結果記入同一項檢查。"""
    errors = (_event_month_errors("us-stock", "financial", "filed")
              + _event_month_errors("us-stock", "corporate", "event_date")
              + _past_market_errors("us-stock", month))
    if errors:
        c.error("；".join(errors), "檢查 us_stock_filings.py／fetch_us_stock_corporate.py 的輸出", "data/us-stock/")
    else:
        _check_us_stock_month(c, month)


def _sec_tw_etf_us_stock_monthly_files():
    """P5 台股 ETF、P6 台灣上市個股、P4 美股個股月檔。"""
    for name, check in (("TW ETF 月份檔內容正確性", _check_tw_etf),
                        ("TW Stock 月份檔內容正確性", _check_tw_stock),
                        ("US Stock 月份檔內容正確性", _check_us_stock)):
        with checking("Data", name, "data/") as c:
            check(c, market_months.current_month())


def _us_etf_market_errors(rows: list, source: dict, stock_symbols: set) -> list:
    """US ETF 行情數值、與來源 us-etfs.json 對帳、與美股個股的隔離。"""
    errors = []
    leaked = sorted({r.get("symbol") for r in rows} & stock_symbols)
    if leaked:
        errors.append(f"market 混入美股個股：{leaked[:10]}")
    bad_value = []
    for r in rows:
        close, prev, chg = r.get("close"), r.get("prev_close"), r.get("chg_pct")
        if isinstance(close, bool) or not isinstance(close, (int, float)) or close <= 0:
            bad_value.append(f"{r.get('symbol')} close={close}")
        elif prev and chg is not None and abs((close / prev - 1) * 100 - chg) > 0.02:
            bad_value.append(f"{r.get('symbol')} 漲跌幅 {chg}% 與昨收不符")
    bad_value = bad_value or _ohlc_errors(rows)
    if bad_value:
        errors.append(f"market 數值無效：{bad_value[:10]}")
    by_key = {(r.get("symbol"), r.get("date")): r for r in rows}
    diff = []
    for e in source.get("etfs") or []:
        r = by_key.get((e.get("sym"), e.get("trade_date")))
        if r and e.get("price") is not None and (r.get("close"), r.get("chg_pct")) != (round(e["price"], 4), e.get("chg")):
            diff.append(e["sym"])
    if diff:
        errors.append(f"market 與 us-etfs.json 同日數值不一致：{diff[:10]}")
    return errors


def _us_etf_holdings_errors(rows: list) -> list:
    """每檔基金每個基準日的權重合計（來源允許只含股票部位，下限同 index-proxy 的最低門檻）。"""
    totals: dict = {}
    for r in rows:
        weight = r.get("weight_pct")
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            return [f"holdings 權重不是數字：{r.get('etf_symbol')}/{r.get('holding_symbol')}"]
        key = (r.get("etf_symbol"), r.get("report_date"))
        totals[key] = totals.get(key, 0) + weight
    bad = [f"{k[0]}({k[1]})={v:.1f}%" for k, v in totals.items() if not 60 <= v <= 101]
    return [f"holdings 權重合計異常：{bad}"] if bad else []


def _sec_us_etf_files():
    """P3 US ETF：行情／持股月檔與基本資料的結構、對帳、隔離與新鮮度。"""
    with checking("Data", "P3 US ETF 月份檔與基本資料", "data/us-etf/", fix="檢查 data/us-etf/ 檔案內容") as c:
        month = market_months.current_month()
        base = os.path.join(ROOT, "data", "us-etf")
        errors, warns, notes = [], [], []

        market_path = os.path.join(ROOT, "data", market_months.month_path("us-etf", "market", month))
        if os.path.isfile(market_path):
            doc, schema_error = _load_compact_month(market_path, "us-etf")
            found = [schema_error] if schema_error else _us_etf_month_errors(doc, "market", month)
            errors += found
            if not found:
                rows = doc["market_data"]
                source = _load_json_file(os.path.join(ROOT, "data", "us", "us-etfs.json")) or {}
                stocks = _load_json_file(os.path.join(ROOT, "data", "us", "us-stocks.json")) or {}
                errors += _us_etf_market_errors(rows, source, {s.get("sym") for s in stocks.get("stocks") or []})
                latest = max(r["date"] for r in rows)
                symbols = {r["symbol"] for r in rows}
                notes.append(f"行情 {len(symbols)} 檔、{len(rows)} 列，最新交易日 {latest}")
                if no_volume := _lacking_ohlcv(rows):
                    warns.append(f"{len(no_volume)} 列沒有開高低量，例 {no_volume[:5]}")
                lacking = {e.get("sym") for e in source.get("etfs") or []} - symbols
                if lacking:
                    warns.append(f"本月尚無行情：{sorted(lacking)[:10]}")
                if (dt.datetime.now(_TAIPEI).date() - dt.date.fromisoformat(latest)).days > 5:
                    warns.append(f"行情停在 {latest}，已超過 5 天")
        else:
            warns.append(f"{month} 行情月檔尚未產生（當月第一個美股交易日收盤後才會建立）")

        holdings_path = os.path.join(ROOT, "data", market_months.month_path("us-etf", "holdings", month))
        if os.path.isfile(holdings_path):
            doc = _load_json_file(holdings_path)
            found = _us_etf_month_errors(doc, "holdings", month)
            errors += found or _us_etf_holdings_errors(doc["holdings"])
            if not found:
                notes.append(f"持股 {len({r['etf_symbol'] for r in doc['holdings']})} 檔基金")
                if doc["meta"].get("pending_funds"):
                    warns.append(f"本月持股待補：{doc['meta']['pending_funds']}")
        else:
            warns.append(f"{month} 持股月檔尚未產生（每月 2 日起抓取）")

        errors += _past_market_errors("us-etf", month) + _event_month_errors("us-etf", "corporate", "event_date")
        info = _load_json_file(os.path.join(base, "us-etf-info.json"))
        items = info.get("items") if isinstance(info, dict) else None
        if not isinstance(items, list) or not items:
            errors.append("us-etf-info.json 缺失或沒有資料")
        elif len({i.get("sym") for i in items}) != len(items):
            errors.append("us-etf-info.json 有重複代號")

        if errors:
            c.error("；".join(errors), "檢查 fetch_us_etf_market.py／fetch_index_holdings.py 的輸出", "data/us-etf/")
        elif warns:
            c.warn("；".join(warns + notes), "確認 daily-update 的 us-etf job", "data/us-etf/")
        else:
            c.ok("；".join(notes))


def _sec_manifest():
    """Manifest 資料集統計規則（records fail-closed）＋與磁碟一致性。"""
    with checking("Data", "Manifest 資料集統計規則（records fail-closed）", "skills/qa-gate/qa_gate.py", fix="檢查 skills/data/schema_validator.py") as c:
        sv = _schema_validator()
        mpath = os.path.join(ROOT, "data", "manifest.json")
        if not os.path.exists(mpath):
            c.ok("manifest 尚未建立（遷移未開始）")
        else:
            m = _read_json(mpath)
            probs = sv.audit_manifest_stats_rules(m)
            # 必須實際驗證磁碟與 Manifest 一致（SHA256/size/records/symbols/日期範圍/未登錄）
            ck_errs = sv.check_manifest(manifest_path=mpath, root="data")
            n_entries = sum(len(files) for mk in m.get("markets", {}).values() for files in mk.values())
            if probs or ck_errs:
                c.error("; ".join((probs + ck_errs)[:3]),
                        "補 STATS_RULES 統計規則；records=null 不得標 valid；Manifest 與磁碟不一致時重算或重建 entry",
                        "data/manifest.json")
            else:
                c.ok(f"{n_entries} 個 entry 全符（資料集有規則；valid 者 records 已定義；SHA/size/records/dates 與磁碟一致、無未登錄）"
                     if n_entries else "空骨架（無 entry）")


def _sec_prices():
    """data/prices 年度檔：Schema 與正確性、K 線對帳、OHLC 邏輯。K 線退役後移除對帳段。"""
    res = None
    with checking("Data", "prices 年度檔品質（kline↔prices 一致＋schema＋OHLC 0 例外）", "data/prices/") as c:
        res = scan_prices(ROOT)
        tw_last, mismatch, n_kline = res["last"]["tw"], [], 0
        for p in glob.glob(os.path.join(ROOT, "data", "kline", "*.json")):
            rs = _read_json(p).get("rows") or []
            if rs:
                n_kline += 1
                sym = os.path.basename(p)[:-5]
                if tw_last.get(sym) != rs[-1][0]:
                    mismatch.append((sym, rs[-1][0], tw_last.get(sym)))
        for label, bad in (("結構錯誤", res["structural"]), ("Schema 不符", res["schema"]),
                           ("OHLC=0 且 volume>0（不得補 0/合成）", res["zero_vol"]),
                           ("K 線與 prices 最新日不一致", mismatch)):
            if bad:
                c.error(f"{label} {len(bad)} 筆 {bad[:3]}",
                        "跑 python skills/data/append_prices.py --market tw 補齊；查 daily-update 是否漏跑正式寫入", "data/prices/")
        c.ok(f"{n_kline} 檔 K 線與 prices 最新交易日一致；tw+us 年度檔 schema 全過；無 OHLC=0+volume>0 異常")
    with checking("Data", "年度 JSON OHLC 邏輯（prices/，≥1% 偏差 WARNING）", "data/prices/") as c:
        note = (f"共掃 {res['total']} 列；微小超界 {res['micro']} 筆 <1%、全 0 {res['allzero']} 列＝無成交、"
                f"單欄 0 {res['single_zero']} 列")
        if res["macro"]:
            c.warn(f"OHLC 邏輯違反 ≥1% 共 {len(res['macro'])} 筆（{note}）: {'; '.join(res['macro'][:8])}",
                   "逐筆以來源定稿檔對照；修復須人工授權（定稿對照＋記錄），不得自行補值", "data/prices/")
        c.ok(note)


def _sec_history_parallel():
    """並行期間：行情月份檔產生的個股檔與舊日線逐筆比對。網頁改讀個股檔、舊檔退役後移除。"""
    import price_history
    with checking("Data", "個股檔與舊日線逐筆一致（並行比對）", "data/", fix="月份檔與舊日線的寫入程式擇一修正，以官方數據為準") as c:
        notes, problems = [], []
        for domain in price_history.CURRENCY:
            same, *found = price_history.compare(domain, ROOT)
            notes.append(f"{_DOMAIN_LABEL[domain]} {same} 筆")
            problems += [f"{_DOMAIN_LABEL[domain]}{label} {len(bad)} 筆，例 {bad[:3]}" for label, bad in
                         zip(("月份檔缺少", "收盤價不同", "開高低不同"), found) if bad]
        if problems:
            c.warn("；".join(problems))
        else:
            c.ok("全部相同：" + "、".join(notes))


def _sec_abnormal_moves(rows, stocks_path):
    """異常漲跌：>10.5% 警示；>30% 阻擋，除非已量化的公司行為比率能解釋。

    台股一般股票 ±10%；權證／特別股／DR 等（security_type 非 stock/etf）不納入。
    只有「已量化（有 ratio）且 done/pending」的公司行為才可豁免；planned 無比率不得豁免。
    """
    with checking("Data", "異常漲跌檢查 (>10.5% 警示 / >30% 阻擋)", stocks_path) as c:
        warn_list, err_list, ca_list, planned_list = [], [], [], []
        excluded = 0
        for s in rows:
            chg = s.get("chg")
            if not _num(chg):
                continue
            if s.get("security_type") not in ("stock", "etf"):
                excluded += 1
                continue
            ca = s.get("corporate_action") or {}
            quantified = bool(ca.get("ratio")) and ca.get("status") in ("done", "pending")
            sym = s.get("sym")
            if abs(chg) > 30:
                if quantified and _ca_explains_move(ca, chg):
                    ca_list.append(f"{sym}={chg}%({ca.get('type')} {ca.get('ratio')})")
                else:
                    err_list.append(f"{sym}={chg}%（{_move_reason(ca, quantified)}）")
                continue
            if abs(chg) > 10.5:
                # 只有事件當日的行情能以公司行為解釋；過去事件不可讓該檔永久免檢
                if quantified and str(ca.get("resume_date") or "") == str(s.get("price_asof") or "-")[:10]:
                    ca_list.append(f"{sym}={chg}%({ca.get('type')} {ca.get('ratio')})")
                    continue
                (planned_list if ca else warn_list).append(f"{sym}={chg}%")

        if err_list:
            c.error(f"漲跌幅超過 30% {len(err_list)} 檔: {err_list[:10]}", "核對來源收盤與前收價", stocks_path)
        elif warn_list or planned_list:
            parts = []
            if warn_list:
                parts.append(f"漲跌幅超過 ±10.5% {len(warn_list)} 檔（可能為新上市或資料延遲，需人工確認）: {warn_list[:10]}")
            if planned_list:
                parts.append(f"有公司行為預告但**尚未量化**（planned、無 ratio）卻出現異常漲跌 {len(planned_list)} 檔，"
                             f"不可視為已解釋: {planned_list[:5]}")
            c.warn("；".join(parts) + f"；已略過權證/其他證券 {excluded} 檔", "人工確認", stocks_path)
        elif ca_list:
            c.warn(f"漲跌幅因**公司行為**（分割／減資）而超過 ±10.5% 的 {len(ca_list)} 檔，"
                   f"已排除不計為異常: {ca_list[:5]}；已略過權證/其他證券 {excluded} 檔",
                   "確認還原價與技術指標是否需調整", stocks_path)
        else:
            c.ok(f"一般股票與 ETF 漲跌幅皆在 ±10.5% 以內（略過權證/其他證券 {excluded} 檔）")


def _sec_python_deps():
    """依賴登記：腳本 import 的第三方套件必須列於 requirements.txt（#308/#313 教訓）。"""
    with checking("CI", "Python 第三方依賴全部登記於 requirements.txt", "requirements.txt") as c:
        req = os.path.join(ROOT, "requirements.txt")
        declared = set()
        if os.path.exists(req):
            for line in _read(req).splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    declared.add(_REQ_NAME_RE.split(line)[0].strip().lower())
        stdlib = set(getattr(sys, "stdlib_module_names", ()))
        scan_files = glob.glob(os.path.join(ROOT, "skills", "data", "*.py")) + glob.glob(os.path.join(SCRIPTS, "*.py"))
        # 站內模組：與待檢腳本同目錄內存在的檔名即視為站內
        repo_mods = {Path(p).stem for p in scan_files + glob.glob(os.path.join(ROOT, "skills", "qa-gate", "*.py"))}
        unregistered = []
        for py in scan_files:
            try:
                tree = ast.parse(_read(py))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    mods = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    mods = [node.module.split(".")[0]]
                else:
                    mods = []
                for m in mods:
                    if m in stdlib or m in repo_mods or m in declared or m == "qa_gate":
                        continue
                    unregistered.append(f"{m}（{os.path.relpath(py, ROOT)}）")
        if unregistered:
            c.error(f"未登記的第三方套件：{sorted(set(unregistered))}——加入 requirements.txt",
                    "runner 預裝會縮水，未登記＝CI 隨機爆 ModuleNotFoundError", "requirements.txt")
        else:
            c.ok(f"所有第三方 import 已登記（{len(declared)} 個套件）")


def _sec_meta_and_freshness(stocks_data, rows, stocks_path):
    """meta 統計與實際陣列一致；行情日期不得晚於今天；stale 資料須明示。"""
    with checking("Data", "meta 統計與實際陣列一致", stocks_path) as c:
        meta = stocks_data.get("meta", {}) if isinstance(stocks_data, dict) else {}
        problems = []
        if meta.get("count") != len(rows):
            problems.append(f"count meta={meta.get('count')} actual={len(rows)}")
        act_src = dict(Counter(_nullkey(s.get("source")) for s in rows))
        act_pa = dict(Counter(_nullkey(s.get("price_asof")) for s in rows))
        if meta.get("sources") != act_src:
            problems.append(f"sources meta={meta.get('sources')} actual={act_src}")
        if meta.get("price_asof_counts") != act_pa:
            problems.append(f"price_asof_counts meta={meta.get('price_asof_counts')} actual={act_pa}")
        if problems:
            c.error("; ".join(problems), "重新執行 integrate_official_company.py 重算 meta", stocks_path)
        else:
            c.ok(f"count={len(rows)}，來源與行情日期分布一致")

    # 上櫃（TPEx）常比上市（TWSE）早一個交易日更新，快照內可混有 as_of 之後的日期：WARNING；真正的未來日期才 ERROR
    with checking("Data", "行情日期合理（非未來日期）、stale 資料明示", stocks_path) as c:
        today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y-%m-%d")
        as_of = str((stocks_data.get("meta") or {}).get("as_of") or "")[:10]
        dates = [str(s.get("price_asof") or "")[:10] for s in rows]
        future = [s.get("sym") for s, d in zip(rows, dates) if d and d > today]
        newer = [s.get("sym") for s, d in zip(rows, dates) if as_of and d and d > as_of]
        stale = [s.get("sym") for s in rows if s.get("quality") == "stale"]
        if future:
            c.error(f"行情日期晚於今天 {len(future)} 檔: {future[:10]}", "檢查日期解析", stocks_path)
        elif newer or stale:
            c.warn(f"快照混合日期：晚於 as_of({as_of}) 的行情 {len(newer)} 檔（上櫃較早更新，屬已揭露狀態）；"
                   f"沿用前次資料 stale {len(stale)} 檔", "確認 TWSE 是否已更新、來源是否恢復", stocks_path)
        else:
            c.ok("行情日期皆不晚於快照日期，無 stale 資料")


def _sec_corporate_actions(rows, ca_path):
    """公司行為相關檢查（2026-11-15 起）。只做提醒與否決；還原價與套用由人工確認的 registry 決定。"""
    ca_doc = _read_json(ca_path) if os.path.exists(ca_path) else {}

    # 1) 登記檔 fail-closed：缺檔／解析失敗／逐筆 Schema，另加「已執行者必有 ratio 與 resume_date」
    with checking("Data", "公司行為登記完整與 Schema (CORPORATE_ACTION_SCHEMA)", ca_path) as c:
        if corporate_actions is None:
            raise RuntimeError(f"corporate_actions 模組載入失敗（{_CA_IMPORT_ERROR}）")
        state, msg, invalid = corporate_actions.schema_gate_from_file(ca_path)
        bad = [f"{d.get('sym')}({'; '.join(d['errors'][:2])})" for d in invalid or []]
        if state == "ok":
            bad = [f"{a.get('sym', '?')}({','.join(p)})" for a in ca_doc["actions"]
                   if (a.get("status") or "done") == "done" and (p := _ca_problems(a))]
        if state == "error" or bad:
            c.error(f"{msg}: {bad[:8]}", "修復 data/corporate-actions.json：已執行者必須有 source、type、ratio>0、resume_date", ca_path)
        else:
            c.ok(msg)

    # 2) DEAD_VALUE_RUN（WARNING）：最近 20 個快照中，同一檔連續三個交易日同價同量即疑似死值；官方證實有成交者除外
    hist = os.path.join(ROOT, "data", "history")
    with checking("Data", "歷史快照死值列 (DEAD_VALUE_RUN)", hist, on_fail="warn") as c:
        snaps, runs, dead = sorted(glob.glob(os.path.join(hist, "*.json")))[-20:], {}, set()
        traded = corporate_actions.load_confirmed_trades(ROOT)
        for sf in snaps:
            for r in _read_json(sf).get("stocks") or []:
                sym, bar = r.get("stock_id"), tuple(r.get(k) for k in ("open", "high", "low", "close", "volume"))
                prev, n = runs.get(sym, (None, 0))
                runs[sym] = (bar, n + 1 if bar == prev and bar[4] else 1)
                if runs[sym][1] >= 3 and (os.path.basename(sf)[:8], sym) not in traded:
                    dead.add(f"{sym}@{os.path.basename(sf)[:8]}")
        if dead:
            c.warn(f"最近 {len(snaps)} 個快照有疑似死值 {len(dead)} 筆：{sorted(dead)[:5]}",
                   "執行 skills/data/verify_no_close.py --suspects 向官方核對；再執行 repair_history.py：證實無成交者剔除，未核對者先移出", hist)
        c.ok(f"最近 {len(snaps)} 個快照無連續三日同價同量")

    # 3) DETECTED（WARNING）：自動偵測到的跳空候選尚未人工登錄
    c = Check("Data", "待確認公司行為候選 (CORPORATE_ACTION_DETECTED)")
    cand_path = os.path.join(ROOT, "data", "corporate-actions-candidates.json")
    try:
        cands = ((_read_json(cand_path) or {}).get("candidates") or []) if os.path.exists(cand_path) else []
        reg = {(str(a.get("sym")), a.get("resume_date")) for a in (ca_doc or {}).get("actions") or []}
        pending = [x for x in cands if (str(x.get("sym")), x.get("resume_date")) not in reg]
        if pending:
            top = [f"{x.get('sym')}≈{x.get('implied_ratio')}" for x in pending[:6]]
            c.warn(f"{len(pending)} 檔跳空候選尚未登錄為公司行為（不影響股價顯示，也未套用還原價）: {top}",
                   "核對官方公告後登錄到 data/corporate-actions.json，或確認是正常波動後忽略", cand_path)
        else:
            c.ok("無待確認的公司行為候選")
    except Exception as e:
        c.warn(f"檢查失敗: {e}", "人工確認候選檔", "")
    add(c)

    # 4) UPCOMING（WARNING）：官方預告有事件但尚未登錄 registry（預告無比率，只提醒）
    c = Check("Data", "官方公司行為預告 (CORPORATE_ACTION_UPCOMING)")
    sched_path = os.path.join(ROOT, "data", "corporate-actions-schedule.json")
    try:
        evs = ((_read_json(sched_path) or {}).get("events") or []) if os.path.exists(sched_path) else []
        reg = (ca_doc or {}).get("actions") or []
        upcoming = [e for e in evs if e.get("when") == "upcoming"]
        missing = [e for e in upcoming if not corporate_actions.notice_registered(
            reg, e.get("sym"), e.get("day_trade_suspend_from"))]
        if missing:
            c.warn(f"官方預告 {len(missing)} 筆公司行為尚未登錄 registry: "
                   + ", ".join(f"{e.get('sym')}({e.get('reason')})" for e in missing[:6]),
                   "執行 skills/data/fetch_split_schedule.py --register（以 status=planned 登錄，不含比率）", sched_path)
        elif upcoming:
            c.ok(f"官方預告 {len(upcoming)} 筆事件皆已登錄（未量化者為 planned，不套用還原價）")
        else:
            c.ok("目前無官方公司行為預告")
    except Exception as e:
        c.warn(f"檢查失敗: {e}", "人工確認排程檔", "")
    add(c)

    # 5) PARITY（ERROR）：registry ↔ stocks.json 內嵌 corporate_action 欄位一致（SSOT 為 registry）
    with checking("Data", "公司行為 registry ↔ 快照 parity (CORPORATE_ACTION_PARITY)", fix="人工核對 corporate-actions.json", on_fail="warn") as c:
        diffs = corporate_actions.parity_diffs(ca_doc, rows)
        if diffs:
            parts = []
            for d in diffs[:6]:
                f0 = d["fields"][0]
                parts.append(f"{d['sym']}[{','.join(d['fields'])}]: registry={d['registry'].get(f0)!r} vs 快照={d['snapshot'].get(f0)!r}")
            more = f" 等 {len(diffs)} 筆" if len(diffs) > 6 else ""
            c.error(f"registry 與快照不一致（快照落後 registry，SSOT 以 registry 為準）: {', '.join(parts)}{more}",
                    "重跑 skills/data/sanitize_snapshot.py（daily-update 會自動套用）；確認 registry 為較新官方資料", ca_path)
        else:
            c.ok(f"registry {len(ca_doc.get('actions', []))} 筆與快照內嵌欄位一致")

    # 6) COLLAPSE（WARNING）：預定復牌日已過且行情已恢復的 pending 事件應收斂為 done（只提醒，不自改）
    with checking("Data", "公司行為復牌收斂 (CORPORATE_ACTION_COLLAPSE)", fix="人工核對 corporate-actions.json", on_fail="warn") as c:
        proposals = corporate_actions.collapse_resumed(ca_doc, rows)
        if proposals:
            parts = [f"{p['sym']}（{p['evidence']}）" for p in proposals[:5]]
            c.warn(f"{len(proposals)} 筆 pending 事件復牌事實已明確、應收斂為 done: {'；'.join(parts)}"
                   + (f" 等 {len(proposals)} 筆" if len(proposals) > 5 else ""),
                   "人工確認後將 status 改 done（補 evidence 收斂證據）；不得單純依日期自動完成", ca_path)
        else:
            c.ok("無待收斂的 pending 公司行為事件")


def _validate_json_schema(doc, schema_path):
    """通用資料集 Schema 驗證；Schema/驗證器載入或執行異常一律 fail-closed。"""
    try:
        import schema_validator as _sv
        schema = _read_json(schema_path)
    except Exception as e:  # noqa: BLE001 — 載入失敗必須明示，不得吞掉
        return [f"Schema 載入失敗（fail-closed）: {e}"]
    try:
        return list(_sv.validate(doc, schema))
    except Exception as e:  # noqa: BLE001 — 驗證器異常同樣 fail-closed
        return [f"Schema 驗證異常（fail-closed）: {e}"]


def _validate_stocks_schema(stocks_data, schema_path):
    """Phase 2 相容入口：stocks.json 型別契約沿用通用 fail-closed 驗證。"""
    return _validate_json_schema(stocks_data, schema_path)


def _sec_json_schema(stocks_path, ind_path, rows):
    """三、JSON Schema：stocks 必要欄位＋型別契約（master.schema）、industry 非空。"""
    required = {"sym", "name", "price", "open", "high", "low", "volume"}
    with checking("JSON", "stocks.json Schema", stocks_path) as c:
        missing = [s.get("sym", "?") for s in rows if not all(k in s for k in required)]
        schema_errs = _validate_stocks_schema(
            _read_json(stocks_path),
            os.path.join(ROOT, "data", "schema", "master.schema.json"))
        problems = []
        if missing:
            problems.append(f"缺漏欄位: {missing[:10]}")
        if schema_errs:
            problems.append(f"型別契約違反 {len(schema_errs)} 項: "
                            + "; ".join(schema_errs[:10]))
        if problems:
            c.error("; ".join(problems),
                    "修正資料型別/欄位（不得放寬契約或補造資料）", stocks_path)
        else:
            c.ok(f"schema 完整 ({len(rows)} 檔，型別契約 0 違反)")

    with checking("JSON", "industry.json Schema", ind_path) as c:
        ind = _read_json(ind_path)
        if "industry" in ind and len(ind["industry"]) > 0:
            c.ok(f"{len(ind['industry'])} 個產業")
        else:
            c.error("產業資料為空", "檢查匯出邏輯", ind_path)

    # Phase 3：兩份具明確正式資料對象的台灣 ETF 契約；缺檔/壞 Schema 一律 ERROR。
    for filename, schema_name in (
        ("etf-meta.json", "etf-meta.schema.json"),
        ("tw-etf-fees.json", "tw-etf-fees.schema.json"),
    ):
        dataset_path = os.path.join(ROOT, "data", filename)
        schema_path = os.path.join(ROOT, "data", "schema", schema_name)
        c = Check("JSON", f"{filename} Schema")
        try:
            doc = _read_json(dataset_path)
            errs = _validate_json_schema(doc, schema_path)
            if errs:
                c.error(
                    f"契約違反 {len(errs)} 項: " + "; ".join(errs[:10]),
                    "修正資料結構/型別（不得放寬契約或補造資料）",
                    dataset_path,
                )
            else:
                count = len(doc.get("etfs", [])) if filename == "etf-meta.json" else len(doc.get("funds", {}))
                c.ok(f"{count} 筆資料，Schema 0 違反")
        except Exception as e:
            c.error(f"讀取失敗: {e}", "", dataset_path)
        add(c)

    # Phase 3B：US SEC EDGAR 財報資料契約；正式資料或 Schema 缺失／異常一律 ERROR。
    _sec_us_edgar_schema()

    # Phase 3C：US-stocks 個股行情資料契約；正式資料或 Schema 缺失／異常一律 ERROR。
    _sec_us_stocks_schema()


_PIOTROSKI_DETAIL_KEYS = (
    "ROA>0", "CFO>0", "ΔROA>0", "CFO>NI", "Δ槓桿降",
    "Δ流動比升", "Δ毛利率升", "Δ週轉升", "股數未增",
)


def _read_us_edgar_json(path):
    """嚴格讀取 US EDGAR JSON：拒絕非標準常數與溢位浮點數。"""
    def reject_constant(token):
        raise ValueError(f"US EDGAR JSON 含非標準數值常數: {token}")

    def finite_float(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError(f"US EDGAR JSON 含非有限數值: {token}")
        return value

    with open(path, encoding="utf-8") as fh:
        return json.load(fh, parse_constant=reject_constant, parse_float=finite_float)


def _us_edgar_semantic_errors(doc):
    """檢查 Piotroski F、九項明細與覆蓋率的跨欄位一致性。"""
    errors = []
    stocks = doc.get("stocks", []) if isinstance(doc, dict) else []
    for stock in stocks:
        sym = stock.get("sym", "?")
        scores = stock.get("scores") or {}
        names = ("piotroski_f", "piotroski_detail", "piotroski_covered")
        present = [name in scores for name in names]
        if not any(present):
            continue  # 合法缺值：沒有足夠年度事實時不計分
        if not all(present):
            missing = [name for name, exists in zip(names, present) if not exists]
            errors.append(f"{sym}: Piotroski 欄位不完整，缺少 {missing}")
            continue

        detail = scores["piotroski_detail"]
        if not isinstance(detail, dict):
            continue  # 型別錯誤由 Schema 回報
        actual_keys = set(detail)
        expected_keys = set(_PIOTROSKI_DETAIL_KEYS)
        if actual_keys != expected_keys:
            errors.append(
                f"{sym}: Piotroski detail 欄位不符，缺少 {sorted(expected_keys - actual_keys)}，"
                f"多出 {sorted(actual_keys - expected_keys)}"
            )
            continue

        invalid = [key for key, value in detail.items()
                   if value is not None and (type(value) is not int or value not in (0, 1))]
        if invalid:
            errors.append(f"{sym}: Piotroski detail 僅允許 0、1、null，異常欄位 {invalid}")
            continue

        covered_count = sum(value is not None for value in detail.values())
        score_sum = sum(value for value in detail.values() if value is not None)
        covered = scores["piotroski_covered"]
        match = re.fullmatch(r"([0-9]+)/9", covered) if isinstance(covered, str) else None
        if not match:
            errors.append(f"{sym}: piotroski_covered 必須使用 n/9 格式，實際 {covered!r}")
        elif int(match.group(1)) != covered_count:
            errors.append(
                f"{sym}: piotroski_covered={covered}，但 detail 有效項目為 {covered_count}/9"
            )
        if type(scores["piotroski_f"]) is int and scores["piotroski_f"] != score_sum:
            errors.append(
                f"{sym}: piotroski_f={scores['piotroski_f']}，但 detail 加總為 {score_sum}"
            )
    return errors


def _sec_us_edgar_schema(dataset_path=None, schema_path=None):
    """US EDGAR 正式資料 Schema；可注入測試路徑，但正式掃描固定使用 data/us。"""
    dataset_path = dataset_path or os.path.join(ROOT, "data", "us-stock", "us-stock-financial-annual.json")
    schema_path = schema_path or os.path.join(ROOT, "data", "schema", "us-edgar.schema.json")
    with checking("JSON", "us-edgar.json Schema", dataset_path, fix="確認正式資料檔存在且為有效 JSON") as c:
        doc = _read_us_edgar_json(dataset_path)
        errs = _validate_json_schema(doc, schema_path)
        if not errs:
            errs.extend(_us_edgar_semantic_errors(doc))
        if errs:
            c.error(
                f"契約違反 {len(errs)} 項: " + "; ".join(errs[:10]),
                "修正 US EDGAR 資料結構/型別；不得放寬契約或補造財報值",
                dataset_path,
            )
        else:
            count = len(doc.get("stocks", [])) if isinstance(doc, dict) else 0
            c.ok(f"{count} 檔資料，Schema 0 違反")



def _us_stocks_semantic_errors(doc):
    """US-stocks 跨欄位契約：meta.count 必須對齊 stocks，symbol 不得重複。"""
    errors = []
    meta = doc.get("meta") if isinstance(doc, dict) else None
    rows = doc.get("stocks") if isinstance(doc, dict) else None
    if isinstance(meta, dict) and isinstance(rows, list):
        if type(meta.get("count")) is int and meta["count"] != len(rows):
            errors.append(
                f"meta.count={meta['count']}，但 stocks 實際筆數為 {len(rows)}"
            )
    symbols = [
        row.get("sym") for row in rows or []
        if isinstance(row, dict) and isinstance(row.get("sym"), str)
    ]
    duplicates = sorted(sym for sym, count in Counter(symbols).items() if count > 1)
    if duplicates:
        errors.append(f"symbol 重複 {len(duplicates)} 個: {duplicates[:10]}")
    return errors


def _sec_us_stocks_schema(dataset_path=None, schema_path=None):
    """US-stocks 個股資料 Schema；可注入測試路徑，正式掃描固定使用 data/us。"""
    dataset_path = dataset_path or os.path.join(ROOT, "data", "us", "us-stocks.json")
    schema_path = schema_path or os.path.join(ROOT, "data", "schema", "us-stocks.schema.json")
    with checking("JSON", "us-stocks.json Schema", dataset_path, fix="確認正式資料檔與 Schema 存在且可讀") as c:
        doc = _read_json(dataset_path)
        errs = _validate_json_schema(doc, schema_path)
        if not errs:
            errs.extend(_us_stocks_semantic_errors(doc))
        if errs:
            c.error(
                f"契約違反 {len(errs)} 項: " + "; ".join(errs[:10]),
                "修正 US-stocks 資料結構/型別；保留合法缺值，不得補造財務數值",
                dataset_path,
            )
        else:
            count = len(doc.get("stocks", [])) if isinstance(doc, dict) else 0
            c.ok(f"{count} 檔資料，Schema 與 symbol/count 語意檢查 0 違反")

def _load_sources():
    """一次讀取所有 HTML／CSS／JS 原文（後續各檢查共用，不重複 IO）。"""
    html = {p: _read(p) for p in glob.glob(os.path.join(ROOT, "*.html"))}
    css_dir = os.path.join(ROOT, "assets", "css")
    css_raw = {p: _read(p) for p in sorted(glob.glob(os.path.join(css_dir, "*.css")))}
    css_nc = {p: _COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), t) for p, t in css_raw.items()}
    js = {p: _read(p) for p in sorted(glob.glob(os.path.join(ROOT, "assets", "js", "*.js")))}
    return {"html": html, "css_raw": css_raw, "css_nc": css_nc, "js": js}


def _sec_html(html):
    """四、HTML 結構健康（StructureChecker：未閉合標籤、重複 id、未替換樣板、漏載 MKLAB script）。"""
    if _Health is None:
        add(Check("HTML", "載入 check_html_health.py").error(
            f"import 失敗: {_HEALTH_IMPORT_ERROR}", "確認 skills/qa-gate/check_html_health.py 存在且語法正確", ""))
        return
    fails = 0
    for hf, text in html.items():
        h = _Health()
        try:
            h.feed(text)
        except Exception as e:
            add(Check("HTML", f"解析: {os.path.basename(hf)}").error(f"解析異常: {e}", "修復 HTML", hf))
            fails += 1
            continue
        msgs = h.report(hf, text)
        if msgs:
            fails += 1
            add(Check("HTML", f"結構: {os.path.basename(hf)}").error(
                "; ".join(msgs), "修復 HTML 結構（詳見說明；含未關閉/多餘閉合標籤、重複 id、未替換樣板、漏載 MKLAB script）", hf))
    if fails == 0:
        add(Check("HTML", "結構健康檢查").ok(f"全部 {len(html)} 個 HTML 通過"))


def _split_selector_list(sel):
    """依頂層逗號切分選擇器清單（括弧/方括弧/引號內的逗號不切，如 :not(a,b)、[data-x="1,2"]）。"""
    parts, buf, depth, quote = [], "", 0, None
    i = 0
    while i < len(sel):
        ch = sel[i]
        if quote:
            buf += ch
            if ch == "\\" and i + 1 < len(sel):
                buf += sel[i + 1]
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            buf += ch
        elif ch in "([":
            depth += 1
            buf += ch
        elif ch in ")]":
            depth -= 1
            buf += ch
        elif ch == "," and depth == 0:
            parts.append(buf)
            buf = ""
        else:
            buf += ch
        i += 1
    parts.append(buf)
    return [p.strip() for p in parts if p.strip()]


def _top_level_selectors(src):
    """抓出頂層（depth==0，不在任何區塊內）的選擇器名稱。

    字串內的大括號不計深度（content:"{" 不擾亂後續判定）；@charset/@import 等
    以 ; 結尾的頂層敘述清緩衝，避免吞掉下一選擇器；@media/@supports/@layer/
    @container/@keyframes 區塊內的選擇器因 depth>0 自動排除（不需 media 旗標）。
    """
    depth, out, buf, quote = 0, [], "", None
    i = 0
    while i < len(src):
        ch = src[i]
        if quote:
            buf += ch
            if ch == "\\" and i + 1 < len(src):
                buf += src[i + 1]
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'":
            quote = ch
            buf += ch
        elif ch == "{":
            if depth == 0:
                sel = buf.strip()
                if sel and not sel.startswith("@"):
                    out.extend(_split_selector_list(sel))
            buf = ""
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
            buf = ""
        elif ch == ";" and depth == 0:
            buf = ""
        else:
            buf += ch
        i += 1
    return out


def _mask_css(text):
    """遮罩字串內容與 url(...) 內文（換空白、保留長度與換行，供行號對映）。

    避免 `content:"foo=bar;"`、`url(data:...;charset=...)` 等合法內容被
    `=`-誤用與自訂屬性掃描誤判；引號內的 var(--x)、--x: 定義亦不計。
    """
    out = list(text)
    quote = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and i + 1 < len(text):
                for k in (i, i + 1):
                    if out[k] != "\n":
                        out[k] = " "
                i += 2
                continue
            if ch == quote:
                quote = None
            elif ch != "\n":
                out[i] = " "
        elif ch in "\"'":
            quote = ch
        elif text[i:i + 4].lower() == "url(":
            j = text.find(")", i + 4)
            if j == -1:
                j = len(text) - 1
            for k in range(i + 4, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
        i += 1
    return "".join(out)


def _css_eq_hits(text):
    """疑似以 = 誤用取代 : 的宣告（排除 type／data-theme 屬性選擇器）；字串與 url() 內容先遮罩。"""
    return [f"{m.group(1)}={m.group(2)}" for m in _CSS_EQ_RE.finditer(_mask_css(text))
            if m.group(1) not in ("type", "data-theme")]


def _sec_css(src):
    """五、CSS：主題令牌、禁止行內硬寫、`=` 誤用 `:`、未定義自訂屬性、跨檔重複選擇器。"""
    theme = os.path.join(ROOT, "assets", "css", "mklab-theme.css")
    html, css_raw, css_nc, js = src["html"], src["css_raw"], src["css_nc"], src["js"]

    c = Check("CSS", "統一 Theme 變數 (var(--bg) 等)")
    if theme in css_raw:
        tokens = ("--bg", "--fg", "--muted", "--primary", "--card", "--border")
        missing = [t for t in tokens if t not in css_raw[theme]]
        if missing:
            c.error(f"Theme CSS 缺少設計令牌: {missing}", "在 assets/css/mklab-theme.css :root 補齊", theme)
        else:
            c.ok("Theme CSS 關鍵設計令牌完整")
    else:
        c.error("找不到 assets/css/mklab-theme.css", "確認 CSS 檔案存在", theme)
    add(c)

    c = Check("CSS", "禁止硬寫核心樣式 (違反 Design Token)")
    inline_hard = [os.path.basename(hf) for hf, text in html.items()
                   if "/pages/" not in hf and "<html" in text.lower() and _INLINE_HARD_RE.search(text)]
    if inline_hard:
        c.warn(f"行內硬寫樣式: {inline_hard}",
               '改用 CSS class / Design Token；動態顏色請用 CSS 自訂屬性 (--xxx) 帶入，不要直接寫 style="background:..."',
               ", ".join(inline_hard))
    else:
        c.ok("無行內硬寫核心樣式")
    add(c)

    c = Check("CSS", "屬性誤用 = 取代 :（語法錯誤）")
    eq_bugs = [f"{os.path.basename(p)}: `{hit}`" for p, text in css_nc.items() for hit in _css_eq_hits(text)]
    if eq_bugs:
        c.error(f"疑似 = 誤用取代 :（{len(eq_bugs)} 處）: {eq_bugs[:10]}", "改成 `屬性: 值;`", "; ".join(eq_bugs[:5]))
    else:
        c.ok("無 = 誤用")
    add(c)

    c = Check("CSS", "自訂屬性 (--xxx) 有使用但未定義")
    defined, used = set(), {}
    for p, text in css_nc.items():
        masked = _mask_css(text)  # 字串內的 --x:/var(--x) 不是定義或使用，避免誤判
        defined.update(_VAR_DEF_RE.findall(masked))
        for m in _VAR_USE_RE.finditer(masked):
            used.setdefault(m.group(1), []).append(os.path.basename(p))
    for p, text in html.items():  # HTML 行內 style 也可定義／使用（如熱力圖 --cell-bg）
        defined.update(_INLINE_VAR_DEF_RE.findall(text))
        for m in _VAR_USE_RE.finditer(text):
            used.setdefault(m.group(1), []).append(os.path.basename(p))
    for text in js.values():  # 共用 JS 產生的樣板亦會帶入自訂屬性
        defined.update(_JS_VAR_DEF_RE.findall(text))
        defined.update(_JS_SETPROP_RE.findall(text))
    undefined = {k: v for k, v in used.items() if k not in defined}
    if undefined:
        detail = "; ".join(f"{k} (用於 {', '.join(sorted(set(v)))})" for k, v in undefined.items())
        c.error(f"未定義的自訂屬性: {detail}", "在 assets/css/mklab-theme.css :root 或對應 HTML 補上定義", "")
    else:
        c.ok(f"{len(used)} 個自訂屬性皆有定義")
    add(c)

    # 同一選擇器在多個 CSS 檔的非 @media 層級重複定義（真實事故：.drawer 兩份規則互相打架）
    c = Check("CSS", "跨檔案重複的選擇器（非 @media 層級）")
    sel_files = {}
    for p, text in css_nc.items():
        for sel in _top_level_selectors(text):
            if sel and not sel.startswith("/*") and not sel.startswith("--"):
                sel_files.setdefault(sel, set()).add(os.path.basename(p))
    dups = {s: f for s, f in sel_files.items() if len(f) > 1}
    if dups:
        detail = "; ".join(f"`{s}` 出現在 {sorted(f)}" for s, f in list(dups.items())[:8])
        c.warn(f"{len(dups)} 個選擇器跨檔重複: {detail}", "確認是否為刻意 override，若非刻意請合併到單一檔案，避免後續互相打架", "")
    else:
        c.ok("無跨檔案的頂層選擇器重複")
    add(c)


def _datatable_col_refs(text):
    """DataTable 欄位引用集合：字面 cols:[...] + 動態定義（COL_GROUPS pair 首元素、
    COL_DEFAULT/baseCols/VAL_COLS 平陣列、cols 行內的 .concat([...])）。
    screener 以 visibleCols()/COL_GROUPS 動態組裝 cols，舊掃描完全漏檢，補此路徑。"""
    refs = set()
    for cm in _COLS_RE.finditer(text):
        refs.update(_COL_NAME_RE.findall(cm.group(1)))
    for fm in _COLDEF_FLAT_RE.finditer(text):
        refs.update(_COL_NAME_RE.findall(fm.group(1)))
    for gm in _COLDEF_GROUPS_RE.finditer(text):
        refs.update(_COLGROUP_PAIR_RE.findall(gm.group(1)))
    for line in text.splitlines():
        if "cols" in line.lower():
            for cm in _CONCAT_COLS_RE.finditer(line):
                refs.update(_COL_NAME_RE.findall(cm.group(1)))
    return refs


def _sec_js_datatable(html, js=None):
    """六、MKLAB.DataTable 的 cols 必須都存在於 mklab-core.js 的 COLUMNS（否則建構子 throw、表格靜默消失）。"""
    core = os.path.join(ROOT, "assets", "js", "mklab-core.js")
    c = Check("JS", "DataTable cols 是否都在 COLUMNS 定義內")
    if not os.path.exists(core):
        c.error("找不到 assets/js/mklab-core.js", "確認檔案存在", core)
        add(c)
        return
    m = _COLUMNS_RE.search(_read(core))
    columns_keys = set(_COLUMN_KEY_RE.findall(m.group(1))) if m else set()
    unknown = []
    for hf, text in html.items():
        for col in sorted(_datatable_col_refs(text)):
            if columns_keys and col not in columns_keys:
                unknown.append(f"{os.path.basename(hf)}: '{col}'")
    for jf, text in (js or {}).items():
        for col in sorted(_datatable_col_refs(text)):
            if columns_keys and col not in columns_keys:
                unknown.append(f"{os.path.basename(jf)}: '{col}'")
    if not columns_keys:
        # fail-closed：解析不到 COLUMNS 等於必要檢查無法執行，不得以 WARNING 放行
        c.error("解析不到 mklab-core.js 的 COLUMNS 定義，無法完成 DataTable 欄位交叉比對",
                "確認 COLUMNS 物件格式未變；格式變更時同步更新 _COLUMNS_RE", core)
    elif unknown:
        c.error(f"cols 用了 COLUMNS 沒有的欄位: {unknown[:10]}", "在 mklab-core.js 的 COLUMNS 補上該欄位，或修正 cols 拼字", "; ".join(unknown[:5]))
    else:
        c.ok("所有 cols 欄位都在 COLUMNS 定義內")
    add(c)


def _sec_pagers(html):
    """pagerId 必須對應到 <div id=… class="pager">（容器打錯或缺 class 會退回瀏覽器預設白底）。"""
    c = Check("HTML", "pagerId 是否都有對應的 .pager 容器")
    problems = []
    for hf, text in html.items():
        for pid in set(_PAGER_ID_RE.findall(text)):
            div = re.search(r'<div\b[^>]*\bid=["\']' + re.escape(pid) + r'["\'][^>]*>', text)
            if not div:
                problems.append(f"{os.path.basename(hf)}: pagerId='{pid}' 找不到對應的 <div id=\"{pid}\">")
                continue
            cls = _CLASS_RE.search(div.group(0))
            if not cls or "pager" not in cls.group(1).split():
                problems.append(f"{os.path.basename(hf)}: #{pid} 缺少 class=\"pager\"（會退回瀏覽器預設樣式）")
    if problems:
        c.error("; ".join(problems[:10]), '補上容器 div 並加上 class="pager"', "; ".join(problems[:5]))
    else:
        c.ok("所有 pagerId 都有對應且正確的 .pager 容器")
    add(c)


_NODE_SYNTAX = """
const vm = require("vm"), bad = [];
for (const [name, src] of JSON.parse(require("fs").readFileSync(0, "utf8")))
  try { new vm.Script(src, {filename: name}); } catch (e) { bad.push(name + ": " + e.message); }
console.log(JSON.stringify(bad));
"""


def _sec_js_syntax(html):
    """六、JS 語法：所有頁面的 <script> 區塊。"""
    with checking("JS", "頁面 JS 語法", fix="修正 JS 語法") as c:
        blocks = [(f"{os.path.basename(p)}#{i}", b) for p, text in html.items()
                  for i, b in enumerate(_SCRIPT_BLOCK_RE.findall(text)) if b.strip()]
        if shutil.which("node") is None:
            c.warn("node 未安裝，跳過 JS 語法檢查", "安裝 node 或於 CI 執行")
            return
        r = subprocess.run(["node", "-e", _NODE_SYNTAX], input=json.dumps(blocks), capture_output=True, text=True, check=True)
        bad = json.loads(r.stdout)
        if bad:
            c.error("; ".join(bad), "修正 JS 語法", bad[0].split("#")[0])
        c.ok(f"{len(blocks)} 個 <script> 區塊")


def _sec_links(html):
    """七、內部連結（本地檔案存在；script/img 的 src 一併檢查）。"""
    with checking("Links", "內部連結 HTTP 200 (本地)") as c:
        broken = []
        for hf, text in html.items():
            for href in _RES_RE.findall(text):
                base = href.split("?")[0].split("#")[0]
                if not base or href.startswith(("http://", "https://", "mailto:", "javascript:", "data:", "/")):
                    continue
                if not os.path.exists(os.path.normpath(os.path.join(os.path.dirname(hf), base))):
                    broken.append(f"{os.path.basename(hf)} -> {href} (404)")
        if broken:
            c.error("; ".join(broken[:15]), "修正或建立遺失的內部檔案")
        c.ok("全部內部連結可解析")


# ============================================================
# 主流程與報告
# ============================================================
def _write_report(json_path):
    errors = sum(c.status == "ERROR" for c in checks)
    warnings = sum(c.status == "WARNING" for c in checks)
    block = errors > 0

    if json_path:
        # 完整性門檻（fail closed）：必要項缺漏、或有效檢查數低於契約下限 → 直接拋錯，
        # 且在任何檔案寫入前拋錯：不得先寫出標示 ALLOW DEPLOY 的報告再發現完整性不足。
        missing_required = [n for n in REQUIRED_CHECKS if n not in executed_names]
        if missing_required:
            raise RuntimeError(f"required checks missing: {missing_required}")
        floor = EXPECTED_CHECKS_TOTAL - CONDITIONAL_CHECK_SLACK
        effective = effective_check_count([{"cat": x.cat, "name": x.name} for x in checks])
        if effective < floor:
            raise RuntimeError(f"executed {len(executed_names)} (effective {effective}) < "
                               f"floor {floor} (expected_checks_total {EXPECTED_CHECKS_TOTAL})")

    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# mklab-stock QA Gate 報告",
        f"**時間**: {now}  ",
        f"**Critical ERROR**: {errors}  | **WARNING**: {warnings}  ",
        f"**最終判定**: {'🔴 BLOCK DEPLOY' if block else '🟢 ALLOW DEPLOY'}",
        "",
        "| 類別 | 項目 | 狀態 | 說明 | 修正建議 | 位置 |",
        "|------|------|------|------|----------|------|",
    ]
    lines += [f"| {c.cat} | {c.name} | {c.status} | {c.detail[:120]} | {c.fix[:80]} | {c.loc} |" for c in checks]
    lines += ["", "## 問題摘要"]
    for c in checks:
        if c.status in ("ERROR", "WARNING"):
            lines.append(f"- **[{c.status}] {c.cat}/{c.name}**: {c.detail}")
            if c.fix:
                lines.append(f"  - 建議: {c.fix}（{c.loc}）")
    lines += [
        "",
        f"## 最終判定: {'BLOCK DEPLOY' if block else 'ALLOW DEPLOY'}",
        "",
        "> 除非所有 Critical 項目皆通過，否則一律 BLOCK DEPLOY。",
    ]
    report = "\n".join(lines)
    out_md = os.path.join(ROOT, "data", "qa-report.md")
    os.makedirs(os.path.dirname(out_md), exist_ok=True)
    with open(out_md, "w", encoding="utf-8") as f:
        f.write(report)
    print(report)

    if json_path:
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump({"schema_version": SCHEMA_VERSION,
                      "allow_deploy": not block, "errors": errors, "warnings": warnings,
                      "expected_checks": len(executed_names),
                      "scan_completed": True,
                      "required_checks": list(REQUIRED_CHECKS),
                      "checks": [{k: getattr(c, k) for k in ("cat", "name", "status", "detail")} for c in checks]},
                     fh, ensure_ascii=False, indent=2)
    return 1 if block else 0


def run(json_path=None, digest_provenance=False):
    checks.clear()
    executed_names.clear()
    stocks_path = os.path.join(ROOT, "data", "stocks.json")
    ind_path = os.path.join(ROOT, "data", "industry.json")

    _sec_python()
    stocks_data, rows = _sec_data()
    if digest_provenance and os.environ.get("DIGEST_REBUILT") == "true":
        _sec_digest_provenance(stocks_data)
    _sec_p1p2_monthly_files()
    _sec_tw_etf_us_stock_monthly_files()
    _sec_us_etf_files()
    _sec_json_schema(stocks_path, ind_path, rows)

    src = _load_sources()
    _sec_html(src["html"])
    _sec_css(src)
    _sec_js_datatable(src["html"], src.get("js"))
    _sec_pagers(src["html"])
    _sec_js_syntax(src["html"])
    _sec_links(src["html"])
    return _write_report(json_path)


# ============================================================
# CLI 入口
# ============================================================
# --gate 在發布前執行的回歸測試（tests/test_<名稱>.py）；少任一檔即阻擋。
GATE_TESTS = ("known_errors", "data_rules_2026_11_13", "etf_meta_2026_11_15",
              "corporate_actions_2026_11_15", "global_index_20d", "return_periods",
              "sec_edgar_2026_11_24")


def _run_gate(digest_provenance=False):
    """完整閘門（fail closed）：掃描 → verdict → 已知錯誤回歸測試，任一失敗即阻擋。"""
    print("[qa-gate] 1/3 Generate QA report")
    report = os.path.join(ROOT, "qa-result.json")
    # 舊報告若無法刪除，掃描器失敗時會被當成有效報告放行（fail-open）→ 必須拒絕
    if os.path.lexists(report):
        try:
            os.remove(report)
        except OSError as exc:
            print(f"[qa-gate] ERROR: cannot remove stale QA report: {exc}", file=sys.stderr)
            return 1
    scan_cmd = [sys.executable, os.path.abspath(__file__), "--json", report]
    if digest_provenance:
        scan_cmd.append("--digest-provenance")
    scan_rc = subprocess.run(scan_cmd, cwd=ROOT).returncode
    if os.path.islink(report) or not os.path.isfile(report) or os.path.getsize(report) == 0:
        print(f"[qa-gate] ERROR: Missing, empty or unsafe QA report (scanner exit {scan_rc})", file=sys.stderr)
        return 1

    print("[qa-gate] 2/3 Evaluate QA verdict")
    v = subprocess.run([sys.executable, os.path.join(SCRIPTS, "ci_qa_verdict.py"), report])
    if v.returncode != 0:
        print(f"[qa-gate] BLOCK: verdict exit {v.returncode}", file=sys.stderr)
        return v.returncode
    if scan_rc != 0:
        print(f"[qa-gate] ERROR: Scanner exited {scan_rc} despite a passing verdict; refusing publication", file=sys.stderr)
        return scan_rc

    print("[qa-gate] 3/3 Run regression tests via tests/run_all.py harness")
    # 經既有 Harness（tests/run_all.py）執行：子進程隔離 + --only 無對應檔/未跑不可假 PASS。
    # 不直接 subprocess 執行單一測試檔（繞過 Harness，且 sys.exit 在測試程序內被吞無法判定）。
    names = [f"test_{n}.py" for n in GATE_TESTS]
    missing = [n for n in names if not os.path.isfile(os.path.join(ROOT, "tests", n))]
    if missing:
        print(f"[qa-gate] BLOCK: regression test files missing: {missing}", file=sys.stderr)
        return 1
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "run_all.py")]
                       + [arg for n in names for arg in ("--only", n)], cwd=ROOT)
    if r.returncode != 0:
        print(f"[qa-gate] BLOCK: regression tests exit {r.returncode}", file=sys.stderr)
        return r.returncode
    print("[qa-gate] QA gate passed")
    return 0


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if "--json" in args:
        i = args.index("--json")
        if i + 1 >= len(args):
            print("Usage: qa_gate.py --json <path>", file=sys.stderr)
            return 2
        try:
            return run(args[i + 1], digest_provenance="--digest-provenance" in args)
        except RuntimeError as exc:  # 完整性門檻不足：不產出報告（fail closed）
            print(f"[qa-gate] ERROR: 掃描不完整，未產出報告: {exc}", file=sys.stderr)
            return 1
    if "--gate" in args:
        return _run_gate(digest_provenance="--digest-provenance" in args)
    if "--recover" in args or "--freshness" in args:
        write = "--recover" in args
        i = args.index("--recover" if write else "--freshness")
        paths = [a for a in args[i + 1:] if not a.startswith("--")] or list(FRESHNESS_DEFAULT_PATHS)
        try:
            restores = plan_recovery(paths)
            if write:
                apply_recovery(restores)
        except (OSError, UnicodeError, RuntimeError, ValueError) as exc:
            print(f"[freshness] ERROR: {exc}", file=sys.stderr)
            return 1
        print(f"[freshness] OK: {len(restores)} correction(s)"
              f"{' staged; caller must run QA' if write else ' (read-only plan)'}")
        return 0
    print("Usage: qa_gate.py --json <path> | --gate | --recover [paths..] | --freshness [paths..]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
