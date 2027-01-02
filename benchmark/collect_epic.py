#!/usr/bin/env python3
"""collect_epic.py <side dir> [--out DIR --ref SHA --ticket NAME] | collect_epic.py state <side dir> | collect_epic.py why <session.json>
| collect_epic.py orphans <side dir> [--max N]

What one epic run left behind (`epic.sh`), as numbers: the whole epic, each
ticket and each session. <side dir> is $BENCH_WORK/<label>. With --out it
writes summary.json, tickets.json and sessions.json to DIR; they hold no
transcript, no path and no branch name.

`state` prints one line that `epic.sh` steers by:

    finished=0|1 running=N heartbeat=N fingerprint=HEX

finished: no shift is open and no run can still move. running: sessions at
work. heartbeat: runs that only `/factory tick` moves on (checks, merge,
lessons). fingerprint changes when a ticket or a pull request does, and when a
run reaches or leaves a stage that the heartbeat moves on.

`why` prints the reason when a session could not start at all (no login, no
such model), and nothing for a session that did some work.

`orphans` prints `KEY STAGE SESSIONS` for each run that no session works on and
that the heartbeat does not move either: it waits for a person (`escalated`) or
its session ended in the middle. `epic.sh` takes those up again, at most until
a ticket has had N sessions.
"""
import glob
import hashlib
import json
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import collect  # noqa: E402
import dispatch  # noqa: E402

HEARTBEAT = ("pr", "nurse", "merge", "sentinel", "learn")
OVER = ("done", "escalated", "stopped", "gated", "incident")


def ticket_files(home):
    """The file tracker's tickets: key -> {summary, status, type, parent, blocks: [keys]}."""
    out = {}
    for path in glob.glob(os.path.join(home, "tickets", "*.md")):
        head = collect.read(path).split("\n---", 1)[0]
        field = lambda name: (re.search(r"^%s:\s*(.*?)\s*(?:#.*)?$" % name, head, re.M) or [None, ""])[1].strip("\"'")
        out[field("key") or os.path.basename(path)[:-3]] = {
            "summary": field("summary"), "status": field("status"), "type": field("type"),
            "parent": None if field("parent") in ("", "null", "~") else field("parent"),
            "labels": re.findall(r"[\w:-]+", field("labels")),
            "blocks": re.findall(r"type:\s*blocks,\s*key:\s*([\w#.-]+)", head)}
    return out


def runs(home):
    out = {}
    for path in glob.glob(os.path.join(home, "*", "status.json")):
        if not os.path.basename(os.path.dirname(path)).startswith("_"):
            out[os.path.basename(os.path.dirname(path))] = collect.load_json(path, {}) or {}
    return out


def pulls(w):
    found = [collect.load_json(p, {}) for p in glob.glob(os.path.join(w, "remote", "*", "*.git", "forge", "pulls", "*.json"))]
    return sorted((p for p in found if p), key=lambda p: p.get("number", 0))


def shifts(home):
    d = os.path.join(home, "_factory")
    return collect.load_json(os.path.join(d, "shift.json")), sorted(glob.glob(os.path.join(d, "shift-*.json")))


def state(w):
    home = os.path.join(w, "home")
    live, closed = shifts(home)
    rs, names = runs(home), dispatch.sessions(w)
    running = sum(1 for n in names if dispatch.alive(w, n))
    stages = {k: (r.get("stage"), r.get("round"), r.get("pending_gate")) for k, r in rs.items()}
    # A run that its own session is building shows as `work`, whatever its stage and round: nothing there is for a tick.
    shown = {k: v if v[0] in HEARTBEAT + OVER else ("work", None, None) for k, v in stages.items()}
    seen = json.dumps([sorted(shown.items()), sorted((k, t["status"]) for k, t in ticket_files(home).items()),
                       [(p.get("number"), p.get("state"), p.get("draft")) for p in pulls(w)],
                       sorted((t.get("key"), t.get("state")) for t in (live or {}).get("tickets", [])), len(closed)], default=str)
    moving = [k for k, (stage, _, _) in stages.items() if stage not in OVER]
    return {"finished": int(bool(rs) and not live and not moving and not running), "running": running,
            "heartbeat": sum(1 for stage, _, _ in stages.values() if stage in HEARTBEAT),
            "fingerprint": hashlib.sha1(seen.encode()).hexdigest()[:12]}


