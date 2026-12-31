# `config.json`

Lives at `$FACTORY_HOME/config.json`. Every key has a default, so an empty
file is valid. The front door bootstraps it on first run with one batched
question. The learner may change the keys marked **learnable**; it lists
every change on the dashboard.

| Key | Default | Learnable | Meaning |
|---|---|---|---|
| `profile` | front door decides | | `discovered`, or the name of a profile written by hand |
| `default_project` | null | yes | tracker project for new tickets when nothing else decides |
| `chat_user` | null | | own chat user id for DMs (probed via `chat.whoami`) |
| `notify.chat` | true when `chat` exists | | send DMs on state changes |
| `branch_prefix` | profile default, else `<git user>/` | | prefix for factory branches |
| `gates` | `["merge"]` | | see `gates.md` |
| `auto_merge` | false | | merge without the `merge` gate (ignored unless `gates` lacks `merge`) |
| `pr_ready` | false | | open PRs ready for review instead of draft |
| `pr_require_approvals` | `true` | | require approving PR review(s) before merge; when `false` and `steps.request_reviewers` is `false` (owner-merge mode), `clock.py` waives external approval checks while enforcing post-`ready_at` green CI, `sanity.verdict == MATCH`, and `0` open review items |
| `merge_stale_seconds` | `900` | | seconds `clock.py` waits on an in-flight merge request (`pr.merge_requested_head` / `pr.merge_requested_at`) for the current head before retrying `merge` |
| `parallel` | 2 | | dispatcher slots |
| `personas` | `["fuzzer","attacker","stranger"]` | | verifier personas a full round may spawn; `verify.partition` decides which claims each one gets |
| `verify.delta` | true | | after a valid round, attack only failed and changed claims and carry the rest on their scripted checks; `false` makes every round full |
| `verify.partition` | true | | in a full round give each claim to the personas that fit its type: `security` and `negative` → attacker and fuzzer; `functional`, `perf`, `compat` → fuzzer; `ux` → stranger. An object replaces rows (`{"functional": ["fuzzer","attacker"]}`); `false` sends every claim to every persona |
| `verify.min_attempts` | 3 | | fewest attempts per persona on a PASS, for claim types `verify.attempts` does not name (`security`, `negative`) |
| `verify.max_attempts` | 6 | | most attempts per persona on one claim, for the same types |
| `verify.attempts` | `{"functional":[2,4],"perf":[2,4],"compat":[2,4],"ux":[1,2]}` | | `[fewest, most]` attempts per persona by claim type; an entry replaces the range for that type |
| `verify.check_timeout` | 120 | | seconds one claim's `check:` command may run |
| `verify.scripted` | true | | a claim marked `cover: exhaustive` whose check passes at the head and failed at the base commit is verified by that check, with no persona; `false` sends every claim to the personas |
| `rigor` | `"auto"` | | `auto`, `lean`, `standard` or `strict` (`spec-task/references/rigor.md`); `auto` maps `S` without `security` claims to `lean`, `L`/`XL` with `security` (or any `security` claim when `strict_security` is true) to `strict`, and everything else to `standard`. Overridable on `status.rigor` or `status.overrides.rigor`; a size-S run on the light path is `lean` but keeps mutation, and one that turned full is `standard`. `standard` or `strict` set here turns the light path off |
| `strict_security` | false | | upgrade `auto` rigor to `strict` whenever the spec has a live `security` claim |
| `steps` | `{mutation:true, ux:true, sentinel:true, split_pr:false, request_reviewers:false}` | | step toggles (`spec-task/references/rigor.md`); `config.mutation: false` or `steps.mutation: false` both disable mutation |
| `max_files_per_package` | `15` | yes | max files one in-run wave package in `waves.json` may touch (`scripts/waves.py normalise`) |
| `mutation` | true | | run mutants against QA's tests (scripted first, the auditor on survivors) |
| `burn_in_runs` | 5 | yes | times each new test is run for flakiness |
| `budget.max_rounds` | 5 | | see `governor.md` |
| `budget.max_inner_passes` | 3 | | |
| `budget.max_agent_spawns` | 60 | | |
| `budget.max_wall_minutes` | 240 | | |
| `budget.max_round_minutes` | 60 | yes | a target per round; the checkpoint reports a round over it, the valve ignores it |
| `budget.max_cost_usd` | 0 | | USD spend cap per budget window (`0` = off; see `governor.md`) |
| `verify.shard_claims` | 12 | yes | a persona the plan gives more claims than this is split into parallel shards (`fuzzer`, `fuzzer-2`, …) of at most this many |
| `verify.max_shards` | 3 | | most shards per persona; past it the shards grow instead |
| `models` | `{}` | | role → model overrides |
| `light.mode` | `"auto"` | | `auto`: a size-S code ticket takes the light path (`scripts/light.py`); `off`: every run is full |
| `light.max_changed_lines` | 150 | yes | a light run whose branch diff adds and deletes more lines than this turns full |
| `light.max_unclean_rounds` | 2 | | a light run turns full after this many FINDINGS or BLOCKED rounds |
| `light.max_agent_spawns` | 25 | yes | a light run turns full past this many spawns (the valve's own budget still applies) |
| `light.max_wall_minutes` | 90 | yes | a light run turns full past this many active minutes |
| `light.security_model` | `"sonnet"` | | model of the light-depth security review on a light run; `models.security` wins when set |
| `light.burn_in_runs` | 2 | yes | burn-in runs per new test on a light run, in place of `burn_in_runs` |
| `triage.defer_below` | `"medium"` | | in-bound findings strictly below this severity become follow-up tickets (`security` never); the full blocking rule is in `adversarial-review/references/triage.md` |
| `heartbeat` | `{nurse:15, sentinel:15, factory:30, chat:30}` | | minutes between passes |
| `burst` | `true` | | chain pure transitions and return the next executable stage immediately in `clock.py burst` without waiting for a 15-minute `tick`; `false` stops `clock.py burst` after one `decide` step |
| `chat_channels` | `[]` | | channels `chat-intake` watches |
| `learner.only_on_pain_points` | `true` | | gate `retrospector` spawns on `scripts/pain_points.py` so clean Round-1 runs cost zero learner model tokens |
| `learner.apply_config` | true | | let the learner change learnable keys |
| `learner.open_prs` | true | | let the learner open draft PRs against skill repos |
| `repos` | `{}` | yes | component or project → repository path mapping |
| `sentinel.window_minutes` | 120 | yes | post-deploy watch window (and default per-environment `soak_minutes` when `sentinel.environments` is used) |
| `sentinel.environments` | `[]` | | ordered staged rollout environments (`"dev"` or `{name, soak_minutes?, recheck_minutes?}`; `recheck_minutes` defaults to `30`, `0` disables periodic recheck); empty `[]` uses classic single-window sentinel |
| `cartography_ttl_days` | 14 | | re-map an area after this many days |
| `offline` | false | | no tracker, chat or PR writes; used for dry runs. Files are still written |
| `front_door` | set by the front door | | the command that owns this state (`/factory`); used in resume commands, heartbeat prompts and dispatch prompts |
| `skill_repos.engine` | the `origin` remote of the checkout the engine skills are installed from (resolve the installed skill symlink, then `git remote get-url origin`) | | where the learner sends engine reference edits. A vendor front door that ships a vendored copy of the engine must set this explicitly at bootstrap (from its vendoring pin), since the default would resolve to the copy |
| `skill_repos.profile` | null | | where the learner sends edits to the profile's data files, when they live in a repository |
| `learner.branch_prefix` | `branch_prefix` | | prefix for learner PR branches |
| `chat_auto_dispatch` | false | | chat-intake adds `factory-auto` to tickets it creates |
| `chat_backfill_minutes` | 60 | | how far back a first chat-intake pass reads |
| `chat_pending_passes` | 14 | | passes to wait for an author's answer before dropping an ambiguous ask |
| `discovery.ignore` | `[]` | | tool families or server names discovery must skip (agnostic front door) |
| `discovery.answers` | `{}` | | answers to past bootstrap questions, so rediscover does not ask again |
| `pending_questions` | `[]` | | config questions nobody could be asked, in the shape below; an entry is removed when `config` answers it |
| `refine.mode` | `"auto"` | | `auto`: interview when a blocking thinness check fails; `always`: interview every new brief or loaded ticket; `off`: never interview (deferred behaviour only). See `ticket-refiner` |
| `refine.max_rounds` | 5 | yes | questions per refine interview on one ticket |
| `refine.epic_rounds` | 6 | yes | questions shared across one container's thin children in `epic-intake` |

`chat_channels[]` entries are either a channel id string or
`{channel, auto, kind: channel|dm}`.

`pending_questions[]` entries have one shape:

```json
{"key": "auto_merge", "ts": "2026-12-17T10:00:00Z", "question": "Allow unattended merge?", "options": ["no", "yes"],
 "default_taken": "no", "change": "/factory config auto_merge yes"}
```

`key` is the config key the answer sets, `options` may be `[]`, and `change`
is the command that sets another answer. `default_taken` is the value the
factory went on with, or `null` when it has none: only then does the question
block, and only then is it under "Needs you" on the dashboard. A default that
was taken is listed under "Factory defaults" instead, and is logged in
`$FACTORY_HOME/decisions.jsonl`. Guesses about one ticket belong in that run's
`decisions.jsonl`, not here.

The dashboard still reads entries written before 0.4.2: `id` for `key`,
`guess` or `default` for `default_taken`, `resume` for `change`, a default
named only in the question ("Default taken: no, …"), and a plain string.

`<front door> config` prints the effective config with defaults filled in
and the source of each value (default, file, learned on <date>).
`<front door> config <free text>` edits one key from a sentence
("default project VE", "gates spec,merge", "turn mutation off") and shows
the diff before writing.
