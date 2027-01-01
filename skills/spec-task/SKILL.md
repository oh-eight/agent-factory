---
name: spec-task
description: Build phase of the engine behind /factory. Turns a ticket's context into a verifier-safe spec, has that spec independently checked and critiqued, builds it on a pushed branch, and hands it over as soon as the full test suite and the claims' own checks pass; review and verification then run together in adversarial-review. Invoked by `/factory` or `/factory` through `prepare` with a ticket key; run by name only to debug one round (`spec-task KEY`).
argument-hint: "<KEY>"
metadata:
  tags: [factory, engine, spec, build]
---

# Spec task

One round of spec and build for ticket KEY. The input is
the state directory `prepare` left behind (`intake.md`, `sources/`,
`context.md`, cartography). The output is a pushed branch, `spec.md` with
every claim `built`, and `build/round-N/*`, which later stages read. The skill names no vendor tool; it asks the profile for
capabilities (`../pipeline/references/capabilities.md`).

Read before acting: `../pipeline/references/spec-format.md` (spec shape and
lint), `references/rigor.md` (rigor tiers and `steps.*` toggles),
`references/waves.md` (packages, contracts and worktree thrift),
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

`LIGHT=true` changes steps 2, 3 and 5 as `references/light-path.md` says.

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
         + <output of: python3 "$SCRIPTS/directives.py" show --role <role> --run "$RUN" --round $N --suite "<cartography's full suite command>">
         + "\n\n## Inputs\n" + one `- name: /absolute/path or value` line per input
# subagent:   Agent(subagent_type="general-purpose", model=<model>, description="<role> for <KEY> r<N>", prompt=prompt)
# subsession: sid = session.spawn(prompt=prompt, label="<role> for <KEY> r<N>", model=<model>); session.wait(sid)
```

| Role | `model` |
|---|---|
| spec-writer, intent-verifier, spec-critic | inherit |
| builder | opus |

Before each `subagent` or `subsession` batch of `k` roles: if
`(status.costs.spawns - baseline_spawns) + k > budget.max_agent_spawns`, stop
with the valve return. After each call: `python3 "$SCRIPTS/costs.py" add --run
"$RUN" --stage spec --role <role> --model <model> --started <iso>` (pass
`--subsession` under `subsession`, `--same-session` when inline; add
`--cost-usd`, `--tokens-in`, `--tokens-out` when reported). Every input path is
absolute (`$HOME` expanded). `spec-writer` and `builder` also get `decide:
python3 "$SCRIPTS/decisions.py" add --run "$RUN" --stage spec --round $N --by
agent --role <role>`; no other role gets it or `decisions.jsonl`. Read-only roles (`spec-writer`, `intent-verifier`,
`spec-critic`) never create extra worktrees (`references/waves.md`).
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
- [ ] 5. builder(s), one integration check per contract, confirm pushed
- [ ] 6. Full suite once, the claims' checks; fix passes only for what fails
- [ ] 7. Mark claims built, diff files, summary.md, stage verify, return
```

### Fix lane (`LANE` is `fix` and N > 1)

The last round found only code bugs against a spec that stands. Nothing is
re-specified: the whole batch, from verifiers and reviewers alike, is fixed at
once by parallel builders, and verification looks again at exactly what it touched. Track this
list instead:

```
- [ ] a. cp "$RUN/spec.md" "$RUN/history/spec-round-$N.md"
- [ ] b. python3 "$SCRIPTS/report.py" loop-findings --run "$RUN" --round $((N-1)) > "$B/fix-pass-1.md"
- [ ] c. Builders, `mode: fix`, one per batch that shares no file: `references/fixers.md` → `$B/builder-fix-1.md`; confirm the push
- [ ] d. Steps 6 and 7
```

- b printing nothing means the lane is stale: set `status.lane: spec`,
  `stage: prepare`, return `lane: spec — no looped findings`. Its file
  ends with `## Premise checks` when a claim was sent back two rounds
  running (`agents/builder.md`, step 9). `finish` sends such a claim to the
  spec lane, so here it is the exception.
