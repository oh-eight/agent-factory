# Rigor tiers and step toggles

Controls how much verification depth and optional build work a ticket gets,
from a quick one-line fix (`lean`) to security-sensitive changes (`strict`).

## Resolution order

`scripts/report.py plan` and `spec-task` resolve `rigor` in this order:

1. `--rigor <auto|lean|standard|strict>` passed to `report.py plan`
2. `status.json.overrides.rigor`
3. `status.json.rigor`
4. `config.json.rigor`
5. `"auto"`

When the raw value is `"auto"`, `resolve_rigor` decides deterministically from
`status.ticket.size`, live claims in `spec.md`, and `config.strict_security`:

1. Live `type: security` claim present and (`config.strict_security` is `true`
   or `ticket.size` is `L` or `XL`) -> `strict`.
2. No live `type: security` claim, and either `ticket.size` is `S` or
   (`ticket.size` is `M` with no `waves.json` and at most 4 live claims) ->
   `lean`. An `S` run whose `status.json.light` is `false` (it turned full,
   or `config.light.mode` is `off`) is `standard` instead.
3. Every other case (`M` with 5+ claims or waves, `L` or `XL` without
   security, `S` with a `security` claim when `strict_security` is `false`,
   or unset `ticket.size`) -> `standard`.

`report.py plan` stamps `"rigor"`, `"steps"` and `"rigor_settings"` into
`verification/plan-round-N.json`.

## Light runs

A light run (`light-path.md`) is `lean` under `auto`, so it gets one
verifier (the `fuzzer`, never the `stranger`) and `[1, 2]` attempts. Where
the two differ, the light path wins: step 7 still runs `mutate.py`, and
burn-in uses `config.light.burn_in_runs`. An explicit `rigor` wins over the
light path: `standard` or `strict` makes `light.py decide` answer `full:
rigor <tier>`, and an explicit `lean` skips step 7 as in the table.

## Tier behaviour

| Stage / setting | `lean` | `standard` | `strict` |
|---|---|---|---|
| `spec-task` step 7 (`mutation`) | Skipped (`skipped: rigor=lean` in `mutation.md`) unless `steps.mutation` is explicitly `true` or the run is light under `auto` | Mechanical `mutate.py`; `mutation-auditor` on survivors (or `mode: full` on exit 2 in round 1 or exit 3) | Mechanical `mutate.py` plus mandatory `mutation-auditor` (`mode: judge` on survivors, `mode: full` even on exit 0) |
| `spec-task` step 8 burn-in | `min(burn_in_runs, 2)` runs per test | `burn_in_runs` (default 5) runs per test | `max(burn_in_runs, 5)` runs per test |
| `spec-task` step 8 `--red-at` | Optional unless a scriptable claim uses `cover: exhaustive` | Run for new or reworded checks; green-at-base checks go once to `spec-writer` | Mandatory; a claim check that still passes at the base commit blocks closing the round |
| `report.py plan` full-round personas | Single verifier (`stranger` when all targets are `ux`, else `fuzzer` or first in `config.personas`) unless `config.verify.partition` is set | Type-partitioned (`PARTITION` table) | `security` and `negative` claims go to every configured persona; other types follow `PARTITION` |
| `report.py plan` delta-round personas | `retest` (plus `attacker` if a `security` target is forced) | `retest`, plus `attacker` on `security` targets | `retest`, plus `attacker` on both `security` and `negative` targets |
| `report.py plan` attempt ranges | `[1, 2]` for every claim type unless `config.verify` sets `min_attempts`, `max_attempts` or `attempts` | `default: [3, 6]`, `functional`/`perf`/`compat: [2, 4]`, `ux: [1, 2]` | `default: [3, 6]`, `functional`/`perf`/`compat: [3, 6]`, `ux: [1, 2]` (unless overridden in `config.verify`) |

Explicit `config.verify` keys (`partition`, `min_attempts`, `max_attempts`,
`attempts`, `scripted`) always win over tier defaults.

## Step toggles (`steps.*`)

Merged from defaults -> `config.steps` -> `status.steps` ->
`status.overrides.steps`:

| Key | Default | Effect |
|---|---|---|
| `steps.mutation` | `true` | `false` (or `config.mutation: false`) skips `spec-task` step 7 in every tier (`skipped: steps.mutation=false`). Explicit `true` keeps mutation active in `lean` |
| `steps.ux` | `true` | `false` skips spawning the `ux` role in `spec-task` step 6 and writes `skipped: steps.ux=false` to `ux.md` |
| `steps.sentinel` | `true` | `false` makes `clock.py` advance `merge` (and merged `nurse` / `resync` states) straight to `learn`, skipping `sentinel` |
| `steps.split_pr` | `false` | `true` permits splitting large single-ticket diffs into stacked slice PRs (`slices.json`) |
| `steps.request_reviewers` | `false` | `true` requests reviewers when a PR leaves draft (`pr.ready`) |
