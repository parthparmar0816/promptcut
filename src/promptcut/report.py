"""Render one run's evidence as a single self-contained HTML file.

This is the only part of promptcut a client ever sees, and the artifact they forward to whoever
signs the invoice, so a number that is wrong here is not an internal defect but a false claim
made to someone who will act on it.

Three rules shape the whole module. Cost is always reported **per call**: the control ran on
the search partition and a recommendation on the holdout, those partitions hold different
numbers of records, and subtracting their totals would manufacture a saving out of the split
ratio alone. Only structured results reach this file: no exception text, no provider stderr and
no client output values, because the report travels further than the machine that made it. And
every interpolated string is escaped, since client field names and record ids are the one place
a ``<script>`` can arrive from.
"""

import html
import math
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from promptcut.models import CandidateResult, FieldRule, FieldSpec, RecordScore
from promptcut.search import SearchOutcome, _passes

MAX_SAMPLE_DIFFS = 5

_STYLE = """
body { font: 15px/1.55 system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
  color: #16181d; background: #fff; margin: 0 auto; padding: 2.5rem 1.5rem; max-width: 62rem; }
h1 { font-size: 1.6rem; margin: 0 0 1rem; }
h2 { font-size: 1.15rem; margin: 2.2rem 0 .5rem; border-bottom: 1px solid #e3e5ea;
  padding-bottom: .3rem; }
h3 { font-size: 1rem; margin: 1.4rem 0 .3rem; }
table { border-collapse: collapse; width: 100%; margin: .6rem 0; font-size: .92rem; }
th, td { text-align: left; padding: .4rem .6rem; border-bottom: 1px solid #e3e5ea;
  vertical-align: top; }
th { background: #f6f7f9; font-weight: 600; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.pass { color: #15663a; font-weight: 600; }
.fail { color: #9a2419; font-weight: 600; }
.headline { border: 2px solid #16181d; border-radius: 6px; padding: 1rem 1.25rem; }
.headline p { margin: .4rem 0; }
.big { font-size: 1.3rem; font-weight: 700; }
.note { color: #4a4f59; font-size: .88rem; }
.dateline { color: #4a4f59; font-size: .95rem; margin: -.5rem 0 1.3rem; }
.warn { background: #fff6e5; border-left: 4px solid #c47d00; padding: .6rem .9rem;
  margin: .6rem 0; }
ul { margin: .4rem 0 .4rem 1.3rem; padding: 0; }
code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .9em; }
"""


def _esc(value: object) -> str:
    """Escape a value for HTML text, so a client field name can never become markup."""
    return html.escape(str(value))


def _pct(fraction: float) -> str:
    """Format a fraction as a percentage."""
    return f"{fraction:.1%}"


def _money(amount: float) -> str:
    """Format a monthly or run total in dollars."""
    return f"${amount:,.2f}"


def _rate(amount: float) -> str:
    """Format a per-call rate, which is small enough to need six decimal places."""
    return f"${amount:.6f}"


def _per_call(result: CandidateResult) -> float:
    """Return one call's measured cost.

    Args:
        result: A run's aggregate result.

    Returns:
        The run's total cost divided by the records it scored. Totals are never comparable
        between runs on different partitions; this is the figure that is.
    """
    return result.cost_usd / len(result.scores)


def _regressions(result: CandidateResult) -> list[RecordScore]:
    """Return the records a candidate did not reproduce.

    Args:
        result: A run's aggregate result.

    Returns:
        Every score whose ``equivalent`` is False. ``equivalent`` is the sole authority:
        a structural mismatch and a judged-not-equivalent record both carry no failed fields.
    """
    return [s for s in result.scores if not s.equivalent]


def _labelled(
    outcome: SearchOutcome, search_floor: float, holdout_floor: float
) -> list[tuple[str, CandidateResult, float]]:
    """Pair every replayed candidate with its label and the floor its own partition set.

    Args:
        outcome: The search outcome.
        search_floor: The already-multiplied floor measured on the search partition.
        holdout_floor: The already-multiplied floor measured on the holdout's own records.

    Returns:
        The searched candidates in run order, then the holdout re-score if one happened. The
        holdout carries the winner's id, so it is labelled apart from its search-partition row.
        Each row carries the floor of the partition it was scored on, so no verdict is decided
        by a floor measured on records that row never saw.
    """
    rows = [(r.candidate.candidate_id, r, search_floor) for r in outcome.searched]
    if outcome.holdout is not None:
        rows.append(
            (
                f"{outcome.holdout.candidate.candidate_id} (holdout re-score)",
                outcome.holdout,
                holdout_floor,
            )
        )
    return rows


def _verdict(result: CandidateResult, floor_accuracy: float, ceiling: float | None) -> str:
    """Render a candidate's pass or fail.

    Args:
        result: The run to judge.
        floor_accuracy: The already-multiplied floor, ``control.accuracy * floor``.
        ceiling: The median latency a candidate may not exceed, or None.

    Returns:
        A span reading pass or fail, decided by the search's own predicate so that the table
        and the search can never disagree about who qualified.
    """
    if _passes(result, floor_accuracy, ceiling):
        return '<span class="pass">pass</span>'
    return '<span class="fail">fail</span>'