- c: a non-empty `## Disputed` in a builder's report (the finding is the
  spec's fault or needs a decision) ends the lane: write `summary.md` with
  `outcome: rerouted`, move everything in `$B` into `$B/fix-lane/` (so the
  resume rule does not take it for this round's output), set
  `status.lane: spec`, `stage: prepare`, return
  `lane: spec — <finding ids>`. The pipeline sends this same round through
  `prepare`; the commits already pushed stay.

### 1. spec-writer (foreground: Agent or session.spawn)

Inputs: `key`, `round`, `mode`, `intake` (`$RUN/intake.md`), `context`
(`$RUN/context.md`), `sources` (`$RUN/sources/`), `cartography`, `status`
(`$RUN/status.json`), `format` (spec-format.md), `waves_format`
(`references/waves.md`), `spec` (`$RUN/spec.md`),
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

Output: `$RUN/spec.md`, `$RUN/spec-impl-notes.md`, and, for more than one
package, `$RUN/waves.raw.json` and `$RUN/contracts/*` (`references/waves.md`).

### 2. intent-verifier ∥ spec-critic (parallel: Agent or session.spawn)

Spawn both blind roles in parallel (`Agent` in one message, or two
`session.spawn` calls on the shared checkout before `session.wait`).
Intent-verifier inputs: `key`, `round`, `intake`, `context`, `sources`,
`previous_checks` (`$RUN/intent/checks-round-$((N-1)).md`, or `none` in
round 1), `output` (`$B/intent-checks.md`). Never pass or mention `spec.md`,
`spec-impl-notes.md`, `decisions.jsonl` or any `build/` path; copy its output out at once:
`mkdir -p "$RUN/intent" && cp "$B/intent-checks.md" "$RUN/intent/checks-round-$N.md"`
(backfill from `build/round-$((N-1))/intent-checks.md` if an older run lacks it).

Spec-critic inputs: `key`, `round`, `spec`, `intake`, `cartography`, `format`,
`waves_format`,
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
python3 "$SCRIPTS/spec.py" lint "$S" --run "$RUN"     # one line per problem, exit 1 when any
python3 "$SCRIPTS/spec.py" freeze --run "$RUN" --round "$N"   # N > 1, not in mode respec
python3 "$SCRIPTS/report.py" promises --run "$RUN" --round "$N"   # N > 1
[ -f "$RUN/waves.raw.json" ] && python3 "$SCRIPTS/waves.py" normalise \
  --in "$RUN/waves.raw.json" --out "$RUN/waves.json" --spec "$S"
```

Lines (`spec-format.md`, `references/waves.md`): `NO CLAIMS`, `INCOMPLETE …`,
`DUPLICATE …`, `NO HOW TO RUN`, `SOURCE IN VERIFY <path>`, `STAKES …`, `ORIGIN …`,
`RESOURCE …`, `FROZEN C12 source "…"`, `PROMISE C14 …` (input `promises`), or a `waves.py` rule. Any
output → spawn `spec-writer` (`mode: revise`, `lint` input) once; still
failing → fix mechanical formatting only (never invent a claim, bound or
check; missing stakes are `high`, a cited criterion that does not say it makes
the claim `added`, a promise nobody asked for is deleted and logged as
`not promised`; delete a still-frozen claim and list it in `## Non-goals` and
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
When `$RUN/waves.json` has 2+ actionable packages, run the loop in
`references/waves.md` instead; it ends with one branch and, for each contract
the packages shared, a checked seam in `$B/integration.md`.
Round N > 1 outside `mode: respec`: write `$B/fix-pass-1.md` as in the fix
lane (b) and run `references/fixers.md`. A claim the new spec adds or rewords goes to the builder whose
files it touches.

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
decision goes to a fix pass in step 6. `## Spec problems` that make
a claim unbuildable as written go to `spec-writer` (`mode: revise`, input
`builder_report`) before step 6; cosmetic ones wait for the next round.

**Limits.** Rows under `## Limits`, in either lane, go to the same revise at once: the
promise is made smaller now, not after another failed round. Then check, and
take the snapshot again:

```bash
python3 "$SCRIPTS/report.py" promises --run "$RUN" --round "$N"   # exit 1: a promise changed or broke and nobody said why
cp "$RUN/spec.md" "$RUN/history/spec-round-$N.md"
```

Lines → the spec-writer once more, `mode: revise` with them as `promises`.
What is still open is recorded when verification starts. Where the software
`guesses`, making it refuse, ask or warn is a fix pass in step 6. A
`needs a person:` line from the spec-writer, here or in steps 1 to 3, is a decision needed: ask as above.

Output: `$B/builder.md`.

### 6. Suite and checks

This is the round's one full suite run. `directives.py` stops a role that asks
for another and gives it this result.

```bash
python3 "$SCRIPTS/suite.py" run --run "$RUN" --repo "$REPO" --cmd "<cartography's full suite command>"
python3 "$SCRIPTS/baseline.py" --spec "$RUN/spec.md" --repo "$REPO" --setup \
  --out "$RUN/verification/baseline-round-$N.json" --timeout <verify.check_timeout, default 120>
python3 "$SCRIPTS/baseline.py" --spec "$RUN/spec.md" --repo "$REPO" --setup \
  --red-at "<base sha>" --scratch "$B/red" --out "$RUN/verification/red.json"
```

- The suite fails: a failure that is also there at the base commit (run just
  that test there, in a worktree) is recorded with `suite.py known --why
  "<evidence>"`; any other goes to a fix pass. No suite in the repository:
  `suite.py run --none "<why>"`. `clock.py` keeps the round in `spec` without
  a result.
- The checks: `references/check-results.md`. Skip the third command in `lean`
  unless a claim has `cover: exhaustive`.
- Fix pass k = 1 … `budget.max_inner_passes` (from 2 when this round already has
  a `fix-pass-1.md`): write what failed (suite,
  checks, `## Not done`) to `$B/fix-pass-k.md`, spawn one builder `mode: fix`
  with `output: $B/builder-fix-k.md`, confirm the push, run the commands above
  again. Nothing else buys a pass here: what reviewers and verifiers find is
  fixed in one batch in the next round.
- Passes used up and still failing → `summary.md` with `outcome: blocked`,
  `## Open` listing it, `stage: spec` unchanged, return `valve: inner passes
  exhausted — <what fails>`.

Output: `$RUN/build/suite.json`, `$RUN/verification/baseline-round-N.json`.

### 7. Hand over

1. For each claim a builder report of this round says is done, set
   `- status: built` in `spec.md`; the others keep theirs.
2. Apply `## How to run changes` from the builder reports to `spec.md`
   (the skill edits the spec; roles never do). Add a Changelog line
   `rN: built; How to run: <what changed>`. A changed `setup` or `check`
   line means the checks run again.
3. `git -C "$REPO" diff "$BASE...HEAD" > "$B/diff.patch"` and
   `git -C "$REPO" diff --name-only "$BASE...HEAD" > "$B/changed-files.txt"`
   (in a fix lane from the head of round N-1).
4. Write `$B/summary.md`:

```markdown
# Summary: KEY — round N
outcome: complete
branch: <name>  head: <sha>  base: <base>@<sha>
## What was built
<three to eight lines, present tense, no file list>
## Claims
| claim | stakes | status | commits |
## How to run changes
## Passes
spec-writer: 2  builder: 1+1  inner: 1/3  spawns: 6
## Open
<critique items carried, gaps recorded, nothing when clean>
```

5. `stage: verify`, `lane: null`, `run.log` line `<iso> spec done round=N
   claims=<n> built=<n> inner=<k>/<max> lane=<spec|fix>`.
6. Return under 30 lines: key, round, claim counts (total, built, by stakes),
   added claims, intent gaps closed, critique items carried, suite result,
   inner passes used, head sha, the path of `$B`, and `valve: …` when blocked.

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
- Only the spec-writer and this skill (steps 3 and 7) edit `spec.md`. The
  other roles report spec problems; they do not fix them.
- The intent-verifier never sees the spec.
- Every branch state the verifiers will see is on `origin/<branch>`.
- Never skip the lint, the gate, the inner-pass cap or the spawn budget.
- The fix lane never edits `spec.md` beyond step 7; a
  finding that needs the spec changed leaves the lane.
- Tracker comments and transitions belong to `pipeline`; this skill
  writes none.
