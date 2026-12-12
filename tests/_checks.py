"""統一的 CHECK 式測試框架。

取代各檔自行維護的 results 清單、check() 定義與輸出段落。所有 CHECK 型測試都應：

    import sys
    from _checks import Harness

    H = Harness()
    H.check("名稱", 條件, "細節（失敗時會印出）")
    ...
    sys.exit(H.report())

輸出格式固定（run_all.py 與人工閱讀都依此）：
    PASS  名稱  細節
    FAIL  名稱  細節
    合計 N 項，PASS x，FAIL y
結束碼：全部通過為 0，否則 1。

執行環境：測試檔位於 tests/，直接 `python3 tests/xxx.py` 時 sys.path[0] 即為 tests/，可 `from _checks import Harness`。
"""


class Harness:
    def __init__(self):
        self.results = []  # (name, ok: bool, detail: str)

    def check(self, name, ok, detail=""):
        ok = bool(ok)
        self.results.append((str(name), ok, str(detail)))
        return ok

    def extend(self, items):
        """接受 (name, ok, detail) 三元組、或 (name, ok) 二元組（detail 預設空字串）。

        子 runner 常只回 (name, ok)；兩種形狀都必須完整收錄，不得遺漏或崩潰。"""
        for item in items:
            name, ok, *rest = item
            self.check(name, ok, rest[0] if rest else "")

    def add_testcases(self, classes):
        """把 unittest.TestCase 類別併入本框架：每個測試方法記為一項 check。

        用於「CHECK 檔吸收 unittest 檔」的整併：不需改寫 unittest 內容，項目數與原本的
        test 方法數一一對應，名稱為 `類別名.方法名`。失敗細節取自 traceback 的最後一行。

        unittest 語意支援範圍（明確定義，不得默默誤判；以探針測試驗證）：
        - setUp / tearDown / addCleanup / subTest：由 test.run() 原生處理；
          subTest 多項失敗時 detail 列出全部失敗行（截斷至 200 字並註明總數）。
        - setUpClass / tearDownClass：逐測 run() 不觸發 class fixtures，故由本方法
          每類別顯式呼叫一次。setUpClass 失敗 → 該類全部方法 FAIL（標示未執行）且
          不呼叫 tearDownClass；tearDownClass 自身失敗 → 額外記一項
          `類別.tearDownClass` FAIL（僅此錯誤路徑項目數 +1）。
        - skip / expectedFailure / unexpectedSuccess：本框架只有 PASS/FAIL 兩態，
          未真正執行的項目絕不記 PASS——一律 FAIL 並在 detail 標示 SKIP /
          EXPECTED FAILURE / UNEXPECTED SUCCESS（含 skip 原因），計入 FAIL 數。
        """
        import traceback
        import unittest

        def _flatten(suite):
            for item in suite:
                if isinstance(item, unittest.TestSuite):
                    yield from _flatten(item)
                else:
                    yield item

        def _last_line(tb_text):
            lines = tb_text.strip().splitlines()
            return lines[-1][:200] if lines else ""

        for cls in classes:
            suite = unittest.defaultTestLoader.loadTestsFromTestCase(cls)
            tests = list(_flatten(suite))
            setup_err = None
            setup_cls = getattr(cls, "setUpClass", None)
            if tests and callable(setup_cls):
                try:
                    setup_cls()
                except Exception:
                    setup_err = _last_line(traceback.format_exc())
            if setup_err is not None:
                for test in tests:
                    self.check(f"{cls.__name__}.{test._testMethodName}", False,
                               f"setUpClass 失敗，全部方法未執行：{setup_err}")
                continue
            try:
                for test in tests:
                    result = unittest.TestResult()
                    test.run(result)
                    name = f"{cls.__name__}.{test._testMethodName}"
                    if result.errors:
                        detail = _last_line(result.errors[0][1])
                        if len(result.errors) > 1:
                            detail += f"（共 {len(result.errors)} 項 error）"
                        self.check(name, False, detail)
                    elif result.failures:
                        lines = [_last_line(tb) for _, tb in result.failures]
                        detail = "；".join(lines)
                        if len(lines) > 1:
                            detail += f"（共 {len(lines)} 項失敗，含 subtest）"
                        self.check(name, False, detail[:200])
                    elif result.skipped:
                        self.check(name, False, f"SKIP（未執行）：{result.skipped[0][1]}")
                    elif result.unexpectedSuccesses:
                        self.check(name, False, "UNEXPECTED SUCCESS（預期失敗卻通過）")
                    elif result.expectedFailures:
                        self.check(name, False, "EXPECTED FAILURE（預期失敗，非 PASS）")
                    else:
                        self.check(name, True, "")
            finally:
                teardown_cls = getattr(cls, "tearDownClass", None)
                if callable(teardown_cls):
                    try:
                        teardown_cls()
                    except Exception:
                        self.check(f"{cls.__name__}.tearDownClass", False,
                                   _last_line(traceback.format_exc()))

    @property
    def failed(self):
        return [r for r in self.results if not r[1]]

    def report(self, stream=None):
        import sys
        out = stream or sys.stdout
        if self.results:
            w = max(len(n) for n, _, _ in self.results)
            for name, ok, detail in self.results:
                tag = "PASS" if ok else "FAIL"
                print(f"{tag}  {name.ljust(w)}  {detail}", file=out)
        fails = self.failed
        print(f"\n合計 {len(self.results)} 項，PASS {len(self.results) - len(fails)}，FAIL {len(fails)}", file=out)
        return 1 if fails else 0
