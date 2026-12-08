# First run: promptcut against email-ai's extraction call

The first time promptcut met a pipeline nobody wrote for its benefit. The subject is
`email-ai`'s `extract_record_helper`: real prompt, real `RecordDraft` schema, real
`with_structured_output`, driven over 150 generated documents (about one in three in Hindi or
Gujarati). Everything ran on local Ollama models. **No hosted provider, key or money was
involved.**

- Baseline pipeline: `llama3.2:latest`, temperature 0 (email-ai's own `LLM_TEMPERATURE`).
- Candidate: `qwen3:1.7b`, thinking disabled (see intervention 7).
- Corpus: `tests/fixtures/email_ai_extraction_traffic.jsonl` (see `tests/fixtures/README.md`).
- Command: `promptcut run` with the three committed `email_ai_extraction_*` fixtures.

## Results

**Control: 100.0% over 75 records.** The unchanged `llama3.2` pipeline, replayed through
promptfoo against its own logged outputs, reproduced all 75 search records, so the floor was
100% x 0.98. This is the first real evidence that the control mechanism works: a quiet
pipeline produced a quiet control. Two caveats. It only held after intervention 3; before it,
the control scored 0.00 and promptcut refused to continue. And Ollama is deterministic at
temperature 0 on one machine, so this says nothing yet about how noisy a hosted model's
control will be.

**Candidates: one, and it failed.** `qwen3:1.7b` matched 0 of 75 records (0.0%), so nothing
qualified, no holdout re-score ran and the report recommends no change. All five of the
shown differences included `fields` and `confidence`; `summary` appeared in all five and `title` in three.
I cannot say how much of the zero is the model and how much is the scoring: `fields` is a
list of free-named key/value pairs compared exactly, so any candidate that names a key
differently fails the record. The report names which fields differed, not a per-field pass
rate, so I could not separate the two.

**Cost: every figure is $0.000000, because the models are local.** This run demonstrates
that the pipeline works end to end. It cannot demonstrate a saving. A paid run against a
hosted baseline and hosted candidates is still outstanding, and needs the project owner's
decision on providers and a budget.

Wall clock for the run that finished: 17 min 37 s for 75 control calls and 75 candidate calls
(about 24 s median per call). The search partition was 75 records and the holdout 75, i.e. a
0.5 holdout fraction, not the 0.3 assumed when sizing the fixture.

## Every place a human had to intervene

This is the v1.5 backlog. It is not tidied.

1. **Where email-ai's code is importable from.** The brief said to add its `src` to
   `sys.path`; its imports are `from src.ai...`, so the checkout root is what goes on the path.
   `Category` is a Beanie document and cannot be constructed without a database, so the
   script passes duck-typed stand-ins. email-ai's venv has no `langchain-ollama` (only its
   `local` extra lists it), so I installed it into a scratch directory and put that on
   `PYTHONPATH`. The cross-repo coupling is real and documented in the script's docstring.
2. **promptfoo crashed on the schema.** Putting the `RecordDraft` JSON schema in the call
   definition's `params.format` (so the replay constrains the model the way
   `with_structured_output` does) made promptfoo die with `MissingPointerError: Missing $ref
   pointer "#/$defs/KeyValue"`. Pydantic emits `$defs`; promptfoo dereferences refs under a
   provider's config and cannot find them. The capture script now inlines every `$ref`.
   promptcut passed the raw Node stack trace through as the error.
3. **The control scored 0.00, for a reason promptcut's message did not name.** The logged
   output was `RecordDraft.model_dump_json()`, which fills in defaults (`doc_date: null`,
   `items: []`); the replay returns the model's raw JSON, which omits them. Scoring compares
   the union of keys, so every record "differed" on `counterparty`, `doc_date`, `items` or
   `category_description`. promptcut refused, saying the pipeline was "highly
   nondeterministic" or that "free text scored with no judge" was the cause. Neither was true.
   I found it by running the control by hand on six records and printing `failed_fields`.
   The fix was in my capture, not promptcut: dump with `exclude_unset=True`. It cost a full
   12-minute recapture and a 4-minute run. Two backlog items: the refusal should list the
   fields that failed most often, and a "key absent" versus "key null or default" difference
   probably deserves its own treatment.
4. **Free-text rules with no way to judge locally.** The inferred spec marked `summary` and
   `category_description` as text, which needs a judge. The judge is hard-wired to an
   OpenRouter-style endpoint (`LlmJudge` takes a `base_url`, but the config offers no way to
   set it), so a local Ollama judge is not configurable. This run passed only because
   byte-identical text needs no judge; it will not for any candidate whose summaries differ.
5. **The inferred spec was not wrong, but not right either.** `title` came out `exact`,
   though it is a short free-text label; `fields` and `items` came out `exact` although they
   are lists of objects whose keys the model invents. Nothing refused, so nothing prompted
   a human to look. I did not override any of it, to see what inference alone produces.
6. **Two of three prompt variants were dropped as no-ops.** `collapse_whitespace` and
   `drop_examples` changed nothing, because this prompt has no blank-line runs and no
   paragraph opening with "Example". The report says so, but it means the run tried exactly
   one candidate, and there are no prompt-trimming savings to find on this prompt with the
   mechanical variants.
7. **The default `qwen3:1.7b` is a thinking model, and promptfoo prepends the thinking to
   the output.** The replayed output began `Thinking: Okay, let's tackle...`, which is not
   JSON, so every record would fail as a broken structural contract regardless of quality,
   and each call took 66-125 s. I set `param_grid: {think: [false]}`. The first attempt at
   this was not caught until it had run for 55 minutes (see 8).
8. **A 55-minute run was lost with an unhelpful message.** With thinking on, the second
   attempt ended `promptfoo exited 100: telemetry.shutdown() timed out during shutdown`.
   Exit code 100 is promptfoo's "some test failed" code, and I believe the cause was calls
   exceeding promptfoo's default request timeout while queued behind four concurrent
   requests on one local model, but I did not confirm it: the temporary corpus directory is
   deleted on failure, so the results were gone. The run discards all completed work when
   one candidate fails, there is no checkpoint, and the message names telemetry, not the
   failing records.
9. **No progress output for 17 to 55 minutes.** `_npx` captures promptfoo's output and
   nothing is printed meanwhile. I could not tell a slow local model from a hang, and went
   looking at temp directories.
10. **`npx promptfoo@latest` is unpinned.** The run used the cached 0.127.0. A different
    version on a client's machine could change output shape (as in 7) with no change on our side.
11. **Report wording on zero.** "Control accuracy 100.0% over 75 records ... the gap between
    its accuracy and 100% is this pipeline's own sampling noise" reads oddly when the gap is
    zero, and "Total spend $0.00" is accurate but gives no hint that cost was not measured
    because the provider reported none.

Things that did *not* need intervention, worth recording: ingest accepted the JSONL with an
explicit mapping first time; Devanagari and Gujarati text passed through YAML, promptfoo and
Ollama intact; the runner accepted Ollama's cost figures (zero) without complaint; the report rendered
with no Indic text leaking into it.

## Outstanding

- A paid run against hosted models, to see an actual saving and a hosted control's noise.
  Not started; not mine to decide.
- The intervention list above, as v1.5 work.
