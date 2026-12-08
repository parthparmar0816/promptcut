"""Tests for per-field comparison rule inference."""

import json

from tokendiff.fieldspec import infer
from tokendiff.models import FieldRule


def test_all_numeric_field_becomes_numeric_with_tolerance() -> None:
    spec = infer(['{"total": 1.5}', '{"total": 2.0}'])
    assert spec.rule_for("total") is FieldRule.NUMERIC and spec.tolerances["total"] == 0.01


def test_iso_timestamp_field_is_ignored() -> None:
    spec = infer(['{"ts": "2026-01-01T00:00:00Z"}', '{"ts": "2026-02-02T03:04:05Z"}'])
    assert spec.rule_for("ts") is FieldRule.IGNORE


def test_uuid_field_is_ignored() -> None:
    spec = infer([
        '{"id": "123e4567-e89b-12d3-a456-426614174000"}',
        '{"id": "9b2f1c3e-0a4d-4e5f-8a6b-7c8d9e0f1a2b"}',
    ])
    assert spec.rule_for("id") is FieldRule.IGNORE


def test_long_prose_field_is_text() -> None:
    spec = infer([json.dumps({"notes": "a " * 60}), json.dumps({"notes": "b " * 60})])
    assert spec.rules["notes"] is FieldRule.TEXT


def test_short_strings_are_exact() -> None:
    spec = infer(['{"status": "ok"}', '{"status": "failed"}'])
    assert spec.rules["status"] is FieldRule.EXACT


def test_gujarati_length_is_codepoints_not_bytes() -> None:
    # 20 codepoints is ~60 UTF-8 bytes, which would wrongly read as prose.
    value = "ગુજરાતી" * 3
    spec = infer([json.dumps({"city": value}, ensure_ascii=False)])
    assert spec.rules["city"] is FieldRule.EXACT


def test_non_json_outputs_yield_empty_spec() -> None:
    assert infer(["plain text", "more text"]).rules == {}


def test_malformed_outputs_are_skipped() -> None:
    spec = infer(["not json", '{"total": 3}', '{"total": 4'])
    assert spec.rules == {"total": FieldRule.NUMERIC}


def test_mixed_types_fall_back_to_exact() -> None:
    spec = infer(['{"v": 1}', '{"v": "one"}'])
    assert spec.rules["v"] is FieldRule.EXACT


def test_bool_is_not_numeric() -> None:
    spec = infer(['{"ok": true}', '{"ok": false}'])
    assert spec.rules["ok"] is FieldRule.EXACT


def test_only_top_level_objects_contribute_and_order_is_empty() -> None:
    spec = infer(["[1, 2]", '{"a": "x"}'])
    assert spec.rules == {"a": FieldRule.EXACT} and spec.order_significant == set()
