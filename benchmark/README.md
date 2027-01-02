# Benchmark

Runs one ticket through two versions of the factory on the toy repo and
records speed, claims and cost for each, so a change to the skills can be
judged by what it does to a real run.

```bash
benchmark/compare.sh <before ref> <after ref> ["ticket text"] [name]
# e.g. benchmark/compare.sh v0.1.0 main
```

For a bigger job, pass a ticket directory instead of the text:

```bash
benchmark/compare.sh v0.3.0 v0.4.1 benchmark/tickets/toy-db
```

`tickets/toy-db` asks for an ACID database in Odin (needs `odin` and `make`).
It holds the `ticket.md`, the `seed.sh` that builds the starting repository,
and `check.py <binary>`, an acceptance check to run on each result afterwards.
The runs are never told about the check.

`tickets/finance-ledger` asks for a full-stack app in a deliberately vague way,
to see how each version specs and splits a large ticket. It is graded by hand
with its `checklist.md` and `fixtures/`.

Each version gets its own git worktree, a fresh toy repo (`tests/toy-repo.sh`)
with that version's skills linked in as project skills, and an empty
`FACTORY_HOME`, all under `$BENCH_WORK` (default `$TMPDIR/factory-bench`).
Both sides run at the same time as headless `claude -p` sessions that load
only the project's skills and settings, so user plugins and preferences stay
out. Each side first runs `/factory config offline true` (not counted),
then the ticket. Versions before 0.3 named the front door `/intake-oss`;
`compare.sh` uses whichever name the version has.

Sessions run with `--dangerously-skip-permissions` inside the scratch toy
repos and are capped by `BENCH_BOOT_BUDGET` (default 15) and
`BENCH_RUN_BUDGET` (default 100) US dollars each. A full comparison can take
hours and spend up to about $230.

When both sides finish, `collect.py` writes the results to
`results/<date>-<name>/`:

| File | Holds |
|---|---|
| `summary.json` | One row per version: cost, wall and model minutes, turns, spawns, claims, rounds, attempts, findings, tokens, size, light, final verdict |
| `rounds.json` | One row per verify round: verdict, claims, failures, attempts, findings, verifiers |
| `spawns.json` | Agent spawns per role |
| `details.json` | Run history, claims by type, spawns by stage, tokens by model, bootstrap cost |

The run directories stay in `$BENCH_WORK` for a closer look; the worktrees are
removed. To rerun the numbers from an existing work dir:

```bash
python3 benchmark/collect.py "$BENCH_WORK" --out <dir> --ref before=<sha> --ref after=<sha> --ticket "<text>"
```

## An epic, on one machine

`epic.sh` runs a whole epic through one version of the factory, unattended, to
compare models (or versions) on work that is too big for one pull request:

```bash
benchmark/epic.sh <ref> <ticket dir> [name]
# e.g. BENCH_MODEL=sonnet benchmark/epic.sh v0.6.1 benchmark/tickets/meal-planner
```

The ticket is filed as an epic with no children. The factory plans it, creates
the tickets and their order, and builds each ticket in its own session and its
own clone, up to `BENCH_PARALLEL` at a time. Every ticket ships as a pull
request that is merged when its check passes, and a ticket starts only when
the ones it waits for are merged.

Nothing leaves the machine. The origin is a bare repository in the run's
directory. `forge.py` stands in for the code host: pull requests are files in
the origin, and the one check is `make test` on the pull request merged into
its base. Tickets are files. `dispatch.py` starts the sessions. `epic.sh`
itself is the heartbeat: it runs `/factory tick` until the epic is over or has
stopped moving. No person is asked anything: no gates, no reviews, merges are
automatic, and nothing is watched after a merge. When a run stops to ask a
person anyway (its time or round limit was reached), `epic.sh` tells it to go
on, which takes the answer the run itself recommends, and counts that
(`waited_for_a_person` in the results).

`tickets/meal-planner` is the epic to compare with: recipes, a week plan, a
shopping list, a pantry, costs, import and export. It is graded by hand with
its `checklist.md` and `fixtures/`. `tickets/epic-smoke` is a three-ticket toy
that only shows that a machine can run an epic.

### What the machine needs

- `git`, `python3`, `make`, `rg` and `bash`.
- Claude Code (`claude`), logged in, with access to the models to compare.
  `BENCH_CLAUDE` names another command or a full path; an alias does not work.
  The login has to last as long as the run. One made in a browser can run out
  in the middle of a long run; for unattended jobs Claude Code itself points to
  `claude setup-token` and `CLAUDE_CODE_OAUTH_TOKEN`. Check with
  `claude -p "say ok"` before a run.
