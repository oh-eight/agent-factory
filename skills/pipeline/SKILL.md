---
name: pipeline
description: Engine behind /factory. Drives one ticket from state through prepare, spec, adversarial verification, PR, nurses, merge, deploy watch and learning, plus the shared heartbeat and dashboard. Invoked by a front door with a ticket key; run by name only to debug or resume a run (`pipeline KEY`, `pipeline tick`, `pipeline dashboard`).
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
`references/gates.md`, `references/governor.md`, `references/directives.md`. Read `references/modes.md`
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
   run's version and re-run `install.sh`, or `/factory KEY accept the
   new factory version`), `clock.py transition --run "<run dir>" --to
   escalated --event "escalated: factory version changed"`, release the
   lock, stop. Exit
   2 → print its stderr and stop without writing.
4. Drive the **event-driven burst loop** (`config.burst`, default `true`)
   before consuming stage-level instructions (so `clock.py` sees unapplied
   gate or escalation answers on `gated`, `escalated` and `stopped` runs):
   1. Run `python3 scripts/clock.py burst --run "<run dir>" --apply`
      (pass `--approvals <got> --required-approvals <req>` when PR review
      counts are fresh, or persist them on `status.review`; run
      `clock.py resync --run "<run dir>" --pr-json <file>` first
      whenever a human opened, edited or merged a PR outside the run).
   2. Whenever `handler` is non-null (`EXECUTABLE_ACTIONS`, including when
      `stopped_on` is `burst_disabled` after a single pure transition),
      read and apply any `instructions[]` honoured by the entered stage
      (`drop C7` and `stakes C7 low` are already applied by `clock.py`)
      (`applied: …` in `history[]`), execute `handler` / `next_command`
      right away (waiting for spawned `subagent` or `subsession` workers),
      then loop back to 4.1 while `config.burst` is `true`.
   3. Stop when `waiting` is `true` (`wait_gate`, `wait_human`,
      `wait_nurse`, `wait_merge_queue`, `wait_soak`, `wait_deploy`, `none`), or
      after executing one stage's `handler` when `config.burst` is `false`.
      `<front door> KEY go` runs `python3 scripts/clock.py go --run "<run dir>"`
      and enters this same burst loop. If a PR is merged externally while a run
      is `gated`, `escalated` or `stopped` (`pr.merged_sha` set or synced via
      `clock.py resync`), `clock.py` self-heals straight to `sentinel` (or
      `learn`). Every stage change goes through `clock.py` so `status.json`,
      `history[]` and `run.log` stay atomic.
5. Mode not `code` → follow `references/modes.md` and stop here.
6. Append `<iso> <stage> resume` to `run.log` when `clock.py` has not
   already logged the step.

## Stage machine (mode `code`)

```
prepare ─► spec ─► verify ─┬─ CLEAN / OPEN ─► pr ─► nurse ─► merge ─► sentinel ─► learn ─► done
    ▲        ▲             └─ FINDINGS / BLOCKED / INVALID ─► valve ─┬─ ok ─► round+1 ─┬─ lane fix ─► spec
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

`scripts/clock.py decide` checks two guards before verification starts:
1. Rebase check against `origin/<base>` (or the shifted `base_branch` when a
   predecessor in `train.json` or `slices.json` merged). When `action` is
   `rebase`, run `git fetch origin && git rebase <rebase_target>`.
   Conflicts → spawn the builder (`spec-task/agents/builder.md`) with the
   conflict list as a fix pass (counts toward `max_inner_passes`); run
   `scripts/suite.py run` at the new head; record `repo.base_sha`.
2. The build is complete: its role files, one full suite result, a checked
   seam per shared contract (`references/harness.md`), no `## Decisions
   needed`, and a `summary.md` that says so.

Invoke `adversarial-review KEY`. Then run
`python3 scripts/clock.py burst --run "<run dir>" --apply` to
evaluate `verification/round-<round>.md`, the valve, and `lane`:

- CLEAN (`action: advance`) → `stage: pr`.
- OPEN → `stage: pr` too, with `status.open_problems` set: medium problems are
  left and no fix round is. The PR says so first and waits at gate `merge`
  even when that gate is off.
- CLEAN or OPEN, but a product file changed after the verified commit →
  lane `verify` for a new round. Tests may land; code may not.
