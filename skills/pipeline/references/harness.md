# Harness notes

Detect the harness at the start of every front-door run and record it in
`status.json.harness` and the profile's `## Harness` section. Role execution
resolves to one of three isolation tiers from `profile.md`:

1. `subagent`: `agent: yes` (Claude Code `Agent` tool).
2. `subsession`: `agent: no` and `subsession` / `## session` is not `none`
   (Cursor or Codex in a session-capable workspace via `session.spawn` +
   `session.wait`).
3. `same-session`: `agent: no` and `subsession: none` (degraded inline
   fallback in the current session).

| Need | `subagent` (`agent: yes`) | `subsession` (`agent: no`, `## session` present) | `same-session` (`agent: no`, `subsession: none`) |
|---|---|---|---|
| Spawn a role in a fresh context | `Agent`: `subagent_type: general-purpose`, `model` from `governor.md`, prompt = role file + `## Inputs` | `session.spawn(prompt, label, model)` then `session.wait(session_id)` | Read the role file and follow it inline in the current session; write its output file before starting the next role |
| Parallel role fan-out | Multiple `Agent` calls in one message | Call `session.spawn` for each ready role first, then `session.wait` on every `session_id` | Run sequentially, one role at a time |
| Follow-up prompt (`relint`, missing output) | Re-spawn `Agent` once with `relint` / `draft` inputs | `session.send(session_id, prompt)` then `session.wait(session_id)` (or re-spawn once if closed) | Run the follow-up pass inline once |
| Invoke another skill | `Skill` tool | Read that skill's `SKILL.md` and follow it inline | Read that skill's `SKILL.md` and follow it inline |
| Recurring passes | `loop` skill (`/loop 15m <front door> tick`), else `CronCreate` | Tell the user to run `<front door> tick` by hand or from a shell loop | Tell the user to run `<front door> tick` by hand or from a shell loop |
| MCP tools | `mcp__<server>__<name>`; prefix from profile | Tool names as the harness shows them; `mcp_prefix` may be empty | Tool names as the harness shows them; `mcp_prefix` may be empty |
| Ask the user | `AskUserQuestion` | Plain question in the reply, then stop | Plain question in the reply, then stop |

## Spawning a role

Under `subagent` (`agent: yes`):

```
Agent(
  subagent_type: "general-purpose",
  model: <from governor.md>,
  description: "<role> for <KEY>",
  prompt: <full text of skills/<skill>/agents/<role>.md>
          + <output of: python3 skills/pipeline/scripts/directives.py show --role <role> --run <run dir> --round <N>>
          + "\n\n## Inputs\n" + one `- name: /absolute/path or value` line per input
)
```

Under `subsession` (`agent: no` and `## session` active):

```
sid = session.spawn(
  prompt: <the same three parts>,
  label: "<role> for <KEY>",
  model: <from governor.md, when supported by the session tool>
)
session.wait(sid)
```

## Waiting

Never wait with `sleep`, a loop over a file, or repeated status calls: each
look costs a turn, and the measured runs lost 20 to 25 minutes to it.

| Harness | Agents | Commands |
|---|---|---|
| Claude Code | An `Agent` call returns when it ends. One in the background sends a notification: go on with other work, and with none left, end the turn | Up to 10 minutes: foreground with a `timeout` that fits. Longer: `run_in_background`, whose end notifies you |
| Cursor, Codex and others with sessions | `session.wait(sid)` blocks; when it returns early, call it again with its longest timeout | Foreground with the longest timeout the tool takes; for longer ones save the exit code and use the shell tool's own wait |
| Same session | Nothing to wait for | As above for the tool at hand |

A deploy, a CI run or a review is waited for by ending the pass: the
heartbeat looks again.

Both `subagent` and `subsession` start with a clean context: no conversation
history, no skills, no open files. Pass absolute paths (`$HOME` and
`$FACTORY_HOME` expanded). Every role file starts with the same header rule:
"You receive an `## Inputs` block after this text. If any input is missing,
stop and say which." Every role returns under 30 lines; detail goes to the
output file named in its inputs. Record `subagent` calls with `costs.py add`,
`subsession` calls with `costs.py add --subsession`, and inline calls with
`costs.py add --same-session`; both `subagent` and `subsession` count toward
`budget.max_agent_spawns`.

A run that can spawn the verifier personas (via `Agent` or `session.spawn`)
can spawn `spec-task`'s roles. Never replace a `spec-task` round with an
inline edit of the deliverable, including delta rounds on docs-only tickets.
`clock.py` holds a round in `spec` until `build/round-N/` has
`intent-gaps.md`, `spec-critique.md`, `builder.md` and `summary.md` (round 1
also `intent-checks.md`), one full suite result, and an `integration.md` for
each contract packages share. For a role that had nothing to do, write the
file with `skipped: <reason>` and append the reason to `run.log`.

## Worktree concurrency under `subsession`

Child sessions run as independent OS processes against the filesystem, so
concurrent writes to the same git checkout would race on `.git/index.lock` and
working-tree files. Follow three rules:

- **Parallel safe on shared `<REPO>` checkout (read-only / state-file-only roles)**:
  `intent-verifier ∥ spec-critic` (neither writes to `<REPO>`; `intent-verifier`
  reads `intake.md`, `context.md`, `sources/` without seeing `spec.md`),
  `security` (reads `$B/diff.patch`), and `pr-sanity-check` (reads via
  `pr_tool`). Spawn all ready child sessions first with `session.spawn`, then
  call `session.wait` on each `session_id`.
- **Parallel safe via per-worker detached git worktrees**: in-run wave builders
  (`$RUN/waves/wt-<id>`) and multi-persona or sharded `adversarial-review`
  verifiers (`$V/wt-round-N-<persona>`). Materialise every worktree in the
  parent session before calling `session.spawn`, wait for all child sessions to
  finish, then merge or check repository integrity in the parent session.
- **Sequential on main `<REPO>` checkout**: single-package `builder`, `qa`
  (commits and pushes tests in `<REPO>`), `mutation-auditor` on `<REPO>`, and
  `review-nurse` nit commits: at most one at a time. `security`, `ux` and the
  verifiers' worktrees do not touch its git index and run alongside.

## Isolation in sequential mode

When both `agent: no` and `subsession: none` hold, roles run inline in the same
session and the verifier's isolation is weaker: the session has already seen
the code. Follow the verifier's forbidden list strictly anyway, record
`isolation: same-session` in the report header, and say so on the dashboard. A
same-session CLEAN still counts, with that label.

## Shell

The full output of `directives.py show` goes into every role's prompt, copied and
never summed up, also for a role that only reads. Its `## Everyone` part
(`directives.md`) binds the session that runs a skill just the same, except that
the session makes the round's one full suite run, through `suite.py`.
