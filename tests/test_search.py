"""Tests for the search: control run, relative floor, budget ceiling and holdout re-score."""

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml

from promptcut import search as search_module
from promptcut.corpus import Corpus
from promptcut.models import (
    CallDefinition,
    Candidate,
    CandidateResult,
    FieldRule,
    FieldSpec,
    Record,
    RecordScore,
)
from promptcut.runner import PromptfooError
from promptcut.search import (
    HOLDOUT_FRACTION,
    ControlTooNoisy,
    SearchOutcome,
    _control_failure_summary,
    search,
)

SEED = 7
BASELINE = '{"answer": "A"}'
WRONG = '{"answer": "B"}'
CONTROL_MODEL = "openai:gpt-4o"
CALL_DEF = CallDefinition("Answer for {{rid}}", CONTROL_MODEL, {"temperature": 0.0})
SPEC = FieldSpec({"answer": FieldRule.EXACT}, {}, set())


@dataclass
class Plan:
    accuracy: float
    cost: float = 0.001
    latency: float = 100.0
    holdout_accuracy: float | None = None


class Fake:
    """Stands in for promptfoo: replies per model id, with its own accuracy on the holdout."""

    def __init__(self, plans: dict[str, Plan], holdout_ids: set[str]) -> None:
        self.plans = plans
        self.holdout_ids = holdout_ids
        self.runs: list[tuple[str, str, tuple[str, ...]]] = []
        self.workdirs: list[Path] = []

    def __call__(self, cmd: list[str], cwd: Path) -> str:
        config = yaml.safe_load((cwd / "promptfooconfig.yaml").read_text(encoding="utf-8"))
        model = config["providers"][0]["id"]
        rids = tuple(t["vars"]["rid"] for t in config["tests"])
        self.runs.append((model, config["prompts"][0], rids))
        self.workdirs.append(cwd)
        plan = self.plans[model]
        on_holdout = set(rids) <= self.holdout_ids
        accuracy = plan.accuracy
        if on_holdout and plan.holdout_accuracy is not None:
            accuracy = plan.holdout_accuracy
        correct = round(accuracy * len(rids))
        rows: list[dict[str, Any]] = [
            {
                "testIdx": i,
                "response": {"output": BASELINE if i < correct else WRONG},
                "cost": plan.cost,
                "latencyMs": plan.latency,
            }
            for i in range(len(rids))
        ]
        return json.dumps({"results": {"results": rows}})


class YesJudge:
    def __init__(self) -> None:
        self.calls = 0

    def equivalent(self, a: str, b: str) -> bool:
        self.calls += 1
        return True


def _corpus(tmp_path: Path) -> Corpus:
    corpus = Corpus(tmp_path / "c.db")
    corpus.add(Record(f"r{i:03d}", {"rid": f"r{i:03d}"}, BASELINE) for i in range(200))
    return corpus


def _holdout_ids(corpus: Corpus) -> set[str]:
    return {r.record_id for r in corpus.split(HOLDOUT_FRACTION, SEED)[1]}


def _candidate(name: str) -> Candidate:
    return Candidate(name, f"openai:{name}", f"Prompt {name}", {"temperature": 0.0})


def _search(
    corpus: Corpus,
    fake: Fake,
    candidates: list[Candidate],
    *,
    floor: float = 0.95,
    budget_usd: float = 100.0,
    latency_ceiling_ms: float | None = None,
    judge: YesJudge | None = None,
    spec: FieldSpec = SPEC,
    min_control_accuracy: float | None = None,
) -> SearchOutcome:
    # Omitted rather than defaulted here, so the tests exercise search's own minimum.
    extra: dict[str, Any] = {}
    if min_control_accuracy is not None:
        extra["min_control_accuracy"] = min_control_accuracy
    return search(
        call_def=CALL_DEF,
        corpus=corpus,
        candidates=candidates,
        spec=spec,
        floor=floor,
        budget_usd=budget_usd,
        latency_ceiling_ms=latency_ceiling_ms,
        seed=SEED,
        judge=judge,
        runner=fake,
        **extra,
    )


