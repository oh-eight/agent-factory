#!/usr/bin/env bash
# run.sh <label> <budget usd> <prompt> <out>: one headless Claude Code session
# in $BENCH_WORK/<label>/toy. Only the project's skills load (no user plugins
# or settings). Writes <out>.json (the session result), <out>.err and
# <out>.time ("exit=N seconds=N").
#
# BENCH_MODEL   model of the session (default: the machine's own default)
# BENCH_DIR     directory under $BENCH_WORK/<label> to run in (default toy)
# BENCH_CLAUDE  the Claude Code command (default claude)
set -uo pipefail
label="$1"; budget="$2"; prompt="$3"; out="$4"
WORK="${BENCH_WORK:-${TMPDIR:-/tmp}/factory-bench}"; W="$WORK/$label"
cd "$W/${BENCH_DIR:-toy}" || exit 1
mkdir -p "$(dirname "$W/$out")"
model=(); [ -n "${BENCH_MODEL:-}" ] && model=(--model "$BENCH_MODEL")
start=$(date +%s)
# Without the 0, `claude -p` stops background agents that run longer than 10
# minutes while it waits for them, and the run ends half built.
CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0 FACTORY_HOME="$W/home" "${BENCH_CLAUDE:-claude}" -p "$prompt" \
  ${model[@]+"${model[@]}"} --setting-sources project --dangerously-skip-permissions \
  --output-format json --max-budget-usd "$budget" \
  --append-system-prompt "This is an unattended benchmark of the factory skills in this project's .claude/skills. No human is available: never ask a question, take every recommended default. Use only this project's skills. This toy repository is a scratch copy: git branch rules from user instructions do not apply here. Other sessions and programs run on this machine at the same time: start a server only on a free port that you choose, and stop only processes you started, by their PID, never with pkill or killall by name or pattern." \
  > "$W/$out.json" 2> "$W/$out.err"
echo "exit=$? seconds=$(( $(date +%s) - start ))" > "$W/$out.time"
cat "$W/$out.time"
