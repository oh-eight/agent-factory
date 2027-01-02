#!/usr/bin/env python3
"""Verification round tools: plan, merge, selfcheck, lint, triage, ticket, finish, loop-findings,
fix-groups, promises, pr-notes.

Shapes and rules: adversarial-review/references/report-template.md and triage.md.
Every command takes --run <state dir of the ticket> and --round N.
"""
import argparse
import contextlib
import datetime
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from collections import OrderedDict

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import calibrate as calibratelib  # noqa: E402
import costs as costslib  # noqa: E402
import decisions as decisionlib  # noqa: E402
import spec as speclib  # noqa: E402
import waves as waveslib  # noqa: E402

HEAD_RE = speclib.HEAD_RE
FIND_RE = re.compile(r"^### (F-\d+-\d+)\s+fingerprint:\s*(\S+)(.*)$")
ATTEMPT_RE = re.compile(r"^  \d+\. ")
RECHECK_RE = re.compile(r"^- (F-\d+-\d+)(?:\s+(\S+))?:\s*(fixed|open|missing)\b")
SEV = {"low": 0, "medium": 1, "high": 2}
SRC_EXT = speclib.SOURCE_EXT + "|c|cpp|h"
COVERAGE = "claims: %d  pass: %d  fail: %d  unverifiable: %d  attempts: %d  deferred: %d"
PERSONAS = ["fuzzer", "attacker", "stranger"]
ISOLATIONS = ("subagent", "subsession", "same-session")
# Who attacks a medium or low claim of each type in a full round; a high one gets HIGH as well. A type that is
# not here goes to every persona.
PARTITION = {"security": ["attacker"], "negative": ["fuzzer"], "functional": ["fuzzer"],
             "perf": ["fuzzer"], "compat": ["fuzzer"], "ux": ["stranger"]}
HIGH = ["attacker", "fuzzer"]
# [fewest, most] attempts per persona by the claim's stakes. verify.attempts replaces a row, by stakes or by type.
ATTEMPTS = {"high": [3, 6], "medium": [2, 4], "low": [1, 1]}
# A finding that shows one of these is high whatever its claim says.
IMPACTS = calibratelib.FLOOR
# These say something about the spec or the machine, not about the product.
NO_KIND = ("env", "spec-gap")
FIX_ROUNDS = 1  # fix rounds of a run for anything below high priority (config stakes.medium_fix_rounds)
FIXERS = 6  # most builders that fix at the same time (config fix.max_parallel)
FRONTEND = re.compile(r"\.(?:tsx|jsx|vue|svelte|css|scss|html)$")
# Build reviewers whose report finish waits for, and the report each writes in build/round-N/.
REVIEWS = OrderedDict([("qa", "qa.md"), ("security", "security.md"), ("ux", "ux.md"),
                       ("mutation", "mutation.md"), ("burn_in", "burn-in.md")])
