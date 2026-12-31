# agent-factory

An autonomous development engine made of markdown skills for Claude Code,
Cursor and Codex, plus the front door that drives it:

```
/factory <anything>
```

`<anything>` is a sentence, a tracker key or URL, a chat permalink, a doc
link, a PR, a CI build, or several of those on one line. The front door
works out what it is, writes or loads the tickets, and runs each through a
build-and-break loop that ends when adversarial verifiers find nothing. It
then opens the PR, keeps it green through CI and review, merges when you say
so, watches the deploy, and writes down what it learned. Called with nothing
it prints the dashboard and resumes what is waiting.

The engine never names a vendor tool. It asks for capabilities (`tracker`,
`pr`, `ci`, `chat`, `obs`, …) and a profile maps each to whatever this
machine has. `/factory` writes that profile by discovery on first run.

## Install

```bash
git clone <this repo> ~/projects/agent-factory
cd ~/projects/agent-factory
git checkout v0.4.0     # optional: pin a release (see Releases below)
./install.sh            # symlinks skills/* into every harness found
./install.sh --check    # version, and what is linked where
./install.sh --version
./install.sh --uninstall
```

Targets: `~/.claude/skills`, `~/.cursor/skills`, `~/.agents/skills`. Pass
`--target claude|cursor|codex|all` to choose. A target directory that
another tool manages (it is itself a symlink, or holds symlinks into a path
matching one of the colon-separated substrings in `FACTORY_FOREIGN_MARKERS`)
is skipped with a message. A real directory that collides with a skill name
is moved to `<name>.pre-factory`.

Requirements: `git`, `rg`, `jq`, `python3` (3.8 or newer; `install.sh`
checks it and links nothing without it), and whatever your tools are (the engine finds
them). A GitHub or GitLab CLI that is logged in gets you PRs and CI; without
one the run stops before the PR stage and says so.

## First run and discovery

```
/factory
```

With no `$FACTORY_HOME/config.json`, the front door runs discovery:

1. MCP tools visible in the session, plus `claude mcp list` when present,
   matched against tool families (trackers, chat, docs, CI, observability,
   deploy, incidents, code search, dispatch).
2. CLIs on `PATH` with read-only auth probes.
3. Repository signals when run inside a checkout: CI configuration, remote
   host, manifests.

Then it asks one question that bundles only the gaps that change behaviour:
which tracker when two are authenticated or none is (the repository's issue
tracker or the file tracker), chat notifications yes or no, unattended merge
yes or no. It writes `config.json` and `profile.md`, prints one line per
capability and the gaps, and continues with whatever you typed.

`/factory config rediscover` reruns it. `/factory config ignore <name>`
drops a tool family or MCP server and reruns it.

## Grammar

| You type | What happens |
|---|---|
| `/factory` | dashboard, then resume what is resumable |
| `/factory <input…>` | classify, print the reading, create or load tickets, run |
| `/factory <KEY> go` | pass the pending gate |
| `/factory <KEY> stop` | park the run |
| `/factory <KEY> <instruction>` | leave an instruction the next stage reads, then resume |
| `/factory tick` | one heartbeat pass |
| `/factory config [<text>]` | show config, or edit one key from a sentence |

| `/factory refine <input…>` | interview you about the brief or ticket before anything runs |
| `/factory <KEY> refine` | the same on a run that already exists |

Before any write the front door prints a three-line reading (what it saw,
the intent it chose, the next action). If that is wrong, say so; nothing has
happened yet.

A thin brief ("make uploads faster", an empty ticket) is caught before the
first agent spends a round on it: `ticket-refiner` scores the text for a
missing outcome, acceptance criteria, scope or an unmade decision, and asks
up to five questions, each with concrete options and the best guess first.
The answers become the ticket. `refine.mode` in the config turns this to
`always` or `off`; unattended runs never interview and fall back to best
guesses listed as assumptions.

## What the factory does

A ticket goes through `prepare` (repository map, context, sizing and
splitting), `spec-task` (a verifier-safe spec written, checked by an
independent intent verifier and a critic, then built, tested, security- and
UX-reviewed, mutation-audited and burned in), `adversarial-review` (three
personas attack the running system from the spec alone: a fuzzer, an
attacker and a stranger), back to the builder while they find code bugs
or to `prepare` when the spec has to change, then `pr`, the nurses (`build-nurse` for CI, `review-nurse` for comments,
`pr-sanity-check` once), `merge` behind a gate, `deploy-sentinel` for a
watch window, and `learner`, which writes a lesson and tunes the config.
Epics go through `epic-intake`, which plans or enriches children and hands
the ready set to `dispatcher`. One heartbeat (`tick`) every 15 minutes runs
whatever is due for every active run.

