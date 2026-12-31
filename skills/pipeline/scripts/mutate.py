#!/usr/bin/env python3
"""Mechanical mutation run over the lines a change added.

Mutants are applied one at a time in scratch worktrees (never in the
checkout), the test command decides killed or survived, and the survivors
are written out for a reviewer to judge.

Exit 0: no survivors. 1: survivors. 2: nothing to mutate. 3: the scratch
copy could not be made, the unmutated tests fail there, a mutant could
not be run or applied, or the time limit (--max-minutes) or a signal
stopped the run, so the result is incomplete (use the hand path).

The JSON is rewritten after every mutant, so a run that is killed leaves
the mutants it finished. Run the same command again (same HEAD, --since
and --test-cmd) and the mutants already recorded are not run again.

Every scratch worktree is a full checkout. Without --jobs, a repository
with more than LARGE_REPO_FILES tracked files gets one worktree instead of
four, so a very large repository is checked out once.
"""
import argparse
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

SOURCE = re.compile(r"\.(java|kt|ts|tsx|js|jsx|mjs|cjs|py|go|rs|rb|cs|swift|scala|c|cc|cpp|h|hpp|php)$")
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|specs?|testdata|fixtures|e2e|mocks?)(/|$)"
                       r"|(^|/)test_[^/]*$|(_test|\.test|\.spec|_spec|Tests?|IT)\.[a-z]+$")
# Above this many tracked files, one scratch worktree unless --jobs says otherwise.
LARGE_REPO_FILES = 20000
DEFAULT_JOBS = 4
COMMENT = re.compile(r"^\s*(#|//|/\*|\*|\"\"\"|'''|<!--|--\s)")

# (name, pattern, replacement); the first match on the line is mutated.
OPERATORS = [
    ("eq-to-ne", r"===", "!=="),
    ("ne-to-eq", r"!==", "==="),
    ("eq-to-ne", r"(?<![=!<>])==(?!=)", "!="),
    ("ne-to-eq", r"!=(?!=)", "=="),
    ("le-to-lt", r" <= ", " < "),
    ("ge-to-gt", r" >= ", " > "),
    ("lt-to-le", r" < ", " <= "),
    ("gt-to-ge", r" > ", " >= "),
    ("and-to-or", r"&&", "||"),
    ("or-to-and", r"\|\|", "&&"),
    ("and-to-or", r"\band\b", "or"),
    ("or-to-and", r"\bor\b", "and"),
    ("true-to-false", r"\btrue\b", "false"),
    ("false-to-true", r"\bfalse\b", "true"),
    ("true-to-false", r"\bTrue\b", "False"),
    ("false-to-true", r"\bFalse\b", "True"),
    ("plus-to-minus", r" \+ ", " - "),
    ("minus-to-plus", r" - ", " + "),
    ("number-plus-one", r"(?<![\w.])\d+(?![\w.])", lambda m: str(int(m.group(0)) + 1)),
    ("drop-not", r"\bnot\s+", ""),
    ("drop-not", r"!(?=[\w(])", ""),
]


# Set by a signal: workers take no new mutant and the running test commands are killed.
STOP = threading.Event()
RUNNING = set()  # process groups of the test commands in flight


def stop(signum, _frame):
    STOP.set()
    for pid in list(RUNNING):
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass


def sh(args, cwd=None, timeout=None, shell=False):
    """Run a command in its own process group; (exit, seconds, tail of output)."""
    start = time.time()
    # A stale bytecode cache would hide a same-size edit made within the same second.
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.Popen(args if not shell else ["bash", "-c", args], cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, env=env)
    RUNNING.add(proc.pid)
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
    finally:
        RUNNING.discard(proc.pid)
    text = out.decode("utf-8", "replace").strip()
    return code, round(time.time() - start, 1), "\n".join(text.split("\n")[-12:])[-1500:]


def git(repo, *args):
    r = subprocess.run(("git", "-C", repo) + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True)
    return r.returncode, r.stdout


