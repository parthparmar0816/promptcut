"""Command-line entry point: one run, one report, and refusals that say what to fix.

Every refusal here exits non-zero without writing a report. A half-written report is worse
than none: it is the artifact a client forwards, and nobody reads an exit code off a file.
"""

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from promptcut.candidates import NoModelsConfigured, build_candidates
from promptcut.corpus import Corpus, CorpusTooSmall
from promptcut.fieldspec import infer
from promptcut.ingest import AmbiguousSchema, Mapping, load, load_call_definition, normalize
from promptcut.models import FieldRule, FieldSpec
from promptcut.prompts import variants
from promptcut.report import render
from promptcut.runner import PromptfooError, _npx
from promptcut.scoring import Judge, LlmJudge
from promptcut.search import ControlTooNoisy, search

_BUILTIN_VARIANT_IDS = ("identity", "collapse_whitespace", "drop_examples")
"""The variants ``prompts.variants`` always offers, pinned by a test so a fourth cannot go
unreported as a dropped duplicate."""


class _JudgeConfig(BaseModel):
    """Which model judges free-text fields, and where its key is read from."""

    model_config = ConfigDict(extra="forbid")

    model: str
    api_key_env: str


class _Config(BaseModel):
    """Per-client run configuration, read from a YAML or JSON file.

    Unknown keys are refused rather than ignored, so a mistyped key is a loud failure instead
    of a silently defaulted run.

    The numbers that decide whether a candidate passes are bounded rather than trusted, since
    a config file can hold anything YAML or JSON will parse. ``NaN`` and the infinities are
    both reachable as ``.nan`` and ``.inf``, and each fails open in its own direction: ``NaN``
    fails every comparison it is put to, while ``inf`` passes every upper bound. Every numeric
    here is therefore bounded **and** required to be finite.

    The bounds on ``floor`` duplicate a check ``search`` already makes before any spend: they
    only fail earlier and name the offending config field rather than the search parameter.
    The bounds on ``budget_usd``, ``monthly_calls`` and ``latency_ceiling_ms`` are the only
    guard those three values have anywhere. A tolerance is an upper bound on a numeric
    difference, so an infinite one passes every candidate value: tolerances are finite and
    non-negative too. An infinite ``budget_usd`` is refused rather
    than read as "no ceiling": a tool spending a client's money under their own keys should
    not take an unbounded mandate from a typo.
    """

    model_config = ConfigDict(extra="forbid")

    models: list[str] = Field(default_factory=list)
    floor: float = Field(default=0.98, gt=0, le=1)
    budget_usd: float = Field(default=10.0, ge=0, allow_inf_nan=False)
    seed: int = 0
    latency_ceiling_ms: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    param_grid: dict[str, list[Any]] = Field(default_factory=dict)
    prompt_variants: dict[str, str] = Field(default_factory=dict)
    mapping: Mapping | None = None
    monthly_calls: int | None = Field(default=None, gt=0)
    field_rules: dict[str, FieldRule] | None = None
    tolerances: dict[str, Annotated[float, Field(ge=0, allow_inf_nan=False)]] = Field(
        default_factory=dict
    )
    order_significant: list[str] = Field(default_factory=list)
    judge: _JudgeConfig | None = None


def _load_config(path: Path) -> _Config:
    """Read and validate the run configuration.

    Args:
        path: A `.json`, `.yaml` or `.yml` file, read as UTF-8. JSON is parsed as JSON, as in
            ingest, because PyYAML reads exponent floats such as `1e-3` as strings.

    Returns:
        The validated configuration.

    Raises:
        ValueError: If the suffix is not supported, or the file does not validate.
        yaml.YAMLError: If a YAML file is malformed.
    """
    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix == ".json":
        raw = json.loads(text)
    elif suffix in {".yaml", ".yml"}:
        raw = yaml.safe_load(text)
    else:
        raise ValueError(f"unsupported config format {suffix!r}; expected .json, .yaml or .yml")
    return _Config.model_validate(raw or {})


