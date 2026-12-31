#!/usr/bin/env python3
"""Decision ledger: what was decided in a run, by whom, why, and how to change it.

One JSON object per line in <run dir>/decisions.jsonl; the same file directly
under $FACTORY_HOME holds what bootstrap and config decided. Lines are only
appended: a reversal is a new line whose `supersedes` names the old one.
Parallel builders may append at once (the file is locked while a line is
written). Fields: pipeline/references/state-schema.md ("decisions.jsonl").

    decisions.py add  --run <dir> --by agent --role builder --question Q --choice C
                      [--alt A]... [--why W] [--change CMD] [--assumed] [--ref R]
                      [--supersedes D3] [--stage S] [--round N]
    decisions.py list --run <dir> [--stage S] [--active] [--json]
    decisions.py validate --run <dir>

--home <dir> in place of --run writes the home-level file. --stage and --round
default to those in status.json. `add` prints the id; adding a decision that
already stands prints its id and writes nothing, so a stage can be re-run.
Exit 0; `validate` exits 1 with one line per problem; exit 2 on a bad argument
or an unwritable file (nothing written). No other script stops on a failure here.
"""
import argparse
import datetime
import json
import os
import re
import sys

try:
    import fcntl
except ImportError:  # not a POSIX system: appends are single writes, without a lock
    fcntl = None

NAME = "decisions.jsonl"
BY = ("human", "default", "agent", "script")
STAGES = ("config", "intake", "refine", "prepare", "spec", "verify", "pr", "nurse", "gated", "merge",
          "sentinel", "incident", "learn", "done", "escalated", "stopped")
TEXT_FIELDS = ("role", "question", "choice", "why", "change", "ref", "supersedes")
MAX_TEXT = 1000
ID_RE = re.compile(r'"id"\s*:\s*"D(\d+)"')


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def path_of(where):
    return os.path.join(where, NAME)


def clean(val):
    """One line of text that can always be written as UTF-8."""
    return " ".join(str(val).split()).encode("utf-8", "replace").decode("utf-8")


def _text(val):
    if val is None or isinstance(val, (dict, list)):
        return None
    return clean(val) or None


def _row(raw, line_no):
    """A parsed line with every field present and of its type, or None when it decides nothing."""
    if not isinstance(raw, dict):
        return None
    row = {k: _text(raw.get(k)) for k in TEXT_FIELDS}
    if not row["question"] or not row["choice"]:
        return None
    rnd = raw.get("round")
    alts = raw.get("alternatives")
    by = _text(raw.get("by"))
    row.update({
        "id": _text(raw.get("id")) or "L%d" % line_no,
        "ts": _text(raw.get("ts")) or "",
        "stage": _text(raw.get("stage")) or "",
        "round": rnd if isinstance(rnd, int) and not isinstance(rnd, bool) else None,
        "by": by if by in BY else "agent",
        "alternatives": [t for t in map(_text, alts if isinstance(alts, list) else [alts]) if t],
        "assumed": raw.get("assumed") is True,
        "superseded_by": None,
    })
    return row


def parse(text):
    """(rows, problems): every usable decision in file order, and one message per damaged line.

    `superseded_by` is filled in from later lines; a `supersedes` that names
    no earlier line is a problem and changes nothing.
    """
    rows, problems, by_id = [], [], {}
    for n, line in enumerate(text.split("\n"), 1):  # not splitlines(): U+2028 is legal inside JSON strings
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except (ValueError, RecursionError):
            problems.append("line %d: not JSON" % n)
            continue
        row = _row(raw, n)
        if row is None:
            problems.append("line %d: not a decision (needs question and choice)" % n)
            continue
        problems += ["line %d: %s" % (n, p) for p in _shape_problems(raw)]
        old = row["supersedes"]
        if old:
            if old in by_id:
                by_id[old]["superseded_by"] = row["id"]
            else:
                problems.append("line %d: supersedes %s, which is not an earlier decision" % (n, old))
        if row["id"] in by_id:
            problems.append("line %d: id %s is used twice" % (n, row["id"]))
        by_id[row["id"]] = row
        rows.append(row)
    return rows, problems


