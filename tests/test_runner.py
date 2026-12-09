"""Tests for the promptfoo runner: any failure must raise, never return partial data."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from promptcut import runner
from promptcut.models import Candidate, Record
from promptcut.runner import PromptfooError, RawCall, run_candidate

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
    assert seen[0] == [
        "npx", "promptfoo@0.127.0", "eval", "-c", "promptfooconfig.yaml",
        "--output", "results.json", "--no-cache",
    ]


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


def test_real_promptfoo_output_parses(tmp_path: Path) -> None:
    # Real promptfoo 0.127.0 output (echo provider, no model call), not a hand-built fixture.
    # Regenerate: in an empty dir write promptfooconfig.yaml (prompt "{{logged_output}}",
    # provider "echo", two tests: "first output" and "दूसरा आउटपुट"), then run
    # `npx promptfoo@0.127.0 eval -c promptfooconfig.yaml --output results.json`.
    text = (Path(__file__).parent / "fixtures" / "promptfoo_echo_results.json").read_text(
        encoding="utf-8"
    )
    recs = [Record("a", {"logged_output": "first output"}, "x"), Record("b", {}, "x")]
    calls = run_candidate(CAND, recs, workdir=tmp_path, runner=lambda *_: text)
    assert [(c.record_id, c.output, c.cost_usd, c.latency_ms) for c in calls] == [
        ("a", "first output", 0.0, 2.0),
        ("b", "दूसरा आउटपुट", 0.0, 1.0),
    ]


def test_stale_results_file_is_removed_before_the_run(tmp_path: Path) -> None:
    (tmp_path / "results.json").write_text(_ok(), encoding="utf-8")

    def runner(cmd: list[str], cwd: Path) -> str:
        assert not (cwd / "results.json").exists()
        return _ok()

    run_candidate(CAND, RECS, workdir=tmp_path, runner=runner)


def test_failure_message_includes_stderr(tmp_path: Path) -> None:
    def boom(*_: Any) -> str:
        raise subprocess.CalledProcessError(1, "npx", stderr="OPENAI_API_KEY is not set")

    with pytest.raises(PromptfooError, match="OPENAI_API_KEY is not set"):
        run_candidate(CAND, RECS, workdir=tmp_path, runner=boom)


@pytest.mark.parametrize("field", ["cost", "latencyMs"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, -0.5])
def test_non_finite_or_negative_numbers_raise(tmp_path: Path, field: str, value: float) -> None:
    bad = _json([_result(0), _result(1), _result(2, **{field: value})])
    with pytest.raises(PromptfooError):
        run_candidate(CAND, RECS, workdir=tmp_path, runner=lambda *_: bad)


def test_command_pins_the_promptfoo_version_and_never_floats(tmp_path: Path) -> None:
    seen: list[list[str]] = []

    def capture(cmd: list[str], cwd: Path) -> str:
        seen.append(cmd)
        return _ok()

    run_candidate(CAND, RECS, workdir=tmp_path, runner=capture)
    assert "promptfoo@0.127.0" in seen[0]
    assert not any("@latest" in part for part in seen[0])


def test_a_timed_out_run_is_a_promptfoo_error_naming_the_limit(tmp_path: Path) -> None:
    def hung(*_: Any) -> str:
        raise subprocess.TimeoutExpired("npx", runner.PROMPTFOO_TIMEOUT_S)

    with pytest.raises(PromptfooError, match=str(runner.PROMPTFOO_TIMEOUT_S)):
        run_candidate(CAND, RECS, workdir=tmp_path, runner=hung)


def test_npx_really_stops_a_process_that_outlives_the_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "PROMPTFOO_TIMEOUT_S", 0.2)
    with pytest.raises(subprocess.TimeoutExpired):
        runner._npx(["sleep", "30"], tmp_path)


def test_the_default_timeout_is_generous_but_finite() -> None:
    assert 600 <= runner.PROMPTFOO_TIMEOUT_S <= 7200
