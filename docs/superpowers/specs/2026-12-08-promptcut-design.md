# Design: promptcut

**Date:** 2026-12-08
**Status:** draft, awaiting approval
**Working name:** `promptcut` — placeholder, not decided.

---

## Intent

A services firm is repeatedly asked by its clients for two things:

1. *"Cut the cost of this working LLM pipeline without losing accuracy."*
2. *"Help me change these prompts without breaking anything."*

These look like two requests. They are one: **prove that a change to a working
LLM pipeline did not degrade it.** Nobody avoids downgrading a model or
rewriting a prompt because it is technically hard. They avoid it because they
cannot prove afterwards that quality held.

The market is full of tools that make this *possible* — routers, gateways,
eval frameworks, observability platforms. Every independent review of them
repeats the same caveat: *savings claims are self-reported; re-measure on your
own workload.* Nobody sells the measurement. A tool vendor structurally cannot,
because it has never seen the customer's traffic.

That gap is the product: not a capability, but **evidence about a specific
customer's pipeline**.

### Why this, why now

- The buyer already has the budget. LLM spend is an existing line item, so this
  is a cost-reduction sale, not a new-spend sale.
- It is horizontal across domains (education, fintech, healthcare, code) while
  remaining a single product with a single buyer — which is what the earlier
  "platform for every domain" idea failed to be.
- Outcome pricing is available here and almost nowhere else: a percentage of
  verified savings.

---

## Goals

1. Given a client's real production traffic and their current pipeline,
   return a **cheaper configuration plus evidence that accuracy held**.
2. Work with **no ground-truth labels**. Clients do not have them.
3. Produce evidence legible to **whoever approves the spend**, not only to the
   engineer running it.
4. **The open-source core runs entirely on the client's machine.** Their data
   never moves. This promise is unconditional and scoped to that core; see
   *Tiers and the data promise*.
5. Ship an **open-source core** that works with the user's own API keys.

## Non-goals (v1)

- Not a gateway or proxy. Never in the request path.
- Not an observability or tracing platform.
- Not an absolute accuracy grader. See *The scoring decision*.
- No hosted service. (A v1 non-goal, not a permanent one: the paid tier is a
  hosted service, and *Tiers and the data promise* says what that costs.)
- No community eval-pack library.
- No agent providers (Claude Code, Codex).
- Not a chat interface over the product.

## Anti-goals

Things that would make this a failure even if it technically worked:

1. **A false pass.** Reporting that accuracy held when it did not is worse than
   having no product — it ships a client's regression to production under our
   name. Every ambiguous scoring call must resolve toward "regression".
2. **Becoming another dashboard.** The output is a decision, not a monitoring
   surface.
3. **Requiring production access.** The moment this needs to sit in a request
   path or hold a client's live credentials, it stops being sellable to the
   regulated clients who have the budget.

---

## Constraints

- **No ground truth.** Scoring must be relative, not absolute.
- **Client data is sensitive.** The open-source CLI runs on the client's
  machine and sends nothing to us, ever. A hosted tier cannot make that promise
  and must not be described as though it does — see *Tiers and the data
  promise*. Either way the tool sends the client's inputs to candidate model
  vendors under *the client's own API keys*, which is unavoidable: replay is the
  method. See *Data flow* below.
- **Foreign pipelines.** We are measuring code we did not write, in languages
  and frameworks we do not control. We see one call site's inputs, outputs,
  prompt and parameters — not the surrounding orchestration.
- **Built on promptfoo**, invoked as an **external subprocess** via `npx` — not
  linked, vendored or imported. Subprocess invocation creates no derivative work,
  so promptfoo's licence (MIT, confirmed from the registry) does **not** govern
  ours. The licence is a free choice; see *Licence* below.
  *(Corrected: an earlier draft of this document said our licence must match
  promptfoo's. That was wrong, and it would have made a real decision look like a
  formality.)*
- **Small team.** Scope must survive one or two people building part-time.

---

## Approaches considered

### A. Offline replay — **chosen**

Client exports request/response logs. We replay candidate configurations
against them locally and emit a report. Nothing touches production.

- **For:** demoable without a security review, which is the gating factor at
  every regulated client. Shortest path to something sellable. B is a strict
  superset, so nothing built here is wasted if we grow into it.
