# tokendiff v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local CLI that replays a client's logged LLM traffic against cheaper candidate configurations and reports which ones hold accuracy, with evidence.

**Architecture:** Offline replay. Traffic and a call definition go into a SQLite corpus; a search runs candidate configurations through the promptfoo CLI; outputs are compared differentially against the logged baseline; a control run establishes the noise floor and a held-out partition scores the winner. Output is one self-contained HTML file.

**Tech Stack:** Python 3.12, pydantic v2 (ingest validation only), stdlib `sqlite3`, `argparse`, `subprocess`; promptfoo invoked as an external Node CLI; pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-tokendiff-design.md`

## Global Constraints

- Nothing is ever transmitted to us. No telemetry, no uploads, in either tier.
- The candidate vendor/model list is **per-client configuration, never a shipped default**. An empty or absent list is an error, not a cue to substitute defaults.
- An unparseable or ambiguous comparison counts as a **regression**, never a pass.
- The accuracy floor is **relative to the control run**, never absolute: `effective_floor = control.accuracy * floor`.
- **The holdout score is the reported score.** A candidate that wins the search and fails the holdout is reported as a failure.
- A run covers **exactly one call site**.
- Ingest **fails loudly rather than guessing**, and accepts a manual field mapping as the override.
- Licence: match promptfoo's (MIT or Apache-2.0) — confirm before publishing.

## Review Focus

1. **promptfoo subprocess fails or emits malformed JSON** — must abort the run; silently reading it as "all candidates passed" is Anti-goal 1. (Task 7)
2. **`baseline_output` is not JSON** (a free-text pipeline) — compare the whole output with the differential judge; do not crash or score 0. (Task 4)
3. **Corpus too small to split** — refuse the run rather than report a holdout number computed from nothing. (Task 5)
4. **Records whose production call itself errored** — excluded from scoring and counted separately; they are not regressions. (Task 2)
5. **Non-ASCII field values** (Devanagari, Gujarati) — survive normalization, storage and comparison byte-identical. (Task 4)

---

## File Structure

| File | Responsibility |
|---|---|
| `src/tokendiff/models.py` | Dataclasses and enums shared by every stage |
| `src/tokendiff/ingest.py` | Load jsonl/csv/json, normalize to `Record`, manual mapping override |
| `src/tokendiff/fieldspec.py` | Infer a per-field comparison rule from baseline outputs |
| `src/tokendiff/scoring.py` | Differential comparison of one candidate output against one baseline |
| `src/tokendiff/corpus.py` | SQLite store, deterministic sampling, search/holdout split |
| `src/tokendiff/prompts.py` | Mechanical prompt transforms |
| `src/tokendiff/candidates.py` | Build the candidate space from config |
| `src/tokendiff/runner.py` | Generate promptfoo config, invoke it, parse results |
| `src/tokendiff/search.py` | Control run, budget ceiling, floor logic, holdout re-score |
| `src/tokendiff/report.py` | Self-contained HTML report |
| `src/tokendiff/cli.py` | `argparse` entry point wiring the stages |

---

### Task 1: Core models

**Files:**
- Create: `src/tokendiff/models.py`
- Test: `tests/test_models.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `FieldRule` (StrEnum: `EXACT`, `NUMERIC`, `TEXT`, `IGNORE`); `FieldSpec(rules: dict[str, FieldRule], tolerances: dict[str, float], order_significant: set[str])`; `Record(record_id: str, inputs: dict[str, Any], baseline_output: str, errored: bool = False)`; `CallDefinition(prompt_template: str, model: str, params: dict[str, Any])`; `Candidate(candidate_id: str, model: str, prompt_template: str, params: dict[str, Any])`; `RecordScore(record_id: str, equivalent: bool, failed_fields: list[str])`; `CandidateResult(candidate: Candidate, accuracy: float, cost_usd: float, latency_p50_ms: float, scores: list[RecordScore])`.

- [ ] **Step 1: Write the failing test**

```python
def test_field_spec_defaults_unknown_field_to_text():
    spec = FieldSpec(rules={"a": FieldRule.EXACT}, tolerances={}, order_significant=set())
    assert spec.rule_for("a") is FieldRule.EXACT
    assert spec.rule_for("unseen") is FieldRule.TEXT

def test_candidate_result_accuracy_is_fraction_equivalent():
    scores = [RecordScore("1", True, []), RecordScore("2", False, ["total"])]
    assert CandidateResult.from_scores(candidate, scores, cost_usd=1.0, latency_p50_ms=10.0).accuracy == 0.5
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_models.py -v` — Expected: FAIL, module not found.

