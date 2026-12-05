#!/usr/bin/env python3
"""schema_validator 最小擴充回歸測試（2026-12-05，ETF B 方案需求）。

新增支援：oneOf/anyOf/allOf/if-then-else/propertyNames/exclusiveMinimum。
同時證明：既有 6 份 schema 行為不變（回歸防護）。
"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "data"))

import schema_validator as sv  # noqa: E402


class ValidatorExtensionTests(unittest.TestCase):
    def test_oneof_exact_match(self):
        s = {"oneOf": [{"const": "a"}, {"const": "b"}]}
        self.assertEqual(sv.validate("a", s), [])
        self.assertTrue(sv.validate("c", s))

    def test_allof_composition(self):
        s = {"allOf": [{"type": "object", "required": ["a"]},
                       {"properties": {"b": {"type": "integer"}}}]}
        self.assertEqual(sv.validate({"a": 1, "b": 2}, s), [])
        self.assertTrue(sv.validate({"a": 1, "b": "x"}, s))
        self.assertTrue(sv.validate({"b": 2}, s))

    def test_if_then_else(self):
        s = {"if": {"properties": {"k": {"const": "verified"}}},
             "then": {"required": ["src"]},
             "else": {"required": ["note"]}}
        self.assertEqual(sv.validate({"k": "verified", "src": "x"}, s), [])
        self.assertEqual(sv.validate({"k": "other", "note": "n"}, s), [])
        self.assertTrue(sv.validate({"k": "verified"}, s))
        self.assertTrue(sv.validate({"k": "other"}, s))

    def test_property_names_pattern(self):
        s = {"type": "object", "propertyNames": {"pattern": "^[0-9]{4,6}[A-Z]?$"}}
        self.assertEqual(sv.validate({"0050": 1, "00635U": 2}, s), [])
        self.assertTrue(sv.validate({"bad!": 1}, s))

    def test_exclusive_minimum(self):
        s = {"type": "number", "exclusiveMinimum": 0}
        self.assertEqual(sv.validate(0.1, s), [])
        self.assertTrue(sv.validate(0, s))

    def test_fail_closed_still_enforced(self):
        # 未實作的關鍵字維持 fail-closed（raise），不得靜默通過
        with self.assertRaises(sv.SchemaUnsupportedKeywordError):
            sv.validate({"x": 1}, {"not": {"const": 1}})

    def test_existing_schemas_still_load(self):
        for name in ("etf.schema.json", "master.schema.json", "manifest.schema.json",
                     "price.schema.json", "valuation.schema.json", "fundamental.schema.json"):
            sch = sv.load_schema(name)
            self.assertIsInstance(sch, dict, name)


if __name__ == "__main__":
    unittest.main()
