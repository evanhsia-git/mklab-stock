"""共用測試輔助：repo 路徑、模組載入。

所有測試檔應以此取得路徑，不再各自寫 sys.path 與 /root 絕對路徑。
匯入方式：測試檔位於 tests/，可直接 `import _helpers`（執行 python3 tests/xxx.py 時
sys.path[0] 即為 tests/）。
"""
import importlib.util
import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS_DIR)
FIXTURES = os.path.join(TESTS_DIR, "fixtures")
DATA = os.path.join(ROOT, "data")


def ensure_on_path(*rel_dirs):
    """把 repo 內的目錄加入 sys.path（rel_dirs 相對於 ROOT）。重複呼叫安全。"""
    for rel in rel_dirs:
        p = os.path.join(ROOT, rel)
        if p not in sys.path:
            sys.path.insert(0, p)


def load_module(rel_path, name=None):
    """以檔案路徑載入 repo 內的模組（rel_path 相對於 ROOT），回傳模組物件。"""
    path = os.path.join(ROOT, rel_path)
    mod_name = name or os.path.splitext(os.path.basename(path))[0]
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    # 先註冊再執行：模組內若用 dataclass / 延遲匯入需能以名稱反查自身
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod
