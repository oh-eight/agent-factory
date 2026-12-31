# Packages, contracts and worktree thrift

Multi-package single-repo work runs inside `spec-task` through `$RUN/waves.json`
and `../pipeline/scripts/waves.py`. Cross-repo changes and staged schema or
rollout trains stay in `prepare`'s `train.json` (`../../prepare/SKILL.md`).

## Schema (`$RUN/waves.json`)

`spec-writer` writes `$RUN/waves.raw.json` (`{"why": …, "packages": [...]}`)
when a change spans 2 or more disjoint file groups. Step 3 normalises it into
`$RUN/waves.json` and logs the split with its reasons.

A split pays when each package keeps its builder busy: several source files
and more than one claim. A smaller one costs a builder, a merge and a check
and saves nothing (`TINY_PACKAGE` warns); fold it into a neighbour.

**Waiting is for code, not for interfaces.** A package goes to a later
`parallel_group` only when it runs, imports or edits code an earlier one
writes; `waits_for` names that file and what for. When all it needs is to know
an API, types or a schema, the two share a `parallel_group` and a contract:

- The spec-writer writes `$RUN/contracts/<name>.md` (or `.ts`, `.json`, …)
  before any builder starts: every operation with its names, shapes, errors
  and one example each, exact enough that two builders who never talk meet.
- Both packages list it under `contracts`. One of them also owns the
  repository's copy when the ticket wants the interface documented.
- A small helper both sides need is not a reason to wait for a whole package:
  put it in the contract as code one side owns and the other stands in for.
- After consolidation the seam is checked once, for real.

```json
{
  "max_files_per_package": 15,
  "packages": [
    {
      "id": "P1",
      "title": "Add parser and unit tests",
      "summary": "Parse numeric args and cover valid and invalid cases",
      "parallel_group": 0,
      "depends_on": [],
      "files": ["src/parser.py", "tests/test_parser.py"],
      "claims": ["C1", "C2"],
      "contracts": ["contracts/api.md"],
      "waits_for": "<only with depends_on or a later group: src/db.py: calls its migrate()>",
      "status": "pending",
      "branch": null,
      "task_handle": null,
      "pr_number": null
    }
  ],
  "consolidated_sha": null,
  "root_base_sha": null,
  "target_branch": null
}
```

`consolidated_sha`, `root_base_sha`, and `target_branch` are populated by
`waves.py consolidate` once every actionable package reaches `done`.

## Normalisation and lint (`waves.py normalise`)

```bash
python3 "$SCRIPTS/waves.py" normalise --in "$RUN/waves.raw.json" \
  --out "$RUN/waves.json" --spec "$RUN/spec.md"
```

`waves.py normalise` (alias: `normalize`) enforces five mechanical rules before
writing `$RUN/waves.json`:

1. `parallel_group` to `depends_on` wiring: every actionable (`status != "skipped"`)
   package in `parallel_group = g > 0` gains `depends_on` edges to all
   actionable packages in `g - 1` (or the highest occupied actionable group
   below `g` when `g - 1` is empty or wholly skipped). Unknown IDs fail with
   `UNKNOWN_DEP`; edges pointing to a higher `parallel_group` fail with
   `BACKWARD_GROUP_DEP`.
2. Cycle check: any `depends_on` cycle fails with `CYCLE: P1 -> P2 -> P1`.
3. Wave file disjointness: two actionable packages in the same
   `parallel_group` naming the same relative path fail with
   `OVERLAP parallel_group=<g> file=<path> packages=<id1>,<id2>`. Sequential
   groups (`0` then `1`) may touch the same file.
4. File cap, co-located tests, and live claims:
   - Each actionable package has at most `max_files_per_package` files
     (`--max-files`, else input `max_files_per_package`, else `config.json`
     `max_files_per_package`, default `15`); violations fail with `MAX_FILES`.
   - Owning tests, fixtures, and callers live in the same package as the source
     files they exercise. A test-only later wave (`parallel_group > 0`) that
     covers claims from an earlier source-changing wave or matches untested
     source stems from an earlier source-only wave fails with `DEFERRED_TESTS`.
   - Every claim in `packages[*].claims` must be a live claim in `spec.md`
     (`UNKNOWN_CLAIM` otherwise).

5. Reasons to wait: a package that waits needs a `waits_for` naming a file of
   an earlier package (`WAIT_REASON`), and that file must be code: an API
   document, a schema or a type file is `INTERFACE_ONLY`. A contract must
   exist (`MISSING_CONTRACT`) and be shared by packages of one group
   (`LONE_CONTRACT`).

Any non-zero exit routes to `spec-writer` (`mode: revise`, `lint` input) once
alongside `spec.py lint` output.

## Critique handoff

`spec-critic` receives `waves` (`$RUN/waves.raw.json` or `$RUN/waves.json`, else
`none`). When a package omits callers or old-behaviour tests, exceeds the file
cap, splits tests into a later wave, or waits without need, the critic flags a `## Blocking` item
and writes a concrete JSON replacement under `## Proposed wave packages`. In
`mode: revise`, `spec-writer` writes that JSON block straight to
`$RUN/waves.raw.json` rather than guessing from prose notes.

