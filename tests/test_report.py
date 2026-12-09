"""Tests for the HTML report: per-call arithmetic, honest labels and escaped client text."""

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path

import pytest

from promptcut.models import Candidate, CandidateResult, FieldRule, FieldSpec, RecordScore
from promptcut.report import _failed_gate, render
from promptcut.search import SearchOutcome, _passes

SPEC = FieldSpec({"answer": FieldRule.EXACT, "appointment_ts": FieldRule.IGNORE}, {}, set())


def _candidate(name: str) -> Candidate:
    return Candidate(name, f"openai:{name}", "Prompt {{rid}}", {"temperature": 0.0})


def _scores(total: int, differing: int, failed_fields: Sequence[str]) -> list[RecordScore]:
    return [
        RecordScore(f"r{i:03d}", i >= differing, [] if i >= differing else list(failed_fields))
        for i in range(total)
    ]


def _result(
    name: str,
    total: int,
    *,
    cost_usd: float,
    differing: int = 0,
    latency_ms: float = 100.0,
    failed_fields: Sequence[str] = (),
) -> CandidateResult:
    return CandidateResult.from_scores(
        _candidate(name),
        _scores(total, differing, failed_fields),
        cost_usd=cost_usd,
        latency_p50_ms=latency_ms,
    )


# 70 records at $0.010000 a call against 30 at $0.002000: comparing totals invents 91.4%.
CONTROL = _result("control", 70, cost_usd=0.70, differing=7, latency_ms=200.0)
SEARCHED = _result(
    "cheap", 70, cost_usd=0.14, differing=7, latency_ms=120.0, failed_fields=["answer"]
)
HOLDOUT = _result(
    "cheap", 30, cost_usd=0.06, differing=3, latency_ms=120.0, failed_fields=["answer"]
)
# The control on the holdout's own records: 30 at the same 90%, so both floors match.
CONTROL_HOLDOUT = _result("control", 30, cost_usd=0.30, differing=3, latency_ms=200.0)


def _outcome(
    control: CandidateResult,
    searched: list[CandidateResult],
    recommended: CandidateResult | None,
    holdout: CandidateResult | None,
    spend: float,
    stopped: str,
    control_holdout: CandidateResult | None = None,
) -> SearchOutcome:
    """Build an outcome, pairing any holdout with a control scored on the same records.

    Args:
        control: The control on the search partition.
        searched: The candidates replayed during the search.
        recommended: The holdout result when it qualified, else None.
        holdout: The winner's holdout re-score, or None when nothing was re-scored.
        spend: What the run spent.
        stopped: Why the search stopped.
        control_holdout: The paired control, defaulting to CONTROL_HOLDOUT whenever a holdout
            is present, because SearchOutcome refuses one of the two without the other.

    Returns:
        The outcome, with the holdout pairing invariant satisfied.
    """
    if holdout is not None and control_holdout is None:
        control_holdout = CONTROL_HOLDOUT
    return SearchOutcome(
        control, searched, recommended, holdout, control_holdout, spend, stopped
    )


PASSING = _outcome(CONTROL, [SEARCHED], HOLDOUT, HOLDOUT, 0.90, "exhausted")
FAILING = _result(
    "cheap", 70, cost_usd=0.14, differing=21, latency_ms=120.0, failed_fields=["answer"]
)
# holdout is None exactly when nothing passed the search, so the candidate here must fail.
NOTHING_QUALIFIED = _outcome(CONTROL, [FAILING], None, None, 0.84, "exhausted")
LOST_THE_HOLDOUT = _outcome(
    CONTROL,
    [SEARCHED],
    None,
    _result("cheap", 30, cost_usd=0.06, differing=15, latency_ms=120.0, failed_fields=["answer"]),
    0.90,
    "exhausted",
)


def _render(
    tmp_path: Path,
    outcome: SearchOutcome,
    *,
    monthly_calls: int | None = None,
    floor: float = 0.98,
    latency_ceiling_ms: float | None = None,
    spec: FieldSpec = SPEC,
    spec_was_inferred: bool = False,
    undeclared_fields: Sequence[str] = (),
    dropped_variants: Sequence[str] = (),
    errored_records: int = 0,
) -> str:
    out = tmp_path / "report.html"
    assert (
        render(
            outcome,
            monthly_calls=monthly_calls,
            out=out,
            floor=floor,
            latency_ceiling_ms=latency_ceiling_ms,
            spec=spec,
            spec_was_inferred=spec_was_inferred,
            undeclared_fields=undeclared_fields,
            dropped_variants=dropped_variants,
            errored_records=errored_records,
        )
        == out
    )
    return out.read_text(encoding="utf-8")


def test_report_is_one_self_contained_file_with_no_external_refs(tmp_path: Path) -> None:
    html = _render(tmp_path, PASSING)
    assert "<script src=" not in html and '<link rel="stylesheet"' not in html
    assert "<script" not in html and "<link" not in html
    assert "http://" not in html and "https://" not in html
    assert "@import" not in html and "@font-face" not in html