def _shape_problems(raw):
    out = []
    if not isinstance(raw.get("id"), str) or not re.match(r"^D\d+$", raw["id"]):
        out.append("id is not D<n>")
    if not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", str(raw.get("ts"))):
        out.append("ts is not YYYY-MM-DDTHH:MM:SSZ")
    if raw.get("stage") not in STAGES:
        out.append("stage %r is not one of %s" % (raw.get("stage"), ", ".join(STAGES)))
    if raw.get("by") not in BY:
        out.append("by %r is not one of %s" % (raw.get("by"), ", ".join(BY)))
    elif raw["by"] in ("agent", "script") and not raw.get("role"):
        out.append("by %s needs a role" % raw["by"])
    return out


def read(where):
    """(rows, problems) of the ledger in directory `where`; ([], []) when there is none."""
    try:
        with open(path_of(where), encoding="utf-8", errors="replace") as fh:
            return parse(fh.read())
    except OSError as e:
        return [], ([] if isinstance(e, FileNotFoundError) else ["cannot read %s: %s" % (NAME, e.strerror)])


def _same(a, b):
    return (a or "").casefold() == (b or "").casefold()


def append(where, stage, by, question, choice, role=None, round_n=None, alternatives=(), why=None,
           change=None, assumed=False, ref=None, supersedes=None, replace=False, ts=None):
    """(id, added): write one decision, or return the standing one that already says this.

    replace=True also supersedes the standing decision on the same question and
    ref, for a caller that decides the same thing again. Raises ValueError.
    """
    row = {"id": None, "ts": ts or now(), "stage": stage, "round": round_n, "by": by, "role": role,
           "question": question, "choice": choice, "alternatives": list(alternatives or ()), "why": why,
           "change": change, "assumed": bool(assumed), "ref": ref, "supersedes": supersedes}
    for k in TEXT_FIELDS:
        row[k] = clean(row[k]) or None if row[k] is not None else None
    row["alternatives"] = [t for t in map(clean, row["alternatives"]) if t]
    for k in ("question", "choice"):
        if not row[k]:
            raise ValueError("%s is empty" % k)
    for k in TEXT_FIELDS:
        if row[k] and len(row[k]) > MAX_TEXT:
            raise ValueError("%s is %d characters long (limit %d); keep it to a sentence" % (k, len(row[k]), MAX_TEXT))
    if round_n is not None and (not isinstance(round_n, int) or round_n < 1):
        raise ValueError("round must be 1 or more")
    bad = [p for p in _shape_problems(dict(row, id="D1")) if p]
    if bad:
        raise ValueError(bad[0])
    if not os.path.isdir(where):
        raise ValueError("no such directory: %s" % where)
    with open(path_of(where), "ab+") as fh:
        if fcntl is not None:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)  # released when the file closes
            except OSError:
                pass  # a filesystem without locks
        fh.seek(0)
        text = fh.read().decode("utf-8", "replace")
        rows, _ = parse(text)
        standing = [r for r in rows if not r["superseded_by"]]
        for r in standing:
            if all(_same(r[k], row[k]) for k in ("question", "choice", "by", "role", "ref")):
                return r["id"], False
        if row["supersedes"]:
            old = next((r for r in rows if r["id"] == row["supersedes"]), None)
            if old is None:
                raise ValueError("supersedes %s: no such decision in %s" % (row["supersedes"], NAME))
            if old["superseded_by"]:
                raise ValueError("%s was already superseded by %s; name that one" % (old["id"], old["superseded_by"]))
        elif replace:
            olds = [r for r in standing if _same(r["question"], row["question"]) and _same(r["ref"], row["ref"])]
            row["supersedes"] = olds[-1]["id"] if olds else None
        # A damaged line still uses up its number, so an id is never given twice.
        row["id"] = "D%d" % (max([int(m) for m in ID_RE.findall(text)] + [len(rows)]) + 1)
        line = json.dumps(row, ensure_ascii=False) + "\n"
        if text and not text.endswith("\n"):
            line = "\n" + line  # the last writer was cut off mid-line
        fh.write(line.encode("utf-8"))
    return row["id"], True


