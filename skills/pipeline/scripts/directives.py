#!/usr/bin/env python3
"""Give each role its directives before it starts, and hold its test runs to them.

    directives.py show --role <role> [--run <run dir>] [--round N] [--suite "<full suite command>"]
    directives.py test --run <run dir> --role <role> [--round N] -- <test command>
    directives.py report --run <run dir>

`show` prints what goes into the role's prompt, from references/directives.md.
A shard or numbered role (fuzzer-2, builder-P1) gets its role's text; the
verifier personas get the verifier's. --suite records the full suite command,
so that it is known before the first suite.py run. Without --run the lines
about running tests through this script are left out.

`test` runs the command where it is called and passes on its output and exit
code. A command that would run the full suite is not run: with a result
recorded for this commit and a clean checkout it prints that result (exit 0 or
1 as recorded), else it says what to run instead (exit 4). Only commands that
come through here are held: this is a guard rail, not a sandbox.

`report` prints one line per role: test runs, minutes, full runs not made.
Everything `test` did is in <run dir>/directives.jsonl.
"""
import argparse
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import calibrate as calibratelib  # noqa: E402
import spec as speclib  # noqa: E402
import suite as suitelib  # noqa: E402

TEXT = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "references", "directives.md")
PERSONAS = ("fuzzer", "attacker", "stranger", "retest")
WEIGH = ("spec-writer", "spec-critic")  # who sets stakes; nobody who looks for problems sees the person's rules
REFUSED = 4

# Commands that run every test when nothing narrows them.
WHOLE = [c.split() for c in (
    "make test", "make check", "npm test", "yarn test", "pnpm test", "bun test", "python -m unittest discover",
    "python -m unittest", "python -m pytest", "pytest", "node --test", "go test", "cargo test", "mvn test",
    "mvn verify", "gradle test", "gradlew test", "rspec", "tox", "jest", "vitest", "vitest run")]
# Options whose next word is a value that leaves the set of tests as it is.
VALUED = {"-s", "--start-directory", "--top-level-directory", "-timeout", "--timeout", "-j", "-n", "--jobs",
          "--reporter", "--test-reporter", "--tb", "--maxfail", "--test-concurrency", "--maxWorkers", "-count", "--durations"}
NARROW = re.compile(r"^--?[\w-]*(pattern|filter|grep|run|select|match|only)[\w-]*=|^-k.")
EVERYTHING = {".", "./", "./...", "test", "tests", "spec", "src", "./test", "./tests", "test*.py", "test_*.py"}
PREPARE = re.compile(r"^(cd|export|source|\.|set|echo|mkdir)$|^(npm|yarn|pnpm|bun|pip3?|uv|bundle|poetry|go|cargo|make)"
                     r" (ci|install|sync|build|lint|mod|fetch)\b")
TEST_FILE = re.compile(r"^test_|[._-](test|spec)\.")


def segments(text):
    """The simple commands in a shell line, as word lists, without wrappers and redirections."""
    text = re.sub(r"\\\n", " ", text)
    text = re.sub(r"\d?>{1,2}\s*(&\d|[^\s;&|]+)|&>\s*\S+", " ", text).replace("\n", " ; ")
    lex = shlex.shlex(text, posix=True, punctuation_chars=";&|()")
    lex.whitespace_split, lex.commenters = True, ""
    try:
        words = list(lex)
    except ValueError:
        words = re.split(r"\s+|([;&|()]+)", text)
    out = [[]]
    for w in words:
        if w and set(w) <= set(";&|()"):
            out.append([])
        elif w:
            out[-1].append(w)
    found = []
    for seg in out:
        seg = plain(seg)
        if len(seg) > 2 and seg[0] in ("bash", "sh", "zsh") and re.match(r"^-\w*c$", seg[1]):
            found += segments(seg[2])
        elif seg:
            found.append(seg)
    return found