def _failed_gate(result: CandidateResult, floor_accuracy: float, ceiling: float | None) -> str:
    """Name which of the two gates a result did not clear.

    Args:
        result: The run to examine.
        floor_accuracy: The already-multiplied floor.
        ceiling: The median latency a candidate may not exceed, or None.

    Returns:
        "accuracy", "latency", "both", or "neither" when it cleared both. The two conditions
        restate the halves of ``_passes`` because the report has to say *which* one bit, and a
        headline that blames accuracy for a latency exclusion sends a client to fix the wrong
        thing. "latency" is only ever returned when a ceiling was set.
    """
    accuracy_ok = result.accuracy >= floor_accuracy
    latency_ok = ceiling is None or result.latency_p50_ms <= ceiling
    if accuracy_ok and latency_ok:
        return "neither"
    if accuracy_ok:
        return "latency"
    if latency_ok:
        return "accuracy"
    return "both"


def _why_none_passed(
    searched: list[CandidateResult], floor_accuracy: float, ceiling: float | None
) -> str:
    """Explain why the search produced nothing to re-score.

    Args:
        searched: Every candidate the search ran.
        floor_accuracy: The already-multiplied floor.
        ceiling: The median latency a candidate may not exceed, or None.

    Returns:
        A sentence naming the gate that actually bit, or, when the budget stopped the search
        before the first candidate ran, saying that the control consumed it and no candidate
        was measured. The control itself did run and was paid for, which is why the budget was
        gone, so "nothing was measured" would contradict the spend figure on the page. A
        candidate
        excluded only for latency held accuracy comfortably, and the ceiling is the client's
        own to relax, so blaming accuracy there would send them to fix something that is not
        broken; reporting the outcome of a measurement that never happened would be worse
        still, since there is no result to describe.
    """
    if not searched:
        return (
            "<strong>No candidate was tried at all.</strong> The control ran and consumed the "
            "budget, leaving nothing to replay a candidate with. The control's own accuracy "
            "below is therefore the only thing this run measured, and no conclusion about any "
            "candidate's accuracy is available. Raise <code>budget_usd</code> and run again."
        )
    gates = {_failed_gate(r, floor_accuracy, ceiling) for r in searched}
    if ceiling is not None and gates == {"latency"}:
        return (
            "Every configuration tried held the accuracy floor, and each was excluded only for "
            f"exceeding the latency ceiling of {ceiling:,g} ms. Accuracy is not the problem "
            "here: the ceiling is one you set, and relaxing it may be all this needs."
        )
    if ceiling is not None and "latency" in gates:
        return (
            "No configuration cleared both gates during the search. Some held the accuracy "
            f"floor and were excluded for exceeding the latency ceiling of {ceiling:,g} ms; "
            "the table below gives each candidate's accuracy and latency separately."
        )
    return (
        "No configuration held the accuracy floor during the search, so none earned a re-score "
        "on the held-out records."
    )


def _why_the_holdout_lost(
    outcome: SearchOutcome,
    holdout: CandidateResult,
    floor_accuracy: float,
    holdout_floor: float,
    ceiling: float | None,
) -> str:
    """Explain why the search's winner did not survive its holdout re-score.

    Args:
        outcome: What the search measured, for the winner's own search-partition score.
        holdout: The winner's holdout result, which did not qualify.
        floor_accuracy: The already-multiplied floor from the search partition.
        holdout_floor: The already-multiplied floor the holdout was judged against.
        ceiling: The median latency a candidate may not exceed, or None.

    Returns:
        A sentence naming what actually bit. The winner's curse is only named when the
        candidate's own accuracy fell between the two partitions. A candidate that held its
        score while the floor rose beneath it was not unlucky in the search, and saying so
        would be a false diagnosis; so would calling a latency exclusion a curse.
    """
    name = f"<code>{_esc(holdout.candidate.candidate_id)}</code>"
    gate = _failed_gate(holdout, holdout_floor, ceiling)
    if ceiling is not None and gate == "latency":
        return (
            f"{name} held the accuracy floor on the held-out records "
            f"({_pct(holdout.accuracy)}), and was excluded only for its median latency of "
            f"{holdout.latency_p50_ms:,g} ms against your ceiling of {ceiling:,g} ms. "
            "Accuracy is not the problem here: the ceiling is one you set."
        )
    if gate == "accuracy":
        searched = next(
            (
                r
                for r in outcome.searched
                if r.candidate.candidate_id == holdout.candidate.candidate_id
            ),
            None,
        )
        paired = outcome.control_holdout
        # It cleared the bar its own search partition set; only a risen floor excluded it.
        floor_rose = holdout.accuracy >= floor_accuracy and holdout_floor > floor_accuracy
        if paired is not None and floor_rose:
            own = (
                ""
                if searched is None
                else f", against {_pct(searched.accuracy)} during the search"
            )
            return (
                f"{name} scored {_pct(holdout.accuracy)} on the held-out records{own}, which "
                f"would have cleared the {_pct(floor_accuracy)} floor its search partition "
                "set. What excluded it is that the floor moved: your unchanged configuration "
                f"reproduced {_pct(paired.accuracy)} of its own outputs on the held-out "
                f"records against {_pct(outcome.control.accuracy)} on the search records, so "
                f"the bar rose to {_pct(holdout_floor)}. This is not the winner's curse — the "
                "comparison got stricter faster than the candidate got worse."
            )
        return (
            f"{name} held the floor during the search, then scored "
            f"{_pct(holdout.accuracy)} on held-out records it had never seen, below the "
            f"{_pct(holdout_floor)} floor those records set. That drop is the winner's curse "
            "the holdout exists to catch, and it is reported as a failure rather than a "
            "recommendation."
        )
    return (
        f"{name} held the floor during the search, then did not qualify on held-out records it "
        f"had never seen: {_pct(holdout.accuracy)} accuracy at "
        f"{holdout.latency_p50_ms:,g} ms median latency. The table below gives both against "
        "the floor and the ceiling."
    )


