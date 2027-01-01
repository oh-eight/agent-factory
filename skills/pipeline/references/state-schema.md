# State

All state lives under `$FACTORY_HOME` (default `$HOME/.factory`). It is never
committed. It survives worktree deletion and machine restarts because it sits
in the home directory. Every skill reads and writes here and nowhere else
outside the repository it is changing.

```
$FACTORY_HOME/
  config.json                 # see config-schema.md
  profile.md                  # see profile-schema.md
  decisions.jsonl             # what bootstrap and `config` decided (see "Decisions")
  priorities.md               # what each kind of problem costs for this person (see "Calibration")
  signals.jsonl               # append-only: where a person overruled the factory
  proposals.json              # rules proposed from the signals, and what the person said
  _dashboard.md               # rendered atomically by `scripts/dashboard.py`
  _dashboard.html             # zero-token run graph and decision ledger rendered by `scripts/dashboard.py`
  _dashboard.rev.js           # tells an open page that a newer one was written
  _dashboard.watch.lock       # held while `dashboard.py --watch` runs; safe to delete when it does not
  _heartbeat.json             # {last_tick, loop: started|manual|none, idle_since}
  _repos/<owner>-<repo>.md    # cartography cache, one file per repository
  _epics/<KEY>/               # epic-intake output
    context.md  plan.md  graph.json  children/<KEY>.md  children/<KEY>.refined.md  report.md
  _lessons/<date>-<KEY>.md    # learner output per run
  _lessons/INDEX.md           # fingerprint → count, first seen, last seen, status
  _factory/shift.json         # dispatcher state
  _chat/seen.json             # chat-intake watermarks per channel
  _self/<repo>/               # clones the learner edits to propose skill PRs
  _drafts/<slug>/             # a run before it has a tracker key
  tickets/<ID>.md             # file tracker (agnostic fallback)
  <KEY>/                      # one directory per run; KEY is the tracker key
    status.json
    run.log                   # append-only, one line per event: <iso> <stage> <event>
    costs.json                # [{stage, role, model, isolation, started, ended, cost_usd?, tokens_in?, tokens_out?}], written by scripts/costs.py
    decisions.jsonl           # append-only, one decision per line (see "Decisions"); never shown to a verifier
    intake.md                 # the brief as understood, with acceptance criteria
    refine.md                 # ticket-refiner transcript and rewrite, when it ran
    refine/gaps.md            # gap-analyst output; refine/transcript.md during the interview
    sources/NN-<slug>.md      # fetched sources: url, fetched, extract, relevance
    context.md                # prepare output; round deltas appended
    train.json                # decomposer output when the ticket was split
    split-plan.json           # post-build owner/size split plan and minimal covering reviewers (scripts/split_pr.py plan)
    slices.json               # post-build stacked PR slice chain ({id, branch, base_branch, head_sha, owners, reviewers, pr_number, state, pr_body_stack})
    waves.raw.json            # raw multi-package wave proposal from spec-writer
    waves.json                # normalised in-run wave DAG (scripts/waves.py)
    contracts/*               # interfaces parallel packages build against, written before the builders start
    waves/wt-<id>/            # transient per-package git worktrees during spec-task step 5
    spec.md                   # verifier-safe spec (spec-format.md)
    spec-impl-notes.md        # builder-only implementation notes
    history/spec-round-N.md   # spec as built in round N; the next round's delta plan diffs against it
    intent/checks-round-N.md  # copy of round N's intent checks, the next intent-verifier's previous_checks (it may not open build/)
    build/suite.json          # full suite command and its result by commit (scripts/suite.py)
    directives.jsonl          # append-only: each test command a role ran, or was stopped from running (scripts/directives.py)
    build/round-N/
      intent-checks.md  intent-gaps.md  spec-critique.md
      builder.md  builder-<id>.md  builder-consolidate.md  consolidation-conflicts.json  integration.md
      qa.md  security.md  ux.md  mutation.md  burn-in.md
      findings.json           # the reviewers' findings as report.py triage routed them; `note` where a rule of the person's hides one
      fix-files.json  fixers/X<k>.md  fixers/waves.json  builder-X<k>.md   # parallel fixers (spec-task/references/fixers.md)
      mutants/mutate.json  fix-pass-K.md  fix-lane/  diff.patch  changed-files.txt
      summary.md  shots/
    verification/
      round-N-<persona>.md  round-N.md  ledger.json    # <persona> may be a shard: fuzzer-2, retest-2
      deferred-findings.md    # deferred findings (with their tickets) and notes, by round
      baseline-round-N.json   # scripts/baseline.py: the setup command and every claim's check at the verified head
      plan-round-N.json       # scripts/report.py plan: scope, head, rigor, steps, stakes, targets, carried, settled and scripted claims, findings to recheck, personas and their claims, attempts, reviewers and why the others do not run, preflight when setup failed
      red.json                # scripts/baseline.py --red-at: each claim's check as run at the base commit; "red": true means it was seen failing
      soak.json               # {wait_minutes, started_at, settled, settled_at}; mechanical post-merge soak timer settled by scripts/clock.py
      rules-round-N.json      # what the person's rules changed: [{id, claim, rule, triage}]; never shown to a verifier or reviewer
      clusters-round-N.json   # fingerprints judged to be the same break (optional)
      scratch-round-N-<persona>/
    escalation.md
    pain_points.json          # zero-token learner pain-point gate & recurrence summary (scripts/pain_points.py)
    pr.md                     # number, url, draft, body as published
    nurse/log.md  nurse/failure-N.md  nurse/ci-findings.md  nurse/review-findings.md
    sanity.md
    sentinel/log.md  sentinel/baseline.json  sentinel/baseline-<env>.json  sentinel/anomaly-N.md
    research.md | measurement.md | recommendation.md    # non-code modes
```