- A checkout of this repository that holds the version to test (`git fetch --tags`).
- Whatever the app should be built with. The agents choose the technology
  from what they find, so install the same tools on every machine that is
  compared (for example Node.js, and a browser for the agents that check the
  screens).
- Nothing else that matters on it. The sessions run with
  `--dangerously-skip-permissions`: use a devbox or a container, not a laptop
  with work on it.

### Check the machine first

```bash
BENCH_MODEL=sonnet BENCH_ROLE_MODELS=all BENCH_TOTAL_BUDGET=30 BENCH_MAX_HOURS=3 \
  benchmark/epic.sh v0.6.1 benchmark/tickets/epic-smoke
```

With every role on Sonnet this took 29 minutes and $21
(`results/2027-01-01-epic-smoke-first-run`). It passes when the last lines say `ended: over` and
`summary.json` shows 3 tickets, 3 done and 3 merged
(`tickets/epic-smoke/checklist.md`).

### Run the epic

One run per model, each in its own terminal that survives a dropped
connection (`tmux`, or `nohup ... &`):

```bash
export BENCH_WORK=$HOME/bench            # where runs live; the default is under $TMPDIR
BENCH_MODEL=opus   BENCH_LABEL=opus   benchmark/epic.sh v0.6.1 benchmark/tickets/meal-planner 2>&1 | tee opus.log
BENCH_MODEL=sonnet BENCH_LABEL=sonnet benchmark/epic.sh v0.6.1 benchmark/tickets/meal-planner 2>&1 | tee sonnet.log
```

`BENCH_MODEL` takes what `claude --model` takes: an alias or a full model id.
Two runs on one machine need different `BENCH_LABEL`s. Two runs of the same
model on the same day need different names (the third argument), because a
results directory is never overwritten.

What a model setting changes:

| Setting | Which agents run on the model |
|---|---|
| `BENCH_MODEL=x` | The session itself and the roles that take its model: the planner of the epic, the spec writer and its critics, the verifiers. The factory still gives the builder, QA and security reviewers and the other pinned roles their own models (`skills/pipeline/references/governor.md`). |
| `BENCH_MODEL=x BENCH_ROLE_MODELS=all` | Every agent. This is the plain "what can model x do" run. |
| `BENCH_ROLE_MODELS='{"builder":"x"}'` | Only the named roles, on top of either of the above. |
| `BENCH_TICK_MODEL=y` | The heartbeat sessions, which only look at checks and merge. A small model saves money here, but then the heartbeat is one more thing that differs between runs. |

The other settings, with their defaults:

| Setting | Default | Meaning |
|---|---:|---|
| `BENCH_PARALLEL` | 2 | Tickets built at the same time |
| `BENCH_PLAN_BUDGET` | 40 | US dollars for the planning session |
| `BENCH_TICKET_BUDGET` | 60 | US dollars for one session of one ticket |
| `BENCH_TICK_BUDGET` | 10 | US dollars for one heartbeat session |
| `BENCH_TOTAL_BUDGET` | 400 | No session starts once this much is spent; running ones finish |
| `BENCH_MAX_HOURS` | 12 | After this the running sessions are stopped |
| `BENCH_CHECK` | `make test` | The check of a pull request |
| `BENCH_PRIORITIES` | none | A `priorities.md` with rules from `/factory calibrate` |
| `BENCH_BRIEF=1` | off | Hand the ticket's text to `/factory` as a sentence instead of filing it, to see whether the factory reads it as an epic by itself |
| `BENCH_RESULTS` | `benchmark/results` | Where the results directory is made |
| `BENCH_RESUMES` | 3 | How often one ticket is taken up again when it waits for a person or lost its session |
| `BENCH_STALL` | 6 | Heartbeats in a row that change nothing, with no session at work, before the run is called stalled |

The meal planner has not been run to its end yet, so its cost is a guess from
single tickets of that kind: tens of dollars and one to two hours per ticket
with the default role models, and ten or more tickets. Set
`BENCH_TOTAL_BUDGET` and `BENCH_MAX_HOURS` to what the run may use. A run that
hits either limit still gives results, with `end` saying which.

### While it runs

`epic.sh` prints one line per heartbeat: how many sessions are at work, how
many runs wait for the heartbeat, and the money spent so far. For more:

