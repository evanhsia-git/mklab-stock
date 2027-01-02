#!/usr/bin/env python3
"""美股稽核檔成長控制（append_prices）與網站發布排除 data/tmp（build_pages）。
全部使用 tempfile fixture，不讀寫正式資料。"""
import gzip
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import append_prices as ap  # noqa: E402
import build_pages  # noqa: E402
import fetch_us_kline  # noqa: E402

DAYS = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(200)]


class AuditGrowthTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.audit = self.base / "data" / "tmp" / "prices_audit"
        self.prices = self.base / "data" / "prices"
        for name, value in (("BASE", str(self.base)), ("PRICES", str(self.prices)),
                            ("MANIFEST", str(self.base / "data" / "manifest.json"))):
            patcher = mock.patch.object(ap, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self._dump("data/us/us-stocks.json", {"stocks": [{"sym": "AAA"}]})
        self._dump("data/us/us-etfs.json", {"etfs": [{"sym": "BBB"}]})
        rows = [[d, 10.0, 11.0, 9.0, 10.0, 1000, 10.0] for d in DAYS]
        self._dump("data/prices/us/2026.json", {
            "schema_version": "1.0.0", "market": "US", "year": 2026,
            "updated_at": "2026-12-01T00:00:00+00:00", "currency": "USD", "price_basis": "raw",
            "columns": ap.US_COLS, "stocks": {"AAA": rows, "BBB": rows}})

    def _dump(self, rel, doc):
        path = self.base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc), encoding="utf-8")

    def _kline(self, sym, adj, start=0, close=10.0):
        """adj(i) 回傳第 i 天的來源 adj_close。"""
        self._dump(f"data/us/kline/{sym}.json", {"rows": [
            [d, 10.0, 11.0, 9.0, close, 1000, adj(i)]
            for i, d in enumerate(DAYS) if i >= start]})

    def _run(self):
        result = ap.run("us")
        self.assertEqual(result["outcome"], "complete", result)
        return result

    def _records(self):
        return [json.loads(line) for f in sorted(self.audit.glob("corrections_us*.jsonl"))
                for line in f.read_text(encoding="utf-8").splitlines()]

    def test_dividend_readjustment_is_one_record_not_one_per_day(self):
        self._kline("AAA", lambda i: 9.9 if i < 150 else 10.0)
        self._kline("BBB", lambda i: 10.0)
        result = self._run()
        self.assertEqual(result["adj_close_diffs_logged"], 1)
        rec, = self._records()
        self.assertEqual((rec["sym"], rec["date"], rec["date_to"], rec["rows"]),
                         ("AAA", DAYS[0], DAYS[149], 150))
        self.assertAlmostEqual(rec["ratio"], 0.99)
        self.assertEqual(rec["mode"], "adj_close_drift_segment")

    def test_adj_close_in_prices_is_still_preserved(self):
        self._kline("AAA", lambda i: 9.9)
        self._kline("BBB", lambda i: 10.0)
        self._run()
        doc = json.loads((self.prices / "us" / "2026.json").read_text(encoding="utf-8"))
        self.assertEqual({r[6] for r in doc["stocks"]["AAA"]}, {10.0})

    def test_float_noise_is_counted_but_not_logged(self):
        for sym in ("AAA", "BBB"):
            self._kline(sym, lambda i: 10.0 * (1 + 1e-7))
        result = self._run()
        self.assertEqual(result["adj_close_diffs_noise"], 400)
        self.assertEqual(self._records(), [])

    def test_rolling_window_does_not_relog_same_state(self):
        self._kline("BBB", lambda i: 10.0)
        for start in range(5):  # kline 一年窗的起始日每天前移
            self._kline("AAA", lambda i: 9.9 if i < 150 else 10.0, start=start)
            self._run()
        self.assertEqual(len(self._records()), 1)

    def test_new_dividend_is_logged_again(self):
        self._kline("BBB", lambda i: 10.0)
        self._kline("AAA", lambda i: 9.9 if i < 150 else 10.0)
        self._run()
        self._kline("AAA", lambda i: 9.8 if i < 150 else 9.9 if i < 180 else 10.0)
        self._run()
        self.assertEqual([r["date_to"] for r in self._records()],
                         [DAYS[149], DAYS[149], DAYS[179]])

    def test_history_correction_still_logged_in_full(self):
        self._kline("AAA", lambda i: 10.5, start=199, close=10.5)
        self._kline("BBB", lambda i: 10.0)
        self._run()
        rec, = self._records()
        self.assertEqual((rec["mode"], rec["cols"], rec["old"][4], rec["new"][4]),
                         ("history_correction", ["close", "adj_close"], 10.0, 10.5))

    def _stored(self, sym):
        doc = json.loads((self.prices / "us" / "2026.json").read_text(encoding="utf-8"))
        return doc["stocks"][sym]

    def _set_stored(self, sym, row):
        path = self.prices / "us" / "2026.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["stocks"][sym] = [row if r[0] == row[0] else r for r in doc["stocks"][sym]]
        path.write_text(json.dumps(doc), encoding="utf-8")

    def test_close_correction_moves_adj_close_by_same_ratio(self):
        day = DAYS[199]
        for stored_adj, expected in ((10.0, 10.5), (9.0, 9.45), (None, 10.5)):
            with self.subTest(stored_adj):
                self._set_stored("AAA", [day, 10.0, 11.0, 9.0, 10.0, 1000, stored_adj])
                self._kline("AAA", lambda i: 10.5, start=199, close=10.5)
                self._kline("BBB", lambda i: 10.0)
                self._run()
                row = self._stored("AAA")[-1]
                self.assertEqual(row[4], 10.5)
                if stored_adj is None:
                    self.assertIsNone(row[6])  # 既有缺值不自行補造
                else:
                    self.assertAlmostEqual(row[6], expected)

    def test_past_correction_that_missed_adj_close_is_repaired_once(self):
        day = DAYS[150]
        self._set_stored("AAA", [day, 10.0, 11.0, 9.0, 10.5, 1000, 10.0])
        self.audit.mkdir(parents=True)
        (self.audit / "corrections_us.jsonl").write_text(json.dumps({
            "mode": "history_correction", "sym": "AAA", "date": day, "cols": ["close"],
            "old": [day, 10.0, 11.0, 9.0, 10.0, 1000, 10.0],
            "new": [day, 10.0, 11.0, 9.0, 10.5, 1000, 10.0]}) + "\n", encoding="utf-8")
        # 之後又除息：來源比例已非 1，仍須補回既有口徑（adj == close）
        self._dump("data/us/kline/AAA.json", {"rows": [[day, 10.0, 11.0, 9.0, 10.5, 1000, 10.29]]})
        self._kline("BBB", lambda i: 10.0)
        self.assertEqual(self._run()["updated"], 1)
        self.assertEqual(self._stored("AAA")[150][6], 10.5)
        self.assertEqual(self._run()["updated"], 0)

    def test_unfinished_trading_day_is_not_stored(self):
        import pandas as pd
        df = pd.DataFrame({k: [10.0, 10.0] for k in
                           ("Open", "High", "Low", "Close", "Volume", "Adj Close")},
                          index=pd.to_datetime(["2026-12-15", "2026-12-16"]))
        rows, _ = fetch_us_kline._build_rows(df, [], "2026-12-15")
        self.assertEqual([r[0] for r in rows], ["2026-12-15"])

    def test_old_file_untouched_and_new_records_go_to_monthly_file(self):
        self.audit.mkdir(parents=True)
        old = self.audit / "corrections_us.jsonl"
        old.write_text('{"mode":"adj_close_drift","sym":"AAA"}\n', encoding="utf-8")
        before = old.read_bytes()
        self._kline("AAA", lambda i: 9.9)
        self._kline("BBB", lambda i: 10.0)
        self._run()
        self.assertEqual(old.read_bytes(), before)
        new, = self.audit.glob("corrections_us-*.jsonl")
        self.assertRegex(new.name, r"^corrections_us-\d{4}-\d{2}\.jsonl$")

    def test_file_rolls_over_at_size_cap(self):
        for sym in ("AAA", "BBB"):  # 每天比例都不同 → 每列各一段（最壞情況）
            self._kline(sym, lambda i: 9.0 + i * 0.001)
        with mock.patch.object(ap, "AUDIT_FILE_MAX_BYTES", 20_000):
            logged = self._run()["adj_close_diffs_logged"]
            again = self._run()  # 去重須涵蓋所有分檔
        files = list(self.audit.glob("corrections_us-*.jsonl"))
        self.assertGreater(len(files), 2)
        self.assertLess(max(f.stat().st_size for f in files), 20_000 + 1_000)
        self.assertEqual(len(self._records()), logged)
        self.assertEqual(again["adj_close_diffs_logged"], 0)

    def test_corrupt_audit_file_aborts_before_any_write(self):
        self._kline("AAA", lambda i: 9.9, close=10.5)
        self._kline("BBB", lambda i: 10.0)
        self.audit.mkdir(parents=True)
        year = self.prices / "us" / "2026.json"
        before = year.read_bytes()
        for name in ("corrections_us.jsonl", "corrections_us-2026-01.jsonl"):
            with self.subTest(name):
                bad = self.audit / name
                bad.write_text("{broken\n", encoding="utf-8")
                result = ap.run("us")
                self.assertEqual(result["outcome"], "failed")
                self.assertIn(name, result["check_errors"][0])
                self.assertEqual(year.read_bytes(), before)
                bad.unlink()

    def test_gzipped_old_file_is_still_read_for_dedup(self):
        self._kline("AAA", lambda i: 9.9 if i < 150 else 10.0)
        self._kline("BBB", lambda i: 10.0)
        self.assertEqual(self._run()["adj_close_diffs_logged"], 1)
        month, = self.audit.glob("corrections_us-*.jsonl")
        with gzip.open(self.audit / "corrections_us.jsonl.gz", "wb") as f:
            f.write(month.read_bytes())
        month.unlink()
        self.assertEqual(self._run()["adj_close_diffs_logged"], 0)

    def test_null_adj_close_in_prices_is_logged_without_crash(self):
        segments, noise = ap.summarize_adj_drift([
            {"sym": "AAA", "date": d, "existing_value": None, "source_value": 9.0,
             "source_file": "x"} for d in DAYS[:3]])
        self.assertEqual(noise, 0)
        self.assertEqual([(s["rows"], s["ratio"]) for s in segments], [(3, None)])

    def test_us_push_list_covers_rotated_files(self):
        wf = Path(ROOT, ".github", "workflows", "daily-update.yml").read_text(encoding="utf-8")
        push = re.search(r"ci_commit_push\.sh \"data: 美股個股更新.*", wf).group(0)
        self.assertRegex(push, r" data/tmp/prices_audit/(?=['\s])")


