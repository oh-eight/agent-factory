# 2026-12-31: sum command, 0.3.0 against 0.4.1

Ticket: "add a sum command that adds its integer arguments", on the toy repo,
offline, one run per version, both at the same time on the same model.

- before: `014e397`, v0.3.0
- after: `654cc8c`, v0.4.1

| | 0.3.0 | 0.4.1 |
|---|---:|---:|
| Cost (USD) | 6.68 | 5.82 |
| Wall-clock minutes | 10.8 | 8.2 |
| Model minutes | 11.3 | 8.3 |
| Agent spawns | 11 | 10 |
| Claims in the final spec | 3 | 3 |
| Verify rounds to CLEAN | 1 | 1 |
| Verifiers | 2 | 1 |
| Verifier attempts | 28 | 6 |
| Findings raised | 0 | 0 |
| Output tokens (thousands) | 83.8 | 61.1 |
| Ticket size | M | S |
| Light path | no | yes |

Both runs ended CLEAN and stopped before the PR, since the toy repo has no
remote. The config bootstrap ($0.72 and $0.82, under a minute each) is not
counted.

## What each side built

Both fixed the same gap: a non-integer argument now prints one line on stderr
and exits 2 instead of ending in a traceback. Run by hand on the same inputs,
the two programs differ on one: two 4,300-digit numbers, whose total is longer
than Python will print. 0.3.0 prints a one-line error and exits 2. 0.4.1 ends
in a traceback and exits 1, and its verifier did not report it.

## Read with care

- One run per side cannot tell a gap this small from chance.
- Most of the difference follows from the size: 0.4.1 sized the ticket S, which
  takes the light path. 0.3.0 has a light path too, but sized the ticket M. A
  model picks the size, so another pair could come out the other way.
- The ticket is too small to reach waves, stacked pull requests or a second
  round, so this says nothing about them.
- The 2026-12-12 result ran on an older model. Do not compare its numbers with
  these.
