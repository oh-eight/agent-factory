#!/usr/bin/env bash
# compare.sh <before ref> <after ref> [ticket] [name]: run the same ticket on
# two versions of the factory side by side, then save the results to
# benchmark/results/<date>-<name>/ and remove the worktrees.
#
# [ticket] is the text itself, or a directory (benchmark/tickets/toy-db) with a
# ticket.md and a seed.sh that builds the starting repository; its name is then
# the default [name].
#
# Each side first runs a config bootstrap (offline true, not counted), then the
# ticket. Budgets: BENCH_BOOT_BUDGET (default 15) and BENCH_RUN_BUDGET
# (default 100) US dollars per session.
set -uo pipefail
before="$1"; after="$2"
ticket="${3:-add a sum command that adds its integer arguments}"
name="${4:-sum-command}"
if [ -f "$ticket/ticket.md" ]; then
  dir="$(cd "$ticket" && pwd -P)"
  name="${4:-$(basename "$dir")}"; ticket="$(cat "$dir/ticket.md")"
  export BENCH_SEED="$dir/seed.sh"
fi
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"; REPO="$(dirname "$HERE")"
WORK="${BENCH_WORK:-${TMPDIR:-/tmp}/factory-bench}"; export BENCH_WORK="$WORK"
out="$HERE/results/$(date -u +%Y-%m-%d)-$name"
[ -e "$out" ] && { echo "compare.sh: $out exists" >&2; exit 2; }

"$HERE/setup.sh" before "$before" || exit 1
"$HERE/setup.sh" after "$after" || exit 1
side() {
  # The front door was /intake-oss before 0.3; use whichever this version has.
  local door=/factory
  [ -d "$WORK/$1/factory/skills/intake-oss" ] && door=/intake-oss
  "$HERE/run.sh" "$1" "${BENCH_BOOT_BUDGET:-15}" "$door config offline true" bootstrap \
    && "$HERE/run.sh" "$1" "${BENCH_RUN_BUDGET:-100}" "$door \"$ticket\"" run
}
side before & side after & wait

python3 -I "$HERE/collect.py" "$WORK" --out "$out" \
  --ref "before=$(git -C "$REPO" rev-parse --short "$before^{commit}")" \
  --ref "after=$(git -C "$REPO" rev-parse --short "$after^{commit}")" \
  --ticket "$ticket"
for l in before after; do git -C "$REPO" worktree remove --force "$WORK/$l/factory"; done
echo "results in $out; run dirs kept in $WORK"
