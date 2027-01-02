# agent-factory

An autonomous development engine for Claude Code, Cursor and Codex. It is made
of markdown skills, the scripts they call, and the front door that drives them:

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
git checkout v0.6.2     # optional: pin a release (see Releases below)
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
| `/factory <KEY> drop C7` | drop a claim, such as one an agent added |
| `/factory <KEY> stakes C7 low` | change how much a claim matters |
| `/factory calibrate` | ask what matters to you, from problems of your past runs |
| `/factory calibrate rules` | show your rules |
| `/factory calibrate yes\|no layout` | answer a rule the factory proposed |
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
independent intent verifier and a critic, then built, with the full test suite
run once), `adversarial-review` (up to three personas attack the running
system from the spec alone: a fuzzer, an attacker and a stranger, while QA,
security, UX and mutation testing look at the same commit), back to the
builder once with everything that has to be fixed or to `prepare` when the spec has to change, then `pr`, the nurses (`build-nurse` for CI, `review-nurse` for comments,
`pr-sanity-check` once), `merge` behind a gate, `deploy-sentinel` for a
watch window, and `learner`, which writes a lesson and tunes the config.
Epics go through `epic-intake`, which plans or enriches children and hands
the ready set to `dispatcher`. One heartbeat (`tick`) every 15 minutes checks
what each active run is waiting for.

```
input ─► classify ─► ticket(s) ─► prepare ─► spec-task ─► adversarial-review ─┐
                                      ▲                                         │
                                      └──────── findings (round + 1) ◄──────────┤
                                                                                │ CLEAN or OPEN
                     learner ◄─ deploy-sentinel ◄─ merge ◄─ nurses ◄─ PR ◄──────┘
```

How long the loop goes on depends on what is at stake. After the first round
only the claims that failed or changed are attacked again and every finding
that was sent back is rerun; the rest are carried on the scripted `check:`
each claim carries. The run stops for you when something with high stakes
still fails at a limit, or the builder needs a decision; the dashboard shows
the one question that unblocks it.

### What is at stake

Each claim in the spec says what breaks if it fails and where it comes from:

| Stakes | For | A finding |
|---|---|---|
| high | access, money, lost or leaked data, anything that can't be undone | is fixed until nothing is left; at a limit the run stops for you |
| medium | wrong results someone would act on | gets one fix round, then the PR opens with what is left at the top |
| low | annoying, easy to redo | becomes a known limit in the PR, never another round |

A finding that shows data loss, a leak or an access hole counts as high
whatever its claim says. `stakes.always_high` in the config lists areas of
your repositories that are always high, such as `["auth", "billing"]`.

A claim comes from the ticket, from an acceptance criterion the factory
assumed, or was added by an agent; the dashboard lists the added ones with the
command that drops them. The factory asks you before it promises a limit on
memory, time, size or load that the ticket doesn't state. With nobody to ask it
promises nothing and says so in the PR.

It promises only what the software can know. A bank file without a header
doesn't say which column is the description, so a claim can't cover it: the
app has to ask, refuse or warn there, never guess. When a claim breaks again
after its fix, or a builder finds that it can't hold, the factory decides
before it repairs anything: it makes the promise smaller, or keeps it and says
why. It asks you only when your ticket wants that case and nobody can make it
hold. Every such decision is in the PR under "Promises to check", in the
final report and on the dashboard, with the command that changes it. Details:
`skills/pipeline/references/spec-format.md`.

### What matters to you

A security engineer and a designer don't agree on which problem is worth
another round, so the factory asks. `/factory calibrate` shows you up to eight
problems from your own past runs (or examples, before you have any), one at a
time: fix it, list it in the PR, or ignore it. It says back what it understood
and saves only what you confirm, in `$FACTORY_HOME/priorities.md`, which you can
edit:

```
- layout: list
- security: fix
- layout: fix-once owner/repo only
```

From then on a problem of that kind follows your rule instead of the table
above. `fix` means until clean for what the spec promised and is more than a
small flaw; a small flaw, or a case outside the promise, gets one round. Your rules apply after everyone has looked and before anything is
fixed. Reviewers never see them, or what they changed in an earlier round, so
they still look for everything and report what they find. No rule reaches data loss, leaks, open access or a
security problem of high severity: those are always fixed. A problem with
a high-stakes claim is never hidden either: if you don't want it fixed, the PR
lists it, and says it first unless it is minor. Only a missing test can be
ignored there.

