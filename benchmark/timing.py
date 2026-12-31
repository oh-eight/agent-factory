#!/usr/bin/env python3
"""timing.py <transcript dir> [label=<transcript dir> ...] [--skip FROM/TO ...] [--suite REGEX] [--json]

Where the time of a finished factory session went, read from its Claude Code
transcripts (~/.claude/projects/<folder>: the largest .jsonl there is the main
session, <session>/subagents/*.jsonl the agents). Reads only.

For each side: minutes until the first full build and after it, minutes and
agent-minutes per role, full test suite runs, minutes spent in sleep, and how many agents
ran at once. --skip leaves a period out (UTC, 2026-01-31T10:00/2026-01-31T10:30),
for a machine that slept. --suite is what a full suite run looks like in a
command, when the default does not know the repo's.
"""
import argparse
import collections
import datetime
import glob
import json
import os
import re
import sys

SUITE = r"\bmake test\b|node --test(?! \S+\.)|unittest discover|\bnpm (?:run )?test\b(?! --)|\bpytest\b(?! \S)|\bgo test \./\.\.\."
# Five seconds or more: a shorter sleep gives a server time to start.
WAIT = r"\bsleep (?:[5-9]|\d\d)"
CHECKS = ("qa", "security", "ux", "mutation-auditor", "verifier")
ROLES = CHECKS + ("builder", "spec-writer", "spec-critic", "intent-verifier", "gap-analyst", "cartographer",
                  "decomposer", "researcher", "measurer", "retrospector", "sanity-reviewer")


def when(text):
    text = text.rstrip("Z")
    fmt = "%Y-%m-%dT%H:%M:%S" if text.count(":") > 1 else "%Y-%m-%dT%H:%M"
    return datetime.datetime.strptime(text[:19], fmt)


def seconds(a, b, skips=()):
    """Seconds from a to b, without the skipped periods."""
    total = (b - a).total_seconds()
    for x, y in skips:
        total -= max(0, (min(b, y) - max(a, x)).total_seconds())
    return max(0, total)


def events(path):
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("timestamp") and d.get("type") in ("user", "assistant"):
                out.append(d)
    return out


def blocks(event):
    c = (event.get("message") or {}).get("content")
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return [b for b in c or [] if isinstance(b, dict)]


def union(spans, skips=()):
    total, cur = 0, None
    for a, b in sorted(spans):
        if cur and a <= cur[1]:
            cur[1] = max(cur[1], b)
            continue
        if cur:
            total += seconds(cur[0], cur[1], skips)
        cur = [a, b]
    return total + (seconds(cur[0], cur[1], skips) if cur else 0)


def role_of(prompt, description):
    """The role file named in the prompt says it best; the description is the fallback."""
    m = re.search(r"agents/([a-z-]+)\.md", prompt)
    if m:
        return m.group(1)
    text = description.lower()
    return next((r for r in ROLES if re.search(r"\b%s\b" % r, text)), "other")


def commands(text):
    """A shell command without what it only quotes: heredoc bodies and strings."""
    text = re.sub(r"<<-?\s*(['\"]?)(\w+)\1(.*?)\n.*?\n\s*\2(?=\n|$)", r"\3", text, flags=re.S)
    return re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "''", text)


def is_suite(cmd, output, suite):
    if re.search(r"suite\.py\S* run\b", cmd):
        return ", reused)" not in output
    return bool(re.search(suite, commands(cmd)))


def agent(path, suite, skips):
    """One transcript: its active spans, tool time, suite runs and sleep loops.

    A message that is no tool result wakes an agent that had finished, so the gap before it is idle."""
    ev = events(path)
    if not ev:
        return None
    r = {"spans": [], "tools": [], "suites": [], "wait": [], "first": when(ev[0]["timestamp"]), "last": when(ev[-1]["timestamp"])}
    use, start, prev = {}, r["first"], r["first"]
    for i, d in enumerate(ev):
        t, bs = when(d["timestamp"]), blocks(d)
        if i and d["type"] == "user" and not any(b.get("type") == "tool_result" for b in bs):
            r["spans"].append((start, prev))
            start = t
        prev = t
        for b in bs:
            if b.get("type") == "tool_use":
                use[b.get("id")] = (t, b.get("name"), b.get("input") or {})
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in use:
                a, name, given = use[b["tool_use_id"]]
                r["tools"].append((a, t))
                cmd = str(given.get("command", "")) if name == "Bash" else ""
                if cmd and is_suite(cmd, json.dumps(b.get("content")), suite):
                    r["suites"].append((a, t))
                if re.search(WAIT, commands(cmd)):
                    r["wait"].append((a, t))
    r["spans"].append((start, prev))
    r["prompt"] = "".join(b.get("text", "") for b in blocks(ev[0]))
    r["active"] = sum(seconds(a, b, skips) for a, b in r["spans"])
    return r


