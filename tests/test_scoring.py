"""Tests for differential scoring, where every ambiguous comparison must read as a regression."""

import json
from urllib.error import URLError

from promptcut.models import FieldRule, FieldSpec, RecordScore
from promptcut.scoring import OPENROUTER_BASE_URL, Judge, LlmJudge, compare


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


def test_json_baseline_against_prose_candidate_is_a_regression_even_with_a_judge() -> None:
    rules = {"total": FieldRule.NUMERIC, "vendor": FieldRule.EXACT}
    spec = FieldSpec(rules, {"total": 0.01}, set())
    judge = FakeJudge(returns=True)
    score = compare('{"total": 100, "vendor": "Acme"}', "The total is 100 from Acme.", spec, judge)
    assert score.equivalent is False and judge.calls == []


def test_prose_baseline_against_json_candidate_is_a_regression_even_with_a_judge() -> None:
    rules = {"total": FieldRule.NUMERIC, "vendor": FieldRule.EXACT}
    spec = FieldSpec(rules, {"total": 0.01}, set())
    judge = FakeJudge(returns=True)
    score = compare("The total is 100 from Acme.", '{"total": 100, "vendor": "Acme"}', spec, judge)
    assert score.equivalent is False and judge.calls == []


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


def test_json_array_output_must_be_canonically_identical() -> None:
    spec = FieldSpec({}, {}, set())
    assert compare("[1, 2]", "[1, 2]", spec).equivalent is True
    assert compare("[1, 2]", "[2, 1]", spec).equivalent is False


def test_json_array_output_is_never_decided_by_the_judge() -> None:
    spec = FieldSpec({"qty": FieldRule.NUMERIC}, {"qty": 0.01}, set())
    judge = FakeJudge(returns=True)
    changed = compare('[{"item":"A","qty":2}]', '[{"item":"A","qty":3}]', spec, judge)
    reordered = compare('[{"item":"A"},{"item":"B"}]', '[{"item":"B"},{"item":"A"}]', spec, judge)
    assert changed.equivalent is False and reordered.equivalent is False
    assert judge.calls == []


def test_identical_json_arrays_pass_without_a_judge_call() -> None:
    judge = FakeJudge(returns=False)
    same = '[{"item":"A","qty":2}]'
    score = compare(same, same, FieldSpec({}, {}, set()), judge)
    assert score.equivalent is True and judge.calls == []


def test_json_scalar_output_is_never_decided_by_the_judge() -> None:
    spec = FieldSpec({}, {}, set())
    judge = FakeJudge(returns=True)
    assert compare('"hello there"', '"hi there"', spec, judge).equivalent is False
    assert compare("42", "43", spec, judge).equivalent is False
    assert judge.calls == []


def test_json_array_against_json_object_is_a_regression() -> None:
    judge = FakeJudge(returns=True)
    score = compare('[{"a":1}]', '{"a":1}', FieldSpec({}, {}, set()), judge)
    assert score.equivalent is False and judge.calls == []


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


def test_text_rule_does_not_ask_the_judge_about_a_changed_type() -> None:
    spec = FieldSpec({"summary": FieldRule.TEXT}, {}, set())
    judge = FakeJudge(returns=True)
    score = compare('{"summary": "one, two"}', '{"summary": ["one", "two"]}', spec, judge)
    assert score.equivalent is False and judge.calls == []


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


class FakePost:
    def __init__(
        self, reply: str = "yes", raw: str | None = None, raises: Exception | None = None
    ) -> None:
        self.reply = reply
        self.raw = raw
        self.raises = raises
        self.calls = 0
        self.last_url = ""
        self.last_headers: dict[str, str] = {}
        self.last_body = ""

    def __call__(self, url: str, headers: dict[str, str], body: bytes) -> str:
        self.calls += 1
        self.last_url = url
        self.last_headers = headers
        self.last_body = body.decode("utf-8")
        if self.raises is not None:
            raise self.raises
        if self.raw is not None:
            return self.raw
        return json.dumps({"choices": [{"message": {"content": self.reply}}]})


def _judge(post: FakePost) -> LlmJudge:
    return LlmJudge(model="m", api_key="k", post=post)


PREFERENCE_WORDS = ("better", "best", "worse", "quality", "prefer", "improve", "correct", "right")


def test_judge_asks_only_for_equivalence_never_which_output_is_preferred() -> None:
    post = FakePost()
    _judge(post).equivalent("a", "b")
    body = post.last_body.lower()
    assert "equivalent" in body
    assert [word for word in PREFERENCE_WORDS if word in body] == []


def test_judge_yes_means_equivalent() -> None:
    assert _judge(FakePost("yes")).equivalent("a", "b") is True
    assert _judge(FakePost(" YES\n")).equivalent("a", "b") is True


def test_judge_anything_other_than_yes_is_not_equivalent() -> None:
    for reply in ["maybe?", "no", "", "y", "yes.", "yes, they are equivalent", "true"]:
        assert _judge(FakePost(reply)).equivalent("a", "b") is False


def test_judge_transport_error_is_not_equivalent() -> None:
    assert _judge(FakePost(raises=URLError("connection refused"))).equivalent("a", "b") is False


def test_judge_timeout_is_not_equivalent() -> None:
    assert _judge(FakePost(raises=TimeoutError("timed out"))).equivalent("a", "b") is False


def test_judge_malformed_response_is_not_equivalent() -> None:
    for raw in ["{not json", "{}", '{"choices": []}', '{"error": "rate limited"}']:
        assert _judge(FakePost(raw=raw)).equivalent("a", "b") is False


def test_judge_does_not_retry_a_failed_call() -> None:
    post = FakePost(raises=URLError("connection refused"))
    _judge(post).equivalent("a", "b")
    assert post.calls == 1


def test_judge_sends_both_outputs_to_the_configured_model() -> None:
    post = FakePost()
    LlmJudge(model="cheap-model", api_key="secret", base_url="https://x/v1", post=post).equivalent(
        "baseline text", "candidate text"
    )
    sent = json.loads(post.last_body)
    assert post.last_url == "https://x/v1/chat/completions"
    assert sent["model"] == "cheap-model"
    prompt = " ".join(m["content"] for m in sent["messages"])
    assert "baseline text" in prompt and "candidate text" in prompt


def test_judge_keeps_the_api_key_out_of_the_body() -> None:
    post = FakePost()
    LlmJudge(model="m", api_key="secret", post=post).equivalent("a", "b")
    assert "secret" not in post.last_body and post.last_headers["Authorization"] == "Bearer secret"


def test_judge_defaults_to_openrouter() -> None:
    post = FakePost()
    _judge(post).equivalent("a", "b")
    assert post.last_url == f"{OPENROUTER_BASE_URL}/chat/completions"


def test_llm_judge_satisfies_the_judge_protocol() -> None:
    judge: Judge = _judge(FakePost("yes"))
    assert compare("hello there", "hi there", FieldSpec({}, {}, set()), judge).equivalent is True
