"""The candidate space: prompt variants crossed with models and parameter values."""

import hashlib
import itertools
import json
from typing import Any

from tokendiff.models import CallDefinition, Candidate


class NoModelsConfigured(Exception):
    """Raised when no candidate models were configured.

    The model list is per-client configuration, typically bounded by a data-processing
    agreement. There is deliberately no default list: guessing one could send a client's data
    to a vendor they never approved.
    """


def _param_hash(params: dict[str, Any]) -> str:
    # Salted hash() varies per process, so digest a canonical ASCII-only JSON rendering instead.
    canonical = json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def build_candidates(
    call_def: CallDefinition,
    *,
    models: list[str],
    prompt_variants: list[tuple[str, str]],
    param_grid: dict[str, list[Any]],
) -> list[Candidate]:
    """Cross models, prompt variants and parameter values into candidates.

    Args:
        call_def: The current call; its params are the base that each grid point overrides.
        models: The client-approved models to try. Never defaulted.
        prompt_variants: ``(variant_id, prompt)`` pairs, as returned by ``variants``.
        param_grid: Parameter name to the values to try; empty means the base params only.

    Returns:
        One candidate per model, variant and grid point, each with a deterministic
        ``candidate_id`` of ``model|variant_id|param_hash``.

    Raises:
        NoModelsConfigured: If ``models`` is empty.
        ValueError: If duplicate models, variant ids or grid values would give two candidates
            the same id, which would silently collapse them in any table keyed by id.
    """
    if not models:
        raise NoModelsConfigured("no candidate models configured; refusing to pick a default")
    names = sorted(param_grid)
    grid_points = [
        dict(zip(names, values, strict=True))
        for values in itertools.product(*(param_grid[n] for n in names))
    ]
    candidates = []
    for model, (variant_id, prompt), point in itertools.product(
        models, prompt_variants, grid_points
    ):
        params = {**call_def.params, **point}
        candidate_id = f"{model}|{variant_id}|{_param_hash(params)}"
        candidates.append(Candidate(candidate_id, model, prompt, params))
    ids = [c.candidate_id for c in candidates]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ValueError(f"duplicate candidate ids from duplicate config entries: {duplicates}")
    return candidates