- [ ] **Step 3: Implement the models in `src/tokendiff/models.py`**

Dataclasses, not pydantic — these are internal. `FieldSpec.rule_for(field: str) -> FieldRule` returns `TEXT` for any field not in `rules`; an unseen field is prose until proven otherwise. `CandidateResult.from_scores(...)` is a classmethod computing `accuracy` as the fraction of scores with `equivalent is True`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_models.py -v` — Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tokendiff/models.py tests/test_models.py
git commit -m "feat: core data models"
```

---

### Task 2: Ingest

**Files:**
- Create: `src/tokendiff/ingest.py`
- Test: `tests/test_ingest.py`

**Interfaces:**
- Consumes: `Record` from Task 1.
- Produces: `Mapping(inputs: list[str], baseline_output: str, record_id: str | None, error_field: str | None)` (pydantic model); `load(path: Path) -> list[dict[str, Any]]`; `normalize(rows: list[dict], mapping: Mapping | None) -> list[Record]`; `load_call_definition(path: Path) -> CallDefinition`; `AmbiguousSchema(Exception)` carrying `.columns: list[str]`.

- [ ] **Step 1: Write the failing test**

```python
def test_load_reads_jsonl_csv_and_json_to_dicts(tmp_path): ...  # same 2 rows via all three formats

def test_normalize_without_mapping_raises_listing_columns():
    with pytest.raises(AmbiguousSchema) as e:
        normalize([{"a": 1, "b": 2, "c": 3}], None)
    assert set(e.value.columns) == {"a", "b", "c"}

def test_normalize_with_mapping_builds_records():
    rows = [{"doc": "x", "out": '{"total": 5}', "id": "r1"}]
    m = Mapping(inputs=["doc"], baseline_output="out", record_id="id", error_field=None)
    assert normalize(rows, m)[0] == Record("r1", {"doc": "x"}, '{"total": 5}', False)

def test_errored_records_are_flagged_not_dropped():   # Review Focus 4
    rows = [{"doc": "x", "out": "", "err": "timeout"}]
    m = Mapping(inputs=["doc"], baseline_output="out", record_id=None, error_field="err")
    assert normalize(rows, m)[0].errored is True

def test_record_id_is_generated_when_not_mapped(): ...  # stable index-based id

def test_load_call_definition_reads_prompt_model_and_params(tmp_path):
    cd = load_call_definition(write_yaml(prompt="p", model="m", params={"temperature": 0}))
    assert (cd.prompt_template, cd.model, cd.params) == ("p", "m", {"temperature": 0})

def test_call_definition_missing_prompt_raises(): ...   # ValidationError, names the field
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_ingest.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement `load` and `normalize` in `src/tokendiff/ingest.py`**

`load_call_definition` reads a YAML/JSON file with keys `prompt`, `model`, `params` and validates it through a pydantic model before returning a `CallDefinition`; a missing `prompt` or `model` raises. `load` dispatches on suffix (`.jsonl`, `.csv`, `.json`) and raises `ValueError` naming the suffix for anything else. `normalize` **never infers a mapping**: with `mapping=None` it always raises `AmbiguousSchema` carrying every column seen. A row whose `error_field` holds a truthy value yields `errored=True` and is kept.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_ingest.py -v` — Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tokendiff/ingest.py tests/test_ingest.py
git commit -m "feat: ingest with explicit field mapping"
```

---

### Task 3: Field-spec inference

**Files:**
- Create: `src/tokendiff/fieldspec.py`
- Test: `tests/test_fieldspec.py`

**Interfaces:**
- Consumes: `FieldSpec`, `FieldRule` from Task 1.
- Produces: `infer(outputs: list[str]) -> FieldSpec`.

- [ ] **Step 1: Write the failing test**

```python
def test_all_numeric_field_becomes_numeric_with_tolerance():
    spec = infer(['{"total": 1.5}', '{"total": 2.0}'])
    assert spec.rule_for("total") is FieldRule.NUMERIC and spec.tolerances["total"] == 0.01

def test_iso_timestamp_field_is_ignored():
    spec = infer(['{"ts": "2026-01-01T00:00:00Z"}', '{"ts": "2026-02-02T03:04:05Z"}'])
    assert spec.rule_for("ts") is FieldRule.IGNORE