def test_control_runs_the_unchanged_call_definition_first(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    holdout = _holdout_ids(corpus)
    fake = Fake({CONTROL_MODEL: Plan(0.9), "openai:c1": Plan(1.0)}, holdout)
    outcome = _search(corpus, fake, [_candidate("c1")])
    model, prompt, rids = fake.runs[0]
    assert (model, prompt) == (CONTROL_MODEL, CALL_DEF.prompt_template)
    assert set(rids).isdisjoint(holdout)
    assert outcome.control.candidate.model == CONTROL_MODEL
    assert outcome.control.accuracy == pytest.approx(0.9)


def test_effective_floor_is_relative_to_control(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    fake = Fake(
        {CONTROL_MODEL: Plan(0.90), "openai:c1": Plan(0.89)}, _holdout_ids(corpus)
    )
    outcome = _search(corpus, fake, [_candidate("c1")], floor=0.98)
    assert outcome.control.accuracy == pytest.approx(0.90)
    assert outcome.recommended is not None
    # 0.89 clears 0.90 * 0.98 = 0.882, and would have failed an absolute 0.98.
    assert outcome.recommended.accuracy == pytest.approx(0.89)


def test_cheapest_passing_candidate_is_recommended(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans = {
        CONTROL_MODEL: Plan(1.0, cost=0.01),
        "openai:a": Plan(1.00, cost=0.003),
        "openai:b": Plan(0.98, cost=0.001),
        "openai:c": Plan(0.99, cost=0.002),
    }
    fake = Fake(plans, _holdout_ids(corpus))
    candidates = [_candidate("a"), _candidate("b"), _candidate("c")]
    outcome = _search(corpus, fake, candidates)
    assert outcome.recommended is not None
    # b is the cheapest passing candidate, not the most accurate one.
    assert outcome.recommended.candidate.candidate_id == "b"


def test_candidate_over_latency_ceiling_is_excluded_even_if_cheapest(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans = {
        CONTROL_MODEL: Plan(1.0),
        "openai:slow": Plan(1.0, cost=0.001, latency=900.0),
        "openai:quick": Plan(1.0, cost=0.009, latency=100.0),
    }
    fake = Fake(plans, _holdout_ids(corpus))
    candidates = [_candidate("slow"), _candidate("quick")]
    outcome = _search(corpus, fake, candidates, latency_ceiling_ms=500.0)
    assert outcome.recommended is not None
    assert outcome.recommended.candidate.candidate_id == "quick"


def test_search_stops_at_budget_ceiling(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans: dict[str, Plan] = {CONTROL_MODEL: Plan(1.0, cost=0.002)}
    plans.update({f"openai:c{i}": Plan(1.0, cost=0.001) for i in range(3)})
    fake = Fake(plans, _holdout_ids(corpus))
    candidates = [_candidate(f"c{i}") for i in range(3)]
    # Control spends 0.20; each candidate 0.10; the second would be predicted past 0.45.
    outcome = _search(corpus, fake, candidates, budget_usd=0.45)
    assert outcome.stopped_reason == "budget"
    assert [r.candidate.candidate_id for r in outcome.searched] == ["c0"]


def test_stopped_reason_is_exhausted_when_every_candidate_runs(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans = {CONTROL_MODEL: Plan(1.0), "openai:a": Plan(1.0), "openai:b": Plan(1.0)}
    fake = Fake(plans, _holdout_ids(corpus))
    outcome = _search(corpus, fake, [_candidate("a"), _candidate("b")])
    assert outcome.stopped_reason == "exhausted"
    assert len(outcome.searched) == 2


def test_recommended_is_rescored_on_holdout_and_that_is_reported(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    holdout = _holdout_ids(corpus)
    plans = {CONTROL_MODEL: Plan(1.0), "openai:c1": Plan(1.0, holdout_accuracy=0.99)}
    fake = Fake(plans, holdout)
    outcome = _search(corpus, fake, [_candidate("c1")])
    model, _, rids = fake.runs[-1]
    assert (model, set(rids)) == ("openai:c1", holdout)
    assert outcome.holdout is not None
    assert outcome.holdout.accuracy == pytest.approx(0.99)
    assert outcome.searched[0].accuracy == pytest.approx(1.0)
    # The reported recommendation is the holdout score, never the search score.
    assert outcome.recommended is outcome.holdout


def test_candidate_passing_search_but_failing_holdout_is_not_recommended(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans = {CONTROL_MODEL: Plan(1.0), "openai:c1": Plan(1.0, holdout_accuracy=0.50)}
    fake = Fake(plans, _holdout_ids(corpus))
    outcome = _search(corpus, fake, [_candidate("c1")], floor=0.95)
    assert outcome.recommended is None
    assert outcome.holdout is not None
    assert outcome.holdout.accuracy < outcome.control.accuracy * 0.95
    assert outcome.searched[0].accuracy == pytest.approx(1.0)


def test_no_passing_candidate_yields_none_not_the_least_bad(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    holdout = _holdout_ids(corpus)
    plans = {CONTROL_MODEL: Plan(1.0), "openai:a": Plan(0.80), "openai:b": Plan(0.94)}
    fake = Fake(plans, holdout)
    outcome = _search(corpus, fake, [_candidate("a"), _candidate("b")], floor=0.95)
    assert outcome.recommended is None
    assert outcome.holdout is None
    assert len(outcome.searched) == 2
    assert all(set(rids).isdisjoint(holdout) for _, _, rids in fake.runs)


def test_empty_candidate_list_is_refused(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    fake = Fake({}, _holdout_ids(corpus))
    with pytest.raises(ValueError):
        _search(corpus, fake, [])
    assert fake.runs == []


def test_runner_failure_aborts_the_whole_search(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)

    def boom(cmd: list[str], cwd: Path) -> str:
        raise subprocess.CalledProcessError(1, "npx", stderr="OPENAI_API_KEY is not set")

    with pytest.raises(PromptfooError):
        search(
            call_def=CALL_DEF,
            corpus=corpus,
            candidates=[_candidate("a")],
            spec=SPEC,
            floor=0.95,
            budget_usd=100.0,
            latency_ceiling_ms=None,
            seed=SEED,
            runner=boom,
        )


def test_every_run_gets_its_own_workdir(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans = {CONTROL_MODEL: Plan(1.0), "openai:a": Plan(1.0), "openai:b": Plan(1.0)}
    fake = Fake(plans, _holdout_ids(corpus))
    _search(corpus, fake, [_candidate("a"), _candidate("b")])
    assert len(fake.workdirs) == 4  # control, two candidates, holdout
    assert len(set(fake.workdirs)) == 4


def test_spend_counts_the_control_the_candidates_and_the_holdout(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans = {CONTROL_MODEL: Plan(1.0, cost=0.002), "openai:a": Plan(1.0, cost=0.001)}
    fake = Fake(plans, _holdout_ids(corpus))
    outcome = _search(corpus, fake, [_candidate("a")])
    assert outcome.spend_usd == pytest.approx(0.2 + 0.1 + 0.1)


def test_judge_is_passed_through_to_scoring(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans = {CONTROL_MODEL: Plan(0.0), "openai:a": Plan(0.0)}
    fake = Fake(plans, _holdout_ids(corpus))
    judge = YesJudge()
    spec = FieldSpec({"answer": FieldRule.TEXT}, {}, set())
    outcome = _search(corpus, fake, [_candidate("a")], judge=judge, spec=spec)
    assert judge.calls > 0
    assert outcome.control.accuracy == pytest.approx(1.0)
    assert outcome.recommended is not None


def test_control_that_cannot_reproduce_its_own_logs_is_refused(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    # Free text ruled TEXT with no judge configured: every record scores as a regression.
    text_spec = FieldSpec({"answer": FieldRule.TEXT}, {}, set())
    fake = Fake({CONTROL_MODEL: Plan(0.0), "openai:a": Plan(0.0)}, _holdout_ids(corpus))
    with pytest.raises(ControlTooNoisy) as excinfo:
        _search(corpus, fake, [_candidate("a")], spec=text_spec)
    message = str(excinfo.value)
    search_size = len(corpus.split(HOLDOUT_FRACTION, SEED)[0])
    assert "0.00" in message
    assert f"answer ({search_size} of {search_size} records)" in message
    for guess in ("nondeterministic", "free text", "no judge"):
        assert guess not in message
    # Refused on the control alone; no candidate was paid for.
    assert [model for model, _, _ in fake.runs] == [CONTROL_MODEL]


def test_control_below_the_minimum_is_refused_before_any_candidate_runs(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    fake = Fake({CONTROL_MODEL: Plan(0.49), "openai:a": Plan(1.0)}, _holdout_ids(corpus))
    with pytest.raises(ControlTooNoisy):
        _search(corpus, fake, [_candidate("a")])
    assert len(fake.runs) == 1


def test_noisy_but_usable_control_still_searches(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans = {CONTROL_MODEL: Plan(0.60), "openai:a": Plan(0.58)}
    fake = Fake(plans, _holdout_ids(corpus))
    outcome = _search(corpus, fake, [_candidate("a")], floor=0.95)
    assert outcome.control.accuracy == pytest.approx(0.60)
    assert outcome.recommended is not None
    assert outcome.recommended.accuracy == pytest.approx(0.58)


def test_minimum_control_accuracy_is_configurable_downward(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans = {CONTROL_MODEL: Plan(0.30), "openai:a": Plan(0.30)}
    fake = Fake(plans, _holdout_ids(corpus))
    outcome = _search(corpus, fake, [_candidate("a")], min_control_accuracy=0.25)
    assert outcome.recommended is not None


@pytest.mark.parametrize("floor", [0.0, -0.5, 1.01, 98.0, float("nan"), float("inf")])
def test_floor_outside_zero_to_one_is_refused(tmp_path: Path, floor: float) -> None:
    corpus = _corpus(tmp_path)
    fake = Fake({CONTROL_MODEL: Plan(1.0), "openai:a": Plan(1.0)}, _holdout_ids(corpus))
    with pytest.raises(ValueError):
        _search(corpus, fake, [_candidate("a")], floor=floor)
    # Refused before anything was spent at all, control included.
    assert fake.runs == []


def test_floor_of_one_demands_the_control_accuracy_exactly(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    plans = {CONTROL_MODEL: Plan(0.90), "openai:a": Plan(0.89), "openai:b": Plan(0.90)}
    fake = Fake(plans, _holdout_ids(corpus))
    outcome = _search(corpus, fake, [_candidate("a"), _candidate("b")], floor=1.0)
    assert outcome.recommended is not None
    assert outcome.recommended.candidate.candidate_id == "b"


@pytest.mark.parametrize(
    "minimum", [float("nan"), float("inf"), float("-inf"), -0.1, 1.01]
)
def test_unusable_minimum_control_accuracy_is_refused(tmp_path: Path, minimum: float) -> None:
    corpus = _corpus(tmp_path)
    fake = Fake({CONTROL_MODEL: Plan(1.0), "openai:a": Plan(1.0)}, _holdout_ids(corpus))
    # NaN is the dangerous one: every comparison against it is False, so an unvalidated NaN
    # would switch the control guard off while looking like a configured value.
    with pytest.raises(ValueError):
        _search(corpus, fake, [_candidate("a")], min_control_accuracy=minimum)
    assert fake.runs == []


def test_minimum_of_zero_still_disables_the_guard_deliberately(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path)
    fake = Fake({CONTROL_MODEL: Plan(0.0), "openai:a": Plan(0.0)}, _holdout_ids(corpus))
    outcome = _search(corpus, fake, [_candidate("a")], min_control_accuracy=0.0)
    assert outcome.control.accuracy == pytest.approx(0.0)
    assert outcome.recommended is not None


def _refusal_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scores: list[RecordScore]
) -> str:
    """Run a search whose control scored exactly ``scores`` and return the refusal text."""
    control = CandidateResult.from_scores(
        _candidate("control"), scores, cost_usd=0.0, latency_p50_ms=1.0
    )

    def fake_score_run(*_: Any, **__: Any) -> CandidateResult:
        return control

    monkeypatch.setattr(search_module, "_score_run", fake_score_run)
    fake = Fake({}, set())
    with pytest.raises(ControlTooNoisy) as excinfo:
        _search(_corpus(tmp_path), fake, [_candidate("a")])
    return str(excinfo.value)


def _failed(record_id: str, *fields: str) -> RecordScore:
    return RecordScore(record_id, False, list(fields))


def test_refusal_names_failing_fields_with_counts_and_no_guessed_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scores = [_failed("r0", "total", "id"), _failed("r1", "total"), _failed("r2", "total")]
    message = _refusal_message(tmp_path, monkeypatch, scores)
    assert "total (3 of 3 records), id (1 of 3 records)" in message
    assert "not both JSON objects" not in message
    for guess in ("nondeterministic", "free text", "no judge"):
        assert guess not in message


def test_refusal_reports_unnamed_failures_without_naming_a_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scores = [_failed("r0"), _failed("r1"), RecordScore("r2", True, [])]
    message = _refusal_message(tmp_path, monkeypatch, scores)
    assert (
        "2 of 3 records failed with no named field: on those records the two outputs were "
        "not both JSON objects, so no field rule applied." in message
    )
    assert "records)" not in message


def test_refusal_for_a_mixed_control_reports_both_parts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scores = [_failed("r0", "total"), _failed("r1"), _failed("r2")]
    message = _refusal_message(tmp_path, monkeypatch, scores)
    assert "total (1 of 3 records)" in message
    assert "2 of 3 records failed with no named field" in message


def test_control_failure_summary_lists_only_the_five_most_frequent_fields() -> None:
    names = ["z0", "y1", "x2", "w3", "v4", "u5", "t6"]
    scores = [_failed(f"r{i}", *names[: 7 - i]) for i in range(7)]
    summary = _control_failure_summary(scores)
    # Count order (z0..v4) is the reverse of name order, so a name-only sort keeps the wrong five.
    assert summary == (
        "The fields that failed most often were z0 (7 of 7 records), y1 (6 of 7 records), "
        "x2 (5 of 7 records), w3 (4 of 7 records), v4 (3 of 7 records)."
    )


def test_control_failure_summary_orders_ties_by_field_name() -> None:
    scores = [_failed("r0", "zeta", "alpha", "mid"), _failed("r1", "zeta", "alpha", "mid")]
    summary = _control_failure_summary(scores)
    assert "alpha (2 of 2 records), mid (2 of 2 records), zeta (2 of 2 records)" in summary


def test_control_failure_summary_is_empty_when_nothing_failed() -> None:
    assert _control_failure_summary([RecordScore("r0", True, [])]) == ""