## `status.json`

```json
{
  "key": "ABC-123",
  "profile": "vendor-a",
  "mode": "code",
  "epic": null,
  "improvement_for": null,
  "stage": "prepare",
  "round": 1,
  "lane": null,
  "light": null,
  "rigor": null,
  "steps": {},
  "factory_version": "0.2.0",
  "harness": "claude-code",
  "repo": {"path": "$HOME/work/repo", "remote": "owner/repo", "base": "main", "base_sha": null},
  "branch": {"name": "prefix-abc-123-slug", "pushed_sha": null},
  "ticket": {"url": "https://…", "summary": "…", "size": "M"},
  "children": [],
  "pr": {"number": null, "url": null, "draft": true, "ready_at": null, "merged_sha": null, "merge_requested_head": null, "merge_requested_at": null},
  "nurse": {"done": false, "passes": 0, "last_head": null, "retries": {}, "blocked": null},
  "review": {"last_seen": null, "checked_at": null, "open_items": 0, "approvals": 0, "required_approvals": null},
  "sanity": {"verdict": null, "head": null, "body_hash": null, "checked_at": null},
  "sentinel": {"live_at": null, "window_end": null, "passes": 0, "environments": [], "stages": {}},
  "gates": ["merge"],
  "pending_gate": null,
  "overrides": {},
  "budget": {},
  "instructions": [],
  "gaps": [],
  "lock": {"owner": null, "since": null},
  "costs": {"spawns": 0, "by_stage": {}, "wall_minutes": 0},
  "history": [{"ts": "…", "event": "created from /factory"}]
}
```

Field rules (checked by `scripts/check-status.sh <status.json>`, which the
pipeline runs after every stage write; it prints one `<field>: <problem>`
line per problem and exit 1, and never repairs the file):

- Required: `key`, `mode`, `stage`, `round`. Every other field is optional;
  extra keys are allowed.
- Types: `key` non-empty string; `profile`, `harness` string; `epic`,
  `pending_gate`, `improvement_for` string or null; `round` integer >= 1;
  `gate_instruction_cursor`, `escalation_instruction_cursor` integer >= 0; `repo`, `branch`,
  `ticket`, `pr`, `nurse`, `review`, `sanity`, `sentinel`, `overrides`,
  `steps`, `budget`, `lock`, `costs` object; `children`, `gates`, `instructions`,
  `gaps`, `history` array; inside `costs`: `spawns` integer >= 0,
  `by_stage`, `by_isolation` object, `wall_minutes`, `cost_usd`, `tokens_in`,
  `tokens_out` and `baseline_*` number >= 0. Other nested objects are
  checked only for being objects.
