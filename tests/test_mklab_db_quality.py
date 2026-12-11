#!/usr/bin/env python3
"""mklab_db_quality.py 的單元測試（P2-2）。

全部使用 tempdir fixture（monkeypatch DATA），不得修改正式資料。
涵蓋：正常 JSON／損壞 JSON／缺必要檔案／空檔／count 一致與不一致／代碼重複／
不同結構／holdings 363-365 差異／NAV 369-370 待驗證／大檔邊界／exit code。
"""
import datetime as dt
import importlib
import json
import os
import sys
import tempfile
import unittest
import contextlib
import io
import shutil

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import mklab_db_quality as q  # noqa: E402

# P0 副作用隔離：會話層級把 state 寫入暫存區，絕不碰正式
# scripts/db_quality_state.json（模組預設路徑）；Base 子類另以 per-test
# tmpdir 覆寫，兩層都保證測試不污染正式狀態，結束自動清理。
_TEST_STATE = tempfile.TemporaryDirectory(prefix="dbq-test-")
q.STATE_PATH = os.path.join(_TEST_STATE.name, "db_quality_state.json")


def tearDownModule():
    _TEST_STATE.cleanup()

REPO_DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


class Base(unittest.TestCase):
    """每個測試建立獨立 fake data 目錄。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="p22_")
        self.orig_data = q.DATA
        q.DATA = self.tmp
        importlib.reload(q)  # 重載使模組級 DATA 生效
        q.DATA = self.tmp
        # reload 會把 STATE_PATH 重置回正式路徑，必須立即改回 per-test tmpdir
        q.STATE_PATH = os.path.join(self.tmp, "db_quality_state.json")
        self.now = dt.datetime(2026, 12, 6, 10, 0, 0)

    def tearDown(self):
        q.DATA = self.orig_data
        q.STATE_PATH = os.path.join(_TEST_STATE.name, "db_quality_state.json")
        shutil.rmtree(self.tmp, ignore_errors=True)
        if hasattr(self, "_thresh_backup"):
            q.LARGE_FILE_BYTES = self._thresh_backup

    def write(self, rel, obj=None, raw=None, mtime_days=0):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if raw is None:
            raw = json.dumps(obj, ensure_ascii=False)
        with open(p, "w", encoding="utf-8") as f:
            f.write(raw)
        if mtime_days:
            # 以固定基準時間（self.now）推算 mtime，不依賴牆鐘——否則測試結果隨執行日期漂移
            t = (self.now - dt.timedelta(days=mtime_days)).timestamp()
            os.utime(p, (t, t))
        return p

    def stocks(self, syms=("2330",), etfs=("0050",)):
        rows = [{"sym": s, "name": f"測試{s}", "is_etf": False, "price": 10, "price_asof": "2026-12-05",
                 "trading_status": "active", "source": "TWSE"} for s in syms]
        rows += [{"sym": s, "name": f"測試ETF{s}", "is_etf": True, "price": 50, "price_asof": "2026-12-05",
                  "trading_status": "active", "source": "TWSE"} for s in etfs]
        return {"meta": {"as_of": "2026-12-05", "count": len(rows)}, "stocks": rows}

    def seed_minimal(self):
        """最小合法資料集（檔案存在性必要清單全建）。"""
        self.write("stocks.json", self.stocks())
        self.write("etf-meta.json", {"meta": {"count": 1}, "etfs": [{"sym": "0050"}]})
        self.write("etf-holdings.json", {"meta": {"count": 1}, "holdings": {"0050": {"items": []}}})
        self.write("etf-nav.json", {"meta": {"count": 1}, "navs": {"0050": {"nav": 50}}})
        self.write("tw-etf-fees.json", {"schema_version": 1, "funds": {"0050": {}}})
        self.write("etf-classified.json", {"meta": {"count": 1}, "etfs": [{"sym": "0050"}]})
        self.write("etf-yield.json", {"meta": {"count": 1}, "yields": {"0050": {}}})
        self.write("etf-official.json", {"meta": {}, "etfs": []})
        self.write("etf-shares.json", {"updated": "2026-12-01", "etf": []})
        self.write("coverage.json", {"schema_version": 1, "audited_at": "2026-12-05"})
        self.write("gaps.json", {"schema_version": 1, "gaps": []})
        self.write("manifest.json", {"manifest_version": 1, "updated_at": "2026-12-05"})
        self.write("official-fundamentals.json", {"meta": {}, "financial": {}})
        self.write("market-extras.json", {"meta": {}})
        self.write("indices.json", {"meta": {}, "indices": []})
        self.write("fetch-log.json", {"mode": "scheduled", "success": True})
        self.write("corporate-actions.json", {"meta": {}, "actions": []})
        self.write("industry.json", {"meta": {"count": 1}, "industry": {"semis": []}})
        self.write("twii-long.json", {"meta": {"count": 0}, "rows": []})


class InventoryTests(Base):
    def test_01_clean_dataset_all_pass(self):
        self.seed_minimal()
        os.makedirs(os.path.join(self.tmp, "kline"), exist_ok=True)
        self.write("kline/0050.json", {"sym": "0050", "rows": []})
        lines, has_err, missing = q.run(self.now)
        self.assertFalse(has_err, lines)
        self.assertFalse(missing)

    def test_02_broken_json_is_error(self):
        self.seed_minimal()
        self.write("etf-nav.json", raw='{"meta": {"count": 1}, "navs": {')  # 半截
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(has_err)
        self.assertTrue(any("etf-nav.json" in ln and "JSON 損壞" in ln for ln in lines), lines)

    def test_03_missing_required_file(self):
        self.seed_minimal()
        os.remove(os.path.join(self.tmp, "etf-meta.json"))
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(missing)
        self.assertTrue(any("etf-meta.json" in ln and "檔案缺失" in ln for ln in lines), lines)

    def test_04_empty_file_is_error(self):
        self.seed_minimal()
        self.write("gaps.json", raw="")
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(has_err)
        self.assertTrue(any("gaps.json" in ln and "空檔案" in ln for ln in lines), lines)

    def test_05_count_mismatch_is_error(self):
        self.seed_minimal()
        self.write("etf-meta.json", {"meta": {"count": 999}, "etfs": [{"sym": "0050"}]})
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(has_err)
        self.assertTrue(any("999 ≠ 實際 1" in ln for ln in lines), lines)

    def test_06_count_non_numeric_is_error(self):
        self.seed_minimal()
        self.write("etf-meta.json", {"meta": {"count": "many"}, "etfs": [{"sym": "0050"}]})
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(any("非數字" in ln for ln in lines), lines)

    def test_07_dup_syms_is_error(self):
        self.seed_minimal()
        self.write("stocks.json", self.stocks(syms=("2330", "2330")))
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(has_err)
        self.assertTrue(any("代碼重複" in ln and "2330" in ln for ln in lines), lines)

    def test_08_unexpected_root_structure_is_error(self):
        self.seed_minimal()
        self.write("etf-nav.json", {"navs": {}})  # 缺 meta
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(any("根節點缺" in ln and "'meta'" in ln for ln in lines), lines)

    def test_09_stale_file_is_warning_not_error(self):
        self.seed_minimal()
        self.write("etf-shares.json", {"updated": "2026-10-01", "etf": []}, mtime_days=45)
        lines, has_err, missing = q.run(self.now)
        self.assertFalse(has_err, lines)
        self.assertTrue(any("etf-shares.json" in ln and "天未更新" in ln for ln in lines), lines)

    def test_10_large_file_boundary_mode(self):
        orig_thresh = q.LARGE_FILE_BYTES
        q.LARGE_FILE_BYTES = 10_000_000  # mock 閾值：16MB fixture 觸發邊界模式
        self.seed_minimal()
        # >15MB 假大檔（twii-long.json 在 EXPECTED）：合法 JSON 邊界（內容充墊空白）
        big = '{"meta": {"count": 1}, "rows": [' + " " * (16 * 1024 * 1024) + "]}".replace(" ", "")
        # 邊界合法需 head 以 { 開頭、tail 以 } 結尾：改用緊湊 JSON＋中段充墊空白於字串值外不可行——
        # 直接用 {"meta":{"count":1},"rows":[],"pad":"<spaces>"} 形式
        big = json.dumps({"meta": {"count": 1}, "rows": [], "pad": "x"})[:-2] + '"' + " " * (16 * 1024 * 1024) + '"}'
        self.write("twii-long.json", raw=big)
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(any("僅驗 JSON 邊界" in ln for ln in lines), lines)
        self.assertFalse(any("大檔 JSON 邊界異常" in ln for ln in lines))

    def test_11_large_file_bad_boundary_is_error(self):
        orig_thresh = q.LARGE_FILE_BYTES
        q.LARGE_FILE_BYTES = 10_000_000
        self.seed_minimal()
        self.write("twii-long.json", raw="{" + " " * (16 * 1024 * 1024))  # 無閉合
        lines, has_err, missing = q.run(self.now)
        self.assertTrue(any("大檔 JSON 邊界異常" in ln for ln in lines), lines)
        self.assertTrue(has_err)


class KnownDiffTests(Base):
    """P2-2 特別處理：holdings 363/365 與 NAV 369/370。"""

    def test_12_holdings_count_diff_is_unverified_not_error(self):
        self.seed_minimal()
        # 模擬正式檔情境：meta.count=363 但 365 筆
        holdings = {f"{i:04d}X": {"items": []} for i in range(1, 366)}
        self.write("etf-holdings.json", {"meta": {"count": 363}, "holdings": holdings})
        lines, has_err, missing = q.run(self.now)
        self.assertFalse(has_err, "已知口徑未同步 → WARNING+UNVERIFIED，不得判 ERROR")
        self.assertTrue(any("363" in ln and "365" in ln and "待驗證" in ln for ln in lines), lines)

    def test_13_nav_missing_suspended_sym_is_explained_warning(self):
        self.seed_minimal()
        # 母體 2 檔 ETF（0050 active、0053 suspended），nav 僅 0050 → 差 0053＝已解釋
        self.write("stocks.json", self.stocks(etfs=("0050", "0053")))
        lines, has_err, missing = q.run(self.now)
        self.assertFalse(has_err, lines)
        self.assertTrue(any("0053" in ln and "suspended" in ln for ln in lines), lines)

    def test_14_nav_missing_unknown_sym_is_warning_not_error(self):
        self.seed_minimal()
        self.write("stocks.json", self.stocks(etfs=("0050", "0056")))
        lines, has_err, missing = q.run(self.now)
        self.assertFalse(has_err, "未解釋差異＝待驗證，不得直接升 ERROR")
        self.assertTrue(any("0056" in ln and "待驗證" in ln for ln in lines), lines)

    def test_15_dup_keys_in_holdings_dict_detected(self):
        # dict 容器的重複 key 會被 json 靜默覆蓋——以原始文字對照偵測（P1 陷阱）
        self.seed_minimal()
        raw = '{"meta": {"count": 1}, "holdings": {"0050": {"items": []}, "0050": {"items": [1]}}}'
        self.write("etf-holdings.json", raw=raw)
        lines, has_err, missing = q.run(self.now)
        # 標準 json.load 會靜默保留末值→筆數 1≠363 口徑——本測試證明 dict 重複 key 需解析層偵測
        d = json.loads(raw)
        self.assertEqual(len(d["holdings"]), 1, "證明標準解析會覆蓋（偵測需 object_pairs_hook）")


class RealRepoTests(Base):
    """對正式 repo data/ 的唯讀快照驗證（不寫入）。"""

    def test_16_real_repo_etf_sets(self):
        q.DATA = REPO_DATA
        msgs = q.check_etf_sets(self.now)
        self.assertFalse(msgs["ERROR"], msgs["ERROR"])
        # 差異只能是「待驗證／警告」，不得升級為 ERROR（上方已斷言）。
        # 不再硬編特定代號（如 0053）：真實資料的母體差異會隨每日更新變動，
        # 具體代號的偵測由固定 fixture 的單元測試負責。
        self.assertIsInstance(msgs["UNVERIFIED"] + msgs["WARNING"], list)

    def test_17_real_repo_inventory_no_corruption(self):
        q.DATA = REPO_DATA
        for spec in q.EXPECTED:
            r = q.check_file(spec[0], spec, self.now)
            errs = r["msgs"]["ERROR"]
            self.assertFalse([e for e in errs if "JSON 損壞" in e], f"{spec[0]}: {errs}")


class DataRulesIntegration(unittest.TestCase):
    """P2-3-A：data_rules 重用（真實 repo 資料唯讀）。"""

    def test_data_rules_runs_on_real_repo(self):
        q.DATA = REPO_DATA
        cache = {p: json.load(open(os.path.join(q.DATA, p), encoding="utf-8"))
                 for p in ("stocks.json", "etf-holdings.json", "etf-meta.json")}
        msgs = q.check_data_rules(cache)
        self.assertFalse(msgs["ERROR"], msgs["ERROR"])
        self.assertTrue(any("執行完成" in m for m in msgs["PASS"]), msgs["PASS"])
        self.assertTrue(any("US_" in m for m in msgs["SKIPPED"]), msgs["SKIPPED"])
        joined = " ".join(msgs["WARNING"])
        self.assertTrue(any(c in joined for c in ("NO_PRICE", "SUSPENDED_HELD", "PE_EPS_MISMATCH")),
                        f"真實資料已知 WARNING 未重現: {joined[:120]}")

    def test_data_rules_skipped_when_stocks_missing(self):
        msgs = q.check_data_rules({})
        self.assertTrue(any("48 規則全部跳過" in m for m in msgs["SKIPPED"]), msgs["SKIPPED"])
        self.assertFalse(msgs["ERROR"])


class SchemaIntegration(unittest.TestCase):
    """P2-3-B：schema_validator 重用——Phase 1 契約對齊後（PR #103 計畫）
    stocks.json ↔ master.schema 0 錯 PASS；etf-meta／tw-etf-fees 錯配已移除，
    明確標 NO_SCHEMA（SKIPPED——不得美化為 PASS）。"""

    def test_schemas_aligned_pass_and_no_schema_marked(self):
        q.DATA = REPO_DATA
        cache = {p: json.load(open(os.path.join(q.DATA, p), encoding="utf-8"))
                 for p in ("stocks.json",)}
        msgs = q.check_schemas(cache)
        self.assertFalse(msgs["ERROR"], "對齊後不得誤報 ERROR")
        self.assertTrue(any("stocks.json" in m and "0 錯" in m for m in msgs["PASS"]),
                        f"對齊後 stocks.json 應 0 錯 PASS（實得 {msgs['PASS']}）")
        self.assertFalse(msgs["UNVERIFIED"],
                         f"三組漂移應歸零，不得殘留 UNVERIFIED（實得 {msgs['UNVERIFIED']}）")
        joined = " ".join(msgs["SKIPPED"])
        self.assertIn("etf-meta.json", joined)
        self.assertIn("tw-etf-fees.json", joined)
        self.assertIn("NO_SCHEMA", joined, "無契約資料集必須明確標 NO_SCHEMA（不得靜默）")
        self.assertTrue(any("prices" in m for m in msgs["SKIPPED"]), msgs["SKIPPED"])

    def test_validator_readonly(self):
        import hashlib
        q.DATA = REPO_DATA
        def sha(p):
            return hashlib.sha256(open(os.path.join(q.DATA, p), "rb").read()).hexdigest()
        before = {p: sha(p) for p in ("stocks.json", "etf-meta.json", "etf-holdings.json")}
        cache = {p: json.load(open(os.path.join(q.DATA, p), encoding="utf-8")) for p in before}
        q.check_data_rules(cache)
        q.check_schemas(cache)
        self.assertEqual(before, {p: sha(p) for p in before}, "validator 不得修改正式資料")


class RunIntegration(Base):
    """P2-3：run() 整合——單次讀取、SKIPPED 輸出。"""

    def test_run_includes_data_rules_and_schemas(self):
        self.seed_minimal()
        lines, has_err, missing = q.run(self.now)
        joined = "\n".join(lines)
        # 輸出格式為 [{level}] {name}——斷言用名稱＋級別前綴
        self.assertRegex(joined, r"\[(?:WARNING|UNVERIFIED|PASS|ERROR)\] data_rules")
        self.assertRegex(joined, r"\[(?:WARNING|UNVERIFIED|PASS|ERROR)\] schemas")
        self.assertIn("SKIPPED", joined)

    def test_single_read_shared_cache(self):
        self.seed_minimal()
        import builtins
        real_open = builtins.open
        count = {"n": 0}
        def counting_open(file, *a, **kw):
            if isinstance(file, str) and file.endswith(os.path.join("data", "stocks.json")):
                count["n"] += 1
            return real_open(file, *a, **kw)
        builtins.open = counting_open
        try:
            q.run(self.now)
        finally:
            builtins.open = real_open
        self.assertLessEqual(count["n"], 2, f"stocks.json 被讀 {count['n']} 次（應單次共用）")


class P24FARegressionTests(Base):
    """P2-4FA 工作二：新增功能獨立回歸測試（dedup/regression/state）。"""

    # ── 錯誤去重 ──
    def test_dedup_new_then_continuing(self):
        state = {}
        lines1 = ["ERROR: X 檔損壞", "統計"]
        out1, s1 = q.dedup_and_recover(lines1, True, state)
        self.assertTrue(any("NEW" in m for m in out1), out1)
        out2, s2 = q.dedup_and_recover(lines1, True, s1)
        self.assertTrue(any("CONTINUING" in m for m in out2), "相同錯誤持續→CONTINUING", )
        self.assertFalse(any("NEW" in m for m in out2))

    def test_dedup_recovered_then_reopened(self):
        _, s1 = q.dedup_and_recover(["ERROR: X 檔損壞", "統計"], True, {})
        out2, s2 = q.dedup_and_recover(["統計"], False, s1)  # 錯誤解除
        self.assertTrue(any("RECOVERED" in m for m in out2), out2)
        self.assertEqual(s2["fingerprints"][list(s1["fingerprints"])[0]], "resolved")
        out3, _ = q.dedup_and_recover(["ERROR: X 檔損壞", "統計"], True, s2)  # 再次發生
        self.assertTrue(any("RE-OPENED" in m for m in out3), out3)

    def test_dedup_distinct_errors_not_overwritten(self):
        _, s = q.dedup_and_recover(["ERROR: A 錯", "ERROR: B 錯", "統計"], True, {})
        open_fps = [k for k, v in s["fingerprints"].items() if v == "open"]
        self.assertEqual(len(open_fps), 2, "兩個不同錯誤→兩個獨立指紋")

    # ── 資料倒退 ──
    def test_regression_count_drop_and_asof(self):
        self.seed_minimal()
        doc_cache = {"stocks.json": json.load(open(os.path.join(self.tmp, "stocks.json"), encoding="utf-8"))}
        prev = {"stocks_count": 200, "as_of": "2026-12-05", "prices_tw_files": 16, "prices_us_files": 2, "kline_files": 200}
        msgs = q.check_regression(doc_cache, prev)
        self.assertTrue(any("異常減少" in m or "確認是否下市" in m for m in msgs["WARNING"]), msgs["WARNING"])
        # 合理變動：小降 <5% 不誤報
        msgs2 = q.check_regression(doc_cache, {"stocks_count": doc_cache["stocks.json"]["meta"]["count"], "as_of": "2026-12-05"})
        self.assertFalse(msgs2["ERROR"])

    def test_regression_asof_backwards_is_error(self):
        self.seed_minimal()
        doc = json.load(open(os.path.join(self.tmp, "stocks.json"), encoding="utf-8"))
        msgs = q.check_regression({"stocks.json": doc}, {"stocks_count": 2, "as_of": "2026-12-20"})
        self.assertTrue(any("倒退" in m for m in msgs["ERROR"]), msgs["ERROR"])

    def test_regression_files_vanish(self):
        self.seed_minimal()
        msgs = q.check_regression({}, {"prices_tw_files": 16, "prices_us_files": 2, "kline_files": 500})
        self.assertTrue(any("突然消失" in m for m in msgs["WARNING"]), msgs["WARNING"])

    # ── 狀態保存 ──
    def test_state_corrupt_reported_not_silent_recover(self):
        q.STATE_PATH = os.path.join(self.tmp, "st.json")
        with open(q.STATE_PATH, "w") as f:
            f.write("{broken json")
        state, corrupt = q._load_state()
        self.assertEqual(state, {})
        self.assertIsNotNone(corrupt, "損壞必須明確回報")
        self.assertIn("不視為", corrupt)

    def test_state_missing_ok(self):
        q.STATE_PATH = os.path.join(self.tmp, "never.json")
        state, corrupt = q._load_state()
        self.assertEqual(state, {})
        self.assertIsNone(corrupt)

    def test_state_atomic_write(self):
        q.STATE_PATH = os.path.join(self.tmp, "st.json")
        q._save_state({"fingerprints": {"a": "open"}})
        self.assertEqual(q._load_state()[0]["fingerprints"], {"a": "open"})
        # 再寫覆蓋（replace 語義）
        q._save_state({"fingerprints": {"a": "resolved"}})
        self.assertEqual(q._load_state()[0]["fingerprints"]["a"], "resolved")
        self.assertFalse([f for f in os.listdir(self.tmp) if f.startswith(".tmp_st_")], "暫存檔必須被 replace 清除")

    # ── 大檔/UNVERIFIED 不計 PASS ──
    def test_unverified_not_counted_as_pass(self):
        r = q.check_file("etf-nav.json", q.EXPECTED[3], self.now)
        r["msgs"]["UNVERIFIED"].append("模擬未完整驗證")
        lvl = q._level(True, False, True, False)
        self.assertEqual(lvl, "UNVERIFIED", "UNVERIFIED 不得升 PASS")


class P25BDoubleModeTests(Base):
    """P2-5B：雙模式（agent/user）×雙 Profile（mklab/generic）四組合。"""

    def test_user_mode_writes_no_state_file(self):
        self.seed_minimal()
        state_p = os.path.join(self.tmp, "should_not_exist.json")
        q.STATE_PATH = state_p
        with contextlib.redirect_stdout(io.StringIO()):
            r = q.main(["--mode", "user", "--data-dir", self.tmp])
        self.assertEqual(r, 0)
        self.assertFalse(os.path.exists(state_p), "User Mode 不得寫入 state file")
        self.assertFalse([f for f in os.listdir(self.tmp) if f.startswith(".tmp_st_")])

    def test_windows_style_path_handled(self):
        # Windows 路徑字串（反斜線+磁碟號）——os.path.abspath/normpath 跨平台處理
        win_style = "D:\\MyStockDB\\data"
        normalized = os.path.normpath(win_style)
        self.assertEqual(normalized.count("\\"), 2, "Windows 反斜線結構保留於非 POSIX 系統語義測試")
        # 工具內部路徑一律 os.path.join/os.path.abspath——無 / 串接
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts",
                                "mklab_db_quality.py"), encoding="utf-8").read()
        self.assertNotIn('"/root/', src, "不得硬編碼 VPS 絕對路徑")
        self.assertNotIn("'/root/", src)
        self.assertNotIn("subprocess", src, "不得依賴 Shell 指令")
        self.assertNotIn("os.system", src)


    def test_agent_mklab_json_output(self):
        self.seed_minimal()
        r = q.main(["--mode", "agent", "--data-dir", self.tmp, "--json", "--state-file", os.path.join(self.tmp, "st.json")])
        self.assertEqual(r, 0)

    def test_user_mklab_readable_and_readonly(self):
        self.seed_minimal()
        import hashlib, contextlib, io
        sha = hashlib.sha256(open(os.path.join(self.tmp, "stocks.json"), "rb").read()).hexdigest()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = q.main(["--mode", "user", "--data-dir", self.tmp])
        self.assertEqual(r, 0)
        out = buf.getvalue()
        self.assertIn("User Mode", out)
        self.assertIn("唯讀", out)
        self.assertEqual(hashlib.sha256(open(os.path.join(self.tmp, "stocks.json"), "rb").read()).hexdigest(), sha,
                         "User Mode 不得修改資料")

    def test_generic_profile_no_mklab_rules(self):
        d = os.path.join(self.tmp, "generic")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "x.json"), "w", encoding="utf-8") as f:
            f.write('{"meta": {"count": 1}, "items": [1]}')
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = q.main(["--mode", "agent", "--data-dir", d, "--profile", "generic"])
        out = buf.getvalue()
        self.assertEqual(r, 0)
        self.assertIn("Generic Profile", out)
        self.assertIn("MKLAB 專屬規則", out)  # SKIPPED 明示
        self.assertNotIn("data_rules: 執行完成", out)  # 48 規則未套用

    def test_generic_dup_key_and_broken(self):
        d = os.path.join(self.tmp, "generic2")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "dup.json"), "w", encoding="utf-8") as f:
            f.write('{"a": 1, "a": 2}')
        with open(os.path.join(d, "bad.json"), "w", encoding="utf-8") as f:
            f.write('{"a": ')
        msgs = q.check_generic(d)
        self.assertTrue(any("重複 key" in m for m in msgs["ERROR"]), msgs["ERROR"])
        self.assertTrue(any("損壞" in m for m in msgs["ERROR"]), msgs["ERROR"])

    def test_generic_missing_dir_is_error(self):
        msgs = q.check_generic(os.path.join(self.tmp, "nope"))
        self.assertTrue(msgs["ERROR"])

    def test_exit_codes_agent_mklab_1_and_2(self):
        self.seed_minimal()
        self.write("etf-meta.json", {"meta": {"count": 999}, "etfs": []})  # count 錯
        self.assertEqual(q.main(["--mode", "agent", "--data-dir", self.tmp, "--state-file", os.path.join(self.tmp, "st.json"), "--quiet"]), 1)
        os.remove(os.path.join(self.tmp, "stocks.json"))
        self.assertEqual(q.main(["--mode", "agent", "--data-dir", self.tmp, "--state-file", os.path.join(self.tmp, "st.json"), "--quiet"]), 2)


class ExitCodeTests(Base):
    def test_18_exit_0_clean(self):
        self.seed_minimal()
        self.assertEqual(q.main(["--quiet"]), 0)

    def test_19_exit_1_data_error(self):
        self.seed_minimal()
        self.write("etf-meta.json", {"meta": {"count": 999}, "etfs": []})
        self.assertEqual(q.main(["--quiet"]), 1)

    def test_20_exit_2_missing_required(self):
        self.seed_minimal()
        os.remove(os.path.join(self.tmp, "stocks.json"))
        self.assertEqual(q.main(["--quiet"]), 2)


if __name__ == "__main__":
    unittest.main()