BUILD_FIND_RE = re.compile(r"^### (F-\d+-[A-Za-z][\w-]*-\d+)\s+fingerprint:\s*(\S+)(.*)$")
# Claim types a check that covers the whole bound may take off the personas.
SCRIPTABLE = ("functional", "perf", "compat")


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc(text):
    """An ISO timestamp with any offset as UTC `...Z`, so the header's times compare; unparsable text as is."""
    try:
        cleaned = re.sub(r"\.\d+(?=(?:[+-]\d\d:?|\bZ\b|Z$))", "", text)
        t = datetime.datetime.strptime(re.sub(r"(\d\d):(\d\d)$", r"\1\2", cleaned.replace("Z", "+0000")),
                                       "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return text
    return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class Run:
    def __init__(self, a):
        self.dir = os.path.abspath(a.run)
        self.n = int(a.round)
        self.key = os.path.basename(self.dir)
        self.v = os.path.join(self.dir, "verification")
        self.spec_path = os.path.join(self.dir, "spec.md")
        self.spec_text = "" if getattr(a, "any_spec", False) and not os.path.exists(self.spec_path) else \
            speclib.read(self.spec_path)
        self.claims = speclib.parse_claims(self.spec_text)
        self.live = [c["id"] for c in self.claims if c["live"]]
        self.types = {c["id"]: c["fields"].get("type", "") for c in self.claims}
        self.stakes = speclib.run_stakes(self.dir, self.claims)

    def merged(self, n=None):
        return os.path.join(self.v, "round-%d.md" % (self.n if n is None else n))

    def persona(self, p):
        return os.path.join(self.v, "round-%d-%s.md" % (self.n, p))

    def build(self, n=None):
        return os.path.join(self.dir, "build", "round-%d" % (self.n if n is None else n))

    def aux(self, name, n=None):
        return os.path.join(self.v, "%s-round-%d.json" % (name, self.n if n is None else n))

    def snapshot(self, n):
        return os.path.join(self.dir, "history", "spec-round-%s.md" % n)

    def clusters(self):
        raw = load_json(self.aux("clusters"), {})
        return ({k: v for k, v in raw.items() if not k.startswith("_")}, raw.get("_notes", {}))

    def light(self):
        """True when status.json says this run is on the light path (light.py)."""
        return load_json(os.path.join(self.dir, "status.json"), {}).get("light") is True

    def config(self):
        return load_json(os.path.join(speclib.home_of(self.dir), "config.json"), {})

    def status(self):
        return load_json(os.path.join(self.dir, "status.json"), {})


RIGOR_TIERS = ("lean", "standard", "strict")
DEFAULT_STEPS = OrderedDict([
    ("mutation", True),
    ("ux", True),
    ("sentinel", True),
    ("split_pr", False),
    ("request_reviewers", False),
])


def resolve_rigor(raw_rigor, status, has_high, run_dir=None, claim_count=None):
    """The run's tier: what a person set, else lean for a small ticket without a high-stakes claim.

    The tier says how many verifiers share the claims; how hard each claim is attacked follows its stakes.
    `strict` is only ever set by a person.
    """
    r = (raw_rigor or "auto").strip().lower()
    if r in RIGOR_TIERS:
        return r
    if has_high:
        return "standard"
    size = ((status.get("ticket") or {}).get("size") or "").strip().upper()
    if size == "S":
        # light.py set it to false: the run turned full (or light is off).
        return "standard" if status.get("light") is False else "lean"
    has_waves = bool(run_dir and os.path.exists(os.path.join(run_dir, "waves.json")))
    if size == "M" and not has_waves and claim_count is not None and 0 < claim_count <= 4:
        return "lean"
    return "standard"


def effective_steps(cfg, status):
    steps = OrderedDict(DEFAULT_STEPS)
    for src in (cfg.get("steps"), status.get("steps"), (status.get("overrides") or {}).get("steps")):
        for k, v in src.items() if isinstance(src, dict) else ():
            if k in steps and isinstance(v, bool):
                steps[k] = v
    if cfg.get("mutation") is False:
        steps["mutation"] = False
    return steps


def attempt_range(run, verify, rigor, claim):
    """[fewest, most] attempts one persona owes this claim."""
    stakes, given = run.stakes.get(claim, "high"), verify.get("attempts") or {}
    got = given.get(run.types.get(claim)) or given.get(stakes)
    if got:
        return [int(got[0]), int(got[1])]
    if stakes == "medium" and rigor == "strict":
        return list(ATTEMPTS["high"])
    if stakes == "medium" and (rigor == "lean" or run.types.get(claim) == "ux"):
        return [1, 2]
    return list(ATTEMPTS[stakes])


def min_attempts(plan, claim, claim_type, a):
    ranges = plan.get("attempts") or {}
    if claim in ranges:
        return ranges[claim][0]
    return a.min_ux if claim_type == "ux" else a.min


def partition(run, claims, personas, rows, rigor):
    """Persona -> the claims it attacks. `rows` is verify.partition's own; a persona nobody names attacks every claim."""
    named = set(PERSONAS) | {p for ps in rows.values() for p in ps}
    out = OrderedDict((p, []) for p in personas)
    for c in claims:
        kind, high = run.types.get(c), run.stakes.get(c) == "high"
        want = rows.get(kind) or PARTITION.get(kind, personas)
        if kind not in rows and high:
            want = personas if rigor == "strict" else want + HIGH
        want = [p for p in want if p in personas] or personas[:1]
        for p in personas:
            if p in want or p not in named:
                out[p].append(c)
    return OrderedDict((p, cs) for p, cs in out.items() if cs)


def shard(personas, size, most):
    """Split each persona with more than `size` claims into up to `most` parallel shards of near-equal size.

    The first shard keeps the persona's name, the others are `<persona>-2`, `<persona>-3`: each is one
    verifier with its own report, so the merge and the lint treat it as a persona of its own.
    """
    out = OrderedDict()
    for p, cs in personas.items():
        k = min(most, -(-len(cs) // size)) if size > 0 else 1
        if k <= 1:
            out[p] = cs
            continue
        step = -(-len(cs) // k)
        for i in range(k):
            part = cs[i * step:(i + 1) * step]
            if part:
                out[p if i == 0 else "%s-%d" % (p, i + 1)] = part
    return out


def persona_type(name):
    """`fuzzer-2` -> `fuzzer`: the role a shard plays."""
    return re.sub(r"-\d+$", "", name)


def parse_report(text):
    lines = text.split("\n")
    first = next((i for i, l in enumerate(lines) if l.startswith("## ")), len(lines))
    meta = {"personas": []}
    for l in lines[:first]:
        m = re.match(r"^# Verification round (\d+)", l)
        if m:
            meta["round"] = int(m.group(1))
        if l.startswith("personas:"):
            meta["personas"] = [p.strip() for p in l[9:].split("#")[0].split(",") if p.strip() not in ("", "none")]
            continue
        if l.startswith("isolation:") and not re.search(r"\b(?:verdict|head|base|spec_hash|scope|started|finished):", l):
            meta.setdefault("isolation", l[10:].split("#")[0].strip())
            continue
        for k, val in re.findall(r"\b(verdict|head|base|spec_hash|isolation|scope|started|finished):\s*(\S+)", l):
            meta.setdefault(k, val)
    secs = speclib.sections(text)
    claims, cur = OrderedDict(), None
    for l in secs.get("Claims", []):
        h = HEAD_RE.match(l)
        if h:
            carried = re.search(r"\(carried r(\d+)\)", h.group(3))
            cur = {"verdict": h.group(2), "ids": re.findall(r"F-\d+-\d+", h.group(3)),
                   "carried": int(carried.group(1)) if carried else None,
                   "scripted": "(scripted)" in h.group(3), "body": []}
            claims[h.group(1)] = cur
        elif cur is not None:
            cur["body"].append(l)
    findings = []
    for sec, level in (("Findings", "claim"), ("Spec-level findings", "spec")):
        cur, field = None, None
        for l in secs.get(sec, []):
            m = FIND_RE.match(l)
            if m:
                rep = re.search(r"repeat-of:\s*(\S+)", m.group(3))
                per = re.search(r"personas:\s*(.*)$", m.group(3))
                cur = {"id": m.group(1), "fp": m.group(2), "level": level, "fields": OrderedDict(),
                       "repeat_of": rep.group(1) if rep else "none",
                       "personas": [p.strip() for p in per.group(1).split(",")] if per else []}
                findings.append(cur)
                field = None
            elif cur is not None:
                f = re.match(r"^- ([\w-]+):\s?(.*)$", l)
                if f:
                    field = f.group(1)
                    cur["fields"].setdefault(field, f.group(2))
                elif field and l.startswith(" ") and l.strip():
                    cur["fields"][field] += "\n" + l
    rechecks, cur = OrderedDict(), None
    for l in secs.get("Rechecks", []):
        m = RECHECK_RE.match(l)
        if m:
            cur = {"fp": m.group(2), "state": m.group(3), "runs": []}
            rechecks[m.group(1)] = cur
        elif cur is not None and ATTEMPT_RE.match(l):
            cur["runs"].append(l)
    return {"meta": meta, "claims": claims, "findings": findings, "rechecks": rechecks,
            "env": [l for l in secs.get("Environment", []) if l.strip()],
            "files": [l.strip() for l in secs.get("Files opened", []) if l.strip()],
            "coverage": next((l for l in secs.get("Coverage", []) if l.strip()), "")}


def items(body):
    """Top-level `- ` lines of a claim body, each with its indented lines."""
    out = []
    for l in body:
        if l.startswith("- "):
            out.append([l])
        elif out and l.strip():
            out[-1].append(l)
    return out


def attempts_by_persona(body):
    counts = {}
    for it in items(body):
        m = re.match(r"^- attempts \(([^)]+)\)", it[0])
        if m:
            counts[m.group(1)] = counts.get(m.group(1), 0) + sum(1 for l in it[1:] if ATTEMPT_RE.match(l))
    return counts


def earlier_id(run, fp):
    """Id and round of a fingerprint in the most recent earlier merged report."""
    for n in range(run.n - 1, 0, -1):
        if os.path.exists(run.merged(n)):
            m = re.search(r"^### (F-\d+-\d+)\s+fingerprint:\s*" + re.escape(fp) + r"(\s|$)",
                          speclib.read(run.merged(n)), re.M)
            if m:
                return m.group(1), n
    return None, None


def finding_blocks(lines):
    """Finding blocks of a report as (id, fingerprint, start, end, level)."""
    out, level, cur = [], None, None
    for i, l in enumerate(lines + ["## end"]):
        if l.startswith("## ") or l.startswith("### "):
            if cur:
                end = i
                while end > cur[2] + 1 and not lines[end - 1].strip():
                    end -= 1
                out.append(cur + (end, cur_level))
                cur = None
            if l.startswith("## "):
                level = {"## Findings": "claim", "## Spec-level findings": "spec"}.get(l.strip())
            m = FIND_RE.match(l)
            if m and level:
                cur, cur_level = (m.group(1), m.group(2), i), level
    return out


def coverage_line(lines):
    start = next((i for i, l in enumerate(lines) if l.strip() == "## Claims"), None)
    stop = next((i for i, l in enumerate(lines) if l.strip() == "## Findings"), len(lines))
    body = lines[start:stop] if start is not None else []
    verdicts = [HEAD_RE.match(l).group(2) for l in body if HEAD_RE.match(l)]
    deferred = sum(1 for l in lines if l.startswith("- triage: deferred"))
    return COVERAGE % (len(verdicts), verdicts.count("PASS"), verdicts.count("FAIL"),
                       verdicts.count("UNVERIFIABLE"), sum(1 for l in body if ATTEMPT_RE.match(l)), deferred)


def squash(s):
    return re.sub(r"\s+", " ", s).strip()


def recheck_gaps(run, rep):
    """R9 lines: findings the previous round sent back that this round neither reports again nor shows fixed."""
    found = {f["fp"] for f in rep["findings"]}
    out = []
    for r in load_json(run.aux("plan"), {}).get("recheck") or []:
        if r["fingerprint"] in found:
            continue
        got = rep["rechecks"].get(r["id"])
        if not got or got["state"] != "fixed":
            out.append("R9 no recheck: %s %s (retest)" % (r["id"], r["fingerprint"]))
        elif not got["runs"]:
            out.append("R9 no rerun: %s %s (retest)" % (r["id"], r["fingerprint"]))
    return out


# ---------------------------------------------------------------- plan

def last_valid(run):
    """(round, report, INVALID reports passed over) of the newest valid earlier round, or (None, None, []).

    An INVALID round says nothing about the code, so the round before it still stands; any
    other verdict in the way (BLOCKED, a missing file) means there is nothing to build on.
    """
    skipped = []
    for k in range(run.n - 1, 0, -1):
        if not os.path.exists(run.merged(k)):
            break
        rep = parse_report(speclib.read(run.merged(k)))
        verdict = rep["meta"].get("verdict")
        if verdict in speclib.VALID_ROUND:
            return k, rep, skipped
        if verdict != "INVALID":
            break
        skipped.append((k, rep))
    return None, None, skipped


CLAIM_ROW = re.compile(r"^\|\s*(C\d+)\b[^|]*\|\s*done\b")


def touched_claims(run):
    """Claim -> the builder report of this round that changed it (`## Claims` rows marked done).

    A fix pass can change a claim's code without changing its text; such a claim is not carried.
    """
    out = OrderedDict()
    b = os.path.join(run.dir, "build", "round-%d" % run.n)
    if not os.path.isdir(b):
        return out
    all_files = os.listdir(b)
    names = []
    if "builder.md" in all_files:
        names.append("builder.md")
    names.extend(sorted(
        f for f in all_files
        if re.match(r"^builder-.+\.md$", f) and not re.match(r"^builder-fix-\d+\.md$", f)
    ))
    names.extend(sorted(
        (f for f in all_files if re.match(r"^builder-fix-\d+\.md$", f)),
        key=lambda f: int(re.sub(r"\D", "", f) or 0),
    ))
    for name in names:
        for line in speclib.sections(speclib.read(os.path.join(b, name))).get("Claims", []):
            m = CLAIM_ROW.match(line)
            if m:
                out.setdefault(m.group(1), name)
    return out


def held_claims(run):
    """Claims an earlier round left unsettled; a passing check alone does not settle them.

    Read from the reports, not from the delta plan's `why`, so a full round holds them as well.
    Walks back to the newest valid round; BLOCKED and INVALID rounds on the way count too.
    """
    out = set()
    for k in range(run.n - 1, 0, -1):
        if not os.path.exists(run.merged(k)):
            continue
        rep = parse_report(speclib.read(run.merged(k)))
        valid = rep["meta"].get("verdict") in speclib.VALID_ROUND
        out.update(c for c, pc in rep["claims"].items() if pc["verdict"] != "PASS")
        for f in rep["findings"]:
            # A valid round's triage is final; elsewhere a finding may never have been triaged.
            if not valid or f["fields"].get("triage", "").strip() == "loop":
                out.add(f["fields"].get("claim", "spec").strip())
        if valid:
            break
    return out


def same_head(a, b):
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return len(a) >= 4 and len(b) >= 4 and (a.startswith(b) or b.startswith(a))


def red_checks(run):
    """Claim -> True when its current check was seen failing without the change, False when it passed there."""
    out = {}
    recorded = load_json(os.path.join(run.v, "red.json"), {}).get("claims", {})
    for c in run.claims:
        got = recorded.get(c["id"])
        if got and squash(got.get("check", "")) == squash(speclib.check_command(c["fields"].get("check", "")) or ""):
            out[c["id"]] = bool(got.get("red"))
    return out


def settled_ids(rep, claim):
    """Ids of a claim's findings when triage sent none of them back: it failed, and that is not worth a round."""
    got = {f["id"]: f["fields"].get("triage", "").strip() for f in rep["findings"]}
    ids = [i for i in claim["ids"] if i in got]
    return ids if ids and not any(got[i] in ("loop", "pending", "") for i in ids) else []


def built_this_round(run):
    b = run.build()
    return os.path.isdir(b) and any(re.match(r"^builder.*\.md$", f) for f in os.listdir(b))


def product_files(run, old, new, repo=None):
    """Files that are not tests and that commits made on the branch between `old` and `new` changed.

    [] when both are one commit, when git cannot say, or when `new` does not build on `old` (a rebase moved the
    branch; what came in with the base is the base's).
    """
    path = repo or os.path.expandvars(os.path.expanduser(str((run.status().get("repo") or {}).get("path") or "")))
    if not old or not new or same_head(old, new) or not os.path.isdir(path):
        return []

    def git(*args):
        return subprocess.run(("git", "-C", path) + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              universal_newlines=True)
    if git("merge-base", "--is-ancestor", old, new).returncode != 0:
        return []
    r = git("log", "--first-parent", "--no-merges", "--name-only", "--format=", "%s..%s" % (old, new))
    return sorted({f for f in r.stdout.split("\n") if f and not waveslib.is_test_file(f)}) if r.returncode == 0 else []


def claim_commits(run, claims):
    """Commits the builder reports of this round name for these claims, in report order."""
    out, b = [], run.build()
    for name in sorted(os.listdir(b)) if os.path.isdir(b) else []:
        if not re.match(r"^builder.*\.md$", name):
            continue
        for line in speclib.sections(speclib.read(os.path.join(b, name))).get("Claims", []):
            m = CLAIM_ROW.match(line)
            cells = line.split("|")
            for sha in re.findall(r"\b[0-9a-f]{6,40}\b", cells[3]) if m and m.group(1) in claims and len(cells) > 3 else ():
                if sha not in out:
                    out.append(sha)
    return out


def review_plan(run, cfg, steps, rigor, snap):
    """(role -> what it reviews, role -> why it does not run): the build reviewers that run next to the verifiers.

    Round 1 reviews everything. Later rounds review only what the round changed: a role whose area nobody touched
    does not run again.
    """
    out, no = OrderedDict(), OrderedDict()
    light, first = run.light(), run.n == 1
    if not built_this_round(run):
        # The last round's reviewers stand, but for one that never reported.
        prev = load_json(os.path.join(run.v, "plan-round-%d.json" % (run.n - 1)), {}).get("review") or {}
        for role in REVIEWS:
            if role in prev and not os.path.exists(os.path.join(run.build(run.n - 1), REVIEWS[role])):
                out[role] = prev[role]
            else:
                no[role] = "nothing was built this round"
        return out, no
    if first:
        area = list(run.live)
    else:
        changed = speclib.changed_claims(speclib.read(snap), run.spec_text) if os.path.exists(snap) else run.live
        touched = touched_claims(run)
        area = [c for c in run.live if c in changed or c in touched]
    sent_back = {f["file"] for f in build_findings(run, run.n - 1) if f.get("triage") == "loop"}
    worth = [c for c in area if run.stakes[c] != "low"]
    high = [c for c in area if run.stakes[c] == "high"]
    if worth or "qa.md" in sent_back:
        out["qa"] = {"mode": "test" if first else "retest", "claims": worth}
    else:
        no["qa"] = "no high or medium claim changed"
    risky = [c for c in area if c in high or run.types.get(c) in ("security", "negative")]
    if first or risky or "security.md" in sent_back:
        out["security"] = {"depth": "light" if light else "full", "claims": risky}
    else:
        no["security"] = "no high, security or negative claim changed"
    ux = [c for c in area if run.types.get(c) == "ux" and run.stakes[c] != "low"]
    listed = os.path.join(run.build(), "changed-files.txt")
    screens = first and not light and os.path.exists(listed) and any(map(FRONTEND.search, speclib.read(listed).split("\n")))
    if not steps["ux"]:
        no["ux"] = "steps.ux=false"
    elif ux or screens or "ux.md" in sent_back:
        out["ux"] = {"claims": ux}
    else:
        no["ux"] = "no ux claim or screen changed"
    mutated = high if not first and rigor != "strict" else worth
    if not steps["mutation"]:
        no["mutation"] = "steps.mutation=false"
    elif not mutated or (rigor == "lean" and not light):
        no["mutation"] = "no claim worth it changed" if not mutated else "rigor=lean"
    else:
        out["mutation"] = {"claims": mutated, "commits": claim_commits(run, mutated), "max": 20 if high else 10,
                           "auditor": "full" if rigor == "strict" else "survivors" if high else "no"}
    if worth:
        runs = int(cfg.get("burn_in_runs", 5))
        few = int((cfg.get("light") or {}).get("burn_in_runs", 2))
        out["burn_in"] = {"claims": worth, "runs": {c: runs if c in high or rigor == "strict" else min(runs, few)
                                                    for c in worth}}
    else:
        no["burn_in"] = "no high or medium claim changed"
    return out, no


def cmd_plan(run, a):
    record_promises(run)
    plan = {"round": run.n, "scope": "full", "reason": "", "previous": None, "targets": list(run.live),
            "baseline_only": [], "carried": {}, "settled": {}, "recheck": [], "scripted": [], "head": None}
    cfg = run.config()
    status_doc = run.status()
    verify = cfg.get("verify") or {}
    raw_rigor = (
        getattr(a, "rigor", None)
        or (status_doc.get("overrides") or {}).get("rigor")
        or status_doc.get("rigor")
        or cfg.get("rigor")
        or "auto"
    )
    rigor = resolve_rigor(raw_rigor, status_doc, any(run.stakes[c] == "high" for c in run.live), run.dir, len(run.live))
    plan["rigor"] = rigor
    plan["steps"] = steps = effective_steps(cfg, status_doc)
    plan["stakes"] = OrderedDict((c, run.stakes[c]) for c in run.live)
    baseline = load_json(run.aux("baseline"), {})
    base = baseline.get("results", {})
    setup = baseline.get("setup") or {}
    plan["head"] = baseline.get("head") or None
    k, prev, skipped = last_valid(run)
    snap = run.snapshot(k)
    drift = [] if k is None or built_this_round(run) else product_files(run, prev["meta"].get("head"), plan["head"])
    red = red_checks(run)
    why = {}
    if setup.get("exit") not in (None, 0):
        # Nothing can be verified on a system that does not come up: no persona is spawned.
        plan["reason"] = "setup failed"
        plan["preflight"] = {"cmd": setup.get("cmd", ""), "exit": setup["exit"], "tail": setup.get("tail", "")}
    elif run.n == 1:
        plan["reason"] = "first round"
    elif a.delta == "off":
        plan["reason"] = "delta disabled"
    elif prev is None:
        plan["reason"] = "round %d has no valid merged report" % (run.n - 1)
    elif not os.path.exists(snap):
        plan["reason"] = "no spec snapshot for round %d" % k
    elif drift:
        plan["reason"] = "code changed after the round %d head with no build: %s" % (k, ", ".join(drift[:5]))
    else:
        before = speclib.read(snap)
        changed = set(speclib.changed_claims(before, run.spec_text))
        was = speclib.run_stakes(run.dir, speclib.parse_claims(before))
        touched = touched_claims(run)
        status = {c["id"]: c["fields"].get("status", "").strip() for c in run.claims}
        # Every finding the last round sent back is rerun, whatever its claim's verdict was: an
        # out-of-bound break leaves the claim PASS, a spec-level or env finding has no claim at all.
        recheck, looped = [], {}
        for f in prev["findings"]:
            claim = f["fields"].get("claim", "spec").strip()
            if f["fields"].get("triage", "").strip() != "loop" or (claim != "spec" and claim not in run.live):
                continue
            if re.match(r"^env-.+-no-report$", f["fp"]):
                continue  # written by the merge; the claims that persona owed are UNVERIFIABLE, so targets
            recheck.append({"id": f["id"], "fingerprint": f["fp"], "claim": claim})
            if claim != "spec":
                looped.setdefault(claim, f["id"])
        # What an INVALID round did find is not thrown away: those claims are attacked again.
        suspect = {}
        for n, r in skipped:
            for c, pc in r["claims"].items():
                if pc["verdict"] != "PASS":
                    suspect.setdefault(c, "%s in invalid round %d" % (pc["verdict"], n))
            for f in r["findings"]:
                suspect.setdefault(f["fields"].get("claim", "spec").strip(), "finding %s in invalid round %d" % (f["id"], n))
        targets = []
        for c in run.live:
            pc = prev["claims"].get(c)
            settled = pc is not None and pc["verdict"] != "PASS" and settled_ids(prev, pc)
            if pc is None:
                why[c] = "not in the round %d report" % k
            elif pc["verdict"] != "PASS" and not settled:
                why[c] = pc["verdict"] + " last round"
            elif c in looped:
                why[c] = "open finding %s last round" % looped[c]
            elif c in suspect:
                why[c] = suspect[c]
            elif c in changed:
                why[c] = "claim text changed"
            elif run.stakes[c] == "high" and was.get(c, "high") != "high":
                why[c] = "stakes raised to high"
            elif c in touched:
                why[c] = "code changed this round (%s)" % touched[c]
            elif status.get(c) == "built":
                why[c] = "status built"
            elif c in base and base[c].get("exit") != 0 and not settled:
                why[c] = "check failed at the new head"
            if c in why:
                targets.append(c)
            elif settled:
                plan["settled"][c] = settled
        plan["previous"] = k
        if len(targets) > a.max_share * len(run.live):
            plan["reason"] = "%d of %d claims are targets" % (len(targets), len(run.live))
            plan["settled"], why = {}, {}
        else:
            plan.update(scope="delta", targets=targets, why=why, recheck=recheck,
                        reason="round %d was valid" % k + ("" if k == run.n - 1 else ", %s invalid" % ", ".join(
                            "round %d" % n for n, _r in reversed(skipped))))
            for c in run.live:
                if c in why:
                    continue
                plan["carried"][c] = prev["claims"][c]["carried"] or k
                if c not in base and c not in plan["settled"]:
                    plan["baseline_only"].append(c)
    # The check is the verdict when it passes here and the claim is low, or when it covers the claim's whole bound
    # and failed without the change.
    if not plan.get("preflight") and verify.get("scripted", True) is not False:
        held = held_claims(run)
        for c in list(plan["targets"]):
            cl = next(x for x in run.claims if x["id"] == c)
            whole = (cl["fields"].get("cover", "").lower().startswith("exhaustive")
                     and run.types.get(c) in SCRIPTABLE and red.get(c) is True)
            if base.get(c, {}).get("exit") == 0 and c not in held and (whole or run.stakes[c] == "low"):
                plan["scripted"].append(c)
                plan["targets"].remove(c)
                if "why" in plan:
                    plan["why"].pop(c, None)
    plan["personas"] = None
    has_explicit_part = "partition" in verify
    part = verify.get("partition", True)
    personas_cfg = list(cfg.get("personas") or PERSONAS)
    if plan.get("preflight"):
        plan["personas"] = {}
    elif plan["scope"] == "delta":
        plan["personas"] = {}
        if plan["targets"] or plan["baseline_only"] or plan["recheck"]:
            plan["personas"]["retest"] = plan["targets"] + plan["baseline_only"]
        high = [c for c in plan["targets"] if run.stakes[c] == "high"]
        if high:
            plan["personas"]["attacker"] = high
    elif rigor == "lean" and not has_explicit_part:
        if plan["targets"]:
            all_ux = all(run.types.get(c) == "ux" for c in plan["targets"])
            # A light run spawns no stranger; its ux claims go to the fuzzer.
            want = "stranger" if all_ux and not run.light() else "fuzzer"
            chosen = want if want in personas_cfg else personas_cfg[0]
            plan["personas"] = OrderedDict([(chosen, list(plan["targets"]))])
        else:
            plan["personas"] = OrderedDict()
    elif part is not False:
        rows = dict(part) if isinstance(part, dict) else {}
        if run.light():
            # A light run sends ux claims to the fuzzer and spawns no stranger.
            rows["ux"] = ["fuzzer"]
            personas_cfg = [p for p in personas_cfg if p != "stranger"]
        plan["personas"] = partition(run, plan["targets"], personas_cfg, rows, rigor)
    elif not plan["targets"]:
        plan["personas"] = OrderedDict()
    if plan["personas"]:
        plan["personas"] = shard(plan["personas"], int(verify.get("shard_claims", 12)),
                                 int(verify.get("max_shards", 3)))
    plan["attempts"] = OrderedDict((c, attempt_range(run, verify, rigor, c)) for c in plan["targets"])
    plan["review"], plan["not_reviewed"] = ({}, {}) if plan.get("preflight") else review_plan(run, cfg, steps, rigor, snap)
    os.makedirs(run.v, exist_ok=True)
    speclib.write_whole(run.aux("plan"), json.dumps(plan, indent=1) + "\n")
    print(json.dumps(plan, indent=1))
    return 0


# ---------------------------------------------------------------- merge

def merged_finding(run, key, group, notes):
    ms = group["members"]
    personas = []
    for f in ms:
        if f["persona"] not in personas:
            personas.append(f["persona"])
    first = ms[0]["fields"]
    sev = max((f["fields"].get("severity", "low") for f in ms), key=lambda s: SEV.get(s.strip(), 0))
    scopes = [f["fields"].get("scope", "in-bound").strip() for f in ms]
    with_repro = [f for f in ms if f["fields"].get("repro")]
    src = min(with_repro, key=lambda f: len(f["fields"]["repro"])) if with_repro else ms[0]
    rep, _ = earlier_id(run, key)
    worst = sorted(ms, key=lambda f: -SEV.get(f["fields"].get("severity", "low").strip(), 0))
    named = [f["fields"]["kind"].strip() for f in worst if f["fields"].get("kind")]
    kind = next((k for k in named if k in IMPACTS), None) or \
        ("security" if any(serious_security(f["fields"]) for f in ms) else named[0] if named else None)
    hurts = next((i for i in IMPACTS if any(f["fields"].get("impact", "").strip() == i for f in ms)), None)
    out = ["### %s  fingerprint: %s  repeat-of: %s  personas: %s" % (group["id"], key, rep or "none", ", ".join(personas)),
           "- claim: " + first.get("claim", "spec"),
           "- category: " + first.get("category", "spec-gap")] + (["- kind: " + kind] if kind else []) + [
           "- severity: " + sev] + (["- impact: " + hurts] if hurts else []) + [
           "- scope: " + ("out-of-bound" if all(s == "out-of-bound" for s in scopes) else "in-bound"),
           "- triage: pending"]
    if src["fields"].get("repro"):
        out.append("- repro: " + src["fields"]["repro"])
    reason = next((f["fields"]["reason"] for f in ms if f["fields"].get("reason")), None)
    if reason:
        out.append("- reason: " + reason)
    out.append("- observed: " + src["fields"].get("observed", first.get("observed", "")))
    out.append("- expected: " + src["fields"].get("expected", first.get("expected", "")))
    note = []
    for f in ms:
        if f["fields"].get("note"):
            note.append("%s: %s" % (f["persona"], squash(f["fields"]["note"])))
    others = sorted({f["fp"] for f in ms if f["fp"] != key})
    if others:
        note.append("also reported as " + ", ".join(others))
    note += ["%s %s repro: %s" % (f["persona"], f["id"], squash(f["fields"]["repro"]))
             for f in with_repro if f is not src]
    if key in notes:
        note.append(notes[key])
    if note:
        out.append("- note: " + " | ".join(note))
    return out


def cmd_merge(run, a):
    personas = [p.strip() for p in a.personas.split(",") if p.strip() not in ("", "none")]
    plan = load_json(run.aux("plan"), {"scope": "full", "targets": run.live, "baseline_only": [], "carried": {}})
    assign = plan.get("personas") or {}
    # A planned persona that was never spawned owes its claims as much as one that returned nothing.
    personas += [p for p in assign if p not in personas]

    def expected(p, c):
        return p not in assign or c in assign[p]

    def no_report(fp, reason):
        return {"meta": {}, "claims": OrderedDict(), "env": ["- " + reason], "files": [], "rechecks": {},
                "missing": True, "findings": [{
                    "id": "F-%d-0" % run.n, "fp": fp, "level": "claim", "repeat_of": "none",
                    "fields": OrderedDict([("claim", "spec"), ("category", "env"), ("severity", "high"),
                                           ("reason", reason)])}]}
    clusters, notes = run.clusters()
    reports = {}
    want_head = a.head or plan.get("head")
    pre = plan.get("preflight")
    if pre:
        last = squash((pre.get("tail") or "").strip().split("\n")[-1])[:200]
        personas = ["preflight"]
        reports["preflight"] = no_report("env-setup-failed", "setup command `%s` exited %s before any claim was run%s"
                                         % (pre.get("cmd", ""), pre.get("exit"), ": " + last if last else ""))
    for p in personas:
        if p in reports:
            continue
        if os.path.exists(run.persona(p)):
            reports[p] = parse_report(speclib.read(run.persona(p)))
            got = reports[p]["meta"].get("head")
            if want_head and got and not same_head(got, want_head):
                # A verdict is about one commit; a report written against another one says nothing here.
                reports[p] = no_report("env-%s-no-report" % p, "report is for head %s, the round is at %s"
                                       % (got[:12], want_head[:12]))
        else:
            reports[p] = no_report("env-%s-no-report" % p, "persona returned no report")

    # A claim that failed on something triage did not send back is not attacked again; its findings stay on record.
    settled, held_over = plan.get("settled") or {}, []
    if settled:
        prev = parse_report(speclib.read(run.merged(plan["previous"])))
        held_over = [f for f in prev["findings"] if any(f["id"] in ids for ids in settled.values())]
        reports["carried"] = {"claims": prev["claims"], "findings": held_over}

    groups, order, idmap = {}, [], {}
    for level in ("claim", "spec"):
        for p in personas + (["carried"] if held_over else []):
            for f in reports[p]["findings"]:
                if f["level"] != level:
                    continue
                f["persona"] = p
                key = clusters.get(f["fp"], f["fp"])
                if key not in groups:
                    groups[key] = {"members": [], "level": level}
                    order.append(key)
                groups[key]["members"].append(f)
    for i, key in enumerate(order, 1):
        groups[key]["id"] = "F-%d-%d" % (run.n, i)
        for f in groups[key]["members"]:
            idmap[(f["persona"], f["id"])] = groups[key]["id"]
    by_id = {g["id"]: g for g in groups.values()}

    ran = [reports[p] for p in personas]
    head = want_head or next((r["meta"]["head"] for r in ran if r["meta"].get("head")), "unknown")
    base = a.base or next((r["meta"]["base"] for r in ran if r["meta"].get("base")), "unknown")
    claim_lines, by_claim = [], {}
    active = set(plan["targets"]) | set(plan["baseline_only"])
    for c in run.live:
        if c in (plan.get("scripted") or []):
            claim_lines += ["### %s — PASS (scripted)" % c,
                            "- baseline: check exit 0 at %s (scripted, %s)" % (
                                head[:12], "low stakes" if run.stakes.get(c) == "low" else
                                "covers the whole bound; failed at the base"), ""]
            continue
        if c in settled and c not in active:
            pc = reports["carried"]["claims"][c]
            ids = [idmap[("carried", i)] for i in settled[c]]
            claim_lines += ["### %s — %s (carried r%s) → %s" % (c, pc["verdict"], plan["carried"][c], ", ".join(ids)),
                            "- reason: known, and not worth another round", ""]
            by_claim[c] = [k for k in order if groups[k]["id"] in ids]
            continue
        if c not in active and c in plan["carried"]:
            claim_lines += ["### %s — PASS (carried r%s)" % (c, plan["carried"][c]),
                            "- baseline: check exit 0 at %s (scripted)" % head[:12], ""]
            continue
        per, verdicts = {}, []
        for p in personas:
            pc = reports[p]["claims"].get(c)
            per[p] = pc
            verdicts.append(pc["verdict"] if pc else "UNVERIFIABLE" if expected(p, c) else "PASS")
        verdict = "FAIL" if "FAIL" in verdicts else "UNVERIFIABLE" if "UNVERIFIABLE" in verdicts else "PASS"
        ids = []
        for p in personas:
            if reports[p].get("missing") and expected(p, c):
                ids.append(idmap[(p, "F-%d-0" % run.n)])
            for i in (per[p]["ids"] if per[p] else []):
                mid = idmap.get((p, i))
                if mid and mid not in ids:
                    ids.append(mid)
        ids = sorted(set(ids), key=lambda s: int(s.rsplit("-", 1)[1]))
        line = "### %s — %s" % (c, verdict)
        if verdict == "PASS" and c in plan["carried"]:
            line += " (carried r%s)" % plan["carried"][c]
        if verdict != "PASS" and ids:
            line += " → " + ", ".join(ids)
            if verdict == "UNVERIFIABLE" and any(
                    by_id[i]["members"][0]["fields"].get("category", "").strip() == "env" for i in ids):
                line += " (env)"
        claim_lines.append(line)
        for f in ids:
            by_claim.setdefault(c, []).append(next(k for k in order if groups[k]["id"] == f))
        have_base = False
        for p in personas:
            for it in items(per[p]["body"] if per[p] else []):
                if it[0].startswith("- baseline:") and not have_base:
                    claim_lines += it
                    have_base = True
        for p, v in zip(personas, verdicts):
            if not per[p]:
                if not reports[p].get("missing") and expected(p, c):
                    claim_lines.append("- reason (%s): not reported by %s" % (p, p))
                continue
            first_base = True
            for it in items(per[p]["body"]):
                m = re.match(r"^- ([\w -]+?)(?: \([^)]*\))?:\s?(.*)$", it[0])
                name = m.group(1) if m else ""
                if name == "baseline":
                    if v != verdict and not (first_base and p == personas[0]):
                        claim_lines += ["- baseline (%s): %s" % (p, m.group(2))] + it[1:]
                    first_base = False
                elif name == "attempts":
                    if it[1:]:
                        claim_lines += ["- attempts (%s):" % p] + it[1:]
                elif m:
                    claim_lines += ["- %s (%s): %s" % (name, p, m.group(2))] + it[1:]
        claim_lines.append("")

    started = [utc(r["meta"]["started"]) for r in ran if r["meta"].get("started")]
    verdicts = [HEAD_RE.match(l).group(2) for l in claim_lines if HEAD_RE.match(l)]
    if verdicts and all(v == "UNVERIFIABLE" for v in verdicts):
        verdict = "BLOCKED"
    else:
        verdict = "FINDINGS" if order or any(v != "PASS" for v in verdicts) else "CLEAN"
    per_isolations = [
        reports[p]["meta"].get("isolation")
        for p in personas
        if not reports[p].get("missing") and reports[p]["meta"].get("isolation")
    ]
    if a.isolation == "same-session" or "same-session" in per_isolations:
        eff_isolation = "same-session"
    elif a.isolation == "subsession" or (per_isolations and all(iso == "subsession" for iso in per_isolations)):
        eff_isolation = "subsession"
    else:
        eff_isolation = a.isolation
    out = ["# Verification round %d — %s" % (run.n, run.key),
           "verdict: " + verdict,
           "head: %s  base: %s  spec_hash: %s" % (head, base, hashlib.sha256(run.spec_text.encode("utf-8")).hexdigest()),
           "isolation: " + eff_isolation,
           "personas: " + (", ".join(personas) or "none"),
           "scope: " + plan["scope"],
           "started: %s  finished: pending" % (min(started) if started else now()),
           "", "## Environment"]
    for p in personas:
        out += ["### " + p] + reports[p]["env"] + [""]
    out += ["## Claims"] + claim_lines + ["## Findings"]
    for key in order:
        if groups[key]["level"] == "claim":
            out += merged_finding(run, key, groups[key], notes) + [""]
    out.append("## Spec-level findings")
    for key in order:
        if groups[key]["level"] == "spec":
            out += merged_finding(run, key, groups[key], notes) + [""]
    if plan.get("recheck"):
        out.append("## Rechecks")
        for r in plan["recheck"]:
            label = "- %s %s: " % (r["id"], r["fingerprint"])
            fixed = next((p for p in personas if reports[p]["rechecks"].get(r["id"], {}).get("state") == "fixed"), None)
            if r["fingerprint"] in groups:
                out.append(label + "open → " + groups[r["fingerprint"]]["id"])
            elif fixed:
                out += [label + "fixed (%s)" % fixed] + reports[fixed]["rechecks"][r["id"]]["runs"]
            else:
                out.append(label + "missing")
        out.append("")
    files = sorted({f for p in personas for f in reports[p]["files"]})
    out += ["## Files opened"] + files + ["", "## Coverage", "pending", ""]
    out[-2] = coverage_line(out)
    speclib.write_whole(run.merged(), "\n".join(out))
    print(json.dumps({"report": run.merged(), "verdict": verdict, "scope": plan["scope"],
                      "isolation": eff_isolation, "findings": {k: groups[k]["id"] for k in order},
                      "by_claim": by_claim}, indent=1))
    return 0


# ---------------------------------------------------------------- lint

def source_paths(files):
    found = set()
    for l in files:
        m = re.search(r"([^\s`]+\.(?:%s))`?$" % SRC_EXT, l)
        if m and not re.match(r"^(/|\$HOME|~)", m.group(1)):
            found.add(m.group(1))
    return found


def builder_only(files):
    """Listed state files that hold the implementation, which a verifier may not open."""
    return {m.group(1) for m in (re.search(r"([^\s`]*\b(?:decisions\.jsonl|spec-impl-notes\.md))`?$", l) for l in files) if m}


def unfounded(rep, who=lambda test: ""):
    """R4 lines: a FAIL or UNVERIFIABLE with no finding, or a finding with neither repro nor reason."""
    out = []
    with_repro = {f["id"] for f in rep["findings"] if f["fields"].get("repro") or f["fields"].get("reason")}
    for c, pc in rep["claims"].items():
        if pc["verdict"] == "PASS":
            continue
        if not pc["ids"]:
            out.append("R4 no finding: %s%s" % (c, who(lambda r: c in r["claims"] and r["claims"][c]["verdict"] != "PASS"
                                                    and not r["claims"][c]["ids"])))
        for i in pc["ids"]:
            if i not in with_repro:
                out.append("R4 no repro: %s %s" % (c, i))
    return out


def cmd_selfcheck(run, a):
    """The rules one persona can break alone, on its own report, before the reports are merged."""
    path = run.persona(a.persona)
    if not os.path.exists(path):
        print("R0 no report at " + path)
        return 1
    text = speclib.read(path)
    rep = parse_report(text)
    plan = load_json(run.aux("plan"), {})
    assign = plan.get("personas") or {}
    owed = assign.get(a.persona, plan.get("targets", run.live))
    skip = set(plan.get("baseline_only") or [])
    out = []
    got = rep["meta"].get("head")
    if plan.get("head") and not same_head(got, plan["head"]):
        out.append("R10 head %s (the round is at %s)" % (got or "missing", plan["head"][:12]))
    if len(re.findall(r"^verdict: (?:CLEAN|FINDINGS|BLOCKED)$", text, re.M)) != 1:
        out.append("R1 verdict")
    iso = rep["meta"].get("isolation")
    if iso is not None and iso not in ISOLATIONS:
        out.append(("R1 isolation " + iso).rstrip())
    out += ["R2 missing " + c for c in owed if c not in rep["claims"]]
    out += ["R2 unknown " + c for c in rep["claims"] if c not in run.live]
    for c, pc in rep["claims"].items():
        if pc["verdict"] != "PASS" or c in skip or c not in owed:
            continue
        need = min_attempts(plan, c, run.types.get(c), a)
        have = sum(attempts_by_persona(pc["body"]).values())
        if have < need:
            out.append("R3 %s %s %d (needs %d)" % (c, a.persona, have, need))
    out += unfounded(rep)
    out += kindless(rep["findings"])
    entry = "\n".join(speclib.sections(run.spec_text).get("Entry points", []))
    out += ["R5 " + f for f in sorted(source_paths(rep["files"]) | builder_only(rep["files"])) if f not in entry]
    if a.persona == "retest":
        out += recheck_gaps(run, rep)
    for l in out:
        print(l)
    return 1 if out else 0


def cmd_lint(run, a):
    text = speclib.read(run.merged())
    rep = parse_report(text)
    lines = text.split("\n")
    personas = rep["meta"]["personas"]
    per = {p: parse_report(speclib.read(run.persona(p))) for p in personas if os.path.exists(run.persona(p))}
    plan = load_json(run.aux("plan"), {})
    assign = plan.get("personas") or {}
    out = []

    if sum(1 for l in lines if re.match(r"^verdict: (CLEAN|FINDINGS|BLOCKED)$", l)) != 1:
        out.append("R1 verdict")
    iso = rep["meta"].get("isolation")
    if iso is not None and iso not in ISOLATIONS:
        out.append(("R1 isolation " + iso).rstrip())

    def who(test):
        names = [p for p in personas if p in per and test(per[p])]
        return " (%s)" % ", ".join(names) if names else ""

    for c in run.live:
        if c not in rep["claims"]:
            out.append("R2 missing %s%s" % (c, who(lambda r: c not in r["claims"])))
    for c in rep["claims"]:
        if c not in run.live:
            out.append("R2 unknown " + c)

    for c, pc in rep["claims"].items():
        if pc["verdict"] != "PASS" or pc["carried"]:
            continue
        if pc["scripted"]:
            if c not in (plan.get("scripted") or []):
                out.append("R3 %s scripted, but the plan does not say so" % c)
            continue
        need = min_attempts(plan, c, run.types.get(c), a)
        counts = attempts_by_persona(pc["body"])
        for p in personas:
            if p in assign and c not in assign[p]:
                continue
            if counts.get(p, 0) < need:
                out.append("R3 %s %s %d" % (c, p, counts.get(p, 0)))

    out += unfounded(rep, who)

    entry = "\n".join(speclib.sections(run.spec_text).get("Entry points", []))
    for f in sorted(source_paths(rep["files"]) | builder_only(rep["files"])):
        if f not in entry:
            out.append("R5 %s%s" % (f, who(lambda r: f in source_paths(r["files"]) | builder_only(r["files"]))))

    want = coverage_line(lines)
    if squash(want) != squash(rep["coverage"]):
        out.append("R7 want [%s] have [%s]" % (want, rep["coverage"]))

    clusters, _ = run.clusters()
    for f in rep["findings"]:
        if f["repeat_of"] != "none":
            continue
        eid, en = earlier_id(run, f["fp"])
        if eid:
            out.append("R8 %s %s is %s in round %d" % (f["id"], f["fp"], eid, en))
        for p, r in per.items():
            for pf in r["findings"]:
                if clusters.get(pf["fp"], pf["fp"]) == f["fp"] and pf["repeat_of"] != "none":
                    out.append("R8 %s %s: %s reported repeat-of %s" % (f["id"], f["fp"], p, pf["repeat_of"]))

    out += recheck_gaps(run, rep)
    out += kindless(rep["findings"], lambda f: who(lambda r: any(
        clusters.get(pf["fp"], pf["fp"]) == f["fp"] and kindless([pf]) for pf in r["findings"])))

    for l in out:
        print(l)
    return 1 if out else 0


# ---------------------------------------------------------------- triage

def kindless(findings, where=lambda f: ""):
    """R12 lines: findings that do not say what kind of problem they are, so no rule of the person's can sort them."""
    return ["R12 %s kind %s%s" % (f["id"], f["fields"].get("kind", "").strip() or "missing", where(f)) for f in findings
            if f["fields"].get("category", "").strip() not in NO_KIND and not kind_of(f["fields"])]


def kind_of(fields):
    """The kind of a finding: what it did, else what the reviewer named, else None."""
    impact, kind = fields.get("impact", "").strip(), (fields.get("kind") or "").strip()  # None in findings.json
    if impact in IMPACTS or kind in calibratelib.KINDS:
        return impact if impact in IMPACTS else kind
    return "test-gap" if fields.get("category", "").strip() == "test-gap" else None


def serious_security(fields):
    return fields.get("severity", "").strip() == "high" and \
        "security" in (fields.get("category", "").strip(), (fields.get("kind") or "").strip())


def always_fixed(fields):
    """Whether no rule of the person's applies: it did harm, or it is a serious security problem."""
    return kind_of(fields) in IMPACTS or serious_security(fields)


def bounded(rule, fields):
    """The rule as it applies to this finding: `fix` holds until clean only for what is severe, or was
    promised and is more than a small flaw. Anything else of that kind gets the run's one round, as `fix-once`."""
    sev = SEV.get(fields.get("severity", "low").strip(), 0)
    promised = fields.get("scope", "in-bound").strip() != "out-of-bound"
    if rule == "fix" and sev < SEV["high"] and not (promised and sev >= SEV["medium"]):
        return "fix-once"
    return rule


def rank(fields, stakes, blocks_a_claim=False, rule=None):
    """How much a finding matters: high is fixed until clean, medium and low get the run's one round at most.

    rule: what the person said this kind of problem costs (calibrate.py), when they did."""
    rule = bounded(rule, fields)
    if rule:
        return {"fix": "high", "fix-once": "medium"}.get(rule, "low")
    sev = SEV.get(fields.get("severity", "low").strip(), 0)
    category = fields.get("category", "").strip()
    if always_fixed(fields):
        return "high"
    if stakes == "low" or (sev < SEV["medium"] and not blocks_a_claim):
        return "low"
    return "high" if stakes == "high" and category != "test-gap" else "medium"


def decide(fields, stakes, blocks_a_claim=False, defer_below="medium", tries_left=True, along=False, rule=None):
    """(triage, stakes) of a finding: the table of triage.md, first matching row.

    along: a round is due anyway, so what is low is fixed with it."""
    sev = SEV.get(fields.get("severity", "low").strip(), 0)
    category = fields.get("category", "").strip()
    spec_level = fields.get("claim", "spec").strip() == "spec"
    on_claim = not (blocks_a_claim or category == "env" or spec_level)
    rule = bounded(rule, fields)
    if rule == "fix":
        return "loop", "high"
    if rule == "fix-once":
        return "loop" if tries_left else "open", stakes
    if rule:
        if stakes == "high" and sev >= SEV["medium"] and category != "test-gap":
            return "open", stakes  # what matters most is broken: the person who merges is told
        if stakes == "high" and category != "test-gap":
            return "limit", stakes  # however little is broken, it is not hidden
        return {"list": "limit", "ignore": "ignored"}[rule], stakes
    level = rank(fields, stakes, blocks_a_claim)
    if always_fixed(fields):
        return "loop", "high"
    if (category == "env" or spec_level) and not blocks_a_claim and sev < SEV["medium"]:
        return "note", stakes
    if category == "test-gap" and stakes != "high":
        return "note" if stakes == "medium" else "limit", stakes
    if on_claim and stakes != "low" and sev < SEV["high"] and fields.get("scope", "in-bound").strip() == "out-of-bound":
        return "deferred", stakes
    if on_claim and level == "medium" and stakes == "medium" and sev < SEV.get(defer_below, 1):
        return "deferred", stakes
    if level == "high" or (tries_left and (level == "medium" or along)):
        return "loop", stakes
    if category == "test-gap":
        return "note", stakes
    if stakes == "low":
        return "limit", stakes
    if on_claim and stakes == "medium" and sev < SEV.get(defer_below, 1):
        return "deferred", stakes
    return "open", stakes


def sent_back_below_high(run, n, rule=lambda fields: None):
    """Whether round n sent back a finding that is not high priority: the run's one round for those is used."""
    got = [(f, f.get("stakes", "medium")) for f in build_findings(run, n)]
    if os.path.exists(run.merged(n)):
        got += [(f["fields"], f["fields"].get("stakes", "medium").strip())
                for f in parse_report(speclib.read(run.merged(n)))["findings"]]
    return any(f.get("triage", "").strip() == "loop" and f.get("category", "").strip() != "env"
               and rank(f, stakes, rule=(rule(f) or {}).get("action")) != "high" for f, stakes in got)


class Judge:
    """Applies decide() to the findings of one round: whose stakes, and whether a fix round is left."""

    def __init__(self, run, defer_below):
        cfg, status = run.config(), run.status()
        self.run, self.defer_below, self.along = run, defer_below, False
        self.rules = calibratelib.load(speclib.home_of(run.dir))[0]
        self.repo = speclib.repo_name(status)
        self.most = int((cfg.get("stakes") or {}).get("medium_fix_rounds", FIX_ROUNDS))
        self.spent = costslib.spent(run.dir, run.n, status, cfg)
        first = int((status.get("costs") or {}).get("baseline_rounds") or 0) + 1
        # A high finding of the first round is fixed past the time limit too; what else was found goes along.
        self.spent_beside_high = self.spent if run.n > first else \
            costslib.spent(run.dir, run.n, status, cfg, minutes=costslib.FIRST_FIX)
        self.used = sum(sent_back_below_high(run, n, self.rule) for n in range(first, run.n))

    def see(self, found):
        """Look at the whole round first: a high finding stretches the time, and any fix round takes the low ones along."""
        if any(self.level(*f) == "high" and self(*f)[0] == "loop" for f in found):
            self.spent = self.spent_beside_high
        self.along = any(self(*f)[0] == "loop" for f in found)

    def stakes(self, fields, blocks=()):
        claim = fields.get("claim", "spec").strip()
        ranks = [speclib.STAKES.index(self.run.stakes[c]) for c in list(blocks) + [claim] if c in self.run.stakes]
        return speclib.STAKES[max(ranks)] if ranks else "medium"

    def level(self, fields, blocks=()):
        return rank(fields, self.stakes(fields, blocks), bool(blocks), self.action(fields, blocks))

    def rule(self, fields, blocks=()):
        """The person's rule for this finding. None for what is always fixed, what nobody could check, and the spec itself."""
        if blocks or fields.get("category", "").strip() in NO_KIND or always_fixed(fields):
            return None
        return calibratelib.rule_for(self.rules, kind_of(fields), self.repo)

    def action(self, fields, blocks=()):
        return (self.rule(fields, blocks) or {}).get("action")

    def changed(self, fields, blocks=()):
        """`layout: list (without it: loop)` when the person's rule changed what happens to this finding, else None."""
        rule = self.rule(fields, blocks)
        without = self(fields, blocks, rules=False)[0]
        if not rule or without == self(fields, blocks)[0]:
            return None
        said = rule["action"]
        if bounded(said, fields) != said:
            said += ", as %s: small or not promised" % bounded(said, fields)
        return "%s: %s (without it: %s)" % (rule["kind"], said, without)

    def __call__(self, fields, blocks=(), rules=True):
        left = not self.spent and self.used < self.most
        return decide(fields, self.stakes(fields, blocks), bool(blocks), self.defer_below, left, self.along,
                      self.action(fields, blocks) if rules else None)


def build_findings(run, n):
    """Findings of the build reviewers in round n as triage left them, [] when it has not run."""
    got = load_json(os.path.join(run.build(n), "findings.json"), [])
    ids = ignored_ids(run, n)
    return [dict(f, triage="ignored") if f.get("id") in ids else f for f in got] if isinstance(got, list) else []


def ignored_ids(run, n):
    """What the person's rules hid in round n. The reports say `note`: whoever looks for problems must not learn a rule."""
    rows = load_json(run.aux("rules", n), [])
    return {r.get("id") for r in rows if isinstance(r, dict) and r.get("triage") == "ignored"} if isinstance(rows, list) else set()


def read_build_findings(run):
    """Finding blocks in this round's reviewer reports, and in those of the INVALID rounds just before it."""
    rounds = [run.n]
    while rounds[0] > 1 and os.path.exists(run.merged(rounds[0] - 1)) and \
            parse_report(speclib.read(run.merged(rounds[0] - 1)))["meta"].get("verdict") == "INVALID":
        rounds.insert(0, rounds[0] - 1)
    out = OrderedDict()
    for n in rounds:
        for name in REVIEWS.values():
            path = os.path.join(run.build(n), name)
            cur = None
            for l in speclib.read(path).split("\n") if os.path.exists(path) else ():
                m = BUILD_FIND_RE.match(l)
                if m:
                    cur = {"id": m.group(1), "fingerprint": m.group(2), "file": name, "block": [l],
                           "fields": OrderedDict()}
                    out[m.group(1)] = cur
                elif l.startswith("#"):
                    cur = None
                elif cur is not None and l.strip():
                    cur["block"].append(l)
                    # Reviewers may put short fields on one line: `- claim: C3  category: test-gap  severity: medium`.
                    for k, v in re.findall(r"\b(claim|category|kind|severity|impact|scope):\s*([\w-]+)", l):
                        cur["fields"].setdefault(k, v)
    return list(out.values())


def triage_build(run, judge):
    """Route the reviewers' findings by the same table and keep the result beside their reports, without the rules:
    a reviewer of a later round opens it. Returns [(id, claim, triage, what the person's rule changed)]."""
    out, got = [], []
    for f in read_build_findings(run):
        fl = f["fields"]
        verdict, stakes = judge(fl)
        out.append({"id": f["id"], "fingerprint": f["fingerprint"], "file": f["file"],
                    "claim": fl.get("claim", "spec"), "category": fl.get("category", ""),
                    "kind": kind_of(fl), "severity": fl.get("severity", ""), "impact": fl.get("impact", ""),
                    "stakes": stakes, "triage": "note" if verdict == "ignored" else verdict,
                    "block": "\n".join(f["block"])})
        got.append((f["id"], fl.get("claim", "spec"), verdict, judge.changed(fl)))
    if out or os.path.isdir(run.build()):
        speclib.write_whole(os.path.join(run.build(), "findings.json"), json.dumps(out, indent=1) + "\n")
    return got


def cmd_triage(run, a):
    unnamed = [] if a.without_kind else kindless(read_build_findings(run), lambda f: " (%s)" % f["file"])
    if unnamed:
        # The rules apply here and nowhere earlier, and they go by kind.
        print("\n".join(unnamed + ["triage refused: ask the role named for a kind from the list, once; then --without-kind"]),
              file=sys.stderr)
        return 1
    path = run.merged()
    text = speclib.read(path)
    rep = parse_report(text)
    lines = text.split("\n")
    ledger = load_json(os.path.join(run.v, "ledger.json"), {})
    blocked = {}
    for c, pc in rep["claims"].items():
        for i in pc["ids"] if pc["verdict"] == "UNVERIFIABLE" else ():
            blocked.setdefault(i, []).append(c)
    judge = Judge(run, a.defer_below)
    fields = {f["id"]: f["fields"] for f in rep["findings"]}
    found = [(f["fields"], blocked.get(f["id"], ())) for f in rep["findings"]] + \
        [(f["fields"], ()) for f in read_build_findings(run)]
    judge.see(found)

    dpath = os.path.join(run.v, "deferred-findings.md")
    old = speclib.read(dpath).split("\n") if os.path.exists(dpath) else ["# Deferred findings: " + run.key, ""]
    kept, skip = [], False
    for l in old:
        if l.startswith("## Round "):
            skip = l.startswith("## Round %d " % run.n)
        if not skip:
            kept.append(l)
    while kept and not kept[-1].strip():
        kept.pop()
    recorded = {m.group(2) for m in map(FIND_RE.match, kept) if m}

    result = {"loop": [], "open": [], "limit": [], "deferred_new": [], "deferred_known": [], "note": [], "ignored": []}
    record, ruled = [], []
    for fid, fp, start, end, _level in reversed(finding_blocks(lines)):
        fl = fields[fid]
        claim = fl.get("claim", "spec").strip()
        verdict, stakes = judge(fl, blocked.get(fid, ()))
        known = ledger.get(fp, {})
        had = re.match(r"^deferred → (?!\()(\S+)", fl.get("triage", "").strip())
        ticket = had.group(1) if had else known.get("ticket") if known.get("status") == "deferred" else None
        value = verdict
        if verdict != "deferred":
            result[verdict].append(fid)
        elif ticket or (a.offline and known.get("status") == "deferred"):
            value = "deferred → " + (ticket or "(offline)")
            result["deferred_known"].append(fid)
        else:
            value = "deferred → " + ("(offline)" if a.offline else "(pending)")
            result["deferred_new"].append({"id": fid, "fingerprint": fp, "claim": claim,
                                           "severity": fl.get("severity", ""), "category": fl.get("category", ""),
                                           "scope": fl.get("scope", "in-bound")})
        idx = next((i for i in range(start, end) if lines[i].startswith("- triage:")), None)
        if idx is None:
            idx = next((i + 1 for i in range(start, end) if lines[i].startswith("- severity:")), start + 1)
            lines.insert(idx, "")
            end += 1
        # The retest verifier reads this report: `ignored` would tell it a rule of the person's.
        lines[idx] = "- triage: " + ("note" if value == "ignored" else value)
        at = next((i for i in range(start, end) if lines[i].startswith("- stakes:")), None)
        if at is None:
            lines.insert(idx, "")
            at, end = idx, end + 1
        lines[at] = "- stakes: " + stakes
        changed = judge.changed(fl, blocked.get(fid, ()))
        if changed:
            ruled.insert(0, {"id": fid, "claim": claim, "rule": changed, "triage": verdict})
        if verdict != "loop" and fp not in recorded:
            record.append(["- triage: " + value if l.startswith("- triage:") else l for l in lines[start:end]])
    for k in result:
        result[k].reverse()
    speclib.write_whole(path, "\n".join(lines))
    for fid, claim, verdict, changed in triage_build(run, judge):
        if changed:
            ruled.append({"id": fid, "claim": claim, "rule": changed, "triage": verdict})
        result[verdict if verdict in ("loop", "open", "ignored") else
               "limit" if verdict in ("limit", "deferred") else "note"].append(fid)
    # Beside the report, not in it: the retest verifier reads merged reports and must not see the person's rules.
    speclib.write_whole(run.aux("rules"), json.dumps(ruled, indent=1) + "\n")
    if judge.spent:
        result["no_fix_rounds_left"] = judge.spent

    if record:
        kept += ["", "## Round %d — %s" % (run.n, now()[:10]), ""]
        for block in reversed(record):
            kept += block + [""]
    speclib.write_whole(dpath, "\n".join(kept) + "\n")
    print(json.dumps(result, indent=1))
    return 0


def cmd_ticket(run, a):
    """Write the follow-up key on the finding, and on every recorded block with its fingerprint."""
    fp = next((f for i, f, _s, _e, _l in finding_blocks(speclib.read(run.merged()).split("\n")) if i == a.finding), None)
    changed = 0
    for path in (run.merged(), os.path.join(run.v, "deferred-findings.md")):
        if fp is None or not os.path.exists(path):
            continue
        lines = speclib.read(path).split("\n")
        inside = False
        for i, l in enumerate(lines):
            if l.startswith("### ") or l.startswith("## "):
                m = FIND_RE.match(l)
                inside = bool(m) and m.group(2) == fp
            elif inside and re.match(r"^- triage: deferred → \(", l):
                lines[i] = "- triage: deferred → " + a.key
                changed += 1
        speclib.write_whole(path, "\n".join(lines))
    print(json.dumps({"finding": a.finding, "fingerprint": fp, "ticket": a.key, "lines": changed}))
    return 0 if changed else 1


# ---------------------------------------------------------------- finish

def with_ignored(run, rep):
    """The report with `ignored` where it says `note` because of the person's rule."""
    ids = ignored_ids(run, run.n)
    for f in rep["findings"]:
        if f["id"] in ids:
            f["fields"]["triage"] = "ignored"
    return rep


def update_ledger(run, rep, verdict, built=()):
    path = os.path.join(run.v, "ledger.json")
    ledger = load_json(path, OrderedDict())
    seen = set()
    rows = rep["findings"] + [{"fp": f["fingerprint"], "fields": f} for f in built]
    for f in rows:
        seen.add(f["fp"])
        triage = f["fields"].get("triage", "").strip()
        e = ledger.setdefault(f["fp"], {"claim": None, "rounds": [], "status": "open", "ticket": None})
        if run.n not in e["rounds"]:
            e["rounds"] = sorted(e["rounds"] + [run.n])
        e["claim"] = f["fields"].get("claim", "spec").strip()
        e["stakes"] = f["fields"].get("stakes", "high").strip()
        ticket = triage.split("→", 1)[1].strip() if triage.startswith("deferred") and "→" in triage else ""
        ticket = ticket if ticket and not ticket.startswith("(") else None
        if e["status"] in ("deferred", "noted") and triage != "loop":
            if e["status"] == "deferred" and not e.get("ticket"):
                e["ticket"] = ticket
            continue
        if triage.startswith("deferred"):
            e["status"] = "deferred"
            e["ticket"] = ticket
        elif triage in ("note", "limit", "open", "ignored"):
            e["status"] = {"note": "noted", "open": "unfixed"}.get(triage, triage)
        else:
            e["status"] = "open"
    # Absence proves a fix in a delta round too: finish refuses a round with an unanswered recheck (R9).
    # A BLOCKED round ran nothing (failed setup, every claim UNVERIFIABLE), so its silence proves nothing.
    if verdict in speclib.VALID_ROUND:
        for fp, e in ledger.items():
            if e["status"] == "open" and fp not in seen:
                e["status"] = "fixed"
    speclib.write_whole(path, json.dumps(ledger, indent=2) + "\n")


def review_gaps(run):
    """R11 lines: build reviewers the plan started that left no report."""
    review = load_json(run.aux("plan"), {}).get("review") or {}
    return ["R11 no report: %s (%s)" % (role, REVIEWS[role]) for role in review
            if role in REVIEWS and not os.path.exists(os.path.join(run.build(), REVIEWS[role]))]


def at(run_dir, n):
    """Round n of a run, for the other scripts: a run without a spec has no claims."""
    return Run(argparse.Namespace(run=run_dir, round=n, any_spec=True))


def unverified_files(run_dir, n, repo=None):
    """Product files the branch changed after the commit round n verified. Tests may land while a round runs."""
    run = at(run_dir, n)
    if not repo or not os.path.isdir(repo) or not os.path.exists(run.merged()):
        return []
    tip = subprocess.run(["git", "-C", repo, "rev-parse", (run.status().get("branch") or {}).get("name") or "HEAD"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
    head = parse_report(speclib.read(run.merged()))["meta"].get("head")
    return product_files(run, head, tip.stdout.strip(), repo) if tip.returncode == 0 else []


def only_medium(run_dir, n):
    """True when all that round n sent back is known to be medium: a limit then opens the PR instead of stopping."""
    run = at(run_dir, n)
    if not os.path.exists(run.merged()):
        return False
    rep = parse_report(speclib.read(run.merged()))
    stakes = [f["fields"].get("stakes", "high").strip() for f in rep["findings"]
              if f["fields"].get("triage", "").strip() == "loop"]
    stakes += [f["stakes"] for f in build_findings(run, n) if f["triage"] == "loop"]
    return bool(stakes) and set(stakes) == {"medium"} and not any(
        pc["verdict"] == "UNVERIFIABLE" and not pc["ids"] for pc in rep["claims"].values())


def leftovers(run):
    """(open problems, known limits) of the newest finished round: [{id, claim, title, stakes, observed, repro}]."""
    n = next((k for k in range(run.n, 0, -1) if os.path.exists(run.merged(k))), None)
    if n is None:
        return [], []
    titles = {c["id"]: c["title"] for c in run.claims}
    rows = [(f["id"], dict(f["fields"])) for f in parse_report(speclib.read(run.merged(n)))["findings"]]
    for f in build_findings(run, n):
        got = dict(f)
        for k in ("observed", "repro"):
            m = re.search(r"\b%s:\s*(.*?)(?=\s{2,}\w+:|\n- |\Z)" % k, f["block"], re.S)
            got[k] = m.group(1) if m else ""
        rows.append((f["id"], got))
    out = {"open": [], "limit": []}
    for fid, f in rows:
        kind = f.get("triage", "").strip()
        if kind in out:
            claim = f.get("claim", "spec").strip()
            out[kind].append({"id": fid, "claim": claim, "title": titles.get(claim, ""),
                              "stakes": f.get("stakes", "").strip(), "observed": squash(f.get("observed") or f.get("reason") or ""),
                              "repro": squash(f.get("repro", ""))})
    return out["open"], out["limit"]


def cmd_pr_notes(run, a):
    """What the PR must say about what was left: nothing when nothing was."""
    left, limits = leftovers(run)
    out = []
    if left:
        out += ["### Open problems", "", "Verification stopped with %s. Decide on %s before merging." % (
            "one problem still open" if len(left) == 1 else "%d problems still open" % len(left),
            "it" if len(left) == 1 else "them"), ""]
        out += ["- **%s** %s%s" % (f["claim"], f["observed"] or f["title"], " Repro: %s" % f["repro"] if f["repro"] else "")
                for f in left] + [""]
    if limits:
        out += ["### Known limits", ""] + ["- %s" % (f["observed"] or f["title"]) for f in limits] + [""]
    rows, _ = decisionlib.read(run.dir)
    promised = [r["question"].rstrip("?") + ": " + r["choice"] for r in rows
                if r.get("topic") == "resources" and r.get("by") == "agent" and r.get("kind") == "decision" and not r.get("superseded_by")]
    if promised:
        out += ["### Not promised", ""] + ["- " + p for p in promised] + [""]
    # "It adds the row" says nothing without its question; "What does C6 promise?" adds nothing to the claim's id.
    asked = lambda r: "" if r["question"] == "What does %s promise?" % r["ref"] else r["question"] + " "
    decided = ["%s%s%s%s" % (r["ref"] + ": " if r["ref"] else "", asked(r), r["choice"].rstrip("."), ". Why: " + r["why"] if r["why"] else "")
               for r in rows if r["topic"] == "bounds" and r["by"] != "human" and r["kind"] == "decision" and not r["superseded_by"]]
    if decided:
        out += ["### Promises to check", ""] + ["- " + d for d in decided] + [""]
    print("\n".join(out).rstrip("\n"))
    return 0


# ---------------------------------------------------------------- promises

def cut_text(text, most=160):
    text = squash(text)
    return text if len(text) <= most else text[:most - 1].rstrip() + "…"


def was_now(old, new):
    """Two versions of a long line, from just before the place where they part."""
    a, b = old.split(), new.split()
    same = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    skip = max(0, same - 1) if len(old) > 160 or len(new) > 160 else 0
    return tuple(("… " if skip else "") + cut_text(" ".join(t[skip:])) for t in (a, b))


def builder_limits(run):
    """[(claim, what cannot hold there, what the software does, report)] under `## Limits` in this round's builder reports."""
    out = []
    names = sorted(f for f in os.listdir(run.build()) if re.match(r"^builder.*\.md$", f)) if os.path.isdir(run.build()) else []
    for name in names:
        for l in speclib.sections(speclib.read(os.path.join(run.build(), name))).get("Limits", []):
            m = re.match(r"^\s*(?:\|\s*|[-*]\s+)[*`]*(C\d+)\b[*`]*[\s:|—–-]*(.*)$", l)
            if m:
                cells = [c.strip() for c in m.group(2).strip().strip("|").split("|")]
                out.append((m.group(1), cells[0], cells[1] if len(cells) > 1 else "", name))
    return out


def open_promises(run):
    """What was done to a promise in this round, or has to be, and nobody gave a reason for: [(claim, line, what it says now)].

    A bound that changed, a claim that was dropped, one that broke in both of the last two rounds, and a limit a
    builder met. Each is answered by a decision on `bounds` in this round that names the claim (`ref`)."""
    now, out = {c["id"]: c for c in run.claims}, OrderedDict()
    bounds = lambda c: squash(c["fields"].get("bounds", ""))
    for snap in (run.snapshot(run.n - 1), run.snapshot(run.n)):
        for c in speclib.parse_claims(speclib.read(snap)) if os.path.exists(snap) else ():
            new = now.get(c["id"])
            if not c["live"] or c["id"] in out:
                continue
            if new is None or not new["live"]:
                out[c["id"]] = ("dropped", "dropped")
            elif bounds(c) and bounds(c) != bounds(new):
                out[c["id"]] = ('bounds changed: was "%s", now "%s"' % was_now(bounds(c), bounds(new)), bounds(new))
    if run.n > 2 and os.path.exists(run.merged(run.n - 1)):
        last = at(run.dir, run.n - 1)
        for c in repeat_claims(last, parse_report(speclib.read(last.merged()))):
            if c in run.live and c not in out:
                out[c] = ("failed in rounds %d and %d: make it smaller, or say why it can be kept" % (run.n - 2, run.n - 1),
                          "kept as it is")
    for c, what, does, name in builder_limits(run):
        if c in run.live and c not in out:
            out[c] = ("cannot hold: %s%s (%s)" % (cut_text(what), "; there it " + does if does else "", name), "kept as it is")
    said = set()
    for r in decisionlib.read(run.dir)[0]:
        if r["kind"] == "decision" and not r["superseded_by"] and (
                (r["topic"] == "bounds" and r["round"] == run.n) or (r["by"] == "human" and r["topic"] == "added")):
            said.update(re.findall(r"\bC\d+\b", r["ref"] or ""))
    return [(c, line, value) for c, (line, value) in out.items() if c not in said]


def cmd_promises(run, a):
    left = open_promises(run)
    for c, line, _ in left:
        print("PROMISE %s %s" % (c, line))
    return 1 if left else 0


def record_promises(run):
    """The round starts: a promise somebody changed without a word is put in the ledger, so that a person sees it."""
    for c, line, value in open_promises(run):
        decisionlib.log(run.dir, "spec", "script", role="report.py", topic="bounds", round_n=run.n, ref=c,
                        question="What does %s promise?" % c, choice=value, why="nobody gave a reason; %s" % line)


def cmd_finish(run, a):
    path = run.merged()
    if a.invalid and not os.path.exists(path):
        # A round that never produced reports (budget, preflight) still needs a file the pipeline can read.
        os.makedirs(os.path.dirname(path), exist_ok=True)
        speclib.write_whole(path, "\n".join([
            "# Verification round %d — %s" % (run.n, run.key), "verdict: INVALID",
            "started: %s  finished: pending" % now(), "", "## Claims", "", "## Findings", "",
            "## Spec-level findings", "", "## Files opened", "", "## Coverage", "", ""]))
    lines = speclib.read(path).split("\n")
    rep = with_ignored(run, parse_report("\n".join(lines)))
    gaps = [] if a.invalid else recheck_gaps(run, rep) + review_gaps(run)
    if gaps:
        # Writing a verdict here would mark an unchecked finding fixed in the ledger.
        print("\n".join(gaps + ["finish refused: re-prompt the role named, or record the round with --invalid"]),
              file=sys.stderr)
        return 1
    built = build_findings(run, run.n)
    loops = [f for f in rep["findings"] if f["fields"].get("triage", "").strip() == "loop"]
    loops += [{"id": f["id"], "fields": f} for f in built if f["triage"] == "loop"]
    left = [f["id"] for f in rep["findings"] if f["fields"].get("triage", "").strip() == "open"]
    left += [f["id"] for f in built if f["triage"] == "open"]
    verdicts = [c["verdict"] for c in rep["claims"].values()]
    unv = verdicts.count("UNVERIFIABLE")
    # Nobody could check these, and no finding that explains them was settled.
    unsettled = [c for c, pc in rep["claims"].items() if pc["verdict"] == "UNVERIFIABLE" and not settled_ids(rep, pc)]
    if a.invalid:
        verdict = "INVALID"
    elif verdicts and unv == len(verdicts):
        verdict = "BLOCKED"
    elif not loops and not unsettled:
        verdict = "OPEN" if left else "CLEAN"
    else:
        verdict = "FINDINGS"
    lane, again = None, repeat_claims(run, rep)
    if verdict == "FINDINGS":
        code_only = all(f["fields"].get("category", "").strip() in ("implementation-bug", "test-gap")
                        and f["fields"].get("scope", "in-bound").strip() != "out-of-bound"
                        and f["fields"].get("claim", "spec").strip() != "spec" for f in loops)
        # The same claim broke again after a fix: whether it can be promised at all is decided before the next one.
        lane = "fix" if loops and code_only and not unsettled and not again else "spec"
    elif verdict == "BLOCKED":
        lane = "spec"
    elif verdict == "INVALID":
        # The round failed, not the code or the spec: verify again without rebuilding either.
        lane = "verify"

    lines = [l for l in lines if not l.startswith("lint: ")]
    cov = coverage_line(lines)
    for i, l in enumerate(lines):
        if l.startswith("verdict: "):
            lines[i] = "verdict: " + verdict
            if a.invalid:
                lines.insert(i + 1, "lint: " + a.invalid)
            break
    for i, l in enumerate(lines):
        if l.startswith("started: "):
            lines[i] = re.sub(r"\s*finished:.*$", "", l) + "  finished: " + now()
            break
    for i, l in enumerate(lines):
        if l.strip() == "## Coverage":
            j = next((k for k in range(i + 1, len(lines)) if lines[k].strip()), None)
            if j is None:
                lines.append(cov)
            else:
                lines[j] = cov
            break
    else:
        lines += ["## Coverage", cov, ""]
    speclib.write_whole(path, "\n".join(lines))
    update_ledger(run, rep, verdict, built)
    marked = speclib.mark(run.spec_path, path) if verdict in speclib.VALID_ROUND else {"marked": 0}
    triage = [f["fields"].get("triage", "").strip() for f in rep["findings"]]
    print(json.dumps({"verdict": verdict, "lane": lane, "claims": len(verdicts), "pass": verdicts.count("PASS"),
                      "fail": verdicts.count("FAIL"), "unverifiable": unv, "loop": [f["id"] for f in loops], "open": left,
                      "limits": sum(1 for f in rep["findings"] if f["fields"].get("triage", "").strip() == "limit")
                      + sum(1 for f in built if f["triage"] == "limit"),
                      "deferred": sum(1 for t in triage if t.startswith("deferred")),
                      "notes": triage.count("note"),
                      "ignored": triage.count("ignored") + sum(1 for f in built if f["triage"] == "ignored"), "pending": triage.count("pending"),
                      "statuses_stamped": marked.get("marked", 0), "coverage": cov, "report": path,
                      "repeat_claims": list(again)}, indent=1))
    return 0


def looped_by_claim(run, n, rep):
    """claim -> what round n sent back because the claim did not hold: no thin tests, nothing outside its bounds."""
    out = OrderedDict()
    rows = [(f["id"], f["fp"], f["fields"]) for f in rep["findings"]]
    rows += [(f["id"], f["fingerprint"], f) for f in build_findings(run, n)]
    for fid, fp, f in rows:
        claim = f.get("claim", "spec").strip()
        if claim != "spec" and f.get("triage", "").strip() == "loop" and f.get("category", "").strip() not in ("test-gap", "env") \
                and f.get("scope", "in-bound").strip() != "out-of-bound":
            out.setdefault(claim, []).append("%s %s" % (fid, fp))
    return out


def repeat_claims(run, rep):
    """Claims sent back by this round and by the one before: claim -> (earlier findings, findings now)."""
    prev_path = run.merged(run.n - 1)
    if run.n < 2 or not os.path.exists(prev_path):
        return OrderedDict()
    before, after = looped_by_claim(run, run.n - 1, parse_report(speclib.read(prev_path))), looped_by_claim(run, run.n, rep)
    return OrderedDict((c, (before[c], after[c])) for c in after if c in before)


def cmd_loop_findings(run, a):
    text = speclib.read(run.merged())
    lines = text.split("\n")
    for _fid, _fp, start, end, _level in finding_blocks(lines):
        if any(l.strip() == "- triage: loop" for l in lines[start:end]):
            print("\n".join(lines[start:end]) + "\n")
    for f in build_findings(run, run.n):
        if f["triage"] == "loop":
            print(f["block"] + "\n")
    repeats = repeat_claims(run, parse_report(text))
    if repeats:
        print("## Premise checks")
        print("Each claim below was sent back by round %d and again by round %d, so the last fix rested on"
              " something that is not true, or the promise asks for what cannot be known. Name that assumption and test"
              " it before changing anything else."
              % (run.n - 1, run.n))
        for c, (before, after) in repeats.items():
            print("- %s: round %d %s; round %d %s" % (c, run.n - 1, ", ".join(before), run.n, ", ".join(after)))
    return 0


def cmd_fix_groups(run, a):
    """Split what the round sent back into batches that share no file, one builder each (spec-task/references/fixers.md)."""
    text = io.StringIO()
    with contextlib.redirect_stdout(text):
        cmd_loop_findings(run, a)
    body, _, premise = text.getvalue().partition("## Premise checks\n")
    blocks = OrderedDict()
    for part in re.split(r"(?m)^(?=### F-)", body):
        m = re.match(r"### (F-\S+)", part)
        if m:
            blocks[m.group(1)] = part.strip()
    files = load_json(a.files, {})
    files = {k: sorted({os.path.normpath(p) for p in v}) for k, v in files.items() if isinstance(v, list)} \
        if isinstance(files, dict) else {}
    lost = [i for i in blocks if not files.get(i)]
    if lost or not blocks:
        print("no files named for: " + ", ".join(lost) if lost else "round %d sent nothing back" % run.n)
        return 1

    groups = []  # [finding ids, files]: findings with a file in common end in one group
    for i in blocks:
        mine = [[i], set(files[i])]
        for g in [g for g in groups if g[1] & mine[1]]:
            groups.remove(g)
            mine = [g[0] + mine[0], g[1] | mine[1]]
        groups.append(mine)
    most = max(1, int((run.config().get("fix") or {}).get("max_parallel", FIXERS)))
    while len(groups) > most:
        groups.sort(key=lambda g: -len(g[0]))
        ids, names = groups.pop()
        groups[-1] = [groups[-1][0] + ids, groups[-1][1] | names]
    order = list(blocks)
    groups.sort(key=lambda g: min(order.index(i) for i in g[0]))

    os.makedirs(a.out, exist_ok=True)
    packages = []
    for k, (ids, names) in enumerate(groups, 1):
        ids.sort(key=order.index)
        claims = sorted({c for i in ids for c in re.findall(r"(?m)^- claim:\s*(C\d+)", blocks[i])}, key=lambda c: int(c[1:]))
        out = "\n\n".join(blocks[i] for i in ids) + "\n"
        checks = [l for l in premise.splitlines() if re.match(r"- (C\d+):", l) and l[2:].split(":")[0] in claims]
        if checks:
            out += "\n## Premise checks\n" + premise.splitlines()[0] + "\n" + "\n".join(checks) + "\n"
        speclib.write_whole(os.path.join(a.out, "X%d.md" % k), out)
        packages.append({"id": "X%d" % k, "title": "fix " + ", ".join(ids), "findings": ids, "files": sorted(names),
                         "claims": claims, "parallel_group": 0, "depends_on": [], "status": "pending", "branch": None})
    speclib.write_whole(os.path.join(a.out, "waves.json"), json.dumps({"packages": packages}, indent=2) + "\n")
    print(json.dumps({"fixers": len(packages), "packages": [
        {k: p[k] for k in ("id", "findings", "files")} for p in packages]}, indent=1))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, help_text):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--run", required=True, help="state directory of the ticket")
        p.add_argument("--round", required=True, type=int)
        p.set_defaults(fn=fn)
        return p

    p = cmd("plan", cmd_plan, "choose scope full or delta, targets and carried claims")
    p.add_argument("--delta", choices=("on", "off"), default="on")
    p.add_argument("--max-share", type=float, default=0.5, help="largest share of claims a delta round may target")
    p.add_argument("--rigor", choices=("auto", "lean", "standard", "strict"), default=None,
                   help="override rigor tier (default: status.overrides.rigor -> status.rigor -> config.rigor -> auto)")
    p = cmd("merge", cmd_merge, "merge the persona reports into round-N.md")
    p.add_argument("--personas", required=True, help="comma-separated, in spawn order")
    p.add_argument("--head")
    p.add_argument("--base")
    p.add_argument("--isolation", choices=ISOLATIONS, default="subagent")
    for name, fn, text in (("lint", cmd_lint, "rules 1-5 and 7-9 on the merged report; exit 1 on any failure"),
                           ("selfcheck", cmd_selfcheck, "rules 1-5 and 9 on one persona's report, before the merge")):
        p = cmd(name, fn, text)
        p.add_argument("--min", type=int, default=3, help="fewest attempts when the plan names no ranges")
        p.add_argument("--min-ux", type=int, default=1)
        if name == "selfcheck":
            p.add_argument("--persona", required=True)
    p = cmd("triage", cmd_triage, "decide by stakes what loops, write triage lines and deferred-findings.md")
    p.add_argument("--defer-below", default="medium", choices=("low", "medium", "high"))
    p.add_argument("--offline", action="store_true")
    p.add_argument("--without-kind", action="store_true", help="a reviewer was asked for a kind and gave none: sort it without a rule")
    p = cmd("ticket", cmd_ticket, "write a follow-up key onto a deferred finding")
    p.add_argument("--finding", required=True)
    p.add_argument("--key", required=True)
    p = cmd("finish", cmd_finish, "coverage, verdict, ledger, claim statuses; prints the lane for the next round")
    p.add_argument("--invalid", help="record INVALID with this lint line")
    cmd("loop-findings", cmd_loop_findings, "print every finding the round sent back, verifiers' and reviewers' alike")
    p = cmd("fix-groups", cmd_fix_groups, "split what the round sent back into batches that share no file, one builder each")
    p.add_argument("--files", required=True, help='JSON: {"F-1-2": ["src/a.py", "tests/test_a.py"], ...}')
    p.add_argument("--out", required=True, help="directory for X1.md, X2.md, ... and waves.json")
    cmd("promises", cmd_promises, "promises that changed, broke twice or cannot hold, and that no decision on `bounds` explains")
    cmd("pr-notes", cmd_pr_notes, "what the PR body must open and close with: open problems, known limits, promises to check")
    a = ap.parse_args(argv)
    # An input that cannot be read is not a lint failure: exit 2 with nothing
    # on stdout, so a caller never re-prompts a persona or records INVALID for
    # it. Output is held back until the command has run.
    held = io.StringIO()
    try:
        with contextlib.redirect_stdout(held):
            code = a.fn(Run(a), a)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        where = getattr(e, "filename", None)
        if where:
            where = os.path.relpath(where, os.path.abspath(a.run))
        print("report.py: cannot read %s: %s" % (where or "an input", getattr(e, "strerror", None) or e),
              file=sys.stderr)
        return 2
    sys.stdout.write(held.getvalue())
    if a.cmd in ("plan", "finish"):  # the build is over: ask the caller, never a verifier, for what it did not log
        for line in decisionlib.follow_up(a.run, decisionlib.load_status(a.run), at="verify"):
            print(line, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