- `stage` ∈ `intake | prepare | spec | verify | pr | nurse | gated | merge |
  sentinel | incident | learn | done | escalated | stopped`.
- `factory_version`: the factory release (`VERSION`) the run started on.
  Written only by `scripts/version.py check` on the first pipeline pass,
  and again on `--accept`; a run without it is stamped then.
- `light` ∈ `null | true | false`: whether the run is on the light path.
  Written only by `scripts/light.py decide` (`null` until `prepare` sizes
  the ticket). A run turns from `true` to `false` at most once and never
  back; each change appends `light on` or `light off: <reason>` to
  `history[]`. `spec-task` and `adversarial-review` read it; see
  `config-schema.md` `light.*` for what a light run leaves out.
- `rigor` ∈ `null | auto | lean | standard | strict` and `steps{}`: this run's
  tier and step toggles (`spec-task/references/rigor.md`).
- `gate_instruction_cursor` and `escalation_instruction_cursor`: how many
  `instructions[]` there were when the run was gated or escalated, so only a
  later one resumes it. Written by `clock.py`, gone when the run moves on.
- `open_problems`: how many medium problems the run went to its PR with.
  Written by `clock.py` when a round ends OPEN; it turns gate `merge` on.
- `lane` ∈ `null | fix | spec | verify`: how the next round starts. Written by
  `adversarial-review` from `report.py finish` (`fix` when every finding
  that loops is an in-bound code bug on a claim, `verify` when the round
  was INVALID and only verification is run again), read by `pipeline` after
  the valve and by `spec-task`, reset to `spec` by `prepare` and to `null`
  when `spec-task` closes a round.
- `mode` ∈ `code | research | measure | decision | rollout | closeout`.
  A container record under `_epics/<KEY>/status.json` uses `mode: epic`
  with stages `intake | gated | planned | dispatching | done | stopped`.
- `improvement_for` is `null` on normal runs, or `<KEY>` when a run is
  executing a self-improvement follow-up (also recognised via
  `overrides.improvement_for` or a `LEARN-*` key). `scripts/pain_points.py`
  excludes every run with `improvement_for` from cross-run recurrence counts
  and gates off recursive `retrospector` spawns unless `--force` is passed.
