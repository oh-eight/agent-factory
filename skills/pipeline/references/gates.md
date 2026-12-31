# Gates

A gate is a named pause where a human may look before the factory
continues. Gates are listed in `config.json.gates` (default `["merge"]`),
overridable per run by an instruction (`<front door> KEY gates spec,merge`).

| Gate | Where | What the human sees |
|---|---|---|
| `ticket` | before any tracker `create` (single ticket, epic batch, decomposer split) | the drafted ticket(s) or `plan.md` |
| `spec` | after the spec lint, before the builder | `spec.md` and `spec-critique.md` |
| `split` | before `split_pr.py apply` when `split-plan.json` has `needs_split: true` | `split-plan.json` (ordered slices, file counts, owners, covering reviewers) |
| `pr` | before `pr.create` | the title and body, the diff stat |
| `merge` | before `pr.merge` | PR url, checks, sanity verdict, review state |

System gates are raised by a stage that cannot proceed without an answer
and has no safe default: `repo` (which repository to change), `measure`
(no observability tool), `decision` (decision and rollout modes). They use
the same mechanics below and are always on.

`merge` is on whatever the config says when the PR carries open problems
(`status.open_problems`).

## Behaviour

- Interactive session (a human is typing): `AskUserQuestion` with options
  `go`, `stop`, and `other` for an instruction. Continue on `go`.
- Unattended (a dispatched run, a heartbeat pass, no human): set
  `stage: gated`, `pending_gate: <name>`, append to `history[]`, send
  `chat.dm` with what to review and the exact resume command
  `<front door> KEY go`, and exit cleanly.
- `<front door> KEY go` runs
  `python3 scripts/clock.py go --run "<run dir>"` (which records
  `gate <name> go`, clears `pending_gate`, and restores the guarded stage;
  on an `escalated` run it calls `costs.py rebase` and advances to `prepare`
  round `N+1`; on a `stopped` run it reopens `prepare`), then enters
  `pipeline KEY`.
- `clock.py` logs the answer (`go`, `stop`, `single`) in `decisions.jsonl`.
  A gate passed in an interactive session without `clock.py` is logged with
  `decisions.py add --by human --topic gate --ref <name>`.
- `<front door> KEY stop` sets `stage: stopped`. The heartbeat skips it.
  `go` reopens it.
- An instruction left while gated (`<front door> KEY <text>`) is applied by
  the stage that resumes.
- On gate `split`, `go` runs `scripts/split_pr.py apply` to materialize
  stacked slice branches into `slices.json` and opens stacked PRs; `single`
  (or declining the split) records `split declined` in `history[]` and falls
  back to opening one PR from `branch.name`.

A gate never repeats for the same stage and round unless the artefact it
guards changed.
