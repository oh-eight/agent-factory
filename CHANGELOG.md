# Changelog

Versions follow [semantic versioning](https://semver.org). Before 1.0, a
minor release may change the layout of `config.json`, `status.json` or a run
directory, so a run started on 0.5 stops on 0.6 until you accept the new
version (see "Releases" in the README); a patch release never does.

The top section is the next release's notes: `.github/workflows/release.yml`
publishes the section whose heading matches the pushed tag.

## [0.6.2] - 2027-01-03

A benchmark run with the rule `wrong-result: fix` took five rounds on each of
its first two tickets. Two of the five came from small problems outside what
the spec promised, such as a recipe name made only of invisible characters,
which the rule sent back as if they were the most important thing in the run.

### Fixed

- `fix` in `priorities.md` now means until clean only for a problem the spec
  promised and that is more than a small flaw, and for anything severe. A small
  flaw, or a case outside the promise, gets the run's one fix round, the same as
  `fix-once`; after that it is listed first in the pull request. The record of
  what your rules changed says when this happened.

## [0.6.1] - 2027-01-01

In a test run an agent promised that a finance app would recognise a payment it
had already imported, even in a file without a header. Nothing in such a file
says which column is the description, so every fix patched the examples and the
next round broke it again. The factory now promises only what the software can
know, and makes a promise smaller when it doesn't hold.

### Changed

- A claim may cover only cases where the input shows the right answer. Where it
  doesn't, the software has to refuse, ask or warn, and the spec critic blocks a
  spec that leaves it to a guess.
- A claim that breaks again after its fix, or that a builder finds can't hold,
  gets a decision before another fix: make it smaller, or keep it and say why.
  The run asks you only when your ticket wants the case and nobody can make it
  hold. The same high-stakes problem now stops a run at its third round
  instead of its second.
- A problem outside what a claim promises no longer makes the promise bigger.
- Your rules are applied after everyone has looked and before anything is fixed.
  Reviewers of a later round could read in `build/round-N/findings.json` what a
  rule had changed; it is no longer there.

### Added

- Every promise made smaller, dropped or kept after it broke is a decision
  (topic `bounds`) with its reason. The pull request lists them under "Promises
  to check", each with its question, and the final report and the dashboard show
  each with the command that changes it. A change nobody explained is recorded
  as such.
- `report.py promises` lists what still needs such a decision.

### Fixed

- Every finding has to say what kind of problem it is. Four findings of a test
  run didn't, so no rule could sort them. A reviewer is asked once more.

## [0.6.0] - 2027-01-01

The factory now learns what matters to you. A misplaced button can be worth
another round to a designer and nothing to a security engineer, so it asks,
from problems of your own past runs, and sorts what it finds by your answers.

A run started on 0.5 stops until you accept the new version. Without rules,
problems are sorted as before.

### Added

- `/factory calibrate` asks about up to eight past problems, one at a time, says
  back what it understood and saves what you confirm in
  `$FACTORY_HOME/priorities.md`: per kind of problem, for everything or for one
  repository, fix until clean, fix in the one round, list in the pull request,
  or ignore. Data loss, leaks, open access and security problems of high
  severity are always fixed.
- When you overrule the factory twice in the same direction, in different runs,
  the final report proposes one rule. `/factory calibrate yes layout` accepts it.
- The dashboard shows your rules, a line it could not read, the open proposal
  and which problems a rule changed.
- `dashboard.py --serve --open` serves the dashboard on this machine and updates
  the open page as soon as a run changes, without a reload. `--demo` shows it
  with built-in example runs.
- Each run on the dashboard has charts of its spend, active time, agents and
  rounds. The page has seven colour themes and keyboard shortcuts.
- `benchmark/replay_rules.py` shows what a finished run would have sent back
  under other rules, and how many of your corrections disagree with them.

### Changed

- Each problem a reviewer reports names its kind, one of thirteen (`layout`,
  `wrong-result`, `crash`, ...).
- The spec-writer and the spec-critic get your rules, so claims start with stakes
  that fit you. Verifiers and reviewers never get them.

## [0.5.0] - 2027-01-01

The factory now spends its time by what is at stake. Something that would lose
data or open an access hole is fixed until nothing is left; something merely
annoying is listed in the pull request instead of costing another round. It
also stops promising things nobody asked for.

A run started on 0.4 stops until you accept the new version. Its claims have no
stakes yet, so they all count as high until you or the next spec says
otherwise.

### Added

- Each claim has stakes (high, medium or low) with a reason. What is of
  high priority is fixed until clean. Everything else gets one fix round in the
  whole run, then goes in the pull request. `/factory <KEY> stakes C7 low` changes
  them, and `stakes.always_high` lists areas that are always high.
- Each claim says whether it comes from the ticket, from an assumed criterion or
  from an agent. The dashboard lists the added ones with the command that drops
  them: `/factory <KEY> drop C7`.
- The factory asks before it promises a limit on memory, time, size or load
  that the ticket doesn't state. With nobody to ask it promises nothing, and
  the pull request says so.
- Packages that need only each other's interface build at the same time
  against a contract written first, with one check where they meet.
- `suite.py` runs the full test suite once per commit and keeps the result for
  every role.
- Each role, also one that only reads, gets its own directives right before it starts
  (`references/directives.md`), and `directives.py` holds its test runs to
  them: a builder, QA or a verifier that asks for the full suite gets the result
  recorded for that commit, or is told to name the tests it needs. The final
  report counts both.
- Roles stop only processes they started, by PID. In a benchmark run a `pkill`
  by name had closed the person's own apps.
- Problems a round finds are fixed at the same time, one builder per problem;
  those that touch the same file share one (`fix.max_parallel`, 6).
- `benchmark/timing.py` shows where the time of finished runs went, side by
  side.

### Changed

- A run has 40, 60, 90 or 120 active minutes by size (S, M, L, XL) instead of
  240. When they are used up the pull request opens with the open problems at
  the top. It stops for you only while something with high stakes fails or
  nothing was verified yet, and only past twice the time until the first check
  and one round of fixes are done. A `budget.max_wall_minutes` you set still wins.
- QA, security, UX and mutation testing now look at the same commit as the
  independent verifiers, at the same time, and everything found is fixed in one
  batch. Later rounds repeat only what the fixes touched.
- Roles run only the tests their work affects, never wait in `sleep` loops, and
  keep scratch files out of shared paths in `/tmp`, where runs overwrote each
  other's.
- Layout problems (off screen, cut off, misplaced) are low unless they stop
  someone from finishing what they came to do.
- `rigor: auto` picks `lean` or `standard`; `strict` is yours to set.

### Removed

- `strict_security`, `verify.min_attempts`, `verify.max_attempts` and
  `light.max_wall_minutes` do nothing any more: stakes, `verify.attempts` and
  the budget by size replace them.

## [0.4.2] - 2026-12-31

You can now see what a run decided for you, and change it. Runs started on
0.4.0 or 0.4.1 carry on; they are not asked for decisions they never logged.

### Added

- A decision ledger per run (`decisions.jsonl`) and one for the factory's
  defaults: what was decided, by whom, why, what was not chosen, and how to
  change it. Scripts log what they decide themselves, and ask each stage of a
  code run once for what it owes. What is still missing then shows as "not
  logged"; it never stops a run.
- The dashboard lists the decisions of each run and stage, and marks defaults
  and assumptions with the command that changes them.
- `dashboard.py --watch --open` keeps the page current while runs go on. The
  factory prints the command when a run starts.

### Changed

- The dashboard has a new look and one large graph per run that you can zoom
  and move, with mouse, keyboard or touch. It keeps its place across reloads.
- "Needs you" lists only what blocks. A question whose default was taken is
  under "Factory defaults" instead.
- `config.json` `pending_questions[]` has one documented shape. The dashboard
  still reads the older ones.

## [0.4.1] - 2026-12-31

Fixes a crash in the dashboard and brings the docs up to date with 0.4. Runs
started on 0.4.0 carry on.

### Fixed

- `dashboard.py` stopped with a `TypeError`, for every run, while any run had
  a package building and none ready to start. It now lists the running
  packages.
- The README said `rigor: auto` picks `strict` for large or security-flagged
  work. It picks it for size L or XL with a security claim.

### Changed

- The README explains the 0.4 features by what they do and how to turn them
  on; the internals stay in each skill's `references/`.
- Corrected examples and defaults in the dashboard, governor and learner docs.

## [0.4.0] - 2026-12-31

The dashboard crashes while packages of a ticket build in parallel; 0.4.1
fixes it.

The steps a model used to decide by reading instructions are now decided by
Python scripts: what stage comes next, when to escalate, how to split work
and what the dashboard shows. A run started on 0.3 stops on 0.4 until you
accept it (`/factory KEY accept the new factory version`), or check out
v0.3.0 to finish it first. Rerun `./install.sh` after upgrading.

### Added

- `clock.py` decides every stage change, writes it atomically and runs
  straight through the stages that wait for nothing (`config.burst`).
- In-run waves (`waves.py`) build independent packages of one ticket in
  parallel; `split_pr.py` splits a large diff into stacked pull requests by
  code owner (`steps.split_pr`, off by default).
- Rigor tiers (`config.rigor`: `auto`, `lean`, `standard`, `strict`) and step
  toggles (`config.steps`). A light run is `lean` but keeps its mutation run;
  a run that turned full is `standard`.
- A USD budget (`budget.max_cost_usd`, off by default), and a fresh budget
  window when an escalated run is resumed.
- Staged rollouts across environments, merge-queue retries, and an
  owner-merge mode (`config.pr_require_approvals`).
- An interactive dashboard, `_dashboard.html`, next to `_dashboard.md`.
- `thinness.py` scores a brief before the refiner runs, and `pain_points.py`
  skips the learner's agent after a run with nothing to learn.
- Roles run in child sessions on harnesses that have sessions but no
  subagents.

### Changed

- A run goes from one stage to the next in the same session instead of
  waiting for the next heartbeat. `burst: false` goes one stage at a time.
- With `rigor: auto`, size-S tickets and small size-M ones get one verifier
  with one or two attempts per claim, and a small size-M ticket skips the
  mutation run. Set `rigor: standard` for the 0.3 behaviour; that also turns
  the light path off.
- The valve lives in `clock.py` and lists every condition that holds. A build
  whose summary says `outcome: blocked` now always escalates.

### Removed

- `valve.sh`, replaced by `clock.py`.

## [0.3.0] - 2026-12-15

### Changed

- The front door is now `/factory` (it was `/intake-oss`), and the
  dispatcher skill that was called `factory` is now `dispatcher`. Rerun
  `./install.sh` after upgrading: it links the new names and removes the
  stale `intake-oss` link. An existing `config.json` and open shift switch to
  the new name on the next run. Stop any heartbeat loop or cron entry still
  running `/intake-oss tick`; the next run starts it again as `/factory tick`.
- `install.sh` removes links into the clone whose skill the checked-out
  version no longer has. Links to other tools are left alone.
- `benchmark/compare.sh` runs each version with its own front door name.

### Removed

- The README and the profile and config schemas no longer describe a
  separate vendor front door next to the open one.

## [0.2.1] - 2026-12-13

### Added

- README: how to recover a release whose workflow failed before, during or
  after publishing.

## [0.2.0] - 2026-12-13

### Added

- Light path for size-S code tickets (`scripts/light.py`): security review at
  light depth on a faster model, no spec critic, no stranger persona, fewer
  burn-in runs. A run turns full for good on a security claim or finding, a
  diff over 150 lines, two unclean rounds, or more than 25 spawns or 90
  minutes. `light.mode: off` turns it off.
- Delta verify rounds with fix, verify and spec lanes, so a round after the
  first rechecks only what changed and what looped.
- Engine scripts for the verify loop: `spec.py`, `baseline.py`, `report.py`
  (plan, merge, lint, triage, finish), `mutate.py`, `costs.py`, and shell
  checks `valve.sh` and `check-status.sh`, with fixture and Python tests.
- Claims are partitioned across verifier personas; rounds that cannot succeed
  stop early.
- `benchmark/compare.sh`: run one ticket through two versions on the toy repo
  and save speed, claims and cost.
- `VERSION`, this changelog, `install.sh --version`, and
  `scripts/version.py`, which stamps each run with the factory version and
  stops a run whose version changed in a way that may break it.
- Release workflow: a pushed `v*` tag that matches `VERSION` is linted,
  tested and published as a GitHub release with a tarball.

### Changed

- The verification report lint moved from `lint-report.sh` to `report.py
  lint`; it exits 2 when an input cannot be read.
- Escalation checks (the valve) and `status.json` validation are scripts
  instead of prose; a per-run budget raise is capped at twice the config.
- `install.sh` requires python3 3.8 or newer and links nothing without it.

### Fixed

- The nurse exits, including `pr.ready`, run from the heartbeat pass, and
  only while the run is still in nurse; green draft PRs leave draft before
  the merge gate.
- Mutation runs with unapplied mutants count as incomplete; very large
  repositories use one worktree.
- A failed verify setup reports the files it left and closes nothing in the
  ledger; invalid rounds are re-verified.

## [0.1.0] - 2026-10-28

First public version: the factory skills (intake-oss front door, pipeline,
prepare, spec-task, adversarial-review, nurses, sentinel, learner), the
installer, the toy repo, the lints, and the explainer site.

[0.6.0]: https://github.com/oh-eight/agent-factory/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/oh-eight/agent-factory/compare/v0.4.2...v0.5.0
[0.4.2]: https://github.com/oh-eight/agent-factory/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/oh-eight/agent-factory/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/oh-eight/agent-factory/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/oh-eight/agent-factory/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/oh-eight/agent-factory/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/oh-eight/agent-factory/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/oh-eight/agent-factory/releases/tag/v0.1.0