def plain(seg):
    """One command under one name: no variables, timeouts or runners in front, `python` whatever its version."""
    seg = list(seg)
    while seg:
        w = os.path.basename(seg[0])
        if re.match(r"^\w+=", seg[0]) or w in ("env", "time", "command", "exec", "nice", "npx", "then", "do", "if", "!"):
            seg.pop(0)
            while w in ("env", "time", "nice") and seg and seg[0].startswith("-"):
                del seg[:2 if seg[0] in ("-u", "-n") else 1]
        elif w in ("timeout", "gtimeout"):
            seg.pop(0)
            while seg and seg[0].startswith("-"):
                seg.pop(0)
            seg = seg[1:]
        elif seg[:2] in (["bundle", "exec"], ["uv", "run"], ["poetry", "run"]):
            seg = seg[2:]
        else:
            break
    if not seg:
        return seg
    seg[0] = os.path.basename(seg[0]) if seg[0].startswith("/") or "gradlew" in seg[0] else seg[0]
    if re.match(r"^python[\d.]*$", seg[0]) or (seg[0].startswith("$") and "-m" in seg[1:4]):
        seg[0] = "python"
        while len(seg) > 1 and re.match(r"^-([BEIsuv]+|W)$", seg[1]):
            del seg[1:3 if seg[1] == "-W" else 2]
    while seg[0] in ("make", "npm", "yarn", "pnpm") and len(seg) > 1 and seg[1].startswith("-"):
        del seg[1:3 if seg[1] in ("-C", "-f", "--prefix", "--dir") else 2]
    if seg[0] in ("npm", "yarn", "pnpm", "bun") and seg[1:3] == ["run", "test"]:
        seg.pop(1)
    return seg


def narrowed(args, cwd):
    """Whether these arguments leave some tests out."""
    rest, skip = [], False
    for a in args:
        if skip:
            skip = False
        elif a in VALUED:
            skip = True
        elif NARROW.match(a):
            return True
        elif not a.startswith("-"):
            rest.append(a)
    rest = [a for a in rest if not (a.rstrip("/") in EVERYTHING or a in EVERYTHING or "**" in a
                                    or (os.path.basename(a).startswith("*") and top(a)))]
    return bool(rest) and not every_file(rest, cwd)


def top(path):
    """Whether a file is in the root or the main test directory, not in one group's own."""
    return (os.path.dirname(path) or ".") in EVERYTHING


def every_file(args, cwd):
    """A glob the shell already expanded: more than three test files, and none of the main directory's others missing."""
    if not all(top(a) for a in args):
        return False
    given = {os.path.normpath(os.path.join(cwd, a)) for a in args}
    if len(given) <= 3 or not all(os.path.isfile(f) for f in given):
        return False
    for d in {os.path.dirname(f) for f in given}:
        if any(TEST_FILE.search(n) and os.path.join(d, n) not in given for n in os.listdir(d)):
            return False
    return True


def full_run(argv, suite_cmd, cwd):
    """The part of a command that would run the full suite, or None."""
    text = argv[0] if len(argv) == 1 else " ".join(shlex.quote(a) for a in argv)
    own = [s for s in segments(suite_cmd or "") if not PREPARE.match(" ".join(s[:2])) and not PREPARE.match(s[0])]
    for seg in segments(text):
        if seg in own:
            return " ".join(seg)
        for base in own + WHOLE:
            if base == ["go", "test"] and "./..." not in seg:
                continue  # one package
            if seg[:len(base)] == base and not narrowed(seg[len(base):], cwd):
                return " ".join(seg)
    return None


def role_of(name):
    name = re.sub(r"^verifier[: ]", "", name)
    base = re.sub(r"-(\d+|[A-Z]\w*)$", "", name)
    return "verifier" if base in PERSONAS else base


def sections():
    with open(TEXT, encoding="utf-8") as fh:
        parts = re.split(r"^## (.+)$", fh.read(), flags=re.M)
    return [([n.strip() for n in names.split(",")], body.strip()) for names, body in zip(parts[1::2], parts[2::2])]


def show(role, run=None, round_n=None):
    out = ["## Directives", ""]
    for names, body in sections():
        if "Everyone" not in names and role_of(role) not in names:
            continue
        if run:
            call = 'python3 "%s" test --run "%s" --role %s%s --' % (
                os.path.realpath(__file__), os.path.abspath(run), role, " --round %s" % round_n if round_n else "")
            body = body.replace("{test}", call)
        else:
            body = "\n".join(b for b in re.split(r"\n(?=- )", body) if "{test}" not in b)
        out += [body] if body else []
    return "\n".join(out + (what_matters(run) if run and role_of(role) in WEIGH else []))