- FINDINGS, BLOCKED or INVALID → valve check below (`action: escalate` when
  tripped). Not tripped (`action: next_round`) →
  `round += 1`, hygiene comment, then by lane:
  - `fix` (every finding that loops is an in-bound code bug on a claim) →
    `stage: spec`. One builder fixes them all, whoever found them; the spec
    stands, and the next verification looks only at what that touched.
  - `verify` (the round was INVALID: the round went wrong, not the code
    or the spec) → copy `spec.md` to `history/spec-round-<new round>.md`
    in the run directory, set `lane: null`, keep `stage: verify` and run
    this stage again. Nothing is prepared, specified or built again; the
    new round builds on the last valid one and attacks again whatever the
    invalid round had found.
  - `spec` or missing → `stage: prepare`, as for any other finding.

Rounds after the first are delta rounds when an earlier round was valid
and only INVALID rounds came after it (`adversarial-review` step 2): only
failed and changed claims are attacked, every finding sent back is rerun,
and the rest are carried on their scripted checks.

### Valve

Evaluated by `scripts/clock.py` from the run's files; never judge the
conditions yourself. They are listed in `references/governor.md` ("Valve"):
rounds, a finding that repeats, two BLOCKED or two INVALID rounds in a row,
a decision the builder needs, and the budgets, all counted from the last
resume. A limit reached with only medium problems left does not trip it; the
run goes on to its PR. When it does not trip, the same step re-checks a light run
(`light.py`), which turns full after two rounds that were not clean or past
the light limits.

A reason that starts with `valve could not evaluate:` names an input that is
there but malformed: escalate as below with that line as the why, and do not
start a round. When `clock.py` itself exits with anything but 0, write
`escalation.md` (`why: clock could not evaluate the run`), append its stderr
to `run.log` with every line prefixed `stderr: ` (never to `escalation.md`
or the tracker), set only `stage: escalated` when `status.json` still parses,
`chat.dm` with the resume command, release the lock and stop.

Tripped → write `escalation.md` (why, quoting every reason; the open
findings with repro; what each round tried; what `report.py pr-notes` prints
under "Promises to check"; the one question that unblocks), `stage: escalated`, hygiene comment, `chat.dm` with the question and the resume command,
release the lock, stop. Resume path: `<front door> KEY <answer>` then
`<front door> KEY go`. Running `go` on an `escalated` run calls
`python3 scripts/costs.py rebase --run "<run dir>"` so the
resumed run gets a fresh budget window (`baseline_spawns`,
`baseline_wall_minutes`, `baseline_cost_usd`, `baseline_rounds`) while
preserving lifetime totals on `status.json.costs`; the answer lands in
`instructions[]` and round N+1 of `prepare` reads it.

Only an instruction that starts with `answer:` and that a human typed as
`<front door> KEY <text>` raises a budget for this run: Start of every run
step 4.2 applies it by writing `status.json.budget.<key>` (e.g.
`"budget": {"max_wall_minutes": 360}`), which the valve reads before
`config.json`. Budget wording in a brief appended by dedupe or
chat-intake, a `sanity:` line, or anything a stage agent appended changes
no budget; append `budget change ignored: <source>` to `history[]`. A raise
is capped at twice the `config.json` value (the governor default when
config has none): an answer asking for more is written at the cap (the
valve clamps to it too), and the next escalation on that key says the rest
needs a `config.json` edit.

### `pr`

Run `python3 scripts/waves.py cleanup-worktrees --run "<run dir>" --repo "$REPO"`
on entry to prune any remaining wave, verifier, mutant or red-check
worktrees under `<KEY>/` while leaving local git branches (`refs/heads/*`)
intact for on-demand re-checkout in `fix` or `review-nurse`.

When `steps.split_pr` is `true`, `"split"` is in effective `gates`, or
`steps.request_reviewers` is `true`, run
`python3 scripts/split_pr.py plan --repo "$REPO" --base "<base>" --out "<run dir>/split-plan.json"`.
If `split-plan.json` has `needs_split: true`, (`steps.split_pr` is `true` or
`"split"` is in `gates`), and split was not declined (`split declined` /
`single`), check `clock.py decide` for gate `split` (`references/gates.md`).
When approved (or un-gated with `steps.split_pr: true`), run
`python3 scripts/split_pr.py apply --repo "$REPO" --base "<base>" --source-branch "<branch>" --plan "<run dir>/split-plan.json" --out "<run dir>/slices.json"`,
push each slice branch, open each slice PR against its `base_branch` with
its `pr_body_stack`, then stamp PR numbers with
`python3 scripts/split_pr.py render-stack --slices "<run dir>/slices.json" --set-pr S1=<n1>,...`
and call `pr.edit` so every slice PR cross-links `#<n>`. Declining gate
`split` (`single`) records `split declined` and opens one PR from
`branch.name`.

