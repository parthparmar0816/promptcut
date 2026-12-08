"""Score a candidate output against the baseline it must not regress from.

The only question asked here is whether two outputs are equivalent, never whether either is
correct or better: the baseline is taken as given. A false pass would ship a regression into a
client's production under our name, so every path that cannot establish equivalence resolves to
equivalent=False.
"""

import json
import urllib.request
from collections import Counter
from collections.abc import Callable
from typing import Any, Protocol, TypeGuard

from tokendiff.models import FieldRule, FieldSpec, RecordScore

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

_JUDGE_INSTRUCTION = (
    "You are given two outputs of the same task. Decide one thing only: whether they are "
    "equivalent, meaning they carry the same information and would lead a reader to the same "
    "decision. Never rank them and never say which one you would choose: neither is a reference "
    "answer, and swapping the two must not change your answer. Reply with one word, "
    '"yes" or "no", alone.'
)
_JUDGE_TIMEOUT_SECONDS = 60.0

UNPARSEABLE = object()
"""Marks an output that is not valid JSON, which is not the same as JSON that is not an object."""


class Judge(Protocol):
    """Decides whether two outputs say the same thing."""

    def equivalent(self, a: str, b: str) -> bool:
        """Report whether two outputs are equivalent.

        Args:
            a: Baseline output.
            b: Candidate output.

        Returns:
            True only if the two are equivalent, False whenever that cannot be established.
        """
        ...


