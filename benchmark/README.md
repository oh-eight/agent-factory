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
