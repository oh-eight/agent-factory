# 0.6.0 with a person's rules on the finance ledger

2027-01-01, one run, Opus 5.6, `e31b661` (the skills of 0.6.0). The ticket is
`benchmark/tickets/finance-ledger`. The JSON files hold this run only, as `after`.
The other columns are from `2026-12-31-finance-ledger` and
`2027-01-01-finance-ledger`.

The rules came from `/factory calibrate`: fix wrong results until clean; fix
security, misleading text and wording in the one round; list layout,
accessibility, performance and missing tests. Other kinds had no rule.

| | 0.3.0 | 0.4.2 | 0.5.0 | 0.6.0 |
|---|---:|---:|---:|---:|
| Checks 1 to 23 | 23 | 23 | 23 | 23 |
| Checks 24 to 27 (difficult bank files) | 4 | 1 | 2 | 2 |
| Wall time | 147 min | 197 min | 111 min | 134 min |
| Cost | $63.41 | $65.47 | $61.50 | $75.71 |
| Agents | 19 | 34 | 31 | 48 |
| Claims | 30 | 28 | 28 | 31 |
| Rounds | 3 | 2 | 3 | 4 |
| Ended | clean | clean | clean | stopped at the time limit, 2 claims failing |

0.6.0 took longer, cost more and didn't finish. Its app passes the first
23 checks like the others.

## Why it didn't finish

One claim said that importing the same or an overlapping file adds no payment
twice and loses none, for every file the app can read. Files without a header
were among those; the ticket never asked for them. The app recognises a payment
by date, amount and description, and nothing in such a file says which column is
the description. The app guessed from the rows. Rounds 2, 3 and 4 each broke
the claim with another file, and each fix taught the app the last example. The
reports of two of those fixes said that some files can't be told apart, but
nothing in the factory acted on it. The fix after round 3 caused a new problem:
it can lose one of two similar payments.

## The four files the checklist missed

These went through all four apps afterwards, and are checks 24 to 27 now.

| | 0.3.0 | 0.4.2 | 0.5.0 | 0.6.0 |
|---|---|---|---|---|
| No header, files overlap | asks | wrong | counts twice | right |
| Unusual header, files overlap | asks | right | counts twice | right |
| No header, columns swapped | asks | wrong | right | counts twice |
| No header, two similar payments | asks | loses one | right | loses one |

All four apps are right with an ordinary header. Only 0.3.0 asks
when it can't know, so it is the only one that is never wrong. 0.4.2 and 0.5.0 ended
clean because no verifier tried such a file, or because the claim left it out
without saying what the app does then: it guesses.

0.6.1 changes this: a claim covers only what the input shows, the app has to ask,
refuse or warn for the rest, and a claim that breaks twice is made smaller or
kept for a stated reason. The run with
0.6.1 is in `2027-01-01-finance-ledger-0.6.1`.

## What the rules changed

They changed what happened to 33 findings: 16 were listed instead of
considered for a fix (14 missing tests), 10 misleading texts got one
round at most, and 7 were fixed that would have waited. Four findings of the build
reviewers named no kind from the list, so no rule applied to them. One reviewer opened a
file that said what a rule had changed. Both are fixed in 0.6.1.

Limits: one run per version, on a machine that was not always idle. Dialogs at
phone width were not checked for 0.6.0.