def what_matters(run):
    rules = calibratelib.load(speclib.home_of(run))[0]
    repo = speclib.repo_name(speclib.load_json(os.path.join(run, "status.json"), {}))
    mine = [r for r in rules if calibratelib.rule_for(rules, r["kind"], repo) is r]
    if not mine:
        return []
    return ["", "## What matters to this person", "",
            "What each kind of problem costs once it is found. Set the stakes of claims with these in mind. They do",
            "not change what a claim promises or how it is checked.", ""] + \
        ["- %s: %s (%s)" % (r["kind"], r["action"], calibratelib.MEANS[r["action"]]) for r in mine]


def git(*args):
    r = subprocess.run(("git",) + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
    return r.stdout.strip() if r.returncode == 0 else None


def note(run, **entry):
    entry = dict({"ts": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}, **entry)
    try:
        with open(os.path.join(run, "directives.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
    except OSError as e:
        print("directives.py: not recorded: %s" % e, file=sys.stderr)


def test(a):
    argv = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not argv:
        print("directives.py: no command after --", file=sys.stderr)
        return 2
    text = argv[0] if len(argv) == 1 else " ".join(shlex.quote(x) for x in argv)
    entry = {"role": a.role, "round": a.round, "cmd": text[:500]}
    full = full_run(argv, suitelib.load(a.run)["cmd"], os.getcwd())
    if full:
        sha = git("rev-parse", "HEAD")
        res = suitelib.result(a.run, sha) if sha and git("status", "--porcelain") == "" else None
        if res and not res.get("none"):
            note(a.run, did="answered", **entry)
            print("`%s` is the full suite and was not run again. Its result for this commit:" % full)
            print(suitelib.line(sha, res, "recorded") + (" (known: %s)" % res["known"] if res.get("known") else ""))
            return 0 if res["exit"] == 0 or res.get("known") else 1
        note(a.run, did="refused", **entry)
        print("directives.py: not run: `%s` is the full suite, which runs once per round after you return.\n"
              "Run only the tests your work affects: name a test file or a test." % full, file=sys.stderr)
        return REFUSED
    start = time.time()
    try:
        code = subprocess.call(["bash", "-c", argv[0]] if len(argv) == 1 else argv)
    except OSError as e:
        print("directives.py: %s" % e, file=sys.stderr)
        code = 127
    note(a.run, did="ran", exit=code, seconds=round(time.time() - start, 1), **entry)
    return code if code >= 0 else 128 - code


def report(run):
    rows = {}
    try:
        with open(os.path.join(run, "directives.jsonl"), encoding="utf-8") as fh:
            lines = fh.readlines()
    except OSError:
        lines = []
    for text in lines:
        try:
            e = json.loads(text)
            row = rows.setdefault(e["role"], [0, 0.0, 0])
        except (ValueError, KeyError, TypeError):
            continue
        if e.get("did") == "ran":
            row[0] += 1
            row[1] += e.get("seconds") or 0
        else:
            row[2] += 1
    if not rows:
        return "tests: no role ran one through directives.py"
    return "\n".join("tests: %s: %d runs, %.1f min, %d full runs stopped" % (r, v[0], v[1] / 60, v[2])
                     for r, v in sorted(rows.items()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd_name", required=True)
    p = sub.add_parser("show")
    p.add_argument("--role", required=True)
    p.add_argument("--run", help="state directory of the ticket")
    p.add_argument("--round", type=int)
    p.add_argument("--suite", help="the full suite command, to record it")
    p = sub.add_parser("test")
    p.add_argument("--run", required=True)
    p.add_argument("--role", required=True)
    p.add_argument("--round", type=int)
    p.add_argument("command", nargs=argparse.REMAINDER)
    p = sub.add_parser("report")
    p.add_argument("--run", required=True)
    a = ap.parse_args(argv)
    if a.cmd_name == "test":
        return test(a)
    if a.cmd_name == "report":
        print(report(a.run))
        return 0
    if a.suite and a.run:
        doc = suitelib.load(a.run)
        if doc["cmd"] != a.suite:
            doc["cmd"] = a.suite
            os.makedirs(os.path.join(a.run, "build"), exist_ok=True)
            speclib.write_whole(suitelib.path_of(a.run), json.dumps(doc, indent=1) + "\n")
    print(show(a.role, a.run, a.round))
    return 0


if __name__ == "__main__":
    sys.exit(main())
