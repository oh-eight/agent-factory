#!/usr/bin/env python3
"""spec.md tools: lint, freeze, claims, ic-diff, mark, stakes, drop. Format: references/spec-format.md."""
import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import decisions as decisionlib  # noqa: E402

CLAIM_RE = re.compile(r"^### (C\d+):\s*(.*)$")
FIELD_RE = re.compile(r"^- ([a-z][a-z ]*?):\s?(.*)$")
SOURCE_EXT = "java|kt|ts|tsx|js|py|go|rs|rb|cs|swift|scala"
REQUIRED = ("type", "verify", "expect", "bounds", "check")
STAKES = ("low", "medium", "high")
STAKES_RE = re.compile(r"^(low|medium|high)\b[\s:(—–-]*(.*?)\)?\s*$", re.I)
ORIGIN_RE = re.compile(r"^(ticket|assumed|added)\b[\s:(—–-]*(.*?)\)?\s*$", re.I)
VALID_ROUND = ("CLEAN", "OPEN", "FINDINGS")  # verdicts of a round that said something about the code
HEAD_RE = re.compile(r"^### (C\d+)\s+[—–-]\s+(PASS|FAIL|UNVERIFIABLE)\b(.*)$")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def write_whole(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def sections(text):
    """Level-2 heading -> list of body lines."""
    out, name = {}, None
    for line in text.split("\n"):
        m = re.match(r"^## (.+?)\s*$", line)
        if m:
            name = m.group(1)
            out.setdefault(name, [])
        elif name is not None:
            out[name].append(line)
    return out


def parse_claims(text):
    """Claims in file order: id, title, fields, live, first and last line index."""
    lines = text.split("\n")
    claims, cur, field = [], None, None
    for i, line in enumerate(lines):
        m = CLAIM_RE.match(line)
        if m:
            cur = {"id": m.group(1), "title": m.group(2).strip(), "fields": {}, "start": i, "end": i}
            claims.append(cur)
            field = None
            continue
        if line.startswith("## ") or line.startswith("### "):
            cur, field = None, None
            continue
        if cur is None:
            continue
        f = FIELD_RE.match(line)
        if f:
            field = f.group(1)
            cur["fields"].setdefault(field, f.group(2).strip())
            cur["end"] = i
        elif field and line.startswith(" ") and line.strip():
            cur["fields"][field] = (cur["fields"][field] + " " + line.strip()).strip()
            cur["end"] = i
    for c in claims:
        c["live"] = not c["fields"].get("status", "").startswith("removed-")
    return claims


def check_command(check):
    """The shell command of a `check:` value, or None for `none (...)`."""
    c = check.strip()
    if not c or c.lower().startswith("none"):
        return None
    if len(c) > 1 and c.startswith("`") and c.endswith("`") and c.count("`") == 2:
        c = c[1:-1]
    return c


def live_ids(text):
    return [c["id"] for c in parse_claims(text) if c["live"]]


def claim_bodies(text):
    """Claim id -> block text without the lines that do not say what the claim promises, whitespace-normalised.

    `source:` gains a finding id or an intent check whenever one is cited, and `stakes:` and `origin:` say how
    much the promise matters and whose it is; none of them makes the claim a delta target.
    """
    lines = text.split("\n")
    out = {}
    for c in parse_claims(text):
        body, skip = [], False
        for l in lines[c["start"]:c["end"] + 1]:
            if l.startswith("- "):
                skip = l.startswith(("- status:", "- source:", "- stakes:", "- origin:"))
            if not skip and l.strip():
                body.append(l.strip())
        out[c["id"]] = "\n".join(body)
    return out


def changed_claims(old_text, new_text):
    """Ids that are new or whose text differs between two versions of the spec."""
    old, new = claim_bodies(old_text), claim_bodies(new_text)
    return sorted((c for c in new if old.get(c) != new[c]), key=lambda c: int(c[1:]))


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def always_high(config, repo=None):
    """`stakes.always_high`: a list of areas, or an object of owner/repo (`*` for every repository) -> list."""
    stakes = config.get("stakes") if isinstance(config, dict) else None
    raw = stakes.get("always_high") if isinstance(stakes, dict) else None
    if isinstance(raw, dict):
        raw = [a for key in ("*", repo) for a in (raw.get(key) or [])]
    if not isinstance(raw, list):
        return []
    return [str(a).strip() for a in raw if str(a).strip()]


def stakes_of(claim, areas=()):
    """(stakes, why) of a claim: a person's word, then a configured area, then the spec's own line.

    A claim whose stakes are missing or unreadable is high: nobody said that its failure is harmless.
    """
    m = STAKES_RE.match(claim["fields"].get("stakes", ""))
    if m and m.group(2).lower().startswith("person"):
        return m.group(1).lower(), m.group(2)
    text = " ".join([claim["title"]] + [claim["fields"].get(f, "") for f in ("verify", "expect", "bounds")])
    for area in areas:
        if re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(area), text, re.I):
            return "high", "always high here: " + area
    return (m.group(1).lower(), m.group(2)) if m else ("high", "no stakes given")


