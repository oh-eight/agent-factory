#!/usr/bin/env python3
"""Run tests/test_scripts.py in small parts, several at once.

    tests/run.py [processes, default: half of the machine's, at least 4]

A part is up to eight tests of one class. Prints the output of each part that
failed, then one line of totals. Exit 1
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


PART = 8


def run(names):
    r = subprocess.run([sys.executable, "-B", "-m", "unittest"] + names, cwd=HERE,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    found = re.search(r"^Ran (\d+) test", r.stdout, re.M)
    return r.returncode, int(found.group(1)) if found else 0, r.stdout


def main():
    classes = {}
    for group in unittest.defaultTestLoader.loadTestsFromName("test_scripts"):
        for t in group:
            classes.setdefault(type(t).__name__, []).append(t.id())
    parts = [ids[i:i + PART] for ids in classes.values() for i in range(0, len(ids), PART)]
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else max(4, (os.cpu_count() or 8) // 2)
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        done = list(pool.map(run, sorted(parts, key=len, reverse=True)))
    for code, _, out in done:
        if code:
            print(out)
    bad, ran, total = sum(1 for d in done if d[0]), sum(d[1] for d in done), sum(len(p) for p in parts)
    ok = not bad and ran == total
    print("%s: %d of %d tests ran, %d parts failed" % ("OK" if ok else "FAILED", ran, total, bad))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