- `pending_gate` is the gate name while `stage == gated`, else `null`.
- `overrides{}` is written once by the front door at seed time and never
  changed. Keys the engine reads: `branch_prefix` (prepare), `comment_prefix`
  (review-nurse, pr-sanity-check), `connect` (the pr stage; `none` disables
  the profile's `connect:`), `rigor` and `steps` (`report.py plan`,
  `spec-task`, `clock.py`). Each wins over config and the profile for this
  run only (`status.rigor` and `status.steps` may also be set per run). The
  front door uses it for facts only it can know at seed time, such as which
  runner or worktree the session started in, so a run resumed elsewhere
  keeps the same branch name and prefixes. Anything that seeds a child run
  from a parent (the decomposer's split, `factory --stack`) copies the
  parent's `overrides` verbatim; a child never re-detects.
- `pr.ready_at` is when the PR left draft: set by the `pr` stage when it
  opens the PR ready (`config.pr_ready`), else by the `nurse` stage when it
  calls `pr.ready`. The merge gate only counts green lines after it.
- `budget{}` is the per-run budget override: keys as in
  `config.json.budget` (`max_rounds`, `max_inner_passes`,
  `max_agent_spawns`, `max_wall_minutes`), each a positive integer, and
  `max_cost_usd`, a number. The
  pipeline writes a key only when it applies an `answer:` instruction that
  a human typed as `<front door> KEY <text>` and that raises a budget for
  this run, never from a brief appended by dedupe or chat-intake, a
  `sanity:` line or a stage agent; unlike `overrides{}` it may change
  during the run. A value is at most twice the `config.json` value (the
  governor default when config has none); the pipeline writes a larger ask
  at that cap. The valve reads it before `config.json` and clamps a larger
  value to the cap (`governor.md` "Valve").
- `pr.merge_requested_head` and `pr.merge_requested_at` record the commit SHA
  and UTC timestamp of an in-flight merge submission (`clock.py
  mark-merge-requested`). While `now - merge_requested_at <
  config.merge_stale_seconds` (`900`s default) and the PR head still matches,
  `clock.py` returns `wait_merge_queue`; after `merge_stale_seconds` (or as
  soon as a new head is pushed), `clock.py` retries `merge`.
- `sentinel.environments` (when non-empty on `status.sentinel` or
  `config.sentinel`) configures staged multi-environment rollout (`"dev"` or
  `{name, soak_minutes, recheck_minutes}`), and `sentinel.stages[<env>]`
  tracks `{live_at, version, last_checked_at, soak_settled, soak_settled_at,
  passes, healthy}` via `clock.py sentinel-update`.
- `instructions[]` are strings appended by `<front door> KEY <text>`. Every
  stage reads them at start, applies what it can, and appends
  `applied: <text>` to `history[]`. They are never deleted.
- `gaps[]` lists capabilities that degraded during this run.
- `nurse.blocked` is `{reason, head, job, since}` while CI is broken by
  something other than this change, so the DM fires once per head and job.
- `sanity.head` and `sanity.body_hash` record what was checked; a new head
  or an edited body re-triggers the sanity check and resets `verdict`.
- Every `history[]` entry and run.log line takes its timestamp from
  `date -u +%Y-%m-%dT%H:%M:%SZ` at the moment it is written, never from an
  estimate or a planned time. Entries are appended in clock order; before
  appending, skip an entry whose event text equals the previous entry's.
- `prepare` creates `costs.json` as `[]` when it creates the run
  directory. Every stage appends a `costs.json` row when it starts and
  fills `ended` when it finishes, verify, pr, nurse and merge included,
  and roles run same-session record their real start and end. On reaching
  `learn`, `costs.wall_minutes` is set by `costs.py checkpoint` (active minutes,
  waits for a person left out, `governor.md`); when reported by the harness,
  `costs.py add` also accumulates `cost_usd`, `tokens_in` and `tokens_out`
  on `status.json.costs`, and `costs.py rebase` snapshots
  `baseline_spawns`, `baseline_wall_minutes`, `baseline_cost_usd` and
  `baseline_rounds` when resuming from `escalated`. A run that reaches
  `learn` without `costs.json`, or with `costs.wall_minutes` still 0,
  records `costs: missing` in `gaps[]` before the learner runs.
- Paths are stored with a literal `$HOME` and expanded on read, so the file
  stays valid when the home directory moves.
- If `repo.path` no longer exists on resume, recreate it: `git clone` or
  `git worktree add` from `repo.remote`, then `git checkout branch.name`
  from origin. Record the new path.

## Decisions (`decisions.jsonl`)

One JSON object per line, written only by `scripts/decisions.py add` (or by
the scripts that call it), in a run directory, a draft, `_epics/<KEY>/`, or
directly under `$FACTORY_HOME` for config decisions. Lines are never edited
or removed.

```json
{"id": "D4", "ts": "2026-12-17T10:00:00Z", "stage": "spec", "round": 1, "kind": "decision", "topic": "design",
 "by": "agent", "role": "spec-writer",
 "question": "What does an empty upload return?", "choice": "exit 2 with a message", "alternatives": ["exit 0"],
 "why": "the CLI already refuses bad input this way", "change": null, "assumed": true, "ref": "C4", "supersedes": null}
```

| Field | Meaning |
|---|---|
| `id` | `D<n>`, unique in the file, given by the script |
| `ts` | UTC time it was written |
| `stage`, `round` | where the run was: a `status.json` stage, `refine`, or `config` (home level, `round` null) |
| `topic` | `size`, `assumptions`, `resources`, `bounds`, `stakes`, `added`, `design`, `packages`, `deviations`, `light`, `split`, `gate`, `escalation`, `budget`, `config`; or null |
| `kind` | `decision`; `none`: there was nothing to decide on `topic`, `why` says why; `asked`: a script asked for a missing one (hidden everywhere); `gap`: it stayed missing, shown as "not logged" |
| `by` | `human` (a person said so), `default` (nobody was asked, the default was taken), `agent`, `script` |
| `role` | the agent role or the script's name; required for `agent` and `script` |
| `question`, `choice` | what had to be decided, and what was; one sentence each, both required |
| `alternatives` | the options not taken, `[]` when there were none |
| `why` | the reason, or null |
| `change` | the command that changes it; when null, the dashboard offers `<front door> KEY "<id>: <text>"` for a default, an assumption or a decision on `bounds` of an open run |
| `assumed` | true for a guess nobody confirmed |
| `ref` | what it is about: a config key, claim, package or slice id, or gate name; or null |
| `supersedes` | the id this line replaces, or null |

- A reversal is a new line with `supersedes`. A decision that already stands
  (same question, choice, `by`, `role` and `ref`) is not written twice, so a
  stage can be re-run.
- `add` locks the file while it writes, so parallel builders can share it.
  Readers skip a damaged line; `decisions.py validate --run <dir>` names it.
- Logged by scripts: light or full (`light.py`), an escalation, gate answers
  and the answer to an escalation (`clock.py`), one PR or a stack
  (`split_pr.py`), several packages and why one waits (`waves.py normalise`),
  every claim's stakes and each claim nobody asked for (`spec.py lint --run`),
  a changed promise nobody explained (`report.py plan`),
  and a person's `drop` or `stakes` (`clock.py burst`). Everything else is logged by the skill or role that
  decides it, because its prompt says so.
- Each stage of a code run owes an entry, or a `none` with its reason, per
  topic in the table below. Scripts the run calls anyway ask for it:
  `clock.py burst` lists the topics and the command when `prepare` or `spec`
  is next (`decisions_expected`); `costs.py add` after a role returns,
  `light.py decide`, `report.py plan|finish` and every `clock.py` transition
  name what is missing. A topic is asked for once. If it is still missing at
  the next such call after its stage, a `gap` line is written and the run goes
  on; a later entry on the topic supersedes it. Nothing blocks or fails.

  | Stage | Full run | Light run |
  |---|---|---|
  | `prepare`, round 1 | `size`, `assumptions` | `size` |
  | `spec`, round 1 | `design`, `packages`, `deviations` | `design` |
  | `spec`, later rounds | `deviations` | none |

  `decisions.py expect --run <dir> --stage <stage>` and `check --run <dir>`
  print the same on demand. Runs started before 0.4.2 owe nothing.
- It holds implementation details. Verifiers and the intent-verifier never
  get it; `report.py` lists it as `R5` when one opened it.

## Calibration (`priorities.md`, `signals.jsonl`, `proposals.json`)

All three sit directly under `$FACTORY_HOME`, are written by
`scripts/calibrate.py`, and never leave the machine. Without them problems are
sorted as if nobody had been asked.

- `priorities.md`: one rule per line, `- <kind>: <action>`, then optionally
  `<owner>/<repo> only` and where it came from in brackets. Kinds and actions are
  those of `calibrate.py`. A repository's own rule goes before the general one. A
  person may edit it; a line that is no rule is named and left alone.
- `signals.jsonl`: `{ts, run, repo, did, ref, kind, wants}`, one line each time a
  person overruled the factory. `did` is `drop`, `stakes`, `fix` or `review`, `ref`
  the claim or finding, `wants` the action it speaks for. A damaged line is
  skipped.
- `proposals.json`: `[{kind, repo, action, now, evidence, run, state}]`, `state`
  being `open`, `yes` or `no`. At most one is open, and a run makes at most one.

## Lock

A stage takes the lock by writing `lock.owner` (hostname and process or
session id) and `lock.since`. Another run refuses to proceed while a lock
is younger than 2 hours unless invoked with `--force`. Stages release the
lock on exit, including on error.

## Resumability

Every skill is single-pass and idempotent given `status.json`. Re-running a
stage after a crash either completes it or does nothing. Files are written
whole (temp file then rename) so a half-written artefact is never read.

## Deterministic clock (`scripts/clock.py`)

Stage evaluation and state updates run through `scripts/clock.py`:

- `clock.py decide --run "<run dir>"` computes `{stage, action,
  next_stage, lane, reason, gate, blockers, valve_tripped, rebase_target,
  soak, rollout}` from the state files, git merge-base against `origin/<base>`
  (suppressing `rebase` in `nurse` and `merge` while CI is actively `pending`
  or `retry` for the current head), role-artifact completeness, budget
  baselines (`baseline_rounds`, `baseline_spawns`, `baseline_wall_minutes`,
  `baseline_cost_usd` in `status.json.costs`), `gate: split` on
  `split-plan.json` (`needs_split: true`), post-`pr.ready_at` nurse green
  logs, owner-merge approval waivers (`config.pr_require_approvals: false` with
  `steps.request_reviewers: false`, or round instruction `waive approvals`),
  per-head merge-queue deduplication and `merge_stale_seconds` retry
  (`wait_merge_queue`), external-merge self-healing from `stopped`, `gated`
  and `escalated`, bottom-up sequential slice merge blockers (`predecessor
  slice <id> not yet merged`), `verification/soak.json`, and staged
  multi-environment rollout (`release`, `soak`, `check`, upstream `recheck`,
  `complete`).
- `clock.py transition --run "<run dir>" --to <stage>` writes
  `status.json` and `run.log` atomically with a UTC timestamp, skips
  duplicate consecutive `history[]` events, and stamps `settled: true` on
  `verification/soak.json` (and `soak_settled: true` on settled entries in
  `status.sentinel.stages`) when advancing from `sentinel` to `learn`.
- `clock.py resync --run "<run dir>" [--pr-json <file>]` adopts
  externally opened or merged PRs, reconciles `branch.pushed_sha`, writes
  `pr.md` when missing, and heals `pr`, `gated`, `escalated` or `stopped` into
  `nurse` or `sentinel` without losing `history[]`.
- `clock.py sentinel-update --run "<run dir>" --env <ENV> [--live-at <ISO>] [--version <VER>] [--checked] [--settled]`
  atomically updates `status.sentinel.stages[<ENV>]` and appends to `run.log`.
- `clock.py mark-merge-requested --run "<run dir>" [--head <SHA>]`
  stamps `pr.merge_requested_head` and `pr.merge_requested_at` on `status.json`.
- `clock.py burst --run "<run dir>" [--apply] [--force-burst]`
  respects `config.burst` (default `true`), chains immediate pure state
  transitions, and returns `{steps, final_stage, round, stopped_on, handler,
  next_command, waiting, burst_enabled, applied}` so callers can execute
  `next_command` in a loop until `waiting` is `true` (`WAITING_ACTIONS`).

## Wave DAG and worktree thrift (`scripts/waves.py`)

- `waves.py normalise --in "$RUN/waves.raw.json" --out "$RUN/waves.json" [--spec "$RUN/spec.md"] [--max-files <n>]`
  wires `parallel_group` onto `depends_on` (skipping `skipped` packages),
  rejects cycles (`CYCLE`), intra-group file overlaps (`OVERLAP`), oversized
  packages (`MAX_FILES`), deferred test waves (`DEFERRED_TESTS`), and
  unknown spec claims (`UNKNOWN_CLAIM`).
- `waves.py next --run "$RUN"` and `waves.py mark --run "$RUN" --package <ID> --status <status>`
  schedule and record per-package wave execution (`spec-task/references/waves.md`).
- `waves.py seed-wave --run "$RUN" --repo "$REPO" --package <ID> [--target-branch "$BRANCH"] [--base "$BASE"] [--worktree "$WT"] [--round "$N"]`
  seeds isolated wave branch `<branch>-wave-<id>` (and optional worktree) from
  `<target-branch>` for group `0` or the worktree-free multi-parent merge of
  settled `depends_on` ancestors for group `g > 0`.
- `waves.py consolidate --run "$RUN" --repo "$REPO" [--target-branch "$BRANCH"] [--base "$BASE"] [--round "$N"] [--keep-worktrees]`
  orders `done` packages via a deterministic min-heap (`(parallel_group,
  original_index, id)`), folds commits via `git merge-tree --write-tree` (with
  temporary `GIT_INDEX_FILE` fallback) and multi-parent `git commit-tree`,
  verifies no silent file reversions, updates `refs/heads/<target-branch>`,
  and prunes wave worktrees (exit `0`), or writes
  `build/round-<N>/consolidation-conflicts.json` and exits `2` on conflict or
  silent reversion so `spec-task` spawns `builder` (`mode: consolidate`).
- `waves.py filter-findings --run "$RUN" [--package <ID>] --in <findings.md|json> --out <filtered> [--log <json>] [--pre-pr]`
  drops findings owned exclusively by active sibling wave packages
  (`exclusive_to_sibling_package`) and pre-PR procedural false positives
  (`pre_pr_procedural`) while recording `filtered_out_of_scope` (`## Filtered
  out of scope` in Markdown and JSON in `--log`).
- `waves.py cleanup-worktrees --run "$RUN" --repo "$REPO" [--role <role>] [--dry-run]`
  marks read-only roles (`cartographer`, `decomposer`, `spec-writer`,
  `intent-verifier`, `spec-critic`, `security`, `retrospector`) as needing
  no extra worktree, removes completed wave worktrees (`waves/wt-<id>`),
  and sweeps all `<RUN>` worktrees once `stage` enters `pr`, `nurse`,
  `merge`, `sentinel`, `learn`, `done`, or `stopped` while preserving
  `refs/heads/*` branches.

## Zero-token pain-point gate (`scripts/pain_points.py`)

- `pain_points.py --run "<run dir>" [--home "$FACTORY_HOME"] [--out "$FACTORY_HOME/<KEY>/pain_points.json"] [--min-recurrence 2] [--force]`
  normalises volatile tokens (UUIDs, timestamps, `#<n>` / `<KEY>` refs, SHAs,
  pass/round ratios, durations), extracts strong and soft pain-point signals
  across `<KEY>/` and non-improvement sibling runs, excludes any run with
  `improvement_for` set (or `LEARN-*`), and writes `<KEY>/pain_points.json`
  with `should_run_retrospector` so clean Round-1 runs complete `learn` with
  zero model spawns.

## Post-build stacked PR splitter (`scripts/split_pr.py`)

- `split_pr.py plan --repo "$REPO" --base "<base>" [--head HEAD] [--max-files 15] --out "$RUN/split-plan.json"`
  parses `.github/CODEOWNERS` / `CODEOWNERS` / `.gitlab/CODEOWNERS` /
  `docs/CODEOWNERS` (last-match-wins, empty-owner rule clears owners) and
  hierarchical per-directory `OWNERS` (`set noparent`, `per-file`), pairs
  test and fixture files with their changed source modules, computes
  `needs_split` (disjoint owner groups or `> max_files`), orders slices
  bottom-up, and picks a minimal set-cover `reviewers` list per slice.
- `split_pr.py apply --repo "$REPO" --base "<base>" --source-branch "<branch>" --plan "$RUN/split-plan.json" --out "$RUN/slices.json" [--branch-prefix <prefix>]`
  builds stacked slice commits via a temporary `GIT_INDEX_FILE` without
  touching the working tree, verifies `<last_slice>^{tree}` equals
  `<source-branch>^{tree}` byte-for-byte (`verified_identical: true`), and
  writes `slices.json` with `pr_body_stack`.
- `split_pr.py render-stack --slices "$RUN/slices.json" [--set-pr S1=101,S2=102] [--set-url ...] [--set-state S1=merged]`
  stamps PR numbers, URLs and states onto `slices.json` and refreshes each
  slice's `## Stack` block.

## Zero-token dashboard (`scripts/dashboard.py`)

- `dashboard.py [--home "$FACTORY_HOME"] [--md <path>] [--html <path>] [--json] [--now <ISO>]`,
  or `--watch [SECONDS] [--open] [--idle MINUTES]` to keep both current (`dashboard.md`),
  reads `$FACTORY_HOME` (`config.json`, `profile.md`, `_heartbeat.json`,
  `_factory/shift.json`, `_epics/*/`, `_lessons/`, and every `<KEY>/`),
  enriches each run via `clock.py`, `costs.py`, `waves.py`, `spec.py` and
  `report.py`, and writes `_dashboard.md` and `_dashboard.html` atomically.
  With `--json`, prints structured KPIs, `resumable[]` (expired locks > 2 h
  and answered gates or escalations), `home_decisions[]` and each run's
  `decisions[]`.
