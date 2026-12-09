"""Find the cheapest candidate that holds accuracy, and prove it on records it never saw.

Three guards sit between a search result and a recommendation, and all three exist because a
false pass ships a client's regression to production under our name.

The control must be able to reproduce itself. A control that scores near zero has measured
nothing: multiplying it by the floor leaves a floor of near zero, which every candidate clears,
however bad. That is this tool's worst possible output, maximum confidence over zero
information, and it is reached by something as ordinary as free text scored with no judge
configured. Such a run is refused rather than reported.

The floor is relative. The client's logged outputs may come from a pipeline at temperature
above zero, so replaying their unchanged configuration against its own logs does not score
100%. That gap is sampling noise, not regression, so every run starts with a control: the
unchanged call definition replayed on the search partition. The floor a candidate must clear
is ``control.accuracy * floor``, never an absolute number.

The winner is re-scored on a holdout, against a control re-scored on the same records. Scoring
many candidates against one record set and reporting the best is a winner's curse: the top
scorer is partly lucky, and luck looks exactly like quality. The cheapest passing candidate is
therefore replayed on a partition the search never touched, and that holdout score is the one
reported. A candidate that wins the search and fails the holdout is reported as a failure, not
as a recommendation.

The holdout's floor is measured on the holdout's own records. The control runs twice: once on
the search partition to set the floor the search uses, and once on the holdout to set the floor
the recommendation must clear. A floor carried over from the search partition would import that
partition's sampling noise into the one decision that reaches the client, and the two
percentages being compared would come from different records. Scoring both on the same records
removes that noise from the comparison rather than disclosing it.
"""

import math
import statistics
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from promptcut.corpus import Corpus
from promptcut.models import (
    CallDefinition,
    Candidate,
    CandidateResult,
    FieldSpec,
    Record,
    RecordScore,
)
from promptcut.runner import _npx, run_candidate
from promptcut.scoring import Judge, compare

HOLDOUT_FRACTION = 0.5
CONTROL_ID = "control"


class ControlTooNoisy(Exception):
    """Raised when the control reproduced its own logged outputs too rarely to set a floor."""


def _control_failure_summary(scores: list[RecordScore]) -> str:
    """Summarize, from the control's own scores, where its records failed to reproduce.

    Reports only what was counted: the fields that failed most often, and how many records
    failed with no named field. It never says why either happened.

    Args:
        scores: The control's per-record scores.

    Returns:
        Up to two sentences, one per non-empty section, or an empty string when no record
        failed.
    """
    total = len(scores)
    field_counts = Counter(f for s in scores if not s.equivalent for f in s.failed_fields)
    top = sorted(field_counts.items(), key=lambda item: (-item[1], item[0]))[:5]
    unnamed = sum(1 for s in scores if not s.equivalent and not s.failed_fields)
    parts: list[str] = []
    if top:
        listed = ", ".join(f"{name} ({count} of {total} records)" for name, count in top)
        parts.append(f"The fields that failed most often were {listed}.")
    if unnamed:
        parts.append(
            f"{unnamed} of {total} records failed with no named field: on those records the "
            "two outputs were not both JSON objects, so no field rule applied."
        )
    return " ".join(parts)


def _control_too_noisy(
    control: CandidateResult, minimum: float, partition: str, spend_usd: float
) -> ControlTooNoisy:
    """Build the refusal for a control that could not reproduce its own logged outputs.

    Args:
        control: The control's result on the partition it ran on.
        minimum: The accuracy the control had to reach for its floor to mean anything.
        partition: Which records it ran on, named in the message because the control runs on
            both partitions and a reader needs to know which floor could not be set.
        spend_usd: What the run had already spent when it refused. A refusal on the holdout
            arrives after the whole search is paid for, and a user told only that the run was
            refused has no way to learn what it cost them.

    Returns:
        The exception to raise, carrying the measured accuracy, the spend, and, where there is
        one, the count of which fields failed.
    """
    first = (
        f"on the {partition} records the unchanged pipeline reproduced only "
        f"{control.accuracy:.2f} of its own logged outputs, below the minimum "
        f"{minimum:.2f}, so a floor relative to it cannot tell a good candidate from a "
        "coin flip."
    )
    evidence = _control_failure_summary(control.scores)
    cost = f" This run spent ${spend_usd:.2f} before refusing."
    return ControlTooNoisy(f"{first} {evidence}{cost}" if evidence else f"{first}{cost}")


