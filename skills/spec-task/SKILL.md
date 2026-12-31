---
name: spec-task
description: Build phase of the engine behind /factory. Turns a ticket's context into a verifier-safe spec, has that spec independently checked and critiqued, then builds, tests, security-reviews, UX-checks, mutation-audits and burn-in tests the change on a pushed branch, ready for adversarial review. Invoked by `/factory` or `/factory` through `prepare` with a ticket key; run by name only to debug one round (`spec-task KEY`).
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

Read before acting: `../pipeline/references/spec-format.md` (spec shape and
lint), `references/rigor.md` (rigor tiers and `steps.*` toggles),
`references/waves.md` (in-run wave DAGs and worktree thrift),
`references/build-findings.md`, `references/check-results.md`, `governor.md`
(models, budgets, `costs.json`), `gates.md`, `harness.md`, `state-schema.md`.
Run the scripts in `../pipeline/scripts/` (`python3`, stdlib only) instead of
redoing their work by hand.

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

- `SKILL_DIR` holds this file; roles are `$SKILL_DIR/agents/<role>.md`;
  `SCRIPTS="$SKILL_DIR/../pipeline/scripts"`.
- Load `config.json` (`config-schema.md`), `profile.md`, and cartography
  `$FACTORY_HOME/_repos/<owner>-<repo>.md` (`status.repo.remote`; missing →
  stop and say `prepare` has not run). Resolve `rigor` (`lean`, `standard`,
  `strict`) and `steps.*` per `references/rigor.md`.
- Set `stage: spec`, append `<iso> spec start round=N` to `run.log`. Apply
  `status.instructions[]` (skip a role, decision answers, gates), append
  `applied: <text>` to `history[]` and log each (`decisions.py add --by human`).
- Resume: skip any step whose output file is complete; `$B/summary.md` with
  `outcome: complete` returns at once.
- `REPO` is `status.repo.path` (expand `$HOME`), `BRANCH` is
  `status.branch.name`, `BASE` is `status.repo.base`; recreate a missing
  `REPO` per `state-schema.md`.

## Spawning a role

Resolve isolation per `../pipeline/references/harness.md`: `subagent` (`Agent`
when `agent: yes`), `subsession` (`session.spawn` + `session.wait` when
`agent: no` and `## session` is not `none`), else `same-session` (inline).

```
prompt = <full text of $SKILL_DIR/agents/<role>.md>
         + "\n\n## Inputs\n" + one `- name: /absolute/path or value` line per input
# subagent:   Agent(subagent_type="general-purpose", model=<model>, description="<role> for <KEY> r<N>", prompt=prompt)
# subsession: sid = session.spawn(prompt=prompt, label="<role> for <KEY> r<N>", model=<model>); session.wait(sid)
```

| Role | `model` |
|---|---|
| spec-writer, intent-verifier, spec-critic | inherit |
| builder, qa, security, mutation-auditor | opus |
| ux | sonnet |

Before each `subagent` or `subsession` batch of `k` roles: if
`(status.costs.spawns - baseline_spawns) + k > budget.max_agent_spawns`, stop
with the valve return. After each call: `python3 "$SCRIPTS/costs.py" add --run
"$RUN" --stage spec --role <role> --model <model> --started <iso>` (pass
`--subsession` under `subsession`, `--same-session` when inline; add
`--cost-usd`, `--tokens-in`, `--tokens-out` when reported). Every input path is
absolute (`$HOME` expanded). `spec-writer` and `builder` also get `decide:
python3 "$SCRIPTS/decisions.py" add --run "$RUN" --stage spec --round $N --by
agent --role <role>`; no other role gets it or `decisions.jsonl`. Read-only roles (`spec-writer`, `intent-verifier`,
`spec-critic`, `security`) never create extra worktrees (`references/waves.md`).
Missing output file → retry once (`Agent`, or `session.send` + `session.wait`
under `subsession`) with `"Your output file is missing; write it first"`, then
count a failed pass.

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

### 1. spec-writer (foreground: Agent or session.spawn)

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

Output: `$RUN/spec.md`, `$RUN/spec-impl-notes.md`, and `$RUN/waves.raw.json`
when 2+ disjoint file groups warrant wave execution (`references/waves.md`).

### 2. intent-verifier ∥ spec-critic (parallel: Agent or session.spawn)

