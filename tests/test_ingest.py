"""Tests for ingest: log loading, explicit column mapping and call definition validation."""

import csv
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from promptcut.ingest import AmbiguousSchema, Mapping, load, load_call_definition, normalize
from promptcut.models import Record

ROWS = [
    {"doc": "नमस्ते", "out": "એક"},
    {"doc": "b", "out": "two"},
]


def write_yaml(tmp_path: Path, **content: Any) -> Path:
    path = tmp_path / "call.yaml"
    path.write_text(yaml.safe_dump(content, allow_unicode=True), encoding="utf-8")
    return path


def test_load_reads_jsonl_csv_and_json_to_dicts(tmp_path: Path) -> None:
    jsonl = tmp_path / "log.jsonl"
    jsonl.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in ROWS) + "\n", encoding="utf-8"
    )
    csv_path = tmp_path / "log.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["doc", "out"])
        writer.writeheader()
        writer.writerows(ROWS)
    json_path = tmp_path / "log.json"
    json_path.write_text(json.dumps(ROWS, ensure_ascii=False), encoding="utf-8")

    assert load(jsonl) == load(csv_path) == load(json_path) == ROWS


def test_load_rejects_unknown_suffix_naming_it(tmp_path: Path) -> None:
    path = tmp_path / "log.xml"
    path.write_text("<a/>", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.xml"):
        load(path)


def test_normalize_without_mapping_raises_listing_columns() -> None:
    with pytest.raises(AmbiguousSchema) as e:
        normalize([{"a": 1, "b": 2, "c": 3}], None)
    assert set(e.value.columns) == {"a", "b", "c"}


def test_normalize_without_mapping_lists_columns_from_every_row() -> None:
    with pytest.raises(AmbiguousSchema) as e:
        normalize([{"a": 1}, {"a": 1, "z": 2}], None)
    assert set(e.value.columns) == {"a", "z"}


def test_normalize_with_mapping_builds_records() -> None:
    rows = [{"doc": "x", "out": '{"total": 5}', "id": "r1"}]
    m = Mapping(inputs=["doc"], baseline_output="out", record_id="id", error_field=None)
    assert normalize(rows, m)[0] == Record("r1", {"doc": "x"}, '{"total": 5}', False)


def test_errored_records_are_flagged_not_dropped() -> None:
    rows = [
        {"doc": "x", "out": "", "err": "timeout"},
        {"doc": "y", "out": "ok", "err": ""},
    ]
    m = Mapping(inputs=["doc"], baseline_output="out", record_id=None, error_field="err")
    records = normalize(rows, m)
    assert [r.errored for r in records] == [True, False]


def test_record_id_is_generated_when_not_mapped() -> None:
    rows = [{"doc": "x", "out": "1"}, {"doc": "y", "out": "2"}]
    m = Mapping(inputs=["doc"], baseline_output="out", record_id=None, error_field=None)
    assert [r.record_id for r in normalize(rows, m)] == ["0", "1"]


def test_normalize_raises_when_mapped_column_is_missing() -> None:
    m = Mapping(inputs=["doc"], baseline_output="nope", record_id=None, error_field=None)
    with pytest.raises(KeyError, match="nope"):
        normalize([{"doc": "x", "out": "1"}], m)


def test_load_call_definition_reads_prompt_model_and_params(tmp_path: Path) -> None:
    cd = load_call_definition(
        write_yaml(tmp_path, prompt="p", model="m", params={"temperature": 0})
    )
    assert (cd.prompt_template, cd.model, cd.params) == ("p", "m", {"temperature": 0})


def test_load_call_definition_reads_json_and_keeps_non_ascii(tmp_path: Path) -> None:
    path = tmp_path / "call.json"
    path.write_text(json.dumps({"prompt": "નમસ્તે {doc}", "model": "m"}), encoding="utf-8")
    cd = load_call_definition(path)
    assert cd.prompt_template == "નમસ્તે {doc}"
    assert cd.params == {}


def test_call_definition_missing_prompt_raises(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="prompt"):
        load_call_definition(write_yaml(tmp_path, model="m", params={}))


@pytest.mark.parametrize(
    ("content", "found"),
    [('{"a": 1}', "dict"), ('"text"', "str"), ("[1, 2]", "int"), ('[{"a": 1}, "x"]', "str")],
)
def test_load_json_rejects_non_array_of_objects_naming_what_was_found(
    tmp_path: Path, content: str, found: str
) -> None:
    path = tmp_path / "log.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=found):
        load(path)


@pytest.mark.parametrize("value", ["false", "FALSE", " 0 ", "No", ""])
def test_csv_falsey_error_strings_are_not_errored(tmp_path: Path, value: str) -> None:
    path = tmp_path / "log.csv"
    path.write_text(f"doc,out,err\nx,y,{value}\n", encoding="utf-8")
    m = Mapping(inputs=["doc"], baseline_output="out", error_field="err")
    assert normalize(load(path), m)[0].errored is False


def test_csv_real_error_string_is_errored(tmp_path: Path) -> None:
    path = tmp_path / "log.csv"
    path.write_text("doc,out,err\nx,y,timeout\n", encoding="utf-8")
    m = Mapping(inputs=["doc"], baseline_output="out", error_field="err")
    assert normalize(load(path), m)[0].errored is True


def test_json_boolean_error_values_follow_python_truthiness() -> None:
    rows = [{"doc": "x", "out": "y", "err": False}, {"doc": "x", "out": "y", "err": True}]
    m = Mapping(inputs=["doc"], baseline_output="out", error_field="err")
    assert [r.errored for r in normalize(rows, m)] == [False, True]


def test_json_call_definition_keeps_exponent_floats_as_floats(tmp_path: Path) -> None:
    path = tmp_path / "call.json"
    path.write_text('{"prompt": "p", "model": "m", "params": {"t": 1e-3, "u": 2E5}}')
    cd = load_call_definition(path)
    assert cd.params == {"t": 0.001, "u": 200000.0}
    assert all(isinstance(v, float) for v in cd.params.values())


def test_call_definition_rejects_unknown_suffix_naming_it(tmp_path: Path) -> None:
    path = tmp_path / "call.toml"
    path.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.toml"):
        load_call_definition(path)


def test_mapping_rejects_misspelled_key() -> None:
    with pytest.raises(ValidationError, match="error_feild"):
        Mapping(inputs=["doc"], baseline_output="out", error_feild="err")  # type: ignore[call-arg]


def test_call_definition_rejects_misspelled_key(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="parms"):
        load_call_definition(write_yaml(tmp_path, prompt="p", model="m", parms={"t": 0}))


def test_empty_and_whitespace_baselines_are_flagged_not_scored() -> None:
    rows = [{"i": "a", "o": ""}, {"i": "b", "o": " \n"}, {"i": "c", "o": "x"}]
    records = normalize(rows, Mapping(inputs=["i"], baseline_output="o"))
    assert [r.errored for r in records] == [True, True, False]


def test_an_errored_row_may_hold_a_null_output() -> None:
    mapping = Mapping(inputs=["i"], baseline_output="o", error_field="e")
    (record,) = normalize([{"i": "a", "o": None, "e": True}], mapping)
    assert record.errored and record.baseline_output == ""


def test_jsonl_line_that_is_not_an_object_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    path.write_text('{"a": 1}\n[1, 2]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="list"):
        load(path)
