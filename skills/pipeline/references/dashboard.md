# Dashboard (`<front door>` with no argument)

Run `scripts/dashboard.py` to render `_dashboard.md` and `_dashboard.html`
atomically from `$FACTORY_HOME` with zero model tokens, print the Markdown,
update `_heartbeat.json.last_view`, then resume anything in `resumable`. Keep
the Markdown to one screen when the factory is quiet.

```bash
python3 scripts/dashboard.py --home "$FACTORY_HOME"                            # writes _dashboard.md + _dashboard.html, prints Markdown
python3 scripts/dashboard.py --home "$FACTORY_HOME" --json                     # writes both files, prints JSON summary with resumable[]
python3 scripts/dashboard.py --home "$FACTORY_HOME" --serve --open             # live HTTP + SSE server on 127.0.0.1:8765 (250 ms poll)
python3 scripts/dashboard.py --demo --serve --open                             # preview built-in multi-run fixtures without state files
```

## Markdown layout (`_dashboard.md`)

```markdown
# Factory — <iso time>   profile: <name>   heartbeat: <last tick, loop state>
lattice: `$HOME/.factory/_dashboard.html`
live: `python3 "<path>/dashboard.py" --home "$HOME/.factory" --watch --open`

## Needs you
| Key | Waiting on | Question | Resume |
|---|---|---|---|
| ABC-12 | gate merge | PR #41 green, sanity MATCH, 1 approval(s). Merge? | `/factory ABC-12 go` |
| ABC-9 | escalated | C4 fails twice: should empty input return an error or 0? | `/factory ABC-9 "<answer>" && /factory ABC-9 go` |

## Running
| Key | Mode | Rigor | Stage | Round | Waves / Stack | Spend & Spawns | Next |
|---|---|---|---|---|---|---|---|
| CORE-7 | code | strict | spec | 1 | waves 1/3 done (ready: P2,P3) | $<used>, 4/60 spawns | run_spec |

## Waiting on others
| Key | PR | CI | Sanity | Review | Approvals |
|---|---|---|---|---|---|
| UI-19 | S1:#101(merged), S2:#102(open) | green | MATCH | 0 open, @ui-team | 0/1 |

## Epics
| Epic | Done | Ready | Running | Blocked | Gated |
|---|---|---|---|---|---|

## Defaults and assumptions
| Key | Kind | Decision | Change |
|---|---|---|---|
| factory | default | Allow unattended merge? no | `/factory config auto_merge yes` |
| CORE-7 | assumption | What happens to jobs in flight? they finish | `/factory CORE-7 "D2: <what you want instead>"` |
| CORE-7 | assumption | Keep C9, which the ticket does not ask for? keep: a second run bills nothing twice | `/factory CORE-7 drop C9` |
| CORE-7 | not logged | nothing logged on deviations in spec round 1 | – |

## Gaps
- obs: none -> deploy-sentinel skipped (ABC-12, ABC-9)
- profile.md is 34 days old (refresh with `/factory config rediscover`)

## Learned since last view
- default_project: ABC (3 runs)
- draft PR: agent-factory#7 (attack-catalogue, two new fuzzer cases)

## Recently done
| Key | Finished | Rounds | PR | Sentinel |
|---|---|---|---|---|
```

`Waves / Stack` lists the ready packages, or the running ones when none is
ready (`waves 1/3 done (running: P2,P3)`). Spend reads `$<used>/$<max>` when
`budget.max_cost_usd` is set.

Omit empty sections. `Needs you` always comes first, and every row in it
carries a copy-pasteable `<front_door>` command. It holds only what blocks:
gates, escalations, incidents, gated containers under `_epics/`, and
`pending_questions` with no default taken. Defaults and assumptions of open
runs, and of the factory, are listed under their own heading, 12 at most.

## The page (`_dashboard.html`)

One self-contained file: inline SVG, CSS and JavaScript, dark and light, no
network request and no font file. It opens from disk and reads without its
script; the script adds zoom, the drawer, filters and live reload.
`lattice.py` renders it, `lattice_assets.py` holds its style and script.

- Top: totals, then `Needs you` with a copy button per command. Below, the
  run filters (`All`, `Needs you`, `Active`, `Done`) and one button per run.
  The page opens on a run that needs somebody, else on an active one.