def origin_of(claim):
    """(ticket | assumed | added | None, the rest of the line)."""
    m = ORIGIN_RE.match(claim["fields"].get("origin", ""))
    return (m.group(1).lower(), m.group(2)) if m else (None, claim["fields"].get("origin", ""))


def repo_name(status):
    repo = status.get("repo") if isinstance(status, dict) else None
    return repo.get("remote") if isinstance(repo, dict) else None


def home_of(run_dir):
    """The factory home a run directory is in."""
    parent = os.path.dirname(os.path.abspath(run_dir))
    return os.path.dirname(parent) if os.path.basename(parent) in ("_epics", "_drafts") else parent


def run_config(run_dir):
    return load_json(os.path.join(home_of(run_dir), "config.json"), {})


def run_stakes(run_dir, claims, status=None, config=None):
    """Claim id -> stakes for this run, with the configured areas applied."""
    status = load_json(os.path.join(run_dir, "status.json"), {}) if status is None else status
    config = run_config(run_dir) if config is None else config
    areas = always_high(config, repo_name(status))
    return {c["id"]: stakes_of(c, areas)[0] for c in claims}


GUESS_RE = re.compile(r"\((?:assumed|inferred|drafted)\)", re.I)
AC_RE = re.compile(r"^\s*[-*]?\s*\**(AC-\d+)\b\**[:.\s]*(.*)$", re.M)
NUM = r"\d[\d,._]*\s?"
QUANTITIES = (
    re.compile(NUM + r"(?:[KMGT]i?B|bytes|(?:kilo|mega|giga)bytes)\b", re.I),
    re.compile(r"(?:within|under|below|(?:in )?less than|at most|no more than|faster than)\s+(?P<q>" + NUM +
               r"(?:ms|milliseconds?|s|secs?|seconds?|min|minutes?|h|hours?))\b", re.I),
    re.compile(NUM + r"(?:concurrent|simultaneous|parallel)\b", re.I),
    re.compile(NUM + r"(?:\w+\s?(?:/|per )\s?(?:s|sec|second|min|minute|hour)\b|rps\b|qps\b)", re.I),
)
MEMORY_RE = re.compile(r"\b(?:(?:un)?bounded |constant )?(?:memory|RAM|heap)\b", re.I)


def criteria(run_dir):
    """AC id -> its text, from intake.md, then context.md for a ticket that has no numbered ones there."""
    out = {}
    for name in ("intake.md", "context.md"):
        path = os.path.join(run_dir, name)
        for m in AC_RE.finditer(read(path)) if os.path.exists(path) else ():
            out.setdefault(m.group(1), m.group(2).strip())
    return out


def asked_text(run_dir):
    """What the user said: the brief, its sources and their answers, without the lines an agent guessed."""
    paths = [os.path.join(run_dir, n) for n in ("intake.md", "brief.md")]
    src = os.path.join(run_dir, "sources")
    paths += [os.path.join(src, n) for n in sorted(os.listdir(src))] if os.path.isdir(src) else []
    out, skip = [], False
    for path in paths:
        for line in read(path).split("\n") if os.path.isfile(path) else ():
            if line.startswith("#"):
                skip = bool(re.match(r"^#+\s+Assumptions\b", line, re.I))
            if not skip and not GUESS_RE.search(line):
                out.append(line)
    rows, _ = decisionlib.read(run_dir)
    out += ["%s %s" % (r.get("question"), r.get("choice")) for r in rows if r.get("by") == "human"]
    return "\n".join(out)


