"""R4-A tests for optional Rust loading, parity, and Python downgrade."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from rust_indicator_adapter import IndicatorAdapter, python_core, DEFAULT_LIBRARY
from compute_indicators_bench import load_datasets


class RustIndicatorAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.datasets, _ = load_datasets()

    def test_compiled_rust_matches_python_for_all_fixed_datasets(self):
        if not DEFAULT_LIBRARY.is_file():
            self.skipTest("Rust cdylib was not built")
        adapter = IndicatorAdapter()
        for rows in self.datasets.values():
            expected = python_core(rows)
            self.assertEqual(adapter.compute(rows), expected)
            self.assertEqual(adapter.backend, "rust")

    def test_missing_library_falls_back_to_python(self):
        adapter = IndicatorAdapter(library_path=ROOT / "missing-rust-library.so")
        rows = next(iter(self.datasets.values()))
        self.assertEqual(adapter.compute(rows), python_core(rows))
        self.assertEqual(adapter.backend, "python")
        self.assertIn("Rust unavailable", adapter.fallback_reason)

    def test_native_runtime_error_falls_back(self):
        def broken(_rows):
            raise RuntimeError("simulated native failure")
        adapter = IndicatorAdapter(native=broken)
        rows = next(iter(self.datasets.values()))
        self.assertEqual(adapter.compute(rows), python_core(rows))
        self.assertEqual(adapter.backend, "python")
        self.assertIn("simulated native failure", adapter.fallback_reason)

    def test_native_output_mismatch_falls_back(self):
        def wrong(_rows):
            return {key: 0 for key in (
                "ma5", "ma10", "ma20", "ma30", "rsi14",
                "macd_dif", "macd_dea", "macd_hist", "kd_k", "kd_d")}
        adapter = IndicatorAdapter(native=wrong)
        rows = next(iter(self.datasets.values()))
        self.assertEqual(adapter.compute(rows), python_core(rows))
        self.assertEqual(adapter.backend, "python")
        self.assertIn("parity mismatch", adapter.fallback_reason)


if __name__ == "__main__":
    unittest.main()
