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
