"""Tests for the CLI: wiring, the ambiguous-schema remedy, and failures that write no report."""

import json
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

from promptcut.cli import _BUILTIN_VARIANT_IDS, _comparison_spec, _Config, main
from promptcut.prompts import variants
from promptcut.scoring import compare

BASELINE = '{"answer": "A", "appointment_ts": "2026-01-01T09:00:00Z"}'
CONTROL_MODEL = "openai:current"
CANDIDATE_MODEL = "openai:cheap"
COSTS = {CONTROL_MODEL: 0.001, CANDIDATE_MODEL: 0.0002}
PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


class Fake:
    """Stands in for promptfoo: echoes each record's baseline, priced per model."""

    def __init__(self, costs: dict[str, float], *, fail: bool = False) -> None:
        self.costs = costs
        self.fail = fail
        self.models: list[str] = []

    def __call__(self, cmd: list[str], cwd: Path) -> str:
        if self.fail:
            raise OSError("npx: command not found")
        config = yaml.safe_load((cwd / "promptfooconfig.yaml").read_text(encoding="utf-8"))
        model = config["providers"][0]["id"]
        self.models.append(model)
        rows = [
            {
                "testIdx": i,
                "response": {"output": BASELINE},
                "cost": self.costs[model],
                "latencyMs": 100.0,
            }
            for i in range(len(config["tests"]))
        ]
        return json.dumps({"results": {"results": rows}})


def _write_traffic(tmp_path: Path, extra: list[Any] | None = None) -> Path:
    rows: list[Any] = [
        {"id": f"r{i:03d}", "rid": f"r{i:03d}", "output": BASELINE, "errored": False}
        for i in range(60)
    ]
    rows += [
        {"id": f"r{i:03d}", "rid": f"r{i:03d}", "output": "", "errored": True}
        for i in range(60, 62)
    ]
    rows += extra or []
    path = tmp_path / "traffic.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


def _write_call_def(tmp_path: Path) -> Path:
    path = tmp_path / "call.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "prompt": "Answer for {{rid}}",
                "model": CONTROL_MODEL,
                "params": {"temperature": 0.0},
            }
        ),
        encoding="utf-8",
    )
    return path


def _write_config(tmp_path: Path, **overrides: Any) -> Path:
    config: dict[str, Any] = {
        "models": [CANDIDATE_MODEL],
        "floor": 0.98,
        "budget_usd": 5.0,
        "seed": 7,
        "monthly_calls": 100_000,
        "mapping": {
            "inputs": ["rid"],
            "baseline_output": "output",
            "record_id": "id",
            "error_field": "errored",
        },
    }
    config.update(overrides)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def _run_cli(
    tmp_path: Path,
    fake: Fake,
    *,
    out: Path | None = None,
    extra_rows: list[Any] | None = None,
    **overrides: Any,
) -> tuple[int, Path]:
    out = tmp_path / "report.html" if out is None else out
    code = main(
        [
            "run",
            "--traffic", str(_write_traffic(tmp_path, extra_rows)),
            "--call-def", str(_write_call_def(tmp_path)),
            "--config", str(_write_config(tmp_path, **overrides)),
            "--out", str(out),
        ],
        runner=fake,
    )
    return code, out


def test_cli_run_writes_a_report(tmp_path: Path) -> None:
    fake = Fake(COSTS)
    code, out = _run_cli(tmp_path, fake)
    assert code == 0 and out.exists()
    html = out.read_text(encoding="utf-8")
    assert CANDIDATE_MODEL in html
    # 30 search records, 30 held out: $0.001000 a call against $0.000200 over 100,000 calls.
    assert "100,000" in html and "$80.00" in html
    # Control on the search records, the candidate, then both again on the held-out ones.
    assert fake.models == [CONTROL_MODEL, CANDIDATE_MODEL, CONTROL_MODEL, CANDIDATE_MODEL]


def test_cli_reports_ambiguous_schema_with_the_column_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run_cli(tmp_path, Fake(COSTS), mapping=None)
    err = capsys.readouterr().err
    assert code == 2
    assert not out.exists()
    for column in ("id", "rid", "output", "errored"):
        assert column in err
    assert "mapping:" in err and "baseline_output:" in err


def test_cli_refuses_to_guess_a_model_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run_cli(tmp_path, Fake(COSTS), models=[])
    assert code == 1 and not out.exists()
    assert "refusing to pick a default" in capsys.readouterr().err


def test_cli_writes_no_report_when_a_replay_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = _run_cli(tmp_path, Fake(COSTS, fail=True))
    assert code == 1
    assert not out.exists()  # no failure text can reach an artifact that was never written
    assert capsys.readouterr().err.strip()


def test_cli_names_a_dropped_client_variant(tmp_path: Path) -> None:
    code, out = _run_cli(
        tmp_path, Fake(COSTS), prompt_variants={"clients_own_rewrite": "Answer for {{rid}}"}
    )
    assert code == 0
    html = out.read_text(encoding="utf-8")
    assert "clients_own_rewrite" in html and "duplicate" in html.lower()