_Z_95 = 1.959964
"""The normal quantile for a two-sided 95% interval."""


def _wilson_interval(correct: int, total: int) -> tuple[float, float]:
    """Return the 95% Wilson score interval for a binomial proportion.

    Args:
        correct: Records reproduced.
        total: Records scored; at least one.

    Returns:
        The lower and upper bounds as fractions. Wilson rather than the textbook normal
        interval, which collapses to zero width at 0% or 100% and so would claim certainty
        from a holdout that happened to pass every record.
    """
    p = correct / total
    z2 = _Z_95**2
    centre = (p + z2 / (2 * total)) / (1 + z2 / total)
    half = _Z_95 * math.sqrt(p * (1 - p) / total + z2 / (4 * total**2)) / (1 + z2 / total)
    return max(0.0, centre - half), min(1.0, centre + half)


def _paired_counts(
    control: CandidateResult, holdout: CandidateResult
) -> tuple[int, int, int, int]:
    """Count, record by record, where the control and the candidate disagreed.

    Args:
        control: The control replayed on the holdout's records.
        holdout: The recommendation's result on those same records.

    Returns:
        Records only the control reproduced, records only the candidate reproduced, records
        both reproduced, and how many of the holdout's records had a counterpart in the
        control at all. A record with no counterpart falls into none of the first three:
        without a pair it is evidence about neither configuration, and the fourth count is
        what lets the caller say how many records the comparison actually rests on rather
        than assuming the two runs covered the same set.
    """
    by_id = {s.record_id: s.equivalent for s in control.scores}
    only_control = sum(
        1 for s in holdout.scores if by_id.get(s.record_id) is True and not s.equivalent
    )
    only_candidate = sum(
        1 for s in holdout.scores if by_id.get(s.record_id) is False and s.equivalent
    )
    both = sum(1 for s in holdout.scores if by_id.get(s.record_id) is True and s.equivalent)
    matched = sum(1 for s in holdout.scores if s.record_id in by_id)
    return only_control, only_candidate, both, matched


def _was(count: int) -> str:
    """Return the verb agreeing with a record count."""
    return "was" if count == 1 else "were"


def _those(count: int) -> str:
    """Return the subject and verb naming a record count, agreeing in number."""
    return "That 1 is" if count == 1 else f"Those {count} are"


def _resolution(low: float, high: float) -> str:
    """Describe how far apart two accuracies must be before this interval can tell them apart.

    Args:
        low: The interval's lower bound.
        high: The interval's upper bound.

    Returns:
        A phrase in percentage points. A half-width under half a point is reported as "under
        1 percentage point" rather than rounded to "roughly 0", which would claim a precision
        no finite sample has.
    """
    half = (high - low) / 2 * 100
    return "under 1 percentage point" if half < 0.5 else f"roughly {half:.0f} percentage points"


def _control_divergence(control: CandidateResult, paired: CandidateResult) -> str:
    """Warn when the control's two runs disagree by more than sampling explains.

    Args:
        control: The control measured on the search partition.
        paired: The control measured on the holdout partition.

    Returns:
        A warning when the two 95% intervals do not overlap, and an empty string otherwise.
        Non-overlap is the test rather than a chosen number of points, so this says only what
        the two runs measured. It never changes the verdict; whether such a split should be
        refused outright is a policy this tool does not set.
    """
    s_low, s_high = _wilson_interval(
        sum(s.equivalent for s in control.scores), len(control.scores)
    )
    h_low, h_high = _wilson_interval(sum(s.equivalent for s in paired.scores), len(paired.scores))
    if s_low <= h_high and h_low <= s_high:
        return ""
    return (
        '<p class="warn"><strong>Your unchanged configuration did not behave the same way on '
        f"the two halves of your corpus.</strong> It reproduced {_pct(control.accuracy)} of its "
        f"own logged outputs on the search records and {_pct(paired.accuracy)} on the held-out "
        "ones, and those two measurements do not overlap at 95% confidence, so the difference "
        "is more than sampling explains. This pipeline's self-noise is not stable across the "
        "split: neither floor characterises it on its own, and anything below applies to the "
        "records it was measured on and no others.</p>"
    )


