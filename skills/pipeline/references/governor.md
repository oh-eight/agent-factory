# Governor: models, budgets, accounting

## Models per role

`config.json.models` overrides any row. `inherit` means the model of the
calling session.

| Role | `model` |
|---|---|
| classifier judgement, spec-writer, intent-verifier, spec-critic, verifier (all personas), epic-planner | inherit |
| builder, qa, security, mutation-auditor, decomposer, researcher, measurer, retrospector | opus |
| cartographer, child-enricher, ux, sanity-reviewer, build-nurse, review-nurse, deploy-sentinel, factory, chat-intake, tick, discovery | sonnet |

On a light run (`status.json.light`) the security reviewer runs at light
depth on `config.light.security_model` (default `sonnet`); `models.security`
wins when set.

## Budgets

`config.json.budget` defaults:

| Key | Default | Meaning |
|---|---|---|
| `max_rounds` | 5 | verifier rounds per budget window |
| `max_inner_passes` | 3 | builder fix passes inside one `spec-task` round |
| `max_agent_spawns` | 60 | isolated role spawns (`Agent` and `session.spawn` calls) per budget window |
| `max_wall_minutes` | 240 | active minutes from the first `prepare` to CLEAN, waits for a person left out |
| `max_round_minutes` | 60 | target for one round's active minutes; reported, never trips the valve |
| `max_cost_usd` | 0 | USD spend cap per budget window (`0` disables the cap; `> 0` trips the valve when exceeded) |

Exceeding any budget except `max_round_minutes` (a target, not a valve)
trips the valve (below, and `pipeline/SKILL.md`
"Valve"): the run escalates with the checkpoint attached.

## Valve

`pipeline/scripts/valve.sh <run dir>` evaluates the valve from the files
in a run directory and prints one line: `ok` (exit 0) or the reason of the
first condition that holds, in the order below (exit 3). Exit 2 means it
could not evaluate an input (stdout empty); the pipeline escalates then
too. N is `status.json.round`. A missing optional file (`verification/`,
`build/`, `nurse/`, `costs.json`, `run.log`, `config.json`) trips nothing;
one that is present but unreadable or malformed is exit 2. Fingerprints
are printed JSON-encoded, with every code point outside printable ASCII
as `\uXXXX`. On exit 2, stderr names files inside the run directory
relative to it; the pipeline appends it to `run.log` with every line
prefixed `stderr: `, never to `escalation.md` or a tracker comment.

| # | Trips when | Reason line |
|---|---|---|
| 1 | `round >= max_rounds` | `tripped: max_rounds round=N limit=M` |
| 2 | the same fingerprint in rounds N-1 and N after a fix attempt: an entry of `verification/ledger.json` with `status: open` whose `rounds` holds N-1 and N (the first key in byte order), else a `### F-` line of `nurse/ci-findings.md` in a `# CI findings round R` section with R = N-1 or N whose `repeat-of:` is set and not `none` (a `### F-` line before any `# CI findings round` heading belongs to no round and is ignored) | `tripped: repeat fingerprint="<fp>" source=ledger rounds=N-1,N`, else `tripped: repeat fingerprint="<fp>" source=ci-findings round=R` |
| 3 | the first `verdict:` line of `verification/round-<N-1>.md` and of `round-<N>.md` is `BLOCKED` | `tripped: blocked twice rounds=N-1,N` |
| 4 | the same with `INVALID` | `tripped: invalid twice rounds=N-1,N` |
| 5 | `build/round-N/builder.md` or a `build/round-N/builder-fix-*.md` has a line under `## Decisions needed` that is not blank or `none` | `tripped: decision needed round=N` |
| 6 | a budget is exceeded, checked as `max_agent_spawns`, then `max_wall_minutes`, then `max_inner_passes` | `tripped: budget <key> used=U limit=L` |

