# 0.3.0 against 0.4.1 on an ACID database in Odin

2026-12-31, one run each, Opus 5.6. The ticket is `benchmark/tickets/toy-db`.
Before is v0.3.0 (`014e397`), after is v0.4.1 (`654cc8c`).

| | 0.3.0 | 0.4.1 |
|---|---:|---:|
| Cost | $24.35 | $40.33 |
| Wall time | 78.8 min | 164.6 min |
| Model time | 55.1 min | 96.7 min |
| Agents | 19 | 31 |
| Claims | 18 | 19 |
| Rounds until clean | 2 | 5 |
| Verifier attempts | 135 | 211 |
| Findings reported | 3 | 12 |
| Parallel packages | not in this version | none, one builder |
| Acceptance check | 18 of 19, 1 skipped | 19 of 19 |

0.4.1 cost 66% more and took about twice as long, for a database that does the
same in ordinary use.

- **The skipped check** cuts the file at every byte of the last commit and
  assumes a file that only grows. 0.3.0's format also rewrites a header. The
  same test adapted to that format passes at all 93 cut points.
- **Where 0.4.1's extra rounds went.** Mostly one claim (C14) that no input
  makes the program use unbounded memory. The ticket says nothing about memory.
  Both specs have such a claim, because both versions ask for a security claim
  wherever user input comes in. 0.3.0 had listed what may take memory in the
  claim's bounds before it was verified, and it passed. 0.4.1 began with a wide
  bound; verifiers broke it in each of rounds 1 to 4, and it was settled partly
  by loosening it. Round 2 also found a real bug that lost data: a file that
  begins with another database's header was taken for an empty one.
- **What the extra work bought.** A file spliced together from two diverged
  copies of one database is refused by 0.4.1 and opened by 0.3.0. In a small
  load test (many commits, 60 kB overwrites with and without an old transaction
  open, 100,000 keys, 100,000 reads) time and memory were close to equal.
- **It did not split.** 0.4.1's spec critic answered "Single package", so this
  run says nothing about parallel builds.

Limits: one run each. For part of 0.4.1's run, and only the end of 0.3.0's,
other work shared the machine, so its wall time is somewhat high; cost and
rounds are not affected. Power cuts were judged by reading the code: both use
the full disk sync on macOS.
