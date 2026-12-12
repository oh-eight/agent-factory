---
name: spec-task
description: Build phase of the engine behind /intake and /intake-oss. Turns a ticket's context into a verifier-safe spec, has that spec independently checked and critiqued, then builds, tests, security-reviews, UX-checks, mutation-audits and burn-in tests the change on a pushed branch, ready for adversarial review. Invoked by `/intake` or `/intake-oss` through `prepare` with a ticket key; run by name only to debug one round (`spec-task KEY`).
argument-hint: "<KEY>"
metadata:
  tags: [factory, engine, spec, build, qa, security]
---

# Spec task

One round of spec, build and break-it-yourself for ticket KEY. The input is
the state directory `prepare` left behind (`intake.md`, `sources/`,
`context.md`, cartography). The output is a pushed branch, `spec.md` with
every claim `built`, and `build/round-N/*`, which the verifiers and the PR
body read later. The skill names no vendor tool; it asks the profile for
capabilities (`../pipeline/references/capabilities.md`).

Read before acting: `../pipeline/references/spec-format.md` (the spec shape
and its lint), `references/build-findings.md`, `references/check-results.md`, `governor.md` (models, budgets, `costs.json`), `gates.md`,
`harness.md`, `state-schema.md`. Mechanical work is done by the scripts in
`../pipeline/scripts/` (`python3`, standard library only); run them
instead of redoing their work by hand.

## Setup

```bash
FACTORY_HOME="${FACTORY_HOME:-$HOME/.factory}"
RUN="$FACTORY_HOME/<KEY>"            # must exist with status.json, intake.md, context.md
N=$(jq .round "$RUN/status.json")    # round
B="$RUN/build/round-$N"; mkdir -p "$B/shots" "$B/mutants" "$RUN/history"
LANE=$(jq -r '.lane // "spec"' "$RUN/status.json")   # fix → "Fix lane" below
LIGHT=$(jq -r '.light == true' "$RUN/status.json")   # true → references/light-path.md
```

`LIGHT=true` changes steps 2, 3, 5, 6, 7 and 8 as `references/light-path.md`
says; read it before step 2 and follow its row at each of those steps.

- `SKILL_DIR` is the directory holding this file. Role files are
  `$SKILL_DIR/agents/<role>.md`; the spec format is
  `$SKILL_DIR/../pipeline/references/spec-format.md`; the scripts are
  `SCRIPTS="$SKILL_DIR/../pipeline/scripts"`.
- Load `config.json` with defaults (`config-schema.md`), `profile.md`, and
  cartography `$FACTORY_HOME/_repos/<owner>-<repo>.md` from
  `status.repo.remote`. Missing cartography → stop and say `prepare` has
  not run.
- Set `stage: spec`, append `<iso> spec start round=N` to `run.log`.
- Read `status.instructions[]`. Apply what this stage can honour (skip a
  role, an answer to an open decision for the spec-writer, extra gates) and
  append `applied: <text>` to `history[]`.
- Resume rule: every step below names its output file. Skip a step whose
  output exists and is complete; `$B/summary.md` with `outcome: complete`
  means the round is done, return at once.
- `REPO` is `status.repo.path` (expand `$HOME`), `BRANCH` is
  `status.branch.name`, `BASE` is `status.repo.base`. If `REPO` is missing,
  recreate it per `state-schema.md` before anything else.

## Spawning a role

```
Agent(
  subagent_type: "general-purpose",
  model: <table below, overridden by config.models[role]>,
  description: "<role> for <KEY> round <N>",
  prompt: <full text of $SKILL_DIR/agents/<role>.md>
          + "\n\n## Inputs\n" + one `- name: /absolute/path or value` line per input
)
```

| Role | `model` |
|---|---|
| spec-writer, intent-verifier, spec-critic | inherit |
| builder, qa, security, mutation-auditor | opus |
| ux | sonnet |

Before each call: if `status.costs.spawns + 1 > budget.max_agent_spawns`,
stop with the valve return (below). After each call:
`python3 "$SCRIPTS/costs.py" add --run "$RUN" --stage spec --role <role>
--model <model> --started <iso taken before the call>` (appends the
`costs.json` row and bumps `status.costs`).
Subagents inherit nothing; every path is absolute, with `$HOME` expanded.
A role that returns without writing its output file is re-spawned once
with the line "Your output file is missing; write it first", then counted
as a failed pass.

