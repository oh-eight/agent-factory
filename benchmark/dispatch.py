#!/usr/bin/env python3
"""dispatch.py --work DIR <command>: one headless session per ticket, for a benchmark of an epic.

The factory's dispatcher hands each ticket of an epic to its own session
(`dispatch` in the profile). In a benchmark that session is `run.sh` in a
clone of the origin under DIR/work/<ticket>, started in the background so
several tickets run at once. DIR is one side of a run: $BENCH_WORK/<label>.

    spawn <ticket> <prompt>    start it, print the handle (the ticket key)
    status <handle>            running | idle: ... | ended: ... | unknown: ...
    stop <handle>              end a running session
    stop-all                   end every running session
    wait [--timeout SECONDS]   return when a session that was running has ended
    list                       every ticket session: name, state, cost
    spent                      US dollars of all sessions that have ended

`idle` is a session that finished its turn while its run waits for the
heartbeat (checks, merge); the run is not over. `spawn` starts nothing once
the sessions so far cost more than `total_budget` in DIR/bench.json. Exit 1:
refused. Exit 2: wrong use.
"""
import argparse
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
WAITS = ("nurse", "merge", "sentinel", "learn")


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def sessions(w, ticket=None):
    """Session names, oldest first: <ticket>, <ticket>-2, ... A name has a .pid from its start and a .time at its end."""
    names = [os.path.basename(p)[:-4] for p in glob.glob(os.path.join(w, "sessions", "*.pid"))]
    if ticket:
        names = [n for n in names if n == ticket or re.match(re.escape(ticket) + r"-\d+$", n)]
    return sorted(names, key=lambda n: os.path.getmtime(os.path.join(w, "sessions", n + ".pid")))


def alive(w, name):
    if os.path.exists(os.path.join(w, "sessions", name + ".time")):
        return False
    try:
        os.kill(int(read(os.path.join(w, "sessions", name + ".pid")).strip()), 0)
        return True
    except (ValueError, OSError):
        return False


def cost(w, name):
    return (load(os.path.join(w, "sessions", name + ".json"), {}) or {}).get("total_cost_usd") or 0


def spent(w):
    """US dollars of every session that has ended: planning, tickets and ticks."""
    return sum(cost(w, os.path.basename(p)[:-5]) for p in glob.glob(os.path.join(w, "sessions", "*.json")))


def status(w, ticket):
    names = sessions(w, ticket)
    if not names:
        return "unknown: no session was started for %s" % ticket
    if alive(w, names[-1]):
        return "running"
    stage = (load(os.path.join(w, "home", ticket, "status.json"), {}) or {}).get("stage")
    if stage == "done":
        return "ended: the run is done"
    if stage in WAITS:
        return "idle: the session finished its turn; the run is at stage %s and goes on with the heartbeat" % stage
    code = re.search(r"exit=(\d+)", read(os.path.join(w, "sessions", names[-1] + ".time")))
    return "ended: the session stopped with the run at stage %s (exit %s)" % (stage or "unknown", code.group(1) if code else "unknown")


def spawn(w, ticket, prompt):
    names = sessions(w, ticket)
    if names and alive(w, names[-1]):
        return ticket
    settings = load(os.path.join(w, "bench.json"), {}) or {}
    limit = settings.get("total_budget")
    if limit is not None and spent(w) >= limit:
        print("dispatch.py: the sessions so far cost %.2f of %s US dollars; not starting %s" % (spent(w), limit, ticket), file=sys.stderr)
        sys.exit(1)
    toy, clone = os.path.join(w, "toy"), os.path.join(w, "work", ticket)
    if not os.path.isdir(clone):
        origin = subprocess.run(["git", "-C", toy, "remote", "get-url", "origin"], check=True, stdout=subprocess.PIPE,
                                universal_newlines=True).stdout.strip()
        subprocess.run(["git", "clone", "-q", origin, clone], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        for key, value in (("user.name", "factory bench"), ("user.email", "bench@example.invalid")):
            subprocess.run(["git", "-C", clone, "config", key, value], check=True)
        os.makedirs(os.path.join(clone, ".claude", "skills"))
        for skill in sorted(glob.glob(os.path.join(w, "factory", "skills", "*", ""))):
            os.symlink(skill.rstrip(os.sep), os.path.join(clone, ".claude", "skills", os.path.basename(skill.rstrip(os.sep))))
        with open(os.path.join(clone, ".git", "info", "exclude"), "a", encoding="utf-8") as fh:
            fh.write(".claude/\n")
    name = ticket if not names else "%s-%d" % (ticket, len(names) + 1)
    os.makedirs(os.path.join(w, "sessions"), exist_ok=True)
    env = dict(os.environ, BENCH_WORK=os.path.dirname(w), BENCH_DIR=os.path.join("work", ticket))
    if settings.get("model"):
        env["BENCH_MODEL"] = settings["model"]
    with open(os.path.join(w, "sessions", name + ".log"), "w") as log:
        p = subprocess.Popen(["bash", os.path.join(HERE, "run.sh"), os.path.basename(w), str(settings.get("ticket_budget", 60)),
                              prompt, os.path.join("sessions", name)],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
    with open(os.path.join(w, "sessions", name + ".pid"), "w") as fh:
        fh.write("%d\n" % p.pid)
    return ticket


def stop(w, ticket=None):
    for name in sessions(w, ticket):
        if alive(w, name):
            os.killpg(int(read(os.path.join(w, "sessions", name + ".pid")).strip()), signal.SIGTERM)
            with open(os.path.join(w, "sessions", name + ".time"), "w") as fh:
                fh.write("exit=143 seconds=0 stopped\n")


def wait(w, timeout):
    running = [n for n in sessions(w) if alive(w, n)]
    end = time.time() + timeout
    while running and all(alive(w, n) for n in running) and time.time() < end:
        time.sleep(1)
    return [n for n in running if not alive(w, n)]


def main():
    ap = argparse.ArgumentParser(prog="dispatch.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--work", required=True)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("spawn")
    p.add_argument("ticket")
    p.add_argument("prompt", nargs="+")
    for name in ("status", "stop"):
        sub.add_parser(name).add_argument("ticket")
    sub.add_parser("wait").add_argument("--timeout", type=float, default=900)
    for name in ("list", "spent", "stop-all"):
        sub.add_parser(name)
    a = ap.parse_args()
    w = os.path.realpath(a.work)
    if getattr(a, "ticket", None) and not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.#-]*$", a.ticket):
        print("dispatch.py: not a ticket key: %s" % a.ticket, file=sys.stderr)
        return 2
    if not os.path.isdir(os.path.join(w, "toy")):
        print("dispatch.py: %s is not one side of a benchmark run (no toy/)" % w, file=sys.stderr)
        return 2
    if a.command == "spawn":
        print(spawn(w, a.ticket, " ".join(a.prompt)))
    elif a.command == "status":
        print(status(w, a.ticket))
    elif a.command == "stop":
        stop(w, a.ticket)
    elif a.command == "wait":
        print(" ".join(wait(w, a.timeout)))
    elif a.command == "spent":
        print("%.2f" % spent(w))
    elif a.command == "stop-all":
        stop(w)
    else:
        for n in sessions(w):
            print("%s\t%s\t%.2f" % (n, "running" if alive(w, n) else "ended", cost(w, n)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