- **Against:** requires the client to export data. One-shot rather than
  continuous — no drift detection.

### B. Capture SDK

A library the client wraps their LLM calls with; it collects the baseline
automatically, then replays offline.

- **For:** continuous, catches drift, stickier.
- **Against:** requires a code change in their application and per-language
  SDKs. Baseline collection is the only part A lacks, so this is an upgrade
  path rather than an alternative.

### C. Proxy / gateway

Client swaps `base_url`; we see live traffic and can route automatically.

- **For:** stickiest, most recurring revenue.
- **Against:** puts us in the critical path, with the latency and outage
  liability that implies. Triggers a security review at exactly the clients
  worth having. Competes head-on with Portkey, LiteLLM and Helicone, all funded
  and already there. Rejected.

**Decision: A**, with B as the planned v1.5 upgrade and C explicitly abandoned.

---

## The engine: wrap promptfoo, do not rebuild

promptfoo already provides, free and open source:

- multi-provider side-by-side evaluation (`openai:`, `anthropic:`, `ollama:`, …)
- per-response **cost and latency assertions**
- `factuality` assertions scoring output against a reference answer
- test cases loadable from CSV/JSON
- an `echo` provider for replaying logged production outputs
- `promptfoo generate dataset` for persona-based synthetic test cases (beta)

Writing our own evaluation engine would be weeks of work to arrive in third
place behind a free incumbent. We wrap it.

**What promptfoo does not do — this is the product:**

| Gap | What we build |
|---|---|
| No traffic ingest | Logs / CSV / messy dump → normalized golden set |
| Cost *thresholds*, not *deltas* | Spend comparison and monthly projection |
| Evaluates configs you hand it | **Searches** the candidate space for the cheapest config above an accuracy floor |
| Developer-facing UI | A report for whoever signs the invoice |

---

## The scoring decision

This is the most important design choice in the document.

The original request was for a judge that rates, from its own knowledge,
whether a pipeline's output is right or wrong. **We are not building that**, for
two reasons. A judge that reliably determines correctness on arbitrary client
data without ground truth would be worth more than this entire product — if a
sub-component is harder than the product, the design is wrong. And a wrong
verdict from it realises Anti-goal 1 directly.

**Instead, scoring is differential.** The question is never *"is this output
correct?"* It is *"is this output equivalent to what the client already ships?"*

The baseline is taken as given and never graded. We make no claim that the
client's current pipeline is right — only that our change did not move it. This
is more reliable (comparing two outputs is easier than grading one), more
honest in a sales conversation, and keeps us clear of a correctness claim we
cannot stand behind.

Mechanically:

- **Structured output** (JSON — most extraction pipelines): field-level exact
  match against the baseline. No LLM judge involved. This covers the bulk of
  the value.
- **Free text:** a differential LLM judge asked only *equivalent / not
  equivalent*, never *good / bad*.
- **Mixed:** structured fields matched exactly; free-text fields judged.

Per Anti-goal 1, an unparseable or ambiguous comparison counts as a
**regression**, not a pass.

---

## Replay and scoring mechanics

Settled during design review. These are the author's calls unless marked.

### What the client supplies

Logs alone are not replayable. A run needs **two artifacts**:

1. **Traffic** — logged records of one call site: inputs and the output the
   pipeline produced.
2. **The call definition** — prompt template, model id, and parameters.

The second is the client's IP and they are often reluctant to share it. The
mitigating argument is real and should lead the conversation: with the
open-source CLI it never leaves their machine, and the tool sends nothing to us.

### Data flow

| Destination | Allowed |
|---|---|
| Us | **Never** from the open-source CLI: no telemetry, no uploads. A hosted tier is a different answer — see *Tiers and the data promise* |
| Candidate model vendors | Yes, under the client's own keys |
| The judge model | Yes, same rule |
| Local models (ollama et al.) | Yes |

The **candidate vendor list is per-client configuration, not a shipped
default.** A client with a DPA covering only two vendors gets a candidate set
of two. Shipping a default list that quietly sends a regulated client's data to
a vendor they have not approved is a breach we would be causing.

### Scope of a run: one call site