def _holdout_disclosure(
    control: CandidateResult, holdout: CandidateResult, floor_accuracy: float
) -> str:
    """Say what the holdout's accuracy can and cannot establish against the floor.

    Args:
        control: The control replayed on the holdout's own records, which set this floor.
        holdout: The recommendation's result on those same held-out records.
        floor_accuracy: The already-multiplied floor, measured on these records.

    Returns:
        The holdout accuracy with its 95% interval, the control's accuracy on the same records,
        the record-by-record disagreement between the two, and a warning when the interval's
        lower bound falls below the effective floor. The warning never changes the verdict: it
        is the reader's to weigh, not ours to withhold the result over.
    """
    total = len(holdout.scores)
    correct = sum(s.equivalent for s in holdout.scores)
    low, high = _wilson_interval(correct, total)
    only_control, only_candidate, both, matched = _paired_counts(control, holdout)
    # Both figures are recomputed over the matched records; the control's own total may cover
    # records the holdout never ran, and quoting that against "the same N" would be false.
    control_here = (both + only_control) / matched if matched else 0.0
    behind_pp = (only_control - only_candidate) / matched * 100 if matched else 0.0
    if behind_pp > 0:
        standing = f"{behind_pp:.1f} percentage points behind"
    elif behind_pp < 0:
        standing = f"{-behind_pp:.1f} percentage points ahead of"
    else:
        standing = "exactly level with"
    unmatched = (
        ""
        if matched == total
        else (
            f" {total - matched} of the held-out records have no counterpart in the control "
            "run and are left out of these counts."
        )
    )
    parts = [
        f"<p>Held-out accuracy <strong>{_pct(holdout.accuracy)}</strong> ({correct} of {total} "
        f"records), with a binomial 95% interval of {_pct(low)} to {_pct(high)}. Your unchanged "
        f"configuration scored {_pct(control_here)} on <strong>the same {matched} "
        f"records</strong>, so the two percentages are a like-for-like comparison.{unmatched}</p>",
        f"<p>Record by record: both reproduced your logged output on {both}; "
        f"<strong>{only_control}</strong> {_was(only_control)} reproduced by your unchanged "
        f"configuration but not by the candidate; {only_candidate} the other way round. "
        f"{_those(only_control)} the regression this run measured. The candidate is "
        f"{standing} your unchanged configuration here, "
        f"which is exactly those two counts against each other ({only_control} against "
        f"{only_candidate} of {matched}); records neither configuration reproduced count "
        "against both equally and make no difference to the comparison.</p>",
        f'<p class="note">A holdout of {total} records can only tell accuracies apart that '
        f"differ by {_resolution(low, high)} either way. It "
        "can establish only that accuracy is probably no lower than the interval's lower "
        "bound, so it cannot show the candidate sits at or above the floor unless that bound "
        "does. Scoring both on the same records removes the part of that uncertainty the two "
        f"share; it does not remove the uncertainty of having only {total} records.</p>",
    ]
    if low < floor_accuracy:
        parts.append(
            f'<p class="warn"><strong>The interval\'s lower bound ({_pct(low)}) is below the '
            f"effective floor ({_pct(floor_accuracy)}).</strong> On these {total} held-out "
            "records alone, a true accuracy under the floor cannot be ruled out.</p>"
        )
    return "\n".join(parts)


def _headline(
    outcome: SearchOutcome,
    floor: float,
    floor_accuracy: float,
    holdout_floor: float,
    ceiling: float | None,
) -> str:
    """Render the recommendation, or its explicit absence, beside the floor it had to clear.

    Args:
        outcome: What the search measured.
        floor: The share of the control's accuracy a candidate had to hold.
        floor_accuracy: The already-multiplied floor from the search partition.
        holdout_floor: The already-multiplied floor from the holdout's own records, which is
            the one a recommendation had to clear.
        ceiling: The median latency a candidate may not exceed, or None.

    Returns:
        The headline block: the recommendation or an explicit "No candidate qualified" with
        the reason that actually applied, and each control's accuracy beside the floor it set,
        since neither number means anything without the other.

    Raises:
        ValueError: If a holdout was scored without the control that sets its floor. The
            outcome's own invariant forbids this; the check is here because report.py is
            reached with outcomes this module did not build.
    """
    control = outcome.control
    paired = outcome.control_holdout
    parts = ['<div class="headline">']
    recommended = outcome.recommended
    if recommended is None:
        parts.append('<p class="big">No candidate qualified.</p>')
        if outcome.holdout is None:
            why = _why_none_passed(outcome.searched, floor_accuracy, ceiling)
        else:
            why = _why_the_holdout_lost(
                outcome, outcome.holdout, floor_accuracy, holdout_floor, ceiling
            )
        # With nothing searched there is no candidate in the table for that tail to point at.
        tail = (
            " This run recommends no change, and the closest candidate in the table below is "
            "not a recommendation."
            if outcome.searched
            else ""
        )
        parts.append(f"<p>{why}{tail}</p>")
    else:
        parts.append(
            f'<p class="big">Recommended: <code>{_esc(recommended.candidate.candidate_id)}</code>'
            "</p>"
        )
        parts.append(
            f"<p>Model <code>{_esc(recommended.candidate.model)}</code>, scored on "
            f"{len(recommended.scores)} held-out records that the search never touched.</p>"
        )
        if paired is None:
            raise ValueError("a holdout score cannot be reported without its paired control")
        parts.append(
            f"<p>Median latency {recommended.latency_p50_ms:,g} ms against the control's "
            f"{paired.latency_p50_ms:,g} ms on the same held-out records.</p>"
        )
        parts.append(_holdout_disclosure(paired, recommended, holdout_floor))
    parts.append(
        f"<p>Control accuracy <strong>{_pct(control.accuracy)}</strong> over "
        f"{len(control.scores)} search records. Search floor "
        f"<strong>{_pct(floor_accuracy)}</strong> = {_pct(control.accuracy)} × {floor:g}.</p>"
    )
    if paired is not None:
        parts.append(
            f"<p>The same configuration scored <strong>{_pct(paired.accuracy)}</strong> on the "
            f"{len(paired.scores)} held-out records, so the floor the recommendation had to "
            f"clear was <strong>{_pct(holdout_floor)}</strong> = {_pct(paired.accuracy)} × "
            f"{floor:g}. A candidate is judged against the floor measured on the records it "
            "was scored on, never against the other partition's.</p>"
        )
        parts.append(_control_divergence(control, paired))
    parts.append(
        '<p class="note">The floor is relative, never absolute. The control is your own '
        "unchanged configuration replayed against its own logged outputs, so the gap between "
        "its accuracy and 100% is this pipeline's own sampling noise, not a regression. Read "
        "the two numbers together: an impressive-looking accuracy means nothing without the "
        "floor it was measured against.</p>"
    )
    parts.append("</div>")
    return "\n".join(parts)