Spawn both blind roles in parallel (`Agent` in one message, or two
`session.spawn` calls on the shared checkout before `session.wait`).
Intent-verifier inputs: `key`, `round`, `intake`, `context`, `sources`,
`previous_checks` (`$RUN/intent/checks-round-$((N-1)).md`, or `none` in
round 1), `output` (`$B/intent-checks.md`). Never pass or mention `spec.md`,
`spec-impl-notes.md`, `decisions.jsonl` or any `build/` path; copy its output out at once:
`mkdir -p "$RUN/intent" && cp "$B/intent-checks.md" "$RUN/intent/checks-round-$N.md"`
(backfill from `build/round-$((N-1))/intent-checks.md` if an older run lacks it).

Spec-critic inputs: `key`, `round`, `spec`, `cartography`, `format`,
`waves` (`$RUN/waves.raw.json` or `$RUN/waves.json`, else `none`),
`output` (`$B/spec-critique.md`).

When both files exist, diff intent checks against claims:

```bash
python3 "$SCRIPTS/spec.py" ic-diff --checks "$B/intent-checks.md" --spec "$RUN/spec.md" \
  --previous "$RUN/build/round-$((N-1))/intent-checks.md"     # N > 1, first run only
```

Uncited and `"IC-n reworded"` ids are judged alike (re-runs after `revise`
omit `--previous`): covered by an existing claim (`covered by C<n>`), covered
by `## Non-goals`, or `GAP`. Write `$B/intent-gaps.md`:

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
[ -f "$RUN/waves.raw.json" ] && python3 "$SCRIPTS/waves.py" normalise \
  --in "$RUN/waves.raw.json" --out "$RUN/waves.json" --spec "$S"
```

Lines (`spec-format.md`, `references/waves.md`): `NO CLAIMS`, `INCOMPLETE …`,
`DUPLICATE …`, `NO HOW TO RUN`, `SOURCE IN VERIFY <path>`, `FROZEN C12 source "…"`,
or `waves.py` rules (`OVERLAP`, `MAX_FILES`, `DEFERRED_TESTS`, `CYCLE`, `UNKNOWN_CLAIM`). Any
output → spawn `spec-writer` (`mode: revise`, `lint` input) once; still
failing → fix mechanical formatting only (never invent a claim, bound or
check; delete a still-frozen claim and list it in `## Non-goals` and
`summary.md` `## Open`) and update `## Changelog`. Copy
`cp "$S" "$RUN/history/spec-round-$N.md"` for next round's delta diff.

Output: `$RUN/history/spec-round-N.md`.

### 4. Gate `spec`

When `spec` is in `config.gates` (or in `status.gates`): follow
`gates.md`. The human sees `$RUN/spec.md` and `$B/spec-critique.md`.
Interactive → `AskUserQuestion` (`go`, `stop`, `other`). Unattended →
`stage: gated`, `pending_gate: spec`, `chat.dm` with both paths and the
resume command, release the lock, exit. The gate does not repeat for the
same round unless `spec.md` changed since (compare with the snapshot).

### 5. builder (foreground, or wave DAG per `references/waves.md`)

Inputs: `key`, `round`, `mode: build`, `spec`, `impl_notes`, `context`,
`cartography`, `critique`, `repo`, `branch`, `base`, `package` (`none` for
one package, or the package JSON in wave runs), `previous_report`
(`$RUN/build/round-$((N-1))/builder.md` or `none`), `output`
(`$B/builder.md`, or `$B/builder-<ID>.md` merged into `$B/builder.md`).
When `$RUN/waves.json` has 2+ actionable packages, run the wave loop in
`references/waves.md`: `waves.py next` → `waves.py seed-wave` + parallel
builders on `<branch>-wave-<id>` in `$RUN/waves/wt-<id>` → `waves.py mark
--status done` → once all are `done`, `python3 "$SCRIPTS/waves.py"
consolidate --run "$RUN" --repo "$REPO" --target-branch "$BRANCH" --base
"$BASE" --round "$N"` (exit `0` updates `$BRANCH` for one PR when
`steps.split_pr` is `false` or `split_pr.py` slicing when `true` and prunes
wave worktrees; exit `2` writes `$B/consolidation-conflicts.json` → spawn
`builder` `mode: consolidate` writing `$B/builder-consolidate.md`, counting
toward `budget.max_inner_passes`).

Afterwards, in `REPO`:

```bash
git fetch origin "$BRANCH" 2>/dev/null
git log "origin/$BRANCH..HEAD" --oneline     # must print nothing
```