def quantities(text):
    """Memory, size, time and load figures in a text, as written."""
    return [(m.groupdict().get("q") or m.group(0)).strip() for q in QUANTITIES for m in q.finditer(text)]


def squeeze(text):
    return re.sub(r"[\s,_]+", "", text).lower()


def resource_problems(claim, asked):
    """Limits on memory, time, size or load that the user never asked for, in what the claim promises."""
    security = claim["fields"].get("type", "").strip() == "security"
    promise = claim["title"] + "\n" + claim["fields"].get("expect", "")
    within = re.split(r"\bout:", claim["fields"].get("bounds", ""))[0]
    known, out = squeeze(asked), []
    found = [q for q in quantities(promise + ("\n" + within if security else "")) if squeeze(q) not in known]
    memory = MEMORY_RE.search(promise + "\n" + within)
    if memory and (security or not re.search(r"\b(?:memory|RAM|heap)\b", asked, re.I)):
        found.append(memory.group(0))
    for q in dict.fromkeys(found):
        out.append('RESOURCE %s "%s": %s' % (claim["id"], q, (
            "a security claim carries no resource limit; drop it, or give one the user asked for its own claim"
            if security else "the user asked for no such limit; drop it and log it as not promised (how long a test waits belongs in verify)")))
    return out


def started_on(status):
    m = re.match(r"^(\d+)\.(\d+)", str(status.get("factory_version") or "")) if isinstance(status, dict) else None
    return (int(m.group(1)), int(m.group(2))) if m else None


def before_stakes(status):
    """True for a run started on a factory whose specs had neither stakes nor origin."""
    at = started_on(status)
    return at is not None and at < (0, 5)


def has_stakes(status):
    """True for a run known to have started on a factory with stakes; an unknown version is neither."""
    at = started_on(status)
    return at is not None and at >= (0, 5)


def lint_run(run_dir, text):
    """What lint() cannot see from the spec alone: stakes, origin against the criteria, resource promises."""
    status = load_json(os.path.join(run_dir, "status.json"), {})
    claims = [c for c in parse_claims(text) if c["live"]]
    if before_stakes(status) and not any(c["fields"].get("stakes") or c["fields"].get("origin") for c in claims):
        return []
    acs, asked, out = criteria(run_dir), asked_text(run_dir), []
    rows, _ = decisionlib.read(run_dir)
    by_person = {r.get("ref") for r in rows if r.get("by") == "human" and r.get("topic") == "stakes"}
    for c in claims:
        raw = c["fields"].get("stakes", "")
        m = STAKES_RE.match(raw)
        if not m:
            out.append("STAKES %s %s" % (c["id"], 'unreadable "%s"' % raw if raw else "missing"))
        elif not m.group(2):
            out.append("STAKES %s gives no reason" % c["id"])
        elif m.group(2).lower().startswith("person") and c["id"] not in by_person:
            out.append("STAKES %s says a person set it, but no person did (decisions.jsonl)" % c["id"])
        kind, rest = origin_of(c)
        cited = re.findall(r"AC-\d+", rest)
        if kind is None:
            out.append("ORIGIN %s %s" % (c["id"], 'unreadable "%s"' % rest if rest else "missing"))
        elif kind == "added":
            if not rest:
                out.append("ORIGIN %s is added and does not say why" % c["id"])
        elif not cited:
            out.append("ORIGIN %s says %s and names no criterion" % (c["id"], kind))
        for ac in cited if kind in ("ticket", "assumed") else ():
            if ac not in acs:
                out.append("ORIGIN %s cites %s, which the ticket does not have" % (c["id"], ac))
            elif kind == "ticket" and GUESS_RE.search(acs[ac]):
                out.append("ORIGIN %s says ticket, but %s is a guess: say assumed" % (c["id"], ac))
        out += resource_problems(c, asked)
    return out


def front_door(run_dir):
    return "/factory " + os.path.basename(os.path.abspath(run_dir))


