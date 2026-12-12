# 2026-12-12: sum command, before and after PRs #25 and #26

Ticket: "add a sum command that adds its integer arguments", on the toy repo,
offline, one run per version.

- before: `b213fbe`, main before the merges
- after: `81c71d7`, main with #25 (delta verify rounds, pipeline scripts, merge-gate fixes) and #26 (light path)

| | Before | After |
|---|---:|---:|
| Cost (USD) | 50.14 | 10.40 |
| Wall-clock minutes | 122.1 | 18.5 |
| Model minutes | 135.9 | 20.9 |
| Orchestrator turns | 136 | 64 |
| Agent spawns | 51 | 14 |
| Claims in the final spec | 15 | 5 |
| Verify rounds to CLEAN | 4 | 1 |
| Verifier attempts | 698 | 34 |
| Findings raised | 14 | 2 |
| Output tokens (thousands) | 849.0 | 144.3 |

Both runs ended CLEAN and stopped before the PR, since the toy repo has no
remote. The config bootstrap (about $0.65 and 50 seconds per side) is not
counted.

Read with care:

- Both runs sized the ticket M, so the light path (size S only) did not run.
  The gap comes from the ported commits and from run-to-run variance.
- Most of the gap comes from one choice: the before spec grew to 15 claims
  about Unicode, encodings and very large numbers, and every round reopened
  it. The after spec kept 5 claims and passed on round 1.
- After used two verifiers per round, before three: the new planner sends the
  stranger only for ux claims, and this ticket had none.
- After deferred two low findings (closed stderr, empty argument shown like
  `''`).
