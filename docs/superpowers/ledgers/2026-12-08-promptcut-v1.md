# SDD ledger — plan: /Users/ed/Documents/BackupScripts/Examples/promptcut/docs/superpowers/plans/2026-12-08-promptcut-v1.md

Spec: docs/superpowers/specs/2026-12-08-tokendiff-design.md (read, authoritative)
Repo: /Users/ed/Documents/BackupScripts/Examples/tokendiff
Branch: feat/tokendiff-v1 (fresh repo, no remote)

## Setup rulings

- **Ruling: fresh repo on a feature branch instead of a git worktree** — the repo
  was created for this plan and holds nothing else, so there is no concurrent work
  to isolate from — if wrong, costs one `git worktree add` later.
- **Ruling: local git identity set to the personal account** (parthparmar0816 /
  parth.parmar1616@gmail.com), not the global company one — everything under
  `Examples/` is the owner's personal work — if wrong, costs a history rewrite.
- **Ruling: python floor stays `>=3.12`, developed on the installed 3.14.7** — the
  plan named 3.12 to match email-ai; 3.14 is what exists — if wrong, costs a pin.
- **Ruling: `pyproject.toml` created during setup, not in Task 9** — nothing can run
  `uv run pytest` without it — Task 9 extends it with the console entry point only.

## Global constraints (bind every task; from the plan, the spec, and CLAUDE.md)

- Nothing is ever transmitted to us. No telemetry, no uploads, either tier.
- Candidate model list is per-client config, **never a shipped default**; empty is an error.
- An unparseable or ambiguous comparison is a **regression**, never a pass.
- `effective_floor = control.accuracy * floor` — never an absolute floor.
- **The holdout score is the reported score.**
- One call site per run.
- Ingest **fails loudly rather than guessing**; manual mapping is the override.
- **CLAUDE.md, binding:** `uv run ruff check .`, `uv run mypy .`, `uv run pytest -q`
  must all be green **repo-wide** before every commit, test files included.
- **CLAUDE.md, binding:** Google-style docstrings on every public module, class and
  function (ruff `D` + pydocstyle=google enforces this). Inline comments single-line only.
- **CLAUDE.md, binding:** **no `Co-Authored-By` or any AI-attribution trailer** on any
  commit. This overrides the harness default.
- Conventional commit messages, one logical change per commit.

## Pre-flight scan

### Interface pairs

| Pair | Produces → Consumes | Finding |
|---|---|---|
| 1→2 | `Record`, `CallDefinition` → built by ingest | clean |
| 1→3 | `FieldSpec`, `FieldRule` → returned by `infer` | clean |
| 1→4 | `FieldSpec`, `RecordScore` → `compare` returns | clean |
| 1→5 | `Record` → stored/returned by `Corpus` | clean |
| 1→6 | `CallDefinition`, `Candidate` → `build_candidates` | clean |
| 1→7 | `Candidate`, `Record` → `run_candidate` | clean |
| 1→8 | `CandidateResult.from_scores` → aggregated in search | clean |
| 2→5 | `list[Record]` → `Corpus.add` | clean |
| 2→9 | `AmbiguousSchema` → CLI catches, exit 2 | clean |
| 3→4 | `FieldSpec` → `compare` | clean |
| 4→8 | `compare`, `Judge` → scoring inside search | clean |
| 5→8 | `split` → search partitions | clean |
| 6→8 | `list[Candidate]` → search iterates | clean |
| 7→8 | `RawCall`, `PromptfooError` → search runs candidates | **F1, F2** |
| 8→9 | `SearchOutcome` → `render` | clean |
| 9→10 | CLI → end-to-end | clean |

### Task self-consistency

| Task | Finding |
|---|---|
| 1 | clean (test snippets use an undeclared `candidate` fixture — pytest fixture, not a defect) |
| 2 | **F6** — `Mapping` is pydantic while `models.py` is dataclasses |
| 3 | clean |
| 4 | clean |
| 5 | **F3** — 30-record partition floor vs Task 10's 100-record fixture |
| 6 | clean |
| 7 | clean |
| 8 | **F1, F2** |
| 9 | **F5** — lists `pyproject.toml` as Create; setup already made it |
| 10 | **F4** — asserts control ≥0.99 against a stubbed runner |

### Rulings

- **F1 — search does not catch `PromptfooError`.** A runner failure aborts the whole
  run and propagates. Catching it would let a transport failure read as "no candidate
  qualified," which is Anti-goal 1 wearing a different hat. Added to Task 8's brief.
  If wrong, costs a try/except.
- **F2 — `search()` takes the same injected `runner` and passes it to `run_candidate`.**
  Without it Task 8 cannot be tested without shelling out to npx. Added to Task 8's
  signature. If wrong, costs a parameter.
- **F3 — Task 10's fixture is 150 records, not 100.** A 100-record corpus at
  `holdout_fraction=0.3` yields exactly 30, sitting on the `CorpusTooSmall` boundary
  and making the end-to-end test fragile to an off-by-one. If wrong, costs 50 records.
- **F4 — the `control >= 0.99` assertion moves out of the stubbed test.** Against a
  stub it asserts the stub. It belongs to the real run in Task 10 step 4 and is
  recorded in `docs/first-run.md`. The stubbed test asserts completion and that the
  report exists. If wrong, we lose an assertion that was vacuous anyway.
- **F5 — Task 9 modifies `pyproject.toml`, does not create it.** Adds only the
  `[project.scripts]` console entry point.
- **F6 — two model systems is deliberate, not drift.** pydantic validates at the
  ingest trust boundary, where input is an untrusted client dump; dataclasses carry
  everything internal. Matches the spec's "ingest fails loudly". No change.

## Task log

### Task 1 — core models

- BASE 78c1e14, implementer commit 1965c0a `feat(models): add core data models`.
- Implementer reported DONE: ruff/mypy/pytest all green, 3 passing, TDD evidence present.
- **Ruling: `uv.lock` committed by the controller (7869708), not folded into a task** — it
  was missing from the controller's own setup commit, so it is setup hygiene rather than a
  task finding — if wrong, costs an amended commit.
- Implementer concern: `CandidateResult.from_scores` returns `0.0` for an empty score list
  instead of raising — unrequested behaviour, referred to the task reviewer rather than
  pre-judged.
- Task reviewer dispatched against review-78c1e14..1965c0a.diff. Awaiting verdict.
- Task review: **Approved**, no Critical, no Important, 2 Minor.
- Three ⚠️ "cannot verify from diff" items resolved by the controller, all clean:
  commit body carries no attribution trailer (whole branch scanned); author is
  `parthparmar0816 <parth.parmar1616@gmail.com>`; ruff/mypy/pytest green repo-wide (3 passed).
  - *Note: the first trailer check used `cat -A`, which macOS `cat` rejects, so the pipe was
    empty and grep trivially "passed". Re-run without it. A verification that cannot fail is
    not a verification.*
- **Ruling: empty score list raises `ValueError` rather than returning accuracy 0.0** — 0.0 on
  zero records is indistinguishable from total failure, so an upstream bug (empty corpus,
  over-zealous ingest filter) would read as a merely bad candidate; the spec's "fail loudly"
  value applies — if wrong, costs one line and a test assertion.
- **Ruling: use explicit `s.equivalent is True`** to match the spec's wording — identical
  behaviour for a `bool` field today, correct if the type ever widens — if wrong, costs nothing.
- Implementer resumed with both Minors. Awaiting fix report, then a scoped re-review.
- Fix commit 7fa6d52 `fix(models): raise on empty scores instead of reporting 0.0 accuracy`.
- Scoped re-review: **Approved**, both findings fixed, no scope creep.
- Re-reviewer's two open items closed by the controller: branch-wide trailer scan clean
  (now including 7fa6d52); the only callers of `from_scores` are its own two tests, both
  already updated, so nothing relied on the old 0.0 return.
- `Task 1: complete (commits 78c1e14..7fa6d52, review clean)`

### Task 2 — ingest

- BASE 7fa6d52. Implementer dispatched (sonnet).
- Implementer reported **DONE_WITH_CONCERNS** (commit 4f996aa, 14 passed, ruff/mypy clean).
  Two concerns were correctness at the trust boundary, so they are being fixed *before* review.
- **Ruling: keep the new `pyyaml` + `types-pyyaml` dependency** — the brief specified YAML call
  definitions; the first subject's prompt is ~40 lines, which is hostile and corruption-prone to
  hand-escape as JSON; and Task 7 must *emit* a promptfoo YAML config containing that same
  user-supplied text, where hand-rolled serialization of quotes/newlines/Devanagari is a real
  correctness risk — if wrong, costs removing a dependency and going JSON-only.
- **Ruling: a `.json` log whose top level is not a list of objects must raise.** The implementer
  called it YAGNI but flagged it; the flag was righter than the call. Trust-boundary input
  validation is explicitly exempt from YAGNI — if wrong, costs a few lines and a test.
- **Ruling: CSV error columns need an explicit falsey-string set** (`false`, `0`, `no`,
  case-insensitive, after stripping). CSV makes every value a string, so `false` was flagging good
  records as production failures — shrinking the scorable corpus and reporting untrue failure
  counts to the client — if wrong, costs a frozenset.
- Fix commit 97875b2 `fix(ingest): validate json log shape and stop CSV falsey strings flagging
  errors`. 25 passed repo-wide, ruff/mypy clean.
- Implementer disclosed it did **not** run the fix-round tests against the pre-fix code, so those
  tests have no RED evidence. Carried to the reviewer as a claim to scrutinise rather than
  pre-judged: a test that would also pass against the unfixed code pins nothing.
- Task reviewer dispatched against review-7fa6d52..97875b2.diff (sonnet). Awaiting verdict.
- Task review: **Needs fixes** — spec ❌, 0 Critical, 2 Important, 6 Minor.
- ⚠️ items resolved by controller: trailer scan of 7fa6d52..97875b2 clean. Docstring item
  **confirmed as a real gap** — `per-file-ignores "tests/*" = ["D"]` (my setup) disabled *all*
  docstring rules for tests, and CLAUDE.md §4 requires a module docstring in every file; neither
  test file has one. Enters the fix loop as Important 3.
- Controller independently reproduced Important 1 in the project venv:
  `yaml.safe_load('{"t": 1e-3}')` -> `{'t': '1e-3'}` (str) vs `json.loads` -> `{'t': 0.001}` (float).
  A `.json` call definition's `temperature: 1e-3` would reach the model as a string. Finding is real.
