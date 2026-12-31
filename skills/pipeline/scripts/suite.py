#!/usr/bin/env python3
"""Run the repository's full test suite once per commit and keep the result for every role to reuse.

    suite.py run  --run <run dir> --repo <checkout> [--cmd "<suite command>"] [--force]
    suite.py run  --run <run dir> --repo <checkout> --none "<why there is no suite>"
    suite.py show --run <run dir> --repo <checkout>

`run` prints the recorded result when this commit already has one for the same
command, and runs the suite otherwise. --cmd is needed once; later runs reuse
it. A checkout with uncommitted changes is refused: its result would belong to
no commit. `show` never runs anything. --force runs again, for a result that is
in doubt. Results are in <run dir>/build/suite.json, by commit.

Prints one line: `suite pass|fail|none at <sha> (<seconds>s, ran|reused): <cmd>`.
Exit 0 on pass or none, 1 on fail (with the tail on stderr), 2 when it cannot
run, 3 when `show` finds no result for this commit.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import baseline as baselinelib  # noqa: E402
import spec as speclib  # noqa: E402


def path_of(run_dir):
    return os.path.join(run_dir, "build", "suite.json")


def load(run_dir):
    try:
        got = speclib.load_json(path_of(run_dir), {})
    except ValueError:
        got = {}
    got = got if isinstance(got, dict) else {}
    got.setdefault("cmd", None)
    got.setdefault("results", {})
    got.setdefault("runs", 0)
    return got


def result(run_dir, sha):
    """The recorded result of a commit, or None."""
    return load(run_dir)["results"].get(sha)


def line(sha, res, how):
    if res.get("none"):
        return "suite none at %s: %s" % (sha[:12], res["none"])
    return "suite %s at %s (%gs, %s): %s" % ("pass" if res["exit"] == 0 else "fail", sha[:12], res["seconds"], how, res["cmd"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd_name", required=True)
    for name in ("run", "show"):
        p = sub.add_parser(name)
        p.add_argument("--run", required=True, help="state directory of the ticket")
        p.add_argument("--repo", required=True, help="checkout whose HEAD is tested")
        if name == "run":
            p.add_argument("--cmd", help="the suite command, run from the repository root")
            p.add_argument("--none", help="record that this repository has no suite, and why")
            p.add_argument("--timeout", type=int, default=1800, help="seconds")
            p.add_argument("--force", action="store_true", help="run again although this commit has a result")
    a = ap.parse_args(argv)
    r = subprocess.run(["git", "-C", a.repo, "rev-parse", "HEAD"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       universal_newlines=True)
    sha = r.stdout.strip()
    if r.returncode != 0 or not sha:
        print("suite.py: no commit in %s" % a.repo, file=sys.stderr)
        return 2
    doc = load(a.run)
    res, how = doc["results"].get(sha), "reused"
    if a.cmd_name == "show":
        if res is None:
            print("suite: no result at %s" % sha[:12])
            return 3
    elif a.none:
        res = {"none": a.none, "exit": 0}
    else:
        cmd = a.cmd or doc["cmd"]
        if not cmd:
            print("suite.py: --cmd is needed the first time", file=sys.stderr)
            return 2
        if a.force or res is None or res.get("none") or res["cmd"] != cmd:
            if baselinelib.git(a.repo, "status", "--porcelain").strip():
                print("suite.py: uncommitted changes in %s; commit first" % a.repo, file=sys.stderr)
                return 2
            got = baselinelib.run_check(cmd, a.repo, a.timeout)
            how = "ran"
            res = {"cmd": cmd, "exit": got["exit"] or (1 if got.get("vacuous") else 0), "seconds": got["seconds"],
                   "at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "tail": got["tail"]}
            doc.update(cmd=cmd, runs=doc["runs"] + 1)
    if a.cmd_name == "run" and res is not doc["results"].get(sha):
        doc["results"][sha] = res
        speclib.write_whole(path_of(a.run), json.dumps(doc, indent=1) + "\n")
    print(line(sha, res, how))
    if res["exit"] != 0:
        print(res["tail"], file=sys.stderr)
    return 1 if res["exit"] != 0 else 0


if __name__ == "__main__":
    sys.exit(main())
