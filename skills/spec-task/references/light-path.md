# Light path

A light run (`status.json.light` is `true`, decided by
`pipeline/scripts/light.py`) is a size-S code ticket. It differs from a
full run only at the steps below; every other step runs as written in
`SKILL.md`. `light.py decide` runs again at steps 3, 5 and 6, and `LIGHT` is
read afresh after each: a run that turns full there runs every later step
in full, and it never turns light again.

| Step | Light run |
|---|---|
| 2 | Spawn only the intent-verifier. Write `$B/spec-critique.md` with one line, `skipped: light run`; it has no Blocking items. |
| 3 | After the snapshot: `python3 "$SCRIPTS/light.py" decide --run "$RUN"`, then read `LIGHT` again. A live `type: security` claim turns the run full. |
| 5 | After the builder's push, measure the diff and decide again (command below), then read `LIGHT` again. A run that turns full here runs steps 6 to 8 in full; the spec critic left out in step 2 is not run this round. |
| 6 | Spawn security with `depth: light` (the diff and one call around it, at most 5 hypotheses and 20 files; `agents/security.md`) on `config.light.security_model` (default `sonnet`) unless `config.models.security` names one. When it returns, `light.py decide` again and read `LIGHT`: a `verdict: FINDINGS` turns the run full from the next round. Its findings are blocking in step 9 either way. Spawn ux only for a `type: ux` claim, not for frontend files alone. |
| 7 | Runs although the tier is `lean` (skipped only on `config.mutation` or `steps.mutation` `false`, or an explicit `rigor: lean`). Exit 1 spawns no auditor: every survivor goes straight to the qa kill pass with `- claim: unjudged`, and qa marks a mutant it shows to be equivalent (`qa.md` step 9). Exit 2 is final in every round. Exit 3 spawns the auditor as in the table. |
| 8 | Burn-in runs each new test `config.light.burn_in_runs` times (default 2) instead of `config.burn_in_runs`. |

Step 5's command:

```bash
python3 "$SCRIPTS/light.py" decide --run "$RUN" --changed-lines \
  "$(git -C "$REPO" diff --numstat "$BASE...HEAD" | awk '{n += $(1) + $(2)} END {print n + 0}')"
```

How this combines with the rigor tiers is in `rigor.md` ("Light runs").

The fix lane is unchanged: it spawns security and ux only for a looped
finding on a claim of their type, light or not. Verification of a light
run is `lean`: one fuzzer takes every claim, ux included, and there is no
stranger (`report.py plan`).