def test_long_prose_field_is_text():
    spec = infer([json.dumps({"notes": "a " * 60}), json.dumps({"notes": "b " * 60})])
    assert spec.rule_for("notes") is FieldRule.TEXT

def test_non_json_outputs_yield_empty_spec():      # Review Focus 2
    assert infer(["plain text", "more text"]).rules == {}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_fieldspec.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement `infer` in `src/tokendiff/fieldspec.py`**

Parse each output as JSON, skipping any that fail. Pin these: every value numeric → `NUMERIC` with tolerance `0.01`; every value matching an ISO-8601 timestamp or a uuid → `IGNORE`; mean string length over 40 → `TEXT`. Everything else → `EXACT`. Remaining heuristics are the implementer's call. If no output parses, return an empty `FieldSpec`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_fieldspec.py -v` — Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tokendiff/fieldspec.py tests/test_fieldspec.py
git commit -m "feat: infer per-field comparison rules"
```

---

### Task 4: Differential scoring

**Files:**
- Create: `src/tokendiff/scoring.py`
- Test: `tests/test_scoring.py`

**Interfaces:**
- Consumes: `FieldSpec`, `FieldRule`, `RecordScore` from Task 1.
- Produces: `compare(baseline: str, candidate: str, spec: FieldSpec, judge: Judge | None = None) -> RecordScore`; `Judge` protocol with `equivalent(a: str, b: str) -> bool`.

This task owns Anti-goal 1. Every ambiguous path resolves to `equivalent=False`.

- [ ] **Step 1: Write the failing test**

```python
def test_identical_json_is_equivalent(): ...
def test_key_order_does_not_matter(): ...         # {"a":1,"b":2} vs {"b":2,"a":1}
def test_numeric_within_tolerance_passes(): ...   # 10.00 vs 10.005, tol 0.01
def test_numeric_outside_tolerance_fails_and_names_field(): ...
def test_ignored_field_difference_passes(): ...
def test_list_order_matters_only_when_declared(): ...

def test_unparseable_candidate_is_a_regression():            # Anti-goal 1
    assert compare('{"a": 1}', 'not json', spec).equivalent is False

def test_missing_field_in_candidate_is_a_regression(): ...
def test_extra_field_in_candidate_is_a_regression(): ...

def test_non_json_baseline_uses_judge_on_whole_output():     # Review Focus 2
    judge = FakeJudge(returns=True)
    assert compare("hello there", "hi there", FieldSpec({}, {}, set()), judge).equivalent is True

def test_non_json_baseline_without_judge_is_a_regression():
    assert compare("hello", "hi", FieldSpec({}, {}, set()), None).equivalent is False

def test_devanagari_values_compare_byte_identical():         # Review Focus 5
    assert compare('{"n": "नमस्ते"}', '{"n": "नमस्ते"}', spec).equivalent is True
    assert compare('{"n": "નમસ્તે"}', '{"n": "नमस्ते"}', spec).equivalent is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_scoring.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement `compare` in `src/tokendiff/scoring.py`**

If either side fails to parse as JSON, fall back to whole-output comparison: exact match, else the judge if one was supplied, else `equivalent=False`. For JSON, compare the union of both key sets so missing and extra fields both fail. `TEXT` fields go to the judge; with no judge, a `TEXT` field that is not byte-identical fails. Lists compare order-insensitively unless the field is in `spec.order_significant`. No normalization of case, whitespace or Unicode.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_scoring.py -v` — Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tokendiff/scoring.py tests/test_scoring.py
git commit -m "feat: differential scoring with regression-on-ambiguity"
```

- [ ] **Step 6: Write the failing test for the concrete judge**

```python
def test_judge_asks_only_for_equivalence_not_quality(fake_post):
    LlmJudge(model="m", api_key="k", post=fake_post).equivalent("a", "b")
    body = fake_post.last_body.lower()
    assert "equivalent" in body and "better" not in body and "quality" not in body

def test_judge_yes_means_equivalent(): ...
def test_judge_anything_other_than_yes_is_not_equivalent():   # Anti-goal 1
    assert LlmJudge(..., post=returns("maybe?")).equivalent("a", "b") is False
def test_judge_transport_error_is_not_equivalent(): ...
```

- [ ] **Step 7: Run test to verify it fails**

Run: `pytest tests/test_scoring.py -k judge -v` — Expected: FAIL.