## Workflow

Copy this and track it:

```
- [ ] 1. spec-writer (full, delta or re-spec)
- [ ] 2. intent-verifier ∥ spec-critic → intent-gaps.md, revision pass(es)
- [ ] 3. Spec lint and claim freeze, snapshot to history/
- [ ] 4. Gate `spec` when enabled
- [ ] 5. builder, confirm pushed
- [ ] 6. qa ∥ security ∥ ux
- [ ] 7. Scripted mutants in the background, auditor on survivors, qa kill pass
- [ ] 8. Flake burn-in and the claims' scripted checks, while 7's mutants run
- [ ] 9. Route blocking findings to builder (inner cap), rest to deferred.md
- [ ] 10. Mark claims built, summary.md, stage verify, return
```

### Fix lane (`LANE` is `fix` and N > 1)

The last verification round found only code bugs against a spec that
stands (`adversarial-review` step 7). Nothing is re-specified and nothing
is re-audited; the builder fixes exactly those findings and verification
re-attacks exactly those claims. Track this list instead of the one above:

```
- [ ] a. cp "$RUN/spec.md" "$RUN/history/spec-round-$N.md"
- [ ] b. python3 "$SCRIPTS/report.py" loop-findings --run "$RUN" --round $((N-1)) > "$B/fix-pass-1.md"
- [ ] c. Step 9's loop from pass 1 with that file: builder `mode: fix`, qa `mode: retest`
- [ ] d. security / ux only for a looped finding on a claim of that type
- [ ] e. Step 8 (burn-in of the tests this round added, scripted checks)
- [ ] f. Step 9 for whatever d and e found; passes keep counting from c
- [ ] g. Step 10
```

- b printing nothing means the lane is stale: set `status.lane: spec`,
  `stage: prepare`, return `lane: spec — no looped findings`. Its file
  ends with `## Premise checks` when a claim was sent back two rounds
  running: the builder tests what the last fix assumed before it changes
  code (`agents/builder.md`, step 9).
