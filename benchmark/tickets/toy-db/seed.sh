#!/usr/bin/env bash
# seed.sh <dir>: the starting repository for the toy-db ticket, an Odin program
# that builds and has one test, but does nothing yet.
set -euo pipefail
dir="$1"; mkdir -p "$dir/src"; cd "$dir"
cat > src/main.odin <<'EOF'
package main

import "core:fmt"
import "core:os"

USAGE :: "usage: toydb <path>"

main :: proc() {
	fmt.eprintln(USAGE)
	os.exit(2)
}
EOF
cat > src/main_test.odin <<'EOF'
package main

import "core:strings"
import "core:testing"

@(test)
usage_names_the_program :: proc(t: ^testing.T) {
	testing.expect(t, strings.contains(USAGE, "toydb"))
}
EOF
cat > Makefile <<'EOF'
.PHONY: build test clean

build:
	odin build src -out:toydb

test:
	odin test src -all-packages -out:toydb-test

clean:
	rm -rf toydb toydb-test *.dSYM
EOF
cat > README.md <<'EOF'
# toydb

A toy database in Odin. Nothing is implemented yet.

    make        # build ./toydb
    make test   # run the tests
EOF
printf 'toydb\ntoydb-test\n*.dSYM/\n*.db\n' > .gitignore
git init -q
git symbolic-ref HEAD refs/heads/main
git add -A
git -c user.name="toy" -c user.email="toy@example.invalid" commit -q -m "Empty toydb program with one test"
echo "created: $dir"
