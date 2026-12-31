#!/usr/bin/env python3
"""Run tests/test_scripts.py with one process per test class, several at once.

    tests/run.py [processes, default 6]

Prints the output of each class that failed, then one line of totals. Exit 1
on any failure, or when fewer tests ran than the file has.
"""
import concurrent.futures
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.realpath(__file__))
sys.dont_write_bytecode = True
sys.path.insert(0, HERE)


def run(name):
    r = subprocess.run([sys.executable, "-B", "-m", "unittest", "test_scripts." + name], cwd=HERE,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    found = re.search(r"^Ran (\d+) test", r.stdout, re.M)
    return r.returncode, int(found.group(1)) if found else 0, r.stdout


def main():
    sizes = {}
    for group in unittest.defaultTestLoader.loadTestsFromName("test_scripts"):
        for t in group:
            sizes[type(t).__name__] = sizes.get(type(t).__name__, 0) + 1
    with concurrent.futures.ThreadPoolExecutor(int(sys.argv[1]) if len(sys.argv) > 1 else 6) as pool:
        done = list(pool.map(run, sorted(sizes, key=lambda n: -sizes[n])))
    for code, _, out in done:
        if code:
            print(out)
    bad, ran, total = sum(1 for d in done if d[0]), sum(d[1] for d in done), sum(sizes.values())
    ok = not bad and ran == total
    print("%s: %d of %d tests ran, %d classes failed" % ("OK" if ok else "FAILED", ran, total, bad))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
