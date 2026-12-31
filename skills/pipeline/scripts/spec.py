#!/usr/bin/env python3
"""spec.md tools: lint, freeze, claims, ic-diff, mark. Format: references/spec-format.md."""
import argparse
import json
import os
import re
import sys

CLAIM_RE = re.compile(r"^### (C\d+):\s*(.*)$")
FIELD_RE = re.compile(r"^- ([a-z][a-z ]*?):\s?(.*)$")
SOURCE_EXT = "java|kt|ts|tsx|js|py|go|rs|rb|cs|swift|scala"
REQUIRED = ("type", "verify", "expect", "bounds", "check")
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
    """Claim id -> block text without the status and source lines, whitespace-normalised.

    Neither says what the claim promises: `source:` gains a finding id or an intent check whenever one is
    cited, which would make the claim a delta target although nothing it promises changed.
    """
    lines = text.split("\n")
    out = {}
    for c in parse_claims(text):
        body, skip = [], False
        for l in lines[c["start"]:c["end"] + 1]:
            if l.startswith("- "):
                skip = l.startswith(("- status:", "- source:"))
            if not skip and l.strip():
                body.append(l.strip())
        out[c["id"]] = "\n".join(body)
    return out


def changed_claims(old_text, new_text):
    """Ids that are new or whose text differs between two versions of the spec."""
    old, new = claim_bodies(old_text), claim_bodies(new_text)
    return sorted((c for c in new if old.get(c) != new[c]), key=lambda c: int(c[1:]))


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
    if not m or not v or v.group(1) not in ("CLEAN", "FINDINGS"):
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
    a = ap.parse_args(argv)

    if a.cmd == "freeze":
        problems = frozen(os.path.abspath(a.run), a.round)
        for line in problems:
            print(line)
        return 1 if problems else 0
    if a.cmd == "lint":
        problems = lint(read(a.spec))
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
