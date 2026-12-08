"""Infer a FieldSpec from logged baseline outputs."""

import json
import re
from typing import Any

from tokendiff.models import FieldRule, FieldSpec

_NUMERIC_TOLERANCE = 0.01
_PROSE_MEAN_LENGTH = 40
_ISO_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?"
)
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _is_generated(value: Any) -> bool:
    return isinstance(value, str) and bool(
        _ISO_TIMESTAMP.fullmatch(value) or _UUID.fullmatch(value)
    )


def _classify(values: list[Any]) -> FieldRule:
    if all(_is_number(v) for v in values):
        return FieldRule.NUMERIC
    if all(_is_generated(v) for v in values):
        return FieldRule.IGNORE
    if all(isinstance(v, str) for v in values):
        # len() counts codepoints, so Devanagari/Gujarati are not inflated as bytes would be.
        if sum(len(v) for v in values) / len(values) > _PROSE_MEAN_LENGTH:
            return FieldRule.TEXT
    return FieldRule.EXACT


def infer(outputs: list[str]) -> FieldSpec:
    """Guess per-field comparison rules from baseline outputs.

    Outputs that are not valid JSON objects are skipped. Rules are chosen per top-level key:
    all-numeric values are NUMERIC (tolerance 0.01), all ISO-8601 timestamps or uuids are
    IGNORE, all strings with mean length over 40 characters are TEXT, anything else is EXACT.
    List ordering cannot be inferred, so order_significant is always empty.

    Args:
        outputs: Raw baseline output strings, expected to be JSON objects.

    Returns:
        The inferred spec, or an empty spec if no output parses as a JSON object.
    """
    seen: dict[str, list[Any]] = {}
    for output in outputs:
        try:
            parsed = json.loads(output)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            for key, value in parsed.items():
                seen.setdefault(key, []).append(value)
    rules = {key: _classify(values) for key, values in seen.items()}
    tolerances = {k: _NUMERIC_TOLERANCE for k, r in rules.items() if r is FieldRule.NUMERIC}
    return FieldSpec(rules, tolerances, set())