def log_claims(run_dir, text):
    """Put the stakes, and each claim nobody asked for, in the ledger; the same answer is not written twice."""
    status = load_json(os.path.join(run_dir, "status.json"), {})
    rnd = status.get("round")
    claims = [c for c in parse_claims(text) if c["live"]]
    if not any(c["fields"].get("stakes") for c in claims):
        return
    areas = always_high(run_config(run_dir), repo_name(status))
    levels = {c["id"]: stakes_of(c, areas) for c in claims}
    cmd = front_door(run_dir)
    decisionlib.log(
        run_dir, "spec", "agent", role="spec-writer", topic="stakes", replace=True, round_n=rnd,
        question="How much does each claim matter?",
        choice="; ".join("%s: %s" % (s, ", ".join(i for i, l in levels.items() if l[0] == s) or "none")
                         for s in reversed(STAKES)),
        why="; ".join("%s %s" % (i, why) for i, (s, why) in levels.items() if s == "high") or "nothing here is high",
        change=cmd + " stakes C<n> high|medium|low")
    for c in claims:
        kind, rest = origin_of(c)
        if kind == "added":
            decisionlib.log(
                run_dir, "spec", "agent", role="spec-writer", topic="added", ref=c["id"], assumed=True, replace=True,
                round_n=rnd, question="Keep %s, which the ticket does not ask for?" % c["id"],
                choice="keep: " + c["title"], alternatives=["drop it"], why=rest or None, change=cmd + " drop " + c["id"])


def set_field(text, cid, field, value):
    """`text` with `- field: value` on the claim, or None when there is no such live claim."""
    lines = text.split("\n")
    c = next((c for c in parse_claims(text) if c["id"] == cid and c["live"]), None)
    if c is None:
        return None
    idx = [i for i in range(c["start"], c["end"] + 1) if lines[i].startswith("- %s:" % field)]
    line = "- %s: %s" % (field, value)
    if idx:
        end = idx[0] + 1
        while end <= c["end"] and lines[end].startswith(" "):
            end += 1
        lines[idx[0]:end] = [line]
    else:
        lines.insert(c["end"] + 1, line)
    return "\n".join(lines)


def person_change(run_dir, cid, stakes=None, why=None):
    """A person sets a claim's stakes or, with none given, drops it. Returns what was done, or None."""
    path = os.path.join(run_dir, "spec.md")
    text = read(path) if os.path.exists(path) else ""
    value = "%s (person%s)" % (stakes, ": " + why if why else "") if stakes else "removed-dropped"
    new = set_field(text, cid, "stakes" if stakes else "status", value)
    if new is None:
        return None
    if re.search(r"^## Changelog\s*$", new, re.M):
        new = new.rstrip("\n") + "\n- %s %s by a person\n" % (cid, "stakes set to " + stakes if stakes else "dropped")
    write_whole(path, new)
    status = load_json(os.path.join(run_dir, "status.json"), {})
    decisionlib.log(
        run_dir, "spec", "human", topic="stakes" if stakes else "added", ref=cid, replace=True,
        round_n=status.get("round"),
        question="How much does %s matter?" % cid if stakes else
        "Keep %s, which the ticket does not ask for?" % cid, choice=stakes or "drop it", why=why)
    import calibrate  # it imports this module
    calibrate.noticed(run_dir, "stakes" if stakes else "drop", cid, {"high": "fix", "medium": "fix-once"}.get(stakes, "list"))
    return "%s stakes %s" % (cid, stakes) if stakes else "%s dropped" % cid


CLAIM_INSTRUCTION = re.compile(
    r"^(?:drop\s+(?P<drop>C\d+)|stakes\s+(?P<c>C\d+)\s+(?P<s>high|medium|low)\b[\s:,.—–-]*(?P<why>.*))\s*\.?$",
    re.I | re.S)


FIX_INSTRUCTION = re.compile(r"^fix\s+(F-\d+-(?:[\w-]+-)?\d+)\b", re.I)


