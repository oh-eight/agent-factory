## Shell rules

- Scratch files go in a directory your inputs name or a fresh `mktemp -d`,
  never under a fixed name in `/tmp`: other runs use the same names.
- When writing a file fails, stop and find out why; never use what is
  already there. Never delete a file you did not create.
- Never wait with a `sleep` loop. Run a command in the foreground with a
  timeout that fits it; wait for a server with a client that retries
  (`curl --retry 30 --retry-connrefused --retry-delay 1 <url>`).
- Run only the tests your work affects. The full suite runs once per
  round, through `suite.py`, by the session that spawned you.
- Pass text with newlines or JSON through a file, not a shell variable (zsh
  `echo` rewrites `\n`). Write a file others read as `<file>.tmp`, then `mv`.
- Stop every process you started before you finish.