def test_report_states_control_accuracy_and_effective_floor(tmp_path: Path) -> None:
    html = _render(tmp_path, PASSING, floor=0.98)
    assert "90.0%" in html  # the control's own accuracy
    assert "88.2%" in html  # 0.90 x 0.98, the floor a candidate actually had to clear


def test_saving_is_computed_per_call_not_from_partition_totals(tmp_path: Path) -> None:
    html = _render(tmp_path, PASSING)
    assert "80.0%" in html  # ($0.010000 - $0.002000) / $0.010000
    assert "91.4" not in html  # ($0.70 - $0.06) / $0.70, the split ratio in disguise
    assert "$0.010000" in html and "$0.002000" in html
    for total in ("$0.700000", "$0.140000", "$0.060000"):
        assert total not in html  # a run total rendered where a per-call rate belongs


def test_equal_cost_per_call_reports_no_saving(tmp_path: Path) -> None:
    holdout = _result("cheap", 30, cost_usd=0.30, differing=3, latency_ms=120.0)
    outcome = _outcome(CONTROL, [SEARCHED], holdout, holdout, 1.14, "exhausted")
    html = _render(tmp_path, outcome)
    assert "no saving" in html.lower()
    assert "57.1" not in html  # ($0.70 - $0.30) / $0.70


def test_report_refuses_a_monthly_figure_when_volume_was_not_supplied(tmp_path: Path) -> None:
    html = _render(tmp_path, PASSING, monthly_calls=None)
    assert "No monthly figure is given" in html
    assert "$0.80" not in html  # the sample-as-a-month guess it used to lead with
    assert "Monthly saving" not in html and "Monthly projection" not in html
    assert "monthly_calls" in html  # and what to supply to get one


def test_the_measured_per_call_saving_leads_whether_or_not_volume_was_supplied(
    tmp_path: Path,
) -> None:
    # The percentage needs no volume assumption, so it is the same number either way.
    assert "80.0%" in _render(tmp_path, PASSING, monthly_calls=None)
    assert "80.0%" in _render(tmp_path, PASSING, monthly_calls=100_000)


def test_report_uses_supplied_monthly_volume_when_given(tmp_path: Path) -> None:
    html = _render(tmp_path, PASSING, monthly_calls=100_000)
    assert "100,000" in html
    assert "supplied" in html.lower()
    assert "extrapolat" not in html.lower()
    assert "$800.00" in html  # $0.008000 a call over the supplied volume


def test_report_says_no_candidate_qualified_when_recommended_is_none(tmp_path: Path) -> None:
    html = _render(tmp_path, NOTHING_QUALIFIED)
    assert '<p class="big">No candidate qualified.</p>' in html  # stated, not merely implied
    assert "is not a recommendation" in html
    assert "80.0%" not in html  # no saving may be claimed from a candidate that did not qualify


def test_report_shows_sample_diffs_for_each_regressing_candidate(tmp_path: Path) -> None:
    html = _render(tmp_path, NOTHING_QUALIFIED)
    assert "r000" in html and "answer" in html
    assert "21 of 70" in html  # every differing record counted, five of them shown


def test_whole_output_difference_is_not_rendered_as_zero_fields_failed(tmp_path: Path) -> None:
    searched = _result("cheap", 70, cost_usd=0.14, differing=7, failed_fields=[])
    outcome = _outcome(CONTROL, [searched], None, None, 0.84, "exhausted")
    html = _render(tmp_path, outcome)
    assert "whole output differed" in html
    assert "0 fields" not in html


def test_report_lists_every_ignored_field(tmp_path: Path) -> None:
    html = _render(tmp_path, PASSING)
    assert "appointment_ts" in html
    assert "never compared" in html


def test_report_lists_fields_the_spec_does_not_declare(tmp_path: Path) -> None:
    html = _render(tmp_path, PASSING, undeclared_fields=["invoce_total"])
    assert "invoce_total" in html
    assert "judge" in html.lower()


def test_report_names_dropped_prompt_variants(tmp_path: Path) -> None:
    html = _render(tmp_path, PASSING, dropped_variants=["drop_examples"])
    assert "drop_examples" in html
    assert "duplicate" in html.lower()


def test_report_states_the_errored_record_count(tmp_path: Path) -> None:
    html = _render(tmp_path, PASSING, errored_records=4)
    assert "Records excluded from scoring (errored or empty baseline)</th><td>4</td>" in html


def test_candidate_over_the_latency_ceiling_is_marked_failed(tmp_path: Path) -> None:
    passing = _render(tmp_path, PASSING, latency_ceiling_ms=None)
    failing = _render(tmp_path, PASSING, latency_ceiling_ms=100.0)
    assert passing.count(">pass<") > failing.count(">pass<")


