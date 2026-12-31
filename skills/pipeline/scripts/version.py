#!/usr/bin/env python3
"""Factory version: print it, and keep a run on the version it started on.

The version is the VERSION file at the root of the checkout these skills are
linked from (`git checkout vX.Y.Z` then `./install.sh` pins one).

    version.py                          print the version, or `unknown`
    version.py check --run <run dir> [--accept]

check stamps status.json.factory_version on a run that has none and prints
one `note:` line with the command that shows the run live in a browser. A run stamped with the same version, or one that differs only
in its patch number, passes (a patch change prints one `note:` line). Any
other change prints `run started on factory A, this is factory B` and exits
3, because a minor release before 1.0, or a major one after, may change what
the run directory holds. --accept restamps the run with this version and
appends `factory version accepted: A -> B` to history[]. Exit 0 ok; 3 version
changed; 2 when an input cannot be read (stdout empty).
"""
import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import spec as speclib  # noqa: E402

SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


def current():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
    try:
        with open(os.path.join(root, "VERSION"), encoding="utf-8") as fh:
            v = fh.read().strip()
    except OSError:
        return "unknown"
    return v if SEMVER.match(v) else "unknown"


def compatible(a, b):
    """Same major, and same minor while the major is 0."""
    ma, mb = SEMVER.match(a), SEMVER.match(b)
    if not ma or not mb:
        return a == b
    if ma.group(1) != mb.group(1):
        return False
    return ma.group(1) != "0" or ma.group(2) == mb.group(2)


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def watch_command(home):
    """The command a person runs in another terminal to follow the runs of this home in a browser."""
    home = os.path.abspath(home)
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.py")
    user = os.path.abspath(os.path.expanduser("~"))
    home, script = ("$HOME" + p[len(user):] if p.startswith(user + os.sep) else p for p in (home, script))
    return 'python3 "%s" --home "%s" --watch --open' % (script, home)


def cmd_check(a):
    spath = os.path.join(a.run, "status.json")
    with open(spath, encoding="utf-8") as fh:
        status = json.load(fh)
    if not isinstance(status, dict):
        raise ValueError("status.json is not a JSON object")
    cur, was = current(), status.get("factory_version")
    lines, write, code = [], False, 0
    if was is None:
        status["factory_version"] = cur
        write = True
        lines.append("note: watch this run live: " + watch_command(os.path.dirname(os.path.abspath(a.run))))
    elif was != cur:
        if a.accept:
            status["factory_version"] = cur
            status.setdefault("history", []).append(
                {"ts": now(), "event": "factory version accepted: %s -> %s" % (was, cur)})
            write = True
        elif compatible(was, cur):
            lines.append("note: run started on factory %s, this is factory %s" % (was, cur))
        else:
            lines.append("run started on factory %s, this is factory %s" % (was, cur))
            code = 3
    if write:
        speclib.write_whole(spath, json.dumps(status, indent=2) + "\n")
    return code, lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("check", help="stamp or compare status.json.factory_version")
    p.add_argument("--run", required=True, help="state directory of the ticket")
    p.add_argument("--accept", action="store_true", help="restamp the run with this version")
    a = ap.parse_args(argv)
    if a.cmd is None:
        print(current())
        return 0
    try:
        code, lines = cmd_check(a)
    except (OSError, UnicodeDecodeError, ValueError) as e:
        print("version.py: cannot read an input: %s" % e, file=sys.stderr)
        return 2
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
