"""End-to-end test: the whole CLI over a corpus captured from a real pipeline, with no network."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from promptcut.cli import main
from promptcut.fieldspec import infer
from promptcut.scoring import compare
from promptcut.search import _control_failure_summary

FIXTURES = Path(__file__).parent / "fixtures"
TRAFFIC = FIXTURES / "email_ai_extraction_traffic.jsonl"
WITH_DEFAULTS = FIXTURES / "email_ai_extraction_traffic_with_defaults.jsonl"
CALL_DEF = FIXTURES / "email_ai_extraction_call.json"
CONFIG = FIXTURES / "email_ai_extraction_config.yaml"
DEVANAGARI = re.compile("[ऀ-ॿ]")
GUJARATI = re.compile("[઀-૿]")


def _rows() -> list[dict[str, Any]]:
    return [json.loads(line) for line in TRAFFIC.read_text(encoding="utf-8").splitlines()]


def _replay(candidate_matches_baseline: bool) -> Callable[[list[str], Path], str]:
    """Stand in for promptfoo at zero cost: the control replays the logged output exactly.

    The command line is identical for every run, so the candidate is told apart by the model
    id in the config the runner wrote, which is what the real replay would key on too.
    """
    candidate_model = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["models"][0]

    def run(cmd: list[str], cwd: Path) -> str:
        config = yaml.safe_load((cwd / "promptfooconfig.yaml").read_text(encoding="utf-8"))
        is_candidate = config["providers"][0]["id"] == candidate_model
        by_text = {row["text"]: row["output"] for row in _rows()}
        rows = [
            {
                "testIdx": i,
                "response": {
                    "output": (
                        '{"title": "a different answer"}'
                        if is_candidate and not candidate_matches_baseline
                        else by_text[test["vars"]["text"]]
                    )
                },
                "cost": 0,
                "latencyMs": 100.0,
            }
            for i, test in enumerate(config["tests"])
        ]
        return json.dumps({"results": {"results": rows}})

    return run


def _run_cli(tmp_path: Path, runner: Callable[[list[str], Path], str]) -> str:
    out = tmp_path / "r.html"
    code = main(
        [
            "run",
            "--traffic", str(TRAFFIC),
            "--call-def", str(CALL_DEF),
            "--config", str(CONFIG),
            "--out", str(out),
        ],
        runner=runner,
    )
    assert code == 0
    return out.read_text(encoding="utf-8")


def test_fixture_is_large_enough_and_exercises_indic_text() -> None:
    rows = _rows()
    assert len(rows) == 150
    assert any(DEVANAGARI.search(row["text"]) for row in rows)
    assert any(GUJARATI.search(row["text"]) for row in rows)


def test_a_candidate_that_reproduces_the_baseline_is_recommended(tmp_path: Path) -> None:
    report = _run_cli(tmp_path, _replay(candidate_matches_baseline=True))
    assert "Recommended:" in report
    assert "No candidate qualified" not in report
    assert "100.0%" in report


def test_a_candidate_that_differs_everywhere_is_not_recommended(tmp_path: Path) -> None:
    report = _run_cli(tmp_path, _replay(candidate_matches_baseline=False))
    assert "No candidate qualified." in report
    assert "Recommended:" not in report


def test_pydantic_defaults_in_the_log_fail_the_control_on_counterparty_and_doc_date() -> None:
    """Pin the first-run.md claim about intervention 3 to the committed with-defaults capture."""
    final = _rows()[:75]
    with_defaults = {
        row["id"]: row["output"]
        for row in (
            json.loads(line) for line in WITH_DEFAULTS.read_text(encoding="utf-8").splitlines()
        )
    }
    spec = infer([row["output"] for row in _rows()])
    scores = [
        compare(with_defaults[row["id"]], row["output"], spec, None, record_id=row["id"])
        for row in final
    ]
    summary = _control_failure_summary(scores)
    assert "counterparty (75 of 75 records)" in summary
    assert "doc_date (75 of 75 records)" in summary
