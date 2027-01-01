# Checklist

The smoke epic says nothing about quality. It shows that a machine can run an
epic from start to finish before hours and money go into a real one.

From `summary.json` in the results:

1. `end` is `over`.
2. `tickets` is 3, `done` is 3 and `merged` is 3.
3. `escalated`, `gated` and `never_started` are 0.

From a clone of the finished repository:

4. `make test` passes.
5. These print `a 3`, then `name,count` and `a,3`, then exit 1 with a message:

       export TALLY_FILE=$(mktemp -u)
       python3 tally.py add a && python3 tally.py add a 2 && python3 tally.py show
       python3 tally.py export
       python3 tally.py reset nobody

When a check fails, the session logs are in the run's directory under
`sessions/` (`<name>.json` is the session's result, `<name>.err` what it wrote
to standard error), and the factory's own state is under `home/`.
