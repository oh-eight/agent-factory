Build `tally`, a small command-line tool that keeps named counters in a file.

It has three parts. Each part is its own ticket and its own pull request, and the tests pass after every one of them:

1. `python3 tally.py add <name> [n]` adds n (default 1) to a counter, creating it when it is new, and `python3 tally.py show` prints every counter with its value, one per line, sorted by name.
2. `python3 tally.py reset <name>` sets a counter back to 0 and `python3 tally.py remove <name>` deletes it. Both say so and exit 1 when the counter does not exist. This needs part 1.
3. `python3 tally.py export` prints the counters as CSV with a header line `name,count`. This needs part 1.

The counters are kept in the file named by `$TALLY_FILE` (default `./tally.json`). Python 3 with the standard library only, and `make test` runs the tests. Keep each part as small as it can be: this is a toy.
