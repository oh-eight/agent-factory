# 0.3.0 against 0.4.2 on a finance ledger

2026-12-31, one run each, Opus 5.6. The ticket is `benchmark/tickets/finance-ledger`.
Before is v0.3.0 (`014e397`), after is the 0.4.2 branch before its release (`76f2298`).

| | 0.3.0 | 0.4.2 |
|---|---:|---:|
| Cost | $63.41 | $65.47 |
| Wall time, without 14 min of laptop sleep | 147 min | 197 min |
| Model time | 133.8 min | 151.1 min |
| Agents | 19 | 34 |
| Claims | 30 | 28 |
| Rounds until clean | 3 | 2 |
| Verifier attempts | 207 | 332 |
| Findings reported | 17 | 18 |
| Full test suite runs, all agents | 29 (15 min) | 85 (46 min) |
| Builders at the same time | yes, backend and frontend | no, one after the other |
| Checklist | 23 of 23 | 23 of 23 |

Both apps do everything the ticket asks, with the same numbers to the cent.
0.4.2 cost 3% more and took about a third longer.

- **Did it split?** *Sequential.* 0.4.2 cut the work into two packages, the
  server and then the browser app, in separate groups. The second waited for
  the first because it uses the server's API. They share no files, and the API
  was going to be written down anyway, so they could have been built at the same
  time against that document. The builds took 24 and 24 minutes in a row. 0.3.0
  has no packages, but its session started a backend and a frontend builder
  together and had both first versions after about 22 minutes.
- **Where the rest of the time went.** In 0.4.2, QA in round 1 took 59 minutes
  while verification waited, and the whole test suite ran 85 times.
- **Claims beyond the ticket.** Both versions promised that the database file
  itself refuses bad entries, and that hostile requests cannot exhaust the app.
  In 0.4.2 verifiers broke the first by editing the file with its checks turned
  off (3 of 16 findings in round 1). In 0.3.0 they broke the second with slow
  parallel previews and deeply nested bodies (2 of 13).
- **Small differences.** 0.3.0 warns when imported rows are older than the
  account's opening balance; 0.4.2 does not. 0.4.2 answers an amount of 0 with
  "a whole number of cents from 1 to 99999999999", which is hard to understand.
  0.4.2 has refunds, a list of recent changes, and imports without choosing a
  category for each row.

Limits: one run each. The first 0.3.0 run stopped after 21 minutes ($10.52, not
counted) because a headless session ends background agents after 10 minutes of
waiting; `run.sh` now turns that off, and 0.3.0 was started again 40 minutes
after 0.4.2. The 0.4.2 run kept the old setting. The `wall_min` values in the
JSON files include the sleep. The checklist was gone through with a script in
headless Chrome, and the screenshots were looked at.