def test_client_text_is_escaped_rather_than_rendered(tmp_path: Path) -> None:
    evil = '<script>alert("x")</script>'
    searched = _result("cheap", 70, cost_usd=0.14, differing=7, failed_fields=[evil])
    outcome = _outcome(CONTROL, [searched], None, None, 0.84, "exhausted")
    spec = FieldSpec({evil: FieldRule.IGNORE}, {}, set())
    html = _render(tmp_path, outcome, spec=spec, undeclared_fields=[evil])
    assert evil not in html
    assert "&lt;script&gt;" in html


def test_non_latin_field_names_render_as_themselves(tmp_path: Path) -> None:
    spec = FieldSpec({"तारीख": FieldRule.IGNORE, "તારીખ": FieldRule.EXACT}, {}, set())
    html = _render(tmp_path, PASSING, spec=spec)
    assert 'charset="utf-8"' in html
    assert "तारीख" in html and "તારીખ" in html
    assert "&#" not in html


class _TagBalance(HTMLParser):
    """Collects unclosed and over-closed tags, so a malformed report fails a test, not a reader."""

    VOID = frozenset({"meta", "br", "img", "hr", "input", "link", "source"})

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> closes {self.stack[-1:] or ['nothing']}")
        else:
            self.stack.pop()


def test_report_is_well_formed_html(tmp_path: Path) -> None:
    parser = _TagBalance()
    parser.feed(_render(tmp_path, PASSING, undeclared_fields=["x"], dropped_variants=["y"]))
    assert parser.errors == [] and parser.stack == []


def test_a_fully_shown_sample_does_not_claim_records_were_withheld(tmp_path: Path) -> None:
    few = _result("cheap", 70, cost_usd=0.14, differing=3, failed_fields=["answer"])
    many = _result("cheap", 70, cost_usd=0.14, differing=7, failed_fields=["answer"])
    assert "Showing the first" not in _render(
        tmp_path, _outcome(CONTROL, [few], None, None, 0.84, "exhausted")
    )
    assert "Showing the first 5" in _render(
        tmp_path, _outcome(CONTROL, [many], None, None, 0.84, "exhausted")
    )


def _section_rows(html: str, heading: str) -> dict[str, list[str]]:
    """Return the table after a heading as first-cell text to the text of every cell."""
    section = html.split(heading, 1)[1]
    table = section.split("</table>", 1)[0]
    rows: dict[str, list[str]] = {}
    for row in re.findall(r"<tr>(.*?)</tr>", table, flags=re.DOTALL):
        cells = [
            re.sub(r"<[^>]+>", "", cell)
            for cell in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, flags=re.DOTALL)
        ]
        rows[cells[0]] = cells
    return rows


def test_a_tolerance_is_shown_only_for_a_rule_that_has_one(tmp_path: Path) -> None:
    spec = FieldSpec(
        {"total": FieldRule.NUMERIC, "status": FieldRule.EXACT, "nap": FieldRule.NUMERIC},
        {"total": 0.25},
        {"status"},
    )
    rows = _section_rows(_render(tmp_path, PASSING, spec=spec), "Every declared field")
    assert rows["total"] == ["total", "numeric", "0.25"]
    assert rows["nap"] == ["nap", "numeric", "0"]  # numeric with no tolerance declared: exact
    assert rows["status"] == ["status", "exact (order significant)", ""]


def test_the_holdout_row_carries_its_own_label_records_and_figures(tmp_path: Path) -> None:
    rows = _section_rows(_render(tmp_path, PASSING), "Every configuration this run measured")
    assert list(rows) == [
        "Configuration",
        "control (your unchanged configuration, search records)",
        "control (your unchanged configuration, held-out records)",
        "cheap",
        "cheap (holdout re-score)",
    ]
    # Configuration, Model, Accuracy, Records, Cost per call, Median latency, Verdict.
    assert rows["control (your unchanged configuration, search records)"][1:] == [
        "openai:control", "90.0%", "70", "$0.010000", "200 ms", "sets the search floor"
    ]
    assert rows["control (your unchanged configuration, held-out records)"][1:] == [
        "openai:control", "90.0%", "30", "$0.010000", "200 ms", "sets the holdout floor"
    ]
    assert rows["cheap"][1:] == [
        "openai:cheap", "90.0%", "70", "$0.002000", "120 ms", "pass"
    ]
    assert rows["cheap (holdout re-score)"][1:] == [
        "openai:cheap", "90.0%", "30", "$0.002000", "120 ms", "pass"
    ]


def test_a_failing_holdout_row_is_labelled_and_marked_fail(tmp_path: Path) -> None:
    rows = _section_rows(
        _render(tmp_path, LOST_THE_HOLDOUT), "Every configuration this run measured"
    )
    assert rows["cheap (holdout re-score)"][1:] == [
        "openai:cheap", "50.0%", "30", "$0.002000", "120 ms", "fail"
    ]


