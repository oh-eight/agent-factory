# Dashboard (`<front door>` with no argument)

Run `scripts/dashboard.py` to render `_dashboard.md` and `_dashboard.html`
atomically from `$FACTORY_HOME` with zero model tokens, print the Markdown,
update `_heartbeat.json.last_view`, then resume anything in `resumable`. Keep
the Markdown to one screen when the factory is quiet.

```bash
python3 scripts/dashboard.py --home "$FACTORY_HOME"          # writes _dashboard.md + _dashboard.html, prints Markdown
python3 scripts/dashboard.py --home "$FACTORY_HOME" --json   # writes both files, prints JSON summary with resumable[]
```

## Markdown layout (`_dashboard.md`)

```markdown
# Factory — <iso time>   profile: <name>   heartbeat: <last tick, loop state>
lattice: `$HOME/.factory/_dashboard.html`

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

## Gaps
- obs: none -> deploy-sentinel skipped (ABC-12, ABC-9)
- unanswered: default_project (set with `/factory config default project ABC`)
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
carries a copy-pasteable `<front_door>` command (including `pending_questions`
from `config.json` and gated containers under `_epics/`).

## Interactive State Lattice (`_dashboard.html`)

`scripts/dashboard.py` writes `$FACTORY_HOME/_dashboard.html` alongside
`_dashboard.md`: a self-contained dark/light HTML5 + inline SVG + vanilla JS
view with no external network requests.

- Header strip: KPI cards (`Needs You`, `Running`, `Waiting on CI/Review`,
  `Done`, `Fleet USD Spend`, `Heartbeat Loop`), fleet spend bar, dark/light
  theme switch (`prefers-color-scheme` + `aria-pressed` toggle), status filter
  tabs (`All`, `Needs You`, `Active`, `Done`), and per-run selector pills.
- Sheared SVG plates (`PLAN`, `BUILD & VERIFY`, `SHIP`):
  - `PLAN`: `intake` -> `refine` -> `prepare` (showing effective `rigor` and
    ticket size).
  - `BUILD & VERIFY`: `spec` -> in-run wave columns (`W0`, `W1`, ... with
    `P1..Pn` package nodes and dependency edges from `waves.json`) -> `verify`
    (with round feedback loop arc `lane: fix|spec|verify` and `gated` /
    `escalated` spur).
  - `SHIP`: `pr` -> stacked PR lanes (`S1..Sn` from `slices.json`, or single
    `nurse` node, with SVG progress rings for CI, sanity verdict, and
    approvals) -> `merge` -> `sentinel` (with soak progress ring from
    `verification/soak.json` or multi-environment rollout progress from
    `status.sentinel`) -> `learn` -> `done`.
- Live budget bars: per-run progress bars for USD spend (rebased window vs
  lifetime total), isolated spawns (`subagent`, `subsession`, `same-session`),
  active wall minutes, and rounds.
- Node detail drawer: clicking or pressing Enter/Space on any focusable SVG
  node (`tabindex="0"`, `role="button"`) displays the `clock.py decide` output,
  live spec claims (`C1..Cn`), findings and `ledger.json` status, staged
  rollout environment progress (`dev: healthy -> staging: soak -> prod:
  release`), `pain_points.json` retrospector gate and recurring fingerprints,
  wave or stacked slice files and reviewers, state artifact paths, any
  escalation question, and a copyable resume command. Run JSON is embedded inside
  `<script id="factory-lattice-data" type="application/json">` with `<`, `>`,
  and `&` escaped as `\u003c`, `\u003e`, and `\u0026`.

## Resume step

After printing `_dashboard.md`, inspect `resumable` from
`python3 scripts/dashboard.py --home "$FACTORY_HOME" --json` (every run whose
active lock is older than 2 hours with no progress, or whose gate or
escalation received an unapplied instruction) and run `pipeline KEY` for each.
Say which runs were resumed in one line.
