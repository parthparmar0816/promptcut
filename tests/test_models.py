"""Tests for the core dataclasses."""

import pytest

from promptcut.models import Candidate, CandidateResult, FieldRule, FieldSpec, RecordScore


@pytest.fixture
def candidate() -> Candidate:
    return Candidate(candidate_id="c1", model="small", prompt_template="{x}", params={})


def test_field_spec_defaults_unknown_field_to_text() -> None:
    spec = FieldSpec(rules={"a": FieldRule.EXACT}, tolerances={}, order_significant=set())
    assert spec.rule_for("a") is FieldRule.EXACT
    assert spec.rule_for("unseen") is FieldRule.TEXT


def test_candidate_result_accuracy_is_fraction_equivalent(candidate: Candidate) -> None:
    scores = [RecordScore("1", True, []), RecordScore("2", False, ["total"])]
    result = CandidateResult.from_scores(candidate, scores, cost_usd=1.0, latency_p50_ms=10.0)
    assert result.accuracy == 0.5


def test_candidate_result_with_no_scores_raises(candidate: Candidate) -> None:
    with pytest.raises(ValueError, match="empty scores"):
        CandidateResult.from_scores(candidate, [], cost_usd=0.0, latency_p50_ms=0.0)
