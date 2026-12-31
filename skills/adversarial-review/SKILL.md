---
name: adversarial-review
description: One verification round for a ticket. Pins the commit, plans a full or a delta round, and starts black-box verifiers (fuzzer, attacker, stranger, or one retest) at the same time as the build reviewers (qa, security, ux, mutation, burn-in), each blind to the other. Then merges, lints and routes every finding by the stakes of its claim with scripts, and writes the round verdict and lane the pipeline reads. Invoked by the pipeline engine after spec-task with a ticket key; run by name only to debug a round (`adversarial-review KEY`).
argument-hint: "<KEY>"
metadata:
  tags: [factory, engine, verification, adversarial]
---

# Adversarial review

The builder says the claims hold. This skill tries to prove it wrong, from
the outside, and writes down exactly what it tried, while the build reviewers
look at the same commit from the inside. Round 1 looks at every claim; later
rounds only at what failed or changed. How hard a claim is attacked, and
whether a finding on it buys another round, follows its stakes. All that is
found goes back in one batch.

The judgement in a round belongs to the verifiers. Merging, linting,
triage, the verdict, the ledger and the lane are scripts
(`../pipeline/scripts/`); run them, do not redo their work by hand.

Read before acting: `references/report-template.md` (shape, bounds, delta
rounds, lint), `references/triage.md` (what a finding costs, ledger),
`references/reviewers.md` (qa, security, ux, mutation, burn-in),
`agents/verifier.md` (what a persona may and may not do),
`../spec-task/references/rigor.md` (rigor tiers),
`../pipeline/references/{state-schema,config-schema,harness,governor,hygiene}.md`.

## Workflow

Copy this and track it:

```
- [ ] 1. Load state, check the tree, record head
- [ ] 2. Scripted checks, then plan the round (full or delta)
- [ ] 3. Spawn the verifiers and the reviewers the plan names (one message, parallel)
- [ ] 4. Check the tree again; dirty → INVALID
- [ ] 5. Merge; cluster fingerprints of the same break; re-merge
- [ ] 6. Lint; re-prompt once; still failing → INVALID
- [ ] 7. Triage, follow-up tickets, finish (verdict, ledger, lane)
- [ ] 8. Hygiene comment, stage, return
```

Variables used below: `FACTORY_HOME="${FACTORY_HOME:-$HOME/.factory}"`,
`D="$FACTORY_HOME/$KEY"`, `S="$D/spec.md"`, `V="$D/verification"`,
`N` = `status.json.round`, `R="$V/round-$N.md"`,
`SCRIPTS="<this skill's directory>/../pipeline/scripts"`, and
`RP` = `python3 "$SCRIPTS/report.py" <subcommand> --run "$D" --round "$N"`.
Every script prints what it did; a non-zero exit is described per step.

### 1. Load and preflight

1. Load `config.json` with defaults, `profile.md`, `$D/status.json`. Missing
   status → stop: the pipeline did not initialise this run. `stage` must be
   `verify`; otherwise stop and say what it is. `python3` missing → stop
   and say so.
2. From config: `verify.check_timeout` (120), `verify.delta` (true),
   `triage.defer_below` (`medium`). Rigor, stakes, who attacks which claim and
   how often come from the plan, never from config.
3. In `repo.path`: `git rev-parse --abbrev-ref HEAD` equals `branch.name`
   and `git status --porcelain` prints nothing. A dirty tree here is the
   pipeline's problem, not the verifier's: stop and report it.
4. Record `head=$(git rev-parse HEAD)`, `base=status.json.repo.base_sha`,
   `started=<iso>`. `mkdir -p "$V"`. Append `<iso> verify round $N start`
   to `run.log`.

### 2. Scripted checks and the plan

```bash
python3 "$SCRIPTS/baseline.py" --spec "$S" --repo "<repo.path>" \
  --out "$V/baseline-round-$N.json" --timeout <verify.check_timeout> --setup
$RP plan --delta <on|off>          # writes $V/plan-round-$N.json and prints it
```

`spec-task` already ran this at the same commit, so it normally prints
`"reused": true` and costs nothing. Else `baseline.py` first runs the setup command of `## How to run` (the first
command in backticks on its `- setup:` line), then every live claim's
`check:` at this head. The exit is a sum: 4 means the setup command failed
and no check ran, the plan below turns that into a blocked round; 1 means
some check failed, which is not a stop, the plan and the verifiers read
the result; 2 means a check, or the failed setup, left files in the
repository. On exit 2, 3 or 6 (the printed `dirty` list is not empty) save
`git status --porcelain` to `$V/round-$N-tree.txt`, restore the tree as in
step 4, add `check left files: <the "dirty" list>` to `run.log`, continue.

