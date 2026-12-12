# Spec format

`spec.md` is the contract between the builder and the verifiers. The
verifiers read **only** this file plus the files it lists under
`## Entry points`, so anything they need to run and judge the system must be
here. Anything about how the code is shaped goes to `spec-impl-notes.md`.

```markdown
# Spec: KEY — <title>
round: N   base: <base branch>@<sha>   repo: owner/repo   branch: <name>   size: S|M|L|XL

## Scope
<What this change makes true, in three to six lines.>

## Non-goals
<What a reader might expect that this change deliberately does not do.>

## Flags and rollback
<Which behaviour is behind a flag, the flag's name and default, and how to
turn the change off in production. "None" is a valid answer with a reason.>

## How to run
- setup: <commands to install, build, seed; the first one in backticks is run by script>
- start: <command, URL or CLI invocation that brings the system up>
- tests: <the test command QA added and the pre-existing suite command>
- fixtures: <accounts, sample files, flags, environment variables>
- ports: <the variable or flag that sets each port the system listens on; verifiers run in parallel and pick free ones>
## Entry points
<Files the verifier MAY open because running the system needs them:
binaries, scripts, config, fixture files. Never source files.>

## Claims
### C1: <one observable behaviour, present tense>
- type: functional | negative | security | ux | perf | compat
- verify: <exact command, request, or UI steps a stranger can run>
- expect: <exact observable result: exit code, response shape, screen state>
- bounds: <the inputs and conditions this claim holds for>; out: <nearby cases it does not promise>
- check: <one shell command that exits 0 only when expect holds> | none (<why it cannot be scripted>)
- cover: <optional> exhaustive (<n> cases: <what they are>)
- hostile inputs: <optional hints the verifier should extend, never a complete list>
- source: AC-2 | intent-check IC-3 | critique SC-1 | finding F-1-3 | instruction
- status: open | built | pass-rN | fail-rN

### C2: …

## Changelog
- r1: created, 9 claims
- r2: C4 reworded (F-1-1), C10 added (F-1-3), C6 unchanged
```

## Validity rules

A claim is valid only if someone with repository access and the
`## How to run` section can execute `verify` and compare the outcome with
`expect` **without opening a source file**. The spec-writer checks every
claim against this sentence before finishing.

- Every acceptance criterion in `intake.md` yields at least one claim.
- Every intent check in `intent-checks.md` yields at least one claim or an
  explicit line in `## Non-goals`.
- Every statement of validation, permission or limit yields a `negative`
  claim that shows the rejection.
- Every place where input crosses a trust boundary yields a `security` claim.
- Every finding from a previous round maps to a claim id in `source:` so the
  verifier re-checks it.
- `verify` lines reference nothing outside `## How to run` and
  `## Entry points`.
- A `verify` or `check` line may call `git diff` or `git log` only to
  print names or counts (`--stat`, `--name-only`, `| wc -l`) or the
  content of a file that is not source. The verifier runs it exactly as
  written and nothing wider; a line whose output would show source lines
  is not valid.
- Claim ids are stable across rounds. Removed claims stay in the file with
  `status: removed-rN` and a changelog line.
- `status` is a display. `spec-task` sets `built`; `adversarial-review`
  stamps `pass-rN` or `fail-rN` after each valid round. Which claims a
  delta round re-attacks is computed from the last merged report, the
  spec snapshot and this round's builder reports; `built` on a claim
  that passed before also makes it a target.
- For a design-spec deliverable (documents only, implemented by later
  tickets), a claim checks that a decision is made, named, and consistent
  across the documents, not that the design is complete against every
  edge input. A previous-round finding that is an unhandled edge of a
  stated decision maps to a line in the plan task that implements it
  ("handle <edge>, see F-N-k") and to the claim's `source:`, without
  widening that claim's `expect`. Widen `expect` only for a contradiction
  between two statements or a missing decision.
