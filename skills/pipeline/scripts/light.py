#!/usr/bin/env python3
"""Light path: decide whether a run is light or full, and record it.

A light run is a size-S code ticket. It runs the security review at light
depth (the diff and one call around it, on a faster model) and leaves out the
spec critic, the ux reviewer without a ux claim, the mutation auditor unless
the mutation run is incomplete, most burn-in runs and the stranger persona
(spec-task and adversarial-review say how). It turns full for good the first
time it looks bigger than it was sized: a security claim or a confirmed
security finding, a large diff, two rounds that did not come back CLEAN, or
more spawns or wall minutes than the light limits. An explicit rigor of
standard or strict is never light. Switching to full never escalates; the valve and its budgets are unchanged.

    light.py decide --run <run dir> [--changed-lines N]

Prints `light`, or `full: <reason>` (`full` alone once a run is full), and
writes status.json.light (true or false) with a history[] entry and a line in
decisions.jsonl when it changes. Exit 0; exit 2 when an input cannot be read (stdout empty).
Shapes: pipeline/references/config-schema.md ("light.*") and state-schema.md.
"""
import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import decisions as decisionlib  # noqa: E402
import spec as speclib  # noqa: E402

LIMITS = {"mode": "auto", "max_changed_lines": 150, "max_unclean_rounds": 2,
          "max_agent_spawns": 25, "max_wall_minutes": 90, "burn_in_runs": 2,
          "security_model": "sonnet"}
VERDICT_RE = re.compile(r"^verdict: (\w+)", re.M)


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def limits(run):
    cfg = load(os.path.join(os.path.dirname(os.path.abspath(run)), "config.json"), {})
    out = dict(LIMITS)
    out.update(cfg.get("light") or {})
    return out


def unclean_rounds(run):
    """Merged verification rounds whose verdict is FINDINGS or BLOCKED (INVALID says nothing about the code)."""
    v = os.path.join(run, "verification")
    if not os.path.isdir(v):
        return 0
    n = 0
    for name in os.listdir(v):
        if re.match(r"^round-\d+\.md$", name):
            m = VERDICT_RE.search(speclib.read(os.path.join(v, name)))
            if m and m.group(1) in ("FINDINGS", "BLOCKED"):
                n += 1
    return n


def security_finding(run):
    """The first build round whose security review confirmed a finding, or None."""
    b = os.path.join(run, "build")
    rounds = sorted(int(m.group(1)) for m in (re.match(r"^round-(\d+)$", n) for n in
                                               (os.listdir(b) if os.path.isdir(b) else [])) if m)
    for n in rounds:
        path = os.path.join(b, "round-%d" % n, "security.md")
        if os.path.exists(path):
            m = VERDICT_RE.search(speclib.read(path))
            if m and m.group(1) == "FINDINGS":
                return "round-%d" % n
    return None


def explicit_rigor(run, status):
    """The rigor set for this run or in config.json when it is not auto, or None."""
    cfg = load(os.path.join(os.path.dirname(os.path.abspath(run)), "config.json"), {})
    raw = (status.get("overrides") or {}).get("rigor") or status.get("rigor") or cfg.get("rigor") or "auto"
    raw = str(raw).strip().lower()
    return None if raw == "auto" else raw


def why_full(run, status, lim, changed_lines):
    """The first reason this run cannot be (or stay) light, or None."""
    if str(lim.get("mode")) == "off":
        return "config light.mode=off"
    if status.get("mode", "code") != "code":
        return "mode %s" % status.get("mode")
    size = ((status.get("ticket") or {}).get("size") or "").upper()
    if size != "S":
        return "size %s" % (size or "unknown")
    rigor = explicit_rigor(run, status)
    if rigor in ("standard", "strict"):
        return "rigor %s" % rigor
    spec_path = os.path.join(run, "spec.md")
    if os.path.exists(spec_path):
        for c in speclib.parse_claims(speclib.read(spec_path)):
            if c["live"] and c["fields"].get("type", "").strip() == "security":
                return "security claim %s" % c["id"]
    found = security_finding(run)
    if found:
        return "security finding in %s" % found
    if changed_lines is not None and changed_lines > int(lim["max_changed_lines"]):
        return "diff %d lines > %d" % (changed_lines, int(lim["max_changed_lines"]))
    unclean = unclean_rounds(run)
    if unclean >= int(lim["max_unclean_rounds"]):
        return "%d rounds not clean" % unclean
    costs = status.get("costs") or {}
    spawns = int(costs.get("spawns") or 0)
    if spawns > int(lim["max_agent_spawns"]):
        return "spawns %d > %d" % (spawns, int(lim["max_agent_spawns"]))
    wall = float(costs.get("wall_minutes") or 0)
    if wall > float(lim["max_wall_minutes"]):
        return "wall %g min > %g" % (wall, float(lim["max_wall_minutes"]))
    return None


def decide(run, status, changed_lines=None):
    """(line, changed): decide and record it in `status`, which the caller writes (clock.py does on a new round)."""
    if status.get("light") is False:
        return "full", False  # sticky: a run that turned full stays full
    reason = why_full(run, status, limits(run), changed_lines)
    was = status.get("light")
    status["light"] = reason is None
    changed = was is not status["light"]
    if changed:
        event = "light on" if reason is None else "light off: " + reason
        status.setdefault("history", []).append({"ts": now(), "event": event})
    return ("light" if reason is None else "full: " + reason), changed


def record(run, status, line):
    """Put a changed decision in the ledger; the caller has written status.json. Never raises."""
    full = line.startswith("full")
    size = ((status.get("ticket") or {}).get("size") or "").upper()
    decisionlib.log(
        run, status.get("stage") or "prepare", "script", role="light.py", topic="light", replace=True,
        round_n=status.get("round"), question="Light or full run?", choice="full" if full else "light",
        alternatives=["light" if full else "full"],
        why=line.partition(": ")[2] if full else "size %s and nothing found that needs a full run" % size)


def cmd_decide(a):
    with open(os.path.join(a.run, "status.json"), encoding="utf-8") as fh:
        status = json.load(fh)
    line, changed = decide(a.run, status, a.changed_lines)
    return line, status, changed


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("decide", help="print light or full: <reason>; record status.json.light")
    p.add_argument("--run", required=True, help="state directory of the ticket")
    p.add_argument("--changed-lines", type=int, help="added plus deleted lines of the branch diff")
    a = ap.parse_args(argv)
    try:
        line, status, changed = cmd_decide(a)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        print("light.py: cannot read an input: %s" % e, file=sys.stderr)
        return 2
    if changed:
        speclib.write_whole(os.path.join(a.run, "status.json"), json.dumps(status, indent=2) + "\n")
        record(a.run, status, line)
    for l in decisionlib.follow_up(a.run, status, role="decomposer"):
        print(l, file=sys.stderr)
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
