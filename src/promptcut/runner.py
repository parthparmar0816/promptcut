"""Run one candidate over the logged records through the promptfoo CLI, failing loudly."""

import json
import math
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from promptcut.models import Candidate, Record

CONFIG_NAME = "promptfooconfig.yaml"
RESULTS_NAME = "results.json"
# The output shape is a parsing contract; every fixture was captured from this version.
PROMPTFOO_SPEC = "promptfoo@0.127.0"
PROMPTFOO_TIMEOUT_S = 1800
"""Per-candidate ceiling on a promptfoo run, so a hung process cannot block a paid run forever."""


class PromptfooError(Exception):
    """Raised when a promptfoo run did not produce exactly one clean result per record.

    A partial result set is never returned: a truncated run scored on what came back would
    turn a transport failure into a plausible-looking accuracy number.
    """


@dataclass
class RawCall:
    """One replayed call's output with its cost and latency."""

    record_id: str
    output: str
    cost_usd: float
    latency_ms: float


def _npx(cmd: list[str], cwd: Path) -> str:
    """Run a promptfoo command and return the text of its results file.

    Args:
        cmd: The full command line.
        cwd: Directory to run in; also where the results file is written.

    Returns:
        The contents of the results file.

    Raises:
        subprocess.CalledProcessError: If the command exits non-zero.
        subprocess.TimeoutExpired: If it runs longer than `PROMPTFOO_TIMEOUT_S`; the child is
            killed before this is raised.
        OSError: If the command cannot be started or the results file cannot be read.
    """
    subprocess.run(
        cmd,
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        timeout=PROMPTFOO_TIMEOUT_S,
    )
    return (cwd / RESULTS_NAME).read_text(encoding="utf-8")


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PromptfooError(f"result {what} is not a number: {value!r}")
    if not math.isfinite(value) or value < 0:
        raise PromptfooError(f"result {what} is not a finite non-negative number: {value!r}")
    return float(value)


def _parse(text: str, records: list[Record]) -> list[RawCall]:
    try:
        rows = json.loads(text)["results"]["results"]
    except (ValueError, KeyError, TypeError) as exc:
        raise PromptfooError(f"unparseable promptfoo results: {exc!r}") from exc
    if not isinstance(rows, list) or len(rows) != len(records):
        raise PromptfooError(
            f"expected {len(records)} results, got "
            f"{len(rows) if isinstance(rows, list) else type(rows).__name__}"
        )
    by_idx: dict[int, RawCall] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise PromptfooError(f"result is not an object: {row!r}")
        idx = row.get("testIdx")
        if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx < len(records):
            raise PromptfooError(f"result has an invalid testIdx: {idx!r}")
        if idx in by_idx:
            raise PromptfooError(f"duplicate result for testIdx {idx}")
        if row.get("error"):
            raise PromptfooError(f"result {idx} errored: {row['error']!r}")
        response = row.get("response")
        output = response.get("output") if isinstance(response, dict) else None
        if not isinstance(output, str):
            raise PromptfooError(f"result {idx} has no string output")
        by_idx[idx] = RawCall(
            records[idx].record_id,
            output,
            _number(row.get("cost"), "cost"),
            _number(row.get("latencyMs"), "latencyMs"),
        )
    return [by_idx[i] for i in range(len(records))]


def run_candidate(
    candidate: Candidate,
    records: list[Record],
    *,
    workdir: Path,
    runner: Callable[[list[str], Path], str] = _npx,
) -> list[RawCall]:
    """Replay the records against a candidate with promptfoo.

    Args:
        candidate: The configuration to run.
        records: The logged calls to replay; one result is expected per record.
        workdir: Directory the config and results are written in.
        runner: Executes the command in a directory and returns the results JSON text;
            injected so tests never shell out.

    Returns:
        One RawCall per record, in record order.

    Raises:
        PromptfooError: On any failure whatsoever: no records, a failed or missing process,
            unparseable output, a result count or index that does not match the records, or
            an errored or malformed result.
    """
    if not records:
        raise PromptfooError("no records to run")
    config = {
        "prompts": [candidate.prompt_template],
        "providers": [{"id": candidate.model, "config": candidate.params}],
        "tests": [{"vars": r.inputs} for r in records],
    }
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / CONFIG_NAME).write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    # A reused workdir must not let a stale results file stand in for this run's.
    (workdir / RESULTS_NAME).unlink(missing_ok=True)
    # A cached row reports cost and latency of a call that did not happen on this run.
    cmd = ["npx", PROMPTFOO_SPEC, "eval", "-c", CONFIG_NAME, "--output", RESULTS_NAME, "--no-cache"]
    try:
        text = runner(cmd, workdir)
    except subprocess.CalledProcessError as exc:
        raise PromptfooError(f"promptfoo exited {exc.returncode}: {exc.stderr}") from exc
    except subprocess.TimeoutExpired as exc:
        raise PromptfooError(
            f"promptfoo did not finish within {PROMPTFOO_TIMEOUT_S} seconds and was stopped"
        ) from exc
    except OSError as exc:
        raise PromptfooError(f"promptfoo run failed: {exc!r}") from exc
    return _parse(text, records)