def default_jobs(repo):
    """Worktrees to use when --jobs is not given: one for a very large repository."""
    code, out = git(repo, "ls-files", "-z")
    if code == 0 and out.count("\0") > LARGE_REPO_FILES:
        return 1
    return DEFAULT_JOBS


def added_lines(diff_text):
    """(path, line number, text) for every line a unified diff adds."""
    out, path, n = [], None, 0
    for l in diff_text.split("\n"):
        if l.startswith("+++ "):
            path = l[6:] if l.startswith("+++ b/") else None
        elif l.startswith("@@"):
            m = re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)", l)
            n = int(m.group(1)) if m else 0
        elif l.startswith("+") and not l.startswith("+++"):
            if path:
                out.append((path, n, l[1:]))
            n += 1
        elif l.startswith(" "):
            n += 1
    return out


def mutants_of(line):
    """Every (operator, mutated line) for one source line, in operator order."""
    if not line.strip() or COMMENT.match(line):
        return []
    out, seen = [], set()
    for name, pat, rep in OPERATORS:
        new = re.sub(pat, rep, line, count=1)
        if new != line and new not in seen:
            seen.add(new)
            out.append((name, new))
    return out


def candidates(diff_text):
    out = []
    for path, n, text in added_lines(diff_text):
        if not SOURCE.search(path) or TEST_PATH.search(path):
            continue
        ms = mutants_of(text)
        if ms:
            out.append({"file": path, "line": n, "before": text, "mutants": ms})
    return out


