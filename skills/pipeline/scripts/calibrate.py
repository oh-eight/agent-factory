#!/usr/bin/env python3
"""What matters to the person: their rules, and how the factory learns them.

    calibrate.py rules --home <factory home> [--repo owner/repo]
    calibrate.py set --home <factory home> --kind <kind> --action <action> [--repo owner/repo] [--source <text>]
    calibrate.py sample --home <factory home> [--again]
    calibrate.py understand --answers <file>
    calibrate.py save --home <factory home> --rules <file>

    calibrate.py signal --run <run dir> --did review --finding F-2-3 --wants <action>
    calibrate.py propose --run <run dir>
    calibrate.py answer --home <factory home> --kind <kind> --say yes|no

`propose` prints one change to the rules when two runs agree that it is due, or
nothing; only `answer --say yes` makes it. `sample` prints up to eight problems to ask about, from past runs and then from
the examples; `understand` turns the answers ([{kind, answer: fix|list|ignore,
high}]) into rules without saving them; `save` writes rules the person agreed to.

A rule says what a kind of problem costs: `fix` (until clean; a small flaw or
one the spec does not promise gets one round), `fix-once` (in the run's one round), `list` (in the PR, as a known limit) or `ignore`
(recorded, not in the PR). Rules live in <home>/priorities.md, one line each,
and can be edited there; a line that is no rule is named and left alone. What
loses data, leaks or lets someone in is always fixed: it takes no rule.
report.py applies the rules (../../adversarial-review/references/triage.md).
"""
import argparse
import collections
import datetime
import glob
import itertools
import json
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
`fix` gives a small flaw, or one outside what the spec promises, one round.

"""

EXAMPLES = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "references", "calibration-examples.json")
MOST = 8  # questions in one session
MEANS = {"fix": "fix until clean", "fix-once": "fix, one round", "list": "list it in the PR", "ignore": "ignore it"}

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
    """"" without the file. ValueError when it is there and cannot be read: it may hold rules, so nobody may overwrite it."""
    try:
        return speclib.read(path_of(home))
    except (FileNotFoundError, NotADirectoryError):
        return ""
    except (OSError, ValueError) as e:
        raise ValueError("%s cannot be read (%s); save it as UTF-8" % (path_of(home), e))


def load(home):
    """(rules, problems): [{kind, action, repo, source}] and what is wrong with the lines that are no rule."""
    rules, problems = [], []
    try:
        text = text_of(home)
    except ValueError as e:
        return [], ["%s: none of its rules apply" % e]
    for line in text.split("\n"):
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


def rounds_of(run_dir):
    """The numbers of a run's merged reports, newest first."""
    names = [re.match(r"round-(\d+)\.md$", os.path.basename(p))
             for p in glob.glob(os.path.join(glob.escape(run_dir), "verification", "round-*.md"))]
    return sorted((int(m.group(1)) for m in names if m), reverse=True)


def found_in(run_dir):
    """(when, problems) of one run, its newest round first; what no rule can cover is left out."""
    import report  # it imports this module
    key, status = os.path.basename(run_dir), speclib.load_json(os.path.join(run_dir, "status.json"), {})
    out, seen, when = [], set(), 0
    for n in rounds_of(run_dir):
        run = report.at(run_dir, n)
        titles = {c["id"]: c["title"] for c in run.claims}
        when = max(when, os.path.getmtime(run.merged()))
        rows = [(f["id"], f["fp"], f["fields"]) for f in report.parse_report(speclib.read(run.merged()))["findings"]]
        for f in report.build_findings(run, n):
            said = {k: v.group(1) for k in ("observed", "expected", "repro")
                    for v in [re.search(r"\b%s:\s*(.*?)(?=\s{2,}\w+:|\n- |\Z)" % k, f["block"], re.S)] if v}
            rows.append((f["id"], f["fingerprint"], dict({k: v for k, v in f.items() if isinstance(v, str)}, **said)))
        for fid, fp, fields in rows:
            if fp in seen or fields.get("category", "").strip() in report.NO_KIND or report.always_fixed(fields):
                continue
            seen.add(fp)
            out.append({"id": "%s/%s" % (key, fid), "from": key, "kind": report.kind_of(fields),
                        "observed": report.squash(fields.get("observed", "")),
                        "expected": report.squash(fields.get("expected", "")),
                        "repro": report.squash(fields.get("repro", "")),
                        "claim": titles.get(fields.get("claim", "").strip(), ""),
                        "high": report.rank(fields, fields.get("stakes", "medium").strip()) == "high",
                        "repo": speclib.repo_name(status)})
    return when, out