def test_the_run_facts_count_the_held_out_records_or_say_none(tmp_path: Path) -> None:
    facts = "What this run covered"
    held = "Records held out and re-scored"
    assert _section_rows(_render(tmp_path, PASSING), facts)[held][1] == "30"
    assert _section_rows(_render(tmp_path, LOST_THE_HOLDOUT), facts)[held][1] == "30"
    none = _section_rows(_render(tmp_path, NOTHING_QUALIFIED), facts)[held][1]
    assert none.startswith("none")
    assert _section_rows(_render(tmp_path, PASSING), facts)[
        "Records scored in the search"
    ][1] == "70"


def test_the_recommendation_discloses_the_holdout_interval_and_the_different_records(
    tmp_path: Path,
) -> None:
    html = _render(tmp_path, PASSING, floor=0.98)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))
    # 27 of 30: the Wilson 95% interval, computed independently of the code under test.
    assert "Held-out accuracy 90.0% (27 of 30 records)" in text
    assert "binomial 95% interval of 74.4% to 96.5%" in text
    # The floor and the candidate are now scored on one record set, so the comparison holds.
    assert "Your unchanged configuration scored 90.0% on the same 30 records" in text
    assert "the two percentages are a like-for-like comparison" in text
    assert "not a like-for-like comparison" not in text
    assert "different records, which do not overlap the held-out ones" not in text
    # (96.5 - 74.4) / 2 = 11 points: what a holdout this size can resolve, and what it cannot.
    assert "A holdout of 30 records can only tell accuracies apart that differ by roughly" in text
    assert "roughly 11 percentage points either way" in text
    assert "it cannot show the candidate sits at or above the floor unless that bound does" in text
    # The lower bound, 74.4%, is under the 88.2% floor, and the report says so.
    assert "lower bound (74.4%) is below the effective floor (88.2%)" in text


def test_no_lower_bound_warning_when_the_interval_clears_the_floor(tmp_path: Path) -> None:
    big_control = _result("control", 2000, cost_usd=20.0, differing=200)
    big_holdout = _result("cheap", 2000, cost_usd=4.0, differing=200, latency_ms=120.0)
    # Paired on the same 2000 records, so the floor comes from the partition being judged.
    big_paired = _result("control", 2000, cost_usd=20.0, differing=200)
    outcome = _outcome(
        big_control, [SEARCHED], big_holdout, big_holdout, 24.0, "exhausted", big_paired
    )
    text = re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.98))
    assert "binomial 95% interval of 88.6% to 91.2%" in text
    assert "88.2%" in text and "below the effective floor" not in text  # 88.6% clears 88.2%


def test_the_disclosure_is_absent_when_nothing_is_recommended(tmp_path: Path) -> None:
    for outcome in (NOTHING_QUALIFIED, LOST_THE_HOLDOUT):
        assert "binomial 95% interval" not in _render(tmp_path, outcome)


def test_no_candidate_qualified_names_which_of_the_two_reasons_it_was(tmp_path: Path) -> None:
    assert "none earned a re-score" in _render(tmp_path, NOTHING_QUALIFIED)
    lost = _render(tmp_path, LOST_THE_HOLDOUT)
    assert "winner's curse" in lost and "50.0%" in lost


def test_a_latency_only_exclusion_does_not_blame_accuracy(tmp_path: Path) -> None:
    # 94.3% clears the 88.2% floor comfortably; only the 1,500 ms ceiling excluded it.
    slow = _result("c4", 70, cost_usd=0.14, differing=4, latency_ms=1900.0)
    outcome = _outcome(CONTROL, [slow], None, None, 0.84, "exhausted")
    html = _render(tmp_path, outcome, latency_ceiling_ms=1500.0)
    assert "held the accuracy floor" in html and "1,500 ms" in html
    assert "Accuracy is not the problem" in html
    assert "No configuration held the accuracy floor during the search" not in html


def test_a_holdout_excluded_only_on_latency_is_not_called_a_winners_curse(
    tmp_path: Path,
) -> None:
    slow = _result("c4", 30, cost_usd=0.06, differing=2, latency_ms=1900.0)
    outcome = _outcome(CONTROL, [SEARCHED], None, slow, 0.90, "exhausted")
    html = _render(tmp_path, outcome, latency_ceiling_ms=1500.0)
    assert "winner's curse" not in html
    assert "excluded only for its median latency of 1,900 ms" in html
    assert "Accuracy is not the problem here" in html


def test_a_genuine_accuracy_loss_on_the_holdout_is_still_named_as_one(tmp_path: Path) -> None:
    assert "winner's curse" in _render(tmp_path, LOST_THE_HOLDOUT, latency_ceiling_ms=1500.0)