def _projection(outcome: SearchOutcome, monthly_calls: int | None) -> str:
    """Render what the run measured per call, and a monthly figure only when volume is known.

    Args:
        outcome: What the search measured.
        monthly_calls: The client's real monthly volume, or None.

    Returns:
        The per-call rates and the percentage saving, which are measured and need no
        assumption, plus a monthly projection only when a real volume was supplied. With no
        volume there is no monthly figure: extrapolating one would assume the exported sample
        is a month of traffic, and a sample is exported precisely because there is more of it.
        That guess would be the first number a reader's eye lands on, and a fabricated headline
        discredits every measured number under it.
    """
    heading = "<h2>What this saves</h2>"
    recommended = outcome.recommended
    if recommended is None:
        return (
            f"{heading}\n<p>No candidate qualified, so there is no saving to project. "
            "Changing nothing costs nothing.</p>"
        )
    # The recommendation was measured on the holdout, so price the control there too.
    paired = outcome.control_holdout
    now = _per_call(outcome.control if paired is None else paired)
    after = _per_call(recommended)
    saving = now - after
    if saving <= 0:
        return (
            f"{heading}\n<p>The recommended configuration does not cost less per call than "
            f"the control ({_rate(after)} against {_rate(now)}), so there is <strong>no "
            "saving</strong> to project. It qualified on accuracy and latency alone.</p>"
        )
    # Reachable only when saving > 0, which forces now > after >= 0, so now is never zero.
    share = _pct(saving / now)
    measured = (
        f"<p>Measured, per call: <strong>{_rate(now)}</strong> now against "
        f"<strong>{_rate(after)}</strong> recommended — a saving of <strong>{share}</strong> "
        "of this call site's spend.</p>"
    )
    if monthly_calls is None:
        return (
            f"{heading}\n{measured}\n"
            '<p class="warn"><strong>No monthly figure is given</strong>, because no monthly '
            "call volume was supplied. Extrapolating one from this sample would assume the "
            "sample is a month of your traffic, and it almost never is: a sample is exported "
            "precisely because there is far more of it. Rather than lead with a fabricated "
            "number, promptcut reports only what it measured. Supply your real monthly volume "
            "(<code>monthly_calls</code> in the run configuration), or apply the percentage "
            "above to an actual bill — the percentage is the same either way.</p>"
        )
    rows = [
        ("Current monthly cost", _money(now * monthly_calls)),
        ("Recommended monthly cost", _money(after * monthly_calls)),
        ("Monthly saving", f"{_money(saving * monthly_calls)} ({share})"),
    ]
    body = "\n".join(
        f'<tr><th>{label}</th><td class="num">{value}</td></tr>' for label, value in rows
    )
    return (
        f"{heading}\n{measured}\n<h3>Monthly projection</h3>\n"
        f"<p>Using the <strong>supplied</strong> monthly volume of {monthly_calls:,} calls, "
        "with the per-call rates measured on this run's sample.</p>\n"
        f"<table>{body}</table>"
    )