- Every fact an `expect` compares against is reachable from `## How to run`
  and `## Entry points`: a non-source file (a unit file, a config) is an
  entry point, a fact that lives in source (the env overrides a module
  reads, a schema's fields) is copied into `## How to run` with the path it
  came from, and an external fact (tracker links, a release list) is copied
  there with the date it was read. The spec-writer greps each `expect` for
  paths and identifiers and adds the missing ones before finishing.

## Claim freeze

Round 1 decides what the change promises. After it the set of claims is
closed, so that later rounds repair what was promised instead of
promising more. From round 2 on a new claim needs a `source:` that names
one of:

- a finding a verification round sent back (`finding F-2-3`, a block with
  `- triage: loop` in that round's merged report);
- a finding from outside the verifiers: a build role, a nurse or a failed
  check (`finding F-2-qa-1`, `finding F-3-ci-1`);
- `instruction`, for something the human asked for during the run.

An intent check, a critique item, a deferred finding or a note that turns
up later may reword an existing claim. When it would need a new one, it
becomes a line under `## Non-goals` that names it, and the Changelog says
so. `spec-task` checks this before the snapshot:

```bash
python3 "$SCRIPTS/spec.py" freeze --run "$RUN" --round N
```

It prints `FROZEN C12 source "critique SC-2"` for each claim that breaks
the rule and exits 1. A claim an earlier round already judged is never
new. `mode: respec` is exempt: a re-spec starts the promise over.

## Bounds

`bounds:` says how far a claim reaches, so that verifying it can finish. A
verifier attacks inside the bound. A break outside it is reported with
`scope: out-of-bound`, does not fail the claim, and becomes a follow-up or
a reason to widen the bound (`adversarial-review/references/triage.md`).
Without a bound every round finds a new edge input and the run never
converges.

- The bound comes from the ticket and its sources, never from what the
  code happens to handle. It names the input domain (types, sizes, ranges,
  encodings, counts) and the conditions (platform, permissions, starting
  state, how many callers at once). After `out:` it names the nearby cases
  a reader might expect that the claim does not promise.
- It is concrete enough to decide membership: `integers from -2^31 to
  2^31-1, up to 1,000 arguments; out: floats, arguments over 1 MB`, not
  `reasonable input`.
- A `security` claim's bound covers everything an untrusted caller can
  send across the boundary the claim names. Its `out:` may name other
  boundaries, never inputs.
- A `negative` claim's bound is the set of inputs that must be rejected.
- Widening or narrowing a bound is a spec change: a Changelog line and a
  `source:`.

## Setup command

The first command in backticks on the `- setup:` line is run by
`scripts/baseline.py --setup` from the repository root, before any check
and before any verifier is spawned. When it exits non-zero the round is
BLOCKED at once with one finding that quotes the command and its last
line of output, instead of every persona finding out on its own.

- Put the command that installs and builds first, in backticks, as one
  line `bash -c` can run: ``- setup: `npm ci`, then …``.
- It is safe to run again where it already ran, writes only files the
  repository ignores, and exits 0 only when the system is ready.
- `- setup: none` (or no backticks) when there is nothing to run.

## Checks

`check:` is the claim's baseline as a command. `scripts/baseline.py` runs
every check at the head under verification, so a baseline is run once by
a script instead of once per persona, and a claim that passed an earlier
round is re-checked for regressions without a verifier.

- One line, run with `bash -c` from the repository root after the `setup`
  commands of `## How to run`. It exits 0 only when `expect` holds. Often
  it is `verify` plus the comparison (`test "$(python3 sum.py 1 2 3)" = 6`)
  or the single test QA wrote for the claim.
- It is self-contained: a claim that needs a running service has a check
  that starts and stops it, or `check: none`.
- It can fail. A command that would still exit 0 if the claim were false
  (`true`, an `echo`, a search for a word in a document) is not a check.
- It fails when no test runs. A name filter that matches nothing makes
  some runners skip everything and exit 0 (vitest and jest `-t`, go
  `-run`, cargo with a filter), so such a check also asserts that a test
  passed, for example a JSON reporter plus
  `jq -e '.numPassedTests >= 1 and .numFailedTests == 0'`.
  `baseline.py` fails a check whose output says no test ran, but only for
  the runners whose summary line it knows.
- A name filter is a pattern, not the literal name: vitest and jest `-t`
  and go `-run` read a regular expression, pytest `-k` an expression. A
  test name holding `+ ( ) [ ] ? * . | ^ $` matches nothing unless those
  are escaped (`U\+FFFD`); filter on the claim prefix (`-t "C19:"`)
  instead of a whole name where it can.
- It never writes inside the repository (`mktemp -d` for scratch) and
  finishes within `config.verify.check_timeout` seconds.
- `check: none (<reason>)` when the claim needs eyes or a browser, or a
  system a script cannot bring up. A verifier runs that baseline by hand
  every round.

`scripts/baseline.py --red-at <base commit>` runs each check once more in
a scratch worktree at the base commit and records the result in
`verification/red.json`. A check that fails there is known to be able to
fail. One that passes there says little about the change, unless the
claim is `compat` or `negative`, where passing before the change is
expected; the spec-writer is asked once to sharpen it.

## Exhaustive checks

When a claim's bound is small enough to list (every flag combination,
sizes 0 to N, each character class, each role), the check can run every
case instead of leaving personas to sample them. Say so on the claim:

```
- bounds: page sizes 1 to 100, sort asc or desc; out: page size 0 or over 100
- check: `npm test -- pagination.table.test.ts`
- cover: exhaustive (200 cases: every page size with both sort orders)
```

- `cover: exhaustive` is a promise that the check exercises **every**
  member of the bound, usually as a table or a generated loop in one test
  QA wrote. Name the count and what the cases are. A check that samples
  the bound has no `cover:` line.
- The claim is then verified by its check alone, with no persona, when
  the check passes at the head and failed at the base commit. Until both
  hold the personas attack it as usual.
- Only for `functional`, `perf` and `compat` claims. `security`,
  `negative` and `ux` claims always go to a persona: their bounds are
  what an attacker or a reader brings, which no table lists.
- Adding or changing `cover:` is a spec change like any other.

## Lint

`spec-task` checks mechanically before the builder starts:

```bash
python3 "$SCRIPTS/spec.py" lint spec.md      # SCRIPTS = skills/pipeline/scripts
```

It prints one line per problem and exits 1 when there is any: `NO CLAIMS`,
`INCOMPLETE C3 <missing fields>` (a live claim without `type`, `verify`,
`expect`, `bounds` or `check`), `DUPLICATE C3`, `NO HOW TO RUN`, and
`SOURCE IN VERIFY <path>` for a source path in a `verify` line that is not
listed under `## Entry points`.