- c: qa's retest adds one regression test per finding. A non-empty
  `## Disputed` in the builder's report (the finding is the spec's fault
  or needs a decision) ends the lane: write `summary.md` with
  `outcome: rerouted`, move everything in `$B` into `$B/fix-lane/` (so the
  resume rule does not take it for this round's output), set
  `status.lane: spec`, `stage: prepare`, return
  `lane: spec — <finding ids>`. The pipeline sends this same round through
  `prepare`; the commits already pushed stay.
- d: inputs as in step 6, with `diff` = `git diff <head of round N-1>...HEAD`.
- Steps 1, 2, 4, 6 and 7 do not run; write `$B/mutation.md` with
  `skipped: fix lane`.

### 1. spec-writer (foreground)

Inputs: `key`, `round`, `mode`, `intake` (`$RUN/intake.md`), `context`
(`$RUN/context.md`), `sources` (`$RUN/sources/`), `cartography`, `status`
(`$RUN/status.json`), `format` (spec-format.md), `spec` (`$RUN/spec.md`),
`impl_notes` (`$RUN/spec-impl-notes.md`), `instructions` (the applicable
instruction text, or `none`), and in delta mode `previous_verification`
(`$RUN/verification/round-$((N-1)).md`), `previous_gaps`
(`$RUN/build/round-$((N-1))/intent-gaps.md`), `previous_critique`
(`.../spec-critique.md`), `previous_builder` (`.../builder.md`), `notes`
(`$RUN/verification/deferred-findings.md`: low spec gaps earlier rounds recorded
without looping; the writer folds them in now that the spec is open).

- Round 1: `mode: full`. Writes `spec.md` and `spec-impl-notes.md`.
- Round N > 1: `mode: delta`. The writer edits `spec.md` in place from the
  previous verification report and the `## Round N delta` section of
  `context.md`, records a Changelog line, keeps claim ids stable.
- `mode: respec` only when `context.md`'s delta says the approach is wrong
  or more than half the claims failed last round
  (`grep -c '— FAIL' round-$((N-1)).md` against the claim count). Ids
  stay stable where the behaviour is the same.

Output: `$RUN/spec.md`, `$RUN/spec-impl-notes.md`.

### 2. intent-verifier ∥ spec-critic (one message, two Agent calls)

Intent-verifier inputs: `key`, `round`, `intake`, `context`, `sources`,
`previous_checks` (`$RUN/intent/checks-round-$((N-1)).md`, or `none` in
round 1), `output` (`$B/intent-checks.md`). It never receives `spec.md`,
`spec-impl-notes.md` or a `build/` path; do not mention them in its
prompt. Its output is written under `$B`, which it never reads; copy it
out of `build/` as soon as it returns:
`mkdir -p "$RUN/intent" && cp "$B/intent-checks.md" "$RUN/intent/checks-round-$N.md"`.
(For a run that predates this copy, make it from
`build/round-$((N-1))/intent-checks.md` before the spawn.)

Spec-critic inputs: `key`, `round`, `spec`, `cartography`, `format`,
`output` (`$B/spec-critique.md`).

When both files exist, the skill diffs intent checks against claims:

```bash
python3 "$SCRIPTS/spec.py" ic-diff --checks "$B/intent-checks.md" --spec "$RUN/spec.md" \
  --previous "$RUN/build/round-$((N-1))/intent-checks.md"     # N > 1, first run of the round only
# prints the ICs the spec does not cite yet, one per line,
# then "IC-n reworded" for a cited id whose first line changed since last round
```

A reworded id is judged like an uncited one (the citation may mean last
round's check). Re-runs after a revise pass leave out `--previous`.

For every uncited IC, read the check and judge: an existing claim covers
it (record `covered by C<n>`), a `## Non-goals` line covers it, or it is a
GAP. Write `$B/intent-gaps.md`:

```markdown
# Intent gaps: KEY — round N
checks: 9  cited: 2  covered: 5  gaps: 2
| IC | check (first line) | verdict | claim |
|---|---|---|---|
| IC-3 | rejects a non-integer argument | GAP | |
| IC-4 | prints usage with no arguments | covered | C2 |
```

Blocking items: any GAP row, any `### SC-n` under `## Blocking` in the
critique. If there are none, continue to step 3.

Otherwise spawn the spec-writer with `mode: revise` and the extra inputs
`intent_checks`, `intent_gaps`, `critique`. It cites every IC on the
covering claim's `source:` line (or in Non-goals), resolves each Blocking
SC and records the Changelog. Then re-run the `ic-diff` above and check every
Blocking SC id appears in `## Changelog`. Anything still open → one more
revise pass. After two passes, continue; the critique travels with the
spec to the gate and the builder, and open items are listed in
`summary.md` under `## Open`.

Output: `$B/intent-checks.md`, `$B/intent-gaps.md`, `$B/spec-critique.md`.

### 3. Spec lint and snapshot

```bash
S="$RUN/spec.md"
python3 "$SCRIPTS/spec.py" lint "$S"     # one line per problem, exit 1 when any
python3 "$SCRIPTS/spec.py" freeze --run "$RUN" --round "$N"   # N > 1, not in mode respec
```

The lines are listed in `spec-format.md` (`NO CLAIMS`,
`INCOMPLETE C3 missing bounds, check`, `DUPLICATE C3`, `NO HOW TO RUN`,
`SOURCE IN VERIFY <path>`; `FROZEN C12 source "…"` for a claim added
after round 1 that no finding sent back and no instruction asked for).
Any output → spawn the spec-writer
(`mode: revise`, `lint` input holding the output) once; still failing →
fix the mechanical part yourself (never invent a claim, a bound or a
check; delete a claim that is still frozen and name it in a
`## Non-goals` line and in `summary.md` `## Open`) and record it in the
Changelog. Then
`cp "$S" "$RUN/history/spec-round-$N.md"`; the next verification round
compares against this snapshot to find the claims that changed.

Output: `$RUN/history/spec-round-N.md`.

### 4. Gate `spec`

When `spec` is in `config.gates` (or in `status.gates`): follow
`gates.md`. The human sees `$RUN/spec.md` and `$B/spec-critique.md`.
Interactive → `AskUserQuestion` (`go`, `stop`, `other`). Unattended →
`stage: gated`, `pending_gate: spec`, `chat.dm` with both paths and the
resume command, release the lock, exit. The gate does not repeat for the
same round unless `spec.md` changed since (compare with the snapshot).

### 5. builder (foreground)

Inputs: `key`, `round`, `mode: build`, `spec`, `impl_notes`, `context`,
`cartography`, `critique`, `repo`, `branch`, `base`, `previous_report`
(`$RUN/build/round-$((N-1))/builder.md` or `none`), `output`
(`$B/builder.md`).

Afterwards, in `REPO`:

```bash
git fetch origin "$BRANCH" 2>/dev/null
git log "origin/$BRANCH..HEAD" --oneline     # must print nothing
```

Output present but pushes missing → `git push -u origin "$BRANCH"`
yourself, once; still failing → record a `push` gap and continue only when
`status.repo.remote` is empty (a local-only toy), otherwise the valve
return. Record `status.branch.pushed_sha`.

Read `## Decisions needed` and `## Not done`. A non-empty
`## Decisions needed` is the valve condition the pipeline watches for:
write `summary.md` with `outcome: blocked`, leave `stage: spec`, return
with `valve: decision needed — <one line>`. `## Not done` without a
decision → counts as blocking findings for step 9.

`## Spec problems` from the builder go to the spec-writer (`mode: revise`,
input `builder_report`) before step 6 when they make a claim unbuildable
as written; cosmetic ones wait for the next round's delta.

Output: `$B/builder.md`.

### 6. qa ∥ security ∥ ux (one message)

First write the diff the reviewers share:
`git -C "$REPO" diff "$BASE...HEAD" > "$B/diff.patch"` and
`git -C "$REPO" diff --name-only "$BASE...HEAD" > "$B/changed-files.txt"`.

- qa inputs: `key`, `round`, `mode: test`, `spec`, `context`,
  `cartography`, `repo`, `branch`, `base`, `builder_report`,
  `previous_report` (or `none`), `output` (`$B/qa.md`).
- security inputs: `key`, `round`, `spec`, `context`, `cartography`,
  `diff` (`$B/diff.patch`), `repo`, `base`, `output` (`$B/security.md`).
- ux inputs: `key`, `round`, `spec`, `sources`, `context`, `profile`,
  `repo`, `changed_files`, `shots` (`$B/shots/`), `output` (`$B/ux.md`).
  Spawn ux only when `grep -q '^- type: ux' spec.md` or
  `changed-files.txt` matches cartography's frontend patterns (fallback:
  `\.(tsx|jsx|vue|svelte|css|scss|html)$`). Otherwise write `$B/ux.md`
  with one line: `skipped: no ux claims and no frontend files`.

After qa returns, confirm its tests are pushed the same way as step 5.

Output: `$B/qa.md`, `$B/security.md`, `$B/ux.md`.

### 7. Mutation

Skip when `config.mutation` is `false` (write `$B/mutation.md` with
`skipped: config.mutation=false`). Otherwise record
`git -C "$REPO" status --porcelain > /tmp/before.txt`, then, unless
cartography or the profile names a mutation tool, run the mechanical mutants:

```bash
python3 "$SCRIPTS/mutate.py" --repo "$REPO" --since "<since>" \
  --test-cmd "<the `command:` line under qa.md '## Tests run'>" \
  --scratch "$B/mutants" --out "$B/mutants/mutate.json" --md "$B/mutation.md" \
  --key "$KEY" --round "$N" --max 20 --max-minutes 60   # --setup "<install command>" when the tests need one
```

Start it in the background (`run_in_background`, or `&` with its exit code
saved to `$B/mutants/exit`) and do step 8 while it runs: the burn-in of
`qa.md`'s tests, a `fix-flaky` pass, and both `baseline.py` commands. They
use `$REPO` and their own scratch worktree; `mutate.py` uses only its
own, at the head it started from, so neither disturbs the other. Come
back here when it exits. A commit made meanwhile (a `fix-flaky` pass)
changes only tests, which the next round's narrowed mutation covers.
Without background jobs, run step 7 then step 8 as written.

`mutate.json` is rewritten after every mutant. A run that was killed (`problem` starts `incomplete:`) or
hit the time limit resumes when the same command runs again, skipping the mutants already recorded. Resume once.

`<since>`: the base sha in round 1; later the `head` in the newest earlier `build/round-*/mutants/mutate.json`
without a `problem` (none → the base sha), so only lines added since that run are mutated. Each scratch worktree
is a full checkout: the script uses four, or one above 20,000 tracked files; `--jobs <n>` overrides it.

| Exit | Meaning | Next |
|---|---|---|
| 0 | every mutant killed | `mutation.md` is final; no auditor |
| 1 | survivors, written with `- claim: unjudged` | spawn the auditor with `mode: judge`, `mechanical: $B/mutants/mutate.json` |
| 2 | no added line has a mechanical mutant | round 1: spawn the auditor with `mode: full`, `mechanical: none`; later rounds: nothing new to mutate, `mutation.md` is final |
| 3 | no scratch worktree, the tests fail there, a mutant could not be run or applied, or the time limit stopped it (the result is incomplete) | every round: spawn the auditor with `mode: full`; `mechanical: $B/mutants/mutate.json` when it lists mutants that ran (it skips them), else `none`; note the script's `problem` in `summary.md` `## Open` |

Auditor inputs: `key`, `round`, `spec`, `cartography`, `repo`, `base`,
`qa_report`, `scratch` (`$B/mutants/`), `max_mutants: 10`, `output`
(`$B/mutation.md`), `mode`, `mechanical`. In `full` mode it uses the
mutation tool named by cartography or the profile when there is one, else
up to 10 hand mutants in a scratch copy. In `judge` mode it only assigns
each survivor to a claim or marks it equivalent.

Afterwards `git -C "$REPO" status --porcelain | diff - /tmp/before.txt`
must be empty; if not, `git -C "$REPO" checkout -- .` and
`git -C "$REPO" clean -fd -- <paths that appeared>`, and note
`auditor left the tree dirty` in `summary.md` `## Open`. Survivors appear
in `mutation.md` as QA findings; the ones the judge calls equivalent are
gone from it and need no test. If any remain: spawn qa with
`mode: kill-survivors`, `findings: $B/mutation.md`, `output: $B/qa-kill.md`.
Survivors qa reports as real bugs (the mutant is behaviour the spec wants
and the code gets wrong) become blocking findings for step 9.

Output: `$B/mutation.md`, optionally `$B/qa-kill.md`. When `qa-kill.md`
exists, burn in only its tests (step 8, second table) and re-run the first
`baseline.py` command once; nothing else in step 8 is repeated.

### 8. Flake burn-in and scripted checks

Take the test ids from `## Tests added or changed` in `qa.md` (and
`qa-kill.md`). For each, run cartography's single-test command
`config.burn_in_runs` times (default 5), or cartography's flake-check
command once when it names one. A run passes only when the test itself
ran and passed (a JSON reporter's pass count, not the exit code), and a
name filter is a regular expression in most runners: escape
`+ ( ) [ ] ? * . | ^ $` in the test name first (`spec-format.md`, "check").
A test that passes 0 of its runs is a filter problem until a run with the
escaped name shows otherwise. Write `$B/burn-in.md`:

```markdown
# Burn-in: KEY — round N
runs per test: 5   tests: 7   stable: 7   flaky: 0
| test | runs | passes | verdict |
## Findings
### F-N-flake-1  fingerprint: c3-flaky-timeout  blocking: yes
- claim: C3  category: test-gap  severity: medium
- repro: <command> ×5  observed: 3/5 pass  expected: 5/5
```

Any flaky test → spawn qa with `mode: fix-flaky`, `findings: $B/burn-in.md`,
`output: $B/qa-flaky.md`, then re-run the burn-in for the tests it touched
and append a second table. If qa reports the cause is non-deterministic
production code, the finding is routed to the builder in step 9.

Then run every claim's `check:` at the pushed head:

```bash
python3 "$SCRIPTS/baseline.py" --spec "$RUN/spec.md" --repo "$REPO" \
  --out "$B/checks.json" --timeout <verify.check_timeout, default 120> --setup
python3 "$SCRIPTS/baseline.py" --spec "$RUN/spec.md" --repo "$REPO" --setup \
  --red-at "<base sha>" --scratch "$B/red" --out "$RUN/verification/red.json"
```

Read the results as `references/check-results.md` says: a failed check
is a blocking finding for step 9, a wrong, vacuous or slow command goes
to the spec-writer, and a dirty tree is restored first. The verifiers
start from these checks; a claim that cannot pass its own check is not
ready for them.

Output: `$B/burn-in.md`, `$B/checks.json`.

### 9. Route findings

Collect every finding block from `qa.md`, `qa-kill.md`, `security.md`,
`ux.md`, `mutation.md` (survivors not killed), `burn-in.md`, failed
checks from step 8, plus builder `## Not done` rows. Blocking means `blocking: yes`
(`references/build-findings.md`). Non-blocking → append to `$B/deferred.md`:

```markdown
# Deferred: KEY — round N
| finding | from | severity | why deferred | suggested follow-up |
```

Blocking, pass k = 1 … `budget.max_inner_passes`:

1. Write `$B/fix-pass-k.md`: the blocking finding blocks verbatim.
2. Spawn builder `mode: fix`, `findings: $B/fix-pass-k.md`,
   `output: $B/builder-fix-k.md`. Confirm the push as in step 5.
3. Spawn qa `mode: retest`, `findings: $B/fix-pass-k.md`,
   `builder_report: $B/builder-fix-k.md`, `output: $B/qa-retest-k.md`.
   Only qa re-runs after a fix; security and ux findings are closed when
   qa's retest reproduces the fix with a test or the manual repro from
   the finding.
4. Findings still open after the retest carry to pass k+1.

Cap reached with blocking findings open → `summary.md` with
`outcome: blocked`, `## Open` listing them, `stage: spec` unchanged, return
with `valve: inner passes exhausted — <fingerprints>`.

Output: `$B/deferred.md`, `$B/fix-pass-k.md`, `$B/builder-fix-k.md`,
`$B/qa-retest-k.md`.

### 10. Close the round

1. For each claim the builder (and fix passes) report done, change its
   status (`open`, `fail-rK`, or `pass-rK` when a fix changed its code) to
   `- status: built` in `spec.md`. Only claims no builder report of this
   round names keep `pass-rK`. The next verification plan reads the
   builder reports as well, so a claim whose code changed is attacked
   again whatever its status says.
2. Apply `## How to run changes` from the builder reports to `spec.md`
   (the skill edits the spec; roles never do). Add a Changelog line
   `rN: built; How to run: <what changed>`.
3. Write `$B/summary.md`:

```markdown
# Summary: KEY — round N
outcome: complete
branch: <name>  head: <sha>  base: <base>@<sha>
## What was built
<three to eight lines, present tense, no file list>
## Claims
| claim | status | commits | tests |
## How to run changes
## Passes
spec-writer: 2  builder: 1+1  qa: 1+1  inner: 1/3  spawns: 9
## Deferred
<one line per row of deferred.md>
## Open
<critique items carried, gaps recorded, nothing when clean>
```

4. `stage: verify`, `lane: null`, `run.log` line `<iso> spec done round=N
   claims=<n> built=<n> inner=<k>/<max> lane=<spec|fix>`.
5. Return under 30 lines: key, round, claim counts (total, built, by
   type), intent gaps closed, critique items carried, test count and
   suite result, mutation score, burn-in verdict, security verdict,
   inner passes used, head sha, the path of `$B`, and `valve: …` when
   blocked.

## Findings in build reports

Shape, role tokens and the blocking rule: `references/build-findings.md`.

## Harness notes

See `../pipeline/references/harness.md`. Without `Agent`, run the roles
inline in the order above, acting as that role with only its inputs in
mind; write each role's output file before starting the next. The
intent-verifier still must not read `spec.md`: run it before opening the
spec in that session or in a fresh session. Record each inline role with
`costs.py add … --same-session`. Without
`AskUserQuestion`, the gate is a plain question in the reply, then stop.

## Hard rules

- Never call a vendor tool by name; go through the profile.
- Never write outside `$FACTORY_HOME/<KEY>/` and the repository checkout.
  Scratch copies live under `$B/mutants/`, never inside the repository.
- Only the spec-writer and this skill (steps 3 and 10) edit `spec.md`.
  The builder, qa, security, ux and the auditor report spec problems; they
  do not fix them.
- The intent-verifier never sees the spec. The security role never
  executes code or sends requests. QA never changes production code.
- Every branch state the verifiers will see is on `origin/<branch>`.
- Never skip the lint, the gate, the inner-pass cap or the spawn budget.
- The fix lane never edits `spec.md` beyond step 10's status lines; a
  finding that needs the spec changed leaves the lane.
- Tracker comments and transitions belong to `pipeline`; this skill
  writes none.