```
input ─► classify ─► ticket(s) ─► prepare ─► spec-task ─► adversarial-review ─┐
                                      ▲                                         │
                                      └──────── findings (round + 1) ◄──────────┤
                                                                                │ CLEAN
                     learner ◄─ deploy-sentinel ◄─ merge ◄─ nurses ◄─ PR ◄──────┘
```

The loop stops on its own when no finding blocks: a bug a user would hit
inside a claim's stated bounds, a security problem, or a claim nobody
could check. Smaller findings and breaks outside the bounds become
follow-up tickets or notes instead of another round
(`skills/adversarial-review/references/triage.md`). After the first round
only the claims that failed or changed are attacked again and every
finding that was sent back is rerun; the rest are carried on the scripted
`check:` each claim carries. A valve escalates
instead after five rounds, a repeated finding, or a blown budget; the
dashboard shows the one question that unblocks it.

Small tickets take a light path. When `prepare` sizes a code ticket S,
the security review runs at light depth (the diff and one call around it,
on a faster model), and the run leaves out the spec critic, the ux
reviewer without a ux claim, the mutation auditor's judging and most
burn-in runs; verification spawns no stranger. It turns full for good the
first time it looks bigger than it was sized: a security claim or a
confirmed security finding, a diff over 150 lines, two rounds that were
not clean, or more than 25 spawns or 90 minutes. Turning full never escalates a run. `light.mode: off` in
`config.json` makes every run full.

The mechanical parts of the loop are scripts in `skills/pipeline/scripts/`
(Python 3 with the standard library only, or bash and `jq`), so they cost no model time and give the
same answer every run:

| Script | Does |
|---|---|
| `clock.py` | deterministic stage decisions, atomic transitions, external PR resync, event-driven burst stepping, pending-CI rebase hold-off, owner-merge waivers, merge-queue stale retry, and single-window or staged multi-environment soak settlement |
| `thinness.py` | scores human-written ticket text on checks `T1` through `T8` after stripping machine-derived lines |
| `waves.py` | validates and schedules in-run wave DAGs (`waves.json`), seeds wave branches (`seed-wave`), topologically consolidates wave commits (`consolidate`), filters sibling-package and pre-PR false positives (`filter-findings`), and prunes transient worktrees |
| `spec.py` | spec lint, freeze check, intent-check diff, and claim status stamping |
| `baseline.py` | runs every claim's `check:` command at `HEAD` or `--red-at` the base commit |
| `mutate.py` | runs mechanical mutants on added lines inside scratch worktrees |
| `report.py` | plans full or delta verification rounds by rigor tier, merges persona reports, lints, triages, and writes the verdict, ledger, and lane |
| `split_pr.py` | parses `CODEOWNERS` and `OWNERS`, pairs tests with source files, materialises stacked slice branches (`slices.json`), and picks minimal covering reviewers |
| `costs.py` | records `costs.json` rows (`subagent`, `subsession`, `same-session`), USD spend, round checkpoints, and post-escalation budget rebasing |
| `pain_points.py` | extracts normalised pain-point fingerprints across runs, excludes self-improvement runs (`improvement_for`), and gates `learner` `retrospector` spawns at zero model tokens |
| `dashboard.py` | renders `_dashboard.md` and the zero-token Interactive State Lattice (`_dashboard.html`) with rollout and pain-point summaries from `$FACTORY_HOME` |
| `check-status.sh` | `status.json` fields, types and enums, after every stage write |
| `light.py` | whether a run is on the light path, and the moment it turns full |
| `version.py` | the factory version; stamps each run with it and stops a run whose version changed incompatibly |

### Deterministic clock, shipping resilience, and staged rollouts