Budget limits, per key, first that is set: `status.json.budget.<key>` (a
per-run override; the pipeline writes it only from an `answer:`
instruction a human typed as `<front door> KEY <text>`, never from a
dedupe or chat-intake brief, a `sanity:` line or a stage agent), then
`budget.<key>` in the `config.json` beside the run directories (the run
directory's parent; the script does not read `FACTORY_HOME`), then the
default in the table above. A `status.json.budget.<key>` above twice the
`config.json` value (or the default when config has none) counts as twice
that value; going further needs a `config.json` edit. Used amounts and
comparisons:

- `max_agent_spawns`: the larger of `status.json.costs.spawns` and the
  number of `costs.json` entries (a JSON array, or one object per line);
  trips when used > limit.
- `max_wall_minutes`: the larger of `status.json.costs.wall_minutes`
  and the `wall=` of the last `run.log` checkpoint line, both floored
  (250.5 counts as 250); trips when used > limit. A checkpoint line is one
  whose first field is exactly a `YYYY-MM-DDTHH:MM:SSZ` stamp (month
  01–12, day 01–31, hour 00–23, minute and second 00–59; no calendar
  check, no fraction, offset or basic format) and whose second is
  `checkpoint`, so a `stderr: ` line in `run.log` is never one. It is not derived from `costs.json` timestamps, which
  include time spent escalated or at a gate.
- `max_inner_passes`: the number of `build/round-N/fix-pass-*.md`; trips
  when used > limit, or used = limit and `build/round-N/summary.md` says
  `outcome: blocked` (the cap stopped the round with blocking findings
  open).

A run exactly at a spawn or wall limit, or at the inner-pass limit with
`outcome: complete`, prints `ok`.

## Accounting

Every role invocation (`Agent`, `session.spawn`, or inline) is recorded with
`scripts/costs.py`, which appends one row to `<KEY>/costs.json` and keeps
`status.json.costs` (`spawns`, `by_stage`, `by_isolation`, `wall_minutes`,
and optional `cost_usd`, `tokens_in`, `tokens_out`) in step. Both `subagent`
and `subsession` count as isolated spawns (`status.json.costs.spawns` and
`budget.max_agent_spawns`); `--same-session` does not:

```bash
python3 scripts/costs.py add --run "$FACTORY_HOME/<KEY>" --stage spec --role builder \
  --model opus --started "<iso taken before the call>" \
  [--subsession | --same-session | --isolation subagent|subsession|same-session] \
  [--cost-usd 0.42 --tokens-in 18000 --tokens-out 2400]
```

```json
{"stage": "spec", "role": "builder", "model": "opus", "isolation": "subsession", "started": "<iso>", "ended": "<iso>", "cost_usd": 0.42, "tokens_in": 18000, "tokens_out": 2400}
```

After every round, `python3 scripts/costs.py checkpoint --run … --round N`
evaluates `(used - baseline)` against the active budget window, appends the
checkpoint line to `run.log`, and exits 1 when a budget is exceeded:

```
<iso> checkpoint round=2 spawns=14/60 wall=58/240min inner=1/3 round_wall=41/60min cost_usd=1.85/5.00
```

(`cost=$<used>/$<max>` appears when `max_cost_usd > 0`, `cost=$<used>` when
`cost_usd > 0` and `max_cost_usd` is `0`, and nothing when neither is set.)

`inner` counts the fix passes of the round (`build/round-N/builder-fix-*.md`);
`--inner K` overrides it. `round_wall` is the active minutes since the
round's first `prepare`, `spec` or `verify` start line. It is measured
against `budget.max_round_minutes` (default 60), a target and not a
valve: a round over it prints `slow: round N took M min, target T` and
the run goes on. Read `costs.py summary` to see which step ran long.

When a human resumes an `escalated` run via `<front door> KEY go`, run
`python3 scripts/costs.py rebase --run "$FACTORY_HOME/<KEY>" [--round N]`.
It records `baseline_spawns`, `baseline_wall_minutes`, `baseline_cost_usd`
and `baseline_rounds` on `status.json.costs` without erasing lifetime
`spawns`, `wall_minutes`, `cost_usd` or `by_stage`, and appends
`<iso> costs rebased spawns=<n> wall=<m>min cost=$<c> round=<r>` to
`run.log`, giving the resumed run a fresh budget window.

`wall` counts active minutes: from the first `run.log` line or
`costs.json` row to now, less every wait for a person. A wait starts at a
`run.log` line of stage `escalated`, `gated`, `stopped` or `incident` and
ends at the next line of another stage, at a `<stage> resume` line, or at
an agent row that starts. `checkpoint` and `costs rebased` lines change
nothing. A run that stops without one of those lines (a crash, a killed
session) keeps counting until it resumes, so write the stage line whenever
a run stops on purpose.

`python3 scripts/costs.py summary --run …` prints rows, minutes, USD spend
and token counts (when present) by stage, by role and by isolation,
followed by a `total:` line (including current-window figures when rebased).

The final report and the dashboard show the last checkpoint. The learner
reads `costs.json` to report where time goes.