- `Task 2: minor (deferred): .jsonl lines are not shape-checked the way .json is` — same bug class
  as the fixed .json issue; flag to the final review as a likely promotion.
- `Task 2: minor (deferred): parse/validation errors do not name the file or line`
- `Task 2: minor (deferred): no test asserts the file name appears in the shape-error message`
- `Task 2: minor (deferred): load() opens before suffix dispatch, so a bad suffix on a missing path
  raises FileNotFoundError instead of the specified ValueError`
- `Task 2: minor (deferred): row values are not type-checked before landing in baseline_output: str`
- `Task 2: minor (deferred): fix commit 97875b2 bundled two logical changes`
- Fix round 1/5 dispatched (resumed original implementer): Important 1 (suffix dispatch for call
  definitions), Important 2 (`extra="forbid"` on both pydantic models), Important 3 (narrow the
  ruff per-file-ignore, add module docstrings to both test files).
- `Task 2: fix round 1/5 (3 addressed per implementer, 0 open — Important 1 suffix dispatch,
  Important 2 extra=forbid, Important 3 ruff D100 in tests; commits 97875b2..b1ca90d)`
  Three commits, one per finding as asked. 29 passed, ruff/mypy clean.
- Controller spot-checked Important 1 through the real code path, not just the diff: a `.json`
  call definition with `temperature: 1e-3` now yields `0.001` as a `float`. Fix confirmed working.
- Scoped re-review dispatched (sonnet) against review-97875b2..b1ca90d.diff.
- Scoped re-review: **All findings addressed, no new Critical/Important breakage.** Confirmed
  `D100` is absent from the tests ignore list, so module docstrings are genuinely enforced there.
  One deliberate, documented behaviour change: an unknown-suffix call definition now raises
  instead of being parsed as YAML.
- `Task 2: complete (commits 7fa6d52..b1ca90d, review clean, 6 minors deferred)`

### Task 3 — field-spec inference

- BASE b1ca90d. Implementer dispatched (sonnet).
- Implementer DONE, commit 4f634f8 `feat(fieldspec): infer per-field comparison rules`.
  40 passed repo-wide, ruff/mypy clean, trailer scan clean.
- Heuristics the implementer chose within its discretion: booleans EXACT (dodges the
  `isinstance(True, int)` trap), bare dates EXACT rather than IGNORE, mixed-type and
  null-containing fields EXACT, only top-level keys inferred with nested values EXACT.
  All four default toward EXACT, which errs toward a false *regression* (visible, a human
  corrects it) rather than a false *pass* (invisible) — the correct direction for Anti-goal 1.
- Self-reported limitations, not yet adjudicated: a field absent from some outputs is classified
  from the outputs where it appears; nested fields are not inspected.
- Task reviewer dispatched (sonnet) against review-b1ca90d..4f634f8.diff, with the
  direction-of-error framing so misclassifications are weighted by which way they fail.
- Task review: **Approved**, 0 Critical, 0 Important, 7 Minor. ⚠️ items closed by controller:
  trailer clean on 4f634f8; ruff/mypy/pytest verified green repo-wide (7 source files, 40 passed).
- Reviewer confirmed the two traps are genuinely handled and the tests discriminate:
  `_is_number` excludes `bool`, and the Gujarati test (21 codepoints / ~63 bytes) would fail
  under byte-length, so it actually proves codepoint measurement.
- **Ruling: NaN is load-bearing for Task 4, carried into its dispatch.** `json.loads` accepts
  `NaN`/`Infinity`, which infer classifies NUMERIC. Controller verified the direction dependence:
  `abs(nan-nan) <= tol` is False (fails closed, regression) but `not (abs(nan-nan) > tol)` is True
  (**fails open, false pass**). Task 4 must compare so NaN is never equivalent, with a test.
  If wrong, costs a comparison rewrite in Task 4 — if missed, costs the product's core promise.
- **Ruling: IGNORE is the only rule that fails toward a false pass** — a semantically meaningful
  timestamp (an extracted appointment time) would be ignored. Carried to Task 9: the onboarding
  confirmation must list every field set to IGNORE. If wrong, costs a line in the report.
- `Task 3: minor (deferred): except ValueError misses RecursionError from deeply nested json`
- `Task 3: minor (deferred): no test at the 40-codepoint TEXT boundary; none asserts tolerances
  is empty for non-numeric fields`
- `Task 3: minor (deferred): _ISO_TIMESTAMP does not range-validate (9999-99-99 matches)`
- `Task 3: minor (deferred): test comment says 20 codepoints, string is 21`
- `Task 3: minor (deferred): a field absent from some outputs is classified from those where it
  appears (implementer-flagged, acceptable for a human-reviewed spec)`
- `Task 3: complete (commits b1ca90d..4f634f8, review clean, 5 minors deferred)`

### Task 4 — differential scoring and the judge

- BASE 4f634f8. Dispatched on **opus**: this is the task where a quiet bug is a false pass, the
  product's one fatal failure, and it is the largest brief.
- Implementer **DONE_WITH_CONCERNS**: a39ee67 scoring, f8ec7a8 judge, a867bf0 self-review fix.
  87 passed repo-wide, ruff/mypy clean. It also ran a **mutation check**: with the non-finite
  guard disabled and the comparison rewritten in the fails-open form, all 5 NaN/Infinity tests
  flip to failure — proving those tests discriminate rather than merely pass.
- **Ruling (plan defect, mine): the "either side fails to parse" fallback was wrong.** That clause
  was written for free-text pipelines where *both* sides are prose. When only one side parses, the
  pair reached the judge, which can reasonably answer "equivalent" for a structured baseline vs a
  prose candidate conveying the same facts — a false pass produced by a judge behaving correctly on
  a question it should never have been asked. New rule: both parse → field comparison; neither
  parses → whole-output (exact, else judge, else False); **exactly one parses → unconditional
  regression, judge never consulted.** Tests must supply a yes-saying judge, or they pin nothing.
  If wrong, costs a branch and two tests.
- **Ruling: accept the self-review fix in a867bf0** — a TEXT field returning a list was being judged
  equivalent; same bug as above one level down, and TEXT is the default rule for unknown fields, so
  it was the wide path rather than a corner. Not scope creep.
- **Ruling (plan defect, mine): accept the additive keyword-only `record_id: str = ""` on
  `compare`.** The brief's signature gave no way to populate the required `RecordScore.record_id`;
  Task 8 would have hit this at once. Keyword-only with a default breaks no call shape in the brief.
- Fix commit 2db5c33 `fix(scoring): never judge an output whose structure changed`. Two tests,
  one per direction, each supplying a judge that *would* answer yes and asserting
  `judge.calls == []` — that second assertion is what pins "never consulted" rather than merely
  "returned False". 89 passed repo-wide, ruff/mypy clean (9 files), trailer scan clean.
- Judge is now reachable from exactly two places (claim to be verified at review): a TEXT field
  where both values are strings, and a free-text record where neither side is JSON.
- **Ruling: concern 4 (`failed_fields` empty on the whole-output path) is carried to Task 9, not
  fixed here.** It is honest — no *field* failed, the output as a whole did — but Task 9's report
  would show such a record as failed with no named reason. Task 9 must distinguish "field X
  failed" from "whole output differed" rather than this task inventing a sentinel field name.
  If wrong, costs a line in the report template.
- `Task 4: minor (deferred): RecursionError from deeply nested json is uncaught` — now seen in
  both fieldspec and scoring; the final review should rule once for both. The implementer's
  reasoning is accepted as sound: a crash is loud and is not a false pass.
- `Task 4: minor (deferred): judge strictness is tuned toward false regressions ("yes." and
  "yes, they are equivalent" both read as not-equivalent)` — deliberate and safe, but with a
  chatty model it could depress every candidate's accuracy including the control's, which the
  relative floor only partly absorbs. **Watch in Task 10's real run rather than loosening now.**
- Task reviewer dispatched on **opus** (highest-risk code in the project, 26KB diff, 4 commits),
  with an explicit instruction to enumerate every path that can return `equivalent=True`.
- Task review (opus): **Needs fixes** — 1 Critical, 2 Important, 6 Minor. The reviewer
  independently re-ran the NaN mutation check and hexdumped the Unicode literals (c3 a9 NFC vs
  65 cc 81 NFD) to confirm the tests discriminate. It also enumerated all 9 paths returning
  `equivalent=True` and justified each — that enumeration is what found the Critical.
- **Critical 1, reproduced by the controller against the module under review:**
  `_parse_object` returns None for both "not JSON" and "JSON but not an object", so array-vs-array
  takes the free-text branch and reaches the judge.
      line-items qty 2 -> 3 : equivalent=True   judge_calls=1   (top-level array)
      same data as OBJECT   : equivalent=False  judge_calls=0   (same data, same spec)
      reordered array       : equivalent=True   judge_calls=1
  A declared NUMERIC tolerance is bypassed and a model's word decides. Same false pass 2db5c33
  closed, in a different shape. The existing array test passes *without* a judge, which is why
  the hole read as covered; production always supplies one.
- **Ruling: both-parse-but-not-both-objects requires `_canonical` equality, judge never consulted.**
  Rejected routing arrays through `_lists_equivalent`: `order_significant` and `tolerances` are
  keyed by field name and a top-level array has none, so there is nothing for them to key on.
  Strict canonical equality is the only honest fails-closed answer; the limitation gets documented
  (emit an object to get field rules). If wrong, costs a branch and two tests.
- **Ruling: Important 1 (undeclared fields default to TEXT → judge) is NOT fixed in scoring.**
  `rule_for`'s TEXT default is a reviewed Task 1 decision, and the spec is human-confirmed at
  onboarding. But a typo'd spec key silently downgrades a field from exact comparison to a model's
  opinion. **Carried to Task 9: the onboarding confirmation must list undeclared fields alongside
  IGNORE fields.** If wrong, costs a line in the report — if forgotten, it is a live false-pass path.
- **Ruling: promoting Minor 3 and 4 into this fix round** (minors normally wait for the final
  review). The judge's system prompt claims "you are not told which output came first" while the
  user message labels them Output one/two and baseline is *always* first, so positional bias is
  applied in the same direction on every comparison rather than averaged out. That is systematic,
  not cosmetic. Minor 4 rides along: the quality-check test looks for "better"/"quality" but the
  prompt says "prefer", so it passes partly by luck — and that test shape came from my brief.
