# Decisions taken on your behalf

Building promptcut required 59 decisions that were properly yours. I took them
rather than stopping to ask, because a session parked on a question costs you a
day and a wrong decision costs you a revert. This is the accounting. It is
ordered by what each one costs if it is wrong, not by when it happened.

The ledger entry for each is in `.superpowers/sdd/2026-12-08-promptcut-v1/progress.md`;
bracketed numbers below are its ordering, oldest first.

---

## 1. Decisions that change what the product promises a client

These are the ones to check first. Each of them was, at the time it was taken,
a path to promptcut telling a client something it had not measured.

- **[11] NaN must never compare equivalent.** `json.loads` accepts `NaN`, and
  the obvious numeric comparison (`not (abs(a-b) > tol)`) returns True for
  NaN — a silent false pass. Written to fail closed instead. *Wrong: nothing;
  it is strictly the safer direction.*
- **[30] A control that cannot reproduce its own logs is refused, not scored
  against.** A free-text corpus with no judge configured gives control accuracy
  0.0, hence a floor of 0.0, which every candidate clears. Maximum confidence
  over zero information. Minimum set at 0.5, configurable. *Wrong: a genuinely
  very noisy client pipeline is refused and has to lower the minimum
  deliberately.*
- **[32] `min_control_accuracy` must be a finite number.** NaN parsed from a
  config file disabled that guard while looking like a configured value.
  *Wrong: nothing.*
- **[33] The report refuses to print a monthly figure when you did not supply
  the volume.** This requirement was mine and it was wrong: it printed
  "monthly cost $0.63" for a client whose real bill might be $2,000, by
  assuming the exported sample was a month of traffic. *Wrong: you lose a
  rough number clients might have liked.*
- **[43] The `ControlTooNoisy` refusal names only what it counted.** It used to
  assert two causes; on the first real pipeline both were false. *Wrong: a user
  who would have been helped by the old hint now has to infer it.*
- **[55] The holdout's control is held to the same minimum as the search's.**
  A near-zero floor passes anything wherever it is measured. *Wrong: a run that
  spent its budget aborts with no report instead of reporting an unverifiable
  winner.*
- **[16, 12] Undeclared fields and `IGNORE` fields must be listed at
  onboarding.** Both silently weaken comparison — a typo'd spec key downgrades
  a field from exact match to a model's opinion. *Wrong: a longer onboarding
  confirmation.*
- **[28] `--no-cache` on every promptfoo call, and no reuse of a results file.**
  A cached row reports cost and latency for a call that did not happen. Those
  two numbers are the only things this product sells. *Wrong: slower, more
  expensive runs.*
- **[54] `compare("", "")` stays True; empty baselines are excluded at ingest
  instead.** Two identical outputs are equivalent and that rule should not
  bend; the defect was treating an empty logged output as evidence. *Wrong: a
  client whose pipeline legitimately returns empty strings loses those records
  from scoring, and sees them counted as excluded.*
- **[60] A control that behaves differently on the two halves of the corpus is
  flagged.** The trigger is the two 95% intervals failing to overlap, not a
  percentage I chose, so the warning rests on what was measured. *Wrong: a
  client sees a warning on a split that was merely unlucky.*
- **[34] Diffs name the field, never its contents.** No client output text
  reaches the report, which is an artifact they forward. The design doc said
  "sample diffs"; this is stricter. *Wrong: a client who wanted to see the
  values has to look them up in their own logs by record id.*

## 2. Decisions that change what a run costs your client

- **[59] The strict option was not built.** You were offered a button to make
  promptcut refuse when the holdout's confidence interval falls below the
  floor. I did not build it: simulation put its rejection rate for candidates
  *genuinely as good as the control* at roughly 85% at every realistic holdout
  size. It would refuse correct answers five times in six. *Wrong: the interval
  is already computed and disclosed, so turning it into a gate is a one-line
  change.*
- **[today] Paired holdout comparison, which you asked for.** The control now
  runs twice — once per partition. Costs one extra control run, and only when a
  candidate earned a re-score. A run where nothing qualifies costs exactly what
  it did before.
