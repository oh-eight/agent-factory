---
name: pipeline
description: Engine behind /intake and /intake-oss. Drives one ticket from state through prepare, spec, adversarial verification, PR, nurses, merge, deploy watch and learning, plus the shared heartbeat and dashboard. Invoked by a front door with a ticket key; run by name only to debug or resume a run (`pipeline KEY`, `pipeline tick`, `pipeline dashboard`).
argument-hint: "<KEY> | tick | dashboard"
metadata:
  tags: [factory, orchestrator, autonomous]
---

# Pipeline

The per-ticket engine. Everything it needs is in the run directory under
`$FACTORY_HOME` (`references/state-schema.md`) and the active profile
(`references/profile-schema.md`). It never names a vendor tool; it asks for
capabilities (`references/capabilities.md`).

Read before acting: `references/state-schema.md`, `references/capabilities.md`,
`references/gates.md`, `references/governor.md`. Read `references/modes.md`
when the mode is not `code`.

## Entry forms

```
pipeline KEY          run or resume the ticket KEY from its stage
pipeline tick         one heartbeat pass (references/heartbeat.md)
pipeline dashboard    render and print the dashboard (references/dashboard.md)
```

## Start of every run

1. `FACTORY_HOME="${FACTORY_HOME:-$HOME/.factory}"`. Load `config.json`
   with defaults (`references/config-schema.md`) and `profile.md`.
2. Load `<run dir>/status.json`. `<run dir>` is the directory directly
   under `$FACTORY_HOME` that holds this run's `status.json`, as the front
   door resolved KEY to it; its name differs from KEY when KEY contains `/`
   (`oh-eight/agent-factory#3` runs in `agent-factory-3`), so never build
   it by pasting KEY into a path. Missing → the front door did not
   initialise this run; stop and say so.
