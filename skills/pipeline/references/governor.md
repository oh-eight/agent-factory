# Governor: models, budgets, accounting

## Models per role

`config.json.models` overrides any row. `inherit` means the model of the
calling session.

| Role | `model` |
|---|---|
| classifier judgement, spec-writer, intent-verifier, spec-critic, verifier (all personas), epic-planner | inherit |
| builder, qa, security, mutation-auditor, decomposer, researcher, measurer, retrospector | opus |
| cartographer, child-enricher, ux, sanity-reviewer, build-nurse, review-nurse, deploy-sentinel, factory, chat-intake, tick, discovery | sonnet |

## Budgets

`config.json.budget` defaults:

| Key | Default | Meaning |
|---|---|---|
| `max_rounds` | 5 | verifier rounds per run |
| `max_inner_passes` | 3 | builder fix passes inside one `spec-task` round |
| `max_agent_spawns` | 60 | `Agent` calls per run |
| `max_wall_minutes` | 240 | from the first `prepare` to CLEAN |

Exceeding any budget trips the valve (see `pipeline/SKILL.md`): the run
escalates with the checkpoint attached.

## Accounting

Every `Agent` call is recorded with `scripts/costs.py`, which appends one
row to `<KEY>/costs.json` and keeps `status.json.costs` (`spawns`,
`by_stage`, `wall_minutes`) in step:

```bash
python3 scripts/costs.py add --run "$FACTORY_HOME/<KEY>" --stage spec --role builder \
  --model opus --started "<iso taken before the call>"      # --same-session for inline roles
```

```json
{"stage": "spec", "role": "builder", "model": "opus", "isolation": "subagent", "started": "<iso>", "ended": "<iso>"}
```

After every round, `python3 scripts/costs.py checkpoint --run … --round N
--inner K` appends the checkpoint line to `run.log` and exits 1 when a
budget is exceeded:

```
<iso> checkpoint round=2 spawns=14/60 wall=58/240min inner=1/3
```

`python3 scripts/costs.py summary --run …` prints rows and minutes by
stage and by role.

The final report and the dashboard show the last checkpoint. The learner
reads `costs.json` to report where time goes.