- **[21] Prompt variants that produce identical text are deduplicated.** On an
  already-tight prompt all three variants return the same string: 3× the replay
  cost for zero information, and the common case, since a client who has
  already tuned their prompt hands you exactly that shape. *Wrong: a few lines
  in `variants()`.*
- **[31] The holdout re-score is never skipped for budget.** Refusing to verify
  the winner because the budget ran out defeats the mechanism the budget
  protects. *Wrong: a run can exceed its stated ceiling by one re-score.*
- **[23] Candidate id collisions are refused.** Duplicate models or grid values
  gave two candidates one id; a results table keyed by id drops one silently
  *after* the client paid for the replay.

## 3. Decisions about failing loudly

Every one of these chose a visible error over a quiet wrong answer.

- **[6]** An empty score list raises instead of reporting accuracy 0.0.
- **[9]** A `.json` log whose top level is not a list of objects raises.
- **[10]** CSV error columns get an explicit falsey-string set — `"false"` as a
  string was flagging good records as production failures.
- **[22]** `param_hash` raises on non-serialisable params rather than producing
  an unstable id.
- **[36]** The config model uses `extra="forbid"`, so a mistyped key is loud.
- **[15]** A top-level JSON array requires exact canonical equality; field
  rules are keyed by field name and an array has none.
- **[40]** `latency_ceiling_ms=inf` is rejected like NaN.
- **[57]** `SearchOutcome` refuses to hold a holdout score without the control
  measured beside it.

## 4. What I escalated rather than decided

- **[52] The holdout's statistics.** I shipped disclosure and left `search.py`
  alone, because the choice changed what the product can promise and how large
  a corpus a client must supply. You chose the paired comparison; it is built.
- **[53] Bounding the control's spend** by wiring up the unused `Corpus.sample`.
  Still open. It changes what a run costs on a client's key, which is yours to
  set. A very large export currently spends more on the control than a client
  may expect.
- **Whether a divergent split should be refused outright,** rather than
  flagged. Refusing needs a threshold, and a threshold is a policy about which
  clients you will serve. The report now states the divergence; it still
  recommends. Yours to set.
- **Raising `MIN_PARTITION`.** Still open, and the single biggest lever on
  accuracy — bigger than the choice of decision rule. At 30 records the tool is
  near a coin flip whatever rule it uses. Requiring ~300 means a client needs
  ~600 logged calls before you can tell them anything, which may rule out the
  small clients you would most easily sell to. That is a sales constraint, not
  a code change.
- **A `tolerances` or `order_significant` key naming a field absent from the
  data is silently ignored.** Found during the last fix wave, not fixed. Same
  class as three of the four Criticals.

## 5. Mistakes I made, and what caught them

Listed because you should know the failure rate, not only the result.

- **[46]** I mandated the clause "so they were compared whole" — which is false
  when exactly one side parses, since no comparison happens at all. I asserted
  more than was measured *inside the instruction written to stop the product
  doing that*. Caught in re-review; now "so no field rule applied".
- **[33]** The fabricated monthly figure was my requirement.
- **[17]** A test that passed partly by luck came from a brief I wrote.
- **The key-split count.** I reported "78 carry 6 keys, 28 carry 7, 23 carry 8"
  as a complete partition of 150 records. It was a truncated top-3 that dropped
  a fourth group of 21, and the figures sum to 129. I then wrote it into a
  brief *marked as verified*, so the implementer correctly did not recheck it.
  Caught by the re-reviewer. Real split: 78 / 49 / 23, four distinct key sets.
- **The split workspace.** A plan rename orphaned the SDD directory and I wrote
  nine artifacts into a second one, then handed reviewers paths that did not
  exist. One reviewer flagged an item it could not verify as a result, and I
  read that as ordinary caution. Merged; `plan-path` corrected [50].
- **I shipped a false sentence into the honesty disclosure.** Writing up the
  paired comparison I claimed "the rest of any gap between the two percentages
  is records that neither configuration reproduced". That is arithmetically
  false — records neither reproduced cancel out of the gap entirely. On the
  very fixture my test pinned, the 6 records I called "the regression measured"
  are 20 percentage points against a 10 point gap. Caught by review; the report
  now states the gap as the two counts against each other.