def _is_number(value: Any) -> TypeGuard[float]:
    """Report whether a parsed value is a number, excluding bool, which subclasses int."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _canonical(value: Any) -> str:
    """Render a parsed JSON value as a string that compares byte for byte.

    Sorting keys makes key order irrelevant at every depth; ensure_ascii=False leaves Devanagari
    and Gujarati text exactly as parsed, with no case, whitespace or Unicode normalization; and
    rendering bool as "true" keeps it distinct from the 1 that Python would call equal.

    Args:
        value: Any value produced by json.loads.

    Returns:
        The canonical rendering of the value.

    Raises:
        ValueError: If the value holds NaN or Infinity, which have no equivalence.
    """
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _comparable(value: Any) -> bool:
    """Report whether a value can be compared at all.

    json.loads accepts NaN and Infinity, and NaN is not equal even to itself, so a field holding
    one can never be shown equivalent to anything, however it is ruled.

    Args:
        value: Any value produced by json.loads.

    Returns:
        True if the value can be compared, False if it holds NaN or Infinity.
    """
    try:
        _canonical(value)
    except ValueError:
        return False
    return True


def _lists_equivalent(baseline: list[Any], candidate: list[Any], ordered: bool) -> bool:
    """Compare two lists, order-insensitively unless the field was declared order-significant.

    Args:
        baseline: The baseline list.
        candidate: The candidate list.
        ordered: True if element order is significant for this field.

    Returns:
        True if the lists hold the same elements, respecting order only when ordered is True.
    """
    left = [_canonical(v) for v in baseline]
    right = [_canonical(v) for v in candidate]
    return left == right if ordered else Counter(left) == Counter(right)


def _field_equivalent(
    field: str, baseline: Any, candidate: Any, spec: FieldSpec, judge: Judge | None
) -> bool:
    """Compare one field's two values under its rule.

    Args:
        field: Field name, used for its rule, tolerance and order significance.
        baseline: The baseline value.
        candidate: The candidate value.
        spec: Per-field comparison rules.
        judge: Optional differential judge for free-text fields.

    Returns:
        True only if the two values are equivalent under the field's rule.
    """
    if not _comparable(baseline) or not _comparable(candidate):
        return False
    rule = spec.rule_for(field)
    if rule is FieldRule.IGNORE:
        return True
    if rule is FieldRule.NUMERIC and _is_number(baseline) and _is_number(candidate):
        # Phrased as <= rather than not(>) so a NaN, whose every comparison is False, fails here.
        return abs(baseline - candidate) <= spec.tolerances.get(field, 0.0)
    if isinstance(baseline, list) and isinstance(candidate, list):
        return _lists_equivalent(baseline, candidate, field in spec.order_significant)
    if _canonical(baseline) == _canonical(candidate):
        return True
    if rule is FieldRule.TEXT and isinstance(baseline, str) and isinstance(candidate, str):
        # A judge can only speak to two pieces of prose, never to a field that changed type.
        return judge is not None and judge.equivalent(baseline, candidate)
    return False


def _parse(output: str) -> Any:
    """Parse an output as JSON.

    Args:
        output: A raw model output.

    Returns:
        The parsed value, or UNPARSEABLE if the output is not valid JSON at all. Valid JSON that
        is not an object is returned as itself, since that is a different thing from not parsing
        and the two must not share a code path.
    """
    try:
        return json.loads(output)
    except ValueError:
        return UNPARSEABLE


def _identical_json(baseline: Any, candidate: Any) -> bool:
    """Compare two parsed JSON values that carry no field names, such as arrays or scalars.

    No field rule, tolerance or order declaration can key on a value that has no field name, so
    nothing weaker than an identical rendering can be called equivalent, and no judge is asked.

    Args:
        baseline: The parsed baseline value.
        candidate: The parsed candidate value.

    Returns:
        True only if both values render identically, False if either holds NaN or Infinity.
    """
    if not _comparable(baseline) or not _comparable(candidate):
        return False
    return _canonical(baseline) == _canonical(candidate)


def _whole_output_equivalent(baseline: str, candidate: str, judge: Judge | None) -> bool:
    """Compare two outputs when neither side is a JSON object, as in a free-text pipeline.

    Args:
        baseline: The raw baseline output.
        candidate: The raw candidate output.
        judge: Optional differential judge.

    Returns:
        True if the outputs are byte-identical or the judge calls them equivalent, False with
        no judge, since an unjudged difference is a difference.
    """
    if baseline == candidate:
        return True
    return judge is not None and judge.equivalent(baseline, candidate)


def compare(
    baseline: str,
    candidate: str,
    spec: FieldSpec,
    judge: Judge | None = None,
    *,
    record_id: str = "",
) -> RecordScore:
    """Score a candidate output against its baseline.

    When both sides are JSON objects they are compared field by field over the union of their
    keys, so a dropped field and an invented field are both regressions; presence is checked
    before the rule, so even a field ruled IGNORE must be present on both sides. When neither
    side parses as JSON the pipeline is free text, and the whole outputs are compared:
    byte-identical passes, else the judge decides, else the record is a regression. When exactly
    one side parses, the structural contract has changed, which is a regression on its own terms
    and is never put to the judge. JSON that parses but is not an object, such as a top-level
    array of line items, must render identically to pass: it carries no field name for a rule,
    tolerance or order declaration to key on, and it too is never put to the judge, so a pipeline
    that needs those rules should emit a JSON object rather than a bare array. Values are never
    normalized for case, whitespace or Unicode form.

    Args:
        baseline: The output the client's current pipeline produced.
        candidate: The output the replayed configuration produced.
        spec: Per-field comparison rules.
        judge: Optional differential judge for free-text fields and non-JSON outputs.
        record_id: Identifier to carry into the returned score.

    Returns:
        A score naming every field that failed, whose equivalent is True only when every
        comparison was conclusive and passed. Read equivalent, never len(failed_fields), to
        decide whether a record regressed: a record that failed as a whole rather than at a
        named field — a structural mismatch, or free text the judge called not equivalent —
        carries an empty failed_fields, because no field was at fault.
    """
    parsed_baseline = _parse(baseline)
    parsed_candidate = _parse(candidate)
    if parsed_baseline is UNPARSEABLE and parsed_candidate is UNPARSEABLE:
        return RecordScore(record_id, _whole_output_equivalent(baseline, candidate, judge), [])
    if parsed_baseline is UNPARSEABLE or parsed_candidate is UNPARSEABLE:
        # One side structured and the other not is a broken contract, and no judge can rescue it.
        return RecordScore(record_id, False, [])
    if not isinstance(parsed_baseline, dict) or not isinstance(parsed_candidate, dict):
        # JSON that is not an object has no field name for a rule or tolerance to key on.
        return RecordScore(record_id, _identical_json(parsed_baseline, parsed_candidate), [])
    failed = [
        field
        for field in sorted(parsed_baseline.keys() | parsed_candidate.keys())
        if field not in parsed_baseline
        or field not in parsed_candidate
        or not _field_equivalent(
            field, parsed_baseline[field], parsed_candidate[field], spec, judge
        )
    ]
    return RecordScore(record_id, not failed, failed)


def _urllib_post(url: str, headers: dict[str, str], body: bytes) -> str:
    """Post a JSON body over urllib, so the judge needs no HTTP dependency.

    Args:
        url: Full endpoint URL.
        headers: Request headers, including authorization.
        body: Encoded JSON request body.

    Returns:
        The decoded response body.
    """
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=_JUDGE_TIMEOUT_SECONDS) as response:
        decoded: str = response.read().decode("utf-8")
    return decoded


class LlmJudge:
    """A judge backed by one chat-completion call, asked only whether two outputs are equivalent.

    The model is never asked which output is better, and neither output is marked as the
    reference, so there is no side for it to grade the other against. The baseline is always
    sent first, so the prompt tells the model that the order carries no meaning rather than
    shuffling the two, which would make a run unreproducible. Any reply that is not a bare
    affirmative, and any failure to get a reply at all, reads as not equivalent: an unanswered
    question is not evidence of equivalence, and there is no retry that could turn one into the
    other.
    """

    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str = OPENROUTER_BASE_URL,
        post: Callable[[str, dict[str, str], bytes], str] = _urllib_post,
    ) -> None:
        """Store the judge's configuration.

        Args:
            model: Model id to judge with.
            api_key: Key for the chat-completions endpoint.
            base_url: API root, defaulting to OpenRouter.
            post: Transport, injected so tests never reach the network.
        """
        self._model = model
        self._api_key = api_key
        self._base_url = base_url
        self._post = post

    def equivalent(self, a: str, b: str) -> bool:
        """Ask the model whether two outputs are equivalent.

        Args:
            a: One output.
            b: The other output.

        Returns:
            True only if the model replies with a bare affirmative; False on any other reply,
            on a malformed response, and on any transport failure.
        """
        body = json.dumps(
            {
                "model": self._model,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": _JUDGE_INSTRUCTION},
                    {"role": "user", "content": f"Output one:\n{a}\n\nOutput two:\n{b}"},
                ],
            }
        ).encode("utf-8")
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        try:
            reply = json.loads(self._post(f"{self._base_url}/chat/completions", headers, body))
            answer = reply["choices"][0]["message"]["content"]
            return isinstance(answer, str) and answer.strip().lower() == "yes"
        except Exception:
            # Catch everything: a judge that fails in any way must not read as equivalent.
            return False
