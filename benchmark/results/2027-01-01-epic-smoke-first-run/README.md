# The smoke epic, every role on Sonnet

2027-01-01, one run of `benchmark/epic.sh v0.6.1 benchmark/tickets/epic-smoke`
with `BENCH_MODEL=sonnet BENCH_ROLE_MODELS=all` (Sonnet 5.6) and two tickets at
a time. This run exists to show that an epic runs from start to finish on one
machine with nothing outside it. The ticket is a toy, so the numbers say
little about the factory or the model.

| | |
|---|---:|
| Ended | over |
| Wall time | 29 min |
| Cost | $20.56 |
| Tickets planned, done | 3, 3 |
| Pull requests, merged | 3, 3 |
| Tickets built at the same time, at most | 2 |
| Follow-up tickets filed on the way | 4 |
| Sessions | 14: 1 planning, 3 tickets, 10 heartbeats |
| Cost of the heartbeats | $5.62 |
| Claims, rounds, agents | 17, 5, 44 |

The checklist of the ticket passes: the five checks in
`benchmark/tickets/epic-smoke/checklist.md`, with 26 tests in the finished
repository.

| Ticket | Waited for | Started | Ended | Cost | Claims | Rounds | Agents |
|---|---|---:|---:|---:|---:|---:|---:|
| LOCAL-2 add and show | | 1 min | 9 min | $4.14 | 6 | 1 | 13 |
| LOCAL-3 reset and remove | LOCAL-2 | 13 min | 24 min | $5.09 | 6 | 2 | 16 |
| LOCAL-4 export | LOCAL-2 | 13 min | 22 min | $4.90 | 5 | 2 | 15 |

What it showed about the run itself:

- Planning took 1.4 minutes and $0.81, and gave the three tickets with the
  order the ticket asks for.
- LOCAL-3 and LOCAL-4 started 3.5 minutes after LOCAL-2's session ended: the
  heartbeat first looked at the check, then merged, then started the two.
- A quarter of the money went to heartbeats. On a toy that is a lot; on
  tickets that take an hour it is not.
- Each of the three tickets was sized M and got a full round of reviewers, for
  a change of a few dozen lines.
