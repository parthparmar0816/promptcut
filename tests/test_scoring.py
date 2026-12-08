"""Tests for differential scoring, where every ambiguous comparison must read as a regression."""

import json

from tokendiff.models import FieldRule, FieldSpec, RecordScore
from tokendiff.scoring import compare


class FakeJudge:
    def __init__(self, returns: bool) -> None:
        self.returns = returns
        self.calls: list[tuple[str, str]] = []

    def equivalent(self, a: str, b: str) -> bool:
        self.calls.append((a, b))
        return self.returns


def test_identical_json_is_equivalent() -> None:
    spec = FieldSpec({"a": FieldRule.EXACT}, {}, set())
    assert compare('{"a": 1}', '{"a": 1}', spec).equivalent is True


def test_key_order_does_not_matter() -> None:
    spec = FieldSpec({"a": FieldRule.EXACT, "b": FieldRule.EXACT}, {}, set())
    assert compare('{"a":1,"b":2}', '{"b":2,"a":1}', spec).equivalent is True


def test_nested_key_order_does_not_matter() -> None:
    spec = FieldSpec({"meta": FieldRule.EXACT}, {}, set())
    assert compare('{"meta":{"a":1,"b":2}}', '{"meta":{"b":2,"a":1}}', spec).equivalent is True


def test_numeric_within_tolerance_passes() -> None:
    spec = FieldSpec({"total": FieldRule.NUMERIC}, {"total": 0.01}, set())
    assert compare('{"total": 10.00}', '{"total": 10.005}', spec).equivalent is True


def test_numeric_outside_tolerance_fails_and_names_field() -> None:
    spec = FieldSpec({"total": FieldRule.NUMERIC}, {"total": 0.01}, set())
    score = compare('{"total": 10.00}', '{"total": 10.5}', spec)
    assert score.equivalent is False and score.failed_fields == ["total"]


def test_numeric_without_a_declared_tolerance_requires_exact_equality() -> None:
    spec = FieldSpec({"total": FieldRule.NUMERIC}, {}, set())
    assert compare('{"total": 1.0}', '{"total": 1.0}', spec).equivalent is True
    assert compare('{"total": 1.0}', '{"total": 1.001}', spec).equivalent is False


def test_numeric_field_falls_back_to_exact_when_values_are_not_numbers() -> None:
    spec = FieldSpec({"total": FieldRule.NUMERIC}, {"total": 0.01}, set())
    assert compare('{"total": null}', '{"total": null}', spec).equivalent is True
    assert compare('{"total": 5}', '{"total": "5"}', spec).equivalent is False


def test_ignored_field_difference_passes() -> None:
    spec = FieldSpec({"id": FieldRule.IGNORE}, {}, set())
    assert compare('{"id": "x"}', '{"id": "y"}', spec).equivalent is True


def test_ignored_field_missing_in_candidate_is_a_regression() -> None:
    spec = FieldSpec({"id": FieldRule.IGNORE}, {}, set())
    score = compare('{"id": "x"}', "{}", spec)
    assert score.equivalent is False and score.failed_fields == ["id"]


def test_list_order_matters_only_when_declared() -> None:
    rules = {"tags": FieldRule.EXACT}
    loose = FieldSpec(rules, {}, set())
    assert compare('{"tags":["a","b"]}', '{"tags":["b","a"]}', loose).equivalent is True
    strict = FieldSpec(rules, {}, {"tags"})
    assert compare('{"tags":["a","b"]}', '{"tags":["b","a"]}', strict).equivalent is False


def test_unordered_list_comparison_still_counts_duplicates() -> None:
    spec = FieldSpec({"tags": FieldRule.EXACT}, {}, set())
    assert compare('{"tags":["a","a"]}', '{"tags":["a"]}', spec).equivalent is False


def test_unparseable_candidate_is_a_regression() -> None:
    spec = FieldSpec({"a": FieldRule.EXACT}, {}, set())
    assert compare('{"a": 1}', "not json", spec).equivalent is False


def test_unparseable_baseline_is_a_regression() -> None:
    spec = FieldSpec({"a": FieldRule.EXACT}, {}, set())
    assert compare("not json", '{"a": 1}', spec).equivalent is False


def test_missing_field_in_candidate_is_a_regression() -> None:
    spec = FieldSpec({"a": FieldRule.EXACT, "b": FieldRule.EXACT}, {}, set())
    score = compare('{"a":1,"b":2}', '{"a":1}', spec)
    assert score.equivalent is False and score.failed_fields == ["b"]


def test_extra_field_in_candidate_is_a_regression() -> None:
    spec = FieldSpec({"a": FieldRule.EXACT}, {}, set())
    score = compare('{"a":1}', '{"a":1,"b":2}', spec)
    assert score.equivalent is False and score.failed_fields == ["b"]


def test_every_failing_field_is_named() -> None:
    rules = {"a": FieldRule.EXACT, "b": FieldRule.EXACT, "c": FieldRule.EXACT}
    score = compare('{"a":1,"b":2,"c":3}', '{"a":1,"b":9,"c":0}', FieldSpec(rules, {}, set()))
    assert score.equivalent is False and score.failed_fields == ["b", "c"]


def test_non_json_baseline_uses_judge_on_whole_output() -> None:
    judge = FakeJudge(returns=True)
    score = compare("hello there", "hi there", FieldSpec({}, {}, set()), judge)
    assert score.equivalent is True and judge.calls == [("hello there", "hi there")]