def apply_instructions(run_dir, texts):
    """The instructions among `texts` that change one claim, applied to spec.md; the ones that took effect.

    `fix F-2-3` is for the next stage, so it is not among them; what it says about the person is recorded."""
    done = []
    for text in texts:
        m = FIX_INSTRUCTION.match(text.strip())
        if m:
            import calibrate  # it imports this module
            ref = "F" + m.group(1)[1:]
            calibrate.noticed(run_dir, "fix", ref, "fix-once", finding=ref)
            continue
        m = CLAIM_INSTRUCTION.match(text.strip())
        if m and person_change(run_dir, (m.group("drop") or m.group("c")).upper(),
                               (m.group("s") or "").lower() or None, (m.group("why") or "").strip() or None):
            done.append(text)
    return done


def lint(text):
    problems = []
    claims = parse_claims(text)
    if not claims:
        problems.append("NO CLAIMS")
    seen = set()
    for c in claims:
        if c["id"] in seen:
            problems.append("DUPLICATE " + c["id"])
        seen.add(c["id"])
        if not c["live"]:
            continue
        missing = [f for f in REQUIRED if not c["fields"].get(f)]
        if missing:
            problems.append("INCOMPLETE %s missing %s" % (c["id"], ", ".join(missing)))
    secs = sections(text)
    if "How to run" not in secs:
        problems.append("NO HOW TO RUN")
    entry = "\n".join(secs.get("Entry points", []))
    paths = set()
    for c in claims:
        for tok in re.findall(r"[^\s]+\.(?:%s)\b" % SOURCE_EXT, c["fields"].get("verify", "")):
            paths.add(tok.lstrip("`'\"(./"))
    for p in sorted(paths):
        if p not in entry:
            problems.append("SOURCE IN VERIFY " + p)
    return problems


def frozen(run_dir, n):
    """Claims added since the round N-1 snapshot whose `source:` earns no place after round 1.

    A new claim needs a finding some verification round sent back (`triage: loop`), a finding
    from outside the verifiers (a build role, a nurse or a failed check: `F-3-qa-1`, `F-3-ci-1`),
    or an instruction. A claim an earlier round already gave a verdict is not new, even when it
    was added after that round's snapshot.
    """
    snap = os.path.join(run_dir, "history", "spec-round-%d.md" % (n - 1))
    if n < 2 or not os.path.exists(snap):
        return []
    old = {c["id"] for c in parse_claims(read(snap))}
    sent_back = set()
    vdir = os.path.join(run_dir, "verification")
    for name in sorted(os.listdir(vdir)) if os.path.isdir(vdir) else []:
        m = re.match(r"^round-(\d+)\.md$", name)
        if m and int(m.group(1)) < n:
            for block in re.split(r"^### ", read(os.path.join(vdir, name)), flags=re.M)[1:]:
                m = re.match(r"(F-\d+-\d+)\s", block)
                if m and re.search(r"^- triage: loop\s*$", block, re.M):
                    sent_back.add(m.group(1))
                h = HEAD_RE.match("### " + block.split("\n", 1)[0])
                if h:
                    old.add(h.group(1))
    out = []
    for c in parse_claims(read(os.path.join(run_dir, "spec.md"))):
        src = c["fields"].get("source", "")
        if not c["live"] or c["id"] in old or set(re.findall(r"F-\d+-\d+\b", src)) & sent_back:
            continue
        if re.search(r"F-\d+-[A-Za-z]", src) or re.search(r"\binstruction\b", src, re.I):
            continue
        out.append('FROZEN %s source "%s"' % (c["id"], src or "none"))
    return out


def intent_checks(text):
    """{IC id: first line, squashed and lowercased}."""
    return {m.group(1): re.sub(r"\s+", " ", m.group(2)).strip().lower()
            for m in re.finditer(r"^### (IC-\d+)\b[:.\s]*(.*)$", text, re.M)}


def uncited_checks(checks_text, spec_text, previous_text=None):
    """Ids the spec does not cite, then with a previous round's checks, `IC-n reworded` for a cited id whose
    first line changed since: the spec's citation may mean the old check."""
    now = intent_checks(checks_text)
    ids = sorted(now, key=lambda s: int(s[3:]))
    cited = set(re.findall(r"IC-\d+\b", spec_text))
    out = [i for i in ids if i not in cited]
    if previous_text is not None:
        old = intent_checks(previous_text)
        out += ["%s reworded" % i for i in ids if i in cited and i in old and old[i] != now[i]]
    return out