def _candidate_table(
    outcome: SearchOutcome, floor_accuracy: float, holdout_floor: float, ceiling: float | None
) -> str:
    """Render every run of this search as one row, costed per call.

    Args:
        outcome: What the search measured.
        floor_accuracy: The already-multiplied floor from the search partition.
        holdout_floor: The already-multiplied floor from the holdout's own records.
        ceiling: The median latency a candidate may not exceed, or None.

    Returns:
        Both control rows, then every candidate and the holdout re-score, with a note saying
        why only the per-call column compares across rows and that a verdict covers the
        records in its own row alone. Each control is shown on the partition it ran on,
        because the floor a row is judged against is the one measured beside it.
    """
    header = (
        "<tr><th>Configuration</th><th>Model</th><th class=\"num\">Accuracy</th>"
        "<th class=\"num\">Records</th><th class=\"num\">Cost per call</th>"
        "<th class=\"num\">Median latency</th><th>Verdict</th></tr>"
    )
    control = outcome.control

    def _control_row(result: CandidateResult, where: str, verdict: str) -> str:
        """Render one control run, named by the partition it ran on."""
        return (
            f"<tr><td><code>{_esc(result.candidate.candidate_id)}</code> (your unchanged "
            f"configuration, {where})</td>"
            f"<td><code>{_esc(result.candidate.model)}</code></td>"
            f'<td class="num">{_pct(result.accuracy)}</td>'
            f'<td class="num">{len(result.scores)}</td>'
            f'<td class="num">{_rate(_per_call(result))}</td>'
            f'<td class="num">{result.latency_p50_ms:,g} ms</td>'
            f"<td>{verdict}</td></tr>"
        )

    rows = [_control_row(control, "search records", "sets the search floor")]
    if outcome.control_holdout is not None:
        rows.append(
            _control_row(outcome.control_holdout, "held-out records", "sets the holdout floor")
        )
    for label, result, row_floor in _labelled(outcome, floor_accuracy, holdout_floor):
        rows.append(
            f"<tr><td><code>{_esc(label)}</code></td>"
            f"<td><code>{_esc(result.candidate.model)}</code></td>"
            f'<td class="num">{_pct(result.accuracy)}</td>'
            f'<td class="num">{len(result.scores)}</td>'
            f'<td class="num">{_rate(_per_call(result))}</td>'
            f'<td class="num">{result.latency_p50_ms:,g} ms</td>'
            f"<td>{_verdict(result, row_floor, ceiling)}</td></tr>"
        )
    ceiling_note = (
        f" A candidate whose median latency exceeded {ceiling:,g} ms fails whatever its "
        "accuracy." if ceiling is not None else ""
    )
    return (
        "<h2>Every configuration this run measured</h2>\n"
        f"<table>{header}{''.join(rows)}</table>\n"
        '<p class="note">Cost per call is each run\'s measured total divided by the number of '
        "records it scored. The control ran on the search partition and the holdout re-score "
        "on the held-out partition, which hold different numbers of records, so only the "
        "per-call column is comparable between rows. A verdict is about the records in that "
        "row alone: a recommendation has to pass twice, once during the search and again on "
        f"held-out records it has never seen.{ceiling_note}</p>"
    )


def _run_facts(outcome: SearchOutcome, errored_records: int, dropped: Sequence[str]) -> str:
    """Render what the run covered, what it skipped, and what it spent.

    Args:
        outcome: What the search measured.
        errored_records: Records whose production call failed and which were never scored.
        dropped: Ids of prompt variants dropped as duplicates of an earlier variant.

    Returns:
        The run-facts table, the note on errored records, and either the dropped variants or
        a statement that none were dropped as duplicates. ``spend_usd`` is the only total in
        the whole report: money actually spent on the run. It is never compared with anything,
        because relating a total to a per-call figure is the partition-ratio error every other
        figure here is shaped to avoid.
    """
    holdout = outcome.holdout
    held = (
        f"{len(holdout.scores)}"
        if holdout is not None
        else "none — no candidate qualified for a holdout re-score"
    )
    stopped = (
        "every candidate was tried"
        if outcome.stopped_reason == "exhausted"
        else "the budget stopped the search before every candidate was tried"
    )
    rows = [
        ("Records scored in the search", str(len(outcome.control.scores))),
        ("Records held out and re-scored", held),
        ("Records excluded from scoring (errored or empty baseline)", str(errored_records)),
        ("Candidates replayed", str(len(outcome.searched))),
        ("Search ended because", stopped),
        # The one deliberate total here; see this function's docstring.
        ("Total spend for this run", _money(outcome.spend_usd)),
    ]
    body = "\n".join(f"<tr><th>{label}</th><td>{value}</td></tr>" for label, value in rows)
    if dropped:
        items = "".join(f"<li><code>{_esc(v)}</code></li>" for v in dropped)
        variants = (
            "<p>These prompt variants were <strong>dropped as a duplicate</strong> of an "
            f"earlier variant and never replayed:</p><ul>{items}</ul>"
            '<p class="note">A variant is dropped when its text is identical to one already '
            "in the list, which is what a mechanical transform does when it has nothing to "
            "change. Replaying it would have cost money to measure the same prompt twice.</p>"
        )
    else:
        variants = "<p>No prompt variant was dropped as a duplicate.</p>"
    return (
        "<h2>What this run covered</h2>\n"
        f"<table>{body}</table>\n"
        '<p class="note">Excluded records are ones whose production call failed in your own '
        "logs, or whose baseline output was empty: a call that produced nothing is not "
        "evidence that a candidate reproduced anything. They were never replayed or scored, "
        "so they are not a regression this run caused — but they are part of your traffic, "
        "which is why the count is here.</p>\n"
        f"{variants}"
    )