## Step 5 wave execution loop

When `$RUN/waves.json` does not exist (or has one actionable package), step 5
spawns one `builder` in `$REPO` with `package: none`.

When `$RUN/waves.json` has 2 or more actionable packages, run the wave loop:

1. Query the next ready batch:
   ```bash
   python3 "$SCRIPTS/waves.py" next --run "$RUN"
   ```
   Exit the batch loop once `all_done` is `true`. If `ready` is empty while
   `failed` is non-empty, failed packages go to a fix pass in step 6.
2. For each package `P` in `ready` (all share satisfied dependencies and
   disjoint `files` within their `parallel_group`):
   - Seed wave branch `WBRANCH="${BRANCH}-wave-${ID}"` and isolated worktree
     `WT="$RUN/waves/wt-${ID}"` (from `$BRANCH` / `$BASE` for `parallel_group`
     `0`, or from the worktree-free multi-parent merge of settled `depends_on`
     ancestors for `parallel_group > 0`):
     ```bash
     python3 "$SCRIPTS/waves.py" seed-wave --run "$RUN" --repo "$REPO" \
       --package "$ID" --target-branch "$BRANCH" --base "$BASE" \
       --worktree "$WT" --round "$N"
     python3 "$SCRIPTS/waves.py" mark --run "$RUN" --package "$ID" \
       --status running --branch "$WBRANCH"
     ```
     (If `seed-wave` exits `2`, `$B/consolidation-conflicts.json` is written;
     route to `builder` `mode: consolidate` below.)