def why(path):
    """Why a session could not start, or "" when it did some work: it ended in an error and cost nothing, or left no result."""
    d = collect.load_json(path, None)
    if not isinstance(d, dict):
        return "it left no result; what it wrote is in %s.err" % path[:-5]
    if d.get("is_error") and not d.get("total_cost_usd"):
        return " ".join(str(d.get("result") or d.get("subtype") or "an error without a message").split())[:400]
    return ""


def orphans(w, most):
    out = []
    for key, r in sorted(runs(os.path.join(w, "home")).items()):
        stage, names = r.get("stage"), dispatch.sessions(w, key)
        if not stage or stage in HEARTBEAT or stage in ("done", "stopped", "gated", "incident"):
            continue
        if (names and dispatch.alive(w, names[-1])) or len(names) >= most:
            continue
        out.append((key, stage, len(names)))
    return out


def times(w, name):
    """(start, end) of a session in seconds since the epoch, from the timer run.sh wrote at its end."""
    path = os.path.join(w, "sessions", name + ".time")
    took = re.search(r"seconds=(\d+)", collect.read(path))
    if not took:
        return None
    end = os.path.getmtime(path)
    return end - int(took.group(1)), end


def collect_epic(w, ref="", ticket=""):
    home, settings = os.path.join(w, "home"), collect.load_json(os.path.join(w, "bench.json"), {}) or {}
    timer = dict(re.findall(r"(\w+)=(\S+)", collect.read(os.path.join(w, "epic.time"))))
    began = float(timer.get("start", 0))
    tickets, rs, prs = ticket_files(home), runs(home), pulls(w)
    epic = next((k for k, t in tickets.items() if t["type"] == "container"), None)
    sessions = []
    for name in sorted(os.path.basename(p)[:-5] for p in glob.glob(os.path.join(w, "sessions", "*.json"))):
        s, span = collect.session(os.path.join(w, "sessions", name + ".json")), times(w, name)
        base = re.sub(r"-\d+$", "", name)
        key = name if name in tickets else base if base in tickets else None
        sessions.append({"name": name, "kind": "plan" if base == "plan" else "tick" if name.startswith("tick-") else "ticket",
                         "ticket": key, "cost_usd": round(s["cost_usd"] or 0, 2), "wall_min": s["wall_min"],
                         "api_min": s["api_min"], "turns": s["turns"], "ok": not s["is_error"],
                         "from_min": round((span[0] - began) / 60, 1) if span and began else None,
                         "to_min": round((span[1] - began) / 60, 1) if span and began else None,
                         "models": {m: round(u["cost"], 2) for m, u in s["models"].items()}})
    # The epic's tickets are its children. Anything else was filed on the way (a follow-up, a decision for a person).
    items = [k for k, t in tickets.items() if t["type"] != "container"]
    planned = [k for k in items if (tickets[k]["parent"] == epic or not epic) and "factory-followup" not in tickets[k]["labels"]]
    again = [line.split() for line in collect.read(os.path.join(w, "taken-up.log")).splitlines() if len(line.split()) == 3]
    rows = []
    for key in sorted(planned, key=lambda k: int(re.findall(r"\d+", k)[-1])):
        t, r, rd = tickets[key], rs.get(key, {}), os.path.join(home, key)
        mine = [s for s in sessions if s["ticket"] == key]
        rounds = collect.rounds(os.path.join(rd, "verification"))
        pr = next((p for p in prs if p.get("number") == (r.get("pr") or {}).get("number")), None)
        rows.append({
            "key": key, "summary": t["summary"], "status": t["status"], "stage": r.get("stage"),
            "blocked_by": sorted(k for k, o in tickets.items() if key in o["blocks"]),
            "size": (r.get("ticket") or {}).get("size"), "light": r.get("light"),
            "claims": len(collect.claims(collect.read(os.path.join(rd, "spec.md")))), "rounds": len(rounds),
            "final_verdict": rounds[-1]["verdict"] if rounds else None,
            "spawns": len(collect.rows(os.path.join(rd, "costs.json"))),
            "sessions": len(mine), "cost_usd": round(sum(s["cost_usd"] for s in mine), 2),
            "taken_up_again": sum(1 for a in again if a[1] == key),
            "waited_for_a_person": sum(1 for a in again if a[1] == key and a[2] == "escalated"),
            "session_min": round(sum(s["wall_min"] for s in mine), 1),
            "from_min": min([s["from_min"] for s in mine if s["from_min"] is not None] or [None]),
            "to_min": max([s["to_min"] for s in mine if s["to_min"] is not None] or [None]),
            "pr": pr.get("state") if pr else None})
    edges = [s for s in sessions if s["kind"] == "ticket" and s["from_min"] is not None]
    at_once = max([sum(1 for o in edges if o["from_min"] <= s["from_min"] < o["to_min"]) for s in edges] or [0])
    count = lambda *status: sum(1 for r in rows if r["status"] in status)
    summary = {
        "ticket": ticket or settings.get("ticket"), "ref": ref or settings.get("ref"), "model": settings.get("model"),
        "role_models": settings.get("role_models") or {}, "parallel": settings.get("parallel"),
        "end": timer.get("end"), "wall_min": round(int(timer.get("seconds", 0)) / 60, 1),
        "cost_usd": round(sum(s["cost_usd"] for s in sessions), 2),
        "api_min": round(sum(s["api_min"] for s in sessions), 1),
        "sessions": len(sessions), "ticks": sum(1 for s in sessions if s["kind"] == "tick"),
        "tick_cost_usd": round(sum(s["cost_usd"] for s in sessions if s["kind"] == "tick"), 2),
        "epic": bool(epic), "tickets": len(rows), "followups": len(items) - len(rows), "done": count("done"),
        "runs_done": sum(1 for r in rows if r["stage"] == "done"), "open": len(rows) - count("done", "cancelled"),
        "escalated": sum(1 for r in rows if r["stage"] == "escalated"), "gated": sum(1 for r in rows if r["stage"] == "gated"),
        "never_started": sum(1 for r in rows if r["stage"] is None),
        "taken_up_again": len(again), "waited_for_a_person": sum(1 for a in again if a[2] == "escalated"),
        "pull_requests": len(prs), "merged": sum(1 for p in prs if p.get("state") == "merged"),
        "most_at_once": at_once, "claims": sum(r["claims"] for r in rows), "rounds": sum(r["rounds"] for r in rows),
        "spawns": sum(r["spawns"] for r in rows)}
    return {"summary": [summary], "tickets": rows, "sessions": sessions}


