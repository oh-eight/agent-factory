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
| `max_wall_minutes` | by size: S 40, M 60, L 90, XL 120; 240 with no size | active minutes from the first `prepare`, waits for a person left out |
| `max_round_minutes` | 60 | target for one round's active minutes; reported, never trips the valve |
| `max_cost_usd` | 0 | USD spend cap per budget window (`0` disables the cap; `> 0` trips the valve when exceeded) |

## At a limit

When the rounds, the time or the agents of a run are used up, what happens
depends on what is still failing:

- A high-stakes claim, or something nobody could judge → the valve stops the
  run for a person.
- Nothing of high priority → no more fix rounds. Triage leaves them `open`, the
  verdict is OPEN, and the PR opens with them on top, waiting at the `merge`
  gate. Such a PR is never called clean.
- Nothing yet verified → what was built is still verified once, and a high
  finding of that first round gets one fix round with everything else found
  beside it, up to twice the time budget. After that the plain limit holds.

`max_inner_passes` and `max_cost_usd` always stop the run.

## Valve

`scripts/clock.py` evaluates the valve in stage `verify` from the files in
the run directory. `decide` and `burst` return `action: escalate` with every
condition that holds in `blockers`, in the order below. N is
`status.json.round`. A missing optional file (`verification/`, `build/`,
`nurse/`, `costs.json`, `run.log`, `config.json`) trips nothing; one that is
present but unreadable or malformed trips it with `valve could not evaluate:
<file>: <problem>`. (A `config.json` or `status.json` that is not JSON makes
`clock.py` exit 2 with nothing on stdout.) Fingerprints are printed
JSON-encoded in ASCII.

| # | Trips when | Reason |
|---|---|---|
| 1 | rounds in this window `>= max_rounds`, and more than medium findings loop | `max_rounds reached (N/M)` |
| 2 | the same high-stakes fingerprint in rounds N-2, N-1 and N: an entry of `verification/ledger.json` with `status: open` whose `rounds` holds all three. After the second time the spec decides whether the claim can be promised (`spec-format.md`, "When a promise does not hold"); it broke again after that | `repeat open fingerprint "<fp>" in rounds N-2, N-1 and N` |
| 3 | a `### F-` line of `nurse/ci-findings.md` in a `# CI findings round R` section with R = N-1 or N whose `repeat-of:` is set and not `none` (a line before any such heading belongs to no round and is ignored) | `repeat CI finding "<fp>" in round R` |
| 4 | rounds N-1 and N are both `BLOCKED`, or both `INVALID` | `two consecutive BLOCKED rounds (N-1, N)` |
| 5 | a builder report of round N has a line under `## Decisions needed` that is not blank or `none` | `builder reported decisions needed` |
| 6 | a budget is exceeded, as "At a limit" says | `spawns U > L`, `wall_minutes U > L`, `inner_passes U > L`, `cost_usd U > L` |

1 to 4 apply only to a round that came back FINDINGS, BLOCKED or INVALID. 5 and 6 are
checked before a verification round is spawned as well. A `summary.md` that
says `outcome: blocked` escalates on its own, before the valve.

Budget limits, per key: the default in the table above, then
`budget.<key>` in `config.json`, then `status.json.budget.<key>` (a per-run
raise; the pipeline writes it only from an `answer:` instruction a human
typed as `<front door> KEY <text>`, never from a dedupe or chat-intake
brief, a `sanity:` line or a stage agent). A per-run value above twice the
`config.json` value (or the default when config has none) counts as twice
that value (for time without a config value: twice 240); going further needs a
`config.json` edit. `costs.py checkpoint`
and the dashboard use the same limits. Used amounts, each less its
`baseline_*` in `status.json.costs` after a resume:

- `max_agent_spawns`: the larger of `status.json.costs.spawns` and the
  isolated rows of `costs.json` (a JSON array, or one object per line).
- `max_wall_minutes`: the larger of `status.json.costs.wall_minutes` and the
  `wall=` of the last `run.log` checkpoint line since the last `costs
  rebased` line (it is already net of the baseline), both floored. A
  checkpoint line is one whose first field is exactly a
  `YYYY-MM-DDTHH:MM:SSZ` stamp and whose second is `checkpoint`, so a
  `stderr: ` line is never one.
- `max_inner_passes`: the larger of the round's pass reports
  (`builder-fix-*.md`, `builder-consolidate*.md`) and its
  `fix-pass-*.md` files.

A run exactly at a limit does not trip. `clock.py burst --apply` logs a trip
in `decisions.jsonl` with its reasons, and `clock.py` logs the answer the run
resumes on. A budget raised by an answer is logged where it is applied
(`decisions.py add --by human --topic budget --ref <key>`).

## Accounting

Every role invocation (`Agent`, `session.spawn`, or inline) is recorded with
`scripts/costs.py`, which appends one row to `<KEY>/costs.json` and keeps
`status.json.costs` (`spawns`, `by_stage`, `by_isolation`, `wall_minutes`,
and optional `cost_usd`, `tokens_in`, `tokens_out`) in step. Both `subagent`
and `subsession` count as isolated spawns (`status.json.costs.spawns` and
`budget.max_agent_spawns`); `--same-session` does not:

```bash
python3 scripts/costs.py add --run "<run dir>" --stage spec --role builder \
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
<iso> checkpoint round=2 spawns=14/60 wall=58/240min inner=1/3 round_wall=41/60min cost=$<used>/$<max>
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
`python3 scripts/costs.py rebase --run "<run dir>" [--round N]`.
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
