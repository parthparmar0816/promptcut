"""Tests for the candidate space, above all that an empty model list is never defaulted."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from promptcut.candidates import NoModelsConfigured, build_candidates
from promptcut.models import CallDefinition

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
CALL_DEF = CallDefinition("p", "big-model", {"temperature": 0.7, "max_tokens": 100})
VARIANTS = [("identity", "p"), ("short", "q")]


def test_build_candidates_is_the_cross_product() -> None:
    result = build_candidates(
        CALL_DEF,
        models=["m1", "m2"],
        prompt_variants=VARIANTS,
        param_grid={"temperature": [0.0, 1.0]},
    )
    assert len(result) == 8
    assert len({c.candidate_id for c in result}) == 8
    assert {(c.model, c.prompt_template, c.params["temperature"]) for c in result} == {
        (m, t, temp) for m in ("m1", "m2") for t in ("p", "q") for temp in (0.0, 1.0)
    }


def test_grid_values_override_and_other_params_are_kept() -> None:
    (cand,) = build_candidates(
        CALL_DEF, models=["m"], prompt_variants=VARIANTS[:1], param_grid={"temperature": [0.0]}
    )
    assert cand.params == {"temperature": 0.0, "max_tokens": 100}
    assert CALL_DEF.params["temperature"] == 0.7


def test_empty_grid_yields_one_candidate_per_model_and_variant() -> None:
    result = build_candidates(
        CALL_DEF, models=["m1", "m2"], prompt_variants=VARIANTS, param_grid={}
    )
    assert len(result) == 4
    assert all(c.params == CALL_DEF.params for c in result)


def test_candidate_id_format_and_param_sensitivity() -> None:
    a, b = build_candidates(
        CALL_DEF, models=["m"], prompt_variants=VARIANTS[:1], param_grid={"temperature": [0.0, 1.0]}
    )
    model, variant_id, digest = a.candidate_id.split("|")
    assert (model, variant_id) == ("m", "identity")
    assert digest and digest != b.candidate_id.split("|")[2]


def test_candidate_id_ignores_param_key_order() -> None:
    one = CallDefinition("p", "x", {"a": 1, "b": 2})
    two = CallDefinition("p", "x", {"b": 2, "a": 1})
    ids = [
        build_candidates(d, models=["m"], prompt_variants=VARIANTS[:1], param_grid={})[
            0
        ].candidate_id
        for d in (one, two)
    ]
    assert ids[0] == ids[1]


def test_candidate_id_is_pinned_so_a_hash_change_is_noticed() -> None:
    (cand,) = build_candidates(
        CallDefinition("p", "x", {"note": "નમસ્તે"}),
        models=["m"],
        prompt_variants=VARIANTS[:1],
        param_grid={},
    )
    assert cand.candidate_id == "m|identity|aeaa85070441"


def test_candidate_id_is_stable_across_processes_with_different_hash_seeds() -> None:
    code = (
        "from promptcut.candidates import build_candidates;"
        "from promptcut.models import CallDefinition;"
        "c=build_candidates(CallDefinition('p','x',{'note':'नमस्ते','t':0.5}),models=['m'],"
        "prompt_variants=[('identity','p')],param_grid={});print(c[0].candidate_id)"
    )
    ids = {
        subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=True,
            env={**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(SRC_DIR)},
        ).stdout
        for seed in ("0", "1", "12345")
    }
    assert len(ids) == 1


def test_no_models_configured_raises() -> None:
    with pytest.raises(NoModelsConfigured):
        build_candidates(CALL_DEF, models=[], prompt_variants=[("identity", "p")], param_grid={})


def test_no_models_configured_raises_whatever_else_is_supplied() -> None:
    for grid in ({}, {"temperature": [0.0]}):
        with pytest.raises(NoModelsConfigured):
            build_candidates(CALL_DEF, models=[], prompt_variants=VARIANTS, param_grid=grid)


def test_the_call_definitions_own_model_is_never_substituted() -> None:
    result = build_candidates(
        CALL_DEF, models=["only-approved"], prompt_variants=VARIANTS, param_grid={}
    )
    assert {c.model for c in result} == {"only-approved"}


def test_duplicate_models_raise_rather_than_share_an_id() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        build_candidates(CALL_DEF, models=["m", "m"], prompt_variants=VARIANTS[:1], param_grid={})


def test_duplicate_grid_values_raise_rather_than_share_an_id() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        build_candidates(
            CALL_DEF,
            models=["m"],
            prompt_variants=VARIANTS[:1],
            param_grid={"temperature": [0.0, 0.0]},
        )


def test_duplicate_variant_ids_raise_rather_than_share_an_id() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        build_candidates(
            CALL_DEF,
            models=["m"],
            prompt_variants=[("identity", "p"), ("identity", "q")],
            param_grid={},
        )