def mark(spec_path, report_path):
    """Stamp pass-rN / fail-rN on each claim from a merged report."""
    report = read(report_path)
    m = re.search(r"^# Verification round (\d+)", report, re.M)
    v = re.search(r"^verdict: (\w+)", report, re.M)
    if not m or not v or v.group(1) not in VALID_ROUND:
        return {"marked": 0, "skipped": "report is not a valid round"}
    n = m.group(1)
    status = {}
    for line in report.split("\n"):
        h = HEAD_RE.match(line)
        if not h:
            continue
        carried = re.search(r"\(carried r(\d+)\)", h.group(3))
        if h.group(2) == "PASS":
            status[h.group(1)] = "pass-r" + (carried.group(1) if carried else n)
        else:
            status[h.group(1)] = "fail-r" + n
    text = read(spec_path)
    lines = text.split("\n")
    marked = 0
    for c in reversed(parse_claims(text)):
        if not c["live"] or c["id"] not in status:
            continue
        new = "- status: " + status[c["id"]]
        idx = [i for i in range(c["start"], c["end"] + 1) if lines[i].startswith("- status:")]
        if idx:
            if lines[idx[0]] != new:
                lines[idx[0]] = new
                marked += 1
        else:
            lines.insert(c["end"] + 1, new)
            marked += 1
    write_whole(spec_path, "\n".join(lines))
    return {"marked": marked, "round": int(n)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("lint", help="print one line per problem; exit 1 when any")
    p.add_argument("spec")
    p.add_argument("--run", help="state directory: also check stakes, origin and resource promises against the "
                                 "ticket, and log the stakes and the added claims once nothing is wrong")
    p = sub.add_parser("claims", help="claims as JSON")
    p.add_argument("spec")
    p = sub.add_parser("ic-diff", help="intent checks the spec does not cite, one per line")
    p.add_argument("--checks", required=True)
    p.add_argument("--spec", required=True)
    p.add_argument("--previous", help="the previous round's intent-checks.md: also print cited ids that changed")
    p = sub.add_parser("mark", help="stamp pass-rN / fail-rN from a merged report")
    p.add_argument("--spec", required=True)
    p.add_argument("--report", required=True)
    p = sub.add_parser("freeze", help="claims added after round 1 that no looped finding asked for; exit 1 when any")
    p.add_argument("--run", required=True, help="state directory of the ticket")
    p.add_argument("--round", required=True, type=int)
    p = sub.add_parser("stakes", help="a person sets how much a claim matters")
    p.add_argument("--run", required=True)
    p.add_argument("--claim", required=True)
    p.add_argument("--set", required=True, choices=STAKES)
    p.add_argument("--why")
    p = sub.add_parser("drop", help="a person drops a claim")
    p.add_argument("--run", required=True)
    p.add_argument("--claim", required=True)
    p.add_argument("--why")
    a = ap.parse_args(argv)

    if a.cmd in ("stakes", "drop"):
        done = person_change(a.run, a.claim.upper(), getattr(a, "set", None), a.why)
        print(done or "no live claim %s" % a.claim)
        return 0 if done else 1
    if a.cmd == "freeze":
        problems = frozen(os.path.abspath(a.run), a.round)
        for line in problems:
            print(line)
        return 1 if problems else 0
    if a.cmd == "lint":
        problems = lint(read(a.spec)) + (lint_run(a.run, read(a.spec)) if a.run else [])
        if a.run and not problems:
            log_claims(a.run, read(a.spec))
        for line in problems:
            print(line)
        return 1 if problems else 0
    if a.cmd == "claims":
        out = [{"id": c["id"], "title": c["title"], "live": c["live"], **c["fields"]}
               for c in parse_claims(read(a.spec))]
        print(json.dumps(out, indent=1))
        return 0
    if a.cmd == "ic-diff":
        for i in uncited_checks(read(a.checks), read(a.spec), read(a.previous) if a.previous else None):
            print(i)
        return 0
    if a.cmd == "mark":
        print(json.dumps(mark(a.spec, a.report)))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
