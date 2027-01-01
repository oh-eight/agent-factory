# Build reviewers

QA, security, UX, mutation and burn-in look at the same commit as the
verifiers, at the same time, from the inside. The plan's `review` map says
which of them run and on which claims; `not_reviewed` says why the others do
not. Round 1 reviews everything. A later round reviews only claims whose text
or code changed, so a fix to one screen does not bring security back.

Prompts are `../../spec-task/agents/<role>.md` with the shell rules
(`harness.md`), models from `governor.md`. Reports go to `B` =
`$D/build/round-$N`. A verifier never sees any of it: not the reports, not
their findings, not that they ran.

| Role | When | Inputs beside `key`, `round`, `spec`, `cartography`, `repo`, `base`, `claims` (the plan's list), `kinds`, `output` |
|---|---|---|
| `qa` → `qa.md` | with the verifiers | `mode` (the plan's: `test`, or `retest` with `findings: $B/fix-pass-1.md`), `context`, `branch`, `builder_report`, `previous_report` |
| `security` → `security.md` | with the verifiers | `depth` (the plan's), `context`, `diff: $B/diff.patch` |
| `ux` → `ux.md` | with the verifiers | `sources`, `context`, `profile`, `changed_files: $B/changed-files.txt`, `shots: $B/shots/` |
| `mutation` → `mutation.md` | when qa has pushed | below |
| `burn_in` → `burn-in.md` | when qa has pushed | below |

Spawn the first three in the same message as the verifiers. Only qa writes to
the checkout, and only tests: its commits land after the pinned head, which is
why every verifier has a worktree of its own. When qa returns, check that
`git log origin/<branch>..HEAD` prints nothing, then start mutation in the
background and run burn-in.

A role that had nothing to look at still leaves its file, with one line
`skipped: <why>`; `finish` refuses the round (`R11`) while a planned report is
missing. Ask a role that wrote nothing once more, then record the round
`--invalid`.

## Mutation

Skip this when the plan has no `mutation`. Its `commits` are those that
touched the claims worth it, `max` the most mutants.

```bash
python3 "$SCRIPTS/mutate.py" --repo "$REPO" --since "<base sha>" --commits "<the plan's, comma-separated>" \
  --test-cmd "<the command: line under qa.md '## Tests run'>" --scratch "$B/mutants" \
  --out "$B/mutants/mutate.json" --md "$B/mutation.md" --key "$KEY" --round "$N" --max <the plan's max> --max-minutes 20
```

A profile or cartography that names a mutation tool wins over the script. An
interrupted run resumes with the same command.

| Exit | Next |
|---|---|
| 0 every mutant killed, 2 nothing to mutate | done; `auditor: full` spawns the auditor `mode: full` |
| 1 survivors | `auditor: no` → qa judges them itself; else the auditor, `mode: judge`, `mechanical: $B/mutants/mutate.json` |
| 3 could not run | auditor `mode: full` when the plan names one; else note it under `## Environment` of `mutation.md` |

The auditor's other inputs are `qa_report`, `scratch: $B/mutants/`,
`max_mutants` and `output: $B/mutation.md`. It must leave `git status
--porcelain` as it was; compare with a copy saved in `$B/mutants/` first.
Real survivors go to qa once (`mode: kill-survivors`, `findings:
$B/mutation.md`, `output: $B/qa-kill.md`).

## Burn-in

Run each test under `## Tests added or changed` in `qa.md` and `qa-kill.md` as
often as the plan's `runs` says for its claim, with cartography's single-test
command, and check each time that the test really ran (`spec-format.md`,
"Checks", on name filters). Nothing else is burned in. Write `$B/burn-in.md`:

```markdown
# Burn-in: KEY — round N
tests: 7  stable: 6  flaky: 1
| test | runs | passes | verdict |
## Findings
### F-N-flake-1  fingerprint: c3-flaky-timeout
- claim: C3
- category: test-gap
- severity: medium
- repro: <command> ×5
- observed: 3/5 pass
- expected: 5/5
```

A flaky test goes to qa once (`mode: fix-flaky`, `output: $B/qa-flaky.md`)
and is burned in again. When the cause is in the product, qa reports an
`implementation-bug` instead.

## Their findings

Drop what belongs to another package or complains that no PR exists yet, for
each report:

```bash
python3 "$SCRIPTS/waves.py" filter-findings --run "$D" --in <report> --out <report> --log "$B/filtered-findings.json" --pre-pr
```

Each has a `kind:`, one word from "Kinds" in `report-template.md` (give the
roles its path as `kinds`); a race or a replayed request that counts twice is
`wrong-result`, a hang is `crash`. `report.py triage` then routes what is left by the same table as the
verifiers' findings and writes `$B/findings.json`.