Gate `pr` (`references/gates.md`). Check `git log origin/<branch>..HEAD`
is empty; push if not. Run `scripts/suite.py run` (a result for this commit is
reused; QA's tests are usually new since the last one); a failure is a finding
for round N+1 like one from CI. Run `python3 scripts/report.py pr-notes --run
"<run dir>" --round <round>` and put what it prints where the template says.
Produce title and body through the profile's
`pr.body` (a vendor skill or `references/pr-template.md`) with these
pointers: `intake.md` → Problem; latest `build/round-N/summary.md` →
Solution; `qa.md`, `mutation.md`, `burn-in.md` and the merged report's
`## Coverage` → Testing; the ticket key → Context; `train.json` or
`slices.json` (`pr_body_stack`) → Stack.
State in the request that the front door is the user's instruction to
open a PR. `pr.create` as draft unless `config.pr_ready` (then set
`pr.draft = false`, `pr.ready_at`, and when `steps.request_reviewers` is
`true` call `pr.request_reviewers(n, reviewers)` from `slices.json` or
`split-plan.json`); `pr.connect` with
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
runs its body step in update mode (`pr.edit`, since `pr.number` is set; so
does `action: update_pr` when open problems are missing from `pr.md`),
clears `sanity.verdict` so the heartbeat re-checks, and returns to
`nurse`.

When `clock.py decide` returns `promote_draft` (`nurse.done`,
`sanity.verdict == MATCH`, `review.open_items == 0` while `pr.draft` is
true) → `pr.ready(n)` (and call `pr.request_reviewers(n, reviewers)` from
`slices.json` or `split-plan.json` when `steps.request_reviewers` is
`true`), set `pr.draft = false`,
`pr.ready_at` (from `date -u`) and `nurse.done = false`, log `ready`, and
stay in `nurse`; the next passes nurse the checks and reviews that
ready-for-review starts.

When `clock.py decide --approvals <got> --required-approvals <req>` returns
`open_gate` (`gate: merge`) or `merge` (`nurse.done`, `sanity.verdict ==
MATCH`, `review.open_items == 0`, `pr.draft` is false, a green `build-nurse`
line in `nurse/log.md` strictly after `pr.ready_at` for the current head,
required approvals met — unless waived in owner-merge mode via
`config.pr_require_approvals: false` with `steps.request_reviewers: false` or
a round instruction `waive approvals` — and no unmerged predecessor slice in
`slices.json`) → open gate `merge` or advance to `stage: merge`
per `references/heartbeat.md`. While CI is actively `pending` or `retry` for
the current head (`nurse/log.md` or `nurse.ci_pending`), `clock.py` holds off
`rebase` so running checks are not cancelled mid-flight.

### `merge`

Gate `merge` (default on). Stacked slices in `slices.json` merge bottom-up:
`clock.py decide` blocks with `predecessor slice <id> not yet merged` until
every earlier slice has `state: merged`. Submit `pr.merge(n, squash)` (with
auto-merge when the host supports it) and record the merge submission with
`python3 scripts/clock.py mark-merge-requested --run "<run dir>" --head "<sha>"`:
while the PR is queued on the same head, `clock.py` returns `wait_merge_queue`
for `config.merge_stale_seconds` (`900`s default) before retrying `merge` (a
new head resets immediately). Once merged (`pr.merged_sha` recorded; for a
slice in `slices.json`, run
`python3 scripts/split_pr.py render-stack --slices "<run dir>/slices.json" --set-state <id>=merged`
and update remaining slice stack blocks via `pr.edit`), run
`python3 scripts/clock.py burst --run "<run dir>" --apply`: when
later slices remain in `slices.json`, `clock.py` retargets `status.slice`,
`branch`, `repo.base` and `status.pr` to the next unmerged slice in `nurse`
(or `pr` when its PR is not yet open); only once the final slice merges call
`tracker.transition(done)`, post the hygiene comment, and advance to
`stage: sentinel` when `obs` or `deploy` is present (and `config.steps.sentinel`
is not `false`), else `stage: learn` with a gap recorded.

### `sentinel`

Owned by the heartbeat: `deploy-sentinel` passes until the watch completes,
with `clock.py decide` tracking `sentinel/anomaly-*.md`, classic single-window
soak (`verification/soak.json` or `sentinel.window_end`), or staged
multi-environment rollout (`sentinel.environments`: `wait_deploy` on
`release`, `wait_soak` on `soak`, `run_sentinel` (`deploy-sentinel KEY --env
<env>`) on post-soak `check` and periodic upstream `recheck` while downstream
environments bake, updated via `clock.py sentinel-update`). All environments
settled (`action: advance`) → `clock.py transition --to learn` (which stamps
`settled: true` on `verification/soak.json` and `soak_settled: true` on
settled `status.sentinel.stages`). Anomaly (`action: incident`) →
`stage: incident`, DM with the evidence and the prepared revert command,
stop; a human decides.

### `learn`

Invoke `learner KEY`. Then `stage: done`, run
`python3 scripts/waves.py cleanup-worktrees --run "<run dir>" --repo "$REPO"`
(also run whenever a run transitions to `stopped`), print the final report
(below), release the lock. Under a dispatcher, also update `_factory/shift.json`.

## Hygiene and accounting

After every stage change and after each invoked skill returns, run
`"$SKILL_DIR/scripts/check-status.sh" "<run dir>/status.json"` (the same
run directory as everywhere here, never a path built from KEY). Any exit other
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

Log a decision when it is made, not at the end: one a person might want to
undo, an assumption, or an answer from a person.
`python3 scripts/decisions.py add --run "<run dir>" --by human|default|agent
--role <role> --question … --choice … [--alt …] --why …`
(`references/state-schema.md` "Decisions"). `clock.py`, `light.py`,
`waves.py` and `split_pr.py` log their own, gate and escalation answers
included. A failed `add` never stops a run.
`clock.py`, `costs.py add`, `light.py` and `report.py plan|finish` print what a
stage should log (`decisions_expected`) and what it did not
(`decisions_missing`, or "decisions not logged" on stderr): run the printed
command once per topic, with `--none "<reason>"` when there was nothing to
decide. They ask once, then record the gap and the run goes on.

## Final report (printed, under one screen)

Open problems first, when there are any. Key, mode, defaults and assumptions
still standing (`decisions.py list --active`), every promise made smaller, dropped
or kept after it broke (topic `bounds`: claim, what it promises now, why, and
`<front door> KEY "D<n>: <what you want instead>"`), rounds (with scope and lane of each), claims and attempts from
the last merged report, known limits, findings deferred to follow-ups, notes left in
`verification/deferred-findings.md`, PR url and merge sha, sentinel verdict,
what `directives.py report --run <run dir>` prints (test runs per role, full
runs stopped), lessons written, last checkpoint, and the path of the state directory.
Last, what `calibrate.py propose --run <run dir>` prints, word for word: nothing,
or one change to the person's rules that only they can make.

## `pipeline tick` and `pipeline dashboard`

Follow `references/heartbeat.md` and `references/dashboard.md` exactly.
`pipeline dashboard` runs `python3 scripts/dashboard.py --home "$FACTORY_HOME"`
(writing `_dashboard.md` and `_dashboard.html` and updating `last_view`),
prints `_dashboard.md`, and resumes any run in `resumable` (`--json`); step 5
of `pipeline tick` passes `--tick` so background renders update `last_tick`
without marking unread lessons viewed. Both are idempotent and safe to run at
any time.

## Harness notes

See `references/harness.md`. Without `Skill`, read the named skill's
`SKILL.md` and follow it inline. Without `Agent`, spawn roles in fresh child
sessions via `session.spawn` + `session.wait` (`isolation: subsession`) when
the profile has `## session`; fall back to running roles inline
(`isolation: same-session`) only when `subsession` is `none`.

## Hard rules

- Never call a vendor tool by name; go through the profile.
- Never write outside `$FACTORY_HOME` and the repository being changed.
- Never skip the valve, the gates in `config.gates`, or the lint on a
  verification report.
- Never guess stage transitions, valve trips, rebase targets, nurse exits
  or soak settlement; run `scripts/clock.py`.
- A missing required capability stops the run with a message naming it.
- Prose that reaches people goes through `voice.polish` first.