`clock.py decide` evaluates state files, git merge-bases (holding off `rebase`
while CI is `pending` or `retry` for the active head), build role artefacts,
verification verdicts, the valve (rounds, repeats, decisions, budgets, with
a per-run raise capped at twice the configured value), post-`pr.ready_at` green CI logs,
owner-merge approval waivers (`config.pr_require_approvals: false` with
`steps.request_reviewers: false`, or round instruction `waive approvals`),
per-head merge-queue deduplication with stale retry (`clock.py
mark-merge-requested`, `config.merge_stale_seconds`), external-merge
self-healing from `stopped`, `gated`, and `escalated`, stacked slice merge
order, and `verification/soak.json` or staged multi-environment rollout timers
(`sentinel.environments` updated via `clock.py sentinel-update`, including
periodic upstream `recheck` passes while downstream environments bake). With
`config.burst` on (the default), `clock.py burst --apply` chains pure
transitions immediately so a run moves straight through `intake`, `prepare`,
`spec`, `verify`, and `pr` without waiting for a 15-minute `tick`. The
heartbeat watches external waits only (CI, human review, merge queues, deploy
and soak windows, gates, dispatch slots, and chat).

### Mechanical thinness, rigor tiers, USD budgets, and learner pain-point gate

Before a round starts, `thinness.py` checks only human-written brief and
source text (ignoring `(inferred)` and `(drafted)` lines) so vague asks trigger
`ticket-refiner` rather than burning a build round.

`config.rigor` (`auto`, `lean`, `standard`, `strict`) scales verification depth
and optional steps to the change: `auto` maps small tickets without security
claims to `lean`, large or security-flagged work to `strict`, and the rest to
`standard`. A ticket on the light path is `lean` but keeps its mechanical
mutation run, and turns `standard` when it outgrows its size. `costs.py` tracks active wall minutes, isolated spawns, tokens, and
`cost_usd` (`budget.max_cost_usd` caps spend per window). Resuming an
`escalated` run with `<front door> <KEY> go` runs `costs.py rebase`, which
snapshots `baseline_*` counters on `status.json.costs` so the resumed run gets
a fresh budget window while keeping lifetime totals intact.

At `learn`, `pain_points.py` (`config.learner.only_on_pain_points`, default
`true`) strips volatile tokens (UUIDs, timestamps, issue and PR references,
commit SHAs, pass ratios, durations), scores strong signals and cross-run
recurrences across `$FACTORY_HOME`, and skips `retrospector` with zero model
spawns on clean first-round runs or self-improvement follow-ups
(`improvement_for`).

### In-run wave DAGs and stacked PR splitting

When a single ticket spans several independent areas, `spec-writer` emits
package groups and `waves.py normalise` wires `parallel_group` onto
`depends_on`, rejects cycles, intra-wave file overlaps, oversized packages, and
deferred test-only waves, and writes `waves.json`. During step 5, `waves.py
seed-wave` seeds each package branch (`<branch>-wave-<id>`) from settled
`depends_on` ancestors, and `waves.py consolidate` folds completed wave
branches onto the target branch in min-heap topological order through
worktree-free `git merge-tree --write-tree` (with a temporary `GIT_INDEX_FILE`
fallback), checks against silent file reversions, and writes
`consolidation-conflicts.json` (exit `2`) for `builder` (`mode: consolidate`)
on conflict. Before step 9 routes findings, `waves.py filter-findings` moves
sibling-package-only and pre-PR procedural false positives to `## Filtered out
of scope`. `waves.py cleanup-worktrees` skips extra checkouts for read-only
roles and removes wave and scratch worktrees as soon as each package or build
finishes, keeping `refs/heads/*` branches intact.

At the `pr` stage, `split_pr.py plan` parses repo `CODEOWNERS` and hierarchical
`OWNERS` files (`set noparent`, `per-file`), keeps source and test files
paired, orders slices bottom-up into `split-plan.json`, and computes a minimal
set-cover `reviewers` list per slice. When approved, `split_pr.py apply`
builds stacked slice commits through a temporary `GIT_INDEX_FILE` without
touching the working tree, verifies that the tip slice tree matches the source
branch tree byte-for-byte, and writes `slices.json`. Slices merge bottom-up.

### Multi-harness isolation and state lattice

Harnesses resolve role execution in `profile.md` across three tiers:
`subagent` (Claude Code `Agent`), `subsession` (fresh zero-context child
sessions via `session.spawn` and `session.wait` in session-capable Cursor or
Codex workspaces), and `same-session` (sequential inline fallback when neither
exists).

Running `/factory` with no arguments (or `pipeline dashboard`) invokes
`dashboard.py`, which writes both `_dashboard.md` and `_dashboard.html` with
zero model tokens. `_dashboard.html` is a self-contained dark/light page with
three sheared SVG stage plates (`PLAN`, `BUILD & VERIFY`, `SHIP`), in-run wave
DAG nodes, stacked PR lanes with CI/sanity/review progress rings, multi-env
rollout pills, live budget bars, and a keyboard-accessible detail drawer with
pain-point summaries and copyable resume commands.