A "pipeline" in v1 means **one call site**. A three-call chain is three
separate runs with three baselines.

This is not a limitation grudgingly accepted — it is the right unit. Different
call sites want different models, and the cheapest chain is found per call, not
globally. Replaying a whole chain would require executing the client's
orchestration, which we do not have and which is what approach B exists to
solve. Note this is unrelated to the deferred *agent* providers: ordinary
chained or function-calling pipelines are in this bucket, not that one.

### The control run, and why the floor is relative

If the logged outputs were produced at temperature > 0, re-running **the
client's current, unchanged configuration** against its own logs will not score
100% equivalence. That self-noise is not a regression; it is sampling variance.

So every run includes a **control**: the baseline config replayed against its
own logs. It costs one candidate's worth of spend and it is not optional —
without it we cannot separate a real regression from noise, and a floor like
0.97 may be unreachable even by the untouched pipeline.

**The accuracy floor is therefore expressed relative to the control**, never as
an absolute. The report states both.

### Holdout: the defence against a false pass

Searching thirty candidates against one record set and reporting the best
scorer is a winner's curse. The top result is partly lucky, and that luck is
indistinguishable from quality — which produces Anti-goal 1 by construction,
not by accident.

Records are therefore **split**. The search runs on one partition; the
recommended configuration is then re-scored on a held-out partition it has
never seen, and **the holdout score is the one reported**. If a candidate wins
the search and fails the holdout, it is reported as a failure.

This roughly doubles the records needed and raises run cost. That is the price
of the anti-goal, and the anti-goal is the product.

### Amendment, 2026-12-09: the holdout's floor is paired

The spec above says the floor is relative to the control but does not say
which records that control ran on. Shipping it with the search partition's
floor applied to the holdout was a mistake: the two percentages the
recommendation turns on then come from different record sets, so the search
partition's own sampling noise decides the one verdict that reaches the
client, in either direction.

**The control is therefore replayed on the holdout partition as well**, and a
recommendation must clear `control_holdout.accuracy * floor`. Both sides of
that comparison are scored on the same records, and the report states the
record-by-record disagreement — how many records each configuration
reproduced and the other did not — rather than two percentages drawn from
different samples.

Cost: one extra control run, and only when a candidate passed the search and
earned a re-score. A run where nothing qualifies costs exactly what it did
before. Simulation over the plausible range of holdout sizes put this ahead of
the unpaired rule on both error directions at once — it lets fewer regressions
through *and* rejects fewer genuinely equal candidates — which is why it was
taken rather than the stricter interval gate that was also considered and
rejected for refusing roughly 85% of candidates that were in fact as good as
the control.

The minimum-control-accuracy guard applies to this control too. A floor
derived from a control that cannot reproduce its own logged outputs passes
anything, and that is as true on the holdout as on the search partition.

### Field specification for structured output

Naive exact match on production JSON reports a regression on nearly every
record — floats, timestamps, generated ids, key order and list order all differ
harmlessly. Combined with "ambiguous counts as regression," a literal
implementation reads as broken.

Each field therefore carries a comparison rule:

| Rule | For |
|---|---|
| `exact` | enums, codes, categorical fields |
| `numeric(tolerance)` | amounts, scores, confidences |
| `text` | free prose — goes to the differential judge |
| `ignore` | ids, timestamps, anything regenerated per call |

Key order and list order are normalized before comparison unless a field is
declared order-significant.

The tool **infers** this spec from the data, then **shows it for confirmation
during onboarding**. This is the one place the conversational interface earns
its keep: *"I see 12 fields. I'm treating `invoice_total` as numeric ±0.01 and
`notes` as free text. Right?"*

### Prompt variants in v1

Variants come from two places, neither of which is an LLM rewriting the
client's prompt:

1. **Mechanical transforms** — drop few-shot examples, strip boilerplate and
   redundant instruction blocks, collapse whitespace. Safe, reversible,
   inspectable, and prompt length is where much of the saving actually lives.
2. **Client-supplied variants** — they often already have the rewrite they were
   afraid to ship. That is the second half of the original brief.

LLM-generated prompt rewriting is deferred: it is a generation component with
its own correctness risk, and it pushes client IP through a third model.

### Volume, storage and run budget

