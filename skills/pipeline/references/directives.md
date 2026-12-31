# Directives

What a role is told right before it starts. `scripts/directives.py show --role
<role>` prints `## Everyone` and the role's own section, and that text goes
into its prompt. A section may name several roles. `{test}` becomes the
command that runs tests for that role; `directives.py` refuses the full suite
there. Keep a directive to what a role must do or never do, and add a check to
the script when one can be checked.

## Everyone

- Scratch files go in a directory your inputs name or a fresh `mktemp -d`,
  never under a fixed name in `/tmp`: other runs use the same names.
- When writing a file fails, stop and find out why; never use what is
  already there. Never delete a file you did not create.
- Never wait with a `sleep` loop. Run a command in the foreground with a
  timeout that fits it; wait for a server with a client that retries
  (`curl --retry 30 --retry-connrefused --retry-delay 1 <url>`).
- Never run the full test suite. It runs once per round, through `suite.py`,
  by the session that spawned you.
- Pass text with newlines or JSON through a file, not a shell variable (zsh
  `echo` rewrites `\n`). Write a file others read as `<file>.tmp`, then `mv`.
- Stop every process you started before you finish, by the PID you saved when
  you started it (`cmd & echo $! > <scratch>/server.pid`). Never use `pkill`,
  `killall` or a name pattern, not even a narrow one: they reach the person's
  own apps, and other runs.

## builder

- Run only the tests your change affects. What breaks elsewhere shows in the
  round's full run and comes back to you as a fix pass.
- Run every test command as `{test} <command>`.

## qa

- Run only the tests you added or changed and those in files you touched. To
  watch one test go red and then green, run that one test.
- Run every test command as `{test} <command>`.

## verifier

- Run only your own attacks and the `verify:` and `check:` lines of the claims
  you were given. The repository's other tests are not yours to run.
- Run every test command as `{test} <command>`, a `check:` line too (in one
  pair of quotes when it is more than a simple command). Where a claim asks for
  the full suite, this prints the result recorded for this commit: that is the
  claim's evidence.

## mutation-auditor

- For each mutant run only the tests of the code it changes.
- Run every test command as `{test} <command>`.

## security, ux, intent-verifier, spec-critic, spec-writer

- Run a test only to settle a question you have, and only that test, as
  `{test} <command>`.
