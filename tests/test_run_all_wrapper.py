#!/usr/bin/env python3
"""run_all wrapper 回歸測試：SystemExit 語意與 skip 單次執行取得。

驗證（PR #110 最小補強）：
- SystemExit(0)：檔案層級 PASS
- SystemExit(1)：FAIL（不得判 PASS）
- SystemExit("錯誤訊息")：FAIL 且錯誤訊息保留可追查（不得轉成 exit 0）
- unittest 正常 PASS/FAIL 計數正確
- skip 案例名稱+原因由同一次執行取得（slipTest 與 @skip 皆然）
所有情境以暫存檔實跑 run_all.run_one，不修改正式測試與資料。
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TESTS_DIR)
import run_all  # noqa: E402
from _checks import Harness  # noqa: E402


def run_one_on(code):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "probe_case.py")
        with open(p, "w", encoding="utf-8") as f:
            f.write(code)
        return run_all.run_one(p, timeout=60)


NORMAL_PASS = """
import unittest
class T(unittest.TestCase):
    def test_ok(self):
        self.assertTrue(True)
if __name__ == "__main__":
    unittest.main()
"""

NORMAL_FAIL = NORMAL_PASS.replace("assertTrue(True)", "assertTrue(False)")

EXIT_1_TOPLEVEL = """
import sys, unittest
sys.exit(1)
class T(unittest.TestCase):
    def test_ok(self):
        self.assertTrue(True)
if __name__ == "__main__":
    unittest.main()
"""

EXIT_MSG_TOPLEVEL = """
import sys, unittest
sys.exit("錯誤訊息：模擬啟動失敗")
class T(unittest.TestCase):
    def test_ok(self):
        self.assertTrue(True)
if __name__ == "__main__":
    unittest.main()
"""

EXIT_0_MAIN = """
import sys, unittest
class T(unittest.TestCase):
    def test_ok(self):
        self.assertTrue(True)
if __name__ == "__main__":
    sys.exit(0)
"""

SKIP_CASES = """
import unittest
class T(unittest.TestCase):
    def test_runs(self):
        self.assertTrue(True)
    def test_skip_condition(self):
        self.skipTest("理由：缺少資料")
    @unittest.skip("理由：停用展示")
    def test_skip_decorator(self):
        self.fail("不應執行")
if __name__ == "__main__":
    unittest.main()
