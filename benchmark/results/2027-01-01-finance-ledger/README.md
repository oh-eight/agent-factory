# 0.5.0 on the finance ledger, against 0.4.2 and 0.3.0

2027-01-01, one run each, Opus 5.6. The ticket is `benchmark/tickets/finance-ledger`.
The JSON files compare 0.4.2 (before, `76f2298`) with 0.5.0 (after, `a3248b5`).
The 0.3.0 and 0.4.2 runs are the ones in `2026-12-31-finance-ledger`.

| | 0.3.0 | 0.4.2 | 0.5.0 |
|---|---:|---:|---:|
| Checklist | 23 of 23 | 23 of 23 | 23 of 23 |
| Wall time, without laptop sleep | 147 min | 197 min | 111 min |
| Until the first full build | 34 min | 62 min | 41 min |
| Cost | $63.41 | $65.47 | $61.50 |
| Agents | 19 | 34 | 31 |
| Claims | 30 | 28 | 28 |
| Rounds until clean | 3 | 2 | 3 |
| Full test suite runs | 37 | 47 | 32 |
| of those, by verifiers | 2 | 2 | 0 |
| of those, by QA | 2 | 20 | 5 |
| Builders at the same time | yes | no | yes |

0.5.0 builds an app that is right to the cent in every step, like the other two,
in 44% less time than 0.4.2 and for about the same money.

- **Did it split?** Yes. The server and the browser app were built at the same
  time, against an API document written first. 0.4.2 built them one after the other.
- **What the third round was for.** Round 1 found one failed claim out of 28.
  Round 2 found none, only smaller problems, and still sent them back. The
  round after that fixed three messages that could be off screen and one crash.
- **Claims beyond the ticket.** None about memory, time or file size.
- **What went wrong.** The session stopped the app with `pkill -f` and a pattern
  that also matched unrelated programs on the machine. It also made one fix
  itself instead of giving it to a builder, and that fix caused the crash found
  in round 2.

This run used `a3248b5`. The per-role directives, the fix rules (one round for
everything below high priority) and the parallel fixers were written afterwards,
because of what this run and the earlier ones showed. They are not in these numbers.

Limits: one run each. For part of the time 0.3.0 and 0.4.2 ran side by side on
the same machine, which slows both; 0.5.0 had no second run next to it. So
some of the time difference is not due to the version. All suite counts in the table come
from one counter over the transcripts that recognises more commands than the one
behind `2026-12-31-finance-ledger/README.md`, and leaves out runs of selected
tests, so the numbers differ from that file. The checklist was gone through with a script in headless Chrome,
and screenshots were looked at.