def run_dirs(home):
    paths = glob.glob(os.path.join(glob.escape(home), "*", "status.json")) + \
        glob.glob(os.path.join(glob.escape(home), "_epics", "*", "status.json"))
    return sorted(os.path.dirname(p) for p in paths)


def sample(home, most=MOST, again=False):
    """Problems to ask about: one of each kind, then more of them, newest first, then examples of other kinds.

    again: also of kinds that have a rule."""
    rules, runs = [] if again else load(home)[0], []
    for d in run_dirs(home):
        try:
            runs.append(found_in(d))
        except Exception as e:  # one broken run must not cost the person the session
            print("calibrate.py: skipped %s: %s" % (os.path.basename(d), e), file=sys.stderr)
    found = [f for _, fs in sorted(runs, key=lambda r: -r[0]) for f in fs if not rule_for(rules, f["kind"], f["repo"])]
    first, more, kinds = [], [], set()
    for f in found:
        f.pop("repo")
        (more if f["kind"] in kinds else first).append(f)
        kinds.add(f["kind"])
    out = (first + more)[:most]
    for i, e in enumerate(speclib.load_json(EXAMPLES, []), 1):
        if len(out) < most and e["kind"] not in kinds and not rule_for(rules, e["kind"]):
            out.append(dict(e, **{"id": "example-%d" % i, "from": None}))
    return out


def listed(path, *keys):
    """A JSON list of objects that all have these keys."""
    rows = json.loads(speclib.read(path))
    if not isinstance(rows, list) or not all(isinstance(r, dict) and all(isinstance(r.get(k), str) for k in keys) for r in rows):
        raise ValueError("%s: not a list of {%s}" % (path, ", ".join(keys)))
    return rows


def understood(answers):
    """[{kind, action, answers}]: what most answers for a kind say, the stronger one when they are even."""
    votes = collections.OrderedDict()
    for a in answers:
        action = ("fix" if a.get("high") else "fix-once") if a["answer"] == "fix" else a["answer"]
        why = wrong(a["kind"], action)
        if why:
            raise ValueError(why)
        votes.setdefault(a["kind"], []).append(action)
    return [{"kind": k, "action": max(ACTIONS, key=lambda x: (v.count(x), ACTIONS.index(x))), "answers": len(v)}
            for k, v in votes.items()]


def newest_findings(run_dir):
    """[(id, claim, kind)] of the newest round, the build reviewers' included."""
    import report
    rounds = rounds_of(run_dir)
    if not rounds:
        return []
    run = report.at(run_dir, rounds[0])
    rows = [(f["id"], f["fields"]) for f in report.parse_report(speclib.read(run.merged()))["findings"]]
    rows += [(f["id"], f) for f in report.build_findings(run, run.n)]
    return [(i, f.get("claim", "").strip(), None if report.always_fixed(f) else report.kind_of(f)) for i, f in rows]


SIGNAL = ("ts", "run", "did", "ref", "kind", "wants")


def signals(home):
    """What the person did, oldest first; of several about the same thing in one run, the last."""
    out = collections.OrderedDict()
    try:
        lines = speclib.read(os.path.join(home, "signals.jsonl")).split("\n")
    except (OSError, ValueError):
        return []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and all(isinstance(row.get(k), str) for k in SIGNAL):
            key = tuple(row[k] for k in ("run", "did", "ref", "kind"))
            out.pop(key, None)
            out[key] = row
    return list(out.values())