Records live in SQLite and are **sampled before promptfoo ever sees them** —
promptfoo is an evaluation tool, not a bulk data pipeline. A run takes a
declared spend ceiling; the search's termination rule treats that ceiling, not
candidate exhaustion, as its stopping condition.

### Projected monthly saving

Per-call cost comes from promptfoo. The monthly figure is **extrapolated from
the sample and labelled as an estimate**, stating its assumption: that the
sample's mix is representative of the month. Where the client supplies real
monthly volume or an actual bill, that is used instead and the report says so.

Outcome-based pricing must settle against a real bill, not an extrapolation —
that belongs to the paid tier, and the guarantee wording depends on it.

### Latency

Cheaper is often slower. A run accepts an optional latency ceiling, and any
candidate exceeding it is excluded regardless of cost or accuracy. promptfoo
already provides latency assertions.

### Adjudicating diffs

The report shows sample diffs for every candidate marked as a regression. The
**client** adjudicates them — they know which differences matter. We never
overrule a flagged regression on their behalf.

### First test subject: `email-ai`

**Decided by the owner:** no client export is available. We do not, however,
build against imagined data — the first subject is the owner's own
`email-ai` extraction call site (`src/ai/extraction_helper.py`).

It is close to an ideal first case:

| Property | Why it matters |
|---|---|
| One call site, structured output via `with_structured_output` | Exactly the v1 unit — no chain to decompose |
| `LLM_TEMPERATURE = 0.0` | The control run should score near-perfect, letting us **validate the control mechanism on a known-quiet pipeline** before trusting it on a noisy one |
| Already on OpenRouter, `model` passed as a parameter | Candidate swapping needs no code change |
| `EXTRACTION_INSTRUCTIONS` is very large | A real test of whether mechanical prompt compression saves money |
| `RecordDraft` / `KeyValue` schema | Exercises every comparison rule: exact, numeric, free text, ordered list |

No corpus exists yet — email-ai does not log its LLM calls. One is generated
by running the pipeline over documents; `make demo-keyless` is the existing
path in.

**Residual risk, stated plainly.** This is our own code, so it gives us *one*
real shape, not the variety a stranger's logs would bring. Ingest will still
break on the first real client. The mitigation is behavioural, not clever:
**ingest fails loudly rather than guessing**, and ships a manual field-mapping
override so a human can rescue an unrecognised dump without a code change.

### Holdout: confirmed

The owner was offered the option of shipping v1 without the holdout partition
to save run cost, and did not take it. The holdout and the control run stay in
v1 as specified above.

---

## v1 shape

```
ingest    logs / CSV / JSONL / unknown dump
          → normalized records { inputs, baseline_output, metadata? }
          → conversational assist when the shape cannot be inferred

baseline  the client's current production output; taken as given, never graded

search    model × prompt-variant × parameters, scored against baseline,
          terminating at the cheapest candidate holding the accuracy floor

score     structured → field-level exact match
          free text  → differential LLM judge (equivalent / not)
          ambiguous  → regression

report    HTML: cost delta, accuracy delta, per-candidate table,
          recommended configuration, projected monthly saving, sample diffs

then      MCP server over the same CLI (v1.5)
```

### Open-source / paid boundary

Confirmed with the project owner.

| Free / OSS | Paid |
|---|---|
| CLI: ingest, search, scoring, local report | Hosted and scheduled re-runs |
| Bring-your-own-key providers | Team history, drift alerts |
| Single local run | Audit-grade report |
| Community eval packs (when opened) | **Savings guarantee / outcome pricing** |

The savings guarantee is the structural anchor: it requires a human standing
behind a number and therefore cannot be forked away.

### Tiers and the data promise

An earlier draft of this document promised the tool "sends nothing to us — ever,
in the OSS core or the paid tier". The paid half of that is not keepable. Hosted
and scheduled re-runs mean we receive the traffic we are asked to replay, and
bring-your-own-key means we hold credentials that can spend the client's money.
The promise is narrowed here rather than quietly dropped.

| | Open-source CLI | Hosted tier |
|---|---|---|
| Client traffic | Never leaves their machine | Received, by definition |
| Call definition (their IP) | Never leaves their machine | Received, by definition |
| Provider API keys | Stay on their machine | Held, encrypted, to spend on their behalf |
| Telemetry | None, ever | Must be specified before launch |