@dataclass
class SearchOutcome:
    """Everything one search measured, and what it is willing to recommend.

    Attributes:
        control: The unchanged call definition replayed on the search partition.
        searched: One result per candidate actually run, in the order they were run.
        recommended: The holdout result of the cheapest passing candidate, or None when no
            candidate passed the search or the winner failed the holdout. It is never a
            search-partition result, so reading its accuracy cannot report a winner's curse.
        holdout: The winner's holdout re-score, present whether or not it passed, and None
            when no candidate passed the search and nothing was re-scored.
        control_holdout: The unchanged call definition replayed on the holdout's own records,
            which sets the floor the holdout had to clear. Present exactly when ``holdout``
            is, since the two are scored on the same records and neither is read alone.
        spend_usd: Everything the run spent: both control runs, the candidates and the
            holdout re-score.
        stopped_reason: "budget" if the search stopped before trying every candidate,
            "exhausted" if it tried them all.
    """

    control: CandidateResult
    searched: list[CandidateResult]
    recommended: CandidateResult | None
    holdout: CandidateResult | None
    control_holdout: CandidateResult | None
    spend_usd: float
    stopped_reason: str

    def __post_init__(self) -> None:
        """Reject an outcome whose holdout, paired control and recommendation disagree.

        Raises:
            ValueError: If a recommendation is present without the holdout it came from, or
                if exactly one of the holdout and its paired control is present. A
                recommendation is the holdout result that earned it, and a holdout accuracy
                whose floor was measured on other records is the comparison this pairing
                exists to remove; nothing downstream should have to decide what to do with
                either.
        """
        if self.recommended is not None and self.holdout is None:
            raise ValueError(
                "a recommendation is the holdout result that earned it; got one with no "
                "holdout, which would report a verdict no re-score stands behind"
            )
        if (self.holdout is None) != (self.control_holdout is None):
            raise ValueError(
                "holdout and control_holdout are present together or not at all; got "
                f"holdout={'set' if self.holdout else 'none'} and "
                f"control_holdout={'set' if self.control_holdout else 'none'}"
            )


def _score_run(
    candidate: Candidate,
    records: list[Record],
    spec: FieldSpec,
    judge: Judge | None,
    workdir: Path,
    runner: Callable[[list[str], Path], str],
) -> CandidateResult:
    """Replay one candidate over records and aggregate the per-record scores.

    Args:
        candidate: The configuration to replay.
        records: The records to replay it over.
        spec: Per-field comparison rules.
        judge: Optional differential judge for free-text fields.
        workdir: Directory for this run's promptfoo config and results, its own and no other's.
        runner: Executes the promptfoo command; injected so tests never shell out.

    Returns:
        The candidate's accuracy over these records, with summed cost and median latency.

    Raises:
        PromptfooError: From the runner, uncaught on purpose. A transport failure that read as
            a low score would be a regression report with no run behind it.
    """
    calls = run_candidate(candidate, records, workdir=workdir, runner=runner)
    baselines = {r.record_id: r.baseline_output for r in records}
    scores = [
        compare(baselines[c.record_id], c.output, spec, judge, record_id=c.record_id)
        for c in calls
    ]
    return CandidateResult.from_scores(
        candidate,
        scores,
        cost_usd=sum(c.cost_usd for c in calls),
        latency_p50_ms=statistics.median(c.latency_ms for c in calls),
    )


def _passes(
    result: CandidateResult, floor_accuracy: float, latency_ceiling_ms: float | None
) -> bool:
    """Report whether a result clears the control-relative floor and the latency ceiling.

    Args:
        result: The result to test.
        floor_accuracy: The already-multiplied floor for the partition this result was scored
            on: the search's control sets it for searched candidates, the holdout's own
            control for the holdout re-score.
        latency_ceiling_ms: Median latency a candidate may not exceed, or None for no ceiling.

    Returns:
        True only if accuracy is at or above the floor and latency is at or under the ceiling.
    """
    if result.accuracy < floor_accuracy:
        return False
    return latency_ceiling_ms is None or result.latency_p50_ms <= latency_ceiling_ms