def test_the_floor_equation_shows_the_floor_it_actually_used(tmp_path: Path) -> None:
    # 0.995 formatted to two places would print "x 0.99", an equation that does not reconcile.
    assert "× 0.995" in _render(tmp_path, PASSING, floor=0.995)


def test_nothing_partial_is_left_beside_the_published_report(tmp_path: Path) -> None:
    _render(tmp_path, PASSING)
    assert [path.name for path in tmp_path.iterdir()] == ["report.html"]


def test_an_inferred_spec_is_not_described_as_something_the_client_declared(
    tmp_path: Path,
) -> None:
    guessed = _render(tmp_path, PASSING, spec_was_inferred=True)
    assert "inferred from your baseline outputs" in guessed
    assert "declared in your specification" not in guessed
    assert "declared in your specification" in _render(tmp_path, PASSING)


def test_a_budget_stop_does_not_claim_every_variant_was_replayed(tmp_path: Path) -> None:
    stopped = _outcome(CONTROL, [SEARCHED], HOLDOUT, HOLDOUT, 0.90, "budget")
    html = _render(tmp_path, stopped)
    assert "the budget stopped the search" in html
    assert "every one was replayed" not in html


EVIL = '<script>alert("x")</script>'


def _hostile_result(records: int) -> CandidateResult:
    """Build a result whose candidate id, model, record ids and failed fields are all hostile."""
    candidate = Candidate(EVIL, EVIL, "Prompt", {})
    scores = [RecordScore(EVIL, False, [EVIL])] + [
        RecordScore(f"r{i:03d}", True, []) for i in range(records - 1)
    ]
    return CandidateResult.from_scores(candidate, scores, cost_usd=0.1, latency_p50_ms=100.0)


def test_every_interpolated_value_is_escaped(tmp_path: Path) -> None:
    # The control's id and model come from the client's call definition: hostile input too.
    control = _hostile_result(10)
    result = _hostile_result(10)
    spec = FieldSpec({EVIL: FieldRule.IGNORE}, {}, set())
    recommended = _outcome(control, [result], result, result, 0.9, "exhausted")
    html = _render(
        tmp_path,
        recommended,
        spec=spec,
        undeclared_fields=[EVIL],
        dropped_variants=[EVIL],
    )
    # Covers candidate_id, model, record_id, failed_fields, rule keys, undeclared and dropped.
    assert EVIL not in html and "&lt;script&gt;" in html


def test_the_holdout_failure_sentence_escapes_its_candidate_id(tmp_path: Path) -> None:
    result = _hostile_result(10)
    lost = _outcome(CONTROL, [result], None, result, 0.9, "exhausted")
    assert EVIL not in _render(tmp_path, lost)


def test_the_report_dates_itself_in_utc(tmp_path: Path) -> None:
    html = _render(tmp_path, PASSING)
    found = re.search(r"Generated <strong>(\d{4}-\d{2}-\d{2} \d{2}:\d{2}) UTC</strong>", html)
    assert found is not None  # the file travels; its age has to travel with it
    stamped = datetime.strptime(found.group(1), "%Y-%m-%d %H:%M").replace(tzinfo=UTC)
    assert abs((datetime.now(UTC) - stamped).total_seconds()) < 120


@pytest.mark.parametrize("ceiling", [None, 1500.0])
@pytest.mark.parametrize("latency_ms", [120.0, 1900.0])
@pytest.mark.parametrize("differing", [0, 4, 21, 70])
def test_failing_the_search_and_having_a_gate_to_name_are_the_same_thing(
    differing: int, latency_ms: float, ceiling: float | None
) -> None:
    # A third gate added to _passes without updating _failed_gate goes red here.
    result = _result("c", 70, cost_usd=0.1, differing=differing, latency_ms=latency_ms)
    failed = not _passes(result, 0.882, ceiling)
    assert failed == (_failed_gate(result, 0.882, ceiling) != "neither")


def test_a_budget_stop_before_the_first_candidate_explains_the_spend(tmp_path: Path) -> None:
    nothing_tried = _outcome(CONTROL, [], None, None, 0.70, "budget")
    html = _render(tmp_path, nothing_tried)
    assert "No candidate was tried at all" in html
    assert "The control ran and consumed the budget" in html
    assert "no conclusion about any candidate's accuracy is available" in html
    # The control was measured and charged for, so this would contradict the spend row.
    assert "nothing was measured" not in html
    assert "$0.70" in html
    # The outcome of a measurement that never happened, and a table row that does not exist.
    assert "No configuration held the accuracy floor during the search" not in html
    assert "the closest candidate in the table below" not in html


