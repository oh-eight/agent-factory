# State

All state lives under `$FACTORY_HOME` (default `$HOME/.factory`). It is never
committed. It survives worktree deletion and machine restarts because it sits
in the home directory. Every skill reads and writes here and nowhere else
outside the repository it is changing.

```
$FACTORY_HOME/
  config.json                 # see config-schema.md
  profile.md                  # see profile-schema.md
  _dashboard.md               # rendered by `pipeline dashboard`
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
    costs.json                # [{stage, role, model, isolation, started, ended}], written by scripts/costs.py
    intake.md                 # the brief as understood, with acceptance criteria
    refine.md                 # ticket-refiner transcript and rewrite, when it ran
    refine/gaps.md            # gap-analyst output; refine/transcript.md during the interview
    sources/NN-<slug>.md      # fetched sources: url, fetched, extract, relevance
    context.md                # prepare output; round deltas appended
    train.json                # decomposer output when the ticket was split
    spec.md                   # verifier-safe spec (spec-format.md)
    spec-impl-notes.md        # builder-only implementation notes
    history/spec-round-N.md   # spec as built in round N; the next round's delta plan diffs against it
    intent/checks-round-N.md  # copy of round N's intent checks, the next intent-verifier's previous_checks (it may not open build/)
    build/round-N/
      intent-checks.md  intent-gaps.md  spec-critique.md
      builder.md  qa.md  security.md  ux.md  mutation.md  burn-in.md
      checks.json  mutants/mutate.json  fix-pass-K.md  fix-lane/
      summary.md  deferred.md  shots/
    verification/
      round-N-<persona>.md  round-N.md  ledger.json    # <persona> may be a shard: fuzzer-2, retest-2
      deferred-findings.md    # deferred findings (with their tickets) and notes, by round
      baseline-round-N.json   # scripts/baseline.py: the setup command and every claim's check at the verified head
      plan-round-N.json       # scripts/report.py plan: scope, head, targets, carried and scripted claims, findings to recheck, personas and their claims, attempt ranges, preflight when setup failed
      red.json                # scripts/baseline.py --red-at: each claim's check as run at the base commit; "red": true means it was seen failing
      clusters-round-N.json   # fingerprints judged to be the same break (optional)
      scratch-round-N-<persona>/
    escalation.md
    pr.md                     # number, url, draft, body as published
    nurse/log.md  nurse/failure-N.md  nurse/ci-findings.md  nurse/review-findings.md
    sanity.md
    sentinel/log.md  sentinel/baseline.json  sentinel/anomaly-N.md
    research.md | measurement.md | recommendation.md    # non-code modes
```

## `status.json`

```json
{
  "key": "ABC-123",
  "profile": "vendor-a",
  "mode": "code",
  "epic": null,
  "stage": "prepare",
  "round": 1,
  "lane": null,
  "light": null,
  "factory_version": "0.2.0",
  "harness": "claude-code",
  "repo": {"path": "$HOME/work/repo", "remote": "owner/repo", "base": "main", "base_sha": null},
  "branch": {"name": "prefix-abc-123-slug", "pushed_sha": null},
  "ticket": {"url": "https://…", "summary": "…", "size": "M"},
  "children": [],
  "pr": {"number": null, "url": null, "draft": true, "ready_at": null, "merged_sha": null},
  "nurse": {"done": false, "passes": 0, "last_head": null, "retries": {}, "blocked": null},
  "review": {"last_seen": null, "open_items": 0},
  "sanity": {"verdict": null, "head": null, "body_hash": null, "checked_at": null},
  "sentinel": {"live_at": null, "window_end": null, "passes": 0},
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
  `pending_gate` string or null; `round` integer >= 1; `repo`, `branch`,
  `ticket`, `pr`, `nurse`, `review`, `sanity`, `sentinel`, `overrides`,
  `budget`, `lock`, `costs` object; `children`, `gates`, `instructions`,
  `gaps`, `history` array; inside `costs`: `spawns` integer >= 0,
  `by_stage` object, `wall_minutes` number >= 0. Other nested objects are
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
- `lane` ∈ `null | fix | spec | verify`: how the next round starts. Written by
  `adversarial-review` from `report.py finish` (`fix` when every finding
  that loops is an in-bound code bug on a claim, `verify` when the round
  was INVALID and only verification is run again), read by `pipeline` after
  the valve and by `spec-task`, reset to `spec` by `prepare` and to `null`
  when `spec-task` closes a round.
- `mode` ∈ `code | research | measure | decision | rollout | closeout`.
  A container record under `_epics/<KEY>/status.json` uses `mode: epic`
  with stages `intake | gated | planned | dispatching | done | stopped`.
- `pending_gate` is the gate name while `stage == gated`, else `null`.
- `overrides{}` is written once by the front door at seed time and never
  changed. Keys the engine reads: `branch_prefix` (prepare), `comment_prefix`
  (review-nurse, pr-sanity-check), `connect` (the pr stage; `none` disables
  the profile's `connect:`). Each wins over config and the profile for this
  run only. The front door uses it for facts only it can know at seed
  time, such as which runner or worktree the session started in, so a run
  resumed elsewhere keeps the same branch name and prefixes. Anything that
  seeds a child run from a parent (the decomposer's split, `factory
  --stack`) copies the parent's `overrides` verbatim; a child never
  re-detects.
- `pr.ready_at` is when the PR left draft: set by the `pr` stage when it
  opens the PR ready (`config.pr_ready`), else by the `nurse` stage when it
  calls `pr.ready`. The merge gate only counts green lines after it.
- `budget{}` is the per-run budget override: keys as in
  `config.json.budget` (`max_rounds`, `max_inner_passes`,
  `max_agent_spawns`, `max_wall_minutes`), each a positive integer. The
  pipeline writes a key only when it applies an `answer:` instruction that
  a human typed as `<front door> KEY <text>` and that raises a budget for
  this run, never from a brief appended by dedupe or chat-intake, a
  `sanity:` line or a stage agent; unlike `overrides{}` it may change
  during the run. A value is at most twice the `config.json` value (the
  governor default when config has none); the pipeline writes a larger ask
  at that cap. The valve reads it before `config.json` and clamps a larger
  value to the cap (`governor.md` "Valve").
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
  waits for a person left out, `governor.md`); a run that reaches `learn` without `costs.json`, or with
  `costs.wall_minutes` still 0, records `costs: missing` in `gaps[]`
  before the learner runs.
- Paths are stored with a literal `$HOME` and expanded on read, so the file
  stays valid when the home directory moves.
- If `repo.path` no longer exists on resume, recreate it: `git clone` or
  `git worktree add` from `repo.remote`, then `git checkout branch.name`
  from origin. Record the new path.

## Lock

A stage takes the lock by writing `lock.owner` (hostname and process or
session id) and `lock.since`. Another run refuses to proceed while a lock
is younger than 2 hours unless invoked with `--force`. Stages release the
lock on exit, including on error.

## Resumability

Every skill is single-pass and idempotent given `status.json`. Re-running a
stage after a crash either completes it or does nothing. Files are written
whole (temp file then rename) so a half-written artefact is never read.
