#!/usr/bin/env bash
# seed.sh <dir>: the starting repository for the epic-smoke ticket, a toy that
# only shows that an epic runs from start to finish on this machine.
set -euo pipefail
dir="$1"; mkdir -p "$dir"; cd "$dir"
cat > Makefile <<'EOF'
.PHONY: test

test:
	python3 -B -m unittest discover -s tests -v
EOF
mkdir tests
cat > tests/test_start.py <<'EOF'
import unittest


class StartTest(unittest.TestCase):
    def test_the_tests_run(self):
        self.assertTrue(True)


if __name__ == "__main__":
    unittest.main()
EOF
cat > README.md <<'EOF'
# tally

Named counters in a file, from the command line. Nothing is implemented yet.

    make test   # run all the tests
EOF
printf 'tally.json\n__pycache__/\n.DS_Store\n' > .gitignore
git init -q
git symbolic-ref HEAD refs/heads/main
git add -A
git -c user.name="toy" -c user.email="toy@example.invalid" commit -q -m "Empty tally repository"
echo "created: $dir"