- [ ] **Step 8: Implement `LlmJudge` in `src/tokendiff/scoring.py`**

`LlmJudge(model: str, api_key: str, base_url: str = OPENROUTER_BASE_URL, post: Callable = _urllib_post)` satisfying the `Judge` protocol. One chat-completion call over `urllib.request` — no new dependency. The prompt asks strictly whether the two outputs are **equivalent**, never which is better, and requires a bare `yes` or `no`. Any other reply, and any transport error, returns `False`.

- [ ] **Step 9: Run tests and commit**

Run: `pytest tests/test_scoring.py -v` — Expected: PASS.

```bash
git add src/tokendiff/scoring.py tests/test_scoring.py
git commit -m "feat: differential llm judge"
```

---

### Task 5: Corpus store and holdout split

**Files:**
- Create: `src/tokendiff/corpus.py`
- Test: `tests/test_corpus.py`

**Interfaces:**
- Consumes: `Record` from Task 1.
- Produces: `Corpus(db_path: Path)` with `add(records: Iterable[Record]) -> int`, `scorable() -> list[Record]` (excludes `errored`), `errored_count() -> int`, `split(holdout_fraction: float, seed: int) -> tuple[list[Record], list[Record]]`, `sample(n: int, seed: int) -> list[Record]`; `CorpusTooSmall(Exception)`.

- [ ] **Step 1: Write the failing test**

```python
def test_records_round_trip_through_sqlite(tmp_path): ...
def test_scorable_excludes_errored_records(): ...           # Review Focus 4
def test_split_is_deterministic_for_a_seed(): ...
def test_split_partitions_are_disjoint_and_complete(): ...

def test_split_refuses_a_corpus_too_small():                 # Review Focus 3
    with pytest.raises(CorpusTooSmall):
        Corpus(p).split(holdout_fraction=0.3, seed=1)        # 5 scorable records
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_corpus.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement `Corpus` in `src/tokendiff/corpus.py`**

One table, `inputs` stored as a JSON string. `split` shuffles `scorable()` with `random.Random(seed)`. Raise `CorpusTooSmall` when either partition would hold fewer than 30 records, naming the count found and the count needed.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_corpus.py -v` — Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tokendiff/corpus.py tests/test_corpus.py
git commit -m "feat: sqlite corpus with deterministic holdout split"
```

---

### Task 6: Prompt variants and candidate space

**Files:**
- Create: `src/tokendiff/prompts.py`, `src/tokendiff/candidates.py`
- Test: `tests/test_prompts.py`, `tests/test_candidates.py`

**Interfaces:**
- Consumes: `CallDefinition`, `Candidate` from Task 1.
- Produces: `variants(template: str, extra: dict[str, str] | None = None) -> list[tuple[str, str]]`; `build_candidates(call_def: CallDefinition, *, models: list[str], prompt_variants: list[tuple[str, str]], param_grid: dict[str, list[Any]]) -> list[Candidate]`; `NoModelsConfigured(Exception)`.

- [ ] **Step 1: Write the failing test**

```python
def test_variants_always_include_identity_first():
    assert variants("hello")[0] == ("identity", "hello")

def test_collapse_whitespace_variant_removes_blank_run(): ...
def test_drop_examples_variant_removes_example_paragraph(): ...
def test_client_supplied_variants_are_included(): ...

def test_build_candidates_is_the_cross_product(): ...   # 2 models x 2 variants x 2 temps == 8

def test_no_models_configured_raises():                  # Global Constraint
    with pytest.raises(NoModelsConfigured):
        build_candidates(call_def, models=[], prompt_variants=[("identity", "p")], param_grid={})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_prompts.py tests/test_candidates.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement both modules**

`variants` returns `identity` first, then `collapse_whitespace` (runs of blank lines and trailing spaces collapsed) and `drop_examples` (paragraphs whose first line starts with `Example`, case-insensitive, removed), then any `extra`. `build_candidates` raises `NoModelsConfigured` on an empty `models` list — it must never substitute a default. `candidate_id` is `f"{model}|{variant_id}|{param_hash}"`.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_prompts.py tests/test_candidates.py -v` — Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tokendiff/prompts.py src/tokendiff/candidates.py tests/test_prompts.py tests/test_candidates.py
git commit -m "feat: mechanical prompt variants and candidate space"
```

---

### Task 7: promptfoo runner

