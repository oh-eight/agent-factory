# 0.6.1 on the finance ledger

2027-01-01, one run, Opus 5.6, `9bdce48` (the skills of 0.6.1 before its
release). The ticket is `benchmark/tickets/finance-ledger`, with the same rules
as the 0.6.0 run. The JSON files hold this run only, as `after`. The 0.6.0
column is from `2027-01-01-finance-ledger-0.6.0`, which also compares the older
versions.

| | 0.6.0 | 0.6.1 |
|---|---:|---:|
| Checks 1 to 23 | 23 | 23 |
| Checks 24 to 27 (difficult bank files) | 2 | 3 |
| Wall time | 134 min | 129 min |
| Cost | $75.71 | $61.06 |
| Agents | 48 | 35 |
| Claims | 31 | 26 |
| Rounds | 4 | 4 |
| Ended | stopped at the time limit, 2 claims failing | ready for a pull request, 1 medium problem left open |

It still needed four rounds and about the same time. The rounds were smaller:
3, 1, 1 and 1 failing claims, against 7, 3, 2 and 2.

## The import promise

It broke once, in round 1, and held after that one fix: a payment imported into
the wrong account and then moved was added again by the next import. The app
could know that, so the fix was a real one. The claim covers an overlapping file only for the
same account and the same choice of columns, and leaves out the same purchase
under another description: that row is added, with a warning before anything is
saved. The reason was logged in round 1. In 0.6.0 the matching claim covered
every readable file and broke in rounds 2, 3 and 4.

The claim that broke twice here was about the filters on the transactions page.
The spec writer kept it, gave the reason, and it held after the next fix.

## The four difficult files

| | 0.6.0 | 0.6.1 | Balance if you save anyway |
|---|---|---|---:|
| No header, files overlap | right | warns | 2062.80, not 962.80 |
| Unusual header, files overlap | right | warns | 2062.80, not 962.80 |
| No header, columns swapped | counts twice | warns | 2193.60, not 1096.80 |
| No header, two similar payments | loses one | loses one | -6.00, not -11.00 |

A warning passes the check, but it is less than the right balance, and 0.6.0 got
the first two right without one. The page chooses the description column anew for
each file, so the second file gets another column than the first. That is the
case the claim leaves out, and the app walks into it by itself. It can't skip
only the doubtful rows either: save all, change the columns, or cancel.

In the last file it reads "Card payment" as the description of two different
payments and says that the second is "already there". It shows the full line, but
not that this could be wrong, so it fails.

## Rules, kinds and decisions

- Every problem found in the code named a kind. No reviewer read the rules.
- The rules changed what happened to 12 findings (33 in 0.6.0).
- 23 decisions about promises were logged, and the pull request lists 21 of
  them. Some are design choices rather than promises, and the list showed the
  answers without the questions. It shows both now, and the instructions send
  design choices elsewhere; no run has measured that.

## Notes

- The problem left open: for a file whose first line has a quote that never
  closes, the API says there are no rows to import instead of naming the quote.
  Nothing is stored.
- `entries.csv` in the export also holds the old version of a corrected
  transaction. Its sums match the balances only without the rows that
  `transactions.csv` does not mark `current`, and the export doesn't say so.

Limits: one run per version, on a machine that was not always idle. Dialogs at
phone width were not checked.
