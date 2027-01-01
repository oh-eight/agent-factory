# Fixers

What a round sent back is fixed at once, by one builder per problem. Problems
that touch the same file share a builder, so no two edit the same lines. Used
in every round after the first, in the fix lane and in the spec lane alike.

`B` is this round's build directory, `F="$B/fixers"`.

1. `$B/fix-pass-1.md` holds the findings (`report.py loop-findings`). For each,
   find the files its fix will change, tests included: search the code for what
   the finding names, look at the claim's row in the last builder report. Name
   what you expect to change, not everything that is related. Write
   `$B/fix-files.json`: `{"F-1-2": ["src/a.py", "tests/test_a.py"], …}`.
   Finding the files is all you do here: the fix is the builder's.
2. Split them:
   ```bash
   python3 "$SCRIPTS/report.py" fix-groups --run "$RUN" --round $((N-1)) \
     --files "$B/fix-files.json" --out "$F"
   ```
   It prints the batches (`X1`, `X2`, …; at most `fix.max_parallel`) and
   writes `$F/X<k>.md` and `$F/waves.json`. Exit 1 names the findings without
   files. One batch only → one builder in `$REPO` with `package: none`,
   `findings: $B/fix-pass-1.md`, and skip the rest.
3. For each batch, a branch and a worktree of its own:
   ```bash
   python3 "$SCRIPTS/waves.py" seed-wave --run "$F" --repo "$REPO" --package X1 \
     --target-branch "$BRANCH" --base "$BASE" --round "$N" --worktree "$F/waves/wt-X1"
   ```
4. Spawn all builders in one message: `mode: fix`, `repo` its worktree,
   `branch` the one `seed-wave` printed, `package` its object in
   `$F/waves.json`, `waves: $F/waves.json`, `findings: $F/X<k>.md`,
   `output: $B/builder-X<k>.md`.
5. When they are back, `waves.py mark --run "$F" --package X1 --status done` for
   each, then join them:
   ```bash
   python3 "$SCRIPTS/waves.py" consolidate --run "$F" --repo "$REPO" \
     --target-branch "$BRANCH" --base "$BASE" --round "$N"
   ```
   Exit 2 (two of them changed the same thing after all): one builder, `mode:
   consolidate`, with `waves: $F/waves.json` and `conflicts:
   $F/build/round-$N/consolidation-conflicts.json`. A builder that fixed
   nothing is marked `skipped`; its finding goes to a fix pass in step 6.
6. Push `$BRANCH` and put the reports together, one `## Claims` table with every
   row: in `$B/builder-fix-1.md` in the fix lane, in `$B/builder.md` in the spec
   lane.
7. `## Limits` in any of them: `../SKILL.md`, step 5, "Limits". A fixer that
   writes "this cannot be known" in its prose and no row there is asked for the row.

The session never edits the code itself, not for one line: a change no builder
made has no test that was seen failing, and nobody looks at it.