Output present but pushes missing → `git push -u origin "$BRANCH"` once;
still failing → record a `push` gap and continue only when
`status.repo.remote` is empty (a local-only toy), else return the valve.
Record `status.branch.pushed_sha`.

Read `## Decisions needed` and `## Not done`. Non-empty `## Decisions needed`
trips the valve: write `summary.md` (`outcome: blocked`), keep `stage: spec`,
return `valve: decision needed — <one line>`. `## Not done` without a
decision counts as blocking findings for step 9. `## Spec problems` that make
a claim unbuildable as written go to `spec-writer` (`mode: revise`, input
`builder_report`) before step 6; cosmetic ones wait for next round's delta.

Output: `$B/builder.md`.

### 6. qa ∥ security ∥ ux (parallel: Agent or session.spawn)

First write the shared diff:
`git -C "$REPO" diff "$BASE...HEAD" > "$B/diff.patch"` and
`git -C "$REPO" diff --name-only "$BASE...HEAD" > "$B/changed-files.txt"`.
Under `subsession`, `qa` is the only role mutating `$REPO`'s git index while
`security` reads `$B/diff.patch` and `ux` writes to `$B/shots/`, so all active
roles may spawn in parallel (`harness.md`).

- qa inputs: `key`, `round`, `mode: test`, `spec`, `context`,
  `cartography`, `repo`, `branch`, `base`, `builder_report`,
  `previous_report` (or `none`), `output` (`$B/qa.md`).
- security inputs: `key`, `round`, `spec`, `context`, `cartography`,
  `diff` (`$B/diff.patch`), `repo`, `base`, `output` (`$B/security.md`).
- ux inputs: `key`, `round`, `spec`, `sources`, `context`, `profile`,
  `repo`, `changed_files`, `shots` (`$B/shots/`), `output` (`$B/ux.md`).
  When `steps.ux` is `false`, write `skipped: steps.ux=false` to `$B/ux.md`.
  Otherwise spawn ux only when `grep -q '^- type: ux' spec.md` or
  `changed-files.txt` matches cartography's frontend patterns (fallback:
  `\.(tsx|jsx|vue|svelte|css|scss|html)$`); else write
  `skipped: no ux claims and no frontend files` to `$B/ux.md`.

After qa returns, confirm its tests are pushed as in step 5.

Output: `$B/qa.md`, `$B/security.md`, `$B/ux.md`.

### 7. Mutation

Re-resolve `rigor` if `spec.md` gained a `type: security` claim (`references/rigor.md`).
Skip when `config.mutation` or `steps.mutation` is `false` (`$B/mutation.md`:
`skipped: steps.mutation=false`), or when `rigor` is `lean`, `steps.mutation`
was not explicitly enabled and `LIGHT` is not `true` (`skipped: rigor=lean`).
Otherwise record `git -C "$REPO" status --porcelain > /tmp/before.txt` and,
unless cartography or the profile names a mutation tool, run:

```bash
python3 "$SCRIPTS/mutate.py" --repo "$REPO" --since "<since>" \
  --test-cmd "<the `command:` line under qa.md '## Tests run'>" \
  --scratch "$B/mutants" --out "$B/mutants/mutate.json" --md "$B/mutation.md" \
  --key "$KEY" --round "$N" --max 20 --max-minutes 60   # --setup "<install command>" when needed
```

Run it in the background (`run_in_background`, or `&` saving exit to
`$B/mutants/exit`) while step 8 runs; each uses its own worktrees at the
head it started from (`mutate.py` uses 4, or 1 above 20,000 tracked files;
`--jobs <n>` overrides). `<since>` is the base sha in round 1, else `head`
from the newest clean `build/round-*/mutants/mutate.json` (fallback: base
sha). An interrupted run (`problem` starting `incomplete:` or time limit)
resumes once when re-invoked with the same command.

| Exit | Meaning | Next |
|---|---|---|
| 0 | every mutant killed | `strict`: spawn auditor `mode: full`, `mechanical: $B/mutants/mutate.json`; else `mutation.md` is final |
| 1 | survivors (`- claim: unjudged`) | spawn auditor `mode: judge`, `mechanical: $B/mutants/mutate.json` (`strict`: also semantic hand mutants) |
| 2 | no added mechanical mutant | `strict` or round 1: spawn auditor `mode: full`, `mechanical: none`; else `mutation.md` is final |
| 3 | setup/test/apply error or time limit | spawn auditor `mode: full`, `mechanical: $B/mutants/mutate.json` if any ran else `none`; note `problem` in `summary.md` `## Open` |