def signal(run_dir, did, ref, wants, finding=None):
    """Record what an action says about the kinds of problem it is about: those of a finding, or of all on a claim."""
    home, run_dir = home_of(run_dir), os.path.abspath(run_dir)
    kinds = []
    for fid, claim, kind in newest_findings(run_dir):
        if kind and kind not in kinds and (fid == finding if finding else claim == ref):
            kinds.append(kind)
    key, repo = os.path.basename(run_dir), speclib.repo_name(speclib.load_json(os.path.join(run_dir, "status.json"), {}))
    known = {(r["run"], r["did"], r["ref"], r["kind"], r["wants"]) for r in signals(home)}
    rows = [{"ts": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "run": key, "repo": repo,
             "did": did, "ref": ref, "kind": k, "wants": wants} for k in kinds if (key, did, ref, k, wants) not in known]
    if rows:
        with open(os.path.join(home, "signals.jsonl"), "a", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
    return len(rows)


def noticed(run_dir, *args, **kw):
    """signal() for the scripts that carry out the action: it never gets in their way."""
    try:
        return signal(run_dir, *args, **kw)
    except Exception as e:
        print("calibrate.py: signal not recorded: %s" % e, file=sys.stderr)
        return 0


def proposals_path(home):
    return os.path.join(home, "proposals.json")


def proposals(home):
    try:
        got = speclib.load_json(proposals_path(home), [])
    except (OSError, ValueError):
        return []
    return [p for p in got if isinstance(p, dict) and p.get("kind") in KINDS and p.get("state") and isinstance(p.get("evidence"), list)] if isinstance(got, list) else []


def due(home):
    """Changes the signals ask for: [{kind, repo, action, now, evidence}], the best supported first."""
    rules, groups = load(home)[0], collections.OrderedDict()
    for s in signals(home):
        rule = rule_for(rules, s["kind"], s.get("repo"))
        dated = re.search(r"\d{4}-\d\d-\d\d", rule["source"]) if rule else None
        if s["kind"] in FLOOR or s["wants"] not in ACTIONS or (dated and s["ts"][:10] <= dated.group(0)):
            continue
        groups.setdefault((s["kind"], rule["repo"] if rule else None), []).append((s, rule["action"] if rule else None))
    out = []
    for (kind, repo), rows in groups.items():
        now, last = rows[0][1], collections.OrderedDict()
        for s, _ in reversed(rows):  # what each run said last, the newest run first
            last.setdefault(s["run"], s)
        fixing = lambda s: s["wants"] in ("fix", "fix-once")
        agree = list(itertools.takewhile(lambda s: fixing(s) == fixing(next(iter(last.values()))), last.values()))[::-1]
        wants = {s["wants"] for s in agree}
        if len(agree) > 1 and now not in wants:
            # Of `fix` and `fix-once` the one that costs less, of `list` and `ignore` the one that hides less.
            action = min(wants, key=("fix-once", "fix", "list", "ignore").index)
            out.append({"kind": kind, "repo": repo, "action": action, "now": now,
                        "evidence": ["%s %s %s" % (s["run"], s["did"], s["ref"]) for s in agree]})
    return sorted(out, key=lambda p: -len(p["evidence"]))


def propose(home, run_dir):
    """The one change to ask about at the end of this run, or None: the open one, else the best supported new one."""
    run, had = os.path.basename(os.path.abspath(run_dir)), proposals(home)
    what = lambda p: (p["kind"], p.get("repo"), p.get("action"))
    now = {what(p): p for p in due(home)}
    kept = [p for p in had if p.get("state") != "open" or what(p) in now]
    got = next((p for p in kept if p["state"] == "open"), None)
    if not got and not any(p.get("run") == run for p in kept):
        refused = lambda p: any(what(o) == what(p) and o["state"] == "no" and set(p["evidence"]) <= set(o.get("evidence") or [])
                                for o in kept)
        got = next((dict(p, run=run, state="open") for p in now.values() if not refused(p)), None)
        kept += [got] if got else []
    if kept != had:
        speclib.write_whole(proposals_path(home), json.dumps(kept, indent=1) + "\n")
    return got


def open_proposal(home):
    """The proposal waiting for an answer, unless what the person did or said since took its reason away."""
    now = {(d["kind"], d["repo"], d["action"]) for d in due(home)}
    return next((p for p in proposals(home) if p["state"] == "open" and (p["kind"], p.get("repo"), p.get("action")) in now), None)


def change(p):
    return "%s: %s → %s%s" % (p["kind"], p.get("now") or "no rule", p["action"], " (%s only)" % p["repo"] if p.get("repo") else "")


def cmd_propose(a):
    p = propose(home_of(a.run), a.run)
    if p:
        print("\n".join(["Your rules may be out of date:", "  " + change(p), "  because: " + ", ".join(p["evidence"]),
            "  /factory calibrate yes %s     /factory calibrate no %s" % (p["kind"], p["kind"])]))
    return 0


def cmd_answer(a):
    p = open_proposal(a.home)
    if not p or p["kind"] != a.kind:
        raise ValueError("there is no open proposal for `%s`" % a.kind)
    all_ = proposals(a.home)
    if a.say == "yes":
        save(a.home, p["kind"], p["action"], "from what you did, " + today(), p.get("repo"))
    speclib.write_whole(proposals_path(a.home), json.dumps(
        [dict(o, state=a.say) if o == p else o for o in all_], indent=1) + "\n")
    print("%s: %s" % (p["kind"], p["action"] if a.say == "yes" else (p["now"] or "no rule") + ", as before"))
    return 0


def cmd_signal(a):
    print("%d recorded" % signal(a.run, a.did, a.finding, a.wants, finding=a.finding))
    return 0


def cmd_sample(a):
    got = sample(a.home, again=a.again)
    print(json.dumps({"questions": got, "examples": bool(got) and not any(q["from"] for q in got)}, indent=1))
    return 0


def cmd_understand(a):
    rules = understood(listed(a.answers, "kind", "answer"))
    text = "\n".join(["From your answers:"] + ["  %-24s%s" % (r["kind"], MEANS[r["action"]]) for r in rules])
    print(json.dumps({"rules": rules, "text": text}, indent=1))
    return 0


def cmd_save(a):
    rules = listed(a.rules, "kind", "action")
    for r in rules:
        why = wrong(r["kind"], r["action"])
        if why:
            raise ValueError(why + "; nothing was saved")
    for r in rules:
        save(a.home, r["kind"], r["action"], "calibrated " + today(), r.get("repo"))
        print("%s: %s" % (r["kind"], r["action"]))
    return 0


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
    p = sub.add_parser("propose")
    p.add_argument("--run", required=True)
    p.set_defaults(fn=cmd_propose)
    p = sub.add_parser("answer")
    p.add_argument("--home", required=True)
    p.add_argument("--kind", required=True)
    p.add_argument("--say", required=True, choices=("yes", "no"))
    p.set_defaults(fn=cmd_answer)
    p = sub.add_parser("signal")
    p.add_argument("--run", required=True)
    p.add_argument("--did", required=True, choices=("review", "fix"))
    p.add_argument("--finding", required=True)
    p.add_argument("--wants", required=True, choices=ACTIONS)
    p.set_defaults(fn=cmd_signal)
    p = sub.add_parser("sample")
    p.add_argument("--home", required=True)
    p.add_argument("--again", action="store_true")
    p.set_defaults(fn=cmd_sample)
    p = sub.add_parser("understand")
    p.add_argument("--answers", required=True)
    p.set_defaults(fn=cmd_understand)
    p = sub.add_parser("save")
    p.add_argument("--home", required=True)
    p.add_argument("--rules", required=True)
    p.set_defaults(fn=cmd_save)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (ValueError, OSError) as e:
        print("calibrate.py: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
