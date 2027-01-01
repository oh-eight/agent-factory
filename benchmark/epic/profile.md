# Profile: bench-local
generated: @NOW@  by: /factory  harness: claude-code

## Harness
mcp_prefix:
agent: yes
subsession: none
skill: yes
loop: no
tools_present: git rg python3 make
notes: |
  A benchmark on one machine. Nothing may leave it: there is no code host, no
  hosted tracker and no chat. The benchmark itself runs `/factory tick` again
  and again, so never start a loop or a cron entry for the heartbeat.

## tracker
tool: file
auth: ok
notes: |
  The file tracker under $FACTORY_HOME/tickets (factory/references/file-tracker.md).
  Keys are LOCAL-<n>. Children attach through `parent:`; a container has
  `type: container`.

## sources
tool: mixed
hosts:
  "*": builtin:WebFetch

## chat
tool: none

## code
tool: cli:rg

## pr
tool: cli:python3 @FORGE@
auth: ok
connect: none
comment_prefix: ""
branch_prefix: "bench/"
body: builtin:pr-template
ops:
  create: python3 @FORGE@ create --base {base} --head {head} --title "{title}" --body-file {file} [--draft]
  view: python3 @FORGE@ view {n}
  diff: python3 @FORGE@ diff {n}
  files: python3 @FORGE@ files {n}
  checks: python3 @FORGE@ checks {n}
  comments: python3 @FORGE@ comments {n}
  reviews: python3 @FORGE@ reviews {n}
  comment: python3 @FORGE@ comment {n} --body-file {file}
  reply: python3 @FORGE@ comment {n} --body-file {file}
  edit: python3 @FORGE@ edit {n} [--title "{title}"] [--body-file {file}]
  ready: python3 @FORGE@ ready {n}
  merge: python3 @FORGE@ merge {n} --strategy squash
  search: python3 @FORGE@ search {words}
  request_reviewers: none
notes: |
  A stand-in for a code host: the origin is a directory on this machine and its
  pull requests are files inside it. Run every command from inside the
  repository. Push the branch to origin before `create`. Every command but
  `diff` prints JSON; `view` gives number, state (open, merged, closed), draft,
  base, head, head_sha, mergeable, url and merged_sha. Exit 1 is a refusal with
  the reason on stderr. Nobody reviews and no approval is needed. `merge`
  refuses a draft, a conflict with the base and a failing check. Never use `gh`
  or another code host here.

## ci
tool: cli:python3 @FORGE@ checks {n}
auth: ok
ops:
  status: python3 @FORGE@ checks {n}
  failed_jobs: python3 @FORGE@ failed-jobs {n}
  logs: python3 @FORGE@ logs {job}
  retry: python3 @FORGE@ retry {job}
root_cause: none
flake_patterns: @FLAKES@
notes: |
  One check: the repository's test command, run on the pull request merged
  into its base as the base is now. It runs when asked and has its answer when
  the command returns, so it is never pending. It runs again by itself when
  the base has moved.

## obs
tool: none

## deploy
tool: none

## incidents
tool: none

## dispatch
tool: cli:python3 @DISPATCH@ --work @WORK@
ops:
  spawn: python3 @DISPATCH@ --work @WORK@ spawn {label} "{prompt}"
  status: python3 @DISPATCH@ --work @WORK@ status {handle}
  stop: python3 @DISPATCH@ --work @WORK@ stop {handle}
notes: |
  `spawn` starts a headless session for the ticket in its own clone of the
  origin and returns at once with the handle. `status` prints `running`,
  `idle: ...` or `ended: ...`. `idle` means the session finished its turn and
  the run waits for the heartbeat (checks, merge): the ticket is still running,
  not ended. `spawn` exits 1 when the benchmark's money is spent; nothing more
  can start then.

## session
tool: none

## knowledge
tool: none

## design
tool: none

## voice
tool: builtin:prose

## Gaps
- chat: none; messages are printed
- obs, deploy, incidents: none; nothing is watched after a merge
- knowledge, design: none
- pr.connect, pr.request_reviewers: none; nobody reviews and approvals are not required
