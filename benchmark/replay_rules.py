#!/usr/bin/env python3
"""replay_rules.py <run dir> [--kinds FILE] [--rules FILE ...] [--json]

What a finished run would have sent back under other rules (priorities.md): it
sorts the problems each round found again, on a temporary copy, once per rules
file and once without any when none is given. What it cannot show is how the
later rounds would have gone: they keep the problems they had.

--kinds FILE  {fingerprint: kind} for a run from before 0.6, whose problems have
              no kind.

It also counts how many signals (signals.jsonl) disagree with each rules file:
after a calibration that number should fall from run to run. The budget counts
as not used up. Run data holds paths and names: publish counts, not the output.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "skills", "pipeline", "scripts")
sys.path.insert(0, SCRIPTS)
import calibrate  # noqa: E402

HEAD = re.compile(r"^### F-\S+\s+fingerprint:\s*(\S+)")


def name_kinds(path, kinds):
    """Write a kind under each finding that has one in `kinds` and none of its own."""
    with open(path, encoding="utf-8") as fh:
        blocks = re.split(r"(?m)^(?=#)", fh.read())
    for i, b in enumerate(blocks):
        m = HEAD.match(b)
        if m and m.group(1) in kinds and not re.search(r"\bkind:", b):
            head, _, rest = b.partition("\n")
            blocks[i] = "%s\n- kind: %s\n%s" % (head, kinds[m.group(1)], rest)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(blocks))


def replay(run_dir, kinds, rules):
    with tempfile.TemporaryDirectory(prefix="factory-replay-") as tmp:
        home, source = os.path.join(tmp, "home"), calibrate.home_of(run_dir)
        run = os.path.join(home, os.path.basename(run_dir))
        shutil.copytree(run_dir, run, symlinks=True, ignore=shutil.ignore_patterns("scratch*", "wt-*"))
        for name in ("config.json", "signals.jsonl"):
            if os.path.isfile(os.path.join(source, name)):
                shutil.copy(os.path.join(source, name), home)
        if rules:
            shutil.copy(rules, os.path.join(home, "priorities.md"))
        with open(os.path.join(run, "status.json"), encoding="utf-8") as fh:
            status = json.load(fh)
        status["costs"] = {}
        with open(os.path.join(run, "status.json"), "w", encoding="utf-8") as fh:
            json.dump(status, fh)
        rounds = calibrate.rounds_of(run)[::-1]
        for n in rounds:
            for path in [os.path.join(run, "verification", "round-%d.md" % n)] + \
                    glob.glob(os.path.join(glob.escape(run), "build", "round-%d" % n, "*.md")):
                name_kinds(path, kinds)
        out = []
        for n in rounds:
            r = subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, "report.py"), "triage", "--run", run, "--round", str(n),
                                "--offline", "--without-kind"], stdout=subprocess.PIPE, check=True, universal_newlines=True)
            got = json.loads(r.stdout)
            out.append({"round": n, "loop": got["loop"], "open": got["open"], "limit": got["limit"], "ignored": got["ignored"],
                        "other": len(got["note"]) + len(got["deferred_new"]) + len(got["deferred_known"])})
        mine, seen = calibrate.load(home)[0], calibrate.signals(home)
        fits = [(calibrate.rule_for(mine, s["kind"], s.get("repo")), s) for s in seen]
        return {"rules": os.path.basename(rules) if rules else "none", "rounds": out, "signals": len(seen),
                "against": sum(1 for r, s in fits if r and r["action"] != s["wants"])}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--kinds")
    ap.add_argument("--rules", action="append")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    kinds = {}
    if a.kinds:
        with open(a.kinds, encoding="utf-8") as fh:
            kinds = json.load(fh)
    got = [replay(os.path.abspath(a.run), kinds, r) for r in a.rules or [None]]
    if a.json:
        print(json.dumps(got, indent=1))
        return
    for g in got:
        print("rules: %s   signals against them: %d of %d" % (g["rules"], g["against"], g["signals"]))
        for r in g["rounds"]:
            print("  round %d: sent back %s; open %s; listed %s; ignored %s; other %d" % (
                (r["round"],) + tuple("%d (%s)" % (len(r[k]), ", ".join(r[k])) if r[k] else "0"
                                      for k in ("loop", "open", "limit", "ignored")) + (r["other"],)))


if __name__ == "__main__":
    main()