The open-source promise stays unconditional. It is what makes the tool adoptable
by a client who would never send a prompt to a vendor, and nothing in the hosted
tier may weaken it.

**Not yet decided**, and worth deciding before the hosted tier is built:

1. **Amend and disclose.** The hosted tier states plainly what it receives and
   retains. Simplest to build; the strong promise then belongs to the CLI alone.
2. **Customer-hosted runner.** Scheduling, history and reporting live with us,
   but the replay runs on infrastructure the client controls, so their traffic
   and their call definition never reach us. Keeps the promise nearly intact and
   is the stronger position with the regulated buyers this product targets.
   Materially harder to build and to support.

Option 2 preserves the differentiator; option 1 ships sooner. Until one is
chosen, **no copy anywhere may repeat the unqualified "sends nothing to us" line
without naming the tier it describes.**

---

## Licence

Not yet chosen; **no `LICENSE` file exists**, which currently means all rights
reserved — nobody may legally use the code, which defeats the point of
publishing it. This must be settled before the first push.

The choice is genuinely free (see *Constraints*). Two candidates:

| | For | Against |
|---|---|---|
| **MIT** | Shortest, most familiar, matches promptfoo | No express patent grant |
| **Apache-2.0** | Express patent grant and retaliation clause; what corporate legal departments prefer | Longer, requires a NOTICE file |

**Recommendation: Apache-2.0.** This product is aimed at regulated fintech and
healthcare buyers — organisations with legal departments, who are measurably
more comfortable adopting Apache-2.0 precisely because of the patent grant. The
cost is one extra file; the cost of changing licence after people have forked is
much higher.

---

## Deferred, with the reason

| Item | Why not v1 |
|---|---|
| Community eval-pack library | Ships empty or not at all. A dead registry signals failure louder than no registry. Opens at 3–5 packs harvested from real client work. The owner's "skills" idea and "library" idea are this same thing. |
| Agent providers (Claude Code, Codex) | Agents are not endpoints: non-deterministic, tool-using, and their cost accounting is not tokens-in-tokens-out. Needs its own design, including what "same accuracy" means when the agent reached the answer by a different path. v1.5. |
| Chatbot interface | The output is a table and a decision; chat inserts a layer between the user and the answer. Retained **only** for ingest onboarding, where the conversation is genuinely useful ("which of these 12 columns is the model's output?"). |
| Capture SDK (approach B) | Upgrade path once a client asks for continuous runs. |

---

## Decisions left to the builder

- **Implementation language.** Recommendation: Python CLI shelling out to the
  promptfoo Node CLI. The owner's existing stack is Python and the bulk of the
  work (ingest, normalization, search strategy, reporting) is ours, not
  promptfoo's. Writing the whole thing in Node to avoid the process boundary is
  a defensible alternative — flip it if the boundary proves painful.
- **Report rendering.** Single self-contained HTML file; no server.
- **Search strategy.** Within the declared spend ceiling and the holdout
  split above: candidate ordering, pruning, and when to stop early.
- **Default accuracy floor value.** Configurable, expressed relative to the
  control run. The default number is not yet decided.
- **Normalization of unknown dumps.** Best-effort inference with the
  conversational fallback above; exact heuristics are the builder's call.
- **Field-spec inference heuristics.** The rule set is fixed above; how to
  guess the right rule per field is not.

---

## Explicitly out of scope for v1

Proxying, routing, live traffic, hosting, team accounts, drift detection,
absolute correctness grading, agent providers, the community library, and any
chat surface beyond ingest onboarding.

---

### Amendment, 2026-12-11: the data promise is scoped by tier

This document promised in four places that nothing is ever sent to us, twice
saying so explicitly of the paid tier. Work on that tier (`promptcut-cloud`:
hosted re-runs, team history, and bring-your-own-key credential storage) made
those statements false rather than merely optimistic.

Each has been narrowed to the open-source CLI, where the promise is kept
absolutely, and *Tiers and the data promise* now states what the hosted tier
receives. Which architecture the hosted tier takes — disclose, or run the replay
on the client's own infrastructure — is still open and is recorded there as a
decision, not an assumption.