def _check_writable(out: Path) -> None:
    """Refuse an output path before the run starts, so a typo cannot cost a paid run.

    Args:
        out: Where the report is to be written.

    Raises:
        ValueError: If the path names a directory, or its parent is missing or unwritable.
            `render` is the last step of a run: a path that fails there discards results the
            client has already paid for, after the budget is spent and with the corpus about
            to be deleted. Checked first, the same typo costs nothing.
    """
    if out.is_dir():
        raise ValueError(f"--out {out} is a directory; name the file to write")
    if not out.parent.is_dir():
        raise ValueError(f"--out directory {out.parent} does not exist; create it first")
    if not os.access(out.parent, os.W_OK):
        raise ValueError(f"--out directory {out.parent} is not writable")


def _comparison_spec(config: _Config, outputs: list[str]) -> tuple[FieldSpec, list[str]]:
    """Choose the comparison rules and find the fields they leave to a judge.

    Args:
        config: The run configuration; its `field_rules`, when present, override inference.
            Its `tolerances` and `order_significant` are applied either way, because a client
            who declared them meant them whether or not they also wrote rules.
        outputs: Every scorable baseline output, used to see which fields exist at all.

    Returns:
        The spec to score with, and the fields seen in the outputs that it does not declare.
        A client-written spec with a mistyped key downgrades a field from an exact comparison
        to a judge's opinion, and this second list is where that becomes visible.
    """
    inferred = infer(outputs)
    if config.field_rules is None:
        inferred.tolerances.update(config.tolerances)
        inferred.order_significant.update(config.order_significant)
        return inferred, []
    spec = FieldSpec(
        dict(config.field_rules), dict(config.tolerances), set(config.order_significant)
    )
    return spec, sorted(set(inferred.rules) - set(spec.rules))


def _prompt_variants(
    template: str, extra: dict[str, str]
) -> tuple[list[tuple[str, str]], list[str]]:
    """Build the prompt variants to replay and name the ones dropped as duplicates.

    Args:
        template: The client's prompt, exactly as written.
        extra: Client-supplied variants, as variant id to prompt text.

    Returns:
        The variants to replay, and the ids dropped because their text matched an earlier
        variant. A dropped variant is named rather than silently omitted.
    """
    kept = variants(template, extra)
    kept_ids = {variant_id for variant_id, _ in kept}
    offered = [*_BUILTIN_VARIANT_IDS, *extra]
    return kept, [variant_id for variant_id in offered if variant_id not in kept_ids]


def _judge(config: _JudgeConfig | None) -> Judge | None:
    """Build the differential judge, if one is configured.

    Args:
        config: The judge section of the run configuration, or None.

    Returns:
        A judge, or None when free-text fields are to be compared byte for byte.

    Raises:
        ValueError: If the named environment variable holds no key. Running on without a judge
            would mark every free-text field a regression and read as a broken pipeline.
    """
    if config is None:
        return None
    key = os.environ.get(config.api_key_env)
    if not key:
        raise ValueError(
            f"the judge's api_key_env {config.api_key_env!r} is empty or unset; export it, or "
            "remove the judge section to compare free text byte for byte"
        )
    return LlmJudge(config.model, key)


def _report_ambiguous_schema(error: AmbiguousSchema, traffic: Path, config: Path) -> None:
    """Turn ingest's refusal to guess a column mapping into something actionable.

    Args:
        error: The refusal, carrying every column seen across the rows.
        traffic: The traffic file the columns came from.
        config: The config file a mapping block belongs in.
    """
    columns = "\n".join(f"  - {column}" for column in error.columns)
    print(
        "promptcut will not guess which column holds the model's output. A wrong guess would\n"
        "corrupt every number in the report, so there is no default.\n\n"
        f"Columns seen in {traffic}:\n{columns}\n\n"
        f"Add a mapping block to {config} naming them, for example:\n\n"
        "mapping:\n"
        "  inputs: [the column or columns the prompt fills from]\n"
        "  baseline_output: the column holding the model's output\n"
        "  record_id: optional, a stable id column\n"
        "  error_field: optional, a column flagging a failed production call",
        file=sys.stderr,
    )


def _warn_if_stale(out: Path, existed: bool) -> None:
    """Say that an earlier report is still sitting at the output path after a failed run.

    Args:
        out: The output path.
        existed: Whether a file was already there when the run started.
    """
    if existed:
        print(
            f"promptcut: no report was written. The file at {out} is from an earlier run and "
            "has not been updated; do not forward it as this run's result.",
            file=sys.stderr,
        )


