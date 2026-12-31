# Check results in spec-task step 6

The first `baseline.py` run tries every claim's `check:` at the pushed head
and is the round's baseline: verification reuses the file as long as the
commit and the checks are the same. The second runs new or reworded checks at
the base commit (`verification/red.json`); one that fails there can fail,
which lets a `cover: exhaustive` claim be verified by its check alone.

| Result | Next |
|---|---|
| first run, exit 4 or 6: the setup command failed, no check ran | one finding `F-N-check-0`, `claim: spec`, for the builder; run again once fixed |
| an id under `failed` | finding `F-N-check-<n>` for a fix pass, with the command, its exit and `tail`. When the command itself is wrong (not found, needs something "How to run" does not set up), spec-writer instead: `mode: revise`, `lint` line `CHECK C<n>: <tail>`, then `--only C<n>` |
| an id under `vacuous` | spec-writer, `CHECK C<n>: ran no test (<its line>)` |
| an id under `timeout` | run it `--only` with five times the timeout. Passing → spec-writer, `CHECK C<n>: takes <seconds>s, over the <timeout>s limit`; else as `failed` |
| exit has 2 in it: a check left files in the repository | `git checkout -- . && git clean -fd -- <the "dirty" paths>`, and that check goes to the spec-writer |
| second run, ids under both `ran` and `green` | they pass without the change: spec-writer once, `CHECK C<n>: passes at the base commit`, then both runs again. Under `strict` this is settled before the round closes |
| second run, exit 3 or 4 | note it in `summary.md` `## Open` and go on |

The exit is a sum of 1 (a check failed), 2 (files left behind) and 4 (setup
failed). A failed check on a low-stakes claim starts no fix pass; the
verifier writes it up.
