"""Core dataclasses passed between promptcut's ingest, scoring, corpus, search and report stages."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Self


class FieldRule(StrEnum):
    """How two values of one output field are compared."""

    EXACT = "exact"
    NUMERIC = "numeric"
    TEXT = "text"
    IGNORE = "ignore"


@dataclass
class FieldSpec:
    """Per-field comparison rules for a pipeline's structured output."""

    rules: dict[str, FieldRule]
    tolerances: dict[str, float]
    order_significant: set[str]

    def rule_for(self, field: str) -> FieldRule:
        """Return the comparison rule for a field.

        Args:
            field: Output field name.

        Returns:
            The configured rule, or TEXT for an unseen field, since an unseen field is prose
            until proven otherwise.
        """
        return self.rules.get(field, FieldRule.TEXT)


@dataclass
class Record:
    """One logged LLM call: its inputs and the baseline output it produced."""

    record_id: str
    inputs: dict[str, Any]
    baseline_output: str
    errored: bool = False


@dataclass
class CallDefinition:
    """The prompt, model and parameters a pipeline step currently uses."""

    prompt_template: str
    model: str
    params: dict[str, Any]


@dataclass
class Candidate:
    """A cheaper configuration to replay the logged traffic against."""

    candidate_id: str
    model: str
    prompt_template: str
    params: dict[str, Any]


@dataclass
class RecordScore:
    """Whether a candidate's output for one record matched the baseline."""

    record_id: str
    equivalent: bool
    failed_fields: list[str]


@dataclass
class CandidateResult:
    """Aggregate accuracy, cost and latency of one candidate over a corpus."""

    candidate: Candidate
    accuracy: float
    cost_usd: float
    latency_p50_ms: float
    scores: list[RecordScore]

    @classmethod
    def from_scores(
        cls,
        candidate: Candidate,
        scores: list[RecordScore],
        cost_usd: float,
        latency_p50_ms: float,
    ) -> Self:
        """Build a result, deriving accuracy from the per-record scores.

        Args:
            candidate: The candidate that was replayed.
            scores: One score per replayed record.
            cost_usd: Total replay cost in US dollars.
            latency_p50_ms: Median call latency in milliseconds.

        Returns:
            A result whose accuracy is the fraction of scores where equivalent is True.

        Raises:
            ValueError: If scores is empty, since 0.0 would be indistinguishable from every
                record failing.
        """
        if not scores:
            raise ValueError("cannot compute accuracy from empty scores")
        accuracy = sum(s.equivalent is True for s in scores) / len(scores)
        return cls(candidate, accuracy, cost_usd, latency_p50_ms, scores)
