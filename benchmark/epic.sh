#!/usr/bin/env bash
# epic.sh <ref> <ticket dir> [name]: run one epic through the factory at <ref>,
# unattended and on this machine only, then save the numbers to
# benchmark/results/<date>-<name>[-<model>]/.
#
# <ticket dir> holds a ticket.md and a seed.sh (benchmark/tickets/meal-planner).
# The ticket is filed as an epic (LOCAL-1, a container with no children) and the
# run starts with `/factory LOCAL-1`.
# The factory plans the epic, splits it into tickets and builds each in its own
# session and its own clone; every ticket ships as a pull request that is merged
# when its tests pass. Nothing leaves the machine: the origin is a directory
# next to the run, pull requests and their check come from forge.py, tickets
# are files, and dispatch.py starts the sessions. This script is the heartbeat:
# it runs `/factory tick` until the epic is over or stops moving.
#
#   BENCH_MODEL          model of every session (default: the machine's own)
#   BENCH_ROLE_MODELS    JSON for config.models, e.g. '{"builder":"sonnet"}';
#                        the word `all` gives every role BENCH_MODEL
#   BENCH_TICK_MODEL     model of the tick sessions (default BENCH_MODEL)
#   BENCH_PARALLEL       tickets at once (default 2)
#   BENCH_PLAN_BUDGET    US dollars for the planning session (default 40)
#   BENCH_TICKET_BUDGET  US dollars per ticket session (default 60)
#   BENCH_TICK_BUDGET    US dollars per tick session (default 10)
#   BENCH_TOTAL_BUDGET   no new session once this much is spent (default 400)
#   BENCH_MAX_HOURS      stop after this many hours (default 12)
#   BENCH_LABEL          name of the run's directory under $BENCH_WORK (default epic)
#   BENCH_PRIORITIES     a priorities.md (rules from `/factory calibrate`) to use
#   BENCH_CHECK          the check of a pull request (default "make test")
#   BENCH_BRIEF=1        hand the ticket's text to /factory as a sentence instead of
#                        filing it, to see whether the factory reads it as an epic
#   BENCH_RESULTS        where the results directory is made (default benchmark/results)
#   BENCH_TICK_PAUSE     seconds between two ticks (default 60)
#   BENCH_RESUMES        how often one ticket is taken up again when it waits for a
#                        person or lost its session (default 3)
#   BENCH_STALL          ticks in a row that change nothing, with no session at
#                        work, before the run is called stalled (default 6)
#   BENCH_RESUME=1       go on with the run that is in $BENCH_WORK/<label>
set -uo pipefail
[ $# -ge 2 ] || { sed -n '2,37p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
ref="$1"; dir="$(cd "$2" && pwd -P)" || exit 2
[ -f "$dir/ticket.md" ] && [ -f "$dir/seed.sh" ] || { echo "epic.sh: $dir needs a ticket.md and a seed.sh" >&2; exit 2; }
name="${3:-$(basename "$dir")}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"; REPO="$(dirname "$HERE")"
label="${BENCH_LABEL:-epic}"
WORK="${BENCH_WORK:-${TMPDIR:-/tmp}/factory-bench}"; export BENCH_WORK="$WORK"; W="$WORK/$label"
model="${BENCH_MODEL:-}"
out="${BENCH_RESULTS:-$HERE/results}/$(date -u +%Y-%m-%d)-$name${model:+-$model}"
# A run that is taken up again writes over its own results; nothing else is ever overwritten.
[ -e "$out" ] && [ "${BENCH_RESUME:-}" != 1 ] && { echo "epic.sh: $out exists" >&2; exit 2; }
missing=""; for c in git python3 make rg; do command -v "$c" >/dev/null || missing="$missing $c"; done
[ -z "$missing" ] || { echo "epic.sh: this machine needs:$missing" >&2; exit 2; }
command -v "${BENCH_CLAUDE:-claude}" >/dev/null || { echo "epic.sh: no ${BENCH_CLAUDE:-claude} on PATH" >&2; exit 2; }
say() { echo "$(date -u +%H:%M:%S) $*"; }
state() { python3 -I "$HERE/collect_epic.py" state "$W" | tr ' ' '\n' | sed -n "s/^$1=//p"; }
# Why a session could not start at all (no login, no such model); empty when it did some work.
why() { python3 -I "$HERE/collect_epic.py" why "$W/sessions/$1.json"; }
again="BENCH_LABEL=$label BENCH_RESUME=1 $0 $1 $2${3:+ $3}"

if [ "${BENCH_RESUME:-}" = 1 ]; then
  [ -f "$W/bench.json" ] || { echo "epic.sh: nothing to go on with in $W" >&2; exit 2; }
  begun="$(sed -n 's/.*start=\([0-9]*\).*/\1/p' "$W/epic.time" 2>/dev/null)"; begun="${begun:-$(date +%s)}"
  ticks="$(find "$W/sessions" -name 'tick-*.json' | wc -l | tr -d ' ')"
  # Budgets given now replace the ones the run started with.
  W="$W" python3 -I - <<'PY' || exit 1
import json, os
path, env = os.path.join(os.environ["W"], "bench.json"), os.environ
bench = json.load(open(path, encoding="utf-8"))
for key, name in (("ticket_budget", "BENCH_TICKET_BUDGET"), ("total_budget", "BENCH_TOTAL_BUDGET")):
    if env.get(name):
        bench[key] = float(env[name])
open(path + ".tmp", "w", encoding="utf-8").write(json.dumps(bench, indent=1) + "\n")
os.replace(path + ".tmp", path)
PY
else
  BENCH_SEED="$dir/seed.sh" "$HERE/setup.sh" "$label" "$ref" || exit 1
  sha="$(git -C "$W/factory" rev-parse --short HEAD)"
  # The origin: a bare repository in a directory, named so that it reads as bench/<name>.
  origin="$W/remote/bench/$name.git"; mkdir -p "$(dirname "$origin")"
  git -C "$W/toy" config user.name "factory bench"; git -C "$W/toy" config user.email "bench@example.invalid"
  git clone -q --bare "$W/toy" "$origin" 2>/dev/null || exit 1
  git -C "$W/toy" remote add origin "$origin" && git -C "$W/toy" fetch -q origin \
    && git -C "$W/toy" branch -q -u origin/main main && git -C "$W/toy" remote set-head origin main >/dev/null || exit 1
  python3 -I "$HERE/forge.py" --repo "$W/toy" init --check "${BENCH_CHECK:-make test}" >/dev/null || exit 1
  # The factory's own state: a profile that names only what is on this machine, and no gate a person would have to open.
  W="$W" HERE="$HERE" sha="$sha" name="$name" model="$model" ticket="$dir/ticket.md" python3 -I - <<'PY' || exit 1
import datetime, json, os
w, here, env = os.environ["W"], os.environ["HERE"], os.environ
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
fill = {"@NOW@": now, "@FORGE@": os.path.join(here, "forge.py"), "@DISPATCH@": os.path.join(here, "dispatch.py"), "@WORK@": w,
        "@FLAKES@": os.path.join(w, "factory", "skills", "build-nurse", "references", "flake-patterns.md")}
def filled(name):
    text = open(os.path.join(here, "epic", name), encoding="utf-8").read()
    for k, v in fill.items():
        text = text.replace(k, v)
    return text
roles = env.get("BENCH_ROLE_MODELS", "")
if roles == "all":
    if not env["model"]:
        raise SystemExit("epic.sh: BENCH_ROLE_MODELS=all needs BENCH_MODEL")
    names = ("builder qa security mutation-auditor decomposer researcher measurer retrospector cartographer child-enricher ux "
             "sanity-reviewer build-nurse review-nurse deploy-sentinel factory chat-intake tick discovery")
    roles = {r: env["model"] for r in names.split()}
else:
    roles = json.loads(roles) if roles else {}
config = json.loads(filled("config.json"))
config["parallel"] = int(env.get("BENCH_PARALLEL", 2))
if roles:
    config["models"] = roles
    config["light"] = {"security_model": roles.get("security", "sonnet")}
open(os.path.join(w, "home", "config.json"), "w", encoding="utf-8").write(json.dumps(config, indent=1) + "\n")
open(os.path.join(w, "home", "profile.md"), "w", encoding="utf-8").write(filled("profile.md"))
bench = {"ticket": env["name"], "ref": env["sha"], "model": env["model"] or None, "role_models": roles,
         "parallel": config["parallel"], "ticket_budget": float(env.get("BENCH_TICKET_BUDGET", 60)),
         "total_budget": float(env.get("BENCH_TOTAL_BUDGET", 400))}
open(os.path.join(w, "bench.json"), "w", encoding="utf-8").write(json.dumps(bench, indent=1) + "\n")
if env.get("BENCH_BRIEF") != "1":
    # The epic, filed the way the file tracker keeps a ticket: a container with no children yet.
    text = open(env["ticket"], encoding="utf-8").read().strip()
    summary = text.split("\n", 1)[0].split(": ", 1)[0].rstrip(".:")[:78]
    tickets = os.path.join(w, "home", "tickets")
    os.makedirs(tickets)
    head = ["key: LOCAL-1", "summary: " + json.dumps(summary), "status: open", "type: container", "issue_type: container",
            "labels: []", "parent: null", "links: []", "assignee: null", "created: " + now, "updated: " + now,
            "url: " + os.path.join(tickets, "LOCAL-1.md")]
    open(os.path.join(tickets, "LOCAL-1.md"), "w", encoding="utf-8").write("---\n" + "\n".join(head) + "\n---\n\n" + text + "\n")
    open(os.path.join(tickets, ".next"), "w", encoding="utf-8").write("2\n")
PY
  [ -n "${BENCH_PRIORITIES:-}" ] && cp "$BENCH_PRIORITIES" "$W/home/priorities.md"
  begun="$(date +%s)"; ticks=0
  echo "start=$begun" > "$W/epic.time"
fi
# Planning: the first session, and again when a run is taken up that never got as far as a shift.
if ! ls "$W"/home/_factory/shift*.json >/dev/null 2>&1; then
  plan=plan; n=1; while [ -e "$W/sessions/$plan.json" ]; do n=$((n + 1)); plan="plan-$n"; done
  say "planning the epic (model: ${model:-default}); the run is in $W"
  if [ -f "$W/home/tickets/LOCAL-1.md" ]; then ask="/factory LOCAL-1"; else ask="/factory \"$(cat "$dir/ticket.md")\""; fi
  "$HERE/run.sh" "$label" "${BENCH_PLAN_BUDGET:-40}" "$ask" "sessions/$plan" >/dev/null
  reason="$(why "$plan")"
  if [ -n "$reason" ]; then
    echo "epic.sh: the planning session could not start: $reason" >&2
    echo "epic.sh: nothing was done and no results were written. Put that right, then: $again" >&2
    exit 1
  fi
  say "planned: $(python3 -I "$HERE/collect_epic.py" state "$W"), spent \$$(python3 -I "$HERE/dispatch.py" --work "$W" spent)"
fi

spent() { python3 -I "$HERE/dispatch.py" --work "$W" spent; }
# The stand-in for a person. A run that waits for one (its time or round limit was reached, a question is open)
# is told to go on, which takes the answer the run itself recommends; a run whose session ended in the middle
# gets a new session. Each time is written down, and a ticket gets at most BENCH_RESUMES of them.
take_up() {
  python3 -I "$HERE/collect_epic.py" orphans "$W" --max "$(( ${BENCH_RESUMES:-3} + 1 ))" | while read -r key stage n; do
    [ -n "$key" ] || continue
    if [ "$stage" = escalated ]; then ask="/factory $key go"; else ask="/factory $key"; fi
    if python3 -I "$HERE/dispatch.py" --work "$W" spawn "$key" "$ask" >/dev/null; then
      echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $key $stage" >> "$W/taken-up.log"
      say "took up $key again at stage $stage"
    fi
  done
}
take_up
limit=$(( ${BENCH_MAX_HOURS:-12} * 3600 )); total="${BENCH_TOTAL_BUDGET:-400}"
same=0; settled=0; last=""; end=""
while [ -z "$end" ]; do
  if [ "$(state finished)" = 1 ]; then end=over; break; fi
  if [ $(( $(date +%s) - begun )) -ge "$limit" ]; then end=time; break; fi
  if [ "$settled" = 1 ] && [ "$(state running)" -gt 0 ] && [ "$(state heartbeat)" = 0 ]; then
    # The last tick changed nothing and only sessions are at work: wait until one of them ends.
    python3 -I "$HERE/dispatch.py" --work "$W" wait --timeout 1800 >/dev/null
    settled=0; continue
  fi
  if [ "$(state running)" = 0 ] && awk "BEGIN {exit !($(spent) >= $total)}"; then end=money; break; fi
  ticks=$((ticks + 1))
  BENCH_MODEL="${BENCH_TICK_MODEL:-$model}" "$HERE/run.sh" "$label" "${BENCH_TICK_BUDGET:-10}" "/factory tick" "sessions/tick-$ticks" >/dev/null
  reason="$(why "tick-$ticks")"
  if [ -n "$reason" ]; then end=failed; break; fi
  take_up
  now="$(state fingerprint)"
  if [ "$now" != "$last" ]; then settled=0; same=0; else settled=1; [ "$(state running)" = 0 ] && same=$((same + 1)); fi
  last="$now"
  say "tick $ticks: $(python3 -I "$HERE/collect_epic.py" state "$W"), spent \$$(spent)"
  if [ "$same" -ge "${BENCH_STALL:-6}" ]; then end=stalled; break; fi
  [ "$(state finished)" = 1 ] && continue
  # The heartbeat's passes are a minute apart (config.json), and a pass must come after the one before it.
  sleep "${BENCH_TICK_PAUSE:-60}"
done

[ "$end" = time ] && python3 -I "$HERE/dispatch.py" --work "$W" stop-all
echo "start=$begun end=$end seconds=$(( $(date +%s) - begun )) ticks=$ticks" > "$W/epic.time"
python3 -I "$HERE/collect_epic.py" "$W" --out "$out" --ref "$(sed -n 's/.*"ref": "\([^"]*\)".*/\1/p' "$W/bench.json")" --ticket "$name"
say "ended: $end. Results in $out"
say "The app: git clone $W/remote/bench/$name.git"
say "The run stays in $W; when done with it: git -C $REPO worktree remove --force $W/factory"
if [ "$end" = failed ]; then
  echo "epic.sh: a heartbeat session could not start: $reason" >&2
  echo "epic.sh: the run is kept as it is. Put that right, then go on with: $again" >&2
  exit 1
fi