The plan decides who runs:

- `preflight` set (reason `setup failed`) → the system does not come up,
  so no verifier could exercise a claim. Spawn nobody, skip steps 3 and 4,
  go to step 5 with `--personas none`. The merge writes one finding,
  `env-setup-failed`, with the command, its exit code and the last line it
  printed; every claim comes out UNVERIFIABLE and the round ends BLOCKED
  on lane `spec`.
- `scope: full` (round 1, or the reason the plan prints) → the plan's
  `personas` map, persona → claim ids (`report-template.md`, "Who attacks
  what"). Each persona gets its list as `targets`, with `baseline_only:
  none`; one with no claim is not in the map and is not spawned.
  `personas: null` (`verify.partition: false`) → every persona in config
  `personas`, each with `targets: all`. A claim in the plan's `scripted` list
  is in nobody's: its `check:` is its verdict (same file, "Scripted claims").
- `scope: delta` → the plan's `personas` map again. `retest` gets `targets` = the plan's `targets`, `baseline_only` = the
  plan's `baseline_only` and `recheck` = the plan's `recheck` list: every
  finding the previous round sent back (`triage: loop`), including those
  on a claim that kept its PASS and the spec-level and env ones. A claim
  with such a finding is a target; a list with no claim behind it still
  brings `retest`, with `targets: none`. `attacker` appears when a target is
  high and gets those ids as `targets`, `baseline_only: none`, `recheck:
  none`. Every other claim is carried from the round that last attacked it; so
  is one in `settled`, which failed but whose findings nobody is fixing. After an
  INVALID round the plan builds on the newest valid round before it
  (`previous`) and also targets every claim the invalid round failed or
  reported a finding on.
- A persona the plan gives more than `verify.shard_claims` (12) claims
  comes back split into shards of near-equal size, at most
  `verify.max_shards` (3): `fuzzer`, `fuzzer-2`, `fuzzer-3`. Each shard is
  one verifier with its own claims, checkout, scratch dir and output, and
  `persona:` is the shard's name. Only `retest` itself gets the `recheck`
  list; `retest-2` and later get `recheck: none`. Spawn them like any
  other persona; the merge and the lint already treat a shard as one.
- `scope: delta` with an empty `personas` map → nothing to attack, nothing
  to recheck, and every carried claim has a passing check. Spawn nobody;
  go to step 5 with `--personas none`.
- `review` → the build reviewers of this round and their claims,
  `not_reviewed` → why the others do not run (`references/reviewers.md`).

Append `<iso> verify round $N plan scope=<scope> targets=<n> carried=<n>
(<reason>)` to `run.log`. Never edit the plan to shrink or widen a round;
to force a full round set `verify.delta: false`, to send every claim to
every persona set `verify.partition: false`.

### 3. Spawn verifiers and reviewers

Everybody looks at `$head`. Each persona gets its own checkout, so that no
server, port or build output spoils another's and qa can commit tests to the
branch meanwhile. For each persona, before the spawn:

```bash
W="$V/wt-round-$N-<persona>"
git -C "<repo.path>" worktree add --detach "$W" "$head"
python3 "$SCRIPTS/baseline.py" --spec "$S" --repo "$W" --setup --only none \
  --out "$V/setup-round-$N-<persona>.json"      # the setup of How to run, no check
git -C "$W" status --porcelain > "$W.status"    # what the setup made, for step 4
```

That persona's `repo_root` is `$W` and its `baselines` stays the round's
file. A worktree that cannot be made or whose setup exits non-zero (the
setup passed in `<repo.path>` in step 2) → that persona uses
`<repo.path>`, qa starts when it is done, and `run.log` gets `verify round $N
<persona> shares the checkout: <why>`. A single persona with no qa in the plan
uses `<repo.path>` itself.

Resolve `ISOLATION` from `profile.md` (`../pipeline/references/harness.md`):
`subagent` when `agent: yes`, `subsession` when `agent: no` and `## session`
is not `none`, else `same-session`. Under `subagent`, issue one `Agent` call
per persona, and one per reviewer that can start now, in **one message** (`subagent_type: general-purpose`, model
`inherit`, `description: "verifier <persona> for KEY"`). Under `subsession`,
call `session.spawn(prompt, label="verifier <persona> for KEY")` for all of
them first, record `<persona> -> session_id`, then call
`session.wait(session_id)` for each. A verifier's prompt = the full text of
`agents/verifier.md`, then what `python3 "$SCRIPTS/directives.py" show --role
<persona> --run "$D" --round $N` prints, then:

```
## Inputs
- key: KEY
- round: N
- persona: fuzzer | attacker | stranger | retest | a shard name such as fuzzer-2
- spec: $D/spec.md
- repo_root: <$W for this persona, or repo.path, expanded>
- branch: <branch.name>
- head_sha: <head>
- base_sha: <base>
- scratch: $V/scratch-round-N-<persona>/
- previous_reports: <comma-separated paths> | none
- scope: full | delta
- targets: all | <claim ids> | none
- baseline_only: none | <claim ids>
- recheck: none | <"F-(N-1)-k fingerprint" of each entry in the plan's recheck list>
- baselines: $V/baseline-round-N.json
- attempts: <the plan's `attempts` of its targets, e.g. C1 2-4, C2 3-6, C7 1-1>
- selfcheck: python3 <$SCRIPTS, absolute>/report.py selfcheck --run $D --round N --persona <persona>
- catalogue: <absolute path of this skill's references/attack-catalogue.md>
- template: <absolute path of this skill's references/report-template.md>
- output: $V/round-N-<persona>.md
- isolation: <subagent | subsession | same-session>
```

`previous_reports`: for `fuzzer`, `attacker` and `stranger`, that
persona's own reports from earlier rounds (`$V/round-*-<persona>.md`, and
for a shard those of every shard of the same persona,
`$V/round-*-<persona>-*.md`); for `retest` and its shards, the merged reports of earlier rounds (`$V/round-<k>.md`), which
hold the repros it reruns. `mkdir` each scratch dir first (under `$V`,
outside the repo).