When you overrule the factory (you drop a claim, change its stakes, ask for a
listed problem to be fixed, or a reviewer asks for a change) it takes note.
When the latest two runs you corrected agree, the final report
proposes one rule, and nothing changes until you say yes. The dashboard shows
your rules and what each one changed in a run.

Small tickets take a light path. When `prepare` sizes a code ticket S,
the security review runs at light depth (the diff and one call around it,
on a faster model), and the run leaves out the spec critic, the ux
reviewer without a ux claim, the mutation auditor's judging and most
burn-in runs; one verifier takes every claim. It turns full for good the
first time it looks bigger than it was sized: a high-stakes claim or a
confirmed security finding, a diff over 150 lines, two rounds that were
not clean, or more than 25 spawns. Turning full never escalates
a run. `light.mode: off` in `config.json` makes every run full.

## What the scripts decide

Agents write specs, code and attacks. Everything that has one right answer is
a script in `skills/pipeline/scripts/` (Python 3 with the standard library
only, or bash and `jq`), so it costs no model time and gives the same answer
every run:

| Script | Does |
|---|---|
| `clock.py` | picks the next stage, writes every stage change, and decides when a run escalates |
| `thinness.py` | scores a brief to see whether it needs an interview first |
| `light.py` | says whether a run is on the light path, and when it turns full |
| `spec.py` | lints the spec, checks that nobody changed it mid-build, and stamps each claim's status |
| `waves.py` | plans which packages of a ticket build in parallel, and joins their branches |
| `baseline.py` | runs every claim's `check:` command at `HEAD` or at the base commit |
| `suite.py` | runs the full test suite once per commit and keeps the result for every role |
| `directives.py` | gives each role its rules before it starts, and stops it from running the full suite again |
| `mutate.py` | breaks the added lines on purpose to see whether the tests notice |
| `report.py` | plans each verification round, merges the verifiers' reports and writes the verdict |
| `calibrate.py` | keeps your rules on which problems matter, and proposes one when your corrections agree |
| `split_pr.py` | splits a large diff into stacked pull requests |
| `costs.py` | records agents, minutes and spend, and compares them with the budget |
| `pain_points.py` | decides whether a finished run has anything to learn from |
| `dashboard.py` | writes `_dashboard.md` and `_dashboard.html` (drawn by `lattice.py`), and keeps them current with `--serve` or `--watch` |
| `decisions.py` | keeps the ledger of what was decided in a run, by whom and why |
| `check-status.sh` | checks `status.json` after every stage change |
| `version.py` | stamps each run with the factory version, and stops one whose version changed incompatibly |

### From one stage to the next

After each step `clock.py` reads the run's files and names the next stage, and
the run goes straight on in the same session. The heartbeat is only for what
the factory has to wait for: CI, reviews, merge queues, deploys, your answers
and chat. Set `burst` to `false` to stop after every stage instead. A PR you
merge by hand is noticed too, and the run carries on from there.

If you merge your own pull requests, set `pr_require_approvals` to `false` and
leave `steps.request_reviewers` off: the run then needs green CI, a matching
description and no open review comments, but no approval. When you deploy to
one environment after another, list them in `sentinel.environments` and the
watch goes through them in order. Details:
`skills/pipeline/references/heartbeat.md`.

### How much gets checked

A claim's stakes decide how hard it is attacked. `rigor` decides how many
verifiers share the claims. On `auto`, the default, the ticket picks the first
or second:

| Tier | For | Verification |
|---|---|---|
| `lean` | size S, or size M with at most four claims and no parallel packages; never with a high-stakes claim | one verifier, no mutation run (the light path keeps it) |
| `standard` | everything else | each claim goes to the verifiers that fit its type and stakes |
| `strict` | only when you set it | every verifier attacks the high-stakes claims; the mutation auditor always runs |

Setting `rigor` to `standard` or `strict` yourself also turns the light path
off. `steps` switches
single steps on or off: `mutation`, `ux`, `sentinel`, `split_pr` and
`request_reviewers`. Details: `skills/spec-task/references/rigor.md`.

