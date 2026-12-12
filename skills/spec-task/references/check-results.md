# Check results in spec-task step 8

What `spec-task` does with the two `baseline.py` runs of step 8. The
first runs every claim's `check:` at the pushed head (`$B/checks.json`),
the second runs new or reworded checks at the base commit
(`verification/red.json`).

The second command runs each new or reworded check once in a scratch
worktree at the base commit. A check that fails there can fail, which
lets a `cover: exhaustive` claim be verified by its check alone
(`spec-format.md`). Ids under both `ran` and `green` pass without the
change: send each to the spec-writer once (`mode: revise`, `lint` input
`CHECK C<n>: passes at the base commit`), then re-run both commands. Exit
3 or 4 → note it in `summary.md` `## Open` and go on.

The first command, exit 4 or 6: the setup command of "How to run" failed
and no check ran. Treat it as one failed check (`F-N-check-0`,
`claim: spec`), routed like the others below, and re-run once it is
fixed. On 6 it also left files: restore the tree as below first.

Each id under `failed` is a blocking finding for step 9
(`F-N-check-<n>`, `category: implementation-bug`, `severity: high`,
`repro:` the check command, `observed:` its exit code and `tail`), unless
the command itself is wrong (not found, wrong path, needs something
"How to run" does not set up): that one goes to the spec-writer
(`mode: revise`, `lint` input `CHECK C<n>: <tail>`), then re-run with
`--only C<n>`. So does an id under `vacuous` (exit 0, no test ran:
`CHECK C<n>: ran no test (<its vacuous line>)`). An id under `timeout`
may only have grown slow (QA added tests its filter matches): re-run it
with `--only` and five times the timeout; passing then → spec-writer,
`CHECK C<n>: takes <seconds>s, over the <timeout>s limit`; still timing
out → a blocking finding as above.

The exit is a sum, 1 for a failed check and 2 for a check
that left files in the repository. On exit 2, 3 or 6 (`dirty` is not empty),
whether or not a check also failed: restore the tree with
`git checkout -- . && git clean -fd -- <the "dirty" paths>` and send the
check that left them to the spec-writer the same way. The verifiers start from
these checks; a claim that cannot pass its own check is not ready for them.