def choose(cands, limit):
    """Deterministic, evenly spread: one mutant per line first, then second mutants."""
    levels = []
    depth = max((len(c["mutants"]) for c in cands), default=0)
    for k in range(depth):
        level = []
        for i, c in enumerate(cands):
            if k < len(c["mutants"]):
                op, after = c["mutants"][(i + k) % len(c["mutants"])]
                level.append({"file": c["file"], "line": c["line"], "operator": op,
                              "before": c["before"], "after": after})
        levels.append(level)
    if not levels:
        return []
    first = levels[0]
    if len(first) >= limit:
        return [first[(i * len(first)) // limit] for i in range(limit)]
    picked, seen = [], set()
    for level in levels:
        for m in level:
            key = (m["file"], m["line"], m["after"])
            if key not in seen and len(picked) < limit:
                seen.add(key)
                picked.append(m)
    return picked


def run_mutant(wt, m, test_cmd, timeout):
    path = os.path.join(wt, m["file"])
    with open(path, encoding="utf-8", newline="") as fh:
        original = fh.read()
    lines = original.split("\n")
    i = m["line"] - 1
    if i >= len(lines) or lines[i].rstrip("\r") != m["before"].rstrip("\r"):
        return dict(m, result="invalid", seconds=0, tail="line does not match the diff")
    lines[i] = m["after"] + ("\r" if lines[i].endswith("\r") else "")
    try:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write("\n".join(lines))
        code, secs, tail = sh(test_cmd, cwd=wt, timeout=timeout, shell=True)
    finally:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(original)
    result = "survived" if code == 0 else "timeout" if code == 124 else "killed"
    return dict(m, result=result, seconds=secs, tail="" if result == "survived" else tail)


def key_of(m):
    return (m["file"], m["line"], m["operator"], m["after"])


def earlier(path, head, since, test_cmd):
    """Results of an earlier run of the same command at the same HEAD, by mutant."""
    try:
        with open(path, encoding="utf-8") as fh:
            old = json.load(fh)
    except (OSError, ValueError):
        return {}
    if (old.get("head"), old.get("since"), old.get("test_cmd")) != (head, since, test_cmd):
        return {}
    return {key_of(m): m for m in old.get("mutants", []) if m.get("result") in ("killed", "survived", "timeout")}


def slug(m):
    stem = re.sub(r"[^a-z0-9]+", "-", os.path.splitext(os.path.basename(m["file"]))[0].lower()).strip("-")
    return "survivor-%s-l%d-%s" % (stem, m["line"], m["operator"])


def markdown(a, res):
    out = ["# Mutation: %s — round %s" % (a.key, a.round),
           "tool: scripts/mutate.py",
           "mutants: %d  killed: %d  survived: %d  invalid: %d  score: %s" % (
               res["killed"] + res["survived"], res["killed"], res["survived"], res["invalid"], res["score"]),
           "changed lines with a mutant: %d of %d  files: %d" % (
               res["lines_mutated"], res["lines_total"], len(res["files"])),
           "", "## Mutants",
           "| # | file:line | operator | before → after | result |", "|---|---|---|---|---|"]
    for m in res["mutants"]:
        out.append("| %d | %s:%d | %s | `%s` → `%s` | %s |" % (
            m["n"], m["file"], m["line"], m["operator"], m["before"].strip().replace("|", "\\|"),
            m["after"].strip().replace("|", "\\|"), m["result"]))
    out += ["", "## Survivors (QA findings)"]
    k = 0
    for m in res["mutants"]:
        if m["result"] != "survived":
            continue
        k += 1
        out += ["### F-%s-mut-%d  fingerprint: %s  blocking: yes" % (a.round, k, slug(m)),
                "- claim: unjudged",
                "- category: test-gap",
                "- severity: medium",
                "- repro: apply to %s:%d `%s` → `%s`; run `%s`" % (
                    m["file"], m["line"], m["before"].strip(), m["after"].strip(), a.test_cmd),
                "- observed: all tests pass",
                "- expected: at least one test fails", ""]
    if not k:
        out += ["none", ""]
    out += ["## Cleanup",
            "scratch removed: " + ("yes" if res["cleanup"]["scratch_removed"] else "no"),
            "git status --porcelain: " + ("unchanged" if res["cleanup"]["status_unchanged"] else "CHANGED"),
            "HEAD: %s (%s)" % (res["head"], "unchanged" if res["cleanup"]["head_unchanged"] else "CHANGED"), ""]
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True)
    ap.add_argument("--since", required=True, help="base sha; lines added in <since>...HEAD are mutated")
    ap.add_argument("--test-cmd", required=True, help="run from the repository root; exit 0 means tests pass")
    ap.add_argument("--setup", help="run once in each scratch worktree before the tests")
    ap.add_argument("--scratch", required=True, help="directory for the scratch worktrees")
    ap.add_argument("--out", required=True, help="JSON results")
    ap.add_argument("--md", help="also write the mutation.md shape here")
    ap.add_argument("--commits", help="comma-separated: only mutate files these commits changed (the claims that are "
                                      "worth it, from the verification plan)")
    ap.add_argument("--max", type=int, default=20, help="most mutants to run")
    ap.add_argument("--jobs", type=int, help="scratch worktrees used in parallel, each a full checkout "
                    "(default %d, or 1 when the repository has more than %d tracked files)" % (
                        DEFAULT_JOBS, LARGE_REPO_FILES))
    ap.add_argument("--max-minutes", type=float, default=60,
                    help="stop taking mutants after this many minutes, exit 3 with the ones that ran (0: no limit)")
    ap.add_argument("--key", default="KEY")
    ap.add_argument("--round", default="N")
    a = ap.parse_args(argv)
    started = time.time()
    deadline = started + a.max_minutes * 60 if a.max_minutes > 0 else None
    STOP.clear()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            signal.signal(sig, stop)
        except ValueError:  # not the main thread (a test calling main())
            pass

    repo = os.path.abspath(a.repo)
    _, status0 = git(repo, "status", "--porcelain")
    head = git(repo, "rev-parse", "HEAD")[1].strip()
    code, diff = git(repo, "diff", "--unified=0", "--no-color", "--no-ext-diff", a.since + "...HEAD")
    if code != 0:
        print("cannot diff %s...HEAD" % a.since, file=sys.stderr)
        return 3
    cands = candidates(diff)
    if a.commits:
        listed = [git(repo, "show", "--name-only", "--format=", c.strip()) for c in a.commits.split(",") if c.strip()]
        files = {f for code, names in listed if code == 0 for f in names.split("\n") if f}
        if files:  # a commit nobody can find (squashed, rebased) must not hide the change from the mutants
            cands = [c for c in cands if c["file"] in files]
    chosen = choose(cands, a.max)
    res = {"head": head, "since": a.since, "test_cmd": a.test_cmd, "mutants": [], "killed": 0, "survived": 0,
           "invalid": 0, "score": "n/a", "jobs": 0, "lines_total": len(cands),
           "lines_mutated": len({(m["file"], m["line"]) for m in chosen}),
           "files": sorted({c["file"] for c in cands}), "baseline_seconds": None,
           "cleanup": {"scratch_removed": True, "status_unchanged": True, "head_unchanged": True}}

    def save():
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        tmp = a.out + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(res, fh, indent=1)
            fh.write("\n")
        os.replace(tmp, a.out)

    def tally(done):
        res["mutants"] = sorted(done, key=lambda m: m["n"])
        res["survived"] = sum(1 for m in done if m["result"] == "survived")
        res["invalid"] = sum(1 for m in done if m["result"] == "invalid")
        res["killed"] = len(done) - res["survived"] - res["invalid"]
        valid = res["killed"] + res["survived"]
        res["score"] = "%d%%" % round(100.0 * res["killed"] / valid) if valid else "n/a"

    def finish(exit_code, problem=None):
        res.pop("problem", None)
        if problem:
            res["problem"] = problem
            print(problem, file=sys.stderr)
        res["minutes"] = round((time.time() - started) / 60.0, 1)
        save()
        if a.md and exit_code in (0, 1, 2):
            os.makedirs(os.path.dirname(os.path.abspath(a.md)), exist_ok=True)
            with open(a.md + ".tmp", "w", encoding="utf-8") as fh:
                fh.write(markdown(a, res))
            os.replace(a.md + ".tmp", a.md)
        brief = {k: res[k] for k in ("head", "killed", "survived", "invalid", "score", "lines_total",
                                     "lines_mutated", "baseline_seconds", "cleanup")}
        brief["survivors"] = [slug(m) for m in res["mutants"] if m["result"] == "survived"]
        brief["problem"] = problem
        print(json.dumps(brief))
        return exit_code

    if not chosen:
        return finish(2, "no added source line has a mechanical mutant")

    old = earlier(a.out, head, a.since, a.test_cmd)
    done, pending = [], []
    for n, m in enumerate(chosen, 1):
        prior = old.get(key_of(m))
        if prior:
            done.append(dict(prior, n=n))
        else:
            pending.append(dict(m, n=n))
    res["resumed"] = len(done)
    if done:
        print("resuming: %d of %d mutants already ran at this HEAD" % (len(done), len(chosen)), file=sys.stderr)
    if not pending:
        tally(done)
        return finish(1 if res["survived"] else 0)

    scratch = os.path.abspath(a.scratch)
    jobs = max(1, min(a.jobs if a.jobs is not None else default_jobs(repo), len(pending)))
    res["jobs"] = jobs
    # Only directories this run made: cleanup force-removes everything listed here.
    trees, errors = [], []

    def cleanup():
        for wt in trees:
            git(repo, "worktree", "remove", "--force", wt)
            shutil.rmtree(wt, ignore_errors=True)
        git(repo, "worktree", "prune")
        res["cleanup"] = {"scratch_removed": not any(os.path.exists(wt) for wt in trees),
                          "status_unchanged": git(repo, "status", "--porcelain")[1] == status0,
                          "head_unchanged": git(repo, "rev-parse", "HEAD")[1].strip() == head}

    try:
        for _ in range(jobs):
            try:
                os.makedirs(scratch, exist_ok=True)
                wt = tempfile.mkdtemp(prefix="mut-wt-", dir=scratch)
            except OSError as e:
                cleanup()
                return finish(3, "cannot create a scratch worktree under %s: %s" % (scratch, e))
            trees.append(wt)
            if git(repo, "worktree", "add", "--detach", wt, head)[0] != 0:
                cleanup()
                return finish(3, "cannot create a scratch worktree at " + wt)
        base = [None] * jobs

        def prepare(j):
            try:
                if a.setup:
                    c, _, tail = sh(a.setup, cwd=trees[j], shell=True)
                    if c != 0:
                        base[j] = (c, 0, "setup failed: " + tail)
                        return
                base[j] = sh(a.test_cmd, cwd=trees[j], shell=True)
            except Exception as e:  # a lost worker must not read as a passing baseline
                errors.append("%s: %s" % (type(e).__name__, e))

        threads = [threading.Thread(target=prepare, args=(j,)) for j in range(jobs)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if errors or None in base:
            cleanup()
            return finish(3, "the unmutated tests could not be run in the scratch worktree: %s" % (
                "; ".join(errors) or "no result"))
        bad = next((b for b in base if b[0] != 0), None)
        if bad:
            cleanup()
            return finish(3, "the unmutated tests fail in the scratch worktree (exit %d): %s" % (bad[0], bad[2]))
        res["baseline_seconds"] = max(b[1] for b in base)
        timeout = max(60, 3 * res["baseline_seconds"])

        todo = queue.Queue()
        for m in pending:
            todo.put(m)
        lock = threading.Lock()

        def work(j):
            while True:
                left = deadline - time.time() if deadline else None
                if STOP.is_set() or (left is not None and left <= 0):
                    return
                try:
                    m = todo.get_nowait()
                except queue.Empty:
                    return
                # The last mutant may not run past the deadline; one cut short there did not time out.
                cut = left is not None and left < timeout
                try:
                    r = run_mutant(trees[j], m, a.test_cmd, max(1, left) if cut else timeout)
                except Exception as e:  # counted below; a silent gap would read as "no survivors"
                    with lock:
                        errors.append("mutant %d %s:%d: %s: %s" % (m["n"], m["file"], m["line"],
                                                                 type(e).__name__, e))
                    return
                if STOP.is_set() or (cut and r["result"] == "timeout"):
                    return
                with lock:
                    done.append(r)
                    tally(done)
                    res["problem"] = "incomplete: %d of %d mutants ran so far" % (len(done), len(chosen))
                    save()
                print("%d/%d %s:%d %s %s" % (len(done), len(chosen), r["file"], r["line"], r["operator"],
                                             r["result"]), file=sys.stderr)

        threads = [threading.Thread(target=work, args=(j,)) for j in range(jobs)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        cleanup()

    tally(done)
    if len(done) != len(chosen) and not errors and (STOP.is_set() or deadline):
        why = "stopped by a signal" if STOP.is_set() else "time limit of %g minutes" % a.max_minutes
        return finish(3, "%s: %d of %d mutants ran; run the same command again to run the rest" % (
            why, len(done), len(chosen)))
    if errors or len(done) != len(chosen):
        return finish(3, "%d of %d mutants ran: %s" % (len(done), len(chosen),
                                                    "; ".join(errors) or "a worker stopped early"))
    if res["invalid"]:
        # A mutant that was never applied proves nothing; exit 0 here would read as "every mutant killed".
        return finish(3, "%d of %d mutants could not be applied, the line in the scratch worktree does not "
                         "match the diff: %s" % (res["invalid"], len(chosen), ", ".join(
                             "%s:%d" % (m["file"], m["line"]) for m in res["mutants"] if m["result"] == "invalid")))
    return finish(1 if res["survived"] else 0)


if __name__ == "__main__":
    sys.exit(main())
