#!/usr/bin/env python3
"""Run every live claim's `check:` command at the current head and record the results.

Exit 0 when every check passed and the tree is as it was. Otherwise the sum
of 1 (a check failed or timed out) and 2 (a check left files in the
repository, listed under "dirty"). Never cleans the tree.
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import spec as speclib  # noqa: E402


def git(repo, *args):
    r = subprocess.run(("git", "-C", repo) + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       universal_newlines=True)
    return r.stdout if r.returncode == 0 else ""


def command_of(check):
    """The shell command of a `check:` value, or None for `none (...)`."""
    c = check.strip()
    if not c or c.lower().startswith("none"):
        return None
    if len(c) > 1 and c.startswith("`") and c.endswith("`") and c.count("`") == 2:
        c = c[1:-1]
    return c


def run_check(cmd, repo, timeout):
    start = time.time()
    proc = subprocess.Popen(["bash", "-c", cmd], cwd=repo, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        out, _ = proc.communicate()
        code = 124
    tail = out.decode("utf-8", "replace").strip().split("\n")[-15:]
    return {"check": cmd, "exit": code, "seconds": round(time.time() - start, 1), "tail": "\n".join(tail)[-2000:]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--repo", required=True, help="repository root; checks run from here")
    ap.add_argument("--out", required=True, help="JSON file to write")
    ap.add_argument("--only", help="comma-separated claim ids")
    ap.add_argument("--timeout", type=int, default=120, help="seconds per check")
    a = ap.parse_args(argv)

    repo = os.path.abspath(a.repo)
    only = {c.strip() for c in a.only.split(",")} if a.only else None
    before = set(git(repo, "status", "--porcelain").splitlines())
    out = {"head": git(repo, "rev-parse", "HEAD").strip(), "results": {}, "none": [], "failed": [], "dirty": []}
    for c in speclib.parse_claims(speclib.read(a.spec)):
        if not c["live"] or (only is not None and c["id"] not in only):
            continue
        cmd = command_of(c["fields"].get("check", ""))
        if cmd is None:
            out["none"].append(c["id"])
            continue
        res = run_check(cmd, repo, a.timeout)
        out["results"][c["id"]] = res
        if res["exit"] != 0:
            out["failed"].append(c["id"])
        print("%s exit %d (%.1fs)" % (c["id"], res["exit"], res["seconds"]), file=sys.stderr)
    out["dirty"] = sorted(set(git(repo, "status", "--porcelain").splitlines()) - before)
    speclib.write_whole(a.out, json.dumps(out, indent=1) + "\n")
    print(json.dumps({"head": out["head"], "passed": len(out["results"]) - len(out["failed"]),
                      "failed": out["failed"], "none": out["none"], "dirty": out["dirty"], "out": a.out}))
    return (1 if out["failed"] else 0) + (2 if out["dirty"] else 0)


if __name__ == "__main__":
    sys.exit(main())