Auditor (`Agent` or `session.spawn`, sequential on `$REPO`) inputs: `key`, `round`, `spec`, `cartography`, `repo`, `base`,
`qa_report`, `scratch` (`$B/mutants/`), `max_mutants: 10`, `output`
(`$B/mutation.md`), `mode`, `mechanical`. Afterwards verify
`git -C "$REPO" status --porcelain | diff - /tmp/before.txt` is empty
(else `git -C "$REPO" checkout -- . && git -C "$REPO" clean -fd -- <new paths>`
and note `auditor left the tree dirty` in `summary.md` `## Open`). Non-equivalent
survivors trigger qa (`mode: kill-survivors`, `findings: $B/mutation.md`,
`output: $B/qa-kill.md`); survivors qa flags as real bugs go to step 9.
When `qa-kill.md` exists, burn in only its tests and re-run the first
`baseline.py` command once.

Output: `$B/mutation.md`, optionally `$B/qa-kill.md`.

### 8. Flake burn-in and scripted checks

Burn-in count `K` per `references/rigor.md`: `min(burn_in_runs, 2)` in
`lean`, `max(burn_in_runs, 5)` in `strict`, `config.burn_in_runs` (default
5) in `standard`. For each test id in `## Tests added or changed` of
`qa.md` (and `qa-kill.md`), run cartography's single-test command `K` times
(or its flake-check command once). Verify the test itself ran and passed,
escaping `+ ( ) [ ] ? * . | ^ $` in regex name filters (`spec-format.md`).
Write `$B/burn-in.md`:

```markdown
# Burn-in: KEY — round N
runs per test: 5   tests: 7   stable: 7   flaky: 0
| test | runs | passes | verdict |
## Findings
### F-N-flake-1  fingerprint: c3-flaky-timeout  blocking: yes
- claim: C3  category: test-gap  severity: medium
- repro: <command> ×5  observed: 3/5 pass  expected: 5/5
```

Flaky test → spawn qa (`mode: fix-flaky`, `findings: $B/burn-in.md`,
`output: $B/qa-flaky.md`), re-burn touched tests and append a second table;
production non-determinism routes to step 9.

Then run the claims' `check:` commands (`references/check-results.md`):

```bash
python3 "$SCRIPTS/baseline.py" --spec "$RUN/spec.md" --repo "$REPO" \
  --out "$B/checks.json" --timeout <verify.check_timeout, default 120> --setup
python3 "$SCRIPTS/baseline.py" --spec "$RUN/spec.md" --repo "$REPO" --setup \
  --red-at "<base sha>" --scratch "$B/red" --out "$RUN/verification/red.json"
```

In `lean`, `--red-at` is needed only when a scriptable claim sets
`cover: exhaustive`; in `strict`, `--red-at` is mandatory and any non-negative
claim check still passing at the base commit blocks closing the round.
Failed checks go to step 9; broken, vacuous or dirty checks go to
`spec-writer` after restoring the tree.

Output: `$B/burn-in.md`, `$B/checks.json`.

### 9. Route findings

Filter report findings via `python3 "$SCRIPTS/waves.py" filter-findings --run "$RUN" [--package "$ID"] --in <report> --out <report> --log "$B/filtered-findings.json" --pre-pr` (`references/waves.md`) so sibling-package-only and pre-PR procedural false positives move to `## Filtered out of scope`. Collect remaining finding blocks from `qa.md`, `qa-kill.md`, `security.md`, `ux.md`, `mutation.md` (survivors not killed), `burn-in.md`, failed checks from step 8, plus builder `## Not done` rows (`blocking: yes` per `references/build-findings.md`). Non-blocking → append to `$B/deferred.md`:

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

Full 3-tier dispatch and worktree concurrency rules live in
`../pipeline/references/harness.md`. With `agent: no` and `## session` active,
spawn every role via `session.spawn` + `session.wait` (`costs.py add
--subsession`), keeping single-repo git writers sequential on `$REPO` and wave
builders isolated in `$RUN/waves/wt-<id>`. Only when both `agent: no` and
`subsession: none` hold, run roles inline in order (`costs.py add
--same-session`), running `intent-verifier` before opening `spec.md`. Without
`AskUserQuestion`, ask in plain text and stop.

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
