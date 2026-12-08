"""End-to-end test: the whole CLI over a corpus captured from a real pipeline, with no network."""

import json
import re
from pathlib import Path

import yaml

from promptcut.cli import main

FIXTURES = Path(__file__).parent / "fixtures"
TRAFFIC = FIXTURES / "email_ai_extraction_traffic.jsonl"
CALL_DEF = FIXTURES / "email_ai_extraction_call.json"
CONFIG = FIXTURES / "email_ai_extraction_config.yaml"
DEVANAGARI = re.compile("[ऀ-ॿ]")
GUJARATI = re.compile("[઀-૿]")


def _rows() -> list[dict[str, str]]:
    return [json.loads(line) for line in TRAFFIC.read_text(encoding="utf-8").splitlines()]


def _echo_baseline(cmd: list[str], cwd: Path) -> str:
    """Stand in for promptfoo: replay every record's logged output, at zero cost."""
    config = yaml.safe_load((cwd / "promptfooconfig.yaml").read_text(encoding="utf-8"))
    by_text = {row["text"]: row["output"] for row in _rows()}
    rows = [
        {
            "testIdx": i,
            "response": {"output": by_text[test["vars"]["text"]]},
            "cost": 0,
            "latencyMs": 100.0,
        }
        for i, test in enumerate(config["tests"])
    ]
    return json.dumps({"results": {"results": rows}})


def test_fixture_is_large_enough_and_exercises_indic_text() -> None:
    rows = _rows()
    assert len(rows) == 150
    assert any(DEVANAGARI.search(row["text"]) for row in rows)
    assert any(GUJARATI.search(row["text"]) for row in rows)


def test_full_pipeline_on_captured_fixture(tmp_path: Path) -> None:
    out = tmp_path / "r.html"
    code = main(
        [
            "run",
            "--traffic", str(TRAFFIC),
            "--call-def", str(CALL_DEF),
            "--config", str(CONFIG),
            "--out", str(out),
        ],
        runner=_echo_baseline,
    )
    assert code == 0 and out.exists()
    assert yaml.safe_load(CONFIG.read_text(encoding="utf-8"))["models"][0] in out.read_text(
        encoding="utf-8"
    )
