# promptcut

Prove an LLM pipeline change did not cost accuracy, and show what it saves.

promptcut replays your own logged traffic against cheaper configurations, scores each
replay **against what your pipeline already shipped**, and writes one self-contained HTML
file you can hand to whoever signs the invoice.

It needs no ground-truth labels, because it never asks whether an output is *correct* — only
whether it is *equivalent* to the one you already produced. It runs entirely on your machine:
your traffic goes to the model vendors you configure, under your own keys, and nowhere else.

## Install

```bash
uv sync
```

`promptfoo` is invoked through `npx` at run time, so Node must be on your PATH.

## What a run needs

Three files.

**1. Traffic** — `.jsonl`, `.csv` or `.json`: logged records of **one call site**, each with
the inputs the prompt was filled from and the output the pipeline produced. A three-call
chain is three separate runs.

```json
{"id": "r001", "subject": "Invoice 4471", "output": "{\"total\": 240.5}", "errored": false}
```

**2. The call definition** — the prompt, model and parameters in use today.

```yaml
prompt: "Extract the total from: {{subject}}"
model: "openrouter:openai/gpt-4o"
params: { temperature: 0.0 }
```

**3. The run configuration.**

```yaml
models: ["openrouter:openai/gpt-4o-mini"]   # required; never defaulted
floor: 0.98             # share of the control's accuracy a candidate must hold
budget_usd: 5.0         # spend ceiling for the search loop only (see note below)
seed: 7                 # fixes the search/holdout split
latency_ceiling_ms: 2000        # optional; a slower candidate is excluded outright
monthly_calls: 120000           # optional; without it, no monthly figure is given
param_grid: { temperature: [0.0] }          # optional
prompt_variants: { my_rewrite: "..." }      # optional, your own prompt variants
mapping:                # which columns are which; never inferred
  inputs: ["subject"]
  baseline_output: "output"
  record_id: "id"       # optional
  error_field: "errored"  # optional
field_rules:            # optional; inferred from your data when absent
  total: numeric
  line_items: exact
tolerances: { total: 0.01 }       # finite and non-negative; honoured with or without field_rules
order_significant: ["line_items"] # honoured with or without field_rules
judge:                  # optional; only free-text fields need one
  model: "openrouter:openai/gpt-4o-mini"
  api_key_env: "OPENROUTER_API_KEY"
```

`budget_usd` caps the **search loop** only. Three runs sit outside it and are
never skipped to save money: the control on the search partition, the control
on the holdout partition, and the winner's holdout re-score. Refusing to
measure the floor, or to verify the winner, would defeat the mechanism the
budget exists to protect — so a run can exceed `budget_usd` by those three.
Every report states the total actually spent.

## Run

```bash
uv run promptcut run \
  --traffic traffic.jsonl \
  --call-def call.yaml \
  --config config.yaml \
  --out report.html
```

Exit codes: `0` a report was written, `2` the traffic needs an explicit column mapping (the
columns and the remedy are printed), `1` any other failure. **Nothing is written on a
non-zero exit** — there is no such thing as a partial report.

## Reading the report

- **Control accuracy and the effective floor, together.** The control is your own unchanged
  configuration replayed against its own logs. It rarely scores 100%, and that gap is your
  pipeline's sampling noise, not a regression. The floor every candidate had to clear is
  `control accuracy × floor`, so an accuracy figure means nothing without it.
- **Costs are per call, never totals.** The control runs on the search partition and the
  recommendation on a held-out partition, and those hold different numbers of records.
- **No monthly figure without a real monthly volume.** The per-call rates and the percentage
  saving are measured and need no assumption. A monthly number would need to assume your
  exported sample is a month of traffic, which it almost never is, so promptcut does not
  guess one: set `monthly_calls`, or apply the percentage to an actual bill.
- **The recommendation is a holdout score.** The cheapest candidate that passes the search is
  re-scored on records the search never saw; that number is the one reported. If it fails
  there, the report says *no candidate qualified* rather than offering the least-bad one.
- **Read the ignored-fields list.** A field ruled `ignore` is never compared, and an extracted
  appointment time looks exactly like a regenerated timestamp.
- **Read the undeclared-fields list.** A field your spec does not declare falls back to a
  judge's opinion; a mistyped key looks exactly like that.
- **You adjudicate the diffs.** Only you know which differences matter.

The report contains field *names* and record ids — never what the fields contained — so none
of your model's output text appears in it. A mapped `record_id` is a column from your own log,
so you can look each pair up there.

## Status

v1: offline replay of one call site. Not a gateway, not a proxy, never in your request path.