- `Task 4: minor (deferred): non-finite handling is asymmetric — compare('{"a": NaN}','{"a": NaN}')
  is False but compare("[NaN]","[NaN]") is True; largely dissolves once Critical 1 is fixed`
- `Task 4: minor (deferred): compare("","") is True — two empty outputs inflate accuracy; relates
  to Task 2's deferred "row values are not type-checked" minor, rule on them together`
- `Task 4: minor (deferred): order-insensitivity and tolerance apply only at a field value's top
  level; nested lists compare order-sensitively. Errs toward false regressions, so safe, but
  undocumented`
- `Task 4: minor (deferred): _is_number has a one-line docstring despite taking a param`
- `Task 4: fix round 1/5 dispatched (Critical 1 array false pass, Important 2 failed_fields
  contract, promoted Minors 3+4 judge prompt)`
- Fix commits c8eb7ff (Critical 1), b3be956 (Important 2), a5efd1b (promoted Minor). 53 tests in
  test_scoring.py, 93 repo-wide, ruff/mypy clean, trailer scan clean.
- `_parse_object` replaced by `_parse` returning the value or an `UNPARSEABLE` sentinel, giving
  four explicit cases instead of two — the distinction is now structural and cannot be collapsed
  back by accident.
- **Controller re-verified post-fix, including three regression cases the implementer did not
  report**, since the risk of a fails-closed fix is over-narrowing:
      line-items qty 2 -> 3: False / judge_calls=0   (fixed)
      reordered array      : False / judge_calls=0   (fixed)
      identical array      : True  / judge_calls=0   (not over-narrowed)
      object within tol    : True  / judge_calls=0   (declared tolerance still honoured)
      genuine free text    : True  / judge_calls=1   (judge path not lost)
- Implementer **dropped** the false ordering claim rather than shuffling, reasoning an unseeded
  shuffle makes a run unreproducible. Accepted — reproducibility is a property this product sells.
- Scoped re-review dispatched (sonnet), asked specifically to check for over-narrowing and whether
  the `UNPARSEABLE` sentinel can collide with a legitimate parsed value such as JSON `null`.
- Scoped re-review: **All findings addressed, no new Critical/Important breakage.** Sentinel
  checked: `UNPARSEABLE = object()` compared with `is`, so JSON `null` (which gives `None`) cannot
  collide with it; all four cases genuinely distinguished.
- Controller confirmed the one path the re-reviewer could not see (`_comparable` was outside the
  fix diff): `null vs null` -> True (byte-identical, correct), `null vs 0` -> False,
  `42 vs 42` -> True, `42 vs 43` -> False. Scalar paths behave.
- `Task 4: minor (deferred): a free-text output that happens to be a bare JSON scalar (42, true,
  null, a quoted string) now fails closed against prose on the other side` — a false fail, not a
  false pass, so it fits the anti-goal; undocumented
- `Task 4: minor (deferred): a byte-identical array containing NaN/Infinity fails via _comparable`
  — consistent with the field rule and fails closed; undocumented and untested
- `Task 4: minor (deferred): _parse catches only ValueError, so RecursionError escapes compare` —
  **this is now the third module with the same gap (fieldspec, scoring x2). The final review
  should rule once, repo-wide, rather than three times.**
- `Task 4: complete (commits 4f634f8..a5efd1b, review clean after 1 fix round, 10 minors deferred)`

### Task 5 — corpus store and holdout split

- BASE a5efd1b. Implementer dispatched (sonnet).
- Implementer DONE, commit 5e1c8cb `feat(corpus): sqlite corpus with deterministic holdout split`.
  102 passed repo-wide, ruff/mypy clean, trailer scan clean.
- It ran its own mutation testing unprompted — broke `corpus.py` three ways (removed `ORDER BY`,
  overlapped the partitions, ignored the seed) and confirmed a different test fails each time.
  Claims carried to the reviewer to verify by reading, not accepted on report.