- **The report called a risen floor the winner's curse.** With pairing, a
  candidate can fail the holdout having scored *identically* on both
  partitions, because the control did better there and the floor rose beneath
  it. The old wording blamed the candidate's luck — a false diagnosis the
  function's own docstring warned against. Verified end to end: 80% on both
  partitions, failed, blamed. Now the two cases are told apart.
- **The fix for the first false sentence was itself narrowed, not closed.** I
  made the disagreement counts divide by the matched records but went on
  printing the control's accuracy over *all* its own records against the words
  "the same N records". Where the control covers more records than the holdout,
  that sentence was false again. Caught by re-review; both figures are now
  computed over the matched set.
- **And the fix for the second one misdiagnosed a smaller case.** I told the
  two apart by asking whether the candidate's accuracy dropped at all, so a
  two-point slip under a thirty-nine-point rise in the floor was still blamed
  on the candidate. The test is now whether it would have cleared the floor its
  own search partition set.
- **My first mutation run tested my own changes, not the rule.** Six mutants,
  all killed, and I reported that as proof. The reviewer found four more that
  survived — the holdout's latency gate, the searched rows' floor, the diffs
  section's floor, and the failure explanation's floor. The sweep now runs 16
  and all 16 are killed. A mutation set chosen to confirm the thing you just
  wrote is the same error as a test that cannot fail.
- **Two chained shell verifications that died silently** — a zero-match `grep`
  exiting 1 killed the rest of the chain, so later checks never ran. A
  verification that cannot fail is not a verification.

## 6. Mechanical, cheap to reverse

Setup and housekeeping: fresh repo on a feature branch rather than a worktree
[1]; personal git identity, since everything under `Examples/` is yours [2];
Python floor at 3.12 [3]; `pyproject.toml` and `uv.lock` committed during setup
[4, 5]; `pyyaml` kept as a dependency, because Task 7 must *emit* YAML
containing user text and hand-rolled escaping of quotes, newlines and
Devanagari is a real correctness risk [8]; promptfoo pinned to 0.127.0, the
version every fixture was captured from [44]; the real run's report and console
log committed as evidence after I checked they leak nothing [47]; the
pre-`exclude_unset` corpus kept as a fixture so a quoted refusal is
reproducible [49]; no second backlog document, since `docs/first-run.md`
already carries all eleven with their evidence [45]; no `--monthly-calls` flag,
since the config already carries it [37]; the promptfoo fixture left
byte-identical to real output rather than tidied [29]; two known limits
recorded as `ponytail:` ceiling comments rather than fixed — English-only
example stripping, and CRLF prompts producing no variants, because normalizing
line endings would rewrite a client's prompt as a side effect of a cost
experiment [25]; six-significant-digit latency formatting left alone [41];
two review seats skipped on tests-only rounds where I verified the claim by
running the code path myself [20, 42].

---

## What has not been done

- **No LICENSE file.** Settled 2026-12-09: Apache-2.0, as the design doc
  recommends, with you named as the copyright holder. Change it now if you want
  an entity instead; nobody has forked yet, so it costs one commit.
- **`tests/fixtures/email_ai_extraction_call.json` held email-ai's production
  extraction prompt verbatim.** Replaced 2026-12-09 with a synthetic prompt of
  the same shape, and scrubbed from the whole branch with `git filter-branch`
  before the first push — so it was never published. No test reads the prompt's
  text (`--call-def` is passed through to the CLI, and the replay harness keys
  on the recorded text/output pairs), so all 340 tests still pass. The traffic
  fixtures were always synthetic documents. The local branch
  `backup/pre-prompt-scrub` still holds the original history: delete it once you
  are satisfied, and never push it.
- **No paid run against hosted models**, and no run on a corpus large enough
  that a holdout actually happens. The first real run had 150 records, nothing
  qualified, and no holdout was ever scored. Everything in section 1 above is
  proven by tests, not by an invoice.
- **Nothing is pushed.** The repository has no remote.
