#!/usr/bin/env python3
"""Run every live claim's `check:` command at the current head and record the results.

Exit 0 when every check passed and the tree is as it was. Otherwise the sum
of 1 (a check failed, timed out or ran no test) and 2 (a check left files in
the repository, listed under "dirty"). Never cleans the tree.

A check that exits 0 while its output says no test ran (every test skipped,
a filter that matched nothing) is failed, with "vacuous" naming the line:
it would pass at any commit. A check that timed out is also listed under
"timeout": the command, not the code, may be what is wrong.

With --setup the setup command of `## How to run` runs first. When it fails
no check is run and the exit code is 4, plus 2 when it left files behind.

When --out already holds a finished run of the same checks at this head, it is
kept and only its summary is printed; --force runs them again.

With --red-at <base commit> the checks run in a scratch worktree at that
commit instead, to learn which of them fail without the change. Only checks
that are new or reworded since the last such run are run. --out then holds
{"base": sha, "claims": {id: {"check", "exit", "red", "tail"}}}. Exit 0 when
recorded, 3 when the worktree could not be made, 4 when setup failed there
(nothing new is recorded). The worktree is removed afterwards.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import spec as speclib  # noqa: E402


def git(repo, *args):
    r = subprocess.run(("git", "-C", repo) + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       universal_newlines=True)
    return r.stdout if r.returncode == 0 else ""


command_of = speclib.check_command


def setup_command(text):
    """The first backticked command of the `- setup:` bullet under `## How to run`, or None."""
    bullet = None
    for line in speclib.sections(text).get("How to run", []):
        if line.startswith("- "):
            if bullet is not None:
                break
            if line.startswith("- setup:"):
                bullet = line[len("- setup:"):]
        elif bullet is not None:
            if line.startswith("```"):
                break
            bullet += " " + line.strip()
    m = re.search(r"`([^`]+)`", bullet or "")
    return m.group(1).strip() if m and not bullet.strip().lower().startswith("none") else None


# Summary lines a test runner prints when it ran nothing, while still exiting 0.
NO_TEST = [
    re.compile(r"^\s*Tests:?\s+(?!.*\b(?:passed|failed)\b).*\b(?:skipped|todo)\b"),  # vitest, jest
    re.compile(r"\bno tests ran\b|\bcollected 0 items\b"),                         # pytest
    re.compile(r"\bno tests to run\b"),                                             # go test -run
    re.compile(r"^Ran 0 tests\b"),                                                    # unittest
    re.compile(r"^\s*0 passing\b"),                                                  # mocha
    re.compile(r"\bTests run: 0, Failures: 0\b"),                                    # junit
    re.compile(r"\bNo tests? (?:files? )?found\b", re.I),
]
RUNNING = re.compile(r"^running (\d+) tests?$")  # cargo prints one per test binary


def vacuous(text):
    """The line that says no test ran, or None."""
    lines = [l.strip() for l in text.split("\n")]
    counts = [int(m.group(1)) for m in (RUNNING.match(l) for l in lines) if m]
    if counts and not any(counts):
        return next(l for l in lines if RUNNING.match(l))
    if re.search(r"\b[1-9]\d* (?:passed|passing)\b|^--- PASS|^ok\s+\S+\s+[\d.]+s(?!\s*\[no tests to run\])",
                 text, re.M):
        return None  # something ran somewhere in the output
    return next((l for l in lines for p in NO_TEST if p.search(l)), None)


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
    text = out.decode("utf-8", "replace").strip()
    tail = text.split("\n")[-15:]
    res = {"check": cmd, "exit": code, "seconds": round(time.time() - start, 1), "tail": "\n".join(tail)[-2000:]}
    empty = vacuous(text) if code == 0 else None
    if empty:
        res["vacuous"] = empty
    return res


def squash(s):
    return re.sub(r"\s+", " ", s).strip()


def red_run(a, repo, text):
    """Run new or reworded checks at the base commit; a check that fails there is able to fail."""
    base = git(repo, "rev-parse", "--verify", "--quiet", a.red_at + "^{commit}").strip()
    if not base:
        print("no such commit: " + a.red_at, file=sys.stderr)
        return 3
    old = {}
    if os.path.exists(a.out):
        with open(a.out, encoding="utf-8") as fh:
            old = json.load(fh)
    known = old.get("claims", {}) if old.get("base") == base else {}
    out = {"base": base, "claims": {}}
    todo = []
    for c in speclib.parse_claims(text):
        cmd = command_of(c["fields"].get("check", "")) if c["live"] else None
        if cmd is None:
            continue
        got = known.get(c["id"])
        if got and squash(got.get("check", "")) == squash(cmd):
            out["claims"][c["id"]] = got
        else:
            todo.append((c, cmd))

    def done(code, **more):
        speclib.write_whole(a.out, json.dumps(out, indent=1) + "\n")
        # "Still works" and "is refused" are often true before the change as well; for the rest it is a weak check.
        green = [c["id"] for c in speclib.parse_claims(text)
                 if c["live"] and c["fields"].get("type", "").strip() not in ("compat", "negative")
                 and out["claims"].get(c["id"], {}).get("red") is False]
        print(json.dumps(dict({"base": base, "ran": [c["id"] for c, _cmd in todo] if code == 0 else [],
                               "green": green, "out": a.out}, **more)))
        return code

    if not todo:
        return done(0)
    if not a.scratch:
        print("--red-at needs --scratch", file=sys.stderr)
        return 3
    scratch = os.path.abspath(a.scratch)
    os.makedirs(scratch, exist_ok=True)
    wt = tempfile.mkdtemp(prefix="red-wt-", dir=scratch)
    try:
        r = subprocess.run(["git", "-C", repo, "worktree", "add", "--detach", wt, base],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        if r.returncode != 0:
            print("cannot create a scratch worktree at %s: %s" % (wt, r.stderr.strip()[-300:]), file=sys.stderr)
            return 3
        cmd = setup_command(text) if a.setup else None
        if cmd:
            res = run_check(cmd, wt, a.setup_timeout)
            print("setup at base exit %d (%.1fs)" % (res["exit"], res["seconds"]), file=sys.stderr)
            if res["exit"] != 0:
                # Without a working setup every check fails, which would say nothing about the checks.
                return done(4, setup={"cmd": cmd, "exit": res["exit"], "tail": res["tail"]})
        for c, cmd in todo:
            res = run_check(cmd, wt, a.timeout)
            # A check that ran no test at the base commit is not red there; it is not yet a check.
            out["claims"][c["id"]] = {"check": cmd, "exit": res["exit"],
                                      "red": res["exit"] != 0 and not res.get("vacuous"),
                                      "tail": res["tail"][-400:]}
            if res.get("vacuous"):
                out["claims"][c["id"]]["vacuous"] = res["vacuous"]
            print("%s exit %d at base (%.1fs)" % (c["id"], res["exit"], res["seconds"]), file=sys.stderr)
        return done(0)
    finally:
        subprocess.run(["git", "-C", repo, "worktree", "remove", "--force", wt],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os.path.isdir(wt):
            shutil.rmtree(wt, ignore_errors=True)
        git(repo, "worktree", "prune")


def kept(path, head, text, setup):
    """An earlier run in `path` that still answers for this head and these checks, or None."""
    try:
        old = speclib.load_json(path, None)
        checks = {c["id"]: squash(command_of(c["fields"].get("check", "")) or "") for c in speclib.parse_claims(text)
                  if c["live"]}
        same = (head and old["head"] == head and not old["dirty"] and (old["setup"] or {}).get("exit", 0) == 0
                and (old["setup"] or {}).get("cmd") == setup
                and {i: squash(r["check"]) for i, r in old["results"].items()} == {i: c for i, c in checks.items() if c})
        return dict(old, reused=True) if same else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def summary(out, path):
    """Print the result and return the exit code."""
    if (out["setup"] or {}).get("exit", 0) != 0:
        print(json.dumps({"head": out["head"], "setup": out["setup"], "dirty": out["dirty"], "out": path}))
        return 4 + (2 if out["dirty"] else 0)
    line = {"head": out["head"], "passed": len(out["results"]) - len(out["failed"]),
            "failed": out["failed"], "vacuous": out["vacuous"], "timeout": out["timeout"],
            "none": out["none"], "dirty": out["dirty"], "out": path}
    if out.get("reused"):
        line["reused"] = True
    print(json.dumps(line))
    return (1 if out["failed"] else 0) + (2 if out["dirty"] else 0)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--repo", required=True, help="repository root; checks run from here")
    ap.add_argument("--out", required=True, help="JSON file to write")
    ap.add_argument("--only", help="comma-separated claim ids")
    ap.add_argument("--timeout", type=int, default=120, help="seconds per check")
    ap.add_argument("--setup", action="store_true", help="run the setup command of How to run before the checks")
    ap.add_argument("--setup-timeout", type=int, default=900, help="seconds for the setup command")
    ap.add_argument("--force", action="store_true", help="run the checks although --out has them at this head")
    ap.add_argument("--red-at", help="base commit: run the checks there, in a scratch worktree, to see which can fail")
    ap.add_argument("--scratch", help="directory for the scratch worktree of --red-at (outside the repository)")
    a = ap.parse_args(argv)

    repo = os.path.abspath(a.repo)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    only = {c.strip() for c in a.only.split(",")} if a.only else None
    text = speclib.read(a.spec)
    if a.red_at:
        return red_run(a, repo, text)
    out = {"head": git(repo, "rev-parse", "HEAD").strip(), "setup": None, "results": {}, "none": [], "failed": [],
           "vacuous": [], "timeout": [], "dirty": []}
    cmd = setup_command(text) if a.setup else None
    if only is None and not a.force:
        old = kept(a.out, out["head"], text, cmd)
        if old:
            return summary(old, a.out)
    before = set(git(repo, "status", "--porcelain").splitlines())
    if cmd:
        out["setup"] = run_check(cmd, repo, a.setup_timeout)
        out["setup"]["cmd"] = out["setup"].pop("check")
        print("setup exit %d (%.1fs)" % (out["setup"]["exit"], out["setup"]["seconds"]), file=sys.stderr)
        if out["setup"]["exit"] != 0:
            # What a setup that works leaves behind is the system; what a failed one leaves is debris.
            out["dirty"] = sorted(set(git(repo, "status", "--porcelain").splitlines()) - before)
            speclib.write_whole(a.out, json.dumps(out, indent=1) + "\n")
            return summary(out, a.out)
        before = set(git(repo, "status", "--porcelain").splitlines())
    for c in speclib.parse_claims(text):
        if not c["live"] or (only is not None and c["id"] not in only):
            continue
        cmd = command_of(c["fields"].get("check", ""))
        if cmd is None:
            out["none"].append(c["id"])
            continue
        res = run_check(cmd, repo, a.timeout)
        out["results"][c["id"]] = res
        if res["exit"] != 0 or res.get("vacuous"):
            out["failed"].append(c["id"])
        if res.get("vacuous"):
            out["vacuous"].append(c["id"])
        if res["exit"] == 124:
            out["timeout"].append(c["id"])
        print("%s exit %d (%.1fs)%s" % (c["id"], res["exit"], res["seconds"],
                                         " no test ran: " + res["vacuous"] if res.get("vacuous") else ""),
              file=sys.stderr)
    out["dirty"] = sorted(set(git(repo, "status", "--porcelain").splitlines()) - before)
    speclib.write_whole(a.out, json.dumps(out, indent=1) + "\n")
    return summary(out, a.out)


if __name__ == "__main__":
    sys.exit(main())
