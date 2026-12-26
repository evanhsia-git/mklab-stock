"""R4-C tests for one-time parity validation and native-first fallback."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from compute_indicators_bench import load_datasets
from rust_indicator_adapter import DEFAULT_LIBRARY, FIELDS, python_core
from rust_indicator_native_first_adapter import NativeFirstIndicatorAdapter


class NativeFirstAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.datasets, _ = load_datasets()
        cls.rows = list(cls.datasets.values())

    def test_compiled_native_first_matches_python_on_all_fixtures(self):
        if not DEFAULT_LIBRARY.is_file():
            self.skipTest("Rust cdylib was not built")
        adapter = NativeFirstIndicatorAdapter(validation_batches=self.rows)
        self.assertEqual(adapter.backend, "rust")
        for rows in self.rows:
            self.assertEqual(adapter.compute(rows), python_core(rows))
            self.assertEqual(adapter.backend, "rust")

    def test_startup_mismatch_disables_rust(self):
        def wrong(rows):
            value = python_core(rows)
            value["ma5"] = 123456.0
            return value
        adapter = NativeFirstIndicatorAdapter(native=wrong, validation_batches=self.rows)
        self.assertEqual(adapter.backend, "python")
        self.assertIn("parity mismatch", adapter.fallback_reason)
        self.assertEqual(adapter.compute(self.rows[0]), python_core(self.rows[0]))

    def test_runtime_error_falls_back_and_disables_rust(self):
        calls = {"count": 0}
        def fail_after_validation(rows):
            calls["count"] += 1
            if calls["count"] == 1:
                return python_core(rows)
            raise RuntimeError("simulated native runtime failure")
        adapter = NativeFirstIndicatorAdapter(native=fail_after_validation,
                                              validation_batches=[self.rows[0]])
        self.assertEqual(adapter.backend, "rust")
        self.assertEqual(adapter.compute(self.rows[1]), python_core(self.rows[1]))
        self.assertEqual(adapter.backend, "python")
        self.assertIn("simulated native runtime failure", adapter.fallback_reason)

    def test_missing_library_uses_python(self):
        adapter = NativeFirstIndicatorAdapter(
            library_path=ROOT / "missing-rust-native-first.so",
            validation_batches=self.rows)
        self.assertEqual(adapter.backend, "python")
        self.assertEqual(adapter.compute(self.rows[0]), python_core(self.rows[0]))


if __name__ == "__main__":
    unittest.main()