**Files:**
- Create: `src/tokendiff/runner.py`
- Test: `tests/test_runner.py`

**Interfaces:**
- Consumes: `Candidate`, `Record` from Task 1.
- Produces: `RawCall(record_id: str, output: str, cost_usd: float, latency_ms: float)`; `run_candidate(candidate: Candidate, records: list[Record], *, workdir: Path, runner: Callable[[list[str], Path], str] = _npx) -> list[RawCall]`; `PromptfooError(Exception)`.

`runner` is injected so tests never shell out.

- [ ] **Step 1: Write the failing test**

```python
def test_writes_config_with_candidate_model_and_prompt(tmp_path): ...
def test_parses_outputs_costs_and_latencies_from_result_json(): ...

def test_subprocess_failure_raises(tmp_path):                  # Review Focus 1
    with pytest.raises(PromptfooError):
        run_candidate(c, recs, workdir=tmp_path, runner=raises_called_process_error)

def test_malformed_result_json_raises(tmp_path):               # Review Focus 1
    with pytest.raises(PromptfooError):
        run_candidate(c, recs, workdir=tmp_path, runner=lambda *_: "{not json")

def test_result_missing_a_record_raises(tmp_path):             # Review Focus 1
    # 3 records in, 2 results back
    with pytest.raises(PromptfooError)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_runner.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement `run_candidate` in `src/tokendiff/runner.py`**

Write a `promptfooconfig.yaml` into `workdir` with the candidate's model as the single provider, its prompt as the single prompt, and one test per record carrying that record's inputs as vars. Invoke `npx promptfoo@latest eval --output results.json`. Parse per-result output, cost and latency. **Any failure — non-zero exit, unparseable JSON, or a result count that does not match the record count — raises `PromptfooError`.** A partial result set is never returned.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_runner.py -v` — Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tokendiff/runner.py tests/test_runner.py
git commit -m "feat: promptfoo runner that fails loudly"
```

---

### Task 8: Search — control, budget, floor, holdout

**Files:**
- Create: `src/tokendiff/search.py`
- Test: `tests/test_search.py`

**Interfaces:**
- Consumes: Tasks 1, 4, 5, 7.
- Produces: `SearchOutcome(control: CandidateResult, searched: list[CandidateResult], recommended: CandidateResult | None, holdout: CandidateResult | None, spend_usd: float, stopped_reason: str)`; `search(*, call_def: CallDefinition, corpus: Corpus, candidates: list[Candidate], spec: FieldSpec, floor: float, budget_usd: float, latency_ceiling_ms: float | None, seed: int, judge: Judge | None = None) -> SearchOutcome`.

- [ ] **Step 1: Write the failing test**

```python
def test_control_runs_the_unchanged_call_definition_first(): ...

def test_effective_floor_is_relative_to_control():
    # control accuracy 0.90, floor 0.98 -> candidate at 0.89 passes (0.89 >= 0.882)
    assert outcome.recommended is not None

def test_cheapest_passing_candidate_is_recommended(): ...
def test_candidate_over_latency_ceiling_is_excluded_even_if_cheapest(): ...

def test_search_stops_at_budget_ceiling():
    assert outcome.stopped_reason == "budget"

def test_recommended_is_rescored_on_holdout_and_that_is_reported(): ...

def test_candidate_passing_search_but_failing_holdout_is_not_recommended():   # Anti-goal 1
    assert outcome.recommended is None and outcome.holdout.accuracy < effective_floor

def test_no_passing_candidate_yields_none_not_the_least_bad(): ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_search.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement `search` in `src/tokendiff/search.py`**

For each candidate: `run_candidate` returns `RawCall`s, each is passed through `compare` against its record's baseline to give a `RecordScore`, and `CandidateResult.from_scores` aggregates them with summed cost and median latency. Split the corpus, run the control (the unchanged `call_def`) on the search partition, then candidates cheapest-first, accumulating spend and stopping when it would exceed `budget_usd` (`stopped_reason="budget"`, else `"exhausted"`). A candidate passes when `accuracy >= control.accuracy * floor` and, if a ceiling is set, `latency_p50_ms <= latency_ceiling_ms`. Re-score the cheapest passing candidate on the holdout partition; if it fails there, `recommended` is `None` and `holdout` still carries the result. Never fall back to the least-bad candidate.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_search.py -v` — Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/tokendiff/search.py tests/test_search.py
git commit -m "feat: search with control run, relative floor and holdout"
```

---

### Task 9: Report and CLI

**Files:**
- Create: `src/tokendiff/report.py`, `src/tokendiff/cli.py`, `pyproject.toml`, `README.md`
- Test: `tests/test_report.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: Tasks 1–8.
- Produces: `render(outcome: SearchOutcome, *, monthly_calls: int | None, out: Path) -> Path`; console entry point `tokendiff`.