- Graph of the chosen run, in three lanes:
  - `PLAN`: `intake` -> `refine` -> `prepare`.
  - `BUILD & VERIFY`: `spec` -> `build`, or the packages of `waves.json` in
    wave columns with their dependencies -> `verify` -> gate or escalation.
    From round 2 a dashed arrow shows where the findings went back to.
  - `SHIP`: `pr` -> `nurse`, or the stacked pull requests of `slices.json`,
    with rings for CI, sanity and review -> `merge` -> `sentinel` with its
    watch or rollout progress -> `learn` -> `done`.
- Every node says its state with an icon and a word (done, running, needs you,
  failed, pending, skipped) as well as a colour. The number in its corner
  counts its standing decisions; the mark is yellow when one is a default, an
  assumption or not logged.
- Zoom and move: buttons, drag, arrow keys, `+`, `-`, `0` to fit, pinch. The
  wheel scrolls the page until the graph was clicked, and zooms with Ctrl or
  Cmd at any time. On touch, one finger moves sideways and scrolls the page,
  two fingers move and zoom.
- Click or Enter on a node opens a drawer over the graph with what belongs to
  it: decisions, the next step and resume command, claims with their stakes and
  origin, verifier findings,
  package or pull request files, rollout, pain points. Esc closes it.
- Under the graph: `Decisions`, the budget, and foldable lists, among them
  claims `Added by an agent, not in the ticket` with the command that drops
  each, `Open problems` and `Known limits`. "Verifier
  findings" are the defects of the latest report and `ledger.json`; they are
  not decisions.
- `Changed by your rules`: each problem whose triage one of the person's rules
  changed, from `verification/rules-round-N.json`.
- Under all runs: `What matters to you` (`priorities.md`, typos in it, and an open
  proposal with the commands that answer it), `Factory defaults`, epics, gaps, lessons.

Zoom, position, run, open node, open lists, filters and scroll position
survive a reload (`sessionStorage`), the theme survives longer
(`localStorage`). The whole state is embedded as JSON in
`<script id="factory-lattice-data">` with `<`, `>` and `&` escaped.

## Decisions

`Decisions` lists the run's `decisions.jsonl` (`state-schema.md`) in the order
things were decided, with filters per stage and `To review`: defaults and
assumptions that still stand, each with the command that changes it, and
topics marked `not logged`. A superseded decision stays, struck through, and
names the one that replaced it. For runs from before 0.4.2 it shows what
`status.json` (size, light or full, instructions) and `intake.md`
(`## Assumptions`) hold, marked with the file it came from.

`Factory defaults` lists `$FACTORY_HOME/decisions.jsonl` and the defaults in
`pending_questions[]`.

## Live page (`--serve` and `--watch`)

```bash
python3 scripts/dashboard.py --home "$FACTORY_HOME" --serve [--port PORT] [--poll-ms MS] [--open] [--demo]
python3 scripts/dashboard.py --home "$FACTORY_HOME" --watch [SECONDS] [--open] [--idle MINUTES]
```

`--serve` binds `127.0.0.1` (default port `8765`, `--port 0` picks a free port,
forwards cleanly over SSH from remote devboxes). It answers only requests
addressed to `localhost`, an IP address or the `--host` name, so no website can
read it through a name of its own. It streams Server-Sent Events
from `/events` every `250 ms` by default (`--poll-ms`). The open page patches
its panels in place without reloading, flashes the cadence pill on each synced
file, lets the reader cycle `250ms` / `100ms` / `1s` / `Paused` (`p`), force a
rescan (`r`), toggle built-in `--demo` fixtures (`d`), or cycle the 7 dark and
light themes (`t`). Neither `--serve` nor `--watch` updates `last_view` or
`last_tick`. `--demo` without `--serve` writes `_dashboard.demo.md` and
`_dashboard.demo.html`, never the real pages.

`--watch` is the file-only fallback when no port is wanted. A person runs it in
a terminal of their own; `version.py check` prints the command when a run
starts. Never start `--serve` or `--watch` unattended inside an agent turn:
both run until Ctrl-C or `--idle` minutes without a change. `--watch` looks
every 2 seconds, writes only `_dashboard.*`, waits for a half-written
`status.json` or `config.json`, keeps the last good page on error, and exits if
another watcher holds the lock.

A `file://` page loads `_dashboard.rev.js` every 3 seconds and reloads when its
revision is newer, pausing while the reader drags, zooms or selects text (then
showing `Update ready`).

## Resume step

After printing `_dashboard.md`, inspect `resumable` from
`python3 scripts/dashboard.py --home "$FACTORY_HOME" --json` (every run whose
active lock is older than 2 hours with no progress, or whose gate or
escalation received an unapplied instruction) and run `pipeline KEY` for each.
Say which runs were resumed in one line.
