"""R4-C benchmark-only native-first adapter with one-time startup parity validation."""
from __future__ import annotations

from pathlib import Path
from rust_indicator_adapter import DEFAULT_LIBRARY, FIELDS, _load_native, python_core


class NativeFirstIndicatorAdapter:
    """Validate fixed regression fixtures once, then use Rust with Python fallback.

    This is an experiment only. Production modules do not import this class.
    """
    def __init__(self, library_path=None, native=None, validation_batches=()):
        self.backend = "python"
        self.fallback_reason = None
        self._native = native
        if self._native is None:
            path = Path(library_path) if library_path else DEFAULT_LIBRARY
            try:
                if not path.is_file():
                    raise FileNotFoundError(str(path))
                self._native = _load_native(path)
            except Exception as exc:
                self.fallback_reason = f"Rust unavailable: {type(exc).__name__}: {exc}"
        if self._native is not None:
            try:
                fixtures = list(validation_batches)
                if not fixtures:
                    raise ValueError("startup parity validation requires at least one fixture")
                for rows in fixtures:
                    expected = python_core(rows)
                    candidate = self._native(rows)
                    if set(candidate) != set(FIELDS) or candidate != expected:
                        raise ValueError("startup Rust/Python parity mismatch")
                self.backend = "rust"
            except Exception as exc:
                self._native = None
                self.backend = "python"
                self.fallback_reason = f"Startup validation fallback: {type(exc).__name__}: {exc}"

    def compute(self, rows):
        if self._native is None:
            self.backend = "python"
            return python_core(rows)
        try:
            candidate = self._native(rows)
            if set(candidate) != set(FIELDS):
                raise ValueError("Rust output field set mismatch")
            self.backend = "rust"
            return candidate
        except Exception as exc:
            self._native = None
            self.backend = "python"
            self.fallback_reason = f"Runtime fallback: {type(exc).__name__}: {exc}"
            return python_core(rows)