def _comparison_rules(spec: FieldSpec, undeclared: Sequence[str], inferred: bool) -> str:
    """Render the comparison rules, leading with the two that can hide a regression.

    Args:
        spec: The rules the run scored with.
        undeclared: Fields seen in the baseline outputs that the spec does not declare.
        inferred: Whether promptcut guessed these rules from the data rather than being told
            them. An inferred spec declares every field it saw by construction, so calling it
            "declared" would be a hollow reassurance about a guess.

    Returns:
        The comparison-rules section: the ignored fields and the undeclared fields first,
        because those are the two lists where a regression can hide, then every rule in force.
    """
    ignored = sorted(f for f, rule in spec.rules.items() if rule is FieldRule.IGNORE)
    parts = ["<h2>How outputs were compared</h2>"]
    if ignored:
        items = "".join(f"<li><code>{_esc(f)}</code></li>" for f in ignored)
        parts.append(
            '<div class="warn"><p>These fields were <strong>never compared</strong>. Any '
            f"difference in them passed:</p><ul>{items}</ul>"
            "<p>Read this list. <code>ignore</code> is the one rule that fails toward a false "
            "pass: an extracted appointment time looks exactly like a regenerated timestamp, "
            "and only a human who knows the data can tell the two apart.</p></div>"
        )
    else:
        parts.append("<p>No field was set to <code>ignore</code>; every field was compared.</p>")
    if undeclared:
        items = "".join(f"<li><code>{_esc(f)}</code></li>" for f in undeclared)
        parts.append(
            "<div class=\"warn\"><p>These fields appear in the baseline outputs but the "
            f"specification does not declare them:</p><ul>{items}</ul>"
            "<p>An undeclared field falls back to the <code>text</code> rule, so a judge's "
            "opinion decides whether it matched rather than an exact comparison. A mistyped "
            "key in the specification looks exactly like this.</p></div>"
        )
    elif inferred:
        parts.append(
            '<p>These rules were <strong>inferred from your baseline outputs</strong>, not '
            "declared by you. Every field that appears in the outputs therefore has a rule, "
            "but promptcut guessed which rule. Check the table below: an inferred rule is the "
            "cheapest thing in this report to get wrong.</p>"
        )
    else:
        parts.append(
            "<p>Every field seen in the baseline outputs is declared in your specification.</p>"
        )
    header = '<tr><th>Field</th><th>Rule</th><th class="num">Tolerance</th></tr>'
    rows = "".join(
        f"<tr><td><code>{_esc(field)}</code></td>"
        f"<td>{_esc(spec.rules[field].value)}"
        f"{' (order significant)' if field in spec.order_significant else ''}</td>"
        f'<td class="num">{_tolerance(spec, field)}</td></tr>'
        for field in sorted(spec.rules)
    )
    parts.append(f"<h3>Every declared field</h3>\n<table>{header}{rows}</table>")
    return "\n".join(parts)


def _tolerance(spec: FieldSpec, field: str) -> str:
    """Render a field's tolerance, blank unless the rule is one a tolerance applies to."""
    if spec.rules[field] is not FieldRule.NUMERIC:
        return ""
    return f"{spec.tolerances.get(field, 0.0):g}"


def _diff_row(score: RecordScore) -> str:
    """Render one record that did not reproduce, naming a field only when one was at fault.

    Args:
        score: A record score whose ``equivalent`` is False.

    Returns:
        A table row naming the fields that differed, or saying the whole output differed when
        none was at fault — a structural mismatch or a judged-not-equivalent record carries no
        failed field, and rendering that as "0 fields failed" would read as a pass.
    """
    if score.failed_fields:
        fields = ", ".join(f"<code>{_esc(f)}</code>" for f in score.failed_fields)
        what = f"fields that differed: {fields}"
    else:
        what = (
            "the whole output differed — no single field was at fault, because the structure "
            "did not match or the judge found the text not equivalent"
        )
    return f"<tr><td><code>{_esc(score.record_id)}</code></td><td>{what}</td></tr>"