def _run(args: argparse.Namespace, runner: Callable[[list[str], Path], str]) -> int:
    """Ingest, search and report one call site.

    Args:
        args: Parsed `run` arguments.
        runner: Executes the promptfoo command; injected so tests never shell out.

    Returns:
        0 once the report is written.

    Raises:
        AmbiguousSchema: If the configuration supplies no column mapping.
        ValueError: If the output path cannot be written, or the mapping names a column the
            traffic does not hold.
        Exception: Every other failure propagates to `main`, which exits non-zero without
            writing a report.
    """
    _check_writable(Path(args.out))
    config = _load_config(Path(args.config))
    call_def = load_call_definition(Path(args.call_def))
    traffic = Path(args.traffic)
    try:
        records = normalize(load(traffic), config.mapping)
    except KeyError as error:
        raise ValueError(
            f"a row in {traffic} has no column {error}, which the mapping names; check the "
            "mapping against the file's real columns"
        ) from error
    judge = _judge(config.judge)
    with TemporaryDirectory(prefix="promptcut-corpus-") as tmp:
        corpus = Corpus(Path(tmp) / "corpus.db")
        corpus.add(records)
        spec, undeclared = _comparison_spec(
            config, [record.baseline_output for record in corpus.scorable()]
        )
        kept, dropped = _prompt_variants(call_def.prompt_template, config.prompt_variants)
        candidates = build_candidates(
            call_def, models=config.models, prompt_variants=kept, param_grid=config.param_grid
        )
        outcome = search(
            call_def=call_def,
            corpus=corpus,
            candidates=candidates,
            spec=spec,
            floor=config.floor,
            budget_usd=config.budget_usd,
            latency_ceiling_ms=config.latency_ceiling_ms,
            seed=config.seed,
            judge=judge,
            runner=runner,
        )
        out = render(
            outcome,
            monthly_calls=config.monthly_calls,
            out=Path(args.out),
            floor=config.floor,
            spec=spec,
            spec_was_inferred=config.field_rules is None,
            latency_ceiling_ms=config.latency_ceiling_ms,
            undeclared_fields=undeclared,
            dropped_variants=dropped,
            errored_records=corpus.errored_count(),
        )
    print(f"Report written to {out}")
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Callable[[list[str], Path], str] = _npx,
) -> int:
    """Parse arguments, run one call site, and translate every failure into an exit code.

    Args:
        argv: Arguments to parse, or None to read them from the command line.
        runner: Executes the promptfoo command, defaulting to the runner module's own so the
            two cannot drift apart; injected so tests never shell out.

    Returns:
        0 on success, 2 when the traffic needs an explicit column mapping, 1 on any other
        known failure. No report is written on a non-zero exit.

    Raises:
        Exception: Any failure not listed above propagates after the stale-report warning has
            been printed, so a client never forwards an earlier report as this run's result.
    """
    parser = argparse.ArgumentParser(
        prog="promptcut",
        description="Prove an LLM pipeline change did not cost accuracy, and show what it saves.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    run = subcommands.add_parser(
        "run", help="Replay logged traffic against candidate configurations and write a report."
    )
    run.add_argument("--traffic", required=True, help="Logged traffic: .jsonl, .csv or .json.")
    run.add_argument(
        "--call-def",
        required=True,
        dest="call_def",
        help="The call definition in use: prompt, model and params.",
    )
    run.add_argument("--config", required=True, help="Run configuration: models, floor, budget.")
    run.add_argument("--out", required=True, help="Where to write the HTML report.")
    args = parser.parse_args(argv)
    out = Path(args.out)
    stale = out.is_file()
    completed = False
    try:
        code = _run(args, runner)
        completed = True
        return code
    except AmbiguousSchema as error:
        _report_ambiguous_schema(error, Path(args.traffic), Path(args.config))
        return 2
    except (
        ControlTooNoisy,
        CorpusTooSmall,
        NoModelsConfigured,
        PromptfooError,
        OSError,
        ValueError,
        yaml.YAMLError,
    ) as error:
        print(f"promptcut: {error}", file=sys.stderr)
        return 1
    finally:
        # Any failure, listed or not, must flag a stale report.
        if not completed:
            _warn_if_stale(out, stale)
