# Heartbeat (`<front door> tick`)

`pipeline KEY` drives every non-waiting transition immediately via its
event-driven burst loop (`config.burst`, default `true`), so a run never
sits idle for 15 minutes between stages it can execute right now (`intake ->
prepare -> spec -> verify -> pr`, `verify` findings -> next round, draft
promotion, un-gated merge -> `sentinel`, elapsed soak -> `learn -> done`).
One recurring `tick` pass watches only external waits: CI runs, human
reviews and approvals, deploy and soak windows, gate or escalation answers,
dispatch slots, and chat channels. As soon as an external wait clears,
`tick` runs `clock.py burst --run "$FACTORY_HOME/<KEY>" --apply` and drives
the next burst until the run reaches another wait or `done`. There is one
loop per machine, not one per PR.

## Starting it

The front door starts the loop the first time a run reaches a stage that
needs it (`nurse`, `sentinel`, an open shift, a configured chat channel):

1. `loop` skill available → invoke it with `15m <front door> tick`.
2. Else `CronCreate` with the prompt `<front door> tick` every 15 minutes.
3. Else print the command once and write `loop: manual` to
   `_heartbeat.json`.

Record `loop: started` and never start a second one; check
`_heartbeat.json` first.

## One pass

1. Read `_heartbeat.json`, `config.json.heartbeat` (intervals per pass
   type: `nurse` 15, `sentinel` 15, `factory` 30 for the dispatcher, `chat` 30 minutes).
2. For every `<KEY>/status.json` with stage not in `done | incident` (use
   `python3 scripts/clock.py decide --run "$FACTORY_HOME/<KEY>"` to inspect
   gated, escalated or stopped runs for new instructions), using the profile
   stamped on that run:
   - `nurse`:
     1. If an external PR change happened, reconcile with
        `python3 scripts/clock.py resync --run "$FACTORY_HOME/<KEY>" --pr-json <file>`.
     2. Run `build-nurse` and `review-nurse` passes if their interval
        elapsed; run `pr-sanity-check` once if `sanity.verdict` is null.
     3. If `status.json` re-read after those passes still says `stage: nurse`
        (a finding sends the run back to `prepare` and ends this bullet),
        evaluate `python3 scripts/clock.py decide --run "$FACTORY_HOME/<KEY>" --approvals <got> --required-approvals <req>`:
        - `rebase` (suppressed automatically while CI is `pending` or `retry`
          for the current head) → rebase onto `rebase_target` (shifted
          automatically when a predecessor in `train.json` or `slices.json`
          merged), push, and stay in `nurse`.
        - `promote_draft` (`nurse.done`, `sanity.verdict == MATCH`,
          `review.open_items == 0`, `pr.draft` true) → call `pr.ready(n)`
          (and `pr.request_reviewers(n, reviewers)` from the matching slice
          in `slices.json` or `split-plan.json` when
          `steps.request_reviewers` is `true`), set `pr.draft = false`,
          `pr.ready_at` and `nurse.done = false`, and stay in `nurse`.
        - `open_gate` (`gate: merge`) or `merge` (only after `pr.draft` is
          false, `nurse/log.md` has a `green` line for the current head
          timestamped strictly after `pr.ready_at`, and required approvals
          are met or waived via `config.pr_require_approvals: false` with
          `steps.request_reviewers: false` / round instruction `waive
          approvals`) → transition via `clock.py transition` to `gated`
          (`--pending-gate merge`) or `merge` (recording in-flight merge
          requests via `clock.py mark-merge-requested`). Review bots start on
          ready-for-review, so a green from the draft phase never counts.
        - `advance` (after a non-final stacked slice merged so `clock.py burst --apply`
          retargets `status` to the next slice in `nurse` or `pr`) or
          `create_pr` (opening the next slice's PR) → run
          `clock.py burst --run "$FACTORY_HOME/<KEY>" --apply` and execute
          the returned handler when non-waiting.
        - `wait_nurse` or `wait_merge_queue` → wait for the next pass (`merge`
          retries automatically once `config.merge_stale_seconds` elapses or a
          new head is pushed).
   - `sentinel` → evaluate `clock.py decide`: on staged multi-environment
     rollouts (`sentinel.environments`), run `deploy-sentinel <KEY> --env <env>`
     on `release` (to poll `deploy.live_status(pr, env)`), post-soak `check`,
     or periodic upstream `recheck`, updating `status.sentinel.stages[<env>]`
     with `clock.py sentinel-update` (on single-window runs, run a
     `deploy-sentinel` pass); then run
     `python3 scripts/clock.py burst --run "$FACTORY_HOME/<KEY>" --apply`.
     When no `sentinel/anomaly-*.md` exists and all rollout environments (or
     `verification/soak.json` / `sentinel.window_end`) have settled, `clock.py`
     stamps settlement and returns `run_learn` (`learner <KEY>`): execute
     `learner` and advance straight to `done` in the same burst without waiting
     another tick.
   - `learn` → run `learner`, record `learn done`, then run
     `clock.py burst --run "$FACTORY_HOME/<KEY>" --apply` to reach `done`.
   - `gated`, `escalated` or `stopped` where `clock.py decide` returns
     `resume`, `resume_from_escalation` or `advance` (for example when a human
     merged the PR externally) → run `clock.py resync` when external PR
     metadata changed, then resume `pipeline KEY` (which rebases the budget
     window when resuming from `escalated` and drives the burst loop).
   - `prepare`, `spec`, `verify`, `pr` or `merge` reached from a nurse pass
     (CI findings, review findings, a sanity verdict, or an un-gated merge)
     and no live lock → run
     `clock.py burst --run "$FACTORY_HOME/<KEY>" --apply` and drive
     `pipeline KEY` so the next burst runs immediately without waiting
     another tick.
   - any stage with an expired lock (older than 2 hours) and no progress →
     resume the run.
3. `_factory/shift.json` open → run a `dispatcher` pass (fill slots,
   re-evaluate epic ready sets).
4. `config.json.chat_channels` non-empty → run a `chat-intake` pass.
5. Run `python3 scripts/dashboard.py --home "$FACTORY_HOME" --tick` to write
   `_dashboard.md` and `_dashboard.html` atomically and update
   `_heartbeat.json.last_tick` without advancing `last_view` (see
   `dashboard.md`).
6. Send one `chat.dm` only if a run changed to `nurse: green`, `gated`,
   `escalated`, `merge`, `incident` or `done` during this pass; one message
   listing all changes.
7. Nothing active → print one line, set `idle_since` if unset. After 24 h
   idle, remove the loop (`loop` skill stop, or the cron entry) and set
   `loop: none`.

A pass is idempotent: running it twice in a row changes nothing the second
time. Every sub-pass is the existing single-pass skill; `tick` only decides
what is due and in which profile.