def _diffs(
    outcome: SearchOutcome, floor_accuracy: float, holdout_floor: float, ceiling: float | None
) -> str:
    """Render a sample of the records each candidate failed to reproduce.

    Args:
        outcome: What the search measured.
        floor_accuracy: The already-multiplied floor from the search partition.
        holdout_floor: The already-multiplied floor from the holdout's own records.
        ceiling: The median latency a candidate may not exceed, or None.

    Returns:
        One block per candidate that did not reproduce every record, each naming how many of
        how many differed and sampling up to MAX_SAMPLE_DIFFS of them. The client adjudicates
        these; we never overrule a flagged difference on their behalf.
    """
    blocks = []
    for label, result, row_floor in _labelled(outcome, floor_accuracy, holdout_floor):
        regressions = _regressions(result)
        if not regressions:
            continue
        shown = regressions[:MAX_SAMPLE_DIFFS]
        rows = "".join(_diff_row(s) for s in shown)
        sample = f" Showing the first {len(shown)}." if len(shown) < len(regressions) else ""
        blocks.append(
            f"<h3><code>{_esc(label)}</code></h3>\n"
            f"<p>{len(regressions)} of {len(result.scores)} records differed from the "
            f"baseline (accuracy {_pct(result.accuracy)}, "
            f"{_verdict(result, row_floor, ceiling)}).{sample}</p>\n"
            "<table><tr><th>Record</th><th>What differed</th></tr>"
            f"{rows}</table>"
        )
    if not blocks:
        body = "<p>Every replayed configuration reproduced every record it was scored on.</p>"
    else:
        body = "\n".join(blocks)
    return (
        "<h2>What differed</h2>\n"
        "<p>You adjudicate these, not us. We never overrule a flagged difference on your "
        "behalf, because only you know which differences matter.</p>\n"
        '<p class="note">promptcut records which fields differed, never what they contained, '
        "so none of your model's output text appears in this file. The record ids are the ones "
        "from your own log, so you can look each pair up there.</p>\n"
        f"{body}"
    )


def render(
    outcome: SearchOutcome,
    *,
    monthly_calls: int | None,
    out: Path,
    floor: float,
    spec: FieldSpec,
    spec_was_inferred: bool = False,
    latency_ceiling_ms: float | None = None,
    undeclared_fields: Sequence[str] = (),
    dropped_variants: Sequence[str] = (),
    errored_records: int = 0,
) -> Path:
    """Write one run's evidence as a single self-contained HTML file.

    The file has no external reference of any kind — no script src, no stylesheet link, no CDN
    and no web font — so it renders from a ``file://`` URL on a machine with no network. It is
    written as UTF-8 and declares it, so non-Latin field names render as themselves, and it is
    published by rename, so nothing partial ever appears at ``out``.

    It carries its generation time in UTC, directly under the title. The file is what travels:
    a copy forwarded weeks later must show on its own face how old it is, without depending on
    anyone having read the terminal that produced it.

    The document is written beside ``out`` and renamed onto it, so an interrupted write leaves
    the previous report standing rather than a truncated one, and the scratch file is removed
    whether or not the publish succeeded.

    Args:
        outcome: What the search measured. ``outcome.recommended`` carries the **holdout**
            result while ``outcome.control`` was measured on the **search** partition, so the
            two are only ever compared per call. Accuracy comparisons against a recommendation
            use ``outcome.control_holdout``, which ran on the holdout's own records.
        monthly_calls: The client's real monthly volume for this call site, or None. With
            None the report gives the measured per-call figures and no monthly one, rather
            than guessing a volume it cannot know.
        out: Where to write the file.
        floor: The share of the control's accuracy a candidate had to hold, such as 0.98.
            Shown beside the control's accuracy, since neither number means anything alone.
        spec: The comparison rules the run used. Every field ruled ``ignore``, and every field
            the spec does not declare, is listed where a human will see it.
        spec_was_inferred: Whether ``spec`` was guessed from the data rather than supplied, so
            the report does not describe a guess as something the client declared.
        latency_ceiling_ms: The median latency a candidate could not exceed, or None. Used to
            render the same verdict the search itself reached.
        undeclared_fields: Fields seen in the baseline outputs that ``spec`` does not declare,
            and which therefore fell back to a judge's opinion.
        dropped_variants: Ids of prompt variants dropped as duplicates of an earlier variant,
            named rather than silently omitted.
        errored_records: Records whose production call failed and which were never scored.

    Returns:
        The path written.
    """
    floor_accuracy = outcome.control.accuracy * floor
    paired = outcome.control_holdout
    # Unused when no holdout ran; SearchOutcome ties the two together so it cannot be read.
    holdout_floor = floor_accuracy if paired is None else paired.accuracy * floor
    # %Z derives the label from the aware datetime, so it cannot drift from the actual zone.
    generated = datetime.now(UTC).strftime("%Y-%m-%d %H:%M %Z")
    body = "\n".join(
        [
            "<h1>promptcut: did this change cost you accuracy?</h1>",
            f'<p class="dateline">Generated <strong>{generated}</strong>. Every figure below '
            "comes from that single run; nothing here is updated afterwards.</p>",
            _headline(outcome, floor, floor_accuracy, holdout_floor, latency_ceiling_ms),
            _projection(outcome, monthly_calls),
            _candidate_table(outcome, floor_accuracy, holdout_floor, latency_ceiling_ms),
            _comparison_rules(spec, undeclared_fields, spec_was_inferred),
            _run_facts(outcome, errored_records, dropped_variants),
            _diffs(outcome, floor_accuracy, holdout_floor, latency_ceiling_ms),
        ]
    )
    document = (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>promptcut report</title>\n"
        f"<style>{_STYLE}</style>\n</head>\n<body>\n{body}\n</body>\n</html>\n"
    )
    partial = out.with_name(f"{out.name}.partial")
    try:
        partial.write_text(document, encoding="utf-8")
        partial.replace(out)
    finally:
        partial.unlink(missing_ok=True)
    return out
