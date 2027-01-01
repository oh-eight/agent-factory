#!/usr/bin/env bash
# seed.sh <dir>: the starting repository for the meal-planner ticket. It fixes
# only how the app is started and tested, so any technology can be graded.
set -euo pipefail
dir="$1"; mkdir -p "$dir"; cd "$dir"
cat > Makefile <<'EOF'
.PHONY: run test

run:
	@echo "nothing to run yet" >&2; exit 1

test:
	@echo "no tests yet" >&2; exit 1
EOF
cat > README.md <<'EOF'
# meals

A meal planner for one household. Nothing is implemented yet.

    make run    # install what is needed, build, and serve the app
    make test   # run all the tests

`make run` serves the app on http://localhost:$PORT (default 8000) and keeps
its data in the directory $DATA_DIR (default ./data).
EOF
printf 'data/\nnode_modules/\ndist/\n__pycache__/\n.venv/\n.DS_Store\n' > .gitignore
git init -q
git symbolic-ref HEAD refs/heads/main
git add -A
git -c user.name="toy" -c user.email="toy@example.invalid" commit -q -m "Empty meal planner repository"
echo "created: $dir"