def log(where, *args, **kw):
    """append() for the other scripts: cut long text, never raise, say what went wrong on stderr."""
    try:
        for k in ("why", "choice", "question"):
            if isinstance(kw.get(k), str) and len(kw[k]) > 600:
                kw[k] = kw[k][:597] + "..."
        r = kw.get("round_n")
        kw["round_n"] = r if isinstance(r, int) and not isinstance(r, bool) and r > 0 else None
        return append(where, *args, **kw)[0]
    except Exception as e:  # the ledger is a record; losing a line must not stop a run
        print("decisions.py: not recorded: %s" % e, file=sys.stderr)
        return None


def load_status(where):
    try:
        with open(os.path.join(where, "status.json"), encoding="utf-8", errors="replace") as fh:
            val = json.load(fh)
        return val if isinstance(val, dict) else {}
    except (OSError, ValueError):
        return {}


def cmd_add(a, where):
    stage, round_n = a.stage, a.round
    if a.home:
        stage = stage or "config"
    else:
        status = load_status(where)
        stage = stage or status.get("stage") or "intake"
        if round_n is None:
            r = status.get("round")
            round_n = r if isinstance(r, int) and not isinstance(r, bool) and r >= 1 else 1
    did, added = append(where, stage, a.by, a.question, a.choice, role=a.role, round_n=round_n,
                        alternatives=a.alt, why=a.why, change=a.change, assumed=a.assumed, ref=a.ref,
                        supersedes=a.supersedes)
    print(did if added else "%s (already recorded)" % did)
    return 0


def cmd_list(a, where):
    rows, problems = read(where)
    rows = [r for r in rows if (not a.stage or r["stage"] == a.stage) and not (a.active and r["superseded_by"])]
    if a.json:
        print(json.dumps(rows, indent=2))
    else:
        for r in rows:
            who = r["by"] + (":" + r["role"] if r["role"] else "")
            notes = (["assumed"] if r["assumed"] else []) + (
                ["superseded by " + r["superseded_by"]] if r["superseded_by"] else [])
            print("%s %s %s%s %s | %s -> %s%s%s" % (
                r["id"], r["ts"] or "-", r["stage"] or "-", " r%d" % r["round"] if r["round"] else "", who,
                r["question"], r["choice"], " | why: " + r["why"] if r["why"] else "",
                " [%s]" % ", ".join(notes) if notes else ""))
    for p in problems:
        print("decisions.py: skipped or odd: " + p, file=sys.stderr)
    return 0


def cmd_validate(a, where):
    _, problems = read(where)
    for p in problems:
        print(p)
    return 1 if problems else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("add", "append one decision"), ("list", "print the decisions"),
                       ("validate", "print one line per damaged or malformed line")):
        p = sub.add_parser(name, help=text)
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument("--run", help="state directory of the ticket, draft or epic")
        g.add_argument("--home", help="$FACTORY_HOME, for bootstrap and config decisions")
        if name != "validate":
            p.add_argument("--stage", choices=STAGES)
        if name == "add":
            p.add_argument("--by", required=True, choices=BY)
            p.add_argument("--role", help="agent role or script name; required with --by agent or script")
            p.add_argument("--round", type=int)
            p.add_argument("--question", required=True, help="what had to be decided")
            p.add_argument("--choice", required=True)
            p.add_argument("--alt", action="append", default=[], help="an option not taken; repeatable")
            p.add_argument("--why")
            p.add_argument("--change", help="the command that changes it")
            p.add_argument("--assumed", action="store_true", help="a guess nobody confirmed")
            p.add_argument("--ref", help="config key, claim, package or slice it is about")
            p.add_argument("--supersedes", help="id of the decision this one replaces")
        if name == "list":
            p.add_argument("--active", action="store_true", help="leave out superseded decisions")
            p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        return {"add": cmd_add, "list": cmd_list, "validate": cmd_validate}[a.cmd](a, a.run or a.home)
    except (OSError, ValueError) as e:
        print("decisions.py: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
