"""Tests for the promptfoo runner: any failure must raise, never return partial data."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from tokendiff.models import Candidate, Record
from tokendiff.runner import PromptfooError, RawCall, run_candidate

PROMPT = 'Say: "hi" - {{name}}\nनमस्ते: {{city}}'
CAND = Candidate("c1", "openai:gpt-4o-mini", PROMPT, {"temperature": 0.0})
RECS = [Record(f"r{i}", {"name": f"n{i}", "city": "અમદાવાદ"}, "x") for i in range(3)]


def _result(idx: int, **over: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "testIdx": idx,
        "response": {"output": f"out{idx}"},
        "cost": 0.001 * (idx + 1),
        "latencyMs": 100.0 + idx,
    }
    row.update(over)
    return row


def _json(rows: list[dict[str, Any]]) -> str:
    return json.dumps({"results": {"results": rows}})


def _ok(*_: Any) -> str:
    return _json([_result(i) for i in range(3)])


def test_writes_config_with_candidate_model_and_prompt(tmp_path: Path) -> None:
    seen: list[list[str]] = []

    def runner(cmd: list[str], cwd: Path) -> str:
        seen.append(cmd)
        return _ok()

    run_candidate(CAND, RECS, workdir=tmp_path, runner=runner)
    config = yaml.safe_load((tmp_path / "promptfooconfig.yaml").read_text(encoding="utf-8"))
    assert config["prompts"] == [PROMPT]
    assert config["providers"] == [{"id": "openai:gpt-4o-mini", "config": {"temperature": 0.0}}]
    assert [t["vars"] for t in config["tests"]] == [r.inputs for r in RECS]
    assert "અમદાવાદ" in (tmp_path / "promptfooconfig.yaml").read_text(encoding="utf-8")
    assert seen[0][:3] == ["npx", "promptfoo@latest", "eval"]


def test_parses_outputs_costs_and_latencies_from_result_json(tmp_path: Path) -> None:
    rows = [_result(2), _result(0), _result(1)]
    calls = run_candidate(CAND, RECS, workdir=tmp_path, runner=lambda *_: _json(rows))
    assert calls == [
        RawCall("r0", "out0", 0.001, 100.0),
        RawCall("r1", "out1", 0.002, 101.0),
        RawCall("r2", "out2", 0.003, 102.0),
    ]


def test_subprocess_failure_raises(tmp_path: Path) -> None:
    def boom(*_: Any) -> str:
        raise subprocess.CalledProcessError(1, "npx")

    with pytest.raises(PromptfooError):
        run_candidate(CAND, RECS, workdir=tmp_path, runner=boom)


def test_missing_npx_raises(tmp_path: Path) -> None:
    def boom(*_: Any) -> str:
        raise FileNotFoundError("npx")

    with pytest.raises(PromptfooError):
        run_candidate(CAND, RECS, workdir=tmp_path, runner=boom)


def test_malformed_result_json_raises(tmp_path: Path) -> None:
    with pytest.raises(PromptfooError):
        run_candidate(CAND, RECS, workdir=tmp_path, runner=lambda *_: "{not json")


def test_result_missing_a_record_raises(tmp_path: Path) -> None:
    rows = [_result(0), _result(1)]
    with pytest.raises(PromptfooError):
        run_candidate(CAND, RECS, workdir=tmp_path, runner=lambda *_: _json(rows))


def test_extra_result_raises(tmp_path: Path) -> None:
    rows = [_result(i) for i in range(4)]
    with pytest.raises(PromptfooError):
        run_candidate(CAND, RECS, workdir=tmp_path, runner=lambda *_: _json(rows))


@pytest.mark.parametrize(
    "bad",
    [
        "[]",
        "{}",
        '{"results": []}',
        '{"results": {"results": "x"}}',
        _json([_result(0), _result(0), _result(1)]),
        _json([_result(0), _result(1), _result(7)]),
        _json([_result(0), _result(1), _result(2, error="rate limited")]),
        _json([_result(0), _result(1), _result(2, response={"output": None})]),
        _json([_result(0), _result(1), _result(2, response={"output": {"a": 1}})]),
        _json([_result(0), _result(1), _result(2, response=None)]),
        _json([_result(0), _result(1), _result(2, cost=None)]),
        _json([_result(0), _result(1), _result(2, cost="free")]),
        _json([_result(0), _result(1), _result(2, latencyMs=None)]),
        _json([_result(0), _result(1), {k: v for k, v in _result(2).items() if k != "testIdx"}]),
        _json([_result(0), _result(1), "junk"]),  # type: ignore[list-item]
    ],
)
def test_any_unexpected_shape_raises(tmp_path: Path, bad: str) -> None:
    with pytest.raises(PromptfooError):
        run_candidate(CAND, RECS, workdir=tmp_path, runner=lambda *_: bad)
