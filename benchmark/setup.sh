#!/usr/bin/env bash
# setup.sh <label> <ref>: a worktree of this repo at <ref>, a fresh toy repo
# with that version's skills linked in as project skills, and an empty
# FACTORY_HOME, all under $BENCH_WORK/<label>. BENCH_SEED names another script
# to build the starting repository (called with its directory).
set -euo pipefail
label="$1"; ref="$2"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
WORK="${BENCH_WORK:-${TMPDIR:-/tmp}/factory-bench}"; W="$WORK/$label"
[ -d "$W/factory" ] && git -C "$REPO" worktree remove --force "$W/factory"
rm -rf "$W"; git -C "$REPO" worktree prune
mkdir -p "$W/home"
git -C "$REPO" worktree add -q --detach "$W/factory" "$ref"
bash "${BENCH_SEED:-$W/factory/tests/toy-repo.sh}" "$W/toy" >/dev/null
mkdir -p "$W/toy/.claude/skills"
for d in "$W"/factory/skills/*/; do ln -s "${d%/}" "$W/toy/.claude/skills/$(basename "$d")"; done
echo ".claude/" >> "$W/toy/.git/info/exclude"
echo "$label $(git -C "$W/factory" rev-parse --short HEAD) in $W"
