"""R4-A experimental in-process Rust adapter; never imported by production jobs."""
from __future__ import annotations

import ctypes
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills" / "data"))
import compute_indicators as ci  # noqa: E402

FIELDS = (
    "ma5", "ma10", "ma20", "ma30", "rsi14",
    "macd_dif", "macd_dea", "macd_hist", "kd_k", "kd_d",
)
DEFAULT_LIBRARY = (
    ROOT / "benchmarks" / "rust" / "compute-periods" / "target" / "release"
    / ("compute_periods_bench.dll" if os.name == "nt" else
       "libcompute_periods_bench.dylib" if sys.platform == "darwin" else
       "libcompute_periods_bench.so")
)


def python_core(rows):
    closes = [r[4] for r in rows]
    highs = [r[2] for r in rows]
    lows = [r[3] for r in rows]
    dif, dea, hist = ci.calc_macd(closes)
    k, d = ci.calc_kd(highs, lows, closes, 9)
    return {
        "ma5": ci.sma(closes, 5), "ma10": ci.sma(closes, 10),
        "ma20": ci.sma(closes, 20), "ma30": ci.sma(closes, 30),
        "rsi14": ci.calc_rsi(closes, 14),
        "macd_dif": dif, "macd_dea": dea, "macd_hist": hist,
        "kd_k": k, "kd_d": d,
    }


def _load_native(path):
    lib = ctypes.CDLL(str(path))
    fn = lib.mklab_indicators_compute
    double_ptr = ctypes.POINTER(ctypes.c_double)
    fn.argtypes = [double_ptr, double_ptr, double_ptr, ctypes.c_size_t, double_ptr]
    fn.restype = ctypes.c_int

    def call(rows):
        closes = [float(r[4]) for r in rows]
        highs = [float(r[2]) for r in rows]
        lows = [float(r[3]) for r in rows]
        # ctypes needs valid aligned pointers even for a zero-length slice.
        n = len(closes)
        array_type = ctypes.c_double * max(1, n)
        c_arr = array_type(*(closes or [0.0]))
        h_arr = array_type(*(highs or [0.0]))
        l_arr = array_type(*(lows or [0.0]))
        out = (ctypes.c_double * len(FIELDS))()
        status = fn(c_arr, h_arr, l_arr, n, out)
        if status != 0:
            raise RuntimeError(f"Rust numeric core returned status={status}")
        values = {}
        for key, value in zip(FIELDS, out):
            values[key] = None if math.isnan(value) else float(value)
        return values
    return call


class IndicatorAdapter:
    """Use Rust only when available and exactly equal to the Python oracle."""

    def __init__(self, library_path=None, native=None):
        self.backend = "python"
        self.fallback_reason = None
        self._native = native
        if self._native is None:
            path = Path(library_path) if library_path else DEFAULT_LIBRARY
            try:
                if not path.is_file():
                    raise FileNotFoundError(str(path))
                self._native = _load_native(path)
            except Exception as exc:  # optional native component must never be required
                self.fallback_reason = f"Rust unavailable: {type(exc).__name__}: {exc}"

    def compute(self, rows):
        expected = python_core(rows)
        if self._native is None:
            self.backend = "python"
            return expected
        try:
            candidate = self._native(rows)
            if set(candidate) != set(FIELDS) or candidate != expected:
                raise ValueError("Rust/Python output parity mismatch")
            self.backend = "rust"
            self.fallback_reason = None
            return candidate
        except Exception as exc:
            self.backend = "python"
            self.fallback_reason = f"Rust fallback: {type(exc).__name__}: {exc}"
            return expected
