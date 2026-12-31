#!/usr/bin/env bash
# Static lints for this repo. Prints one line per failure, exits 1 on any.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$ROOT" || exit 1

fail=0
bad() { echo "FAIL: $*"; fail=1; }

# Report every line of a grep result as its own failure.
report_lines() {
  local label="$1" out="$2" line
  [ -n "$out" ] || return 0
  while IFS= read -r line; do
    [ -n "$line" ] && bad "$label: $line"
  done <<< "$out"
}

# 1. Every skill directory has a SKILL.md whose name matches the directory,
#    under 500 lines.
for d in skills/*/; do
  dir="${d%/}"
  base="$(basename "$dir")"
  if [ ! -f "$dir/SKILL.md" ]; then
    bad "$dir: no SKILL.md"
    continue
  fi
  name="$(sed -n 's/^name: *//p' "$dir/SKILL.md" | head -1)"
  [ "$name" = "$base" ] || bad "$dir/SKILL.md: frontmatter name '$name' does not match directory '$base'"
  lines="$(wc -l < "$dir/SKILL.md")"
  [ "$lines" -lt 500 ] || bad "$dir/SKILL.md: $lines lines (limit 500)"
done

# 2. No hardcoded home directories. The pattern is split so this file does
#    not match itself.
home_pat='/home/co''der|/Use''rs/'
report_lines "hardcoded home path" "$(grep -rnE "$home_pat" skills/ install.sh README.md tests/ benchmark/ 2>/dev/null)"

# 3. No secrets. Token-shaped strings and key=value assignments only, so
#    prose about "design tokens" or "auth" does not trip it.
secret_pat='xox[bp]-[A-Za-z0-9-]{10,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{15,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|(token|password|secret|api[_-]?key)["'"'"']?[[:space:]]*[:=][[:space:]]*["'"'"']?[A-Za-z0-9/+_-]{12,}'
report_lines "possible secret" "$(grep -rnEi "$secret_pat" skills/ install.sh README.md 2>/dev/null)"

# 4. The engine is vendor-free. Only the discovery and classifier references
#    of the factory front door may name tool families, because they have to look for them.
vendor_pat='jira|buildkite|slack|confluence|linear|grafana|datadog|sentry|pagerduty|sourcegraph'
vendor_hits="$(grep -rniE "$vendor_pat" skills/ 2>/dev/null \
  | grep -vE '^skills/factory/references/(discovery|classifier)\.md:')"
report_lines "vendor word in engine" "$vendor_hits"

# 5. Every subagent role file carries the header rule sentence.
rule='If any input is missing, stop and say which'
for f in skills/*/agents/*.md; do
  [ -f "$f" ] || continue
  if ! tr -s '[:space:]' ' ' < "$f" | grep -qF "$rule"; then
    bad "$f: missing the header rule sentence \"$rule\""
  fi
done

for d in skills/*/agents; do
  [ -d "$d" ] || continue
  grep -rqF 'directives.py' "${d%/agents}/SKILL.md" "${d%/agents}/references" 2>/dev/null \
    || bad "${d%/agents}: spawns roles but never says to give them their directives (directives.py show)"
done

# 6. Shell scripts parse. A skill script path that is not a readable regular
#    file (a dangling symlink, a directory) fails too: the skill could not
#    run it. A pattern that matches nothing is skipped.
for s in install.sh tests/*.sh skills/*/scripts/*.sh benchmark/*.sh; do
  [ -e "$s" ] || [ -L "$s" ] || continue
  if [ ! -f "$s" ] || [ ! -r "$s" ]; then
    bad "$s: not a readable regular file"
    continue
  fi
  bash -n "$s" 2>/dev/null || bad "$s: does not parse"
done

# 7. Every skill shell script passes its fixture cases. Relay each FAIL
#    line of tests/scripts.sh; its "scripts ok" is not printed.
if ! scripts_out="$(bash tests/scripts.sh)"; then
  scripts_fails="$(printf '%s
' "$scripts_out" | sed -n 's/^FAIL: //p')"
  if [ -n "$scripts_fails" ]; then
    report_lines "tests/scripts.sh" "$scripts_fails"
  else
    bad "tests/scripts.sh: failed without a FAIL line"
  fi
fi

# 8. Engine Python scripts compile and their tests pass.
for s in skills/*/scripts/*.py tests/*.py benchmark/*.py; do
  [ -f "$s" ] || continue
  python3 -B -c 'import sys; compile(open(sys.argv[1], encoding="utf-8").read(), sys.argv[1], "exec")' "$s" 2>/dev/null \
    || bad "$s: does not compile"
done
if [ -f tests/test_scripts.py ]; then
  test_out="$(python3 -B tests/run.py 2>&1)" || bad "tests/test_scripts.py: $(printf '%s
' "$test_out" | tail -1)"
fi

# 9. SKILL.md text has no argument placeholders. The skill loader replaces
#    $0, $1, ... with the invocation's arguments and $ARGUMENTS with all of
#    them, so an awk field like $0 arrives as the ticket key. Reference and
#    agent files are read from disk, but their text gets copied into skills
#    and prompts, so dollar-digits are kept out of them too.
report_lines "argument placeholder in SKILL.md (write awk fields as \$(N))" \
  "$(grep -nE '\$[0-9]|\$ARGUMENTS' skills/*/SKILL.md 2>/dev/null)"
report_lines "dollar-digit in skill markdown (write awk fields as \$(N))" \
  "$(grep -nE '\$[0-9]' skills/*/references/*.md skills/*/agents/*.md 2>/dev/null)"

# 10. Runs share one machine: skill text names no fixed scratch file in /tmp,
#     and each place that builds a role's prompt puts its directives in it.
report_lines "fixed file in /tmp (use the run directory or mktemp -d)" \
  "$(grep -rnE '(^|[^A-Za-z0-9_$}/])/tmp/[A-Za-z0-9_.-]+' skills/ --include='*.md' 2>/dev/null)"
for f in skills/pipeline/references/harness.md skills/spec-task/SKILL.md skills/adversarial-review/SKILL.md \
  skills/prepare/SKILL.md skills/pr-sanity-check/SKILL.md; do
  grep -q 'directives\.py.* show' "$f" || bad "$f: spawns a role without directives.py show"
done

if [ "$fail" -eq 0 ]; then
  echo "lint ok"
  exit 0
fi
exit 1