Never pass: code, diffs, builder or reviewer output, `context.md`, `build/` paths,
`spec-impl-notes.md`, `decisions.jsonl`, other personas' reports or scratch
dirs from this round, the plan's `why`, anything from your own conversation. The
verifier's isolation is prompt-level; the only things that enforce it are
this inputs list and the checks in steps 4 and 6.

Before spawning (`subagent` or `subsession`): `(status.costs.spawns - baseline_spawns)`
+ the number of verifiers over `budget.max_agent_spawns` → spawn nobody,
`$RP finish --invalid budget`, go to step 8. After each verifier returns:

```bash
python3 "$SCRIPTS/costs.py" add --run "$D" --stage verify \
  --role "verifier:<persona>" --isolation "$ISOLATION" \
  --started "<iso taken before the call>"
# pass --subsession / --same-session (or --isolation), plus --cost-usd, --tokens-in, --tokens-out when reported
```

### 4. Repository integrity

After every verifier and reviewer has returned, in `repo.path` and in every `$W`:

```bash
git rev-parse HEAD            # must equal $head (in repo.path: only qa's commits after it)
git status --porcelain        # must print nothing but what the setup made in step 3
```

For a `$W`, compare with `$W.status`. Any other output → save it to `$V/round-$N-tree.txt` with the
checkout's path, then restore: in `repo.path`
`git checkout -- . && git clean -fd`; a `$W` is removed instead. A commit
after `$head` that touches a product file is caught by `clock.py`, which
verifies again. Record `verifier modified repo` in `run.log`
and `history[]`. The round is **INVALID**: still merge (step 5) so the
findings are kept, then `$RP finish --invalid "verifier modified repo"` and
go to step 8.

A verifier that returned without writing its `output` file needs nothing
here: the merge turns it into an env finding and marks the claims it owed
UNVERIFIABLE. The same happens to a persona the plan names and nobody
spawned, so a claim never passes because its attacker was left out.

### 5. Merge

```bash
$RP merge --personas "<personas spawned, in order | none>" \
  --head "$head" --base "$base" --isolation "$ISOLATION"
```

The script writes `$R` in the shape of `report-template.md`: one verdict
per live claim (FAIL beats UNVERIFIABLE beats PASS; a claim outside a delta
round's targets is `PASS (carried rK)`, a claim in the plan's `scripted`
list is `PASS (scripted)`), one finding block per fingerprint
renumbered `F-N-1…`, `repeat-of:` from earlier rounds, the union of
environments and files opened, `- triage: pending` on every finding. If any
merged persona report carries `isolation: same-session`, `report.py merge`
downgrades the merged header to `isolation: same-session` even when
`--isolation` was `subagent` or `subsession`. A persona file whose `head:`
is not this round's head is a verdict on other code: the merge drops it and
treats that persona as having returned nothing.

