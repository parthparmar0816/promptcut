# First run: promptcut against email-ai's extraction call

The first time promptcut met a pipeline nobody wrote for its benefit. The subject is
`email-ai`'s `extract_record_helper`: its real prompt builder (called with three invented
stand-in categories, see intervention 12), real `RecordDraft` schema, real
`with_structured_output`, driven over 150 generated documents (40% in Hindi or Gujarati: 31
Devanagari and 29 Gujarati). Everything ran on local Ollama models. **No hosted provider, key
or money was involved.**

- Baseline pipeline: `llama3.2:latest`, temperature 0 (email-ai's own `LLM_TEMPERATURE`).
- Candidate: `qwen3:1.7b`, thinking disabled (see intervention 7).
- Corpus: `tests/fixtures/email_ai_extraction_traffic.jsonl` (see `tests/fixtures/README.md`).
- Command: `promptcut run` with the three committed `email_ai_extraction_*` fixtures.
- Evidence kept: `docs/first-run-report.html` (the report that run wrote, unedited) and
  `docs/first-run-console.txt` (the command's wall clock). Nothing else from the run was kept;
  where a figure below has no file behind it, it says so. The command line in the console
  file shows its argument values blank (`--traffic  --call-def  --config` with nothing after
  them) because of how the shell recorded it; the run did take arguments.

## Results

**Control: 100.0% over 75 records** (report: "Control accuracy 100.0% over 75 records").
The unchanged `llama3.2` pipeline, replayed through promptfoo against its own logged outputs,
reproduced all 75 search records, so the floor was 100% x 0.98. Read that narrowly. It says
the replay and scoring were repeatable across 75 calls on one machine: I saw no variation, and
that is all I saw. It is **not** evidence that the control mechanism works on an arbitrary
client's logs, for two reasons:

- The corpus was logged in a shape chosen to match the replay. The capture serialises with
  `exclude_unset=True` specifically so the logged output looks like what a replay returns, and
  that choice was made after an earlier capture, with pydantic's defaults included, scored a
  0.00 control (intervention 3).
- The baseline is thin. Of the 150 records, 46 have `fields: []`, and 54 carry the generic
  title `"Extracted Facts"`. `category_name` includes `"None"`, `"new"` and `"Unknown"`, and
  electricity bills are mostly filed as `"Invoice"`. The key sets are uneven: by number of
  keys, 78 records carry 6, 49 carry 7 and 23 carry 8 (four distinct key sets in all). A third
  of the records have an empty `fields`, so they say little about how well a pipeline's
  list-valued output reproduces.

History, not a third reason: the 100% only held after intervention 3; before it, the control
scored 0.00 and promptcut refused to continue. I have not shown Ollama is deterministic at
temperature 0 in general, only that it reproduced itself here, so this says nothing yet about
how noisy a hosted model's control will be.

**Candidates: one, and it failed, which the inferred spec made close to certain.** `qwen3:1.7b`
matched 0 of 75 records (0.0%), so nothing qualified, no holdout re-score ran and the report
recommends no change. This is not a verdict on the model. The report's own rule table shows
what inference produced: `summary` is `text`, `confidence` is `numeric` with tolerance 0.01,
and `fields` is `exact`. `summary` is ruled text with no judge configured (intervention 4), but it is not
hard prose in this baseline: it is highly repetitive, 38 distinct values across 150 records,
the commonest being a category description (46 copies), then "Extracted facts from the receipt
document" (28) and "Extracted facts from the document" (22). A candidate emitting the same
boilerplate could match it. The near-certainty rests on `fields`, a list of free-named
key/value pairs compared exactly, so any candidate that names a key differently fails the
record (intervention 5), and on `confidence`, numeric to within 0.01. All five shown differences included
`confidence`, `fields` and `summary`; `title` appeared in two and `category_description` in
two. The report names which fields differed, not a per-field pass rate, so I could not
separate how much of the zero is the model and how much is the scoring, and a different
inferred spec would probably have scored it differently.

**Cost: every figure is $0.000000, because the models are local.** This run demonstrates
that the pipeline works end to end. It cannot demonstrate a saving. A paid run against a
hosted baseline and hosted candidates is still outstanding, and needs the project owner's
decision on providers and a budget.

Wall clock for the run that finished: 17 min 37 s for 75 control calls and 75 candidate calls
(`docs/first-run-console.txt`: `17:37.55 total`, exit 0). The report gives median latencies of
24,181 ms for the control and 27,854 ms for the candidate. Those two look inconsistent: 150
calls at about 25 s each is roughly an hour. They are not, because promptfoo runs four requests
at once by default; 75 x (24.2 s + 27.9 s) / 4 is about 16 minutes, close to the 17.6 minutes
measured (medians, not means, so only approximately). The per-call figures quoted below
(66-125 s) and the 55-minute lost run (intervention 8) have **no** retained evidence and rest
on my run log alone. The search partition was 75 records and the holdout 75, i.e. a 0.5
holdout fraction, not the 0.3 assumed when sizing the fixture.

## Every place a human had to intervene

This is the v1.5 backlog. It is not tidied.

1. **Where email-ai's code is importable from.** Its imports are `from src.ai...`, so the
   checkout root, not its `src` directory, is what goes on the path.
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

   **Fixed in `cfc6e3c`:** the refusal now lists the fields that failed most often and no
   longer guesses a cause. Reconstructed and run afterwards against the pre-`exclude_unset`
   capture that actually produced the 0.00 control (committed as
   `tests/fixtures/email_ai_extraction_traffic_with_defaults.jsonl`; a test in
   `tests/test_end_to_end.py` reproduces this sentence from it), on that corpus it reads: *The fields that
   failed most often were counterparty (75 of 75 records), doc_date (75 of 75 records), items
   (54 of 75 records), category_description (52 of 75 records).* `counterparty` and `doc_date`
   are pydantic defaults the logged output carried and the raw replay never emits: the actual
   cause, which the old message did not name. The "key absent" versus "key null" treatment is
   still open.
4. **Free-text rules with no way to judge locally.** The inferred spec marked `summary` and
   `category_description` as text, which needs a judge. The judge is hard-wired to an
   OpenRouter-style endpoint (`LlmJudge` takes a `base_url`, but the config offers no way to
   set it), so a local Ollama judge is not configurable. This run passed only because
   byte-identical text needs no judge; it will not for any candidate whose summaries differ.
   That is what happened to the candidate: its 0.0% is largely this (see Results).
5. **The inferred spec was not wrong, but not right either.** `title` came out `exact`,
   though it is a short free-text label; `fields` and `items` came out `exact` although they
   are lists of objects whose keys the model invents. Nothing refused, so nothing prompted
   a human to look. I did not override any of it, to see what inference alone produces. What
   it produced for `summary` (text, no judge) and `fields` (exact) made the candidate's result
   close to guaranteed.
6. **Two of three prompt variants were dropped as no-ops.** `collapse_whitespace` and
   `drop_examples` changed nothing, because this prompt has no blank-line runs and no
   paragraph opening with "Example". The report says so, but it means the run tried exactly
   one candidate, and there are no prompt-trimming savings to find on this prompt with the
   mechanical variants.
7. **`qwen3:1.7b`, which the config names explicitly, is a thinking model, and promptfoo prepends the thinking to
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
    **Fixed in `cf2f65f`:** the runner pins promptfoo to 0.127.0.
11. **Report wording on zero.** "Control accuracy 100.0% over 75 records ... the gap between
    its accuracy and 100% is this pipeline's own sampling noise" reads oddly when the gap is
    zero, and "Total spend $0.00" is accurate but gives no hint that cost was not measured
    because the provider reported none.

12. **The call definition was hand-assembled, with a fabricated taxonomy.**
    `scripts/capture_email_ai.py` calls email-ai's prompt builder with a literal `{{text}}`
    placeholder and **three invented stand-in `Category` objects** (Invoice, Receipt, Utility
    bill), builds the schema into `params.format`, and hardcodes `llama3.2:latest`. The
    replayed prompt therefore carries a made-up taxonomy, not production's. Intervention 1
    covers only whether `Category` could be imported; this is separate, and it qualifies how
    "real" the run was: the prompt is email-ai's template with my categories in it.
13. **The mapping had to be supplied by hand.** `ingest.normalize` raises `AmbiguousSchema`
    and exits 2 without one. That refusal is by design and correct: promptcut will not guess
    which column is the input and which the baseline output. But a human still had to write
    the mapping, and this list is meant to hold every such place. It was accepted first time.
14. **Two departures from the task brief's own steps.** `make demo-keyless` was not used, and
    the plan's "Commit a redacted 100-record sample as the fixture" became 150 synthetic
    generated documents. (The use of Ollama instead of real keys was already covered above.)

Things that did *not* need intervention, worth recording: Devanagari and Gujarati text passed
through YAML, promptfoo and Ollama intact; the runner accepted Ollama's cost figures (zero)
without complaint; the report rendered with no Indic text leaking into it.

## Outstanding

- A paid run against hosted models, to see an actual saving and a hosted control's noise.
  Not started; not mine to decide.
- The intervention list above, as v1.5 work.