def test_a_mixed_failure_does_not_blame_accuracy_for_the_whole_field(tmp_path: Path) -> None:
    missed_floor = _result("c1", 70, cost_usd=0.14, differing=21, latency_ms=120.0)
    too_slow = _result("c2", 70, cost_usd=0.14, differing=4, latency_ms=1900.0)
    outcome = _outcome(CONTROL, [missed_floor, too_slow], None, None, 0.84, "exhausted")
    html = _render(tmp_path, outcome, latency_ceiling_ms=1500.0)
    assert "No configuration cleared both gates during the search" in html
    # c2 did hold the floor, so neither blanket sentence is true of this run.
    assert "No configuration held the accuracy floor during the search" not in html
    assert "Every configuration tried held the accuracy floor" not in html


def test_a_holdout_failing_both_gates_claims_neither_as_the_cause(tmp_path: Path) -> None:
    both = _result("c4", 30, cost_usd=0.06, differing=15, latency_ms=1900.0)
    outcome = _outcome(CONTROL, [SEARCHED], None, both, 0.90, "exhausted")
    html = _render(tmp_path, outcome, latency_ceiling_ms=1500.0)
    assert "did not qualify on held-out records" in html
    assert "50.0% accuracy at 1,900 ms median latency" in html
    assert "winner's curse" not in html
    assert "Accuracy is not the problem here" not in html


def test_two_latencies_that_differ_are_not_printed_as_the_same_number(tmp_path: Path) -> None:
    # Rounded to whole milliseconds both read "1,500 ms", an equation that does not reconcile.
    slow = _result("c4", 30, cost_usd=0.06, differing=2, latency_ms=1500.4)
    outcome = _outcome(CONTROL, [SEARCHED], None, slow, 0.90, "exhausted")
    html = _render(tmp_path, outcome, latency_ceiling_ms=1500.2)
    assert "1,500.4 ms against your ceiling of 1,500.2 ms" in html


def test_a_failed_publish_leaves_no_scratch_file_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: Path, target: str | Path) -> Path:
        raise OSError("no space left on device")

    monkeypatch.setattr(Path, "replace", boom)
    out = tmp_path / "report.html"
    with pytest.raises(OSError):
        render(PASSING, monthly_calls=None, out=out, floor=0.98, spec=SPEC)
    assert list(tmp_path.iterdir()) == []  # neither the report nor the scratch file beside it


def _paired(
    name: str,
    equivalents: Sequence[bool],
    *,
    cost_usd: float = 0.06,
    latency_ms: float = 120.0,
) -> CandidateResult:
    """Build a result whose records pass or fail exactly as listed, id by id."""
    return CandidateResult.from_scores(
        _candidate(name),
        [
            RecordScore(f"r{i:03d}", ok, [] if ok else ["answer"])
            for i, ok in enumerate(equivalents)
        ],
        cost_usd=cost_usd,
        latency_p50_ms=latency_ms,
    )


def test_the_recommendation_reports_the_record_by_record_disagreement(tmp_path: Path) -> None:
    # 30 held-out records: 20 both reproduce, 6 only the control, 3 only the candidate, 1 neither.
    control_holdout = _paired("control", [True] * 26 + [False] * 4, cost_usd=0.30)
    holdout = _paired("cheap", [True] * 20 + [False] * 6 + [True] * 3 + [False])
    outcome = _outcome(
        CONTROL, [SEARCHED], holdout, holdout, 0.90, "exhausted", control_holdout
    )
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.8)))
    assert "both reproduced your logged output on 20" in text
    assert "6 were reproduced by your unchanged configuration but not by the candidate" in text
    assert "3 the other way round" in text
    assert "Those 6 are the regression this run measured" in text
    # Control 26/30, candidate 23/30: the 10.0pp gap is (6 - 3) / 30, not the neither-record.
    assert "exactly level with" not in text
    assert "10.0 percentage points behind your unchanged configuration" in text
    assert "which is exactly those two counts against each other (6 against 3 of 30)" in text
    assert "make no difference to the comparison" in text
    assert "the rest of any gap" not in text


def test_the_holdout_verdict_uses_the_holdout_floor_not_the_search_floor(
    tmp_path: Path,
) -> None:
    # Search control 90% -> search floor 88.2%. Paired control 50% -> holdout floor 49%.
    paired = _paired("control", [True] * 15 + [False] * 15, cost_usd=0.30)
    holdout = _paired("cheap", [True] * 18 + [False] * 12)
    outcome = _outcome(CONTROL, [SEARCHED], holdout, holdout, 0.90, "exhausted", paired)
    rows = _section_rows(
        _render(tmp_path, outcome, floor=0.98), "Every configuration this run measured"
    )
    # 60% is under the search partition's floor and over the floor its own records set.
    assert rows["cheap (holdout re-score)"][2] == "60.0%"
    assert rows["cheap (holdout re-score)"][-1] == "pass"
    assert rows["cheap"][-1] == "pass"