- [ ] **Step 1: Write the failing test**

```python
def test_report_is_one_self_contained_file_with_no_external_refs():
    html = render(outcome, monthly_calls=None, out=p).read_text()
    assert "<script src=" not in html and "<link rel=\"stylesheet\"" not in html

def test_report_states_control_accuracy_and_effective_floor(): ...
def test_report_labels_projection_as_an_estimate_when_extrapolated():
    assert "estimate" in render(outcome, monthly_calls=None, out=p).read_text().lower()

def test_report_uses_supplied_monthly_volume_when_given(): ...
def test_report_shows_sample_diffs_for_each_regressing_candidate(): ...
def test_report_says_no_candidate_qualified_when_recommended_is_none(): ...

def test_cli_run_writes_a_report(tmp_path): ...
def test_cli_reports_ambiguous_schema_with_the_column_list(capsys): ...   # exit code 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_report.py tests/test_cli.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement `render` and the CLI**

`render` emits one HTML file with inline CSS and no external references: control accuracy and effective floor, the candidate table (accuracy, cost, latency, pass/fail), the recommendation or an explicit "no candidate qualified", the monthly projection labelled `estimate` with its assumption stated whenever `monthly_calls` is `None`, the errored-record count, and sample diffs per regressing candidate. `cli.py` uses `argparse` with one `run` subcommand taking `--traffic`, `--call-def`, `--config`, `--out`; it catches `AmbiguousSchema` and prints the column list with the mapping-file remedy, exiting 2.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest -v` — Expected: PASS, whole suite.

- [ ] **Step 5: Commit**

```bash
git add src/tokendiff/report.py src/tokendiff/cli.py pyproject.toml README.md tests/
git commit -m "feat: html report and cli"
```

---

### Task 10: End-to-end run against `email-ai`

**Files:**
- Create: `scripts/capture_email_ai.py`, `docs/first-run.md`
- Test: `tests/test_end_to_end.py`

**Interfaces:**
- Consumes: the whole CLI.
- Produces: a committed fixture corpus and a written first-run result.

The spec names `email-ai`'s `src/ai/extraction_helper.py` as the first subject. Until a real run happens, every earlier task is only tested against data we invented.

- [ ] **Step 1: Write the failing end-to-end test**

```python
def test_full_pipeline_on_captured_fixture(tmp_path):
    # fixtures/email_ai_sample.jsonl, 100 records, stubbed runner
    out = run_cli(["run", "--traffic", FIXTURE, "--call-def", CALLDEF,
                   "--config", CONFIG, "--out", str(tmp_path / "r.html")])
    assert out.exit_code == 0 and (tmp_path / "r.html").exists()

def test_control_scores_near_perfect_on_a_temperature_zero_pipeline():
    # email-ai sets LLM_TEMPERATURE = 0.0, so self-noise should be ~0
    assert outcome.control.accuracy >= 0.99
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_end_to_end.py -v` — Expected: FAIL, no fixture.

- [ ] **Step 3: Capture a real corpus**

`scripts/capture_email_ai.py` wraps `extraction_helper`'s call site, runs the pipeline over sample documents via email-ai's existing `make demo-keyless` path, and writes `{inputs, baseline_output}` JSONL. Commit a redacted 100-record sample as the fixture.

- [ ] **Step 4: Run it for real, once**

Run the CLI against the captured corpus with real keys and a small `--budget`. Record in `docs/first-run.md`: the control accuracy, what the candidate table showed, and **every place ingest or scoring needed a human to intervene** — that list is the v1.5 backlog.

- [ ] **Step 5: Run tests and commit**

Run: `pytest -v` — Expected: PASS, whole suite.

```bash
git add scripts/capture_email_ai.py tests/test_end_to_end.py tests/fixtures/ docs/first-run.md
git commit -m "test: end-to-end run against email-ai"
```

---

## Deferred to v1.5 (not in this plan)

MCP server over the CLI; capture SDK (approach B); agent providers; the community eval-pack library; hosted runs, scheduling and the audit-grade report.