## State and config

Everything lives under `$FACTORY_HOME` (default `$HOME/.factory`), never in
a repository:

```
$FACTORY_HOME/
  config.json  profile.md  _dashboard.md  _dashboard.html  _heartbeat.json
  _repos/      _epics/     _lessons/      _drafts/         tickets/
  <KEY>/       status.json  run.log  costs.json  intake.md  spec.md
               waves.json   split-plan.json      slices.json  pain_points.json
               build/       verification/ (ledger.json, soak.json, …)  pr.md  …
```

`config.json` has a default for every key (gates, budgets, personas, models,
parallelism, heartbeat intervals, `offline`). `/factory config` prints the
effective values and where each came from. The learner may change a few
marked keys and lists every change on the dashboard. Schemas:
`skills/pipeline/references/config-schema.md` and `state-schema.md`.

## Profiles

`profile.md` has one section per capability with a `tool:` line
(`mcp:<tool>`, `cli:<command>`, `skill:<name>`, `builtin:<name>`, `none`),
an auth state, operation overrides, free-text notes the engine reads at run
time, and a `## Gaps` list. The schema is
`skills/pipeline/references/profile-schema.md`.

`/factory` writes the profile by discovery, and `config rediscover`
rewrites it. A profile may point at data files by absolute path (flake
patterns, metric names, tracker hierarchy); the engine reads them without
learning which tools they describe.

Trackers without a hosted option fall back to the file tracker
(`skills/factory/references/file-tracker.md`): one markdown file per
ticket under `$FACTORY_HOME/tickets/`, keys `LOCAL-n`, every tracker
operation mapped to a file edit.

## Degradation

A missing capability disables the stages that need it and says so on the
dashboard. Required capabilities stop the run with a message naming them.

| Capability | When `none` |
|---|---|
| `tracker` | file tracker; never `none` |
| `sources` | `WebFetch` for every URL; unreadable sources listed as gaps |
| `pr` | run stops before the PR stage |
| `chat` | terminal output only; no chat intake |
| `code` | local `rg` in the checkout |
| `ci` | build nurse records "no CI" once; PR checks still read |
| `obs` | deploy sentinel skipped; `measure` tickets get a "would measure" comment and a gate |
| `deploy` | sentinel window starts at merge |
| `incidents` | sentinel omits the incident check |
| `dispatch` | tickets run sequentially |
| `knowledge` | web search when available, else skipped |
| `design` | UX reviewer skips design-system checks |
| `voice` | the engine's own prose rules |

## Releases

Releases are git tags (`v0.2.0`) with a GitHub release, its notes taken from
[CHANGELOG.md](CHANGELOG.md) and a tarball of the skills and the installer.
`VERSION` holds the version of the checkout. The skills are symlinks into
your clone, so the checked-out commit is the installed version:

```bash
git fetch --tags && git checkout v0.4.0 && ./install.sh   # pin or upgrade
git checkout main && ./install.sh                          # follow main
```

Versions follow semantic versioning. Before 1.0 a minor release may change
`config.json`, `status.json` or the run directory; a patch release never
does. Each run records the version it started on (`status.json`
`factory_version`). When the pipeline resumes a run on a version that is not
compatible with that one, it escalates instead of going on: check the run's
version out again, or send `/factory KEY accept the new factory version`
to carry on with the new one.

To cut a release:

1. Move the changes under a new `## [X.Y.Z] - <date>` heading at the top of
   `CHANGELOG.md`, add its compare link at the bottom, and set `VERSION` to
   `X.Y.Z`, in one PR.
2. Optionally run `benchmark/compare.sh v<previous> main` and link the
   result from the changelog section.
3. Once merged, tag the merge commit and push the tag:
   `git tag -a vX.Y.Z -m vX.Y.Z && git push origin vX.Y.Z`.
   `.github/workflows/release.yml` checks that the tag matches `VERSION`,
   runs `tests/lint.sh`, and publishes the release.
4. Once the release is out, ask Claude Code for the release film (the
   `release-film` skill) and push `gh-pages`.

If the release workflow fails, find the failed step with
`gh run list --workflow release.yml` and `gh run view <run id> --log-failed`,
then:

- **Before publishing** (the tag does not match `VERSION`, the changelog has
  no section for it, or a lint or test fails): no release exists yet, only
  the tag. A failure that needs no change, such as a runner hiccup, only
  needs `gh run rerun <run id>`. Otherwise fix it on `main` through a PR,
  then move the tag to the new merge commit and push it again:

  ```bash
  git push origin :refs/tags/vX.Y.Z && git tag -d vX.Y.Z
  git pull && git tag -a vX.Y.Z -m vX.Y.Z && git push origin vX.Y.Z
  ```

  Anyone who fetched the old tag gets the new one with `git fetch --tags --force`.
- **While publishing** (the release exists but has no tarball): delete the
  release, keep the tag, and rerun the workflow:
  `gh release delete vX.Y.Z --yes && gh run rerun <run id>`.
- **After publishing** (the release is out and broken): leave its tag where it
  is, since people may already have pinned it. Fix `main`, cut `X.Y.Z+1`, and
  add a line to the broken version's changelog section and release notes
  (`gh release edit vX.Y.Z --notes-file <file>`) that names the fix version.

## Site

The explainer, the changelog and a short film for every release live on the
`gh-pages` branch, a static site with no build step, which GitHub Pages
serves at <https://oh-eight.github.io/agent-factory/>. To work on it, check
the branch out next to main and serve it:

```bash
git worktree add .pages gh-pages
python3 -m http.server 8765 --directory .pages    # http://127.0.0.1:8765
```

Pushing `gh-pages` publishes it. The `release-film` skill in
`.claude/skills/` adds a release to the site: it scaffolds the film from the
changelog, updates the changelog page and the explainer, and walks through
writing and checking the scenes.

## Lints and the toy repo

```bash
tests/lint.sh          # name/dir match, SKILL.md length, home paths, secrets, vendor words, role headers, parse, scripts and their tests
tests/scripts.sh       # runs every skills/*/scripts/*.sh against its fixture cases
python3 tests/test_scripts.py   # the Python script tests on their own
tests/toy-repo.sh      # creates $HOME/tmp/pipeline-toy (a sum CLI with two tests); --reset to recreate
```

Shell checks live in `skills/<name>/scripts/*.sh`, one script per
name across all skills. Their fixtures live in
`tests/fixtures/<script name without .sh>/`: the base data files plus one
`cases` file. Each case names its args, expected exit code and expected
stdout, and may carry a unified diff that `tests/scripts.sh` applies to a
fresh copy of the base files before running the script there. The header of
`tests/fixtures/check-status/cases` documents the format. Add a case, not a
directory or a copy of the base files. A script without cases fails
`tests/scripts.sh`, which `tests/lint.sh` runs too. A script must be
executable: run `chmod +x` on it before `git add`.

The toy repo has one deliberate gap: `sum.py` does not handle non-numeric
input. Run `/factory "add a sum command that adds its integer arguments"`
from inside it with `config.offline` true; round 1 should find the gap and
round 2 should be clean.

## Benchmark

`benchmark/compare.sh <before ref> <after ref>` runs one ticket on the toy
repo through two versions of the factory side by side and saves speed, claims
and cost to `benchmark/results/`. See `benchmark/README.md` for how it works
and what it costs.

Latest result, [2026-12-12](benchmark/results/2026-12-12-sum-command/README.md):
"add a sum command that adds its integer arguments", before and after the
delta verify rounds and the light path (#25, #26), one run each.

| | Before (`b213fbe`) | After (`81c71d7`) |
|---|---:|---:|
| Cost (USD) | 50.14 | 10.40 |
| Wall-clock minutes | 122.1 | 18.5 |
| Agent spawns | 51 | 14 |
| Claims in the final spec | 15 | 5 |
| Verify rounds to CLEAN | 4 | 1 |
| Verifier attempts | 698 | 34 |

Both runs sized the ticket M, so the light path did not run. One run per side
is one sample: most of the gap comes from the before run writing three times
as many claims. The result's README has the caveats.

## Contributing a reference edit

Behaviour lives in `skills/<name>/references/*.md` and
`skills/<name>/agents/*.md`; `SKILL.md` files are the short workflow and
rarely change. The learner opens draft PRs here when a lesson repeats, each
touching only `references/` and citing the lesson file. Human edits follow
the same path: change the reference, run `tests/lint.sh`, open a PR that
says which run or lesson motivated it. Never write `$0`, `$1`, … or
`$ARGUMENTS` in a `SKILL.md`: the skill loader replaces them with the
invocation's arguments, so write awk fields as `$(0)`, `$(2)` (the lint
enforces this). Keep `SKILL.md` under 500 lines,
keep the engine vendor-free (the lint enforces the word list), and put
anything a role must know into the role's file rather than the skill that
spawns it.