def test_both_floors_are_shown_with_the_records_each_was_measured_on(tmp_path: Path) -> None:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, PASSING, floor=0.98)))
    assert "Control accuracy 90.0% over 70 search records. Search floor 88.2%" in text
    assert "scored 90.0% on the 30 held-out records" in text
    assert "the floor the recommendation had to clear was 88.2%" in text


# A control at 50% on the holdout sets a 49.0% floor, far under the search partition's 88.2%.
NOISY_PAIRED = _paired("control", [True] * 15 + [False] * 15, cost_usd=0.30)


def test_a_searched_row_is_judged_by_the_search_floor_not_the_holdouts(tmp_path: Path) -> None:
    searched = _result("cheap", 70, cost_usd=0.14, differing=28, failed_fields=["answer"])
    holdout = _paired("cheap", [True] * 18 + [False] * 12)
    outcome = _outcome(CONTROL, [searched], holdout, holdout, 0.90, "exhausted", NOISY_PAIRED)
    html = _render(tmp_path, outcome, floor=0.98)
    rows = _section_rows(html, "Every configuration this run measured")
    # 60.0% is below the 88.2% its own partition set and above the 49.0% the holdout set.
    assert rows["cheap"][2] == "60.0%"
    assert rows["cheap"][-1] == "fail"
    assert rows["cheap (holdout re-score)"][2] == "60.0%"
    assert rows["cheap (holdout re-score)"][-1] == "pass"
    # The diffs section repeats each verdict and must reach the same two answers.
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html))
    assert "28 of 70 records differed from the baseline (accuracy 60.0%, fail)" in text
    assert "12 of 30 records differed from the baseline (accuracy 60.0%, pass)" in text


def test_why_the_holdout_lost_names_the_gate_its_own_floor_implies(tmp_path: Path) -> None:
    slow = _paired("cheap", [True] * 18 + [False] * 12)
    slow = CandidateResult.from_scores(
        slow.candidate, slow.scores, cost_usd=0.06, latency_p50_ms=900.0
    )
    outcome = _outcome(CONTROL, [SEARCHED], None, slow, 0.90, "exhausted", NOISY_PAIRED)
    text = re.sub(
        r"\s+", " ", re.sub(r"<[^>]+>", "", _render(
            tmp_path, outcome, floor=0.98, latency_ceiling_ms=200.0
        ))
    )
    # Against the holdout's own 49.0% floor, 60.0% clears accuracy and only latency bit.
    assert "Accuracy is not the problem here: the ceiling is one you set" in text
    assert "winner's curse" not in text


def test_a_floor_that_rose_is_not_reported_as_the_winners_curse(tmp_path: Path) -> None:
    # The candidate scores 80% on both partitions. Only the control moved.
    searched = _result("cheap", 70, cost_usd=0.14, differing=14, failed_fields=["answer"])
    holdout = _paired("cheap", [True] * 24 + [False] * 6)
    perfect_paired = _paired("control", [True] * 30, cost_usd=0.30)
    noisy_control = _result("control", 70, cost_usd=0.70, differing=28, latency_ms=200.0)
    outcome = _outcome(
        noisy_control, [searched], None, holdout, 0.90, "exhausted", perfect_paired
    )
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.95)))
    assert "scored 80.0% on the held-out records, against 80.0% during the search" in text
    assert "would have cleared the 57.0% floor its search partition set" in text
    assert "the bar rose to 95.0%" in text
    assert "This is not the winner's curse" in text


def test_a_genuine_drop_between_partitions_is_still_the_winners_curse(tmp_path: Path) -> None:
    searched = _result("cheap", 70, cost_usd=0.14, differing=7, failed_fields=["answer"])
    dropped = _paired("cheap", [True] * 15 + [False] * 15)
    steady = _paired("control", [True] * 27 + [False] * 3, cost_usd=0.30)
    outcome = _outcome(CONTROL, [searched], None, dropped, 0.90, "exhausted", steady)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.98)))
    assert "That drop is the winner's curse" in text
    assert "not the winner's curse" not in text


def test_a_control_that_differs_across_the_split_beyond_sampling_is_flagged(
    tmp_path: Path,
) -> None:
    # 90% over 70 records against 50% over 30: the two 95% intervals do not overlap.
    outcome = _outcome(CONTROL, [SEARCHED], HOLDOUT, HOLDOUT, 0.90, "exhausted", NOISY_PAIRED)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.5)))
    assert "did not behave the same way on the two halves of your corpus" in text
    assert "90.0% of its own logged outputs on the search records and 50.0%" in text
    assert "do not overlap at 95% confidence" in text


def test_no_divergence_warning_when_the_two_control_runs_agree(tmp_path: Path) -> None:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, PASSING, floor=0.98)))
    assert "did not behave the same way on the two halves" not in text


