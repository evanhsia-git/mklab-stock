#!/usr/bin/env python3
"""
mklab-stock QA Gate — 品質門禁（零依賴、純 Python）

檢查群組（依序）：
  一、Python 語法／匯入依賴         二、股票與行情資料、公司行為登記
  三、JSON Schema                    四、HTML 結構（沿用 check_html_health.StructureChecker）
  五、CSS 主題／語法／自訂屬性       六、JS 語法、DataTable 欄位、pagerId
  七、圖表（手動）                   八、內部連結                 九、視覺回歸（手動）

用法：
  qa_gate.py --json <path>           唯讀掃描（qa-gate.yml 使用）
  qa_gate.py --gate                  完整閘門：掃描 → verdict → 回歸測試
  qa_gate.py --freshness [paths..]   唯讀日期防回退判定（不寫檔）
  qa_gate.py --recover [paths..]     兩階段資料恢復（寫入＋stage，須授權流程呼叫）
退出碼：0 = ALLOW DEPLOY，1 = BLOCK DEPLOY
"""
import ast
import datetime as dt
from datetime import date as _date
import functools
import glob
import gzip
import hashlib
import importlib.util
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import List

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, "scripts")

# 匯入順序與原版一致（scripts 最後插入 → 優先權最高）
for _p in (os.path.join(ROOT, "skills", "data"), os.path.join(ROOT, "skills", "html-health"), SCRIPTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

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
_HREF_RE = re.compile(r'href=["\']([^"\']+)["\']')
_RES_RE = re.compile(r'(?:href|src)=["\']([^"\']+)["\']')
_REQ_NAME_RE = re.compile(r"[=<>!\[]")

PY_FILES = [
    "skills/data/fetch_data.py",
    "skills/data/fetch_us_data.py",
    "skills/data/fetch_us_universe.py",
    "skills/data/build_digest.py",
    "skills/data/data_rules.py",
    "skills/data/append_prices.py",
    "skills/data/sanitize_snapshot.py",
    "skills/data/compute_indicators.py",
    "skills/html-health/check_html_health.py",
    "skills/qa-gate/qa_gate.py",
]

# (檔案, WARN_KB, ERROR_KB)：WARN≈現況+30%，ERROR≈+60%
BUDGETS = [
    ("data/stocks.json", 1500, 2000),
    ("data/official-fundamentals.json", 1500, 2200),
    ("data/market-extras.json", 1200, 1800),
    ("data/twii-long.json", 500, 800),
    ("data/etf-holdings.json", 300, 800),
    ("data/us/us-stocks.json", 500, 800),
    ("data/us/us-etfs.json", 150, 250),
    ("data/etf-price-history-bfill.json", 3400, 4500),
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
@dataclass
class Check:
    cat: str
    name: str
    status: str = "PASS"
    detail: str = ""
    fix: str = ""
    loc: str = ""

    def _set(self, status, detail="", fix="", loc=""):
        self.status, self.detail, self.fix, self.loc = status, detail, fix, loc
        return self

    def ok(self, detail=""):
        return self._set("PASS", detail)

    def warn(self, detail, fix="", loc=""):
        return self._set("WARNING", detail, fix, loc)

    def error(self, detail, fix="", loc=""):
        return self._set("ERROR", detail, fix, loc)

    def manual(self, detail):
        return self._set("MANUAL", detail)


checks: List[Check] = []
executed_names: set = set()


def add(c: Check):
    # 重複 name 視為湊數（報告完整性契約）：立即失敗，不產出報告。
    if c.name in executed_names:
        raise RuntimeError(f"duplicate check name: {c.name}")
    executed_names.add(c.name)
    checks.append(c)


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
def scan_prices_ohlc(root):
    """掃描 data/prices/{tw,us}/*.json 的 OHLC 邏輯（唯讀）。

    - OHLC 全 0＝「無成交（來源語意）」→ allzero，不判錯
    - 單一欄位為 0 → single_zero，且續走邏輯檢查不漏報
    - 含 null 的列＝停牌／未交易（合法）→ 跳過；null 不得轉 0
    - 非數字／列結構不足／解析失敗 → structural（交由 Schema 層）
    - 邏輯違反偏差 <1% → micro（INFO）；>=1% → macro 明細（WARNING）
    五項違反各自計算偏差後取 max（不短路，避免小偏差遮蔽大偏差）。
    """
    macro, structural = [], []
    micro = allzero = single_zero = total = 0
    for mkt in ("tw", "us"):
        for fp in sorted(glob.glob(os.path.join(root, "data", "prices", mkt, "*.json"))):
            try:
                doc = _read_json(fp)
            except (OSError, ValueError) as e:
                structural.append(f"{mkt}/{os.path.basename(fp)}: 解析失敗 {e}")
                continue
            for sym, rows in (doc.get("stocks") or {}).items():
                for row in rows:
                    total += 1
                    if not isinstance(row, list) or len(row) < 5:
                        head = row[0] if isinstance(row, list) and row else "?"
                        structural.append(f"{mkt}/{sym}@{head}: 列結構不足")
                        continue
                    o, h, lo, cl = row[1], row[2], row[3], row[4]
                    if not all(_num(v) for v in (o, h, lo, cl)):
                        if any(v is not None and not _num(v) for v in (o, h, lo, cl)):
                            structural.append(f"{mkt}/{sym}@{row[0]}: 非數字值 {(o, h, lo, cl)}")
                        continue
                    if o == 0 and h == 0 and lo == 0 and cl == 0:
                        allzero += 1
                        continue
                    if any(v == 0 for v in (o, h, lo, cl)):
                        single_zero += 1
                    devs = []
                    if h < lo:
                        devs.append(100.0)
                    if cl < lo:
                        devs.append((lo - cl) / lo * 100 if lo else 100.0)
                    if cl > h:
                        devs.append((cl - h) / h * 100 if h else 100.0)
                    if o < lo:
                        devs.append((lo - o) / lo * 100 if lo else 100.0)
                    if o > h:
                        devs.append((o - h) / h * 100 if h else 100.0)
                    dev = max(devs) if devs else 0.0
                    if dev > 0:
                        if dev >= 1.0:
                            macro.append({"market": mkt, "symbol": sym, "date": row[0],
                                          "open": o, "high": h, "low": lo, "close": cl,
                                          "dev_pct": round(dev, 2)})
                        else:
                            micro += 1
    return {"total": total, "macro": macro, "structural": structural,
            "micro": micro, "allzero": allzero, "single_zero": single_zero}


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


def _sec_python():
    """一、Python 語法與匯入依賴。

    syntax：py_compile 語法檢查（只判定語法正確性）。
    import-ok：受控匯入（子進程執行頂層程式碼，audit hook 阻擋寫檔／網路／子進程）。
    兩者獨立執行、獨立計數：同一結果不會被重複算成兩項通過。
    """
    for pf in PY_FILES:
        c = Check("Python", f"syntax: {os.path.basename(pf)}")
        r = subprocess.run([sys.executable, "-B", "-m", "py_compile", os.path.join(ROOT, pf)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            c.error(r.stderr.strip(), "修正語法錯誤", pf)
        else:
            c.ok()
        add(c)
    for pf in PY_FILES:
        ok, detail = _controlled_import(os.path.join(ROOT, pf))
        c = Check("Python", f"import-ok: {os.path.basename(pf)}")
        if not ok:
            c.error(detail, "修正模組匯入錯誤（受控匯入：不得在頂層寫檔／連網／開子進程）", pf)
        else:
            c.ok()
        add(c)


def _nullkey(v):
    """meta 序列化後物件鍵為字串，None 以 'null' 表示（#313）。"""
    return "null" if v is None else v


def _check_budgets():
    """資料檔案大小預算。以彙總方式判定狀態：任一 ERROR → ERROR；否則任一 WARNING → WARNING。

    （原版對同一個 Check 逐檔覆寫 status，前面的超標會被後面的 OK 蓋成 PASS。）
    """
    entries = []  # (level, msg, loc)
    registered = {rel for rel, _, _ in BUDGETS}
    for rel, warn_kb, err_kb in BUDGETS:
        fp = os.path.join(ROOT, rel)
        if not os.path.exists(fp):
            entries.append(("WARNING", f"{rel} 不存在（預算 {warn_kb}KB 未生效）", ""))
            continue
        raw = Path(fp).read_bytes()
        raw_kb = len(raw) / 1024
        gzip_kb = len(gzip.compress(raw)) / 1024
        # ETF 持股是前端靜態 JSON：WARN 監控壓縮傳輸量；ERROR 仍以原始檔大小硬性阻擋。
        warn_kb_actual = gzip_kb if rel == "data/etf-holdings.json" else raw_kb
        warn_label = "gzip" if rel == "data/etf-holdings.json" else "raw"
        msg = (f"{rel}: {raw_kb:.0f} KB raw（網站 gzip 傳輸 {gzip_kb:.0f} KB）"
               f"／預算 WARN {warn_kb} KB ({warn_label}) ERROR {err_kb} KB (raw)")
        if raw_kb > err_kb:
            entries.append(("ERROR", f"{msg}——超 ERROR 預算，需瘦身或重新評估預算", rel))
        elif warn_kb_actual > warn_kb:
            entries.append(("WARNING", f"{msg}——超 WARN 預算，膨脹趨勢需關注", ""))
        else:
            entries.append(("PASS", msg, ""))
    for f in glob.glob(os.path.join(ROOT, "data", "*.json")):
        rel = os.path.relpath(f, ROOT)
        size_kb = os.path.getsize(f) / 1024
        if rel not in registered and size_kb > UNREGISTERED_BIG_KB:
            entries.append(("WARNING", f"{rel}: {size_kb:.0f} KB 未登記預算——加入 BUDGETS 以納入監控", ""))

    c = Check("CI", "資料檔案大小預算（膨脹監控）")
    errs = [(m, loc) for lvl, m, loc in entries if lvl == "ERROR"]
    warns = [m for lvl, m, _ in entries if lvl == "WARNING"]
    if errs:
        c.error("；".join(m for m, _ in errs) + ("；" + "；".join(warns) if warns else ""), "", errs[0][1])
    elif warns:
        c.warn("；".join(warns))
    else:
        c.ok("；".join(m for _, m, _ in entries))
    add(c)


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
    c = Check("Data", "股票代號唯一")
    try:
        codes = [k for k in (s.get("code") or s.get("sym") for s in rows) if k]
        if len(codes) != len(set(codes)):
            dup = {k for k, n in Counter(codes).items() if n > 1}
            c.error(f"重複代號: {dup}", "去重", stocks_path)
        else:
            c.ok(f"{len(codes)} 檔唯一")
    except Exception as e:
        c.error(f"讀取失敗: {e}", "修復 JSON", stocks_path)
    add(c)

    # 髒值：null 是合法的「缺資料」；真正的髒值是 NaN/Infinity、空字串、字串 "-"
    c = Check("Data", "無髒值 (NaN/null/undefined/Infinity/空字串/非法'-')")
    try:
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
    except Exception as e:
        c.error(f"檢查失敗: {e}", "", stocks_path)
    add(c)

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
                ck.error(it["msg"], "依 docs/superpowers/plans/2026-11-13-data-quality-fix-plan.md 修正後重跑", "data/stocks.json")
            else:
                ck.warn(it["msg"], "確認後納入改善計畫", "data/stocks.json")
            add(ck)
    except Exception as e:
        add(Check("Data", "資料品質規則").error(f"規則檢查失敗: {e}", "修復 data_rules.py", "skills/data/data_rules.py"))

    _sec_manifest()
    _sec_prices_quality()

    # OHLC 合理性（快照）
    c = Check("Data", "OHLC 合理性 (L<=O,C<=H, H>=L, 價格>0, 成交量>=0, 市值>0)")
    try:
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
    except Exception as e:
        c.error(f"檢查失敗: {e}", "", stocks_path)
    add(c)

    # 年度 JSON OHLC（prices/）：≥1% 偏差 WARNING，不阻擋、不補值
    c = Check("Data", "年度 JSON OHLC 邏輯（prices/，≥1% 偏差 WARNING）")
    try:
        res = scan_prices_ohlc(ROOT)
        if res["structural"]:
            c.error(f"結構錯誤 {len(res['structural'])} 處: {res['structural'][:5]}",
                    "依 Schema 與既有 QA 規則修復來源資料", "data/prices/")
        elif res["macro"]:
            det = "; ".join(f"{r['market']}/{r['symbol']}@{r['date']} C={r['close']} L={r['low']} H={r['high']} O={r['open']} ({r['dev_pct']}%)"
                            for r in res["macro"][:8])
            c.warn(f"OHLC 邏輯違反 ≥1% 共 {len(res['macro'])} 筆（另有微小超界 {res['micro']} 筆 <1%、全 0 {res['allzero']} 列＝無成交語意、"
                   f"單欄 0 {res['single_zero']} 列；共掃 {res['total']} 列）: {det}",
                   "逐筆以來源定稿檔對照；修復須人工授權（定稿對照＋記錄），不得自行補值", "data/prices/")
        else:
            c.ok(f"{res['total']} 列 OHLC 邏輯全合理（微小超界 {res['micro']} 筆 <1% 保留統計、全 0 {res['allzero']} 列＝無成交、"
                 f"單欄 0 {res['single_zero']} 列）")
    except Exception as e:
        c.error(f"檢查失敗: {e}", "檢查 qa_gate.py", "skills/qa-gate/qa_gate.py")
    add(c)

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
        digest_path = os.path.join(ROOT, "data", "digest", as_of.replace("-", "") + ".json")
        if not os.path.isfile(digest_path):
            c.error(f"本次行情已重建 Digest，但缺少 {digest_path}", "重新執行 build_digest.py", digest_path)
            add(c)
            return
        indices_path = os.path.join(ROOT, "data", "indices.json")
        with open(indices_path, "rb") as f:
            indices_raw = f.read()
        indices_sha = hashlib.sha256(indices_raw).hexdigest()
        with open(digest_path, encoding="utf-8") as f:
            digest = json.load(f)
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


def _current_month() -> str:
    """回傳 Asia/Taipei YYYY-MM，供月份檔名稱解析。"""
    return dt.datetime.now(_TAIPEI).strftime("%Y-%m")


# 月初寬限天數：涵蓋元旦與週末，等 global-indices 本月第一次成功寫檔。
_MONTH_ROLLOVER_GRACE_DAYS = 5


def _p1p2_month_paths(month: str) -> list:
    return [os.path.join(ROOT, "data", *parts) for parts in (
        ("global-market", f"global-market-indices-{month}.json"),
        ("global-market", f"global-market-macro-{month}.json"),
        ("international-market", f"international-indices-{month}.json"),
        ("international-market", f"international-etfs-{month}.json"),
    )]


def _monthly_files_month(now=None) -> str:
    """P1/P2 月檔應驗證的月份。

    這道閘門由所有資料 job 共用，但月檔只由 global-market job 產生。月初若直接要求當月檔，
    在它第一次寫檔前，其他 job 都會被擋下。因此當月檔「全部」尚未產生且在寬限期內時，
    改驗證上個月；只缺一部分代表寫入器異常，仍依當月判定為錯誤。
    """
    now = now or dt.datetime.now(_TAIPEI)
    month = now.strftime("%Y-%m")
    if now.day > _MONTH_ROLLOVER_GRACE_DAYS or any(map(os.path.isfile, _p1p2_month_paths(month))):
        return month
    return (now.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")


def _load_json_file(rel_path: str) -> dict | None:
    """讀取 JSON 檔案，失敗回 None。"""
    full = os.path.join(ROOT, rel_path)
    try:
        with open(full, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _canonical_key(item: dict) -> str | None:
    """標的識別鍵：統一使用 code || yf，避免不同檔案採不同順序導致錯誤去重。"""
    if not isinstance(item, dict):
        return None
    return item.get("code") or item.get("yf")


def _is_tw_etf_yf(yf: str) -> bool:
    """判斷 yf 代號是否屬於台灣 ETF（.TW 或 .TWO 結尾）。"""
    if not isinstance(yf, str) or not yf:
        return False
    return yf.endswith(".TW") or yf.endswith(".TWO")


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


def _validate_indices_structure(doc) -> bool:
    """驗證新月份檔結構：根節點為 dict，indices 為 list。"""
    if not isinstance(doc, dict):
        return False
    if not isinstance(doc.get("indices"), list):
        return False
    return True


def _validate_etfs_structure(doc) -> bool:
    """驗證 ETF 月份檔結構：根節點為 dict，etfs 為 list。"""
    if not isinstance(doc, dict):
        return False
    if not isinstance(doc.get("etfs"), list):
        return False
    return True


def _validate_etf_month_file(doc, expected_domain: str, expected_month: str) -> bool:
    """驗證 TW/US ETF 月份檔結構。

    檢查：root 為 object，meta 為 object，data_domain 符合預期，
    data_category 為 market，month 相符，market_data 為非空 list，
    record_count 存在且等於實際筆數，無重複識別碼，市場歸屬正確。
    """
    if not isinstance(doc, dict):
        return False
    meta = doc.get("meta")
    if not isinstance(meta, dict):
        return False
    if meta.get("data_domain") != expected_domain:
        return False
    if meta.get("data_category") != "market":
        return False
    if meta.get("month") != expected_month:
        return False
    market_data = doc.get("market_data")
    if not isinstance(market_data, list):
        return False
    if len(market_data) < 1:
        return False
    # record_count 嚴格驗證
    record_count = meta.get("record_count")
    if record_count is None:
        return False
    if isinstance(record_count, bool) or not isinstance(record_count, int):
        return False
    if record_count != len(market_data):
        return False
    # 無重複識別碼（US ETF 月檔按交易日累積，識別碼為代號＋日期）
    if expected_domain == "us-etf":
        codes = [(_canonical_key(e), e.get("date")) for e in market_data if _canonical_key(e)]
    else:
        codes = [_canonical_key(e) for e in market_data if _canonical_key(e)]
    if len(codes) != len(set(codes)):
        return False
    # 市場歸屬正確
    if expected_domain == "tw-etf":
        for e in market_data:
            yf = e.get("yf", "")
            if not (yf.endswith(".TW") or yf.endswith(".TWO")):
                return False
    elif expected_domain == "us-etf":
        # US ETF yf 代號應為非空字串，且不得為台灣 ETF 格式（.TW / .TWO 結尾）
        for e in market_data:
            yf = e.get("yf", "")
            if not yf or not isinstance(yf, str):
                return False
            if yf.endswith(".TW") or yf.endswith(".TWO"):
                return False
    return True


def _is_us_stock_yf(yf: str) -> bool:
    """判斷 yf 代號是否屬於美國個股（非空字串，且不以 .TW/.TWO 結尾）。"""
    if not yf or not isinstance(yf, str):
        return False
    if yf.endswith(".TW") or yf.endswith(".TWO"):
        return False
    return True


def _extract_etf_market_data(doc) -> list:
    """從驗證通過的 ETF 月份檔中提取 market_data。"""
    if not isinstance(doc, dict):
        return []
    return doc.get("market_data", []) or []


def _is_tw_etf_yf(yf: str) -> bool:
    """判斷 yf 代號是否屬於台灣 ETF（.TW 或 .TWO 結尾）。"""
    if not isinstance(yf, str) or not yf:
        return False
    return yf.endswith(".TW") or yf.endswith(".TWO")


def _sec_p1p2_monthly_files():
    """驗證 P1/P2 新月份檔存在與內容正確性。

    檢查：
    - global-market-indices-YYYY-MM.json 存在且有 indices 陣列
    - international-indices-YYYY-MM.json 存在且有 14 個指數、CN/HK/JP/KR/EU 分類
    - international-etfs-YYYY-MM.json 存在且有 8 檔 ETF、CN/HK/JP/EU 分類
    - 舊 indices.json 未被刪除（相容性備援）
    """
    c = Check("Data", "P1/P2 新月份檔存在與內容正確性")
    try:
        month = _monthly_files_month()
        gm_path = os.path.join(ROOT, "data", "global-market", f"global-market-indices-{month}.json")
        intl_idx_path = os.path.join(ROOT, "data", "international-market", f"international-indices-{month}.json")
        intl_etf_path = os.path.join(ROOT, "data", "international-market", f"international-etfs-{month}.json")
        old_idx_path = os.path.join(ROOT, "data", "indices.json")

        errors = []

        # 1. 新月份檔存在
        for p in (gm_path, intl_idx_path, intl_etf_path):
            if not os.path.isfile(p):
                errors.append(f"缺少新月份檔：{p}")

        # 2. 舊 indices.json 保留（相容性備援，不刪除）
        if not os.path.isfile(old_idx_path):
            errors.append("舊 indices.json 已被刪除（相容性備援不可刪除）")

        if errors:
            c.error("；".join(errors), "執行 Phase C-1/C-2 Writer 遷移；確認新月份檔已產生", "data/")
            add(c)
            return

        # 3. 內容正確性
        gm = _load_json_file(gm_path) or {}
        intl_idx = _load_json_file(intl_idx_path) or {}
        intl_etf = _load_json_file(intl_etf_path) or {}
        old_idx = _load_json_file(old_idx_path) or {}

        # 結構驗證：根節點為 dict，indices/etfs 為 list；不符則視為檔案損壞
        if not _validate_indices_structure(gm):
            errors.append("global-market 月份檔結構不符（非 dict 或 indices 非 list）")
        if not _validate_indices_structure(intl_idx):
            errors.append("international-indices 月份檔結構不符（非 dict 或 indices 非 list）")
        if not _validate_etfs_structure(intl_etf):
            errors.append("international-etfs 月份檔結構不符（非 dict 或 etfs 非 list）")

        # 3.0 data_domain 驗證：meta.data_domain 與檔案領域必須相符
        if gm.get("meta", {}).get("data_domain") != "global-market":
            errors.append(f"global-market 月份檔 data_domain 無效：{gm.get('meta', {}).get('data_domain')}，預期 global-market")
        if intl_idx.get("meta", {}).get("data_domain") != "international-market":
            errors.append(f"international-indices 月份檔 data_domain 無效：{intl_idx.get('meta', {}).get('data_domain')}，預期 international-market")
        if intl_etf.get("meta", {}).get("data_domain") != "international-market":
            errors.append(f"international-etfs 月份檔 data_domain 無效：{intl_etf.get('meta', {}).get('data_domain')}，預期 international-market")

        gm_indices = gm.get("indices", []) or []
        intl_indices = intl_idx.get("indices", []) or []
        intl_etfs = intl_etf.get("etfs", []) or []

        # 3.0b 空資料語意驗證：空陣列不應被當成有效資料
        if len(gm_indices) < 1:
            errors.append("global-market indices 為空陣列（缺少有效資料）")
        if len(intl_indices) < 1:
            errors.append("international-indices 為空陣列（缺少有效資料）")
        if len(intl_etfs) < 1:
            errors.append("international-etfs 為空陣列（缺少有效資料）")

        # 3.1 14 個國際指數全部存在
        if len(intl_indices) != 14:
            errors.append(f"國際指數數量應為 14，實際 {len(intl_indices)}")

        # 3.2 逐筆驗證 market 分類
        valid_markets = {"CN", "HK", "JP", "KR", "EU"}
        for i in intl_indices:
            m = i.get("market")
            if m not in valid_markets:
                errors.append(f"國際指數 {_canonical_key(i)} 市場分類無效：{m}")

        # 3.3 8 檔國際 ETF 全部存在
        if len(intl_etfs) != 8:
            errors.append(f"國際 ETF 數量應為 8，實際 {len(intl_etfs)}")

        # 3.4 ETF market 分類
        etf_valid_markets = {"CN", "HK", "JP", "EU"}
        for e in intl_etfs:
            m = e.get("market")
            if m not in etf_valid_markets:
                errors.append(f"國際 ETF {_canonical_key(e)} 市場分類無效：{m}")

        # 3.5 Global Market 獨有紀錄保留（不與 Intl 重疊的項目；統一 code || yf）
        intl_codes = {_canonical_key(i) for i in intl_indices if _canonical_key(i)}
        gm_only = [i for i in gm_indices if _canonical_key(i) not in intl_codes]
        if len(gm_only) < 7:  # 預期至少 7 個 GM 獨有指數
            errors.append(f"Global Market 獨有指數過少，預期 ≥7，實際 {len(gm_only)}")

        # 3.6 舊 indices.json 仍有內容（未被清空）
        old_indices = old_idx.get("indices", []) or []
        if len(old_indices) < 1:
            errors.append("舊 indices.json indices 為空（不應被清空）")

        # 3.7 不產生重複代號（統一 code || yf）
        merged_codes = [_canonical_key(i) for i in (intl_indices + gm_only) if _canonical_key(i)]
        if len(merged_codes) != len(set(merged_codes)):
            errors.append("合併後指數存在重複代號")

        if errors:
            c.error("；".join(errors), "檢查新月份檔內容與舊檔相容性", "data/")
            add(c)
            # 先定案，避免下方 Macro／ETF／個股檢查的 ok() 蓋掉 P1/P2 的錯誤
            c = Check("Data", "Macro／ETF／US Stock 月份檔內容正確性")
        else:
            c.ok(f"P1/P2 新月份檔正常：GM={len(gm_indices)}指數，Intl={len(intl_indices)}指數/{len(intl_etfs)}ETF，舊indices.json保留")

        # 3.8 Macro 新月份檔 QA：驗證 global-market-macro-YYYY-MM.json 存在與結構
        macro_path = os.path.join(ROOT, "data", "global-market", f"global-market-macro-{month}.json")
        if not os.path.isfile(macro_path):
            c.error(f"Macro 月份檔缺失：{macro_path}（Macro 遷移階段必須存在新月份檔）")
        else:
            macro_doc = _load_json_file(macro_path) or {}
            # 根節點必須為 dict
            if not isinstance(macro_doc, dict):
                c.error(f"Macro 月份檔根節點非 dict：{macro_path}")
            # meta 必須為 dict
            elif not isinstance(macro_doc.get("meta"), dict):
                c.error(f"Macro 月份檔 meta 非 dict：{macro_path}")
            # data_domain 必須正確
            elif macro_doc.get("meta", {}).get("data_domain") != "global-market":
                c.error(f"Macro 月份檔 data_domain 無效：{macro_doc.get('meta', {}).get('data_domain')}，預期 global-market")
            # data_category 必須為 macro
            elif macro_doc.get("meta", {}).get("data_category") != "macro":
                c.error(f"Macro 月份檔 data_category 無效：{macro_doc.get('meta', {}).get('data_category')}，預期 macro")
            # macro 必須為 dict 且非空
            elif not isinstance(macro_doc.get("macro"), dict):
                c.error(f"Macro 月份檔 macro 非 dict：{macro_path}")
            elif len(macro_doc.get("macro", {})) < 1:
                c.error(f"Macro 月份檔 macro 為空（缺少有效指標定義）：{macro_path}")
            else:
                macro_count = len(macro_doc.get("macro", {}))
                c.ok(f"Macro 月份檔正常：{macro_path}，{macro_count} 個宏觀指標")

        # 3.9 TW ETF 新月份檔 QA
        tw_etf_path = os.path.join(ROOT, "data", "tw-etf", f"tw-etf-market-{month}.json")
        if not os.path.isfile(tw_etf_path):
            c.warn(f"TW ETF 月份檔缺失：{tw_etf_path}（TW ETF 仍依賴舊 indices.json.etfs，遷移初期預期）")
        else:
            tw_etf_doc = _load_json_file(tw_etf_path) or {}
            # root 非 dict → error
            if not isinstance(tw_etf_doc, dict):
                c.error(f"TW ETF 月份檔根節點非 dict：{tw_etf_path}")
            # meta 非 dict → error
            elif not isinstance(tw_etf_doc.get("meta"), dict):
                c.error(f"TW ETF 月份檔 meta 非 dict：{tw_etf_path}")
            # data_domain 不符 → error
            elif tw_etf_doc.get("meta", {}).get("data_domain") != "tw-etf":
                c.error(f"TW ETF 月份檔 data_domain 無效：{tw_etf_doc.get('meta', {}).get('data_domain')}，預期 tw-etf")
            # data_category 不符 → error
            elif tw_etf_doc.get("meta", {}).get("data_category") != "market":
                c.error(f"TW ETF 月份檔 data_category 無效：{tw_etf_doc.get('meta', {}).get('data_category')}，預期 market")
            # meta.month 不符 → error
            elif tw_etf_doc.get("meta", {}).get("month") != month:
                c.error(f"TW ETF 月份檔 meta.month 不一致：{tw_etf_doc.get('meta', {}).get('month')}，預期 {month}")
            # market_data 非 list → error
            elif not isinstance(tw_etf_doc.get("market_data"), list):
                c.error(f"TW ETF 月份檔 market_data 非 list：{tw_etf_path}")
            # market_data 為空 → error
            elif len(tw_etf_doc.get("market_data", [])) < 1:
                c.error(f"TW ETF 月份檔 market_data 為空（缺少有效資料）：{tw_etf_path}")
            else:
                tw_market_data = tw_etf_doc.get("market_data", [])
                tw_count = len(tw_market_data)
                # record_count 必須存在、為整數（非 bool）、且等於實際筆數
                tw_record_count = tw_etf_doc.get("meta", {}).get("record_count")
                if tw_record_count is None:
                    c.error(f"TW ETF 月份檔 record_count 缺失：{tw_etf_path}")
                elif isinstance(tw_record_count, bool) or not isinstance(tw_record_count, int):
                    c.error(f"TW ETF 月份檔 record_count 型別錯誤：{tw_record_count}，預期整數")
                elif tw_record_count != tw_count:
                    c.error(f"TW ETF 月份檔 record_count 不一致：meta.record_count={tw_record_count}，實際={tw_count}")
                # ETF 識別碼重複 → error
                tw_codes = [_canonical_key(e) for e in tw_market_data if _canonical_key(e)]
                if len(tw_codes) != len(set(tw_codes)):
                    c.error(f"TW ETF 月份檔存在重複識別碼：{tw_etf_path}")
                # 市場歸屬錯誤 → error (TW ETF 應為 .TW 或 .TWO)
                tw_wrong_market = [e for e in tw_market_data if not _is_tw_etf_yf(e.get("yf", ""))]
                if tw_wrong_market:
                    c.error(f"TW ETF 月份檔市場歸屬錯誤：{[e.get('yf') for e in tw_wrong_market]}")
                else:
                    c.ok(f"TW ETF 月份檔正常：{tw_etf_path}，{tw_count} 檔 ETF")

        # 3.10 US ETF 由 _sec_us_etf_files() 獨立檢查，錯誤不會被本項後續的 ok() 蓋掉

        # 3.11 US Stock 新月份檔 QA
        us_stock_path = os.path.join(ROOT, "data", "us-stock", f"us-stock-market-{month}.json")
        if not os.path.isfile(us_stock_path):
            c.warn(f"US Stock 月份檔缺失：{us_stock_path}（US Stock 仍依賴舊 us-stocks.json，遷移初期預期）")
        else:
            us_stock_doc = _load_json_file(us_stock_path) or {}
            if not isinstance(us_stock_doc, dict):
                c.error(f"US Stock 月份檔根節點非 dict：{us_stock_path}")
            elif not isinstance(us_stock_doc.get("meta"), dict):
                c.error(f"US Stock 月份檔 meta 非 dict：{us_stock_path}")
            elif us_stock_doc.get("meta", {}).get("data_domain") != "us-stock":
                c.error(f"US Stock 月份檔 data_domain 無效：{us_stock_doc.get('meta', {}).get('data_domain')}，預期 us-stock")
            elif us_stock_doc.get("meta", {}).get("data_category") != "market":
                c.error(f"US Stock 月份檔 data_category 無效：{us_stock_doc.get('meta', {}).get('data_category')}，預期 market")
            elif us_stock_doc.get("meta", {}).get("month") != month:
                c.error(f"US Stock 月份檔 meta.month 不一致：{us_stock_doc.get('meta', {}).get('month')}，預期 {month}")
            elif not isinstance(us_stock_doc.get("market_data"), list):
                c.error(f"US Stock 月份檔 market_data 非 list：{us_stock_path}")
            elif len(us_stock_doc.get("market_data", [])) < 1:
                c.error(f"US Stock 月份檔 market_data 為空（缺少有效資料）：{us_stock_path}")
            else:
                us_market_data = us_stock_doc.get("market_data", [])
                us_count = len(us_market_data)
                us_record_count = us_stock_doc.get("meta", {}).get("record_count")
                us_meta_as_of = (us_stock_doc.get("meta", {}) or {}).get("as_of", "")
                us_source_date = us_stock_doc.get("meta", {}).get("source_date", "")
                us_errors = []
                # ---- P1: meta.as_of 必須存在、非空、為有效日期格式（fail-closed）----
                us_meta_as_of_parsed = None
                if not us_meta_as_of or not str(us_meta_as_of).strip():
                    us_errors.append("meta.as_of 缺失或為空字串，無法進行日期比較驗證")
                else:
                    try:
                        us_meta_as_of_parsed = _date.fromisoformat(str(us_meta_as_of).strip()[:10])
                    except (ValueError, TypeError):
                        us_errors.append(f"meta.as_of 日期格式錯誤：{us_meta_as_of}，預期 YYYY-MM-DD 或 YYYY-MM-DD HH:MM:SS UTC")
                # ---- P1: 每筆記錄必須具有非空 symbol、yf、date，且 symbol 必須等於 yf ----
                us_missing_symbol = []
                us_missing_yf = []
                us_missing_date = []
                us_sym_yf_mismatch = []
                us_bad_close = []
                us_keys = []
                for i, e in enumerate(us_market_data):
                    sym = e.get("symbol")
                    yf = e.get("yf")
                    d = e.get("date")
                    close = e.get("close")
                    if not sym or not str(sym).strip():
                        us_missing_symbol.append(f"第{i+1}筆")
                    if not yf or not str(yf).strip():
                        us_missing_yf.append(f"第{i+1}筆")
                    if sym and yf and str(sym).strip() != str(yf).strip():
                        us_sym_yf_mismatch.append(f"第{i+1}筆(sym={sym}, yf={yf})")
                    if not d or not str(d).strip():
                        us_missing_date.append(f"第{i+1}筆")
                    if close is None or not isinstance(close, (int, float)) or close <= 0:
                        us_bad_close.append(e.get("symbol", f"第{i+1}筆"))
                    if sym and str(sym).strip() and d and str(d).strip():
                        us_keys.append((str(sym).strip(), str(d).strip()))
                if us_missing_symbol:
                    us_errors.append(f"缺少 symbol：{us_missing_symbol[:10]}")
                if us_missing_yf:
                    us_errors.append(f"缺少 yf：{us_missing_yf[:10]}")
                if us_sym_yf_mismatch:
                    us_errors.append(f"symbol 與 yf 不一致：{us_sym_yf_mismatch[:10]}")
                if us_missing_date:
                    us_errors.append(f"缺少 date：{us_missing_date[:10]}")
                if us_bad_close:
                    us_errors.append(f"close 數值無效：{us_bad_close[:10]}")
                # ---- P1: symbol + date 必須完整且唯一 ----
                if len(us_keys) != len(set(us_keys)):
                    dup_keys = [k for k in set(us_keys) if us_keys.count(k) > 1]
                    us_errors.append(f"重複 symbol+date：{dup_keys[:10]}")
                # ---- P1: record_count 與實際筆數一致 ----
                if us_record_count is None:
                    us_errors.append("record_count 缺失")
                elif isinstance(us_record_count, bool) or not isinstance(us_record_count, int):
                    us_errors.append(f"record_count 型別錯誤：{us_record_count}，預期整數")
                elif us_record_count != us_count:
                    us_errors.append(f"record_count 不一致：meta.record_count={us_record_count}，實際={us_count}")
                # ---- P1: 每筆 date 與 meta.as_of 的合理關係；date 不得晚於台北今日；date 與月份檔名一致；date 不得晚於 meta.as_of（fail-closed）----
                from datetime import datetime as _dt, timedelta as _timedelta
                from zoneinfo import ZoneInfo as _ZoneInfo
                today_taipei = _dt.now(_ZoneInfo("Asia/Taipei")).date()
                us_bad_date = []
                for e in us_market_data:
                    d = e.get("date")
                    if not d or not str(d).strip():
                        continue  # 已由缺少 date 檢查捕捉
                    try:
                        d_parsed = _date.fromisoformat(str(d).strip())
                        if d_parsed.month != int(month.split("-")[1]) or d_parsed.year != int(month.split("-")[0]):
                            us_bad_date.append(f"{e.get('symbol', '?')}({d}) 非當月")
                        elif d_parsed > today_taipei:
                            us_bad_date.append(f"{e.get('symbol', '?')}({d}) 未來日期")
                        # Fail-closed：meta.as_of 必須有效才能比較；若 meta.as_of 無效，所有記錄日期比較皆失敗
                        elif us_meta_as_of_parsed is None:
                            us_bad_date.append(f"{e.get('symbol', '?')}({d}) 無法與 meta.as_of 比較（meta.as_of 無效）")
                        elif d_parsed > us_meta_as_of_parsed:
                            us_bad_date.append(f"{e.get('symbol', '?')}({d}) 晚於來源 as_of {us_meta_as_of_parsed.isoformat()}")
                    except (ValueError, TypeError):
                        us_bad_date.append(f"{e.get('symbol', '?')}({d}) 格式錯誤")
                if us_bad_date:
                    us_errors.append(f"日期不合理：{us_bad_date[:10]}")
                # ---- P4: 獨立資料新鮮度檢查（考慮美股週末與休市日，不得把正常休市誤判為異常） ----
                us_freshness_warn = []
                us_freshness_err = []
                if us_source_date:
                    try:
                        src_d = _date.fromisoformat(str(us_source_date)[:10])
                        # 計算美股最後交易日（僅考慮週末，假日寬限 3 天）
                        def _last_us_trading_day(today):
                            wd = today.weekday()
                            if wd == 5:  # Saturday
                                return today - _timedelta(days=1)
                            elif wd == 6:  # Sunday
                                return today - _timedelta(days=2)
                            elif wd == 0:  # Monday
                                return today - _timedelta(days=3)
                            else:  # Tue-Fri
                                return today - _timedelta(days=1)
                        last_trading = _last_us_trading_day(today_taipei)
                        # source_date 是美東交易日，落後天數只數工作日，週末不算落後
                        gap_days = sum(1 for n in range(1, (last_trading - src_d).days + 1)
                                       if (src_d + _timedelta(days=n)).weekday() < 5)
                        if src_d > today_taipei:
                            us_freshness_err.append(f"來源日期 {us_source_date} 晚於台北今日 {today_taipei.isoformat()}")
                        elif gap_days > 3:
                            us_freshness_err.append(f"來源日期 {us_source_date} 與最後交易日 {last_trading.isoformat()} 相差 {gap_days} 個工作日，資料過舊")
                        elif gap_days > 0:
                            us_freshness_warn.append(f"來源日期 {us_source_date} 與最後交易日 {last_trading.isoformat()} 相差 {gap_days} 個工作日（假日寬限）")
                    except (ValueError, TypeError):
                        us_freshness_err.append(f"來源日期 {us_source_date} 格式錯誤，無法進行新鮮度檢查")
                else:
                    us_freshness_err.append("月份檔 meta 缺少 source_date，無法進行新鮮度檢查")
                if us_freshness_err:
                    us_errors.extend(us_freshness_err)
                if us_freshness_warn:
                    for w in us_freshness_warn:
                        c.warn(f"US Stock 月份檔資料新鮮度：{w}")
                # ---- P6: ETF 母體讀取失敗不得靜默略過 ----
                us_etf_doc = _load_json_file(os.path.join(ROOT, "data", "us", "us-etfs.json"))
                us_etf_check_ok = False
                if us_etf_doc is None:
                    us_errors.append("無法讀取 ETF 母體 us-etfs.json，ETF 混入檢查無法完成")
                else:
                    us_etf_syms = {s.get("sym") for s in (us_etf_doc.get("etfs") or []) if s.get("sym")}
                    us_etf_mixed = [e.get("yf", "?") for e in us_market_data if e.get("yf") in us_etf_syms]
                    if us_etf_mixed:
                        us_errors.append(f"混入 ETF 代號：{us_etf_mixed[:10]}")
                    us_etf_check_ok = True
                # ---- P6: 母體 us-stocks.json 讀取失敗不得靜默略過 ----
                us_mother_doc = _load_json_file(os.path.join(ROOT, "data", "us", "us-stocks.json"))
                us_mother_check_ok = False
                if us_mother_doc is None:
                    us_errors.append("無法讀取母體 us-stocks.json，母體對照檢查無法完成")
                else:
                    us_mother_syms = {s.get("sym") for s in (us_mother_doc.get("stocks") or []) if s.get("sym")}
                    us_missing_mother = [e.get("symbol", "?") for e in us_market_data if e.get("symbol") and e.get("symbol") not in us_mother_syms]
                    if us_missing_mother:
                        us_errors.append(f"symbol 不在母體 us-stocks.json 中：{us_missing_mother[:10]}")
                    us_mother_check_ok = True
                # ---- 綜合判定：所有檢查皆通過且必要資料未缺失才標記正常 ----
                if us_errors:
                    for err in us_errors:
                        c.error(f"US Stock 月份檔：{err}")
                elif us_etf_check_ok and us_mother_check_ok:
                    c.ok(f"US Stock 月份檔正常：{us_stock_path}，{us_count} 檔個股")
                else:
                    c.error(f"US Stock 月份檔：必要檢查因資料缺失無法完成，不回報完整通過")
    except Exception as e:
        c.error(f"P1/P2 月份檔檢查失敗：{e}", "檢查 data/ 路徑與檔案內容", "data/")
    add(c)


def _us_etf_month_errors(doc, category: str, month: str) -> list:
    """US ETF 月檔（market／holdings）共通結構與日期檢查，回傳錯誤清單。"""
    data_key, sym_key, date_key = {
        "market": ("market_data", "symbol", "date"),
        "holdings": ("holdings", "etf_symbol", "report_date"),
    }[category]
    if not isinstance(doc, dict) or not isinstance(doc.get("meta"), dict):
        return [f"{category} 根節點或 meta 不是 object"]
    meta, rows = doc["meta"], doc.get(data_key)
    errors = [f"{category} meta.{k}={meta.get(k)}，預期 {v}" for k, v in
              (("data_domain", "us-etf"), ("data_category", category), ("month", month)) if meta.get(k) != v]
    if not isinstance(rows, list) or not rows:
        return errors + [f"{category} 沒有資料列"]
    if meta.get("record_count") != len(rows):
        errors.append(f"{category} record_count={meta.get('record_count')}，實際 {len(rows)}")
    bad_symbol = sorted({str(r.get(sym_key)) for r in rows if not _is_us_etf_yf(r.get(sym_key))})
    if bad_symbol:
        errors.append(f"{category} 混入非美股 ETF 代號：{bad_symbol[:10]}")
    # 美東交易日不會晚於台北今日；行情列必須屬於該月份檔
    today = dt.datetime.now(_TAIPEI).date().isoformat()
    bad_date = set()
    for r in rows:
        value = str(r.get(date_key) or "")
        try:
            valid = dt.date.fromisoformat(value).isoformat() == value and value <= today
        except ValueError:
            valid = False
        if not valid or (category == "market" and value[:7] != month):
            bad_date.add(f"{r.get(sym_key)}({value or '缺日期'})")
    if bad_date:
        errors.append(f"{category} 日期無效：{sorted(bad_date)[:10]}")
    keys = [(r.get(sym_key), r.get("holding_symbol"), r.get(date_key)) for r in rows]
    if len(keys) != len(set(keys)):
        errors.append(f"{category} 有 {len(keys) - len(set(keys))} 列重複")
    return errors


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
    c = Check("Data", "P3 US ETF 月份檔與基本資料")
    try:
        month = _current_month()
        base = os.path.join(ROOT, "data", "us-etf")
        errors, warns, notes = [], [], []

        market_path = os.path.join(base, f"us-etf-market-{month}.json")
        if os.path.isfile(market_path):
            doc = _load_json_file(market_path)
            found = _us_etf_month_errors(doc, "market", month)
            errors += found
            if not found:
                rows = doc["market_data"]
                source = _load_json_file(os.path.join(ROOT, "data", "us", "us-etfs.json")) or {}
                stocks = _load_json_file(os.path.join(ROOT, "data", "us", "us-stocks.json")) or {}
                errors += _us_etf_market_errors(rows, source, {s.get("sym") for s in stocks.get("stocks") or []})
                latest = max(r["date"] for r in rows)
                symbols = {r["symbol"] for r in rows}
                notes.append(f"行情 {len(symbols)} 檔、{len(rows)} 列，最新交易日 {latest}")
                lacking = {e.get("sym") for e in source.get("etfs") or []} - symbols
                if lacking:
                    warns.append(f"本月尚無行情：{sorted(lacking)[:10]}")
                if (dt.datetime.now(_TAIPEI).date() - dt.date.fromisoformat(latest)).days > 5:
                    warns.append(f"行情停在 {latest}，已超過 5 天")
        else:
            warns.append(f"{month} 行情月檔尚未產生（當月第一個美股交易日收盤後才會建立）")

        holdings_path = os.path.join(base, f"us-etf-holdings-{month}.json")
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
    except Exception as e:
        c.error(f"US ETF 檢查執行失敗：{e}", "檢查 data/us-etf/ 檔案內容", "data/us-etf/")
    add(c)


def _sec_manifest():
    """Manifest 資料集統計規則（records fail-closed）＋與磁碟一致性。"""
    c = Check("Data", "Manifest 資料集統計規則（records fail-closed）")
    try:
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
    except Exception as e:
        c.error(f"檢查執行失敗: {e}", "檢查 skills/data/schema_validator.py", "skills/qa-gate/qa_gate.py")
    add(c)


def _sec_prices_quality():
    """prices 年度檔品質：kline↔prices 最新日一致 ＋ schema ＋ OHLC=0 且 volume>0 禁止。

    OHLC 邏輯與 allzero 分類由 scan_prices_ohlc 負責；manifest 由 _sec_manifest 負責。
    """
    c = Check("Data", "prices 年度檔品質（kline↔prices 一致＋schema＋OHLC 0 例外）")
    try:
        tw_last = {}
        for p in glob.glob(os.path.join(ROOT, "data", "prices", "tw", "*.json")):
            for sym, rs in (_read_json(p).get("stocks") or {}).items():
                if rs:
                    cur = tw_last.get(sym)
                    if cur is None or rs[-1][0] > cur:
                        tw_last[sym] = rs[-1][0]
        mismatch, miss, n_kline = [], [], 0
        for p in glob.glob(os.path.join(ROOT, "data", "kline", "*.json")):
            sym = os.path.basename(p)[:-5]
            rs = _read_json(p).get("rows") or []
            if not rs:
                continue
            n_kline += 1
            k_last = rs[-1][0]
            p_last = tw_last.get(sym)
            if p_last is None:
                miss.append((sym, k_last))
            elif p_last != k_last:
                mismatch.append((sym, k_last, p_last))

        sv = _schema_validator()
        pschema = sv.load_schema("price.schema.json")
        schema_bad, zero_vol = [], []
        for mkt in ("tw", "us"):
            for p in sorted(glob.glob(os.path.join(ROOT, "data", "prices", mkt, "*.json"))):
                doc = _read_json(p)
                errs = sv.validate(doc, pschema)
                if errs:
                    schema_bad.append((os.path.basename(p), str(errs[:1])[:80]))
                for sym, rs in (doc.get("stocks") or {}).items():
                    for r in rs:
                        if (len(r) >= 5 and all(r[i] == 0 for i in range(1, 5) if r[i] is not None)
                                and any(r[i] == 0 for i in range(1, 5)) and r[5]):
                            zero_vol.append((mkt, sym, r[0]))

        probs = []
        if mismatch:
            probs.append(f"kline↔prices 最新日不一致 {len(mismatch)} 檔 {mismatch[:3]}")
        if miss:
            probs.append(f"kline 有但 prices 無 {len(miss)} 檔 {miss[:3]}")
        if schema_bad:
            probs.append(f"schema 驗證失敗 {len(schema_bad)} 檔 {schema_bad[:2]}")
        if zero_vol:
            probs.append(f"OHLC=0 且 volume>0（不得補 0/合成）{len(zero_vol)} 筆 {zero_vol[:3]}")
        if probs:
            c.error("; ".join(probs), "跑 python skills/data/append_prices.py --market tw 補齊；查 daily-update 是否漏跑正式寫入", "data/prices/")
        else:
            c.ok(f"{n_kline} 檔 kline↔prices 最新交易日一致；tw+us 年度檔 schema 全過；無 OHLC=0+volume>0 異常")
    except Exception as e:
        c.error(f"檢查執行失敗: {e}", "檢查 qa_gate.py prices 品質段", "skills/qa-gate/qa_gate.py")
    add(c)


def _sec_abnormal_moves(rows, stocks_path):
    """異常漲跌：>10.5% 警示；>30% 阻擋，除非已量化的公司行為比率能解釋。

    台股一般股票 ±10%；權證／特別股／DR 等（security_type 非 stock/etf）不納入。
    只有「已量化（有 ratio）且 done/pending」的公司行為才可豁免；planned 無比率不得豁免。
    """
    c = Check("Data", "異常漲跌檢查 (>10.5% 警示 / >30% 阻擋)")
    try:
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
    except Exception as e:
        c.error(f"檢查失敗: {e}", "", stocks_path)
    add(c)


def _sec_python_deps():
    """依賴登記：腳本 import 的第三方套件必須列於 requirements.txt（#308/#313 教訓）。"""
    c = Check("CI", "Python 第三方依賴全部登記於 requirements.txt")
    try:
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
    except Exception as e:
        c.error(f"檢查失敗: {e}", "", "requirements.txt")
    add(c)


def _sec_meta_and_freshness(stocks_data, rows, stocks_path):
    """meta 統計與實際陣列一致；行情日期不得晚於今天；stale 資料須明示。"""
    c = Check("Data", "meta 統計與實際陣列一致")
    try:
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
    except Exception as e:
        c.error(f"檢查失敗: {e}", "", stocks_path)
    add(c)

    # 上櫃（TPEx）常比上市（TWSE）早一個交易日更新，快照內可混有 as_of 之後的日期：WARNING；真正的未來日期才 ERROR
    c = Check("Data", "行情日期合理（非未來日期）、stale 資料明示")
    try:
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
    except Exception as e:
        c.error(f"檢查失敗: {e}", "", stocks_path)
    add(c)


def _sec_corporate_actions(rows, ca_path):
    """公司行為相關檢查（2026-11-15 起）。只做提醒與否決；還原價與套用由人工確認的 registry 決定。"""
    ca_doc = _read_json(ca_path) if os.path.exists(ca_path) else {}

    # 1) UNSOURCED（ERROR）：每筆登記都要有來源；已執行者另需 type/ratio/resume_date
    c = Check("Data", "公司行為登記完整 (CORPORATE_ACTION_UNSOURCED)")
    if not os.path.exists(ca_path):
        c.error("找不到 data/corporate-actions.json", "建立登記檔（分割／反分割／減資）", ca_path)
    else:
        try:
            actions = (ca_doc or {}).get("actions") or []
            ca_bad = []
            for a in actions:
                probs = _ca_problems(a)
                required = [p for p in probs if p in ("type", "ratio", "resume_date")] \
                    if (a.get("status") or "done") == "done" else []
                missing_source = not str(a.get("source") or "").strip()
                if missing_source or required:
                    ca_bad.append(f"{a.get('sym', '?')}({','.join(required + (['source'] if missing_source else []))})")
            if ca_bad:
                c.error(f"{len(ca_bad)} 筆欠缺必要欄位: {ca_bad[:8]}",
                        "已執行的公司行為必須有 source、type、ratio>0、resume_date；規劃中者至少需 source", ca_path)
            else:
                c.ok(f"公司行為登記 {len(actions)} 筆，來源／倍數／日期齊全")
        except Exception as e:
            c.error(f"讀取失敗: {e}", "修復 JSON 格式", ca_path)
    add(c)

    # 2) DEAD_VALUE_RUN（WARNING）：最近 20 個快照中，連續三列同價同量（成交量一字不差）即疑似死值列
    c = Check("Data", "歷史快照死值列 (DEAD_VALUE_RUN)")
    try:
        snaps = sorted(glob.glob(os.path.join(ROOT, "data", "history", "*.json")))[-20:]
        dead_syms, dead_cells, worst = [], 0, []
        for sf in snaps:
            try:
                snap_rows = (_read_json(sf) or {}).get("stocks") or []
            except Exception:
                continue
            by_sym = {}
            for r in snap_rows:
                by_sym.setdefault(str(r.get("stock_id")), []).append(r)
            for sym, rs in by_sym.items():
                if len(rs) < 3:
                    continue
                run = 1
                for i in range(1, len(rs)):
                    a_, b_ = rs[i - 1], rs[i]
                    same = (a_.get("open") == b_.get("open") == a_.get("high") == b_.get("high")
                            == a_.get("low") == b_.get("low") == a_.get("close") == b_.get("close")
                            and a_.get("volume") == b_.get("volume") and a_.get("close") is not None)
                    run = run + 1 if same else 1
                    if run >= 3:
                        dead_cells += 1
                        if sym not in dead_syms:
                            dead_syms.append(sym)
                        if len(worst) < 5:
                            worst.append(f"{sym}@{os.path.basename(sf)[:8]}")
        if dead_syms:
            c.warn(f"最近 {len(snaps)} 個快照仍有疑似死值列：{len(dead_syms)} 檔、{dead_cells} 格（例：{worst}）",
                   "執行 skills/data/repair_history.py 剔除後重跑 build_kline.py 與 compute_indicators.py",
                   os.path.join(ROOT, "data", "history"))
        else:
            c.ok(f"最近 {len(snaps)} 個快照無連續同價同量的死值列")
    except Exception as e:
        c.warn(f"檢查失敗: {e}", "人工確認 history 快照", "")
    add(c)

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

    # 4b) SCHEMA（fail-closed）：registry 逐筆 validate_action；缺檔／解析失敗／模組載入失敗一律 ERROR
    c = Check("Data", "公司行為 registry Schema (CORPORATE_ACTION_SCHEMA)")
    if corporate_actions is None:
        c.error(f"公司行為 registry 無法驗證——fail-closed: corporate_actions 模組載入失敗（{_CA_IMPORT_ERROR}）",
                "修復 skills/data/corporate_actions.py 匯入錯誤；缺少驗證能力不得視為通過", ca_path)
    else:
        state, msg, invalid = corporate_actions.schema_gate_from_file(ca_path)
        if state == "error":
            detail = ""
            if invalid:
                parts = [f"{d.get('sym')}({'; '.join(d['errors'][:2])})" for d in invalid[:6]]
                detail = f": {', '.join(parts)}" + (f" 等 {len(invalid)} 筆" if len(invalid) > 6 else "")
            c.error(f"公司行為 registry fail-closed: {msg}{detail}",
                    "修復 data/corporate-actions.json——缺少或損毀的 registry 不得視為零筆合法事件", ca_path)
        else:
            c.ok(msg)
    add(c)

    # 5) PARITY（ERROR）：registry ↔ stocks.json 內嵌 corporate_action 欄位一致（SSOT 為 registry）
    c = Check("Data", "公司行為 registry ↔ 快照 parity (CORPORATE_ACTION_PARITY)")
    try:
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
    except Exception as e:
        c.warn(f"parity 檢查失敗: {e}", "人工核對 corporate-actions.json", "")
    add(c)

    # 6) COLLAPSE（WARNING）：預定復牌日已過且行情已恢復的 pending 事件應收斂為 done（只提醒，不自改）
    c = Check("Data", "公司行為復牌收斂 (CORPORATE_ACTION_COLLAPSE)")
    try:
        proposals = corporate_actions.collapse_resumed(ca_doc, rows)
        if proposals:
            parts = [f"{p['sym']}（{p['evidence']}）" for p in proposals[:5]]
            c.warn(f"{len(proposals)} 筆 pending 事件復牌事實已明確、應收斂為 done: {'；'.join(parts)}"
                   + (f" 等 {len(proposals)} 筆" if len(proposals) > 5 else ""),
                   "人工確認後將 status 改 done（補 evidence 收斂證據）；不得單純依日期自動完成", ca_path)
        else:
            c.ok("無待收斂的 pending 公司行為事件")
    except Exception as e:
        c.warn(f"收斂檢查失敗: {e}", "人工核對 corporate-actions.json", "")
    add(c)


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
    c = Check("JSON", "stocks.json Schema")
    try:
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
    except Exception as e:
        c.error(f"讀取失敗: {e}", "", stocks_path)
    add(c)

    c = Check("JSON", "industry.json Schema")
    try:
        ind = _read_json(ind_path)
        if "industry" in ind and len(ind["industry"]) > 0:
            c.ok(f"{len(ind['industry'])} 個產業")
        else:
            c.error("產業資料為空", "檢查匯出邏輯", ind_path)
    except Exception as e:
        c.error(f"讀取失敗: {e}", "", ind_path)
    add(c)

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
    dataset_path = dataset_path or os.path.join(ROOT, "data", "us", "us-edgar.json")
    schema_path = schema_path or os.path.join(ROOT, "data", "schema", "us-edgar.schema.json")
    c = Check("JSON", "us-edgar.json Schema")
    try:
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
    except Exception as e:
        c.error(f"讀取失敗: {e}", "確認正式資料檔存在且為有效 JSON", dataset_path)
    add(c)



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
    c = Check("JSON", "us-stocks.json Schema")
    try:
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
    except Exception as e:
        c.error(f"讀取失敗: {e}", "確認正式資料檔與 Schema 存在且可讀", dataset_path)
    add(c)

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
            f"import 失敗: {_HEALTH_IMPORT_ERROR}", "確認 skills/html-health/check_html_health.py 存在且語法正確", ""))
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


def _css_eq_matches(text):
    """遮罩後掃描 `屬性=值`（誤用 = 取代 :）。回傳 (masked_text, matches)；masked 與原文同長，行號可直接對映。"""
    masked = _mask_css(text)
    return masked, list(_CSS_EQ_RE.finditer(masked))


def _css_eq_hits(text):
    """疑似 = 誤用清單（'prop=value' 字串；已排除合法的 type/data-theme 屬性選擇器語境）。"""
    _, ms = _css_eq_matches(text)
    return [f"{m.group(1)}={m.group(2)}" for m in ms if m.group(1) not in ("type", "data-theme")]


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
    eq_bugs = []
    for p, text in css_nc.items():
        masked, matches = _css_eq_matches(text)
        for m in matches:
            prop = m.group(1)
            if prop in ("type", "data-theme"):  # 合法語境已在 _css_eq_hits 排除，此處保持一致
                continue
            line = masked.count("\n", 0, m.start()) + 1
            eq_bugs.append(f"{os.path.basename(p)}:{line} `{prop}={m.group(2)}`")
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


def _sec_js_syntax(html):
    """六、JS 語法：每個 <script> 區塊以 node --check 驗證。"""
    if shutil.which("node") is None:
        add(Check("JS", "node --check 可用性").warn("node 未安裝，跳過 JS 語法檢查", "安裝 node 或於 CI 執行", ""))
        return
    fd, tmp = tempfile.mkstemp(suffix=".js")
    os.close(fd)
    try:
        for hf, text in html.items():
            for i, block in enumerate(_SCRIPT_BLOCK_RE.findall(text)):
                if not block.strip():
                    continue
                Path(tmp).write_text(block, encoding="utf-8")
                r = subprocess.run(["node", "--check", tmp], capture_output=True, text=True)
                c = Check("JS", f"syntax: {os.path.basename(hf)}#{i}")
                if r.returncode != 0:
                    c.error(r.stderr.strip().splitlines()[-1], "修正 JS 語法", hf)
                else:
                    c.ok()
                add(c)
    finally:
        os.remove(tmp)


def _sec_charts_and_links(html):
    """七、圖表（手動）；八、內部連結（本地檔案存在）。"""
    for hf in html:
        if "kline" in hf.lower() or hf == os.path.join(ROOT, "index.html") or "research" in hf:
            add(Check("Chart", f"圖表渲染: {os.path.basename(hf)}").manual(
                "需瀏覽器載入確認 Canvas/SVG 存在、Dataset 非空、無 Chart Error，並截圖"))

    c = Check("Links", "內部連結 HTTP 200 (本地)")
    broken = []
    for hf, text in html.items():
        for m in _RES_RE.finditer(text):  # href 與 src（script/img）同查：src 404 頁面靜默缺功能
            href = m.group(1)
            base = href.split("?")[0].split("#")[0]
            # 排除外部連結、錨點、data:／mailto:／javascript:、絕對路徑、純 query
            if href.startswith(("http://", "https://", "mailto:", "javascript:", "#", "data:", "/")) or base == "":
                continue
            target = os.path.normpath(os.path.join(os.path.dirname(hf), base))
            if not os.path.exists(target):
                broken.append(f"{os.path.basename(hf)} -> {href} (404)")
    if broken:
        c.error("; ".join(broken[:15]), "修正或建立遺失的內部檔案", "")
    else:
        c.ok("全部內部連結可解析")
    add(c)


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
        "> [MANUAL] 項目需 Agent 以瀏覽器工具實際載入頁面驗證（Chart/Console/視覺回歸），不計入自動阻擋，但須於部署前完成。",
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
    _sec_us_etf_files()
    _sec_json_schema(stocks_path, ind_path, rows)

    src = _load_sources()
    _sec_html(src["html"])
    _sec_css(src)
    _sec_js_datatable(src["html"], src.get("js"))
    _sec_pagers(src["html"])
    _sec_js_syntax(src["html"])
    _sec_charts_and_links(src["html"])
    add(Check("Visual", "視覺回歸比對").manual(
        "需瀏覽器截圖，與 Baseline 比較配色/字體/間距/版面/圖表，差異超閾值標記失敗"))
    return _write_report(json_path)


# ============================================================
# CLI 入口
# ============================================================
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
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "run_all.py"),
                        "--only", "known_errors"], cwd=ROOT)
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
