#!/usr/bin/env python3
"""Run accounting: add a costs.json row, write the round checkpoint, summarise.

Shapes: pipeline/references/governor.md and state-schema.md.
"""
import argparse
import datetime
import json
import os
import re
import sys

BUDGET = {"max_rounds": 5, "max_inner_passes": 3, "max_agent_spawns": 60, "max_wall_minutes": 240,
          "max_round_minutes": 60}


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def when(text):
    try:
        return datetime.datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")
    except (TypeError, ValueError):
        return None


def read_rows(path):
    """Rows of costs.json, whether it holds an array, one object per line, or both."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    rows, dec, i = [], json.JSONDecoder(), 0
    while i < len(text):
        if text[i] in " \t\r\n,":
            i += 1
            continue
        try:
            value, i = dec.raw_decode(text, i)
        except ValueError:
            i = text.find("\n", i) + 1 or len(text)
            continue
        rows += [r for r in (value if isinstance(value, list) else [value]) if isinstance(r, dict)]
    return rows


def write_whole(path, text):
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(path + ".tmp", path)


def write_rows(path, rows):
    write_whole(path, "[\n" + ",\n".join(" " + json.dumps(r) for r in rows) + "\n]\n")


def load(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def minutes(row):
    a, b = when(row.get("started")), when(row.get("ended"))
    return (b - a).total_seconds() / 60.0 if a and b else None


def cmd_add(a):
    path = os.path.join(a.run, "costs.json")
    rows = read_rows(path)
    row = {"stage": a.stage, "role": a.role, "model": a.model,
           "isolation": "same-session" if a.same_session else "subagent",
           "started": a.started, "ended": a.ended or now()}
    rows.append(row)
    write_rows(path, rows)
    spath = os.path.join(a.run, "status.json")
    status = load(spath, None)
    if status is not None:
        costs = status.setdefault("costs", {})
        if not a.same_session:
            costs["spawns"] = int(costs.get("spawns", 0)) + 1
        by = costs.setdefault("by_stage", {})
        by[a.stage] = int(by.get(a.stage, 0)) + 1
        write_whole(spath, json.dumps(status, indent=2) + "\n")
    print(json.dumps(row))
    return 0


# A run.log line in one of these stages means the run now waits for a person, until a line of another stage (a
# resume, a stage start) or an agent row shows it working again. Without this a run answered a week after it
# escalated is over every budget the moment it resumes.
WAITING = ("escalated", "gated", "stopped", "incident")
NEUTRAL = ("checkpoint",)  # written while waiting as well; changes nothing


def wall_minutes(run, rows, since=None):
    """Minutes from the first event (or `since`) to now, less the time the run spent waiting for a person."""
    points = []  # (time, "wait" | "work" | None), in file order for equal times
    log = os.path.join(run, "run.log")
    if os.path.exists(log):
        with open(log, encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if parts:
                    stage, event = (parts + ["", ""])[1:3]
                    kind = "work" if event == "resume" else "wait" if stage in WAITING else \
                        None if stage in NEUTRAL else "work"
                    points.append((when(parts[0]), kind))
    for r in rows:
        points += [(when(r.get("started") or r.get("at")), "work"), (when(r.get("ended")), None)]
    points = sorted((p for p in points if p[0]), key=lambda p: p[0])
    if since is not None:
        points = [(since, "work")] + [p for p in points if p[0] >= since]
    if not points:
        return 0
    points.append((when(now()), None))
    total, waiting = 0.0, False
    for (a, kind), (b, _k) in zip(points, points[1:]):
        if kind is not None:
            waiting = kind == "wait"
        if not waiting:
            total += (b - a).total_seconds()
    return int(total // 60)


ROUND_START = r"^(\S+) (?:(?:prepare|spec) start round=%d\b|verify round %d start\b)"


def round_start(run, n):
    """When round n started: its first prepare, spec or verify start line in run.log, or None."""
    log = os.path.join(run, "run.log")
    if not os.path.exists(log):
        return None
    with open(log, encoding="utf-8") as fh:
        for line in fh:
            m = re.match(ROUND_START % (n, n), line)
            if m:
                return when(m.group(1))
    return None


def inner_passes(run, n):
    """Fix passes of round n: the builder-fix-k.md reports spec-task wrote for it."""
    b = os.path.join(run, "build", "round-%d" % n)
    names = os.listdir(b) if os.path.isdir(b) else []
    return sum(1 for f in names if re.match(r"^builder-fix-\d+\.md$", f))


def cmd_checkpoint(a):
    rows = read_rows(os.path.join(a.run, "costs.json"))
    budget = dict(BUDGET)
    budget.update(load(os.path.join(os.path.dirname(os.path.abspath(a.run)), "config.json"), {}).get("budget", {}))
    spath = os.path.join(a.run, "status.json")
    status = load(spath, {})
    # A per-run raise a human typed (status.json.budget), capped at twice the
    # config value as valve.sh caps it, so both report the same limits.
    for key, value in (status.get("budget") or {}).items():
        if key in budget and isinstance(value, int) and not isinstance(value, bool) and value > 0:
            budget[key] = min(value, 2 * budget[key])
    spawns = int(status.get("costs", {}).get("spawns") or
                 sum(1 for r in rows if r.get("isolation") != "same-session"))
    wall = wall_minutes(a.run, rows)
    inner = a.inner if a.inner is not None else inner_passes(a.run, a.round)
    start = round_start(a.run, a.round)
    round_wall = wall_minutes(a.run, rows, start) if start else None
    if status:
        status.setdefault("costs", {})["wall_minutes"] = wall
        write_whole(spath, json.dumps(status, indent=2) + "\n")
    line = "%s checkpoint round=%d spawns=%d/%d wall=%d/%dmin inner=%d/%d" % (
        now(), a.round, spawns, budget["max_agent_spawns"], wall, budget["max_wall_minutes"],
        inner, budget["max_inner_passes"])
    if round_wall is not None:
        line += " round_wall=%d/%dmin" % (round_wall, budget["max_round_minutes"])
    with open(os.path.join(a.run, "run.log"), "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    print(line)
    over = [name for name, used, limit in (("rounds", a.round, budget["max_rounds"] + 1),
                                           ("spawns", spawns, budget["max_agent_spawns"] + 1),
                                           ("wall", wall, budget["max_wall_minutes"] + 1),
                                           ("inner", inner, budget["max_inner_passes"] + 1)) if used >= limit]
    if over:
        print("over: " + ", ".join(over))
    if round_wall is not None and round_wall > budget["max_round_minutes"]:
        # A target, not a valve: the line says which round ran long; the run carries on.
        print("slow: round %d took %d min, target %d" % (a.round, round_wall, budget["max_round_minutes"]))
    return 1 if over else 0


def cmd_summary(a):
    rows = read_rows(os.path.join(a.run, "costs.json"))
    for field in ("stage", "role"):
        totals = {}
        for r in rows:
            t = totals.setdefault(r.get(field, "?"), [0, 0.0, 0])
            t[0] += 1
            m = minutes(r)
            if m is None:
                t[2] += 1
            else:
                t[1] += m
        print("by %s:" % field)
        for name, (count, mins, untimed) in sorted(totals.items(), key=lambda kv: -kv[1][1]):
            print("  %-18s rows %3d  minutes %6.1f%s" % (name, count, mins,
                                                       "  (%d untimed)" % untimed if untimed else ""))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("add", help="append one row and bump status.json costs")
    p.add_argument("--run", required=True)
    p.add_argument("--stage", required=True)
    p.add_argument("--role", required=True)
    p.add_argument("--model", default="inherit")
    p.add_argument("--started", required=True, help="date -u +%%Y-%%m-%%dT%%H:%%M:%%SZ taken before the call")
    p.add_argument("--ended", help="default: now")
    p.add_argument("--same-session", action="store_true", help="not an Agent call; not counted as a spawn")
    p.set_defaults(fn=cmd_add)
    p = sub.add_parser("checkpoint", help="append the checkpoint line to run.log; exit 1 when over a budget")
    p.add_argument("--run", required=True)
    p.add_argument("--round", required=True, type=int)
    p.add_argument("--inner", type=int, help="fix passes this round (default: build/round-N/builder-fix-*.md)")
    p.set_defaults(fn=cmd_checkpoint)
    p = sub.add_parser("summary", help="rows and minutes by stage and by role")
    p.add_argument("--run", required=True)
    p.set_defaults(fn=cmd_summary)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
