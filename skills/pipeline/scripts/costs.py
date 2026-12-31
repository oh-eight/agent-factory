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

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import decisions as decisionlib  # noqa: E402

BUDGET = {"max_rounds": 5, "max_inner_passes": 3, "max_agent_spawns": 60, "max_wall_minutes": 240,
          "max_round_minutes": 60, "max_cost_usd": 0}
# Active minutes by ticket size when neither config.json nor this run sets max_wall_minutes.
SIZE_MINUTES = {"S": 40, "M": 60, "L": 90, "XL": 120}
ISOLATIONS = ("subagent", "subsession", "same-session")


def resolve_isolation(a):
    if getattr(a, "isolation", None) in ISOLATIONS:
        return a.isolation
    if getattr(a, "same_session", False):
        return "same-session"
    if getattr(a, "subsession", False):
        return "subsession"
    return "subagent"


def is_isolated_spawn(row):
    iso = row.get("isolation")
    if iso is None:
        return True
    return iso in ("subagent", "subsession")


def find_factory_home(run):
    parent = os.path.dirname(os.path.abspath(run))
    if os.path.basename(parent) in ("_epics", "_drafts"):
        return os.path.dirname(parent)
    return parent


def effective_budget(status, config, strict=False):
    """The limits of this run: the defaults (time by ticket size), config.json, then status.json.budget up to twice that.

    `strict` raises ValueError on a value that is not a limit; otherwise such a value is ignored.
    """
    layers = []
    for name, doc in (("config.json", config), ("status.json", status)):
        raw = doc.get("budget") if isinstance(doc, dict) else None
        if raw is not None and not isinstance(raw, dict):
            if strict:
                raise ValueError("%s: budget is not an object or null" % name)
            raw = None
        layer = {}
        for key, value in (raw or {}).items():
            if key not in BUDGET or value is None:
                continue
            number = isinstance(value, (int, float)) and not isinstance(value, bool)
            if key == "max_cost_usd":
                ok, want = number and 0 <= value < float("inf"), "a number >= 0"
            else:
                ok, want = number and 1 <= value < float("inf") and value == int(value), "an integer >= 1"
            if ok:
                layer[key] = value if key == "max_cost_usd" else int(value)
            elif strict and key != "max_round_minutes":  # a target, never a valve
                raise ValueError("%s: budget.%s is not %s" % (name, key, want))
        layers.append(layer)
    out = dict(BUDGET)
    ticket = status.get("ticket") if isinstance(status, dict) else None
    size = str((ticket if isinstance(ticket, dict) else {}).get("size") or "").strip().upper()
    out["max_wall_minutes"] = SIZE_MINUTES.get(size, out["max_wall_minutes"])
    out.update(layers[0])
    for key, value in layers[1].items():
        # A person who asks for more time than a small ticket gets by default is held to the general limit.
        out[key] = min(value, 2 * layers[0].get(key, BUDGET[key]))
    return out


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def when(text):
    if not text or not isinstance(text, str):
        return None
    s = text.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    m = re.match(
        r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.(\d+))?(?:([+-]\d{2}):?(\d{2}))?$",
        s,
    )
    if not m:
        return None
    try:
        dt = datetime.datetime.strptime("%sT%s" % (m.group(1), m.group(2)), "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    if m.group(3):
        dt = dt.replace(microsecond=int((m.group(3) + "000000")[:6]))
    if m.group(4) and m.group(5):
        sign = -1 if m.group(4).startswith("-") else 1
        offset_mins = sign * (int(m.group(4)[1:]) * 60 + int(m.group(5)))
        dt = dt - datetime.timedelta(minutes=offset_mins)
    return dt


def read_rows(path):
    """Rows of costs.json, whether it holds an array, one object per line, or both."""
    if not path or not os.path.isfile(path):
        return []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return []
    rows, dec, i = [], json.JSONDecoder(), 0
    while i < len(text):
        if text[i] in " \t\r\n,[]":
            i += 1
            continue
        try:
            value, i = dec.raw_decode(text, i)
        except ValueError:
            nl = text.find("\n", i)
            i = (nl + 1) if nl != -1 else len(text)
            continue
        rows += [r for r in (value if isinstance(value, list) else [value]) if isinstance(r, dict)]
    return rows


def write_whole(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def append_line(path, line):
    existing = ""
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                existing = fh.read()
        except OSError:
            existing = ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    write_whole(path, existing + line + "\n")


def write_rows(path, rows):
    write_whole(path, "[\n" + ",\n".join(" " + json.dumps(r) for r in rows) + "\n]\n")


def load(path, default):
    if not path or not os.path.isfile(path):
        return default
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            val = json.load(fh)
        return val if val is not None else default
    except (OSError, ValueError):
        return default


def minutes(row):
    a, b = when(row.get("started")), when(row.get("ended"))
    return (b - a).total_seconds() / 60.0 if a and b else None


def cmd_add(a):
    path = os.path.join(a.run, "costs.json")
    rows = read_rows(path)
    isolation = resolve_isolation(a)
    row = {"stage": a.stage, "role": a.role, "model": a.model,
           "isolation": isolation,
           "started": a.started, "ended": a.ended or now()}
    if a.cost_usd is not None:
        row["cost_usd"] = round(float(a.cost_usd), 6)
    if a.tokens_in is not None:
        row["tokens_in"] = int(a.tokens_in)
    if a.tokens_out is not None:
        row["tokens_out"] = int(a.tokens_out)
    rows.append(row)
    os.makedirs(a.run, exist_ok=True)
    write_rows(path, rows)
    spath = os.path.join(a.run, "status.json")
    status = load(spath, None)
    if isinstance(status, dict):
        costs = status.setdefault("costs", {})
        if isolation in ("subagent", "subsession"):
            costs["spawns"] = int(costs.get("spawns", 0)) + 1
        by = costs.setdefault("by_stage", {})
        by[a.stage] = int(by.get(a.stage, 0)) + 1
        by_iso = costs.setdefault("by_isolation", {})
        by_iso[isolation] = int(by_iso.get(isolation, 0)) + 1
        if a.cost_usd is not None or "cost_usd" in costs:
            costs["cost_usd"] = round(float(costs.get("cost_usd", 0.0) or 0.0) + float(a.cost_usd or 0.0), 6)
        if a.tokens_in is not None or "tokens_in" in costs:
            costs["tokens_in"] = int(costs.get("tokens_in", 0) or 0) + int(a.tokens_in or 0)
        if a.tokens_out is not None or "tokens_out" in costs:
            costs["tokens_out"] = int(costs.get("tokens_out", 0) or 0) + int(a.tokens_out or 0)
        write_whole(spath, json.dumps(status, indent=2) + "\n")
    print(json.dumps(row))
    if isinstance(status, dict):  # a role came back: ask for the decisions it owed
        for line in decisionlib.follow_up(a.run, status, at=a.stage, role=a.role):
            print(line, file=sys.stderr)
    return 0


# A run.log line in one of these stages means the run now waits for a person, until a line of another stage (a
# resume, a stage start) or an agent row shows it working again. Without this a run answered a week after it
# escalated is over every budget the moment it resumes.
WAITING = ("escalated", "gated", "stopped", "incident")
NEUTRAL = ("checkpoint", "costs")  # written while waiting as well; changes nothing


def wall_minutes(run, rows, since=None):
    """Minutes from the first event (or `since`) to now, less the time the run spent waiting for a person."""
    points = []  # (time, "wait" | "work" | None), in file order for equal times
    log = os.path.join(run, "run.log")
    if os.path.isfile(log):
        try:
            with open(log, encoding="utf-8", errors="replace") as fh:
                log_lines = fh.readlines()
        except OSError:
            log_lines = []
        for line in log_lines:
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
    elif not any(k == "work" for _t, k in points):
        return 0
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


def lifetime_totals(run, rows, costs_obj):
    row_spawns = sum(1 for r in rows if is_isolated_spawn(r))
    spawns = max(int(costs_obj.get("spawns", 0) or 0), row_spawns)
    wall = max(wall_minutes(run, rows), int(costs_obj.get("wall_minutes", 0) or 0))
    row_cost = round(sum(float(r.get("cost_usd", 0.0) or 0.0) for r in rows), 6)
    raw_scost = costs_obj.get("cost_usd")
    cost_usd = round(max(float(raw_scost or 0.0), row_cost), 6) if raw_scost is not None else row_cost
    return spawns, wall, cost_usd


FIRST_FIX = 2  # times the minutes a run may use until its first verification, and the fix of a high finding there


def spent(run, round_n, status=None, config=None, minutes=1):
    """The limits after which no fix round starts for less than a high-stakes finding: rounds, time, agents.

    `minutes` multiplies the time limit."""
    status = load(os.path.join(run, "status.json"), {}) if status is None else status
    config = load(os.path.join(find_factory_home(run), "config.json"), {}) if config is None else config
    budget, c = effective_budget(status, config), status.get("costs") or {}
    rows = read_rows(os.path.join(run, "costs.json"))
    spawns, wall, _cost = lifetime_totals(run, rows, c)
    out = []
    for name, used, limit in (
            ("rounds", round_n - int(c.get("baseline_rounds") or 0), budget["max_rounds"]),
            ("minutes", wall - int(c.get("baseline_wall_minutes") or 0), budget["max_wall_minutes"] * minutes),
            ("agents", spawns - int(c.get("baseline_spawns") or 0), budget["max_agent_spawns"])):
        if used >= limit:
            out.append("%s %d/%d" % (name, used, limit))
    return out


ROUND_START = r"^(\S+) (?:(?:prepare|spec) start round=%d\b|verify round %d start\b)"


def round_start(run, n):
    """When round n started: its first prepare, spec or verify start line in run.log, or None."""
    log = os.path.join(run, "run.log")
    if not os.path.isfile(log):
        return None
    try:
        with open(log, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = re.match(ROUND_START % (n, n), line)
                if m:
                    return when(m.group(1))
    except OSError:
        return None
    return None


def inner_passes(run, n):
    """Fix and consolidation passes of round n: builder-fix-k.md and builder-consolidate*.md."""
    b = os.path.join(run, "build", "round-%d" % n)
    names = os.listdir(b) if os.path.isdir(b) else []
    return sum(
        1 for f in names
        if re.match(r"^(?:builder-fix-\d+|builder-consolidate(?:-\d+)?)\.md$", f)
    )


def cmd_checkpoint(a):
    rows = read_rows(os.path.join(a.run, "costs.json"))
    spath = os.path.join(a.run, "status.json")
    status = load(spath, {})
    budget = effective_budget(status, load(os.path.join(find_factory_home(a.run), "config.json"), {}))
    costs_obj = status.get("costs", {}) if status else {}
    spawns, wall, cost_usd = lifetime_totals(a.run, rows, costs_obj)
    base_rounds = int(costs_obj.get("baseline_rounds", 0) or 0)
    base_spawns = int(costs_obj.get("baseline_spawns", 0) or 0)
    base_wall = int(costs_obj.get("baseline_wall_minutes", 0) or 0)
    base_cost = float(costs_obj.get("baseline_cost_usd", 0.0) or 0.0)

    eff_rounds = max(0, a.round - base_rounds)
    eff_spawns = max(0, spawns - base_spawns)
    eff_wall = max(0, wall - base_wall)
    eff_cost_usd = round(max(0.0, cost_usd - base_cost), 6)

    inner = a.inner if a.inner is not None else inner_passes(a.run, a.round)
    start = round_start(a.run, a.round)
    round_wall = wall_minutes(a.run, rows, start) if start else None
    if status:
        sc = status.setdefault("costs", {})
        sc["wall_minutes"] = wall
        if cost_usd > 0 or "cost_usd" in sc:
            sc["cost_usd"] = cost_usd
        write_whole(spath, json.dumps(status, indent=2) + "\n")
    max_cost = float(budget.get("max_cost_usd", 0) or 0.0)
    line = "%s checkpoint round=%d spawns=%d/%d wall=%d/%dmin inner=%d/%d" % (
        now(), a.round, eff_spawns, budget["max_agent_spawns"], eff_wall, budget["max_wall_minutes"],
        inner, budget["max_inner_passes"])
    if round_wall is not None:
        line += " round_wall=%d/%dmin" % (round_wall, budget["max_round_minutes"])
    if max_cost > 0:
        line += " cost=$%.2f/$%.2f" % (eff_cost_usd, max_cost)
    elif cost_usd > 0:
        line += " cost=$%.2f" % eff_cost_usd
    os.makedirs(a.run, exist_ok=True)
    append_line(os.path.join(a.run, "run.log"), line)
    print(line)
    over = [name for name, used, limit in (("rounds", eff_rounds, budget["max_rounds"] + 1),
                                           ("spawns", eff_spawns, budget["max_agent_spawns"] + 1),
                                           ("wall", eff_wall, budget["max_wall_minutes"] + 1),
                                           ("inner", inner, budget["max_inner_passes"] + 1)) if used >= limit]
    if max_cost > 0 and round(cost_usd - base_cost, 6) > round(max_cost, 6):
        over.append("cost_usd")
    if over:
        print("over: " + ", ".join(over))
    if round_wall is not None and round_wall > budget["max_round_minutes"]:
        # A target, not a valve: the line says which round ran long; the run carries on.
        print("slow: round %d took %d min, target %d" % (a.round, round_wall, budget["max_round_minutes"]))
    return 1 if over else 0


def cmd_rebase(a):
    os.makedirs(a.run, exist_ok=True)
    rows = read_rows(os.path.join(a.run, "costs.json"))
    spath = os.path.join(a.run, "status.json")
    status = load(spath, {})
    costs = status.setdefault("costs", {})
    spawns, wall, cost_usd = lifetime_totals(a.run, rows, costs)
    base_round = int(a.round) if a.round is not None else int(status.get("round", 0) or 0)
    costs["spawns"] = spawns
    costs.setdefault("by_stage", {})
    costs["wall_minutes"] = wall
    if cost_usd > 0 or "cost_usd" in costs:
        costs["cost_usd"] = cost_usd
    costs["baseline_spawns"] = spawns
    costs["baseline_wall_minutes"] = wall
    costs["baseline_cost_usd"] = cost_usd
    costs["baseline_rounds"] = base_round
    write_whole(spath, json.dumps(status, indent=2) + "\n")
    line = "%s costs rebased spawns=%d wall=%dmin cost=$%.2f round=%d" % (
        now(), spawns, wall, cost_usd, base_round)
    append_line(os.path.join(a.run, "run.log"), line)
    print(json.dumps({
        "baseline_spawns": spawns,
        "baseline_wall_minutes": wall,
        "baseline_cost_usd": cost_usd,
        "baseline_rounds": base_round,
    }))
    return 0


def cmd_summary(a):
    rows = read_rows(os.path.join(a.run, "costs.json"))
    status = load(os.path.join(a.run, "status.json"), {})
    costs_obj = status.get("costs", {}) if isinstance(status, dict) else {}
    has_tokens = (
        any(r.get("tokens_in") is not None or r.get("tokens_out") is not None for r in rows)
        or "tokens_in" in costs_obj
        or "tokens_out" in costs_obj
    )
    for field in ("stage", "role", "isolation"):
        totals = {}
        for r in rows:
            name_key = (r.get("isolation") or "subagent") if field == "isolation" else r.get(field, "?")
            t = totals.setdefault(name_key, [0, 0.0, 0, 0.0, 0, 0])
            t[0] += 1
            m = minutes(r)
            if m is None:
                t[2] += 1
            else:
                t[1] += m
            t[3] += float(r.get("cost_usd", 0.0) or 0.0)
            t[4] += int(r.get("tokens_in", 0) or 0)
            t[5] += int(r.get("tokens_out", 0) or 0)
        print("by %s:" % field)
        for name, (count, mins, untimed, usd, tok_in, tok_out) in sorted(totals.items(), key=lambda kv: -kv[1][1]):
            line = "  %-18s rows %3d  minutes %6.1f  cost $%.2f" % (name, count, mins, usd)
            if has_tokens:
                line += "  tokens %d in / %d out" % (tok_in, tok_out)
            if untimed:
                line += "  (%d untimed)" % untimed
            print(line)
    spawns, wall, cost_usd = lifetime_totals(a.run, rows, costs_obj)
    total_mins = sum(m for m in (minutes(r) for r in rows) if m is not None)
    total_in = max(int(costs_obj.get("tokens_in", 0) or 0), sum(int(r.get("tokens_in", 0) or 0) for r in rows))
    total_out = max(int(costs_obj.get("tokens_out", 0) or 0), sum(int(r.get("tokens_out", 0) or 0) for r in rows))
    tline = "total: rows %d  minutes %.1f  cost $%.2f" % (len(rows), total_mins, cost_usd)
    if has_tokens:
        tline += "  tokens %d in / %d out" % (total_in, total_out)
    if any(costs_obj.get(k) for k in ("baseline_spawns", "baseline_wall_minutes", "baseline_cost_usd", "baseline_rounds")):
        win_spawns = max(0, spawns - int(costs_obj.get("baseline_spawns", 0) or 0))
        win_wall = max(0, wall - int(costs_obj.get("baseline_wall_minutes", 0) or 0))
        win_cost = round(max(0.0, cost_usd - float(costs_obj.get("baseline_cost_usd", 0.0) or 0.0)), 6)
        tline += "  (window: spawns %d  wall %dmin  cost $%.2f)" % (win_spawns, win_wall, win_cost)
    print(tline)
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
    p.add_argument("--isolation", choices=ISOLATIONS, default=None,
                   help="isolation tier (subagent, subsession, or same-session)")
    p.add_argument("--subsession", action="store_true",
                   help="child session spawn (session.spawn); counted as a spawn")
    p.add_argument("--same-session", action="store_true", help="not an Agent call; not counted as a spawn")
    p.add_argument("--cost-usd", type=float, help="USD spend for this invocation")
    p.add_argument("--tokens-in", type=int, help="input token count")
    p.add_argument("--tokens-out", type=int, help="output token count")
    p.set_defaults(fn=cmd_add)
    p = sub.add_parser("checkpoint", help="append the checkpoint line to run.log; exit 1 when over a budget")
    p.add_argument("--run", required=True)
    p.add_argument("--round", required=True, type=int)
    p.add_argument("--inner", type=int, help="fix passes this round (default: build/round-N/builder-fix-*.md)")
    p.set_defaults(fn=cmd_checkpoint)
    p = sub.add_parser("rebase", help="snapshot current lifetime costs as the baseline for a resumed budget window")
    p.add_argument("--run", required=True)
    p.add_argument("--round", type=int, help="baseline round number (default: status.json.round)")
    p.set_defaults(fn=cmd_rebase)
    p = sub.add_parser("summary", help="rows, minutes, USD spend and tokens by stage, role and isolation")
    p.add_argument("--run", required=True)
    p.set_defaults(fn=cmd_summary)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
