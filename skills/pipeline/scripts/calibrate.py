#!/usr/bin/env python3
"""What matters to the person: their rules, and how the factory learns them.

    calibrate.py rules --home <factory home> [--repo owner/repo]
    calibrate.py set --home <factory home> --kind <kind> --action <action> [--repo owner/repo] [--source <text>]

A rule says what a kind of problem costs: `fix` (until clean), `fix-once` (in
the run's one round), `list` (in the PR, as a known limit) or `ignore`
(recorded, not in the PR). Rules live in <home>/priorities.md, one line each,
and can be edited there; a line that is no rule is named and left alone. What
loses data, leaks or lets someone in is always fixed: it takes no rule.
report.py applies the rules (../../adversarial-review/references/triage.md).
"""
import argparse
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import spec as speclib  # noqa: E402

KINDS = ("wrong-result", "data-loss", "leak", "access", "security", "crash", "misleading", "layout",
         "accessibility", "performance", "wording", "test-gap", "docs")
FLOOR = ("data-loss", "leak", "access")
ACTIONS = ("ignore", "list", "fix-once", "fix")  # weakest first
LINE_RE = re.compile(r"^- ([\w-]+):\s*([\w-]+)\s*(?:(\S+/\S+) only)?\s*(?:\((.*)\))?\s*$")
HEAD = """# What matters to you

One line per kind of problem: `fix` until clean, `fix-once` in the run's one
round, `list` in the PR, or `ignore`. Edit it here, or run `/factory calibrate`.

"""

home_of = speclib.home_of


def today():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")


def path_of(home):
    return os.path.join(home, "priorities.md")


def wrong(kind, action):
    """Why this is not a rule, or None."""
    if kind not in KINDS:
        return "`%s` is not a kind of problem (%s)" % (kind, ", ".join(k for k in KINDS if k not in FLOOR))
    if kind in FLOOR:
        return "`%s` is always fixed until clean and takes no rule" % kind
    if action not in ACTIONS:
        return "`%s` is not one of %s" % (action, ", ".join(reversed(ACTIONS)))
    return None


def text_of(home):
    try:
        return speclib.read(path_of(home))
    except (OSError, ValueError):
        return ""


def load(home):
    """(rules, problems): [{kind, action, repo, source}] and what is wrong with the lines that are no rule."""
    rules, problems = [], []
    for line in text_of(home).split("\n"):
        if not line.startswith("- "):
            continue
        m = LINE_RE.match(line)
        why = wrong(m.group(1), m.group(2)) if m else "not `- kind: action`"
        if why:
            problems.append("priorities.md: %s: %s" % (line[2:].strip(), why))
        else:
            rules.append({"kind": m.group(1), "action": m.group(2), "repo": m.group(3), "source": m.group(4) or ""})
    return rules, problems


def rule_for(rules, kind, repo=None):
    """The rule for this kind: the repository's own before the general one, the last of several."""
    fits = [r for r in rules if r["kind"] == kind and r["repo"] in (None, repo)]
    return max(enumerate(fits), key=lambda p: (p[1]["repo"] is not None, p[0]))[1] if fits else None


def save(home, kind, action, source, repo=None):
    why = wrong(kind, action)
    if why:
        raise ValueError(why)
    line = "- %-22s%s(%s)" % (kind + ": " + action, " %s only " % repo if repo else " ", re.sub(r"[\s()]+", " ", source).strip())
    lines = (text_of(home) or HEAD).rstrip("\n").split("\n")
    same = [i for i, l in enumerate(lines) for m in [LINE_RE.match(l)] if m and (m.group(1), m.group(3)) == (kind, repo)]
    if same:
        lines[same[0]] = line
        lines = [l for i, l in enumerate(lines) if i not in same[1:]]
    else:
        lines += ([] if lines[-1].startswith("- ") else [""]) + [line]
    speclib.write_whole(path_of(home), "\n".join(lines) + "\n")


def said(rule):
    """One rule as a person reads it."""
    return "%s: %s%s%s" % (rule["kind"], rule["action"], " (%s only)" % rule["repo"] if rule["repo"] else "",
                           "  — " + rule["source"] if rule["source"] else "")


def warn(problems):
    for p in problems:
        print("calibrate.py: ignored " + p, file=sys.stderr)


def cmd_rules(a):
    rules, problems = load(a.home)
    warn(problems)
    for r in rules:
        if not a.repo or rule_for(rules, r["kind"], a.repo) is r:
            print(said(r))
    return 0


def cmd_set(a):
    save(a.home, a.kind, a.action, a.source or "you, " + today(), a.repo)
    print("%s: %s" % (a.kind, a.action))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd_name", required=True)
    p = sub.add_parser("rules")
    p.add_argument("--home", required=True)
    p.add_argument("--repo")
    p.set_defaults(fn=cmd_rules)
    p = sub.add_parser("set")
    p.add_argument("--home", required=True)
    p.add_argument("--kind", required=True)
    p.add_argument("--action", required=True)
    p.add_argument("--repo")
    p.add_argument("--source")
    p.set_defaults(fn=cmd_set)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except ValueError as e:
        print("calibrate.py: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
