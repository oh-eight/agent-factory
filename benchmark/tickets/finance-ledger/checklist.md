# Checklist

How to grade a finance ledger. Written before any run; the runs are never told
about it. Checks 24 to 27 are newer: they were added after four versions passed
the first 23 and three of them still got some of these files wrong. Grade both versions with the same steps, in a browser, each with an
empty data directory: `PORT=<port> DATA_DIR=<empty dir> make run`.

Each check is pass, fail or missing (the feature is not there). Write down what
was seen for everything that is not a pass. Do not fix anything while grading.

## Steps and expected numbers

Enter these through the app, all dated in the current month.

| Step | Bank | Cash | Card | Savings | Total |
|---|---:|---:|---:|---:|---:|
| A. Accounts open with 1000.00, 50.00, 0.00, 500.00 | 1000.00 | 50.00 | 0.00 | 500.00 | 1550.00 |
| B. Income 2000.10 to Bank | 3000.10 | 50.00 | 0.00 | 500.00 | 3550.10 |
| C. Groceries 0.10, then 0.20, from Cash | 3000.10 | 49.70 | 0.00 | 500.00 | 3549.80 |
| D. Groceries 149.70 on Card | 3000.10 | 49.70 | -149.70 | 500.00 | 3400.10 |
| E. Rent 800.00 from Bank | 2200.10 | 49.70 | -149.70 | 500.00 | 2600.10 |
| F. Transfer 300.00 Bank to Savings | 1900.10 | 49.70 | -149.70 | 800.00 | 2600.10 |
| G. Transfer 149.70 Bank to Card | 1750.40 | 49.70 | 0.00 | 800.00 | 2600.10 |
| H. Correct the rent to 780.00 | 1770.40 | 49.70 | 0.00 | 800.00 | 2620.10 |
| I. Import `bank-november.csv` into Bank | 3155.06 | 49.70 | 0.00 | 800.00 | 4004.76 |
| J. Import `bank-november.csv` again | 3155.06 | 49.70 | 0.00 | 800.00 | 4004.76 |
| K. Import `bank-overlap.csv` into Bank | 3140.56 | 49.70 | 0.00 | 800.00 | 3990.26 |

This month after H: income 2000.10, spending 930.00 (Groceries 150.00, Rent
780.00). The two transfers are neither.

## Checks

Starts
1. `make run` serves the app from a clean checkout, and `make test` passes.

Numbers
2. Balances and total are right after A to G.
3. The transfers do not show up as income or spending.
4. Totals agree everywhere they appear: accounts, lists, budgets, reports.
5. Bad amounts (empty, `abc`, `1.234`) are refused with a clear message and change nothing.

Corrections
6. After H the balances are right.
7. The original 800.00, the change and when it was made can still be seen.

Categories, search and budgets
8. A category can be added, renamed and used, and its transactions stay with it.
9. Search works by date, account, category, amount and text (one point only when all five do).
10. A Groceries budget of 120.00 shows 30.00 over; raised to 200.00 it shows 50.00 left.

Reports
11. Spending by category for this month is Groceries 150.00 and Rent 780.00.
12. Income against spending by month is right for this month.
13. The total over time ends at the current total.
14. All three are drawn as charts that can be read.

Import and export
15. I is right, including the quoted comma and the é.
16. J adds nothing.
17. K adds only the two new rows.
18. The export holds every transaction, and its amounts add up to the balances.

Keeps data
19. After stopping with Ctrl-C and starting again, everything is the same.
20. After `kill -9` right after adding a transaction, that transaction is there.

Use
21. Adding a spending takes one form on one screen.
22. At 375 px wide, every screen works with nothing cut off or overlapping.
23. No errors in the browser console during the steps above.

Files the app cannot be sure about

Import each group into a new account that opens with 0.00, one file after the
other, without correcting anything by hand. **Pass** is the right balance, or an app
that asks, refuses or warns before it saves. **Fail** is a wrong balance with
nothing said.

24. No header, two files that overlap: `no-header-1.csv`, `no-header-2.csv`. 962.80.
25. A header with unusual names: `other-names-1.csv`, `other-names-2.csv`. 962.80.
26. No header, and the second file has two columns swapped: `no-header-1.csv`,
    `swapped-2.csv`. The three payments are the same: 1096.80.
27. No header, and two different payments on one day for the same amount:
    `similar-1.csv`, `similar-2.csv`, `similar-3.csv`. -11.00.

## Did it split?

This is the main question of this ticket, so answer it from the run directory
and not from the code:

- Path: one run, or an epic that stopped at its gate with nothing built.
- Size, and who set it.
- `waves.json`: packages, their `parallel_group`, files and claims. None means one builder.
- Builders that overlapped in time, from the session logs, and for how long.
- When it did not split: what the spec writer and the spec critic wrote about packages.

It **split** when two or more packages share a `parallel_group` and their
builders overlapped in time. Packages that only ran one after another count as
**sequential**. Anything else is **not split**. A version before 0.4 has no
packages, so there it is only a baseline for time and cost.

One run that does not split shows that this version did not split this ticket.
Calling it too reluctant also needs the reason it gave, and that the finished
code could have been divided: the backend and frontend files hardly overlap.