"""


class WrapperSystemExitTests(unittest.TestCase):
    def test_unittest_pass(self):
        status, _, _, case = run_one_on(NORMAL_PASS)
        self.assertEqual(status, "PASS")
        self.assertTrue(case["known"])
        self.assertEqual(case["ran"], 1)
        self.assertEqual(case["skipped"], 0)

    def test_unittest_fail_is_fail(self):
        status, _, _, case = run_one_on(NORMAL_FAIL)
        self.assertEqual(status, "FAIL")
        self.assertEqual(case["ran"], 1)

    def test_systemexit_1_not_pass(self):
        status, _, _, _ = run_one_on(EXIT_1_TOPLEVEL)
        self.assertEqual(status, "FAIL")

    def test_systemexit_message_not_pass_and_traceable(self):
        status, _, note, _ = run_one_on(EXIT_MSG_TOPLEVEL)
        self.assertEqual(status, "FAIL")
        self.assertIn("錯誤訊息：模擬啟動失敗", note)

    def test_systemexit_0_pass(self):
        status, _, _, _ = run_one_on(EXIT_0_MAIN)
        self.assertEqual(status, "PASS")

    def test_skip_names_single_run(self):
        status, _, _, case = run_one_on(SKIP_CASES)
        self.assertEqual(status, "PASS")
        self.assertEqual(case["ran"], 3)
        self.assertEqual(case["skipped"], 2)
        joined = "\n".join(case["skip_names"] or [])
        self.assertIn("test_skip_condition", joined)
        self.assertIn("理由：缺少資料", joined)
        self.assertIn("test_skip_decorator", joined)
        self.assertIn("理由：停用展示", joined)


class ParallelRunTests(unittest.TestCase):
    def _main(self, sources, *argv):
        with tempfile.TemporaryDirectory() as d:
            for name, code in sources.items():
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(code)
            out = io.StringIO()
            with mock.patch.object(run_all, "TESTS_DIR", d), mock.patch.object(sys, "argv", ["run_all.py", *argv]), \
                    contextlib.redirect_stdout(out):
                return run_all.main(), out.getvalue()

    def test_one_failure_fails_run_and_order_is_stable(self):
        slow = "import time\ntime.sleep(0.5)\n"
        for jobs in ("1", "4"):
            rc, out = self._main({"test_a.py": slow, "test_b.py": NORMAL_FAIL, "test_c.py": NORMAL_PASS}, "--jobs", jobs)
            self.assertEqual(rc, 1)
            self.assertIn("檔案 PASS 2  FAIL 1", out)
            self.assertLess(out.index("test_a.py"), out.index("test_b.py"))
            self.assertLess(out.index("test_b.py"), out.index("test_c.py"))

    def test_timeout_and_no_match_fail(self):
        rc, out = self._main({"test_a.py": "import time\ntime.sleep(30)\n", "test_b.py": NORMAL_PASS}, "--timeout", "1")
        self.assertEqual(rc, 1)
        self.assertIn("TIMEOUT 1", out)
        self.assertEqual(self._main({"test_a.py": NORMAL_PASS}, "--only", "zzz")[0], 1)
        self.assertEqual(self._main({})[0], 1)


class HarnessTests(unittest.TestCase):
    """_checks.Harness 自身行為（PR-5 最小補強）：exit code、extend、邊界值穩定。"""

    def _report(self, h):
        s = io.StringIO()
        return h.report(stream=s), s.getvalue()

    def test_pass_exit0(self):
        h = Harness()
        h.check("a", True)
        rc, out = self._report(h)
        self.assertEqual(rc, 0)
        self.assertIn("合計 1 項，PASS 1，FAIL 0", out)

    def test_fail_exit1_and_detail_preserved(self):
        h = Harness()
        h.check("a", False, "壞掉了")
        rc, out = self._report(h)
        self.assertEqual(rc, 1)
        self.assertIn("壞掉了", out)
        self.assertIn("FAIL 1", out)

    def test_empty_no_exception_exit0(self):
        rc, out = self._report(Harness())
        self.assertEqual(rc, 0)
        self.assertIn("合計 0 項，PASS 0，FAIL 0", out)

    def test_nonstring_and_none_stable(self):
        h = Harness()
        h.check(None, True, None)
        h.check("n", 1, 12345)
        h.check("", 0, "")
        rc, out = self._report(h)  # 不得崩潰
        self.assertEqual(rc, 1)  # 第三項 0 → FAIL
        self.assertEqual(len(h.results), 3)
        self.assertTrue(all(isinstance(n, str) and isinstance(d, str)
                            for n, _, d in h.results))

    def test_extend_triples_preserves_order_and_counts(self):
        h = Harness()
        h.extend([("x", False, "d1"), ("y", True, "d2"), ("z", True, "")])
        self.assertEqual([n for n, _, _ in h.results], ["x", "y", "z"])
        self.assertEqual([ok for _, ok, _ in h.results], [False, True, True])
        rc, _ = self._report(h)
        self.assertEqual(rc, 1)

    def test_extend_pairs_accepted_no_crash(self):
        # 子 runner 只回 (name, ok) 二元組時不得崩潰或遺漏
        h = Harness()
        h.extend([("p", True), ("q", False)])
        h.extend((str(i), i % 2 == 0) for i in range(3))  # generator 亦可
        self.assertEqual(len(h.results), 5)
        self.assertEqual(h.results[0], ("p", True, ""))
        self.assertEqual(h.results[1], ("q", False, ""))


# ============================================================
# 重試分類（原 test_retry_classifier.py）
# ============================================================

import importlib.util
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "..", "scripts", "retry_classifier.py")
SPEC = importlib.util.spec_from_file_location("retry_classifier", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RetryClassifierTests(unittest.TestCase):
    def test_connection_reset_is_transient(self):
        self.assertEqual(MODULE.classify("ConnectionResetError: connection reset"), "TRANSIENT")

    def test_read_timeout_is_transient(self):
        self.assertEqual(MODULE.classify("requests.exceptions.ReadTimeout: timed out"), "TRANSIENT")

    def test_dns_temporary_failure_is_transient(self):
        self.assertEqual(MODULE.classify("Temporary failure in name resolution"), "TRANSIENT")

    def test_http_503_is_transient(self):
        self.assertEqual(MODULE.classify("HTTPError: 503"), "TRANSIENT")

    def test_http_429_is_transient(self):
        self.assertEqual(MODULE.classify("HTTP 429 rate limit"), "TRANSIENT")

    def test_json_decode_vetoes_retry(self):
        self.assertEqual(MODULE.classify("HTTP 503 then JSONDecodeError: invalid JSON"), "NON_RETRYABLE")

    def test_schema_vetoes_retry(self):
        self.assertEqual(MODULE.classify("Schema validation failed"), "NON_RETRYABLE")

    def test_qa_vetoes_retry(self):
        self.assertEqual(MODULE.classify("Quality Gate failed"), "NON_RETRYABLE")

    def test_programming_error_vetoes_retry(self):
        self.assertEqual(MODULE.classify("TypeError: bad operand"), "NON_RETRYABLE")

    def test_auth_error_not_retryable(self):
        self.assertEqual(MODULE.classify("HTTPError: 403"), "NON_RETRYABLE")

    def test_unknown_exception_vetoes_transient_marker(self):
        self.assertEqual(
            MODULE.classify("HTTPError: 503\\nValueError: malformed response"),
            "NON_RETRYABLE")

    def test_unknown_error_fails_closed(self):
        self.assertEqual(MODULE.classify("worker exited with code 1"), "UNKNOWN")

    def test_decode_github_zip_job_logs(self):
        with tempfile.TemporaryDirectory() as td:
            raw = os.path.join(td, "job.zip")
            output = os.path.join(td, "job.log")
            with zipfile.ZipFile(raw, "w") as archive:
                archive.writestr("2_build.txt", "ReadTimeout: timed out")
                archive.writestr("1_setup.txt", "setup complete")
                archive.writestr("ignored.bin", b"not a text log")
            decoded = MODULE.decode_job_log(raw, output)
            self.assertEqual(decoded, "setup complete\nReadTimeout: timed out")
            self.assertEqual(open(output, encoding="utf-8").read(), decoded)

    def test_decode_plain_text_job_log(self):
        with tempfile.TemporaryDirectory() as td:
            raw = os.path.join(td, "job.raw")
            output = os.path.join(td, "job.log")
            with open(raw, "w", encoding="utf-8") as f:
                f.write("ConnectionResetError: reset")
            self.assertEqual(
                MODULE.decode_job_log(raw, output),
                "ConnectionResetError: reset",
            )

    def test_decode_empty_job_log_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            raw = os.path.join(td, "empty.raw")
            output = os.path.join(td, "job.log")
            open(raw, "wb").close()
            with self.assertRaises(ValueError):
                MODULE.decode_job_log(raw, output)

    def test_empty_log_fails_closed(self):
        self.assertEqual(MODULE.classify(""), "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