def analyse(folder, suite=SUITE, skips=()):
    mains = glob.glob(os.path.join(glob.escape(folder), "*.jsonl"))
    if not mains:
        raise SystemExit("no transcript (*.jsonl) in %s" % folder)
    path = max(mains, key=os.path.getsize)
    main = agent(path, suite, skips)
    if not main:
        raise SystemExit("no messages in %s" % path)
    named = {}
    for d in events(path):
        for b in blocks(d):
            if b.get("type") == "tool_use" and b.get("name") in ("Agent", "Task"):
                given = b.get("input") or {}
                named[str(given.get("prompt", ""))[:3000]] = str(given.get("description", ""))
    agents = []
    for f in glob.glob(os.path.join(glob.escape(path[:-6]), "subagents", "*.jsonl")):
        a = agent(f, suite, skips)
        if a:
            a["name"] = named.get(a["prompt"][:3000], "")
            a["role"] = role_of(a["prompt"], a["name"])
            agents.append(a)
    agents.sort(key=lambda a: a["first"])
    everyone = agents + [main]
    begin, end = main["first"], max(a["last"] for a in everyone)

    # The first full build: the last thing a builder did before the first role that checks it began.
    check = min((a["first"] for a in agents if a["role"] in CHECKS), default=end)
    built = max((min(b, check) for a in agents if a["role"] == "builder" for s, b in a["spans"] if s < check), default=None)

    roles = {}
    for role in sorted({a["role"] for a in agents}):
        mine = [a for a in agents if a["role"] == role]
        roles[role] = {"agents": len(mine),
                       "wall_min": minutes(union([s for a in mine for s in a["spans"]], skips)),
                       "agent_min": minutes(sum(a["active"] for a in mine)),
                       "suites": sum(len(a["suites"]) for a in mine),
                       "sleep_min": minutes(sum(seconds(x, y, skips) for a in mine for x, y in a["wait"]))}
    points = sorted({t for a in agents for s in a["spans"] for t in s} | {begin, end})
    at_once = collections.Counter()
    for a, b in zip(points, points[1:]):
        at_once[sum(any(x <= a < y for x, y in g["spans"]) for g in agents)] += seconds(a, b, skips)
    suites = [(x, y) for a in everyone for x, y in a["suites"]]
    return {"total_min": minutes(seconds(begin, end, skips)),
            "first_build_min": minutes(seconds(begin, built, skips)) if built else None,
            "after_build_min": minutes(seconds(built, end, skips)) if built else None,
            "suite_runs": len(suites), "suite_min": minutes(sum(seconds(x, y, skips) for x, y in suites)),
            "sleep_min": minutes(sum(seconds(x, y, skips) for a in everyone for x, y in a["wait"])),
            "agent_min": minutes(sum(a["active"] for a in agents)),
            "agent_tool_min": minutes(sum(union(a["tools"], skips) for a in agents)),
            "agents_at_once_min": {str(n): minutes(s) for n, s in sorted(at_once.items()) if s >= 30},
            "roles": roles}


def minutes(s):
    return round(s / 60, 1)


LINES = (("total_min", "minutes in all"), ("first_build_min", "until the first full build"),
         ("after_build_min", "after it"), ("suite_runs", "full suite runs"), ("suite_min", "minutes in them"),
         ("sleep_min", "minutes spent in sleep"), ("agent_min", "agent-minutes"),
         ("agent_tool_min", "of those, in tools"))


def table(sides):
    show = lambda v: "-" if v is None else str(v)
    out = ["%-32s" % "" + "".join("%16s" % l[:15] for l in sides)]
    out += ["%-32s" % text + "".join("%16s" % show(s[key]) for s in sides.values()) for key, text in LINES]
    counts = sorted({int(n) for s in sides.values() for n in s["agents_at_once_min"]})
    out += ["%-32s" % ("minutes with %d agent%s running" % (n, "" if n == 1 else "s"))
            + "".join("%16s" % s["agents_at_once_min"].get(str(n), 0) for s in sides.values()) for n in counts]
    out += ["", "By role: wall minutes / agent-minutes / full suite runs"]
    for role in sorted({r for s in sides.values() for r in s["roles"]}):
        cells = [s["roles"].get(role) for s in sides.values()]
        out.append("%-32s" % role + "".join(
            "%16s" % ("-" if not c else "%.0f / %.0f / %d" % (c["wall_min"], c["agent_min"], c["suites"])) for c in cells))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sides", nargs="+", metavar="[label=]dir")
    ap.add_argument("--skip", action="append", default=[], metavar="FROM/TO")
    ap.add_argument("--suite", default=SUITE)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        skips = [tuple(when(x) for x in s.split("/")) for s in a.skip]
        if any(len(s) != 2 or s[0] >= s[1] for s in skips):
            raise ValueError
    except ValueError:
        ap.error("--skip needs FROM/TO, such as 2026-01-31T10:00/2026-01-31T10:30")
    sides = {}
    for i, arg in enumerate(a.sides):
        label, eq, folder = arg.partition("=")
        if not eq or os.path.isdir(arg):
            label, folder = "run %d" % (i + 1), arg
        sides[label] = analyse(os.path.expanduser(folder), a.suite, skips)
    print(json.dumps(sides, indent=1) if a.json else table(sides))
    return 0


if __name__ == "__main__":
    sys.exit(main())