Then the one judgement of this step. Read `## Findings` and
`## Spec-level findings` in `$R` next to the `open` entries of
`$V/ledger.json`. Two blocks are the same break when they are on the same
claim and show the same observed behaviour, whatever their slugs say; the
same holds for a block and an open ledger entry. For each such pair write
the mapping to `$V/clusters-round-$N.json`, always onto the fingerprint
that is already in the ledger when there is one:

```json
{"c4-crash-on-empty-body": "c4-empty-payload-500",
 "_notes": {"c4-empty-payload-500": "same 500 on an empty body; fuzzer and attacker named it differently"}}
```

and run the merge again. Without this the valve cannot see a break that
survived a fix under a new name. When in doubt, do not cluster.

### 6. Lint

```bash
$RP lint
```

Each verifier ran the same rules on its own file before it returned
(`selfcheck`), so a line here is the exception. No output and exit 0 →
continue. Exit 2 (or any exit but 0 and 1) means an input could not be
read; stdout is empty and stderr names the file: stop the round and report
stderr, never re-prompt a persona and never record INVALID for it. Exit 1
prints one line per problem:

| Line | Meaning |
|---|---|
| `R1 verdict` / `R1 isolation <val>` | no single verdict line, or `isolation:` outside `subagent|subsession|same-session` |
| `R2 missing C7 (personas)` / `R2 unknown C9` | a live claim without a verdict / a verdict for no claim |
| `R3 C2 attacker 1` | a PASS with fewer attempts than the plan's minimum for the claim, by a persona that owed it |
| `R3 C2 scripted, but the plan does not say so` | a `PASS (scripted)` on a claim the plan gave to the personas: re-run step 5 |
| `R4 no finding: C7` / `R4 no repro: C4 F-N-2` | FAIL or UNVERIFIABLE without a finding that has `repro:` or `reason:` |
| `R5 src/foo.ts (personas)` | a repository source file opened outside `## Entry points`, or a builder-only state file (`decisions.jsonl`, `spec-impl-notes.md`) |
| `R7 …` / `R8 …` | coverage line or `repeat-of:` wrong: a merge problem, re-run step 5 |
| `R12 F-N-2 kind missing (personas)` | a finding without a kind from the list ("Kinds" in the template) |
| `R9 no recheck: F-1-2 <fingerprint> (retest)` / `R9 no rerun: …` | a finding the previous round sent back is neither reported again under its fingerprint nor marked `fixed` under `## Rechecks` / is marked `fixed` without the rerun |

The lines name the persona at fault. Re-prompt that persona **once**: under
`subagent`, spawn a fresh `Agent` with the same inputs plus
`- relint: <the failing lines>` and `- draft: <its existing report path>`;
under `subsession`, call `session.send(session_id, prompt)` on that persona's
`session_id` with `- relint: <the failing lines>` and `- draft: <path>` (or a
fresh `session.spawn` if closed) followed by `session.wait(session_id)`.
Record the spawn with `costs.py add --isolation "$ISOLATION"`. Re-merge and
re-lint. Still failing →
`$RP finish --invalid "<the lines joined with '; '>"`, skip step 7. Two
INVALID rounds in a row trip the valve in `pipeline`; this skill only
records.

### 7. Triage and finish

```bash
$RP triage --defer-below <triage.defer_below> [--offline]
```

`R12 <finding> kind …` on stderr and exit 1: nothing was sorted. Ask that role
once for a kind from the list and triage again; still none → add
`--without-kind`, and say so in the return.

The script routes every finding, the verifiers' and the reviewers', by the
table in `references/triage.md`, writes the `- triage:` and `- stakes:` lines,
`$D/build/round-$N/findings.json` for the reviewers, and records what does not
loop in `$V/deferred-findings.md`. It prints `loop`, `open`, `limit`,
`deferred_new`, `deferred_known`, `note`, `ignored` and, when a budget is used up,
`no_fix_rounds_left`. Unless `config.offline`, for each entry of
`deferred_new` create the follow-up through `tracker.create` with the
template in `triage.md` (label `factory-followup`,
`tracker.link(KEY, relates, new)`), then:

```bash
$RP ticket --finding F-N-3 --key <new key>
```

A `tracker.create` that fails leaves the `(pending: <why>)` marker; the
next round retries it. Notes get no ticket. Then:

```bash
$RP finish        # verdict, coverage, ledger.json, spec statuses, lane
```

`finish` exits 1 and writes nothing while an `R9` line stands (step 6) or a
planned reviewer left no report (`R11`). Otherwise it updates
`$V/ledger.json`, stamps the claims in `$S`, and writes the verdict:

| Verdict | When | Lane |
|---|---|---|
| CLEAN | nothing loops, nothing is open | none |
| OPEN | nothing loops, but a medium finding has no fix round left | none: the PR opens with it on top |
| FINDINGS | something loops | `fix` when all of it is in-bound code against a claim that did not break last round too, else `spec` |
| BLOCKED | no claim could be exercised | `spec` |
| INVALID | the round failed, not the code | `verify` |

Do not change a `- triage:` line, a severity or the verdict by hand. A
finding you believe is mis-rated goes in the return text for the pipeline
and the human, not into the file.

### 8. Hygiene, stage, return

- `status.json`: `lane` = the value `finish` printed. Leave `stage: verify`;
  `clock.py` applies the valve, reads the verdict and moves the run. Append
  to `history[]`
  `{ts, event: "verify round N <verdict> scope=<scope> fail=<n> unverifiable=<n> loop=<n> open=<n> deferred=<n> notes=<n> lane=<lane>"}`
  and the matching line to `run.log`, then
  `python3 "$SCRIPTS/costs.py" checkpoint --run "$D" --round "$N"`
  (exit 1 means a budget is exceeded; say so in the return, the valve
  acts on it).
- Hygiene (`hygiene.md`): on FINDINGS, BLOCKED or INVALID, one
  `tracker.comment` after `voice.polish(text, durable)`:
  `Round N: Y findings to fix (Z deferred to follow-ups KEY-…), back to
  <the builder | prepare | verification>` by lane, with BLOCKED or INVALID
  named as the reason instead of a count. On CLEAN or OPEN post nothing here; the pipeline's
  `→ pr` comment carries the counts. Skip comments when `config.offline`.
- Remove every `$W`: `git -C "<repo.path>" worktree remove --force "$W"`,
  `rm -f "$W.status"`, then `git -C "<repo.path>" worktree prune`. The
  re-prompt in step 6 still uses its persona's `$W`, so not before.
- Release nothing: the pipeline holds the lock.

Return under 30 lines: verdict, lane, scope and the plan's reason, `head`,
per-claim one-line table (`C1 PASS`, `C4 FAIL F-N-1 high loop`,
`C9 PASS carried r1`, …), counts from `## Coverage`, open problems and known
limits, deferred follow-up keys, notes count, lint result (`ok` or the failing lines), whether a
re-prompt happened, path of `$R`, and the next stage.

## Harness notes

- Without `Agent` (`agent: no`, e.g. Cursor, Codex) when `## session` is
  present (`subsession`): spawn planned personas in parallel zero-context
  child sessions inside their `$W` worktrees via `session.spawn` +
  `session.wait`, pass `- isolation: subsession`, merge with
  `--isolation subsession`, re-prompt in step 6 via `session.send`, and
  record spawns with `costs.py add --subsession`.
- Only when both `agent: no` and `subsession: none` hold (`same-session`):
  read `agents/verifier.md` and run the planned personas **sequentially in
  this session**, writing each persona's report before starting the next.
  Pass `- isolation: same-session`, merge with `--isolation same-session`,
  and record with `costs.py add --same-session`. Follow the verifier's
  forbidden list strictly even though the session has seen the code; the
  `git status` and `Files opened` checks still apply.
- Without `Skill`, `voice.polish` means applying
  `pipeline/references/prose.md` inline. Without a tracker, `tracker.create`
  is the file tracker and still produces a key.

## Hard rules

- Verifiers get the inputs in step 3 and nothing else. No diffs, no
  source, no builder notes, no transcript.
- Never skip the lint, never hand-edit a persona report or the merged
  report to make it pass. Fix the cluster file, re-prompt the persona
  once, or record INVALID.
- The verdict is what `finish` writes, whatever the personas' own verdict
  lines say. OPEN is never reported as clean.
- Reviewers' reports and findings never reach a verifier, in this round or a
  later one: `recheck` lists the merged report's findings only.
- A finding the previous round sent back is closed only by its rerun under
  `## Rechecks`. Passing checks do not close it, and a round with one
  unanswered is never CLEAN.
- Nobody who looks for problems learns what the person's rules are, or what they
  changed: no `priorities.md`, no `rules-round-N.json`, no word of it in a prompt.
- Who attacks what comes from the plan. Never add a persona, drop one, or
  move a claim between personas by hand.
- A setup command that fails is a BLOCKED round with one finding. Never
  spawn verifiers to find out why it failed.
- A dirty tree after the verifiers return is restored and the round is
  INVALID; the state dir is the only place this skill writes.
- Scratch dirs live under `$V`, never inside the repository.
- Follow-up tickets and comments go through capabilities
  (`tracker.create`, `tracker.link`, `tracker.comment`); never a vendor tool
  by name. Offline runs write the files and skip the tracker.