def main():
    import argparse
    if len(sys.argv) > 1 and sys.argv[1] == "state":
        if len(sys.argv) != 3:
            print("usage: collect_epic.py state <side dir>", file=sys.stderr)
            return 2
        print(" ".join("%s=%s" % kv for kv in state(os.path.realpath(sys.argv[2])).items()))
        return 0
    if len(sys.argv) in (3, 5) and sys.argv[1] == "orphans":
        most = int(sys.argv[4]) if len(sys.argv) == 5 and sys.argv[3] == "--max" else 4
        for row in orphans(os.path.realpath(sys.argv[2]), most):
            print("%s %s %d" % row)
        return 0
    if len(sys.argv) == 3 and sys.argv[1] == "why":
        print(why(sys.argv[2]))
        return 0
    ap = argparse.ArgumentParser(prog="collect_epic.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("work")
    ap.add_argument("--out")
    ap.add_argument("--ref", default="")
    ap.add_argument("--ticket", default="")
    a = ap.parse_args()
    data = collect_epic(os.path.realpath(a.work), a.ref, a.ticket)
    print(json.dumps(data["summary"][0], indent=1))
    if a.out:
        os.makedirs(a.out, exist_ok=True)
        for name, rows in data.items():
            with open(os.path.join(a.out, name + ".json"), "w", encoding="utf-8") as fh:
                json.dump(rows, fh, indent=1)
                fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