def search(
    *,
    call_def: CallDefinition,
    corpus: Corpus,
    candidates: list[Candidate],
    spec: FieldSpec,
    floor: float,
    budget_usd: float,
    latency_ceiling_ms: float | None,
    seed: int,
    judge: Judge | None = None,
    min_control_accuracy: float = 0.5,
    runner: Callable[[list[str], Path], str] = _npx,
) -> SearchOutcome:
    """Run the control, search the candidates, and re-score the winner on the holdout.

    The control runs first and sets the floor every candidate must clear, and a control that
    cannot reproduce its own logged outputs is refused outright rather than scored against.
    Candidates then run in the order given, each in its own working directory, until the budget
    would not cover another run; a candidate's cost is only known once it has run, so the
    control's cost is the estimate for the next one, which is a ceiling for any candidate worth
    recommending. Trial order is the caller's to choose: cost cannot be known before a run, so
    under budget pressure the order of this list decides which candidates get a turn at all. The
    cheapest passing candidate, by measured cost, is re-scored on the holdout, and only a
    candidate that passes there is recommended. Nothing falls back to the least-bad candidate:
    the closest of a poor set is not a recommendation.

    The holdout is judged against a floor measured on its own records. The control is replayed
    on the holdout partition and the recommendation must clear ``control_holdout.accuracy *
    floor``, not the floor the search used. Both sides of that comparison are then scored on
    the same records, so the sampling noise of a particular partition cancels instead of
    deciding the verdict.

    The holdout re-score and its paired control are not charged against the budget and never
    skipped for it. Without them there is no honest number to report, and a run that spent its
    budget and reported a search-partition score would be the winner's curse the holdout exists
    to catch.

    A holdout score is only meaningful for one fixed corpus. Splitting a grown corpus with the
    same seed reshuffles every record, so a record from a previously reported holdout can land
    in the next run's search partition: holdout scores are not comparable across corpus
    versions, and two runs may only be compared when the corpus did not change between them.

    Args:
        call_def: The client's current, unchanged configuration; the control replays it.
        corpus: Records to split into a search partition and a never-searched holdout.
        candidates: Configurations to try. Must not be empty.
        spec: Per-field comparison rules.
        floor: Share of the control's accuracy a candidate must hold, such as 0.98. Must
            be in (0, 1]: 0 passes every candidate and over 1 passes none.
        budget_usd: Spend ceiling for the search loop.
        latency_ceiling_ms: Median latency a candidate may not exceed, or None for no ceiling.
        seed: Split seed; the same corpus and seed always give the same two partitions.
        judge: Optional differential judge for free-text fields.
        min_control_accuracy: Accuracy the control must reach for its floor to mean
            anything. Below one half a pipeline fails to reproduce itself more often than
            it succeeds. Lower it only as a deliberate, recorded choice for a client whose
            pipeline is genuinely that noisy. Must be a finite number in [0, 1]; only an
            explicit 0 may switch the guard off, never a NaN arriving from a config file.
        runner: Executes the promptfoo command, defaulting to the runner module's own so
            the two cannot drift apart; injected so tests never shell out.

    Returns:
        Both control runs, every candidate run, the holdout verdict and the total spend. The
        search control's cost is measured on the search partition and a recommendation's on the
        holdout, so compare the two per call rather than as totals.

    Raises:
        ValueError: If candidates is empty, if floor is outside (0, 1], or if
            min_control_accuracy is not a finite number in [0, 1]. "No candidate qualified" for a
            search that tried nothing is indistinguishable from one that tried and failed.
        CorpusTooSmall: If either partition would hold too few records to be evidence.
        ControlTooNoisy: If the control's accuracy is below min_control_accuracy on either
            partition; the message names which one. No outcome is returned: a floor derived
            from such a control would pass anything. The holdout's control is held to the same
            minimum as the search's, because a near-zero floor passes anything wherever it is
            measured.
        PromptfooError: If any run fails, aborting the whole search.
    """
    if not candidates:
        raise ValueError("no candidates to search; refusing to report that none qualified")
    if not 0 < floor <= 1:
        raise ValueError(
            f"floor must be a share of the control's accuracy in (0, 1], got {floor}; "
            "0 would pass every candidate and more than 1 would pass none"
        )
    # NaN compares False against everything, so an unchecked one reads as a configured
    # minimum while switching the control guard off, and JSON and YAML both parse NaN.
    if not math.isfinite(min_control_accuracy) or not 0 <= min_control_accuracy <= 1:
        raise ValueError(
            f"min_control_accuracy must be a finite accuracy in [0, 1], got "
            f"{min_control_accuracy}; only an explicit 0 may disable the control guard"
        )
    search_records, holdout_records = corpus.split(HOLDOUT_FRACTION, seed)
    control_candidate = Candidate(
        CONTROL_ID, call_def.model, call_def.prompt_template, call_def.params
    )
    with tempfile.TemporaryDirectory(prefix="promptcut-search-") as tmp:
        root = Path(tmp)

        def _run(candidate: Candidate, records: list[Record], name: str) -> CandidateResult:
            """Replay one candidate in a working directory shared with no other run."""
            return _score_run(candidate, records, spec, judge, root / name, runner)

        control = _run(control_candidate, search_records, CONTROL_ID)
        spend = control.cost_usd
        if control.accuracy < min_control_accuracy:
            raise _control_too_noisy(control, min_control_accuracy, "search", spend)
        floor_accuracy = control.accuracy * floor
        searched: list[CandidateResult] = []
        stopped_reason = "exhausted"
        for index, candidate in enumerate(candidates):
            if spend + control.cost_usd > budget_usd:
                stopped_reason = "budget"
                break
            result = _run(candidate, search_records, f"candidate-{index}")
            spend += result.cost_usd
            searched.append(result)
        passing = [r for r in searched if _passes(r, floor_accuracy, latency_ceiling_ms)]
        if not passing:
            return SearchOutcome(control, searched, None, None, None, spend, stopped_reason)
        # Ties go to the first in candidate order, so equal costs resolve the same every run.
        winner = min(passing, key=lambda r: r.cost_usd)
        # Refused before the winner's re-score is paid for, since that floor would judge it.
        control_holdout = _run(control_candidate, holdout_records, "control-holdout")
        spend += control_holdout.cost_usd
        if control_holdout.accuracy < min_control_accuracy:
            raise _control_too_noisy(
                control_holdout, min_control_accuracy, "held-out", spend
            )
        holdout = _run(winner.candidate, holdout_records, "holdout")
        spend += holdout.cost_usd
        holdout_floor = control_holdout.accuracy * floor
        recommended = holdout if _passes(holdout, holdout_floor, latency_ceiling_ms) else None
        return SearchOutcome(
            control, searched, recommended, holdout, control_holdout, spend, stopped_reason
        )