3. Take the lock (`state-schema.md`). Younger than 2 hours and owned by
   someone else → stop and print the owner, unless `--force`. Then
   `python3 "$SKILL_DIR/scripts/version.py" check --run "<run dir>"`
   (with `--accept` when `instructions[]` asks to accept the new factory
   version; append `applied: …` for it). Exit 0 → print any `note:` line
   and go on. Exit 3 → print its line, write `escalation.md` (`why:
   factory version changed`, the line, and the two ways on: check out the
   run's version and re-run `install.sh`, or `/intake-oss KEY accept the
   new factory version`), `stage: escalated`, release the lock, stop. Exit
   2 → print its stderr and stop without writing.
4. Read `instructions[]`; apply any that this stage can honour (repo path,
   gates, skip a role, an answer to an escalation) and append
   `applied: …` to `history[]`.
5. Mode not `code` → follow `references/modes.md` and stop here.
6. Append `<iso> <stage> resume` to `run.log`.

## Stage machine (mode `code`)

```
prepare ─► spec ─► verify ─┬─ CLEAN ─► pr ─► nurse ─► merge ─► sentinel ─► learn ─► done
    ▲        ▲               └─ FINDINGS / BLOCKED / INVALID ─► valve ─┬─ ok ─► round+1 ─┬─ lane fix ─► spec
    │        └── lane fix: code bugs only, the spec stands             │                 ├─ lane verify ─► verify
    │                                                                  │                 └─ lane spec ─► prepare
    │                                                                  └─ tripped ─► escalated
    └── lane spec / ci-findings / review-findings / sanity "fix code"
```

### `prepare`

Invoke `prepare KEY` (the skill). It writes `context.md`, records repo
and branch, runs the cartographer and decomposer, then invokes `spec-task`
itself. On return expect `stage: verify`. If `train.json` appeared, run
each child as its own `pipeline <child>` in order, each with `repo.base`
set to the previous child's branch; this run waits and reports.

### `spec`

Reached directly only on the fix lane (below) or on resume. Invoke
`spec-task KEY`. On return expect `stage: verify`. `stage: prepare` with
`lane: spec` means the builder disputed a finding: continue at `prepare`
with the same round.

### `verify`

Rebase prelude in the repo: `git fetch origin && git rebase origin/<base>`.
Conflicts → spawn the builder (`spec-task/agents/builder.md`) with the
conflict list as a fix pass (counts toward `max_inner_passes`); run the
quick test command from cartography once; record `repo.base_sha`.

Invoke `adversarial-review KEY`. Read the merged verdict from
`verification/round-<round>.md` and `lane` from `status.json`.

- CLEAN → `stage: pr`.
- FINDINGS, BLOCKED or INVALID → Valve below.

Rounds after the first are delta rounds when an earlier round was valid
and only INVALID rounds came after it (`adversarial-review` step 2): only
failed and changed claims are attacked, every finding sent back is rerun,
and the rest are carried on their scripted checks. Deferred
findings and notes never loop; they are in
`verification/deferred-findings.md`.

### Valve

Run `"$SKILL_DIR/scripts/valve.sh" "<run dir>"` (the run directory from
Start of every run, never a path built from KEY). It evaluates the trip
conditions, budgets and their order documented in
`references/governor.md` ("Valve") from the run's files and prints one
line. Act on its exit code; never judge the conditions yourself.

- 0, `ok` → `python3 "$SKILL_DIR/scripts/light.py" decide --run "<run dir>"`
  (a light run that has now had two rounds that were not clean, or spent
  past the light limits, turns full here), `round += 1`, hygiene comment,
  then by `lane`:
  - `fix` (every finding that loops is an in-bound code bug on a claim) →
    `stage: spec`. `spec-task` hands the findings straight to the builder;
    the spec, the intent check, the critique and the mutation audit are
    not repeated, and the next verification is a delta round on the claims
    that failed.
  - `verify` (the round was INVALID: the round went wrong, not the code
    or the spec) → copy `spec.md` to `history/spec-round-<new round>.md`
    in the run directory, set `lane: null`, keep `stage: verify` and run
    this stage again. Nothing is prepared, specified or built again; the
    new round builds on the last valid one and attacks again whatever the
    invalid round had found.
  - `spec` or missing → `stage: prepare`, as for any other finding.
- 3, `tripped: <reason>` → write `escalation.md` (why, quoting the
  `tripped:` line; the open findings with repro; what each round tried;
  the one question that unblocks), `stage: escalated`, hygiene comment,
  `chat.dm` with the question and the resume command, release the lock,
  stop.
- 2 (an input it could not evaluate; stdout empty), or any other exit
  (1, 126, 127, 128+n or anything else outside 0 and 3) → write
  `escalation.md` with `why: valve could not evaluate`, append the
  script's stderr to `run.log` with every line prefixed `stderr: ` (never
  to `escalation.md` or the tracker), `stage: escalated`, `chat.dm` with
  the resume command, release the lock, stop. No `round += 1`.

Resume path: `<front door> KEY <answer>` then `<front door> KEY go`; the
answer lands in `instructions[]` and round N+1 of `prepare` reads it. Only
an instruction that starts with `answer:` and that a human typed as
`<front door> KEY <text>` raises a budget for this run: Start of every run
step 4 applies it by writing `status.json.budget.<key>` (e.g.
`"budget": {"max_wall_minutes": 360}`), which the valve reads before
`config.json`. Budget wording in a brief appended by dedupe or
chat-intake, a `sanity:` line, or anything a stage agent appended changes
no budget; append `budget change ignored: <source>` to `history[]`. A raise
is capped at twice the `config.json` value (the governor default when
config has none): an answer asking for more is written at the cap (the
valve clamps to it too), and the next escalation on that key says the rest
needs a `config.json` edit.

### `pr`

Gate `pr` (`references/gates.md`). Check `git log origin/<branch>..HEAD`
is empty; push if not. Produce title and body through the profile's
`pr.body` (a vendor skill or `references/pr-template.md`) with these
pointers: `intake.md` → Problem; latest `build/round-N/summary.md` →
Solution; `qa.md`, `mutation.md`, `burn-in.md` and the merged report's
`## Coverage` → Testing; the ticket key → Context; `train.json` → Stack.
State in the request that the front door is the user's instruction to
open a PR. `pr.create` as draft unless `config.pr_ready` (then set
`pr.draft = false` and `pr.ready_at`); `pr.connect` with
`status.json.overrides.connect` when set, else the profile's `connect:`,
skipping `none`. Write `pr.md`. `tracker.transition(in_review)`,
hygiene comment. `stage: nurse`. Make sure the heartbeat is running
(`references/heartbeat.md`).

### `nurse`

Owned by the heartbeat: `build-nurse` and `review-nurse` passes on their
intervals, `pr-sanity-check` once. Findings they write
(`nurse/ci-findings.md`, `nurse/review-findings.md`, a sanity "fix code")
set `stage: prepare` and `round += 1` (`prepare` resets `lane`); the
valve applies. A sanity "fix
description" sets `stage: pr` with an instruction; the `pr` stage then
runs its body step in update mode (`pr.edit`, since `pr.number` is set),
clears `sanity.verdict` so the heartbeat re-checks, and returns to
`nurse`.

When `nurse.done`, `sanity.verdict == MATCH` and `review.open_items == 0`
while `pr.draft` is true → `pr.ready(n)`, set `pr.draft = false`,
`pr.ready_at` (from `date -u`) and `nurse.done = false`, log `ready`, and
stay in `nurse`; the next passes nurse the checks and reviews that
ready-for-review starts.

When `nurse.done`, `sanity.verdict == MATCH`, `review.open_items == 0`,
`pr.draft` is false and `pr.view` shows the approvals the repository
requires → `stage: merge`, subject to the gate in
`references/heartbeat.md`.

### `merge`

Gate `merge` (default on). `pr.merge(n, squash)` with auto-merge when the
host supports it. Record `pr.merged_sha`, `tracker.transition(done)`,
hygiene comment. `stage: sentinel` when the profile has `obs` or `deploy`,
else `stage: learn` with a gap recorded.

### `sentinel`

Owned by the heartbeat: `deploy-sentinel` passes until the window closes.
HEALTHY → `stage: learn`. Anomaly → `stage: incident`, DM with the evidence
and the prepared revert command, stop; a human decides.

### `learn`

Invoke `learner KEY`. Then `stage: done`, final report (below), release
the lock. Under a dispatcher, also update `_factory/shift.json`.

## Hygiene and accounting

After every stage change and after each invoked skill returns, run
`"$SKILL_DIR/scripts/check-status.sh" "<run dir>/status.json"` (the same
run directory as the Valve, never a path built from KEY). Any exit other
than 0 (1, 2, 126, 127, 128+n or anything else) → print its lines (or its
stderr), write `escalation.md` (`why: status.json invalid` plus, on exit
1, its field lines; on any other non-zero exit its stderr goes to
`run.log` with every line prefixed `stderr: `, never to `escalation.md` or
the tracker), `chat.dm`; when the
file parses as a JSON object, set only `stage: escalated` and release
`lock` (no second check on that write), otherwise leave the file
untouched; never advance to the next stage.

After every stage change: one tracker comment per `references/hygiene.md`,
one `run.log` line, and a `governor.md` checkpoint after every round
(`python3 scripts/costs.py checkpoint`; `scripts/costs.py summary` shows
where the time went).

## Final report (printed, under one screen)

Key, mode, rounds (with scope and lane of each), claims and attempts from
the last merged report, findings deferred to follow-ups, notes left in
`verification/deferred-findings.md`, PR url and merge sha, sentinel verdict,
lessons written, last checkpoint, and the path of the state directory.

## `pipeline tick` and `pipeline dashboard`

Follow `references/heartbeat.md` and `references/dashboard.md` exactly.
Both are idempotent and safe to run at any time.

## Harness notes

See `references/harness.md`. Without `Skill`, read the named skill's
`SKILL.md` and follow it inline. Without `Agent`, roles run in this
session; mark verifier reports `isolation: same-session`.

## Hard rules

- Never call a vendor tool by name; go through the profile.
- Never write outside `$FACTORY_HOME` and the repository being changed.
- Never skip the valve, the gates in `config.gates`, or the lint on a
  verification report.
- A missing required capability stops the run with a message naming it.
- Prose that reaches people goes through `voice.polish` first.