- When its own fixtures hit the 30-record floor it **changed the tests, not the code**. Right call.
- **Controller empirically confirmed the pre-flight F3 ruling** (Task 10's fixture = 150, not 100):
      90 records @0.3 -> REFUSED (search=63 holdout=27, needs 30)
     100 records @0.3 -> search=70 holdout=30   <- exactly on the boundary
     150 records @0.3 -> search=105 holdout=45  <- comfortable
  At 100 the end-to-end test would sit one record from failing for a reason unrelated to what it
  tests. The ruling stands and is now evidence-backed rather than predicted.
- Self-reported observations passed to the reviewer, not pre-judged: `sample()` has no size check;
  `add` surfaces a raw `sqlite3.IntegrityError` on duplicate `record_id` (note: Task 2 generates
  record_ids by index when unmapped, so two ingests into one corpus would collide — v1 is one call
  site per run, so out of scope, but worth the final review's attention); `holdout_fraction` is
  not range-checked though 0 and 1 both end in `CorpusTooSmall`.
- Task reviewer dispatched (sonnet) against review-a5efd1b..5e1c8cb.diff.
- Task review: **Approved**, 0 Critical, 0 Important, 6 Minor. ⚠️ items closed by controller:
  trailer clean on 5e1c8cb; ruff/mypy/pytest verified green (11 source files, 102 passed).
- Reviewer verified all three mutation claims by reading the tests, and found a fourth property
  the implementer hadn't claimed: an out-of-range fraction makes one partition negative so the
  `min` check refuses, and a NaN fraction makes `round` raise. Both fail closed.
- **Ruling: promoting two Minor test-sharpness findings into a fix round.** (a) No test covers the
  *search-side* refusal — controller confirmed the behaviour is correct (100 @0.9 refused with
  search=10) but every test exercises only the holdout side, so changing the check to
  `holdout_n < MIN_PARTITION` alone would pass the whole suite. Code right, protection untested —
  the same shape as the Task 4 array hole, where a test exercised the safe configuration of a
  guarded path. (b) `match=r"10.*30"` also matches "found 100 scorable records", so it would pass
  even if the message dropped the holdout count. Both are assertions that cannot fail for the
  reason they exist. If wrong, costs two small tests.
- **Ruling: holdout instability across corpus growth is carried to Task 8, not fixed here.**
  Re-splitting a grown corpus with the same seed reshuffles everything, so a record from a
  previously reported holdout can move into the search set. Irrelevant within a single run, which
  is all v1 does — but Task 8 must not treat holdout scores as comparable across corpus versions.
  Goes in its brief. If wrong, costs a sentence in the orchestrator's docstring.
- `Task 5: minor (deferred): no pinned golden-id list, so determinism is only checked relative to
  itself and would not catch drift across Python versions`
- `Task 5: minor (deferred): inputs round-trips through JSON, lossy for tuples and non-string dict
  keys — harmless given Record.inputs is dict[str, Any] arriving from JSON ingest`
- `Task 5: minor (deferred): sample() silently returns fewer records than requested (documented)`
- `Task 5: minor (deferred): add() surfaces a raw sqlite3.IntegrityError on duplicate record_id;
  note Task 2 generates ids by index when unmapped, so two ingests into one corpus would collide`
- Fix commit e14a53b `test(corpus): cover the search-side refusal and pin the holdout match`.
  Tests-only change. 103 passed, ruff/mypy clean, trailer clean. The implementer mutation-checked
  its own fix: with the guard changed to `holdout_n < MIN_PARTITION`, the new test fails; restored.
- **Ruling: no reviewer seat spent on this round.** The diff is tests-only and the claim is
  verifiable in seconds: `search=10` appears in exactly one message, emitted by the single refusal
  at `corpus.py:96` on `min(search_n, holdout_n) < MIN_PARTITION`. Under a holdout-only mutation,
  100 @0.9 leaves holdout=90, the refusal never fires, and `pytest.raises` fails. Independence was
  the only thing a reviewer added, and the controller supplied it by checking the code path rather
  than the implementer's word. If wrong, costs a re-review the final whole-branch pass will catch.
- `Task 5: complete (commits a5efd1b..e14a53b, review clean, 4 minors deferred)`

### Task 6 — prompt variants and candidate space

- BASE e14a53b. Implementer dispatched (sonnet).
- Implementer DONE: 484a7fb prompts, 1b661f4 candidates. 123 passed, ruff/mypy clean.
  It mutation-checked the compliance rule itself: adding `models or ["default-vendor"]` makes 2
  tests fail. It proved `candidate_id` stability with a **subprocess test across three
  PYTHONHASHSEED values** (a same-process comparison would have proved nothing) and matched a
  pinned id against a digest computed outside the package. Whitespace transform uses `[ \t]`
  rather than `\s`, so Unicode whitespace in an Indic prompt is left alone.
- **Ruling: dedupe variants by resulting text; measured before deciding.** On a tight prompt
  (no blank runs, no examples) all three variants return identical text — 6 candidates, 1 distinct
  prompt, i.e. 3x the replay cost for zero information. The common case is the wasteful one, since
  a client who already tuned their prompt hands us exactly that shape, and Task 8's spend ceiling
  means the duplicates can stop the search before it reaches a genuinely cheaper candidate. A tool
  that sells token-bill reduction must not triple its own. Keep first occurrence, so identity
  always survives. If wrong, costs a few lines in `variants()`.
- **Ruling: `param_hash` raising TypeError on non-serialisable params stands.** An id that
  silently becomes unstable is worse than a loud failure.
- `Task 6: minor (deferred): ruff format --check flags test_fieldspec.py and a docs plan file from
  earlier tasks` — CI runs `ruff check`, not `ruff format --check`, so not a gate failure. The
  implementer correctly declined to format files outside its task (CLAUDE.md §3, surgical changes).
  **The final review should rule once, repo-wide, rather than each task tidying a corner.**
- Fix commit df5b730 `fix(prompts): drop variants whose text duplicates an earlier one`.
  126 passed, ruff/mypy clean, trailer clean. RED showed 4 of 13 prompt tests failing pre-fix.
  Two pre-existing tests were rewritten (they had assumed "hello" yielded all three variants) —
  carried to the reviewer to check the rewrites still assert something, not merely pass.
- Controller verified dedupe across shapes: tight -> ['identity']; fat -> all three survive;
  fat + client extra -> all four; an extra whose text equals identity -> dropped.
- **Observed while verifying: `drop_examples` is English-only.** A Gujarati prompt
  (`ઉદાહરણ:` for "Example:") yields only ['identity', 'collapse_whitespace'] — the example-dropping
  savings axis vanishes and the no-op variant is deduped away. Spec-compliant (the brief named that
  heuristic) but notable for a product aimed at Indian clients. Passed to the reviewer to rate.
  Mitigating: prompts are usually written in English by a developer even when the *documents* are
  Indic, so impact is likely lower than it first appears.
- `Task 6: minor (deferred): a client-supplied variant whose text equals identity is dropped along
  with its id` — correct (nothing to test), but **Task 9's report should say a supplied variant was
  dropped as a duplicate** rather than silently omitting it, or the client asks where it went.
- Task reviewer dispatched (sonnet) against review-e14a53b..df5b730.diff.
- Task review: **Approved**, 0 Critical, 0 Important, 7 Minor. Reviewer independently recomputed
  the pinned digest for `{"note":"નમસ્તે"}` -> `aeaa85070441`, matching the test, and confirmed the
  `NoModelsConfigured` tests fail against every plausible fallback shape (`models or [...]`,
  `models or [call_def.model]`, union-style appends), not merely the exception type.
- **Ruling: promoting Minor 3 (candidate-id collisions), verified first.**
      duplicate models : 2 candidates, 1 distinct id
      duplicate grid   : 2 candidates, 1 distinct id
      keyed by id      : 2 candidates collapse to 1 entry
  Duplicate `models` entries, duplicate `param_grid` values, or an `extra` key colliding with a
  built-in variant id give different candidates one id. A results table keyed by id — the obvious
  Task 8/9 implementation — drops one silently *after* the client paid for the replay. Same waste
  as the dedupe case plus a correctness hazard it didn't have. If wrong, costs a guard and 3 tests.
- **Ruling: promoting Minor 4 (cwd-dependent subprocess test).** `Path("src").resolve()` with
  `check=True` turns any non-root cwd into an unrelated ImportError. That test is the only proof of
  cross-process id stability, so it must not be the one that breaks confusingly in CI.
- **Ruling: Minors 1 and 2 are recorded in code as `ponytail:` ceiling comments, not fixed.**
  (a) `drop_examples` is English-only, so Hindi/Gujarati prompts lose the largest typical token
  saving and dedupe removes the no-op silently. (b) `\r` is absent from `[ \t]`, so a CRLF prompt
  gets *no* variants at all. Deliberately not fixing (b) in v1: normalizing line endings would
  rewrite a client's prompt as a side effect of a cost experiment. Ceiling + upgrade path in both.
- **Carried to Task 8: refuse an empty candidate list.** `param_grid={"t": []}` yields zero
  candidates silently, and "no candidate qualified" would be indistinguishable from having tried.
- `Task 6: minor (deferred): drop_examples rewrites whitespace-only blank lines even when no
  example exists, so the variant can survive dedupe while dropping nothing`
- `Task 6: minor (deferred): params merge is a shallow copy, so nested values are shared across
  candidates`
- Fix commits e95f39f (extra-id collision), 03f22d4 (ceiling comments), d8f7cac (candidate-id
  collision), 5cdb898 (cwd-independent subprocess test). 132 passed, ruff/mypy clean.
  Implementer chose **reject** over dedupe for colliding config — a duplicate in a client's config
  is more likely a mistake they want told about than an intention.
- **Implementer disclosed a slip**: it accidentally ran `ruff format` over another task's
  `tests/test_fieldspec.py` and reverted it, and overwrote uncommitted edits with `git checkout`
  and redid them. **Controller verified rather than accepted**: the four commits touch only
  candidates.py, prompts.py, test_candidates.py, test_prompts.py; `test_fieldspec.py` is
  byte-identical to its pre-Task-6 state; tree clean; trailers clean. Disclosure accurate.
- Controller verified the new rejections and that they are not over-broad:
      duplicate models                -> ValueError
      duplicate grid values           -> ValueError
      extra key collides with builtin -> ValueError
      legit 2 models x 2 grid values  -> 4 candidates (still builds)
- Scoped re-review dispatched (sonnet), pointed specifically at **over-rejection** — the new
  failure mode is a client unable to run at all rather than a silent loss — and at confirming the
  ceiling comments are genuinely comment-only.
- Scoped re-review: **All findings addressed, no new Critical/Important breakage.** Over-rejection
  checked across five shapes. The reviewer also noted a bonus property: running the uniqueness
  check over the *final composed ids* also catches a model name containing `|` that would alias
  another model/variant pair.
- Controller ran the one shape the reviewer only read: one model x 4 grid points -> 4 candidates,
  4 distinct ids. Not over-rejected.
- `Task 6: minor (deferred): param_grid [0, 0.0] builds two candidates with distinct ids but
  identical API behaviour` — json distinguishes 0 from 0.0 so the collision guard does not fire.
  Mild duplicate work; a human writing a grid writes [0, 0.3, 0.7], not [0, 0.0]. Low likelihood.
- `Task 6: minor (deferred): ids.count(i) inside a set comprehension is O(n^2) over candidates` —
  negligible at realistic candidate counts.
- `Task 6: complete (commits e14a53b..5cdb898, review clean after 2 fix rounds, 4 minors deferred)`

### Task 7 — promptfoo runner

- BASE 5cdb898. Implementer dispatched (sonnet). This is the Review Focus 1 task: a subprocess
  failure must never be readable as "all candidates passed".
- Implementer **DONE_WITH_CONCERNS**, commit 446da8d. 154 passed, ruff/mypy clean. Its headline
  concern was honest and important: the whole results parser was built against a **guessed**
  promptfoo schema (fails closed if wrong, but would simply not work).
- **Controller resolved it by evidence, not by fixing**: ran `npx promptfoo@latest eval` against
  the `echo` provider (real output, no model call, no cost) and captured a real `results.json`.
  The guess was correct on every field — `results.results[]` double nesting, `testIdx`,
  `response.output`, top-level `cost` and `latencyMs`. `cost` is mirrored at `response.cost`, so
  concern 2 is moot. **`error` is absent on success rather than None** — the code's `.get()`
  handles it, but a subscript would have broken every successful run with no canned-fixture test
  catching it. Feeding the real file through `run_candidate` parsed both records, Devanagari intact.
- **Ruling: pin the evidence as a repo fixture.** Every runner test currently rests on canned
  fixtures derived from the same guess as the code, so a promptfoo contract change would go
  unnoticed. The implementer is adding the captured file under `tests/fixtures/` with a test that
  parses it and a note on how to regenerate it — a fixture nobody can regenerate becomes folklore.
  If wrong, costs a small fixture file.
- **Ruling: unwrapped exceptions from a custom runner stand.** The contract is "never return
  partial data"; an unwrapped exception satisfies it, and Task 8 is specified to let runner
  failures propagate and abort the run.
- `Task 7: minor (deferred): no subprocess timeout` — any value would be a guess, and a legitimate
  eval over a few hundred records runs for many minutes, so a short timeout would kill real work.
- Accepted as improvements over the brief: explicit `-c promptfooconfig.yaml`, and matching results
  to records by `testIdx` rather than list order.
- Fix commit 7ee0776 `test(runner): pin parser against real promptfoo output`. 155 passed.
  Controller verified: `tests/fixtures/promptfoo_echo_results.json` is byte-identical to the
  captured real output (sha256 900548930136...), the new test reads it from the fixtures dir, and
  config emission uses `yaml.safe_dump(..., allow_unicode=True)` rather than f-string formatting —
  which is the reason pyyaml was kept back in Task 2.
- Task reviewer dispatched (sonnet), told the schema is already verified so it should not re-litigate
  it, and pointed instead at whether the fixture test genuinely exercises the parser and whether the
  remaining canned fixtures encode assumptions the real sample contradicts.
- Task review: **Approved**, 0 Critical, 0 Important, 5 Minor. The reviewer enumerated ~18 failure
  modes and found no path returning data on an unexpected condition. It credited the `testIdx`
  duplicate + range checks for jointly guaranteeing the final comprehension cannot KeyError.
  ⚠️ items closed by controller earlier: trailers clean, tooling green, fixture byte-identical.
- **Ruling: promoting two Minors — both are false-pass paths.**
  (a) **Stale `results.json`**: `_npx` reads whatever is at `workdir/results.json`, so if a workdir
  is reused and promptfoo exits 0 without writing, the *previous* candidate's results parse cleanly
  whenever the record count matches — a candidate scored on another candidate's outputs, with no
  symptom. Low probability (needs promptfoo to break its contract) but Task 8 is the thing that
  will reuse workdirs, and the fix is one line.
  (b) **`--no-cache`**: promptfoo's cache defaults on; a cached row reports cost and latency for a
  call that did not happen this run, so a re-evaluated candidate looks free and instant. Those two
  numbers are the only things this product sells.
- **Controller's cache experiment was inconclusive and is recorded as such.** Ran the same eval
  twice, then with `--no-cache`; all three showed `cached: false`. The `echo` provider is local and
  deterministic, so the test cannot distinguish "promptfoo didn't cache" from "echo isn't
  cacheable". The ruling rests instead on promptfoo's own docs (use `--no-cache` when measuring
  latency) and on the structural point that a cached response is not a measurement.
- **Ruling: do NOT scrub the local scratch path from `config.basePath` in the fixture.** It is
  harmless metadata the test never reads, and editing it would end the file's byte-identity with
  real promptfoo output — which is the only reason the fixture is worth having. Authenticity over
  tidiness. If wrong, costs nothing; the path leaks no secret.
- Also in this round: test NaN/inf/negative in `_number` (a mutation there currently survives),
  assert the full command rather than `cmd[:3]`, and include stderr in the failure message so a
  missing API key is diagnosable.
- Fix commits 574189c (stale-file unlink), f73110d (--no-cache), f2bcd25 (stderr in message),
  b991b95 (NaN/inf/negative tests). 165 passed, ruff/mypy clean.
- Controller verified by **execution**, not reading: planted `{"STALE": true}` at
  workdir/results.json and confirmed it was gone when the injected runner was invoked; emitted
  command is `[npx, promptfoo@latest, eval, -c, promptfooconfig.yaml, --output, results.json,
  --no-cache]`; fixture still byte-identical. The unlink sits in `run_candidate` (line 133) not in
  `_npx`, so it protects any injected runner, which is the right placement.
- **New risk the controller raised unprompted and ruled on: stderr in an error message is a
  classic secret-leak vector**, and this tool handles client API keys. Assessment: keys come from
  the ambient environment and are never written into our config, and the message lands in a *local*
  exception shown to the key's own owner, so it is not a breach — it is the same exposure as the
  key already being in their shell. No change in Task 7; stderr is diagnostically valuable.
- **Carried to Task 9: the HTML report must never embed raw exception or stderr text.** That is
  where the chain would become real, because a report is the artifact a client forwards to other
  people. If wrong, costs a sanitisation step in the report.
- `Task 7: minor (deferred): the PromptfooError message interpolates stderr untruncated, so a
  verbose failure produces an enormous exception message`
- Scoped re-review: **All findings addressed, no new Critical/Important breakage.** It confirmed
  the stale-file test plants a payload that *would* parse cleanly if left, so the test does not
  pass for a weaker reason; that the unlink can only ever name `<workdir>/results.json` and removes
  a symlink as a link rather than following it; and that `PromptfooError` has no consumer in `src/`
  that would place the stderr message anywhere less private than a local exception.
- **Reviewer process catch**: the fix report claimed "165 passed" without showing output.
  Controller verified independently: 165 passed, ruff clean, mypy clean across 17 source files.
- `Task 7: minor (deferred): the unlink sits outside the try, so an OSError from it propagates raw
  rather than as PromptfooError` — still aborts and returns nothing, so the governing rule holds;
  inconsistent exception type only.
- `Task 7: minor (deferred): an empty stderr yields a trailing ": " and stderr is not stripped`
- `Task 7: complete (commits 5cdb898..b991b95, review clean after 1 fix round, 4 minors deferred)`

### Task 8 — search: control run, budget, floor, holdout

- BASE b991b95. Dispatched on **opus**: this is where the holdout guarantee and the relative floor
  are actually computed, the other place in the project where a quiet bug is a false pass.
- Implementer **DONE_WITH_CONCERNS**, commit b0194e1. 179 passed, ruff/mypy clean (19 files).
  RED was only a ModuleNotFoundError, so it additionally **mutated six guards** (absolute floor,
  skipped holdout gate, max-instead-of-min, ignored latency ceiling, ignored budget, least-bad
  fallback) and confirmed a named test caught each. Single path to a non-None `recommended`:
  `recommended = holdout if _passes(...) else None`, assigning the holdout object itself — so a
  search-partition score is *structurally* incapable of surfacing, not merely tested against.
- **Ruling: the degenerate control is a real false pass and is fixed in `search()`, not the CLI.**
  Controller confirmed the trigger is ordinary, not pathological:
      free-text corpus, judge=None -> equivalent flags [False, False]
      control accuracy 0.0 -> effective_floor 0.0*0.98 = 0.0 -> a 0% candidate passes
  i.e. a client with a summarization pipeline who didn't configure a judge gets maximum confidence
  and zero information. Placement matters: the module that computes the floor must refuse a floor
  it cannot compute, or every other caller inherits the hole. Adding `min_control_accuracy=0.5`
  (configurable, error names both plausible causes — nondeterministic pipeline vs scoring not
  configured) plus `0 < floor <= 1` validation. Rationale for 0.5: below half, a pipeline's own
  outputs fail to reproduce more often than they succeed. If wrong, costs a guard and 2 tests.
- **Ruling (plan defect, mine): "cheapest-first" was unimplementable as written** — cost is unknown
  before a run and there is no price source. Running in given order and recommending the cheapest
  *measured* passing candidate is the only correct reading. Trial order is the caller's
  responsibility and that goes in the docstring, since under budget pressure it decides which
  candidates get a turn.
- **Carried to Task 9 as a hard requirement: compare per call, never totals.** `recommended`
  carries the *holdout* result, measured on a different and differently-sized partition from the
  control. Comparing total costs would be wrong by the partition ratio, and the error would look
  like a plausible saving on the client-facing report.
- **Ruling: not budget-gating the holdout re-score is correct** — refusing to verify the winner
  because the budget ran out would defeat the mechanism the budget exists to protect.
- `Task 8: minor (deferred): next-run budget estimate uses the control's cost, so spend can
  overshoot by one candidate's overrun` — inherent; no better estimate exists pre-run.
- Fix commit e524327 `fix(search): refuse a control that cannot set a floor`. 188 passed (was 179),
  ruff/mypy clean. `ControlTooNoisy` raised right after the control run, `floor` validated to (0,1]
  before anything is spent.
- **Implementer's mutation testing caught a gap in its own tests**: its `_search` helper always
  passed `min_control_accuracy` explicitly, so the module's real default was never exercised and
  mutating 0.5 -> 0.95 or 0.0 survived. The helper now omits the argument unless a test asks for a
  value; both default mutations now fail. Worth recording as a general lesson — **a test helper
  that always supplies a parameter leaves that parameter's default untested, and the default is
  what protects every caller who doesn't pass it.**
- Controller verified end-to-end with a stub runner over an 80-record free-text corpus:
      ControlTooNoisy: "...reproduced only 0.00 of its own logged outputs, below the minimum 0.50,
      so a floor relative to it cannot tell a good candidate from a coin flip..."
      runner calls before refusing: 1   <- control only, zero candidate spend
  A first malformed attempt of mine also incidentally confirmed `PromptfooError` propagates out of
  `search` rather than being swallowed, which is ruling 1 from the dispatch.
- Scoped re-review dispatched (sonnet).
- Scoped re-review: **All findings addressed, no new Critical/Important breakage.** It confirmed
  the default-pinning fix: three tests now run on the module default and bracket it between 0.49
  and 0.60, so a mutated default fails. Ordering confirmed: empty-candidates check -> floor
  validation -> split -> control -> refusal -> candidate loop, with `fake.runs == []` asserted for
  the floor refusal and `[CONTROL_MODEL]` for the control refusal.
- **Ruling: promoting the unvalidated `min_control_accuracy` — NaN silently disables the guard.**
      0.0 < 0.5 -> refuses True;  0.0 < nan -> refuses False (guard off, no symptom)
      json.loads('{"min_control_accuracy": NaN}') parses fine; YAML gives .nan too
  `0.0` disabling is the accepted, visible, recorded lowering. NaN disabling *while looking like a
  configured value* is not. Once Task 10's CLI reads a config file this re-opens the exact false
  pass this round closed. Note `floor` is already immune by luck of phrasing (`not (0 < nan <= 1)`
  is True); this deserves the same deliberately. Validate to a finite number in [0, 1]; 0 stays
  legal. If wrong, costs a guard and 2 tests.
- **Pattern worth carrying to the final review: NaN has now caused three separate defects here**
  (fieldspec classified it NUMERIC; scoring had to be written fails-closed to reject it; now this).
  It is a recurring hazard because it flows in from JSON and YAML config and data, both of which
  accept it silently. Any numeric validation in this codebase should assume NaN will arrive.
- `Task 8: minor (deferred): test_control_that_cannot_reproduce_its_own_logs_is_refused does not
  really exercise the free-text-no-judge path` — its fake emits non-matching output regardless of
  spec, so it would pass even if that path scored correctly. It does pin the refusal and message,
  and the controller verified the genuine case end-to-end, so behaviour is covered; the test is
  narrower than its name.
- `Task 8: minor (deferred): the exact 0.5 boundary and near values (0.45, 0.55) are unpinned`
- Fix commit e70722e `fix(search): reject a non-finite minimum control accuracy`. 196 passed.
- **Its RED was more damning than the finding predicted**: `nan` raised nothing at all (guard off,
  no symptom), while `inf` and `1.01` raised `ControlTooNoisy` **after paying for the control run**
  — a perfect 1.00 control refused for being below an impossible minimum, money already spent.
  The promotion closed two defects, not one.
- `floor`'s NaN immunity is now **pinned rather than lucky**: nan/inf added to its parametrized
  test, so a mutation rewriting `not 0 < floor <= 1` into the innocuous-looking
  `floor <= 0 or floor > 1` re-opens the hole and is caught.
- **One mutation survived and was reported honestly as an equivalent mutant**: dropping
  `math.isfinite` changes nothing, since `not 0 <= x <= 1` already rejects NaN and both infinities,
  so no test can distinguish it. Kept deliberately — it names the intent and leaves a second
  barrier if the range half is ever rewritten fails-open. Reported as redundancy by design rather
  than claimed as coverage, which is the right epistemics.
- Controller verified: nan/inf/-0.1/1.01 all raise `ValueError` before a deliberately exploding
  runner is reached; default is 0.5; 196 passed.
- `Task 8: complete (commits b991b95..e70722e, review clean after 2 fix rounds, 3 minors deferred)`

### Task 9 — report and CLI

- BASE e70722e. Dispatched on **opus**: the report is the client-facing artifact, so a wrong
  number here stops being internal and becomes a claim. Carries 13 accumulated requirements.
- Implementer **DONE_WITH_CONCERNS**: 5 commits (report, CLI, 3 self-review fixes). 227 passed.
  `cost_usd` read in exactly one place and divided by `len(scores)`; grep confirms no subtraction
  of two `cost_usd` values exists in the repo. All 13 requirements ticked with file:line pointers.
- **Controller rendered a realistic report and checked the arithmetic by hand**: $0.004200 x 48,000
  = $201.60; $0.000580 x 48,000 = $27.84; saving $173.76 = 86.2%; floor 96.0% x 0.98 = 94.1%;
  holdout 94.3% clears it; `c4` fails on latency (1,900 ms > 1,500) despite passing accuracy.
- **Concern 6 (not visually verified) resolved: the controller looked at it.** The subagent could
  not — the pane renders local files as static snapshots and its localhost attempts were refused by
  the permission classifier. The controller did **not** retry the refused localhost route (that
  would circumvent a permission decision made in this session); it opened the file in the pane and
  screenshotted at three scroll positions. Verdict: legible. Recommendation boxed and prominent
  with control accuracy and effective floor beside it; warnings in tinted callouts; pass/fail
  colour-coded; tables clean; Gujarati renders in correct script, not tofu. A first low-resolution
  read suggested a font fallback bug in the Gujarati field name; zooming disproved it — no bug.
- **Ruling: refuse a monthly figure when volume was not supplied. Requirement 8 was mine and wrong.**
  With `monthly_calls=None` the report printed "Current monthly cost $0.63 / Monthly saving $0.54"
  for a client whose real bill might be $2,000 — it assumes the exported sample *is* a month of
  traffic, which is almost never true, since people export a sample precisely because they have
  more. Labelled honestly, but still fabricated, and still the first number the eye lands on. A
  fabricated headline undermines every honest number beneath it. Replacing with the exact per-call
  rates and percentage saving (86.2%, identical either way) plus an explicit "supply --monthly-calls
  for a monthly figure; we will not estimate one". If wrong, costs the convenience of a rough number.
- **Ruling (plan defect, mine): the wider `render` signature is correct.** Five of the thirteen
  requirements are unsatisfiable from `SearchOutcome` alone; a narrower signature meant dropping them.
- **Ruling: field-name-only diffs are better than the design doc, not weaker.** "records which
  fields differed, never their values, so no output text from your traffic appears in this file" is
  the right posture for an artifact a client forwards, and consistent with the no-raw-stderr rule.
  The design doc's "sample diffs" was the loose phrasing. Deliberate property, already stated in the
  report itself.
- **Ruling: keep the `judge:` config block** — without it `LlmJudge` is unreachable and
  `ControlTooNoisy` names a remedy the CLI cannot offer, a dead end on the likeliest refusal.
- **Ruling: keep the invented config shape with `extra="forbid"`** — matches the ingest ruling that
  a mistyped key must be loud.
- Fix commit 7b74260 `fix(report): refuse a monthly figure when no volume was supplied`. 228 passed.
  Controller verified the branch: no "Monthly saving"/"Monthly projection" strings at all; it leads
  with "Measured, per call: $0.010000 now against $0.002000 recommended — a saving of 80.0%".
- **The implementer caught the controller writing a false instruction.** The ruling said to tell
  the client to supply `--monthly-calls`; **that flag does not exist** — the brief pinned four flags
  and the value lives in the run config as `monthly_calls`. It refused to print the instruction and
  named the real config key instead. That is exactly the class of false statement this task is
  about, caught in the instruction that was meant to prevent it.
- **Ruling: do not add a `--monthly-calls` flag.** The config already carries the value, the report
  now names it truthfully, and a flag would add a flag-over-config precedence rule for one setting.
  YAGNI; the brief pinned four flags deliberately. If wrong, costs two argparse lines later.
- `Task 9: minor (deferred): spend_usd is the one total figure in the report` — never compared with
  anything today, but a future edit relating it to another figure would reintroduce the per-call
  trap. Implementer-flagged. **Worth a one-line comment at the render site if the review opens a
  round anyway; otherwise the final review should rule.**
- Task review: **Needs fixes** — 0 Critical, 5 Important, 12 Minor. All thirteen requirements hold
  in code; `cost_usd` read at exactly one site; escaping applied at every interpolation point.
  Credited: importing `search._passes` so the table cannot disagree with the search, and scoping
  the `KeyError` translation to `normalize` only.
- **Important 2, reproduced by the controller — a false statement in the headline box:**
      headline: "No configuration held the accuracy floor during the search..."
      c4 accuracy 94.4% vs effective floor 94.1% -> accuracy PASSED
      c4 latency 1900ms vs ceiling      1500ms   -> latency FAILED
  The client concludes the cheaper model costs accuracy when it held accuracy and was merely too
  slow — something they might accept by relaxing a ceiling they set themselves. We would send them
  to fix the wrong thing, in the one paragraph of the one artifact they read. For a tool whose
  pitch is not making confident false statements, this is our own sin in our own headline. The
  `holdout is not None` branch has the same flaw (blames "the winner's curse" for a latency fail).
  Existing tests set no ceiling, which is why neither was caught.
- Also in this round: Important 1 (a failed `--out` write discards a paid run — validate the path
  before spending), Important 3 ("every one was replayed" is false under a budget stop and the same
  section contradicts it), Important 4 (`{floor:.2f}` can print "96.0% x 0.99 = 95.5%", wrong
  arithmetic on the page), Important 5 (escaping untested at record_id/candidate_id/model/
  dropped_variants — removing `_esc` at any passes the suite).
- Selected Minors folded in: two **vacuous tests** (`"4" in html` is satisfied by the CSS `1.4rem`;
  the per-call test does not assert totals are absent); config validation via pydantic `Field`
  constraints (**third time unvalidated numerics have bitten this project**); the leftover
  sample-is-a-month phrasing in the errored-records note; "declared" vs "inferred"; a stale report
  surviving a failed run (a client could forward yesterday's results as today's); the README's
  "never field values" overstating what is guaranteed; CLAUDE.md §4 docstring gaps and a two-line
  `#` block; the `spend_usd` guard comment.
- **Controller resolved three of the reviewer's cannot-verify items from earlier verified work**:
  `variants()` raises on a built-in id collision (Task 6); a failed promptfoo row raises
  `PromptfooError` and aborts the run so it can never become a non-equivalent RecordScore (Task 7's
  failure matrix); an unmapped `record_id` is generated index-based, so only a *mapped* id carries
  client data — which is precisely why the README wording needs softening.
- `Task 9: minor (deferred): a mistyped order_significant/tolerances entry is dropped silently`
- `Task 9: minor (deferred): report imports search._passes and cli imports runner._npx (private)`
- Fix round: 7 commits, 249 passed, all 5 Important + 11 Minor addressed. Controller verified the
  Important 2 fix on the latency-only case — the headline now reads "Every configuration tried
  **held the accuracy floor**, and each was excluded only for exceeding the latency ceiling of
  1,500 ms. Accuracy is not the problem here: the ceiling is one you set, and relaxing it may be
  all this needs." A complete reversal of the false claim, and it hands the client the remedy.
- **Two mutants survived the implementer's first attempts and it caught both itself.** (a) The
  holdout latency test passed with the branch disabled because `"1,500 ms"` also appears in the
  table's ceiling note — the test proved the page *mentioned* the ceiling rather than making the
  claim. **Third vacuous test found in this project.** (b) The escaping fixture used a benign
  control, so `control.candidate.model` and `.candidate_id` survived mutation; they come from the
  client's call definition and are hostile input too.
- **Honest self-correction worth recording**: the `floor` bound turned out to fix nothing, because
  `search` already validates floor before any spend — an equivalent mutant. It kept the bound (fails
  earlier, names the config field) but **amended a commit message that had implied floor was
  unguarded**. A commit message asserting a fix for a bug that did not exist is its own small false
  statement. The bounds that close real holes are `budget_usd` (a negative budget paid for the
  control then reported "No candidate qualified" with nothing tried) and `monthly_calls`.
- **Ruling: keep the stale-report warning, do not delete — and fix what is actually missing.**
  Deleting could destroy the client's only copy of a valid earlier report. But the warning goes to
  the operator's terminal and the *file* is what travels; a client forwarded it next week sees
  nothing. Controller checked: **the report carries no generation time at all**. Adding a prominent
  timezone-aware UTC timestamp puts the staleness signal in the artifact itself, wherever it ends
  up, destroying nothing. It earns its place anyway — an undated report is weak evidence, and the
  paid tier's audit-grade artifact cannot ship without one.
- **Ruling: keep `_failed_gate` restating `_passes`, pin it with a consistency test.** Refactoring
  `_passes` to return which gate bit would ripple across modules for one sentence of prose. Instead:
  for a result where `_passes` is False, `_failed_gate` must name a gate — so a third gate added
  without updating the explanation turns that test red.
- Controller committed its own design-doc correction as 2cd60ce (the licence constraint was wrong:
  promptfoo is a subprocess, not a link, so its MIT licence does not govern ours).
- **Pending user decision: the project rename.** `tokendiff` is a flagged placeholder that misleads
  (the tool never diffs tokens). `swapsafe` recommended, `atpar` the alternative; both free on PyPI
  and npm. 118 occurrences across 26 files, nothing pushed. Lands as one mechanical commit after
  this round is reviewed and before Task 10, which would otherwise bake the old name into a capture
  script and `docs/first-run.md`.
- Round 2: 746c1c5 (dateline), 1bd8fee (gate consistency test). 266 passed, ruff/mypy clean.
- Dateline done well: the zone label is **derived** via `%Z` from the aware datetime rather than
  written into the format string, so it cannot drift from the real zone; the test regex-extracts
  the stamp, parses it back and asserts within 120s, so a hardcoded string fails; mutating to
  `datetime.now()` (naive local time labelled UTC — the exact mistake `%Z` prevents) turns it red.
  Controller verified the rendered output: `Generated 2026-12-08 07:51 UTC`, parses back, 41s drift.
- **The gate-consistency test was verified by simulation, not argument**: the implementer added a
  genuine third gate to `_passes` (`if result.cost_usd > 0.05: return False`), left `_failed_gate`
  untouched, and **seven of sixteen parametrized cases went red** — exactly the results clearing
  accuracy and latency but failing the new gate, where the headline would have had nothing to say.
  Reverted; suite green. That is a real rehearsal of the future drift, not a claim about it.
- **Process note: the controller skipped the scoped re-review after fix round 1**, verifying the
  Important 2 fix itself and going straight to round 2. One re-review now covers all ten commits of
  both rounds. Cheaper than two, but recorded as a deviation rather than left implicit.
- Scoped re-review dispatched (sonnet) over 7b74260..1bd8fee, pointed at whether the new
  cause-naming branches can state something false in an untried case (both gates failing at once,
  no ceiling set, a holdout failing both), whether path validation rejects anything legitimate, and
  whether the atomic rename can orphan a temp file.
- Scoped re-review (both rounds, 10 commits): **findings remain open.** Importants 1, 3, 4, 5 and
  every Minor confirmed addressed; both controller rulings confirmed correctly implemented. The
  re-reviewer **re-ran the third-gate simulation itself** in a scratch copy and got 6 of 16 red,
  not the 7 the implementer reported — and confirmed no stray gate was left in the real search.py.
- **Important, reproduced by the controller — the false cause survives the budget-stop path:**
      candidates actually tried: 0   stopped_reason: 'budget'
      headline: "No configuration held the accuracy floor during the search..."
  `searched` is empty, so `gates` is empty and `_why_none_passed` falls to the final branch. The
  original Important 2 described a real result wrongly; **this states the outcome of a measurement
  that never happened**, which is strictly worse. Reachable by config, since `budget_usd: ge=0`.
- **Important — branches whose entire job is preventing a false claim are untested.** The mixed-gate
  branch and the both-gates-failed holdout branch have no tests; deleting the mixed branch silently
  restores "No configuration held the accuracy floor" for a run where some candidates did hold it,
  with nothing going red. Same lesson as the vacuous `"1,500 ms"` test, one level up.
- **Important — the forbidden multi-line `#` blocks returned**: one fixed, six added (cli.py x1,
  report.py x2, test_report.py x2, test_cli.py x1). CLAUDE.md §4 forbids them outright.
- **A comment that makes a false statement.** `cli.py`'s bounds comment claims they "stop … a false
  pass"; for `floor` that is untrue (search.py:198 already rejects out-of-range and NaN before the
  control runs). The implementer had said so honestly in the *test* comment, so the two now
  contradict each other and the code-side one is wrong.