### Limits and spend

A run has 5 rounds, 60 agents, 3 fix passes in one round, and active minutes by
size: 40 for S, 60 for M, 90 for L, 120 for XL. Time spent waiting for you
doesn't count. When the rounds, agents or minutes are used up, the PR opens with
what is still wrong at the top; it stops for you instead while something with
high stakes fails or nothing was verified yet. What was built is always checked
once, and a high-stakes problem found there gets one round of fixes, even past
the minutes, up to twice as many. All limits are under `budget`, and a value you
set wins for every size. `budget.max_cost_usd` adds a spend limit in dollars; it is off
by default, and counts only the cost your harness reports for its agents.

`/factory <KEY> go` on an escalated run gives it a fresh budget and keeps the
lifetime totals. Details: `skills/pipeline/references/governor.md`.

### Large tickets

When a ticket covers separate parts, its spec splits the work into packages.
Packages that share no files build at the same time on their own branches. When
one needs only the other's interface (an API, types, a schema), the spec stage
writes that contract first and both build against it, with one check where they
meet; a package waits only for finished behaviour it builds on. `waves.py` then joins the branches, and
hands any conflict to the builder. This needs no setting. Details:
`skills/spec-task/references/waves.md`.

A diff that touches more than 15 files, or files with separate code owners,
can become a stack of smaller pull requests. Turn that on with
`steps.split_pr`, or add `split` to `gates` to see the plan first. The stack
merges from the bottom up.

### The dashboard

`/factory` with nothing after it prints the dashboard and writes the same state
to `$FACTORY_HOME/_dashboard.html`. Open that file in a browser to see each
run's stages, parallel packages, stacked pull requests and spend in a graph you
can zoom and move. Selecting a stage shows what was decided there, why the run
is where it is and the command that moves it on. Defaults and assumptions
nobody confirmed are marked, with the command that changes them. The page
loads nothing from the network.

To follow runs live, keep this running in a second terminal; it stops by
itself after an hour without changes:

```bash
python3 skills/pipeline/scripts/dashboard.py --serve --open   # live, on 127.0.0.1:8765
python3 skills/pipeline/scripts/dashboard.py --watch --open   # the same without a server
```

Details: `skills/pipeline/references/dashboard.md`.

### Harnesses without subagents

Each role runs as a subagent where the harness has them, otherwise in a new
child session, otherwise one after another in the same session. `profile.md`
records which one this machine gets. Details:
`skills/pipeline/references/harness.md`.

## State and config

Everything lives under `$FACTORY_HOME` (default `$HOME/.factory`), never in
a repository:

```
$FACTORY_HOME/
  config.json  profile.md  _dashboard.md  _dashboard.html  _heartbeat.json
  decisions.jsonl
  _repos/      _epics/     _lessons/      _drafts/         tickets/
  <KEY>/       status.json  run.log  costs.json  intake.md  spec.md
               decisions.jsonl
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
git fetch --tags && git checkout v0.6.2 && ./install.sh   # pin or upgrade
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
python3 tests/run.py            # the Python script tests on their own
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

Latest result, [2026-12-31](benchmark/results/2026-12-31-sum-command/README.md):
"add a sum command that adds its integer arguments", 0.3.0 against 0.4.1, one
run each.

| | 0.3.0 | 0.4.1 |
|---|---:|---:|
| Cost (USD) | 6.68 | 5.82 |
| Wall-clock minutes | 10.8 | 8.2 |
| Agent spawns | 11 | 10 |
| Claims in the final spec | 3 | 3 |
| Verify rounds to CLEAN | 1 | 1 |
| Verifier attempts | 28 | 6 |

The two are close, and one run per side cannot tell a gap this small from
chance. 0.4.1 sized the ticket S and took the light path; 0.3.0 sized it M and
did not. The lighter check has a cost: 0.4.1's program still ends in a
traceback when the total is too long to print, and 0.3.0's does not.

An [earlier result](benchmark/results/2026-12-12-sum-command/README.md)
compares the versions before and after 0.2, on an older model, so its numbers
do not line up with these.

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