def test_non_json_baseline_without_judge_is_a_regression() -> None:
    assert compare("hello", "hi", FieldSpec({}, {}, set()), None).equivalent is False


def test_identical_non_json_outputs_need_no_judge() -> None:
    judge = FakeJudge(returns=False)
    score = compare("hello", "hello", FieldSpec({}, {}, set()), judge)
    assert score.equivalent is True and judge.calls == []


def test_json_array_output_is_compared_whole() -> None:
    spec = FieldSpec({}, {}, set())
    assert compare("[1, 2]", "[1, 2]", spec).equivalent is True
    assert compare("[1, 2]", "[2, 1]", spec).equivalent is False


def test_devanagari_values_compare_byte_identical() -> None:
    spec = FieldSpec({"n": FieldRule.EXACT}, {}, set())
    assert compare('{"n": "नमस्ते"}', '{"n": "नमस्ते"}', spec).equivalent is True
    assert compare('{"n": "નમસ્તે"}', '{"n": "नमस्ते"}', spec).equivalent is False


def test_unicode_forms_are_not_normalized() -> None:
    spec = FieldSpec({"name": FieldRule.EXACT}, {}, set())
    composed = json.dumps({"name": "é"}, ensure_ascii=False)
    decomposed = json.dumps({"name": "é"}, ensure_ascii=False)
    assert compare(composed, decomposed, spec).equivalent is False


def test_case_and_whitespace_are_not_normalized() -> None:
    spec = FieldSpec({"status": FieldRule.EXACT}, {}, set())
    assert compare('{"status": "OK"}', '{"status": "ok"}', spec).equivalent is False
    assert compare('{"status": " ok"}', '{"status": "ok"}', spec).equivalent is False


def test_nan_is_never_equivalent_to_itself() -> None:
    spec = FieldSpec({"score": FieldRule.NUMERIC}, {"score": 0.01}, set())
    assert compare('{"score": NaN}', '{"score": NaN}', spec).equivalent is False


def test_nan_is_never_equivalent_to_a_number() -> None:
    spec = FieldSpec({"score": FieldRule.NUMERIC}, {"score": 0.01}, set())
    assert compare('{"score": NaN}', '{"score": 1.0}', spec).equivalent is False
    assert compare('{"score": 1.0}', '{"score": NaN}', spec).equivalent is False


def test_nan_is_not_rescued_by_a_judge_that_says_yes() -> None:
    judge = FakeJudge(returns=True)
    score = compare('{"note": NaN}', '{"note": NaN}', FieldSpec({}, {}, set()), judge)
    assert score.equivalent is False


def test_nan_inside_a_list_is_never_equivalent() -> None:
    spec = FieldSpec({"xs": FieldRule.EXACT}, {}, set())
    assert compare('{"xs": [NaN]}', '{"xs": [NaN]}', spec).equivalent is False


def test_infinity_is_never_equivalent() -> None:
    spec = FieldSpec({"score": FieldRule.NUMERIC}, {"score": 0.01}, set())
    assert compare('{"score": Infinity}', '{"score": Infinity}', spec).equivalent is False


def test_true_is_not_equivalent_to_one() -> None:
    exact = FieldSpec({"f": FieldRule.EXACT}, {}, set())
    assert compare('{"f": true}', '{"f": 1}', exact).equivalent is False
    numeric = FieldSpec({"f": FieldRule.NUMERIC}, {"f": 0.01}, set())
    assert compare('{"f": true}', '{"f": 1}', numeric).equivalent is False


def test_text_field_difference_goes_to_judge() -> None:
    spec = FieldSpec({"summary": FieldRule.TEXT}, {}, set())
    judge = FakeJudge(returns=True)
    score = compare('{"summary": "a cat sat"}', '{"summary": "the cat sat"}', spec, judge)
    assert score.equivalent is True and judge.calls == [("a cat sat", "the cat sat")]


def test_text_field_judged_not_equivalent_names_the_field() -> None:
    spec = FieldSpec({"summary": FieldRule.TEXT}, {}, set())
    score = compare('{"summary": "a cat sat"}', '{"summary": "a dog ran"}', spec, FakeJudge(False))
    assert score.equivalent is False and score.failed_fields == ["summary"]


def test_text_field_without_a_judge_must_be_identical() -> None:
    spec = FieldSpec({"summary": FieldRule.TEXT}, {}, set())
    same = compare('{"summary": "a cat sat"}', '{"summary": "a cat sat"}', spec)
    differs = compare('{"summary": "a cat sat"}', '{"summary": "the cat sat"}', spec)
    assert same.equivalent is True and differs.equivalent is False


def test_identical_text_field_does_not_spend_a_judge_call() -> None:
    spec = FieldSpec({"summary": FieldRule.TEXT}, {}, set())
    judge = FakeJudge(returns=False)
    score = compare('{"summary": "same"}', '{"summary": "same"}', spec, judge)
    assert score.equivalent is True and judge.calls == []


def test_unknown_field_is_treated_as_text_and_needs_the_judge() -> None:
    empty = FieldSpec({}, {}, set())
    judged = compare('{"u": "one thing"}', '{"u": "another"}', empty, FakeJudge(True))
    assert compare('{"u": "one thing"}', '{"u": "another"}', empty).equivalent is False
    assert judged.equivalent is True


def test_record_id_is_carried_into_the_score() -> None:
    score = compare("x", "x", FieldSpec({}, {}, set()), record_id="r1")
    assert score == RecordScore("r1", True, [])