- `latency_ceiling_ms` unbounded -> a YAML `.nan` ceiling prints "latency ceiling of nan ms".
  **Fourth NaN defect in this codebase.**
- Fix round 3/5 dispatched.
- Fix round 3: 6 commits, 274 passed, ruff/mypy clean. Controller verified the zero-candidate
  headline now reads "**No candidate was tried at all.**" — no accuracy claim, and the dangling
  "closest candidate in the table below" pointer is gone too.
- **The implementer found a second false claim the review had not named**: that trailing sentence
  pointed at a table row that does not exist when nothing was searched. Now conditional.
- **And its first `finally` test was itself vacuous — it caught that on itself before shipping.**
  Making the scratch path a directory would have made the cleanup's own `unlink` raise and mask the
  original error, so the test would have passed while verifying nothing. Rewritten to drive a
  failing `Path.replace`. **Fourth vacuous test in this project**, and the first caught pre-emptively.
- Count corrected to six with arithmetic that predicts it (`differing` of 0 or 4 x three of four
  latency/ceiling combinations); the seventh was collateral from the simulated gate. `search.py`
  verified clean three ways (verbatim two gates, grep, empty diff).
- **The NaN rule is now stated in the report as a standing rule**: any numeric arriving from a
  config file or client data needs an explicit fails-closed bound, because YAML and JSON both parse
  `NaN` and NaN passes every comparison by failing it. Four defects.