3. Spawn one `builder` (`mode: build`) per `ready` package in parallel (`Agent`
   calls in one message under `subagent`, or `session.spawn` for each package
   then `session.wait` on each `session_id` under `subsession`, recording
   `--handle <session_id>` with `waves.py mark`). Pass `repo: $WT`,
   `branch: $WBRANCH`, `package` (the package JSON object), `contracts`
   (absolute paths of the package's own), and
   `output: $B/builder-$ID.md`.
4. After the batch returns, inspect each `$B/builder-$ID.md` in package order:
   - Non-empty `## Decisions needed` marks the package `failed`, writes
     `$B/builder.md` and `summary.md` (`outcome: blocked`), cleans up finished
     worktrees, and trips the decision valve.
   - Undeclared shared edits reported under `## Spec problems` mark the package
     `failed` and go to `spec-writer` (`mode: revise`) before continuing.
   - Clean package: mark `done` (`python3 "$SCRIPTS/waves.py" mark --run "$RUN"
     --package "$ID" --status done --branch "$WBRANCH"`) and prune completed
     wave worktrees (`python3 "$SCRIPTS/waves.py" cleanup-worktrees --run "$RUN"
     --repo "$REPO"`).
5. Repeat from step 1 until `all_done` is `true`.
6. Topologically consolidate all `done` wave branches onto `$BRANCH`:
   ```bash
   python3 "$SCRIPTS/waves.py" consolidate --run "$RUN" --repo "$REPO" \
     --target-branch "$BRANCH" --base "$BASE" --round "$N"
   ```
   - **Exit `0`**: `$BRANCH` holds the verified consolidated tree of all wave
     packages (ready for a single PR when `steps.split_pr` is `false`, or
     `split_pr.py` owner/size slicing when `steps.split_pr` is `true`), and
     `$RUN/waves/wt-*` worktrees are pruned while preserving `refs/heads/*`.
   - **Exit `2`**: `$B/consolidation-conflicts.json` exists (`merge_conflict`
     or `silent_reversion`). Spawn `builder` (`mode: consolidate`, inputs
     `conflicts: $B/consolidation-conflicts.json`, `waves: $RUN/waves.json`,
     `output: $B/builder-consolidate.md`; counts toward
     `budget.max_inner_passes`), then run `waves.py cleanup-worktrees --run
     "$RUN" --repo "$REPO"`.
   - **Exit `1`**: incomplete wave packages or dirty checked-out target branch;
     incomplete packages go to a fix pass in step 6.
7. When the output names `contracts_to_check`, spawn one `builder`
   (`mode: integrate`, `contracts`, `waves`, `output: $B/integration.md`).
   `clock.py` holds the round until that file names every contract.
8. Push `$BRANCH` to `origin` (`git -C "$REPO" push -u origin "$BRANCH"`) and
   assemble `$B/builder.md` from all `$B/builder-$ID.md` (and
   `$B/builder-consolidate.md` when present) reports (`## Claims`,
   `## How to run changes`, `## Tests run`, `## Not done`, `## Spec problems`,
   `## Decisions needed`) so later steps read one canonical `$B/builder.md`.

## Topological consolidation and conflict routing (`waves.py consolidate`)

`waves.py consolidate` performs worktree-free git plumbing so `$REPO`'s working
tree is never dirtied on conflict:

1. **Min-heap topological order**: `done` packages (`skipped` ignored; any
   `pending`, `running`, or `failed` package exits `1`) are sorted via `heapq`
   respecting `depends_on` (including transitive edges across `skipped`
   packages), breaking ties by `(parallel_group, original_index, id)`.
2. **Multi-parent DAG tree fold**: starting from `root_base` (`merge-base` of
   `$BRANCH` / `$BASE` and wave commits, preserving prior round commits), each
   package commit is merged via `git merge-tree --write-tree` (with a clean
   temporary `GIT_INDEX_FILE` + `git read-tree -m` + `git merge-file` fallback
   for older Git) and recorded with `git commit-tree -p <acc> -p <pkg_sha>` so
   downstream waves resolve exact 3-way merge-bases against predecessor commits.
3. **Mechanical no-silent-reversion guard**: for every consolidated package `P`
   and every file `F` changed relative to `P`'s fork point, if no downstream
   `depends_on` package modified `F`, `F`'s `(mode, blob)` in `final_tree`
   must match `P` (including executable bits and deletions); even a downstream
   package may not silently revert an undeclared file back to `root_base`. Any
   violation writes `$B/consolidation-conflicts.json` (`"reason":
   "silent_reversion"`) and exits `2`.
4. **Target ref sync**: `refs/heads/<target-branch>` updates via
   `git update-ref` (or `git reset --hard` when `<REPO>` already had
   `<target-branch>` checked out with an empty `git status --porcelain`; dirty
   checked-out `<target-branch>` exits `1`).

`$B/consolidation-conflicts.json` schema (exit `2`):

```json
{
  "round": 1,
  "reason": "merge_conflict",
  "target_branch": "prefix-abc-123-slug",
  "base_sha": "<40-hex>",
  "failed_package": "P2",
  "conflicting_packages": ["P1", "P2"],
  "conflicting_files": ["shared/util.py"],
  "partial_head_sha": "<acc_commit_before_conflict>",
  "theirs_sha": "<pkg_sha>",
  "merge_base_sha": "<mb_sha>",
  "details": "..."
}
```

## Out-of-scope and pre-PR finding filter (`waves.py filter-findings`)

```bash
python3 "$SCRIPTS/waves.py" filter-findings --run "$RUN" [--package "$ID"] \
  --in <findings.md|json> --out <filtered> [--log "$B/filtered-findings.json"] [--pre-pr]
```

Before findings are routed, `waves.py filter-findings` filters Markdown (`### F-...` blocks, preserving
headers, tables, and non-finding sections) and JSON (`[...]` or
`{"findings": [...]}`) reports using two deterministic rules:

1. **Exclusive sibling-package ownership** (`--package <PKG_ID>` when
   `$RUN/waves.json` exists): extracts normalised relative repository paths from
   backticks and relative path tokens (ignoring URLs, `$HOME` / `$FACTORY_HOME`
   / `/tmp/` state paths, CLI flags, and bare version strings) plus `- claim:`
   IDs (`C<n>`). Drops a finding with `"reason": "exclusive_to_sibling_package"`
   (naming `owning_packages`) when `cited_paths` is non-empty and wholly owned
   by active sibling packages (`sibling_files - target_files`), or when
   `cited_paths` is empty and `cited_claims` is wholly owned by active sibling
   packages (`sibling_claims - target_claims`). Any finding citing at least one
   file in `target_files` or an unclaimed repository file is always kept.
2. **Pre-PR procedural false positives** (active with `--pre-pr` or when
   `status.json.stage` is `prepare`, `spec`, or `verify` with `pr.number: null`):
   drops complaints about an unpushed branch or missing open PR with
   `"reason": "pre_pr_procedural"` only when `cited_paths` is empty, `category`
   is not `security`, and no code defect or failing test assertion is cited.

Every dropped finding is recorded in `filtered_out_of_scope` (`{id,
fingerprint, reason, cited_paths, owning_packages, summary}`), appended under
`## Filtered out of scope` on Markdown outputs, and written to `--log` when
supplied so nothing is silently discarded.

## Worktree thrift (`waves.py cleanup-worktrees`)

```bash
python3 "$SCRIPTS/waves.py" cleanup-worktrees --run "$RUN" --repo "$REPO" [--role <role>] [--dry-run]
```

- Read-only roles (`cartographer`, `decomposer`, `spec-writer`,
  `intent-verifier`, `spec-critic`, `security`, `retrospector`) never create
  extra git worktrees (`--role <r>` prints `"role_needs_worktree": false`).
- During `spec` and `verify`, `cleanup-worktrees` removes wave worktrees
  (`$RUN/waves/wt-<id>` or worktrees on a package's branch) whose package
  status is `done` or `skipped`, leaving active wave worktrees untouched.
- Once `status.json.stage` enters `pr`, `nurse`, `merge`, `sentinel`, `learn`,
  `done`, or `stopped`, `cleanup-worktrees` prunes every worktree rooted under
  `$RUN` (`waves/wt-*`, `verification/wt-*`, `build/*/mutants/*`,
  `build/*/red/*`), never touches `$REPO` itself, and keeps all local git
  branches (`refs/heads/*`) intact so `fix` or `review-nurse` can check out any
  branch on demand.
