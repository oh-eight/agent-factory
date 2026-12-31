# Light path

A light run (`status.json.light` is `true`, decided by
`pipeline/scripts/light.py`) is a size-S code ticket without a high-stakes
claim. It differs from a full run only here. `light.py decide` runs again at
steps 3 and 5, after a security report and at every new round, and `LIGHT` is
read afresh after each: a run that turns full stays full.

| Step | Light run |
|---|---|
| 2 | Spawn only the intent-verifier. Write `$B/spec-critique.md` with one line, `skipped: light run`; it has no Blocking items. |
| 3 | After the snapshot: `python3 "$SCRIPTS/light.py" decide --run "$RUN"`. A live high-stakes claim turns the run full: spawn the critic now and handle its Blocking items as in step 2. |
| 5 | After the builder's push, measure the diff and decide again (command below). A critic left out until here is not run this round. |

```bash
python3 "$SCRIPTS/light.py" decide --run "$RUN" --changed-lines \
  "$(git -C "$REPO" diff --numstat "$BASE...HEAD" | awk '{n += $(1) + $(2)} END {print n + 0}')"
```

In verification the plan already holds what is lighter: one verifier for
every claim, security at `depth: light` on `config.light.security_model`
(unless `config.models.security` names one), no auditor, and burn-in with
`config.light.burn_in_runs`. A security report with `verdict: FINDINGS`
turns the run full from the next round.