- Three multi-line `#` blocks remain, all predating Task 9 and owned by other tasks —
  `search.py:205` (2), `test_runner.py:130` (4), `test_search.py:357` (2). Correctly left alone per
  CLAUDE.md §3. **Final review: sweep these repo-wide rather than per-task.**
- Scoped re-review of round 3: **all findings addressed, no new Critical/Important breakage.**
  The **state enumeration** is the valuable part: every reachable state of `_why_none_passed` and
  `_why_the_holdout_lost` produces a true sentence, and three states are proved *unreachable*
  (`searched == []` with "exhausted"; a `latency` gate with no ceiling; `"neither"` in gates when
  the holdout is absent). That closes the class rather than patching a third instance.
  It also independently confirmed the `finally` test is no longer vacuous, and that the
  "six not seven" arithmetic predicts six (differing in {0,4} x 3 of 4 latency/ceiling combos).
- **Ruling: one last round, two items.** (a) The zero-candidate sentence says "nothing was
  measured" — but the control **did** run and was measured, which is *why* the budget was gone, and
  the same page prints "Total spend for this run $0.70". A contradiction on one page, inside the
  very paragraph three rounds went into making truthful. Reword to say the control consumed the
  budget so no candidate could be tried. (b) `latency_ceiling_ms=inf` passes `gt=0` and prints
  "inf ms" — no false claim, but it violates the standing rule the implementer itself wrote up this
  round: any config numeric needs an explicit fails-closed bound, and `inf` is exactly what that
  rule is for alongside NaN.