class PagesPayloadTests(unittest.TestCase):
    def test_unused_data_is_not_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, out = Path(tmp, "repo").resolve(), Path(tmp, "site").resolve()
            for rel in ("index.html", "app.webmanifest", "assets/css/mklab-theme.css", "assets/js/mklab-core.js", "assets/js/table-views.js",
                        "data/stocks.json", "data/us/tmp/keep.json", "data/kline/2330.json",
                        "data/prices/us/2026.json",
                        "data/us/kline/AAPL.json", "data/raw/official/x.json",
                        "data/tmp/prices_audit/corrections_us.jsonl"):
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}", encoding="utf-8")
            (root / "data/history").mkdir()
            (root / "data/history/20261218.json").write_text(json.dumps({"stocks": [{"stock_id": "2330", "volume": 5000.0}]}), encoding="utf-8")
            (root / "data/reference").mkdir()
            (root / "data/reference/official-volume-supplement.json").write_text(
                json.dumps({"dates": ["2026-12-17", "2026-12-18"], "stocks": {"2330": [3000, 1]}}), encoding="utf-8")
            (root / "data/kline/2330.json").write_text(json.dumps({"rows": [
                [d, 1, 2, 1, 2] for d in ("2026-12-16", "2026-12-17", "2026-12-18")]}), encoding="utf-8")
            def bar(day, close):
                return [day, close, close, close, close, 1, close]
            (root / "data/prices/us/2025.json").write_text(json.dumps({"stocks": {
                "AAPL": [bar("2025-12-30", 100), bar("2025-12-31", 101)], "SPLT": [bar("2025-12-31", 400)]}}), encoding="utf-8")
            (root / "data/prices/us/2026.json").write_text(json.dumps({"stocks": {
                "AAPL": [bar("2026-01-05", 103), bar("2026-01-02", 102), bar("2026-01-05", 103)],
                "SPLT": [bar("2026-01-02", 101)]}}), encoding="utf-8")
            for sym in ("AAPL", "SPLT"):
                (root / f"data/us/kline/{sym}.json").write_text(json.dumps({"rows": [bar("2026-01-02", 1)]}), encoding="utf-8")
            (root / "mklab-stock-status.html").write_text("assets/admin-auth.json", encoding="utf-8")
            with mock.patch.object(build_pages, "ROOT", root), \
                    mock.patch.object(build_pages, "OUTPUT", out), \
                    mock.patch.object(build_pages, "ITERATIONS", 1), \
                    mock.patch.dict(os.environ, {"ADMIN_PASSWORD": "fixture-password"}):
                build_pages.main()
            for rel in build_pages.UNPUBLISHED_DATA:
                self.assertFalse((out / rel).exists(), rel)
            closes = {s: json.loads((out / f"data/us/ohlc/{s}.json").read_text(encoding="utf-8"))["rows"] for s in ("AAPL", "SPLT")}
            self.assertEqual(closes["AAPL"], [[d, c, c, c, c, 1] for d, c in (("2025-12-30", 100), ("2025-12-31", 101), ("2026-01-02", 102), ("2026-01-05", 103))],
                             "跨年度合併、排序並去除重複日期")
            self.assertEqual(closes["SPLT"], [["2026-01-02", 101, 101, 101, 101, 1]], "未還原的分割前價格不得混入")
            self.assertEqual([r[5] for r in json.loads((out / "data/kline/2330.json").read_text(encoding="utf-8"))["rows"]],
                             [None, 3000, 5000], "成交量以快照優先，缺的取官方補充檔，都沒有為 null")
            self.assertTrue((out / "data/kline/2330.json").is_file())
            self.assertTrue((out / "data" / "stocks.json").is_file())
            self.assertTrue((out / "data" / "us" / "tmp" / "keep.json").is_file())

    def test_pages_are_installable(self):
        """每一頁都要能加到手機主畫面：引用設定檔，設定檔列的圖示存在。"""
        manifest = json.loads(Path(ROOT, "app.webmanifest").read_text(encoding="utf-8"))
        for icon in manifest["icons"]:
            self.assertTrue(Path(ROOT, icon["src"]).is_file(), icon["src"])
        for page in Path(ROOT).glob("*.html"):
            text = page.read_text(encoding="utf-8")
            self.assertIn('<link rel="manifest" href="app.webmanifest">', text, page.name)
            self.assertIn('href="assets/icons/apple-touch-icon.png"', text, page.name)

    def test_admin_password_is_optional(self):
        """未設定或過短的 ADMIN_PASSWORD 只停用下載區，不得中斷建置。"""
        for password in ("", "short"):
            self.assertEqual(build_pages.build_admin_auth(password), {"enabled": False})
        with mock.patch.object(build_pages, "ITERATIONS", 1):
            auth = build_pages.build_admin_auth("fixture-password")
        self.assertEqual(len(auth["verifier"]), 64)
        self.assertNotIn("enabled", auth)

    def test_no_page_reads_unpublished_data(self):
        """頁面若開始讀取未發布的資料，這裡先失敗，避免上線後才 404。"""
        dirs = "|".join(re.escape(d.removeprefix("data/")) for d in build_pages.UNPUBLISHED_DATA)
        # 只比對以未發布目錄開頭的路徑；'/history/' 這種接在 data/{領域} 後面的個股檔是有發布的
        pattern = re.compile(r"""['"`](?:(?:\.{1,2}/)*)(?:data/)?(?:%s)/""" % dirs)
        files = [*Path(ROOT).glob("*.html"), *Path(ROOT, "assets").rglob("*.js")]
        self.assertGreater(len(files), 10)
        hits = [f.name for f in files if pattern.search(f.read_text(encoding="utf-8"))]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