def test_a_large_holdout_never_claims_zero_point_resolution(tmp_path: Path) -> None:
    big = _paired("cheap", [True] * 400)
    big_paired = _paired("control", [True] * 400, cost_usd=4.0)
    outcome = _outcome(CONTROL, [SEARCHED], big, big, 24.0, "exhausted", big_paired)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.98)))
    assert "roughly 0 percentage points" not in text
    assert "under 1 percentage point either way" in text


def test_holdout_records_with_no_counterpart_are_named_not_assumed(tmp_path: Path) -> None:
    # Control covers r000-r009 only: over those ten, 5 both, 3 only control, 1 only candidate.
    short_control = _paired("control", [True] * 8 + [False] * 2, cost_usd=0.10)
    holdout = _paired(
        "cheap", [True] * 5 + [False] * 3 + [True] + [False] + [True] * 20
    )
    outcome = _outcome(CONTROL, [SEARCHED], holdout, holdout, 0.90, "exhausted", short_control)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.5)))
    assert "on the same 10 records" in text
    assert "20 of the held-out records have no counterpart in the control run" in text
    assert "both reproduced your logged output on 5" in text
    # (3 - 1) / 10 = 20.0 points. Dividing by the thirty records run would say 6.7.
    assert "20.0 percentage points behind" in text
    assert "(3 against 1 of 10)" in text


def test_the_saving_is_priced_against_the_control_on_the_holdouts_records(
    tmp_path: Path,
) -> None:
    # Search control $0.010000 a call, paired control $0.020000, recommendation $0.002000.
    dearer_paired = _paired("control", [True] * 27 + [False] * 3, cost_usd=0.60)
    outcome = _outcome(
        CONTROL, [SEARCHED], HOLDOUT, HOLDOUT, 1.36, "exhausted", dearer_paired
    )
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.98)))
    # The recommendation was measured on the held-out records, so price the control there.
    assert "$0.020000 now against $0.002000 recommended" in text
    assert "saving of 90.0%" in text
    assert "$0.010000 now" not in text


def test_a_small_drop_under_a_large_floor_rise_still_names_the_floor(tmp_path: Path) -> None:
    # The candidate slipped two points; the bar it had to clear rose thirty-nine.
    searched = _result("cheap", 70, cost_usd=0.14, differing=7, failed_fields=["answer"])
    holdout = _paired("cheap", [True] * 22 + [False] * 3)
    risen = _paired("control", [True] * 25, cost_usd=0.25)
    noisy_control = _result("control", 70, cost_usd=0.70, differing=28, latency_ms=200.0)
    outcome = _outcome(noisy_control, [searched], None, holdout, 0.90, "exhausted", risen)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.98)))
    # 88.0% would have cleared the 58.8% its own partition set; the holdout's floor is 98.0%.
    assert "scored 88.0% on the held-out records, against 90.0% during the search" in text
    assert "would have cleared the 58.8% floor its search partition set" in text
    assert "the bar rose to 98.0%" in text
    assert "stricter faster than the candidate got worse" in text
    assert "winner's curse the holdout exists to catch" not in text


def test_the_headline_latency_compares_against_the_paired_control(tmp_path: Path) -> None:
    # Search control 200 ms, paired control 700 ms: the recommendation ran beside the latter.
    slow_paired = _paired("control", [True] * 27 + [False] * 3, cost_usd=0.30, latency_ms=700.0)
    outcome = _outcome(CONTROL, [SEARCHED], HOLDOUT, HOLDOUT, 0.90, "exhausted", slow_paired)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.98)))
    assert "Median latency 120 ms against the control's 700 ms on the same held-out records" in text
    assert "against the control's 200 ms" not in text


def test_a_single_disagreeing_record_reads_as_one(tmp_path: Path) -> None:
    control_holdout = _paired("control", [True] * 29 + [False], cost_usd=0.30)
    holdout = _paired("cheap", [True] * 28 + [False] + [True])
    outcome = _outcome(
        CONTROL, [SEARCHED], holdout, holdout, 0.90, "exhausted", control_holdout
    )
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.9)))
    assert "1 was reproduced by your unchanged configuration but not by the candidate" in text
    assert "That 1 is the regression this run measured" in text
    assert "1 were reproduced" not in text and "Those 1 are" not in text


def test_a_control_covering_more_records_is_rescored_over_the_matched_ones(
    tmp_path: Path,
) -> None:
    # The control ran 30 records and reproduced 29; over the 10 the holdout covers it got 8.
    wide_control = _paired(
        "control", [True] * 8 + [False] * 2 + [True] * 20, cost_usd=0.30
    )
    holdout = _paired("cheap", [True] * 10)
    outcome = _outcome(CONTROL, [SEARCHED], holdout, holdout, 0.90, "exhausted", wide_control)
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _render(tmp_path, outcome, floor=0.5)))
    # Its own total is 96.7%; quoting that against "the same 10 records" would be false.
    assert "scored 80.0% on the same 10 records" in text
    assert "96.7% on the same" not in text