```bash
W=$BENCH_WORK/<label>                                    # default label: epic
python3 benchmark/dispatch.py --work $W list             # each ticket's session: state and cost
ls $W/home/tickets; cat $W/home/_epics/LOCAL-1/report.md # the tickets and the plan
FACTORY_HOME=$W/home python3 $W/factory/skills/pipeline/scripts/dashboard.py --serve   # the dashboard, on 127.0.0.1:8765
```

A run that was interrupted (the machine restarted, the terminal closed) goes
on where it was. Budgets and limits given now replace the old ones, so give
them again (or higher ones); the models and the other settings are kept from
the first time:

```bash
BENCH_LABEL=<label> BENCH_RESUME=1 benchmark/epic.sh v0.6.1 benchmark/tickets/meal-planner
```

### When it ends

The last lines say how it ended and where things are:

| `end` | Meaning |
|---|---|
| `over` | No ticket can move any more: each is done, escalated or stopped |
| `stalled` | Six heartbeats in a row (`BENCH_STALL`) changed nothing and no session was at work |
| `time`, `money` | A limit was reached |
| `failed` | A heartbeat session could not start at all, for example because the login ran out. The reason is printed, the run is kept, and `BENCH_RESUME=1` goes on with it |

A planning session that cannot start ends the run at once, with the reason and
without results. `epic.sh` also says so before it starts when `git`,
`python3`, `make` or `rg` is missing.

`collect_epic.py` writes the results to `results/<date>-<name>[-<model>]/`.
They hold no transcript and no path, so they can be committed:

| File | Holds |
|---|---|
| `summary.json` | The epic: how it ended, minutes, cost, sessions and heartbeats, tickets planned, done in the tracker (`done`) and as runs (`runs_done`), escalated and never started, follow-up tickets filed on the way, pull requests and merges, how many tickets ran at once, claims, rounds, spawns |
| `tickets.json` | One row per ticket: what it waited for, size, claims, rounds, final verdict, spawns, sessions, cost, minutes, when it started and ended, its pull request |
| `sessions.json` | One row per session (planning, ticket or heartbeat): cost, minutes, turns, cost per model, when it ran |

The finished app is the origin's `main`:

```bash
git clone $BENCH_WORK/<label>/remote/bench/meal-planner.git
git -C $BENCH_WORK/<label>/remote/bench/meal-planner.git bundle create meal-planner.bundle --all   # to take it off the machine
```

Grade it with `tickets/meal-planner/checklist.md`, every run with the same
steps, and write the grades next to the numbers in the results directory. The
run's directory holds the factory's state (`home/`: specs, findings,
decisions, the plan) and the session logs (`sessions/`). Those hold paths and
names: commit numbers and grades, not the directory. When done with a run,
`git worktree remove --force $BENCH_WORK/<label>/factory`.

To collect again from a run's directory:

```bash
python3 benchmark/collect_epic.py $BENCH_WORK/<label> --out <dir>
```

### What this is not

A stand-in for a code host shows how the factory plans, orders, builds and
merges, but not how it deals with one: there are no human reviews, no slow or
flaky checks and no deploys. One run is one sample; run a model twice before
reading much into a small gap, and compare models on the same version of the
factory.

## Where the time went

`timing.py` reads the Claude Code transcripts of finished sessions and puts
them side by side: minutes until the first full build and after it, minutes per
role, full suite runs, minutes spent in `sleep`, and how many agents ran at once.

```bash
python3 benchmark/timing.py before=<transcript dir> after=<transcript dir>
```

A transcript dir is `~/.claude/projects/<the side's toy repo path with dashes>`.
The first full build ends when a builder last works before the first role that
checks it starts. Suite runs are counted from the commands the agents ran, so
one hidden in a script or in `bash -c "..."` is missed; `--suite REGEX` says
what a full run looks like in another repo. `--skip FROM/TO` (UTC) leaves out
time the machine slept, and `--json` prints the numbers for further use.
Transcripts hold paths and names: commit the numbers, not the transcripts.

The scripts on their own: `setup.sh <label> <ref>` builds one side,
`run.sh <label> <budget> <prompt> <out>` runs one session in it.

`turns` can be too low: the count restarts when a session wakes for a
background agent. Wall time comes from `run.sh`'s own timer, which does not.

One pair of runs is one sample. Agent runs vary, so treat a single result as
a direction, and run a pair again before reading much into a small gap.