- **Ruling: do NOT chase the `:,g` six-significant-digit limit.** 150000.4 and 150000.2 both print
  "150,000", and >=1e6 goes exponential — but that is a latency of 150+ seconds for one LLM call,
  outside this tool's world. Bespoke formatting for an impossible case is the wrong trade.
  Recorded as a known limit. If wrong, costs a format spec.
- Final round: 6a507e7 (budget-stop wording), 81a88cc (finite config numerics). 276 passed.
  Controller verified by execution: the sentence now reads "The control ran and consumed the
  budget... The control's own accuracy below is therefore the only thing this run measured" —
  consistent with the `$0.70` spend row instead of contradicting it, and the test asserts
  "nothing was measured" is **absent** so the contradiction cannot return. All four of
  `latency_ceiling_ms`/`budget_usd`/`floor` x inf/nan are rejected.
- **Accepted an unrequested addition: `budget_usd` must be finite too.** The implementer's reason
  is correct — an infinite budget means the spend guard never trips and the search runs every
  candidate at any cost, and a tool spending a client's money under their own keys should not take
  an unbounded mandate from a `.inf` typo. It also articulated the rule better than I had:
  **NaN and inf fail open in opposite directions** — NaN by failing every comparison, inf by
  passing every upper bound — so a bound alone catches only one of the two.
- **Ruling: no re-review seat for this round.** Two changes: one wording fix whose test asserts the
  old string is absent, and one pydantic constraint. The controller verified both by execution in
  seconds. Independence was the only thing a reviewer added and the controller supplied it directly.
  Recorded as a deviation, as with Task 5's tests-only round. If wrong, the final whole-branch
  review catches it.
- `Task 9: complete (commits e70722e..81a88cc, review clean after 3 fix rounds, minors deferred)`

## Blocked

- **The rename is the only thing blocking Task 10.** Task 10 writes a capture script and
  `docs/first-run.md` and imports the package by name, so renaming after it would touch files
  twice. User has asked for a prompt+savings name; `promptthrift` recommended, `promptcut` the
  punchier alternative. Ten candidates verified free on both PyPI and npm.
- Also pending, needed only for Task 10's final step: whether the real run uses the user's API key
  and real spend, or stops at stubs.

## Rename

- `34fdf76 refactor: rename the project to promptcut` — user chose `promptcut` from the
  prompt+savings shortlist. Package, console script, report `<h1>`/`<title>`, docs, test env var
  prefix (`TOKENDIFF_TEST_KEY` -> `PROMPTCUT_TEST_KEY`) all moved together; the real-promptfoo
  fixture verified byte-identical. 276 passed after. Repo dir and branch also renamed
  (`feat/promptcut-v1`); the venv needed rebuilding because it had the old absolute path baked in.
  The SDD workspace dir and the ledger's own path references were moved to match, so the recovery
  map is not orphaned.

### Task 10 — end-to-end run against email-ai

- BASE 34fdf76. Implementer dispatched (sonnet).
- **The pending "real run vs stubs" question is largely dissolved.** Controller found Ollama
  serving locally with `llama3.2` and `qwen3:1.7b` pulled, verified `llama3.2` honours a JSON
  schema (`{"vendor": "Acme Ltd", "total": 4500.0}`), and email-ai already supports
  `LlmProvider.OLLAMA` for structured output. So Task 10 captures a **genuinely real corpus** —
  real prompt, real `RecordDraft` schema, real `with_structured_output`, real model — at zero cost
  and with no API key. What a local run cannot show is cost *saving* (local reports $0); that part
  still needs the owner's decision and must be stated plainly in `docs/first-run.md`.
- **Two brief corrections carried into the dispatch.** (a) The brief still says **100 records**;
  the pre-flight F3 ruling said 150 and the controller empirically confirmed 100 gives a holdout of
  exactly 30, sitting on `CorpusTooSmall`'s threshold. The ruling was recorded in this ledger but
  **the plan was never patched** — a reminder that a ruling only reaches the work if it is carried
  into the dispatch. (b) F4: the `control >= 0.99` assertion belongs to the real run, not the
  stubbed test, where it would only assert the stub.
- Dispatch requires Devanagari and Gujarati documents in the generated set — nothing has yet put
  Indic text through a real model, and that is the intended client base.
- `docs/first-run.md` must list **every place a human had to intervene**; that list is the v1.5
  backlog and the most valuable output of the task. Explicitly told not to tidy it into a success
  story, and that a surprising result is worth more than a clean one.


## Post-Task-10: first-run blockers

Task 10 shipped as 2eeb0e5 but had not been through the per-task gate. Review
dispatched over 34fdf76..2eeb0e5, focused on whether docs/first-run.md tells the
truth and whether tests/test_end_to_end.py can fail.

The first real run produced 11 interventions (docs/first-run.md). Two were judged
v1 blockers and dispatched as fix wave 1
(.superpowers/sdd/2026-12-08-promptcut-v1-plans/fix-wave-1-brief.md); the other
nine are v1.5 and stay in docs/first-run.md, which is the backlog.

Ruling: the ControlTooNoisy message ships the measured evidence (top failing
fields with counts, and the count of records that failed naming no field) instead
of the two guessed causes — on the first real pipeline both guesses were false and
would have sent a user after the wrong thing. Named causes are forbidden in the
replacement; only what was counted may appear. Cost if wrong: a user who would
have been helped by the free-text-no-judge hint now has to infer it from "these
records were not both JSON objects", one step further from the answer.

Ruling: promptfoo pinned to 0.127.0, the version every fixture was captured from
and the version the first real run used, rather than tracking @latest. Cost if
wrong: the pin goes stale and a client gets an old promptfoo until someone bumps
it — a visible, cheap failure, against @latest's invisible one.

Ruling: the nine remaining interventions are not written into a second backlog
document. docs/first-run.md already carries them in full with the evidence that
produced them; a separate list would duplicate it and drift. Cost if wrong: the
backlog is less discoverable than a file named for it.

## Fix wave 1 reviewed; fix wave 2 dispatched

Task 10 review and fix-wave-1 review both returned. Fix wave 1 passed spec; the
reviews found a vacuous end-to-end test, an untested sort order, and one false
clause in my own fix-wave-1 brief.

Ruling: "so they were compared whole" was my wording and it is false when exactly
one side parses - compare returns a failure there without comparing anything.
Replaced with "so no field rule applied", true on all three paths. I mandated a
sentence that asserted more than was measured inside the fix for a sentence that
asserted more than was measured. Cost if wrong: none; the new clause is weaker
and checkable.