def test_cli_lists_a_field_the_spec_does_not_declare(tmp_path: Path) -> None:
    code, out = _run_cli(
        tmp_path,
        Fake(COSTS),
        field_rules={"answer": "exact", "appointment_tss": "ignore"},
    )
    assert code == 0
    html = out.read_text(encoding="utf-8")
    assert "<code>appointment_ts</code>" in html  # the key the typo left undeclared
    assert "does not declare them" in html


def test_cli_reports_the_errored_record_count(tmp_path: Path) -> None:
    code, out = _run_cli(tmp_path, Fake(COSTS))
    assert code == 0
    html = out.read_text(encoding="utf-8")
    assert re.search(r"\(errored or empty baseline\)</th><td>2</td>", html)


def test_cli_refuses_a_judge_whose_api_key_is_not_set(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PROMPTCUT_TEST_KEY", raising=False)
    code, out = _run_cli(
        tmp_path,
        Fake(COSTS),
        judge={"model": "openai:judge", "api_key_env": "PROMPTCUT_TEST_KEY"},
    )
    assert code == 1 and not out.exists()
    assert "PROMPTCUT_TEST_KEY" in capsys.readouterr().err


def test_builtin_variant_ids_are_still_the_three_the_cli_names() -> None:
    # Every transform changes this template, so none of the three is dropped as a duplicate.
    template = "Instructions.  \n\n\n\nExample: foo"
    assert [vid for vid, _ in variants(template)] == list(_BUILTIN_VARIANT_IDS)


def test_console_entry_point_is_declared() -> None:
    config = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    assert config["project"]["scripts"]["promptcut"] == "promptcut.cli:main"


def test_cli_names_the_mapped_column_a_row_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mapping = {"inputs": ["rid"], "baseline_output": "respones"}  # a typo for "response"
    code, out = _run_cli(tmp_path, Fake(COSTS), mapping=mapping)
    assert code == 1 and not out.exists()
    assert "respones" in capsys.readouterr().err


def test_cli_refuses_an_unwritable_out_path_before_spending_anything(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = Fake(COSTS)
    code, out = _run_cli(tmp_path, fake, out=tmp_path / "nope" / "report.html")
    assert code == 1 and not out.exists()
    assert fake.models == []  # nothing was replayed, so nothing was paid for
    assert "does not exist" in capsys.readouterr().err


def test_cli_refuses_an_out_path_that_is_a_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = Fake(COSTS)
    code, _ = _run_cli(tmp_path, fake, out=tmp_path)
    assert code == 1 and fake.models == []
    assert "is a directory" in capsys.readouterr().err


def test_cli_warns_that_an_earlier_report_was_not_updated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report.html"
    out.write_text("yesterday's results", encoding="utf-8")
    code, _ = _run_cli(tmp_path, Fake(COSTS, fail=True), out=out)
    assert code == 1
    assert out.read_text(encoding="utf-8") == "yesterday's results"  # not silently deleted
    assert "from an earlier run" in capsys.readouterr().err


def test_cli_says_the_spec_was_inferred_when_the_config_declares_no_rules(
    tmp_path: Path,
) -> None:
    code, out = _run_cli(tmp_path, Fake(COSTS))
    assert code == 0
    assert "inferred from your baseline outputs" in out.read_text(encoding="utf-8")


@pytest.mark.parametrize("floor", [0, -0.5, 1.5, float("nan"), float("inf")])
def test_cli_rejects_a_floor_that_would_make_the_verdict_meaningless(
    tmp_path: Path, floor: float
) -> None:
    # search guards floor too; the config bound only fails earlier and names the config field.
    fake = Fake(COSTS)
    code, out = _run_cli(tmp_path, fake, floor=floor)
    assert code == 1 and not out.exists()
    assert fake.models == []  # refused before the control was paid for


@pytest.mark.parametrize("volume", [0, -100])
def test_cli_rejects_a_monthly_volume_that_cannot_be_a_volume(
    tmp_path: Path, volume: int
) -> None:
    code, out = _run_cli(tmp_path, Fake(COSTS), monthly_calls=volume)
    assert code == 1 and not out.exists()


def test_cli_rejects_a_negative_budget(tmp_path: Path) -> None:
    code, out = _run_cli(tmp_path, Fake(COSTS), budget_usd=-1.0)
    assert code == 1 and not out.exists()


@pytest.mark.parametrize("ceiling", [0, -1.0, float("nan"), float("inf")])
def test_cli_rejects_a_latency_ceiling_that_is_not_a_real_ceiling(
    tmp_path: Path, ceiling: float
) -> None:
    # NaN excluded every candidate and printed "nan ms"; inf excludes none and prints "inf ms".
    fake = Fake(COSTS)
    code, out = _run_cli(tmp_path, fake, latency_ceiling_ms=ceiling)
    assert code == 1 and not out.exists()
    assert fake.models == []


@pytest.mark.parametrize("tolerance", [float("inf"), float("nan"), -0.5])
def test_cli_rejects_a_tolerance_that_is_not_finite_and_non_negative(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], tolerance: float
) -> None:
    # An infinite tolerance is an upper bound nothing can exceed: every numeric field passes.
    fake = Fake(COSTS)
    code, out = _run_cli(tmp_path, fake, tolerances={"total": tolerance})
    assert code == 1 and not out.exists()
    assert fake.models == []
    assert "tolerances.total" in capsys.readouterr().err


def test_declared_tolerances_and_order_are_honoured_without_field_rules() -> None:
    config = _Config(tolerances={"total": 0.5}, order_significant=["tags"])
    assert config.field_rules is None
    outputs = ['{"total": 10, "tags": ["a", "b"]}']
    spec, undeclared = _comparison_spec(config, outputs)
    assert undeclared == []
    assert spec.tolerances == {"total": 0.5}
    assert spec.order_significant == {"tags"}
    # The client's 0.5 applies, not the inferred 0.01: 0.4 off passes, 0.6 off does not.
    base = '{"total": 10, "tags": ["a", "b"]}'
    assert compare(base, '{"total": 10.4, "tags": ["a", "b"]}', spec).equivalent
    assert not compare(base, '{"total": 10.6, "tags": ["a", "b"]}', spec).equivalent
    # And order matters because the client said so.
    assert not compare(base, '{"total": 10, "tags": ["b", "a"]}', spec).equivalent


def test_a_reordered_list_still_passes_when_order_was_not_declared() -> None:
    spec, _ = _comparison_spec(_Config(), ['{"tags": ["a", "b"]}'])
    assert compare('{"tags": ["a", "b"]}', '{"tags": ["b", "a"]}', spec).equivalent


def test_cli_rejects_an_unbounded_budget(tmp_path: Path) -> None:
    # "No ceiling at all" on a tool spending the client's money must not come from a typo.
    fake = Fake(COSTS)
    code, out = _run_cli(tmp_path, fake, budget_usd=float("inf"))
    assert code == 1 and not out.exists()
    assert fake.models == []


def _row(record_id: str, output: Any) -> dict[str, Any]:
    return {"id": record_id, "rid": record_id, "output": output, "errored": False}


@pytest.mark.parametrize(
    ("extra", "named"),
    [
        ([_row("r000", BASELINE)], "r000"),  # a retry reusing a request id
        ([_row("x1", {"answer": "A"})], "dict"),  # a log that stored the parsed response
        ([_row("x1", None)], "NoneType"),
        ([_row("x1", True)], "bool"),  # SQLite would have stored '1'
        ([_row("x1", 42)], "int"),  # ... and '42'
        (["not an object"], "to be an object"),  # a .jsonl line holding a scalar
        ([["a", "b"]], "to be an object"),  # ... or an array
    ],
)
def test_cli_refuses_ordinary_export_shapes_and_flags_the_stale_report(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[Any], named: str
) -> None:
    out = tmp_path / "report.html"
    out.write_text("yesterday's results", encoding="utf-8")
    fake = Fake(COSTS)
    code, _ = _run_cli(tmp_path, fake, out=out, extra_rows=extra)
    err = capsys.readouterr().err
    assert code == 1 and fake.models == []
    assert named in err and "Traceback" not in err
    assert "from an earlier run" in err
    assert out.read_text(encoding="utf-8") == "yesterday's results"


def test_cli_flags_the_stale_report_for_an_exception_nobody_listed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    class Boom(Fake):
        def __call__(self, cmd: list[str], cwd: Path) -> str:
            raise RecursionError("deep")

    out = tmp_path / "report.html"
    out.write_text("yesterday's results", encoding="utf-8")
    with pytest.raises(RecursionError):
        _run_cli(tmp_path, Boom(COSTS), out=out)
    assert "from an earlier run" in capsys.readouterr().err


def test_cli_does_not_warn_about_a_stale_report_on_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "report.html"
    out.write_text("yesterday's results", encoding="utf-8")
    code, _ = _run_cli(tmp_path, Fake(COSTS), out=out)
    assert code == 0
    assert "from an earlier run" not in capsys.readouterr().err


def test_cli_excludes_empty_and_whitespace_baselines_from_scoring(tmp_path: Path) -> None:
    extra = [_row("e1", ""), _row("e2", "  \n\t")]
    code, out = _run_cli(tmp_path, Fake(COSTS), extra_rows=extra)
    assert code == 0
    html = out.read_text(encoding="utf-8")
    # The two errored rows plus the two empty ones; and 60 scorable records, not 62.
    assert re.search(r"excluded from scoring \(errored or empty baseline\)</th><td>4</td>", html)
    assert re.search(r"Records scored in the search</th><td>30</td>", html)