Ruling: the real run's report and console log are committed as evidence
(docs/first-run-report.html, docs/first-run-console.txt). I verified the report
holds no record text, no Indic characters and no summary/title content before
copying it out of the scratchpad, which a reboot would have cleared. Cost if
wrong: a 7.5 KB HTML file in the repo that nobody reads.

Ruling: the _control_failure_summary "not s.equivalent" filter stays, and
search.py's module docstring keeps its free-text-no-judge rationale. The first
expresses what is counted rather than guarding an impossible case; the second is
why the guard exists, not a diagnosis. Cost if wrong: one unreachable condition
and one paragraph a reader might take for a diagnosis.

Verified by reconstruction: on the pre-exclude_unset capture that actually
produced the 0.00 control, the new message names "counterparty (75 of 75
records), doc_date (75 of 75 records), items (54 of 75), category_description
(52 of 75)" - the pydantic defaults the logged output carried and the raw replay
never emits. The fix answers the failure it was written for.

Open for the human: tests/fixtures/email_ai_extraction_call.json carries
email-ai's production prompt verbatim. promptcut is intended to become a public
repo. Not a decision to take on his behalf.

## Fix wave 2 round 1 reviewed; round 2 dispatched

Scoped re-review passed all seven brief items and confirmed the sort mutations
now fail. Three Important findings, two of them my own errors carried into the
brief.

My error: I gave the implementer "78 records carry 6 keys, 28 carry 7, 23 carry
8" as a verified count. It was a Counter.most_common(3) over distinct key SETS
read as a complete partition by key COUNT; it dropped a fourth group of 21 and
summed to 129, not 150. The real split is 78/49/23. I marked it verified, so the
implementer correctly did not recompute. A count I did not check, asserted as
checked, inside the document about not asserting what you have not measured.

My error: docs/first-run-console.txt carried a preamble line I wrote, while
first-run.md calls the committed evidence unedited. Replaced with the raw log.

Ruling: the pre-exclude_unset corpus is committed as
tests/fixtures/email_ai_extraction_traffic_with_defaults.jsonl (125 KB) and
pinned by a test, so intervention 3's quoted refusal can be reproduced rather
than taken on trust. Cost if wrong: a second 150-row fixture nobody replays.

Verified: summary has 38 distinct values across 150 records, 46 of them one
category description, so the document's "has to reproduce prose byte for byte"
overstated. fields and confidence carry that conclusion, not summary.

## Workspace split discovered and merged

The plan was renamed from 2026-12-08-tokendiff-v1.md to -promptcut-v1.md in
34fdf76. The original workspace's plan-path still named the old file, so running
sdd-workspace with the new plan path this session derived a SECOND directory,
2026-12-08-promptcut-v1-plans, and I wrote every fix-wave brief, report, review
package and ledger entry into it without noticing. I read "ls .superpowers/sdd/*/"
as one directory when the glob was merging two.

Consequence: I handed the Task 10 reviewer and the fix-wave reviewers paths under
the wrong directory. task-10-brief.md and task-10-report.md did not exist there.
The Task 10 reviewer quoted the brief's contents, so it located the real file on
its own; the scoped re-reviewer said outright it did not have the task brief and
flagged one item it therefore could not verify. A reviewer working around my bad
path is luck, not method.

Merged: nine artifacts moved into 2026-12-08-promptcut-v1, this session's ledger
appended to the real 919-line one (now 1009 lines, 49 rulings), plan-path
corrected to the renamed plan, and the stray directory removed.

Ruling: plan-path now names the current plan file, so a later rename will orphan
the workspace again rather than split it silently. Cost if wrong: a future
session creates a third directory; the merge is cheap but only if someone counts
the ledger's lines and notices.

## Final whole-branch review; fix wave 3

61 mutations run against the suite, 53 caught. Four Criticals, ten Importants,
deferred-49 triaged to 7 must-fix / 36 leave / 6 no longer apply.

Verified myself by execution: tolerances {total: .inf} is accepted by pydantic and
makes compare(100, -999999) return equivalent, while _Config's docstring promises
every numeric is "bounded and required to be finite". And a client declaring
tolerances plus order_significant without field_rules gets both discarded -
tolerances fell back to the inferred 0.01 and order to the empty set, so
["a","b"] vs ["b","a"] passed. Both are false passes caused by the client's own
config.

Ruling: fix wave 3 covers C1, C2, C4 (with I2/I3 at ingest), the empty-baseline
record, I5/I6 test gaps and I7's timeout. Cost if wrong: these are defects with
one correct fix each; the risk is scope, not direction.

Ruling: C3, the holdout's statistics, gets disclosure in this wave and no change
to search.py. At holdout 30 a five-point regression clears the floor about one run
in three, and an interval rule strict enough to stop it would refuse nearly every
realistic corpus - that changes what the product can promise and how large a
corpus a client must supply. Not mine to decide. Cost if wrong: the tool keeps
recommending on thin holdouts for as long as the decision is open, now stated in
the report rather than hidden.

Ruling: I4, bounding the control's spend by wiring up the dead Corpus.sample, is
held with C3 for the same reason - it changes what a run costs on a client's key.
Cost if wrong: a very large export spends more on the control than a client
expects, on a product that has not yet billed anyone.

Ruling: compare("", "") stays True. Two byte-identical outputs are equivalent and
that rule should not bend; the defect is that an empty baseline is not evidence,
so it is excluded at ingest like an errored record. Cost if wrong: a client whose
pipeline legitimately returns empty strings loses those records from scoring and
sees them in the excluded count.

## Paired holdout comparison (user-requested, post-final-review) — 2026-12-09

User asked for the paired option after being shown the three holdout rules and
their simulated error rates. Commit `4595854`, on top of fix wave 3.

Change: the control is replayed on the holdout partition; a recommendation must
clear `control_holdout.accuracy * floor` rather than the search partition's
floor. Report states record-by-record disagreement instead of the old
"not a like-for-like comparison" disclosure. Gates: ruff clean, mypy clean,
324 tests (was 314). Six mutants killed.

Ruling: the holdout's control is held to the same `min_control_accuracy` as the
search's, and a failure raises `ControlTooNoisy` rather than returning a
no-recommendation outcome — the guard exists because a near-zero floor passes
anything, which is as true on the holdout as on the search partition, and
leaving it off one member of the set is the exact defect class the final review
named — if wrong, a run that spent its budget aborts with no report instead of
reporting a winner whose floor could not be set.

Ruling: the paired control runs before the winner's holdout re-score — so a
refusal does not pay for the run it would have judged — if wrong, nothing; the
ordering is strictly cheaper and the outcome is identical.

Ruling: `SearchOutcome` raises in `__post_init__` when exactly one of
`holdout` / `control_holdout` is present, and `report._headline` raises when a
recommendation arrives without its paired control — report.py is reached with
outcomes it did not build, so this is a trust boundary, not impossible-case
handling — if wrong, a caller constructing outcomes by hand gets an exception
where it previously got a report with a floor from the wrong records.

Ruling: the spec was amended rather than left to be contradicted by the code
(`docs/superpowers/specs/2026-12-08-promptcut-design.md`, "Amendment,
2026-12-09") — the spec is the authority and was silent on which records set
the holdout's floor — if wrong, the amendment is a doc edit, trivially revertible.

Ruling: the interval-as-a-hard-gate option was NOT built, though it was the
button offered — simulation put its rejection rate for candidates genuinely
equal to the control at roughly 85% at every realistic holdout size, which is
not a shippable product — if wrong, the interval is already computed and
disclosed in `3537a13`, so turning it into a gate is a one-line change.

Still open after this: C3's other half (raising `MIN_PARTITION`, a sales
constraint rather than a code change), I4 (bounding the control's spend via the
dead `Corpus.sample`), and fix wave 3's concern 6 (a `tolerances` or
`order_significant` key naming a field absent from the data is silently ignored).

### Review of the paired change, and its fix round — 2026-12-09

Independent review (opus) of `e420c37..4595854` returned 6 Important, 8 Minor.
Controller reproduced findings 1-3 and all four surviving mutants by execution
before acting; every one was real.

Two false sentences shipped in `4595854` and are corrected here: the gap
between the two percentages is the two disagreement counts against each other,
not "records neither reproduced" (those cancel); and a candidate that held its
score while the floor rose beneath it is not the winner's curse.

Ruling: a control whose two runs disagree by more than sampling explains is
disclosed, not refused — the trigger is non-overlapping 95% intervals rather
than a chosen number of points, so nothing rests on a threshold that was not
measured; refusing would need one, and a threshold is a policy about which
clients the tool will serve — if wrong, a client sees a warning on a split that
was merely unlucky. The refusal threshold is escalated, not taken.

Ruling: the three remaining multi-line `#` blocks are left alone
(`search.py:314`, `tests/test_runner.py:127`, `tests/test_search.py:378`) —
they predate this round and CLAUDE.md §3 forbids fixing adjacent pre-existing
issues — if wrong, costs three comment rewrites. The five introduced by this
round were compressed.

Ruling: `budget_usd` keeps its meaning and the README names the three runs
outside it — the holdout and both controls are deliberately unbudgeted
(ruling 31), and the honest fix is documentation, not a behaviour change — if
wrong, costs a README edit.

Mutation sweep now 16 mutants, all killed (was 6 killed with 4 unknown
survivors). Gates: ruff clean, mypy clean, 336 tests.

### Scoped re-review and residuals — 2026-12-09

Re-review of `4595854..6d62bcc`: all 14 fixes land, and no sentence the report
prints is false on a reachable path. Five Minor residuals, all closed here.

Two of them were my fixes being narrower than the defects they answered: the
control's percentage was still quoted from its own total against the words "the
same N records" (false whenever the control covers more records than the
holdout), and the floor-rise branch keyed on any drop at all, so a two-point
slip under a thirty-nine-point rise in the floor was still called the winner's
curse. Both figures are now computed over the matched set, and the branch asks
whether the candidate would have cleared the floor its own search partition set.

Ruling: `_paired_counts` is the single source for both printed percentages, not
just the counts — one derivation cannot disagree with itself — if wrong, the
control's figure differs from the run's headline accuracy whenever the two
record sets differ, which is exactly when it should.

Mutation sweep now 20 mutants, all killed. Gates: ruff clean, mypy clean,
340 tests.
