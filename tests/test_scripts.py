#!/usr/bin/env python3
"""Tests for skills/pipeline/scripts. Run: python3 tests/test_scripts.py"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "pipeline", "scripts")
sys.dont_write_bytecode = True
sys.path.insert(0, SCRIPTS)
import calibrate  # noqa: E402
import dashboard  # noqa: E402
import decisions  # noqa: E402
import directives  # noqa: E402
import mutate  # noqa: E402
import pain_points  # noqa: E402
import report  # noqa: E402
import spec as speclib  # noqa: E402
import split_pr  # noqa: E402
import waves  # noqa: E402

SPEC = """# Spec: TOY-1
round: 1

## Scope
Sum the numbers given as arguments.

## How to run
- setup: none
- test: python3 -m unittest -q test_calc

## Entry points
- calc.py

## Claims
### C1: adds integers
- type: functional
- verify: `python3 calc.py 1 2 3`
- expect: prints 6
- bounds: integers from -1000 to 1000, up to 10 arguments; out: floats
- check: test "$(python3 calc.py 1 2 3)" = 6
- source: AC-1
- stakes: medium (a wrong sum)
- origin: ticket (AC-1)
- status: built

### C2: rejects words
- type: negative
- verify: `python3 calc.py a`
- expect: exit 2
- bounds: any argument that is not an integer; out: none
- check: ! python3 calc.py a
- source: AC-2
- stakes: high (guards the rest)
- origin: ticket (AC-2)
- status: built

### C3: output is readable
- type: ux
- verify: read the output
- expect: one number on one line
- bounds: a terminal 80 columns wide; out: other widths
- check: none (needs eyes)
- source: AC-3
- stakes: medium (people read it)
- origin: ticket (AC-3)
- status: built

### C4: dropped idea
- type: functional
- verify: n/a
- expect: n/a
- status: removed-r1

### C5: adds one number
- type: functional
- verify: `python3 calc.py 7`
- expect: prints 7
- bounds: one integer from -1000 to 1000; out: floats
- check: test "$(python3 calc.py 7)" = 7
- source: AC-1
- stakes: medium (a wrong sum)
- origin: ticket (AC-1)
- status: built

### C6: adds nothing
- type: functional
- verify: `python3 calc.py`
- expect: prints 0
- bounds: no arguments; out: none
- check: test "$(python3 calc.py)" = 0
- source: AC-1
- stakes: medium (a wrong sum)
- origin: ticket (AC-1)
- status: built

## Changelog
- r1: created, 5 claims
"""

HEAD_2 = "fff999"  # the commit rounds after the first run at; round 1 reports say abc123
HEADER = """# Verification round {n} — TOY-1
verdict: FINDINGS
head: abc123  base: def456  spec_hash: x
isolation: subagent
personas: {p}
scope: {scope}
started: 2026-01-01T00:00:00Z  finished: 2026-01-01T00:10:00Z

## Environment
- ran the commands of How to run as written

## Claims
"""


def passed(claim, persona, n=3, hyphen="-"):
    lines = ["### %s %s PASS" % (claim, hyphen), "- baseline: ran verify → as expected", "- attempts (%s):" % persona]
    lines += ["  %d. input %d → fine → held" % (i, i) for i in range(1, n + 1)]
    return "\n".join(lines) + "\n\n"


FUZZER_1 = HEADER.format(n=1, p="fuzzer", scope="full") + passed("C1", "fuzzer", 2) + """### C2 - FAIL → F-1-1
- baseline: `python3 calc.py a` → exit 0, differs from expect

""" + passed("C3", "fuzzer", 1) + passed("C5", "fuzzer") + passed("C6", "fuzzer") + """## Findings
### F-1-1  fingerprint: c2-word-accepted  repeat-of: none
- claim: C2
- category: implementation-bug
- kind: wrong-result
- severity: high
- scope: in-bound
- repro: python3 calc.py a; echo $?
- observed: exit 0
- expected: exit 2

### F-1-2  fingerprint: c1-float-crash  repeat-of: none
- claim: C1
- category: implementation-bug
- kind: crash
- severity: medium
- scope: out-of-bound
- repro: python3 calc.py 1.5
- observed: traceback
- expected: a clean rejection

## Spec-level findings
### F-1-3  fingerprint: spec-scope-wording  repeat-of: none
- claim: spec
- category: spec-gap
- severity: low
- repro: read Scope beside C6
- observed: Scope does not say what no arguments gives
- expected: one sentence

## Files opened
calc.py

## Coverage
claims: 5  pass: 4  fail: 1  unverifiable: 0  attempts: 9  deferred: 0
"""
FUZZER_1 = FUZZER_1.replace("  2. input 2 → fine → held\n\n### C2",
                            "  2. input 2 → fine → held\n  3. 1.5 → traceback → broke (out-of-bound, F-1-2)\n\n### C2")

ATTACKER_1 = HEADER.format(n=1, p="attacker", scope="full") + passed("C1", "attacker") + """### C2 - FAIL → F-1-1
- baseline: `python3 calc.py a` → exit 0

""" + passed("C3", "attacker", 1) + passed("C5", "attacker") + passed("C6", "attacker") + """## Findings
### F-1-1  fingerprint: c2-letters-exit-zero  repeat-of: none
- claim: C2
- category: implementation-bug
- kind: wrong-result
- severity: medium
- repro: python3 calc.py a
- observed: exit 0
- expected: exit 2
- note: the same for any word

## Spec-level findings

## Files opened
calc.py

## Coverage
claims: 5  pass: 4  fail: 1  unverifiable: 0  attempts: 10  deferred: 0
"""

RETEST_2 = HEADER.format(n=2, p="retest", scope="delta").replace("FINDINGS", "CLEAN").replace("abc123", HEAD_2) + passed("C2", "retest") + """### C3 - PASS
- baseline: read the output → one number on one line

""" + passed("C5", "retest") + """## Findings

## Spec-level findings

## Rechecks
- F-1-1 c2-word-accepted: fixed
  1. `python3 calc.py a; echo $?` → exit 2

## Files opened
calc.py

## Coverage
claims: 3  pass: 3  fail: 0  unverifiable: 0  attempts: 6  deferred: 0
"""


def persona_report(persona, claims, n=1, scope="full", files="calc.py\n"):
    return (HEADER.format(n=n, p=persona, scope=scope) + claims +
            "## Findings\n\n## Spec-level findings\n\n## Files opened\n" + files + "\n## Coverage\nx\n")


def run_script(name, *args):
    r = subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, name)] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    return r.returncode, r.stdout, r.stderr


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false"] + list(args),
                   check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def git_out(repo, *args):
    return subprocess.check_output(["git", "-C", repo] + list(args)).decode()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-scripts-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.run_dir = os.path.join(self.tmp, "home", "TOY-1")
        self.v = os.path.join(self.run_dir, "verification")
        write(os.path.join(self.run_dir, "spec.md"), SPEC)
        # Most tests were written for rounds where every persona attacks every claim three times.
        self.configure({"verify": {"partition": False, "attempts": {"functional": [3, 6]}}})

    def configure(self, config):
        write(os.path.join(self.tmp, "home", "config.json"), json.dumps(config))

    def report(self, cmd, n, *args):
        code, out, err = run_script("report.py", cmd, "--run", self.run_dir, "--round", str(n), *args)
        return code, out, err

    def json(self, cmd, n, *args):
        code, out, err = self.report(cmd, n, *args)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def round_one(self):
        write(os.path.join(self.run_dir, "history", "spec-round-1.md"), SPEC)
        write(os.path.join(self.v, "round-1-fuzzer.md"), FUZZER_1)
        write(os.path.join(self.v, "round-1-attacker.md"), ATTACKER_1)
        write(os.path.join(self.v, "clusters-round-1.json"),
              json.dumps({"c2-letters-exit-zero": "c2-word-accepted", "_notes": {"c2-word-accepted": "same input"}}))
        self.json("plan", 1)
        return self.json("merge", 1, "--personas", "fuzzer,attacker")

    def passing_round_one(self, edit=lambda text: text):
        """A finished round 1 where every claim passes and has a check; `edit` decides which finding loops."""
        spec_path = os.path.join(self.run_dir, "spec.md")
        write(spec_path, read(spec_path).replace("- check: none (needs eyes)", "- check: test -s out.txt"))
        write(os.path.join(self.run_dir, "history", "spec-round-1.md"), read(spec_path))
        text = FUZZER_1.replace("### C2 - FAIL → F-1-1\n- baseline: `python3 calc.py a` → exit 0, differs from expect\n\n",
                                passed("C2", "fuzzer"))
        text = text[:text.index("### F-1-1 ")] + text[text.index("### F-1-2 "):]
        write(os.path.join(self.v, "round-1-fuzzer.md"), edit(text))
        self.json("plan", 1)
        self.json("merge", 1, "--personas", "fuzzer")
        triage = self.json("triage", 1, "--offline")
        done = self.json("finish", 1)
        self.assertEqual((done["pass"], done["fail"], done["unverifiable"]), (5, 0, 0))
        write(os.path.join(self.v, "baseline-round-2.json"), json.dumps(
            {"head": "fff999", "results": {c: {"exit": 0} for c in ("C1", "C2", "C3", "C5", "C6")}}))
        return triage, done

    def ledger(self):
        return json.loads(read(os.path.join(self.v, "ledger.json")))

    def retest(self, claims, rechecks, findings=""):
        write(os.path.join(self.v, "round-2-retest.md"),
              HEADER.format(n=2, p="retest", scope="delta").replace("abc123", HEAD_2) + claims + "## Findings\n" + findings +
              "\n## Spec-level findings\n\n## Rechecks\n" + rechecks + "\n## Files opened\n\n## Coverage\nx\n")
        return self.json("merge", 2, "--personas", "retest", "--head", "fff999")


class SpecTest(Base):
    def test_lint_accepts_a_complete_spec(self):
        self.assertEqual(speclib.lint(SPEC), [])

    def test_lint_names_what_is_missing(self):
        broken = SPEC.replace("- bounds: no arguments; out: none\n", "").replace("## How to run", "## Running")
        broken = broken.replace("- verify: `python3 calc.py 7`", "- verify: `python3 calc.py 7` then read src/util.py")
        self.assertEqual(speclib.lint(broken),
                         ["INCOMPLETE C6 missing bounds", "NO HOW TO RUN", "SOURCE IN VERIFY src/util.py"])

    def test_removed_claims_are_not_live(self):
        self.assertEqual(speclib.live_ids(SPEC), ["C1", "C2", "C3", "C5", "C6"])

    def test_changed_claims_ignores_status(self):
        new = SPEC.replace("- status: built", "- status: pass-r1").replace("prints 7", "prints 7 and a newline")
        new += "\n### C7: new\n- type: functional\n"
        self.assertEqual(speclib.changed_claims(SPEC, new), ["C5", "C7"])

    def test_changed_claims_ignores_a_new_source(self):
        new = SPEC.replace("- source: AC-1\n", "- source: AC-1, finding F-1-2,\n  intent-check IC-4\n", 1).replace(
            "- stakes: medium (a wrong sum)\n", "- stakes: low (easy to redo)\n", 1)
        self.assertNotEqual(new, SPEC)
        self.assertEqual(speclib.changed_claims(SPEC, new), [], "citing a finding promises nothing new")

    def test_uncited_intent_checks(self):
        checks = "### IC-1: a\n### IC-2: b\n### IC-10: c\n"
        self.assertEqual(speclib.uncited_checks(checks, SPEC + "- source: intent-check IC-2\n"), ["IC-1", "IC-10"])

    def test_report_times_are_written_in_utc(self):
        self.assertEqual(report.utc("2026-12-10T04:13:56+11:00"), "2026-12-09T17:13:56Z")
        self.assertEqual(report.utc("2026-12-09T17:55:07Z"), "2026-12-09T17:55:07Z")
        self.assertEqual(report.utc("soon"), "soon")

    def test_a_renumbered_intent_check_is_not_taken_as_cited(self):
        old = "### IC-1: Rejects  an empty name\n### IC-2: lists the tools\n"
        new = "### IC-1: rejects an empty name\n### IC-2: refuses a busy port\n### IC-3: lists the tools\n"
        spec = SPEC + "- source: intent-check IC-1, IC-2\n"
        self.assertEqual(speclib.uncited_checks(new, spec), ["IC-3"], "ids alone: IC-2 looks cited")
        self.assertEqual(speclib.uncited_checks(new, spec, old), ["IC-3", "IC-2 reworded"])


class RoundTest(Base):
    def test_merge_clusters_and_keeps_out_of_bound_breaks_off_the_verdict(self):
        out = self.round_one()
        self.assertEqual(out["findings"], {"c2-word-accepted": "F-1-1", "c1-float-crash": "F-1-2",
                                           "spec-scope-wording": "F-1-3"})
        text = read(os.path.join(self.v, "round-1.md"))
        rep = report.parse_report(text)
        self.assertEqual([(c, v["verdict"]) for c, v in rep["claims"].items()],
                         [("C1", "PASS"), ("C2", "FAIL"), ("C3", "PASS"), ("C5", "PASS"), ("C6", "PASS")])
        self.assertIn("### C2 — FAIL → F-1-1", text)
        self.assertIn("personas: fuzzer, attacker", text)
        f1 = rep["findings"][0]["fields"]
        self.assertEqual(f1["severity"], "high")
        self.assertIn("also reported as c2-letters-exit-zero", f1["note"])
        self.assertIn("same input", f1["note"])
        self.assertEqual(rep["findings"][1]["fields"]["scope"], "out-of-bound")
        self.assertEqual(rep["coverage"], "claims: 5  pass: 4  fail: 1  unverifiable: 0  attempts: 20  deferred: 0")

    def test_lint_passes_then_names_rule_claim_and_persona(self):
        self.round_one()
        code, out, _ = self.report("lint", 1)
        self.assertEqual((code, out), (0, ""))
        path = os.path.join(self.v, "round-1.md")
        text = read(path).replace("  3. input 3 → fine → held\n", "", 1)
        write(path, text.replace("calc.py\n\n## Coverage", "calc.py\nsrc/secret.py\n\n## Coverage"))
        code, out, _ = self.report("lint", 1)
        self.assertEqual(code, 1)
        self.assertIn("R3 C1 attacker 2", out)
        self.assertIn("R5 src/secret.py", out)
        self.assertIn("R7 want", out)

    def test_lint_reports_a_claim_no_persona_wrote(self):
        write(os.path.join(self.run_dir, "spec.md"), SPEC + "\n### C7: late\n- type: functional\n- status: built\n")
        self.round_one()
        text = read(os.path.join(self.v, "round-1.md"))
        self.assertIn("### C7 — UNVERIFIABLE", text)
        self.assertIn("- reason (fuzzer): not reported by fuzzer", text)
        code, out, _ = self.report("lint", 1)
        self.assertEqual(code, 1)
        self.assertIn("R4 no finding: C7", out)

    # Cases ported from the fixtures of the bash lint-report.sh this lint replaced.

    def lint_after(self, edit):
        """Lint round 1 after `edit` rewrites the merged report."""
        self.round_one()
        path = os.path.join(self.v, "round-1.md")
        write(path, edit(read(path)))
        return self.report("lint", 1)

    def test_lint_wants_exactly_one_verdict_line(self):
        code, out, _ = self.lint_after(lambda t: t.replace("verdict: FINDINGS\n", ""))
        self.assertEqual((code, out), (1, "R1 verdict\n"))
        code, out, _ = self.lint_after(lambda t: t.replace("verdict: FINDINGS\n", "verdict: FINDINGS\nverdict: CLEAN\n"))
        self.assertEqual((code, out), (1, "R1 verdict\n"))
        code, out, _ = self.lint_after(lambda t: t.replace("verdict: FINDINGS", "verdict: DONE"))
        self.assertEqual((code, out), (1, "R1 verdict\n"))

    def test_lint_names_a_missing_and_an_unknown_claim(self):
        def edit(t):
            c6 = t.index("### C6 — PASS")
            t = t[:c6] + t[t.index("## Findings"):]
            return t.replace("## Findings", "### C9 — PASS\n- baseline: ran verify → as expected\n\n## Findings", 1)
        code, out, _ = self.lint_after(edit)
        self.assertEqual(code, 1)
        self.assertIn("R2 missing C6", out)
        self.assertIn("R2 unknown C9", out)

    def test_lint_needs_one_attempt_on_a_ux_claim(self):
        code, out, _ = self.lint_after(lambda t: t)
        self.assertEqual((code, out), (0, ""), "C3 is ux: one attempt per persona is enough")
        c3 = "### C3 — PASS\n- baseline: ran verify → as expected\n- attempts (fuzzer):\n  1. input 1 → fine → held\n"
        code, out, _ = self.lint_after(lambda t: t.replace(
            c3 + "- attempts (attacker):\n  1. input 1 → fine → held\n", c3))
        self.assertEqual(code, 1)
        self.assertIn("R3 C3 attacker 0", out)
        self.assertNotIn("R3 C3 fuzzer", out)

    def test_lint_wants_a_finding_with_a_repro_behind_every_fail(self):
        code, out, _ = self.lint_after(lambda t: t.replace("### C2 — FAIL → F-1-1", "### C2 — FAIL"))
        self.assertEqual(code, 1)
        self.assertIn("R4 no finding: C2", out)
        code, out, _ = self.lint_after(lambda t: t.replace("- repro: python3 calc.py a\n", ""))
        self.assertEqual(code, 1)
        self.assertIn("R4 no repro: C2 F-1-1", out)

    def test_lint_leaves_the_verifiers_own_files_and_entry_points_alone(self):
        own = "calc.py\n/tmp/payload.py\n$HOME/scratch/probe.py\n~/probe.go\n"
        code, out, _ = self.lint_after(lambda t: t.replace("## Files opened\ncalc.py\n", "## Files opened\n" + own))
        self.assertEqual((code, out), (0, ""), "absolute and home paths are the verifier's own; calc.py is an entry point")
        code, out, _ = self.lint_after(lambda t: t.replace("## Files opened\ncalc.py\n", "## Files opened\nlib/util.py\n"))
        self.assertEqual(code, 1)
        self.assertIn("R5 lib/util.py", out)

    def test_lint_counts_deferred_findings_in_the_coverage_line(self):
        self.round_one()
        self.json("triage", 1, "--offline")
        path = os.path.join(self.v, "round-1.md")
        text = read(path)
        self.assertIn("- triage: deferred", text)
        write(path, re.sub(r"deferred: \d+", "deferred: 0", text))
        code, out, _ = self.report("lint", 1)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"R7 want \[claims: 5 .* deferred: [1-9]\d*\] have \[.*deferred: 0\]")

    def test_a_spec_level_finding_that_loops_keeps_the_round_from_clean(self):
        triage, done = self.passing_round_one(lambda t: t.replace(
            "- category: spec-gap\n- severity: low", "- category: spec-gap\n- severity: high"))
        self.assertEqual((triage["loop"], done["verdict"]), (["F-1-2"], "FINDINGS"))

    def test_an_input_that_cannot_be_read_exits_2_with_nothing_on_stdout(self):
        self.assertEqual(self.report("lint", 1)[:2], (2, ""), "no merged report yet")
        _, _, err = self.report("lint", 1)
        self.assertIn("verification/round-1.md", err)
        self.round_one()
        path = os.path.join(self.v, "round-1.md")
        with open(path, "ab") as fh:
            fh.write(b"\xff\xfe")
        self.assertEqual(self.report("lint", 1)[:2], (2, ""), "not UTF-8")
        write(path, "verdict: CLEAN\n")
        write(os.path.join(self.v, "plan-round-1.json"), "{not json")
        self.assertEqual(self.report("lint", 1)[:2], (2, ""), "broken plan")
        os.remove(os.path.join(self.run_dir, "spec.md"))
        self.assertEqual(self.report("lint", 1)[:2], (2, ""), "no spec")
        self.assertEqual(self.report("lint", 1, "--no-such-option")[0], 2, "bad usage")

    def test_a_missing_persona_report_blocks_its_claims(self):
        write(os.path.join(self.v, "round-1-fuzzer.md"), FUZZER_1)
        out = self.json("merge", 1, "--personas", "fuzzer,stranger")
        self.assertEqual(out["findings"]["env-stranger-no-report"], "F-1-3")
        text = read(os.path.join(self.v, "round-1.md"))
        self.assertIn("### C1 — UNVERIFIABLE → F-1-3 (env)", text)
        self.assertEqual(self.json("triage", 1, "--offline")["loop"], ["F-1-1", "F-1-3"])
        done = self.json("finish", 1)
        self.assertEqual((done["verdict"], done["unverifiable"], done["lane"]), ("FINDINGS", 4, "spec"))
        write(os.path.join(self.v, "round-1-fuzzer.md"), FUZZER_1.replace("FAIL → F-1-1", "PASS"))
        self.json("merge", 1, "--personas", "fuzzer,stranger")
        self.json("triage", 1, "--offline")
        self.assertEqual(self.json("finish", 1)["verdict"], "BLOCKED")

    def test_triage_finish_ledger_and_lane(self):
        self.round_one()
        t = self.json("triage", 1)
        self.assertEqual(t["loop"], ["F-1-1"])
        self.assertEqual([d["id"] for d in t["deferred_new"]], ["F-1-2"])
        self.assertEqual(t["note"], ["F-1-3"])
        deferred = read(os.path.join(self.v, "deferred-findings.md"))
        self.assertIn("## Round 1 — ", deferred)
        self.assertIn("- triage: deferred → (pending)", deferred)
        self.assertIn("- triage: note", deferred)
        self.assertNotIn("c2-word-accepted", deferred)
        self.assertEqual(self.report("ticket", 1, "--finding", "F-1-2", "--key", "TOY-9")[0], 0)
        self.assertIn("- triage: deferred → TOY-9", read(os.path.join(self.v, "deferred-findings.md")))
        again = self.json("triage", 1)
        self.assertEqual((again["deferred_new"], again["deferred_known"]), ([], ["F-1-2"]))
        self.assertEqual(read(os.path.join(self.v, "deferred-findings.md")).count("### F-1-2"), 1)

        done = self.json("finish", 1)
        self.assertEqual((done["verdict"], done["lane"], done["loop"]), ("FINDINGS", "fix", ["F-1-1"]))
        self.assertEqual((done["deferred"], done["notes"], done["pending"]), (1, 1, 0))
        self.assertEqual(self.report("lint", 1)[0], 0)
        ledger = json.loads(read(os.path.join(self.v, "ledger.json")))
        self.assertEqual({k: (v["status"], v["ticket"]) for k, v in ledger.items()},
                         {"c2-word-accepted": ("open", None), "c1-float-crash": ("deferred", "TOY-9"),
                          "spec-scope-wording": ("noted", None)})
        spec_now = read(os.path.join(self.run_dir, "spec.md"))
        self.assertEqual(spec_now.count("- status: pass-r1"), 4)
        self.assertEqual(spec_now.count("- status: fail-r1"), 1)
        self.assertIn("- status: removed-r1", spec_now)
        code, out, _ = self.report("loop-findings", 1)
        self.assertEqual(out.count("### F-"), 1)
        self.assertIn("fingerprint: c2-word-accepted", out)

    def test_a_spec_gap_in_the_loop_takes_the_spec_lane(self):
        write(os.path.join(self.v, "round-1-fuzzer.md"), FUZZER_1.replace("- severity: low", "- severity: medium"))
        self.json("merge", 1, "--personas", "fuzzer")
        self.assertEqual(self.json("triage", 1)["loop"], ["F-1-1", "F-1-3"])
        self.assertEqual(self.json("finish", 1)["lane"], "spec")

    def test_an_invalid_round_marks_nothing_fixed_and_is_verified_again_from_the_last_valid_round(self):
        self.round_one()
        self.json("triage", 1, "--offline")
        self.json("finish", 1)
        write(os.path.join(self.run_dir, "history", "spec-round-2.md"), read(os.path.join(self.run_dir, "spec.md")))
        # The retest verifier breaks C5 in a round that is then thrown out for thin attempts on C2.
        broke = RETEST_2.replace(passed("C5", "retest"), "### C5 - FAIL → F-2-1\n- baseline: ran verify → differs\n\n")
        broke = broke.replace("## Findings\n", "## Findings\n### F-2-1  fingerprint: c5-empty-sum  repeat-of: none\n- claim: C5\n"
                              "- category: implementation-bug\n- severity: high\n- repro: x\n- observed: y\n- expected: z\n")
        write(os.path.join(self.v, "round-2-retest.md"), broke)
        write(os.path.join(self.v, "baseline-round-2.json"), json.dumps(
            {"head": HEAD_2, "results": {c: {"exit": 0} for c in ("C1", "C2", "C5", "C6")}, "none": ["C3"]}))
        self.json("plan", 2)
        self.json("merge", 2, "--personas", "retest")
        done = self.json("finish", 2, "--invalid", "R3 C2 retest 1")
        self.assertEqual((done["verdict"], done["lane"]), ("INVALID", "verify"))
        self.assertIn("lint: R3 C2 retest 1", read(os.path.join(self.v, "round-2.md")))
        ledger = json.loads(read(os.path.join(self.v, "ledger.json")))
        self.assertEqual(ledger["c2-word-accepted"]["status"], "open")

        write(os.path.join(self.v, "baseline-round-3.json"), json.dumps(
            {"head": HEAD_2, "results": {c: {"exit": 0} for c in ("C1", "C2", "C5", "C6")}, "none": ["C3"]}))
        plan = self.json("plan", 3)
        self.assertEqual((plan["scope"], plan["previous"], plan["reason"]),
                         ("delta", 1, "round 1 was valid, round 2 invalid"))
        self.assertEqual((plan["targets"], plan["baseline_only"]), (["C2", "C5"], ["C3"]))
        self.assertEqual(plan["why"], {"C2": "FAIL last round", "C5": "finding F-2-1 in invalid round 2"})
        self.assertEqual(plan["carried"], {"C1": 1, "C3": 1, "C6": 1})
        self.assertEqual([r["id"] for r in plan["recheck"]], ["F-1-1"], "the finding round 1 sent back is still owed")

        # Anything but INVALID in the way leaves nothing to build on.
        path = os.path.join(self.v, "round-2.md")
        write(path, read(path).replace("verdict: INVALID", "verdict: BLOCKED"))
        self.assertEqual((self.json("plan", 3)["scope"], self.json("plan", 3)["reason"]),
                         ("full", "round 2 has no valid merged report"))

    def test_delta_round_retests_targets_and_carries_the_rest(self):
        self.round_one()
        self.json("triage", 1, "--offline")
        self.json("finish", 1)
        spec_path = os.path.join(self.run_dir, "spec.md")
        write(spec_path, read(spec_path).replace("- expect: prints 7", "- expect: prints 7 and a newline"))
        write(os.path.join(self.v, "baseline-round-2.json"), json.dumps(
            {"head": "fff999", "results": {c: {"exit": 0} for c in ("C1", "C2", "C5", "C6")}, "none": ["C3"]}))
        plan = self.json("plan", 2)
        self.assertEqual((plan["scope"], plan["targets"], plan["baseline_only"]), ("delta", ["C2", "C5"], ["C3"]))
        self.assertEqual(plan["carried"], {"C1": 1, "C3": 1, "C6": 1})
        self.assertEqual(plan["personas"], {"retest": ["C2", "C5", "C3"], "attacker": ["C2"]}, "high gets both")
        self.assertEqual(plan["recheck"], [{"id": "F-1-1", "fingerprint": "c2-word-accepted", "claim": "C2"}])

        write(os.path.join(self.v, "round-2-retest.md"), RETEST_2[:RETEST_2.index("## Rechecks")] + "## Files opened\n")
        self.json("merge", 2, "--personas", "retest", "--head", "fff999")
        self.assertIn("R9 no recheck: F-1-1 c2-word-accepted (retest)", self.report("lint", 2)[1])

        write(os.path.join(self.v, "round-2-retest.md"), RETEST_2)
        write(os.path.join(self.v, "round-2-attacker.md"),
              persona_report("attacker", passed("C2", "attacker"), n=2, scope="delta").replace("abc123", HEAD_2))
        out = self.json("merge", 2, "--personas", "retest,attacker", "--head", "fff999")
        self.assertEqual(out["scope"], "delta")
        text = read(os.path.join(self.v, "round-2.md"))
        self.assertIn("### C1 — PASS (carried r1)\n- baseline: check exit 0 at fff999 (scripted)", text)
        self.assertIn("### C3 — PASS (carried r1)\n- baseline: read the output", text)
        self.assertIn("### C2 — PASS\n", text)
        self.assertIn("scope: delta", text)
        self.assertIn("## Rechecks\n- F-1-1 c2-word-accepted: fixed (retest)\n  1. `python3 calc.py a; echo $?` → exit 2\n", text)
        self.assertEqual(self.report("lint", 2), (0, "", ""))
        self.json("triage", 2)
        done = self.json("finish", 2)
        self.assertEqual((done["verdict"], done["lane"], done["claims"]), ("CLEAN", None, 5))
        ledger = json.loads(read(os.path.join(self.v, "ledger.json")))
        self.assertEqual(ledger["c2-word-accepted"]["status"], "fixed")
        self.assertEqual(ledger["c1-float-crash"]["status"], "deferred")
        spec_now = read(spec_path)
        self.assertEqual((spec_now.count("- status: pass-r1"), spec_now.count("- status: pass-r2")), (3, 2))

        write(os.path.join(self.run_dir, "history", "spec-round-2.md"), spec_now)
        plan3 = self.json("plan", 3)
        self.assertEqual((plan3["scope"], plan3["targets"]), ("delta", []))
        self.assertEqual(plan3["carried"]["C1"], 1)
        self.assertEqual(plan3["carried"]["C2"], 2)
        self.assertEqual(plan3["baseline_only"], ["C1", "C2", "C3", "C5", "C6"])
        self.assertEqual(plan3["personas"], {"retest": ["C1", "C2", "C3", "C5", "C6"]})
        self.assertEqual(plan3["recheck"], [])

    def test_an_invalid_round_without_reports_still_leaves_a_report(self):
        done = self.json("finish", 1, "--invalid", "budget")
        self.assertEqual((done["verdict"], done["lane"], done["claims"]), ("INVALID", "verify", 0))
        text = read(os.path.join(self.v, "round-1.md"))
        self.assertIn("verdict: INVALID\nlint: budget\n", text)
        self.assertEqual(self.json("plan", 2)["scope"], "full")

    def test_a_scripted_only_round_needs_no_verifier(self):
        triage, done = self.passing_round_one()
        self.assertEqual((triage["loop"], done["verdict"]), ([], "CLEAN"))
        plan = self.json("plan", 2)
        self.assertEqual((plan["scope"], plan["targets"], plan["recheck"], plan["personas"]), ("delta", [], [], {}))
        self.json("merge", 2, "--personas", "none", "--head", "fff999")
        text = read(os.path.join(self.v, "round-2.md"))
        self.assertIn("personas: none", text)
        self.assertNotIn("## Rechecks", text)
        self.assertEqual(self.report("lint", 2), (0, "", ""))
        self.json("triage", 2)
        self.assertEqual(self.json("finish", 2)["verdict"], "CLEAN")

    def test_a_looped_break_on_a_passing_claim_is_rechecked_before_it_counts_as_fixed(self):
        triage, done = self.passing_round_one(lambda t: t.replace("- severity: medium\n- scope: out-of-bound",
                                                                  "- severity: high\n- scope: out-of-bound"))
        self.assertEqual((triage["loop"], done["verdict"], done["lane"]), (["F-1-1"], "FINDINGS", "spec"))
        self.assertIn("### C1 — PASS\n", read(os.path.join(self.v, "round-1.md")))
        plan = self.json("plan", 2)
        self.assertEqual(plan["recheck"], [{"id": "F-1-1", "fingerprint": "c1-float-crash", "claim": "C1"}])
        self.assertEqual((plan["targets"], plan["why"], plan["personas"]),
                         (["C1"], {"C1": "open finding F-1-1 last round"}, {"retest": ["C1"]}))

        # Every check passes, but a round nobody ran the repro in cannot close the finding.
        self.json("merge", 2, "--personas", "none", "--head", "fff999")
        self.assertIn("## Rechecks\n- F-1-1 c1-float-crash: missing\n", read(os.path.join(self.v, "round-2.md")))
        self.assertEqual(self.report("lint", 2)[1].strip(), "R9 no recheck: F-1-1 c1-float-crash (retest)")
        code, out, err = self.report("finish", 2)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("R9 no recheck: F-1-1 c1-float-crash", err)
        self.assertEqual(self.ledger()["c1-float-crash"], {"claim": "C1", "rounds": [1], "status": "open", "ticket": None,
                                                           "stakes": "medium"})

        self.retest(passed("C1", "retest"), "- F-1-1 c1-float-crash: fixed\n")
        self.assertEqual(self.report("lint", 2)[1].strip(), "R9 no rerun: F-1-1 c1-float-crash (retest)")

        self.retest(passed("C1", "retest"), "- F-1-1 c1-float-crash: fixed\n  1. `python3 calc.py 1.5` → exit 2\n")
        self.assertIn("- F-1-1 c1-float-crash: fixed (retest)\n  1. `python3 calc.py 1.5` → exit 2\n",
                      read(os.path.join(self.v, "round-2.md")))
        self.assertEqual(self.report("lint", 2), (0, "", ""))
        self.json("triage", 2, "--offline")
        self.assertEqual(self.json("finish", 2)["verdict"], "CLEAN")
        self.assertEqual(self.ledger()["c1-float-crash"]["status"], "fixed")

    def test_a_looped_break_that_is_still_there_stays_open(self):
        path = os.path.join(self.tmp, "home", "config.json")
        self.configure(dict(json.loads(read(path)) if os.path.exists(path) else {}, stakes={"medium_fix_rounds": 2}))
        self.passing_round_one(lambda t: t.replace("- severity: medium\n- scope: out-of-bound",
                                                   "- severity: high\n- scope: out-of-bound"))
        self.json("plan", 2)
        self.retest(passed("C1", "retest"), "- F-1-1 c1-float-crash: open\n",
                    "### F-2-1  fingerprint: c1-float-crash  repeat-of: F-1-1\n- claim: C1\n"
                    "- category: implementation-bug\n- kind: crash\n- severity: high\n- scope: out-of-bound\n"
                    "- repro: python3 calc.py 1.5\n- observed: traceback\n- expected: a clean rejection\n")
        self.assertIn("- F-1-1 c1-float-crash: open → F-2-1\n", read(os.path.join(self.v, "round-2.md")))
        self.assertEqual(self.report("lint", 2), (0, "", ""))
        self.assertEqual(self.json("triage", 2, "--offline")["loop"], ["F-2-1"])
        self.assertEqual(self.json("finish", 2)["verdict"], "FINDINGS")
        self.assertEqual(self.ledger()["c1-float-crash"], {"claim": "C1", "rounds": [1, 2], "status": "open",
                                                           "ticket": None, "stakes": "medium"})

        # The verifier says open but reports no finding under that fingerprint: nothing accounts for it.
        self.retest(passed("C1", "retest"), "- F-1-1 c1-float-crash: open\n")
        self.assertEqual(self.report("lint", 2)[1].strip(), "R9 no recheck: F-1-1 c1-float-crash (retest)")

    def test_a_looped_spec_level_finding_brings_the_retest_verifier(self):
        triage, done = self.passing_round_one(lambda t: t.replace("- severity: low", "- severity: medium"))
        self.assertEqual((triage["loop"], done["lane"]), (["F-1-2"], "spec"))
        plan = self.json("plan", 2)
        self.assertEqual(plan["recheck"], [{"id": "F-1-2", "fingerprint": "spec-scope-wording", "claim": "spec"}])
        self.assertEqual((plan["targets"], plan["baseline_only"], plan["personas"]), ([], [], {"retest": []}))

        self.json("merge", 2, "--personas", "none", "--head", "fff999")
        self.assertEqual(self.report("finish", 2)[0], 1)
        self.assertEqual(self.ledger()["spec-scope-wording"]["status"], "open")

        self.retest("", "- F-1-2 spec-scope-wording: fixed\n  1. read Scope beside C6 → it now says no arguments prints 0\n")
        text = read(os.path.join(self.v, "round-2.md"))
        self.assertEqual(text.count("(carried r1)"), 5)
        self.assertEqual(self.report("lint", 2), (0, "", ""))
        self.json("triage", 2)
        self.assertEqual(self.json("finish", 2)["verdict"], "CLEAN")
        self.assertEqual(self.ledger()["spec-scope-wording"]["status"], "fixed")

    def test_a_persona_that_never_reported_is_not_a_recheck(self):
        self.round_one()
        path = os.path.join(self.v, "round-1.md")
        write(path, read(path).replace("## Spec-level findings\n", "## Spec-level findings\n"
                                       "### F-1-9  fingerprint: env-stranger-no-report  repeat-of: none\n- claim: spec\n"
                                       "- category: env\n- severity: high\n- reason: persona returned no report\n\n"))
        self.assertEqual(self.json("triage", 1, "--offline")["loop"], ["F-1-1", "F-1-9"])
        self.json("finish", 1)
        write(os.path.join(self.v, "baseline-round-2.json"), json.dumps(
            {"results": {c: {"exit": 0} for c in ("C1", "C2", "C5", "C6")}}))
        self.assertEqual([r["id"] for r in self.json("plan", 2)["recheck"]], ["F-1-1"])

    def test_a_security_target_brings_the_attacker_for_that_claim_only(self):
        sec = SPEC.replace("### C2: rejects words\n- type: negative", "### C2: rejects words\n- type: security")
        write(os.path.join(self.run_dir, "spec.md"), sec)
        self.round_one()
        self.assertEqual(self.json("triage", 1, "--offline")["loop"], ["F-1-1", "F-1-2"][:1])
        self.json("finish", 1)
        write(os.path.join(self.run_dir, "history", "spec-round-1.md"), read(os.path.join(self.run_dir, "spec.md")))
        write(os.path.join(self.v, "baseline-round-2.json"), json.dumps(
            {"results": {c: {"exit": 0} for c in ("C1", "C2", "C5", "C6")}}))
        plan = self.json("plan", 2)
        self.assertEqual(plan["personas"], {"retest": ["C2", "C3"], "attacker": ["C2"]})
        write(os.path.join(self.v, "round-2-retest.md"), RETEST_2.replace(passed("C5", "retest"), ""))
        attacker = HEADER.format(n=2, p="attacker", scope="delta").replace("abc123", HEAD_2) + passed("C2", "attacker", 2)
        write(os.path.join(self.v, "round-2-attacker.md"),
              attacker + "## Findings\n\n## Spec-level findings\n\n## Files opened\n\n## Coverage\nx\n")
        self.json("merge", 2, "--personas", "retest,attacker")
        text = read(os.path.join(self.v, "round-2.md"))
        self.assertIn("### C3 — PASS (carried r1)", text)
        self.assertNotIn("not reported by attacker", text)
        code, out, _ = self.report("lint", 2)
        self.assertEqual(out.strip(), "R3 C2 attacker 2")

    def test_a_claim_whose_code_changed_this_round_is_attacked_again(self):
        self.passing_round_one()
        spec_path = os.path.join(self.run_dir, "spec.md")
        write(spec_path, read(spec_path).replace("- expect: prints 0\n- bounds: no arguments; out: none\n"
                                                 "- check: test \"$(python3 calc.py)\" = 0\n- source: AC-1\n"
                                                 "- stakes: medium (a wrong sum)\n- origin: ticket (AC-1)\n- status: pass-r1",
                                                 "- expect: prints 0\n- bounds: no arguments; out: none\n"
                                                 "- check: test \"$(python3 calc.py)\" = 0\n- source: AC-1\n"
                                                 "- stakes: medium (a wrong sum)\n- origin: ticket (AC-1)\n- status: built"))
        b = os.path.join(self.run_dir, "build", "round-2")
        write(os.path.join(b, "builder.md"), "# Builder\n\n## Claims\n| claim | state | note |\n|---|---|---|\n"
                                             "| C1 (adds) | unchanged | |\n")
        write(os.path.join(b, "builder-fix-1.md"), "# Fix 1\n\n## Claims\n| claim | state | note |\n|---|---|---|\n"
                                                   "| C5 (one number) | done | fixed the parse |\n\n## Not done\n"
                                                   "| C2 | done | not a claims row |\n")
        plan = self.json("plan", 2)
        self.assertEqual((plan["scope"], plan["targets"]), ("delta", ["C5", "C6"]))
        self.assertEqual(plan["why"]["C5"], "code changed this round (builder-fix-1.md)")
        self.assertEqual(plan["why"]["C6"], "status built")
        self.assertNotIn("C1", plan["targets"], "a row not marked done changes nothing")
        self.assertNotIn("C2", plan["targets"], "only the Claims section counts")

    def test_delta_falls_back_to_full(self):
        self.round_one()
        self.json("triage", 1, "--offline")
        self.json("finish", 1)
        self.assertEqual(self.json("plan", 2, "--delta", "off")["scope"], "full")
        self.assertEqual(self.json("plan", 2, "--max-share", "0.1")["reason"], "1 of 5 claims are targets")
        write(os.path.join(self.v, "baseline-round-2.json"),
              json.dumps({"results": {"C1": {"exit": 1}, "C6": {"exit": 0}}}))
        self.assertEqual(self.json("plan", 2)["targets"], ["C1", "C2"])
        os.remove(os.path.join(self.run_dir, "history", "spec-round-1.md"))
        self.assertEqual(self.json("plan", 2)["reason"], "no spec snapshot for round 1")

    def test_a_repeat_is_linked_to_the_earlier_round(self):
        self.round_one()
        self.json("triage", 1, "--offline")
        self.json("finish", 1)
        again = FUZZER_1.replace("round 1", "round 2").replace("F-1-", "F-2-")
        write(os.path.join(self.v, "round-2-fuzzer.md"), again)
        self.json("merge", 2, "--personas", "fuzzer")
        text = read(os.path.join(self.v, "round-2.md"))
        self.assertIn("### F-2-1  fingerprint: c2-word-accepted  repeat-of: F-1-1", text)
        t = self.json("triage", 2, "--offline")
        self.assertEqual(t["deferred_new"], [])
        self.assertEqual(t["deferred_known"] + t["note"], ["F-2-2", "F-2-3"])
        self.assertNotIn("## Round 2", read(os.path.join(self.v, "deferred-findings.md")))
        self.assertEqual([d["id"] for d in self.json("triage", 2)["deferred_new"]], ["F-2-2"])
        self.assertEqual(self.report("ticket", 2, "--finding", "F-2-2", "--key", "TOY-12")[0], 0)
        self.assertIn("- triage: deferred → TOY-12", read(os.path.join(self.v, "deferred-findings.md")))
        self.json("finish", 2)
        self.assertEqual(json.loads(read(os.path.join(self.v, "ledger.json")))["c1-float-crash"]["ticket"], "TOY-12")

    def test_subsession_isolation_merge_downgrade_protection_and_lint(self):
        write(os.path.join(self.run_dir, "history", "spec-round-1.md"), SPEC)
        self.json("plan", 1)

        fuzzer_sub = persona_report(
            "fuzzer",
            passed("C1", "fuzzer") + passed("C2", "fuzzer") + passed("C3", "fuzzer", 1)
            + passed("C5", "fuzzer") + passed("C6", "fuzzer"),
        ).replace("isolation: subagent", "isolation: subsession")
        attacker_sub = persona_report(
            "attacker",
            passed("C1", "attacker") + passed("C2", "attacker") + passed("C3", "attacker", 1)
            + passed("C5", "attacker") + passed("C6", "attacker"),
        ).replace("isolation: subagent", "isolation: subsession")

        write(os.path.join(self.v, "round-1-fuzzer.md"), fuzzer_sub)
        write(os.path.join(self.v, "round-1-attacker.md"), attacker_sub)

        # Both persona reports pass selfcheck under isolation: subsession.
        self.assertEqual(self.report("selfcheck", 1, "--persona", "fuzzer"), (0, "", ""))
        self.assertEqual(self.report("selfcheck", 1, "--persona", "attacker"), (0, "", ""))

        # Explicit --isolation subsession writes isolation: subsession and passes lint.
        m_sub = self.json("merge", 1, "--personas", "fuzzer,attacker", "--isolation", "subsession")
        self.assertEqual((m_sub["verdict"], m_sub["isolation"]), ("CLEAN", "subsession"))
        self.assertIn("isolation: subsession\n", read(os.path.join(self.v, "round-1.md")))
        self.assertEqual(self.report("lint", 1), (0, "", ""))

        # Default --isolation (subagent) also writes isolation: subsession when all persona reports are subsession.
        m_auto = self.json("merge", 1, "--personas", "fuzzer,attacker")
        self.assertEqual(m_auto["isolation"], "subsession")
        self.assertIn("isolation: subsession\n", read(os.path.join(self.v, "round-1.md")))

        # Downgrade protection: if ANY persona report carries isolation: same-session,
        # merging with --isolation subsession OR --isolation subagent downgrades to same-session!
        attacker_inline = attacker_sub.replace("isolation: subsession", "isolation: same-session")
        write(os.path.join(self.v, "round-1-attacker.md"), attacker_inline)
        for req_iso in ("subsession", "subagent"):
            m_down = self.json("merge", 1, "--personas", "fuzzer,attacker", "--isolation", req_iso)
            self.assertEqual(m_down["isolation"], "same-session", req_iso)
            self.assertIn("isolation: same-session\n", read(os.path.join(self.v, "round-1.md")))
            self.assertEqual(self.report("lint", 1), (0, "", ""))

        # Invalid isolation values are rejected by merge CLI, selfcheck, and lint (R1 isolation <value>).
        bad_cli_code, _, _ = self.report("merge", 1, "--personas", "fuzzer", "--isolation", "bogus")
        self.assertNotEqual(bad_cli_code, 0)

        write(os.path.join(self.v, "round-1-fuzzer.md"), fuzzer_sub.replace("isolation: subsession", "isolation: bogus"))
        sc_code, sc_out, _ = self.report("selfcheck", 1, "--persona", "fuzzer")
        self.assertEqual(sc_code, 1)
        self.assertIn("R1 isolation bogus", sc_out)

        write(
            os.path.join(self.v, "round-1-fuzzer.md"),
            fuzzer_sub.replace("isolation: subsession", "isolation: subagent | subsession | same-session"),
        )
        sc_tmpl_code, sc_tmpl_out, _ = self.report("selfcheck", 1, "--persona", "fuzzer")
        self.assertEqual(sc_tmpl_code, 1)
        self.assertIn("R1 isolation subagent | subsession | same-session", sc_tmpl_out)

        merged_path = os.path.join(self.v, "round-1.md")
        write(merged_path, read(merged_path).replace("isolation: same-session", "isolation: bogus"))
        l_code, l_out, _ = self.report("lint", 1)
        self.assertEqual(l_code, 1)
        self.assertIn("R1 isolation bogus", l_out)


FINDING = """### F-{n}-{i}  fingerprint: {fp}  repeat-of: none
- claim: {claim}
- category: {category}
- severity: {severity}
- scope: in-bound
{more}- repro: python3 calc.py {n}
- observed: {fp} seen
- expected: not that
"""


class Rounds(Base):
    """Plays rounds through report.py and clock.py."""

    def setUp(self):
        super().setUp()
        self.configure({"verify": {"delta": False}})
        self.status()

    def status(self, **fields):
        path = os.path.join(self.run_dir, "status.json")
        st = json.loads(read(path)) if os.path.exists(path) else {
            "key": "TOY-1", "mode": "code", "stage": "verify", "round": 1, "factory_version": "0.5.0",
            "ticket": {"size": "M"}, "gates": [], "costs": {}, "history": []}
        st.update(fields)
        write(path, json.dumps(st))

    def stakes(self, **levels):
        """The spec with these claims at these stakes."""
        path = os.path.join(self.run_dir, "spec.md")
        text = read(path)
        for cid, level in levels.items():
            text = speclib.set_field(text, cid, "stakes", level + " (test)")
        write(path, text)

    def play(self, n, findings=(), reviews=None, sort=(), **status):
        """Round n with one fuzzer report over every claim. findings: (claim, fingerprint, fields)."""
        self.status(round=n, stage="verify", **status)
        bad, blocks = {}, ""
        for i, (claim, fp, fields) in enumerate(findings, 1):
            fields = dict({"category": "implementation-bug", "severity": "medium"}, **fields)
            more = "".join("- %s: %s\n" % kv for kv in fields.items() if kv[0] not in ("category", "severity"))
            blocks += FINDING.format(n=n, i=i, fp=fp, claim=claim, more=more, category=fields["category"],
                                     severity=fields["severity"]).replace(
                "- scope: in-bound\n", "" if "scope" in fields else "- scope: in-bound\n") + "\n"
            bad.setdefault(claim, "F-%d-%d" % (n, i))
        body = "".join("### %s - FAIL → %s\n- baseline: ran it → wrong\n\n" % (c, bad[c]) if c in bad else passed(c, "fuzzer")
                       for c in ("C1", "C2", "C3", "C5", "C6"))
        write(os.path.join(self.v, "round-%d-fuzzer.md" % n), HEADER.format(n=n, p="fuzzer", scope="full") + body +
              "## Findings\n" + blocks + "\n## Spec-level findings\n\n## Files opened\n\n## Coverage\nx\n")
        for name, text in (reviews or {}).items():
            write(os.path.join(self.run_dir, "build", "round-%d" % n, name), text)
        self.json("merge", n, "--personas", "fuzzer")
        self.last_triage = self.json("triage", n, "--offline", *sort)
        return self.json("finish", n)

    def clock(self, cmd="decide"):
        code, out, err = run_script("clock.py", cmd, "--run", self.run_dir, "--no-fetch")
        self.assertEqual(code, 0, out + err)
        return json.loads(out)


class StakesTest(Rounds):
    """What a finding costs follows what it breaks."""

    def test_a_settled_finding_that_turns_out_worse_is_reopened(self):
        self.stakes(C2="low")
        self.play(1, [("C2", "c2-odd", {"impact": "none"})])
        self.assertEqual(self.ledger()["c2-odd"]["status"], "limit")
        self.play(2, [("C2", "c2-odd", {"impact": "data-loss", "severity": "high"})])
        self.assertEqual(self.ledger()["c2-odd"]["status"], "open")

    def test_going_over_the_budget_of_the_size_is_a_lesson(self):
        for size, over in (("S", True), ("XL", False)):
            self.status(stage="done", ticket={"size": size}, costs={"wall_minutes": 70, "spawns": 1})
            code, out, err = run_script("pain_points.py", "--run", self.run_dir, "--home", os.path.join(self.tmp, "home"))
            self.assertEqual(code, 0, err)
            self.assertEqual("slow_or_over_budget_round" in out, over, size)

    def test_the_merge_question_names_open_problems(self):
        for left, said in ((0, None), (1, ", but 1 open problem. Merge?"), (2, ", but 2 open problems. Merge?")):
            self.status(stage="gated", pending_gate="merge", gates=["merge"], open_problems=left,
                        pr={"number": 7, "url": "u", "state": "open"})
            code, out, err = run_script("dashboard.py", "--home", os.path.join(self.tmp, "home"))
            self.assertEqual(code, 0, err)
            self.assertIn("Merge?", out)
            (self.assertIn(said, out) if said else self.assertNotIn("open problem", out))

    def test_a_low_finding_is_a_known_limit_and_never_a_fix_round(self):
        self.stakes(C3="low")
        done = self.play(1, [("C3", "c3-trailing-space", {"severity": "high"})])
        self.assertEqual((done["verdict"], done["loop"], done["limits"]), ("CLEAN", [], 1))
        self.assertEqual(self.clock()["next_stage"], "pr")
        notes = self.report("pr-notes", 1)[1]
        self.assertIn("### Known limits\n\n- c3-trailing-space seen", notes)
        self.assertNotIn("Open problems", notes)

    def test_medium_gets_one_fix_round_then_the_pr_opens_with_it_on_top(self):
        done = self.play(1, [("C1", "c1-wrong-1", {})])
        self.assertEqual((done["verdict"], done["lane"]), ("FINDINGS", "fix"))
        self.assertEqual(self.clock()["action"], "next_round")
        done = self.play(2, [("C1", "c1-wrong-2", {})])
        self.assertEqual((done["verdict"], done["loop"], done["open"]), ("OPEN", [], ["F-2-1"]))
        self.assertEqual(self.clock()["next_stage"], "pr")
        run_script("clock.py", "burst", "--run", self.run_dir, "--apply", "--no-fetch")
        st = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual((st["stage"], st["open_problems"]), ("pr", 1))
        self.assertIn("### Open problems\n\nVerification stopped with one problem still open.", self.report("pr-notes", 2)[1])

        # The PR is up without saying so: it is sent back to be told, and nothing merges it without a person.
        self.status(pr={"number": 7, "url": "https://example.test/7", "draft": True})
        write(os.path.join(self.run_dir, "pr.md"), "## What changed\nSums.\n")
        self.assertEqual(self.clock()["action"], "update_pr")
        write(os.path.join(self.run_dir, "pr.md"), "### Open problems\n- C1\n")
        self.assertNotEqual(self.clock()["action"], "update_pr")
        import clock as clocklib
        self.assertIn("merge", clocklib.effective_gates(json.loads(read(os.path.join(self.run_dir, "status.json"))), {}))

    def test_the_one_round_is_the_run_s_and_the_number_can_be_set(self):
        self.play(1, [("C1", "c1-a", {})])
        done = self.play(2, [("C2", "c2-hole", {}), ("C5", "c5-a", {}), ("C2", "c2-slip", {"severity": "low"})])
        self.assertEqual((done["verdict"], done["loop"], done["open"]), ("FINDINGS", ["F-2-1"], ["F-2-2", "F-2-3"]),
                         "a new medium or low one is not fixed, even beside a high one")
        self.configure({"verify": {"delta": False}, "stakes": {"medium_fix_rounds": 2}})
        self.assertEqual(self.play(2, [("C5", "c5-a", {})])["verdict"], "FINDINGS")
        self.configure({"verify": {"delta": False}, "stakes": {"medium_fix_rounds": 0}})
        self.assertEqual(self.play(1, [("C1", "c1-a", {})])["verdict"], "OPEN")

    def test_high_findings_alone_do_not_use_up_the_round_for_the_rest(self):
        self.play(1, [("C2", "c2-hole", {})])
        self.assertEqual(self.play(2, [("C1", "c1-late", {})])["loop"], ["F-2-1"])
        self.assertEqual(self.play(3, [("C1", "c1-later", {})])["open"], ["F-3-1"])

    def test_low_findings_start_no_round_but_go_along_with_one(self):
        self.stakes(C3="low")
        low = [("C3", "c3-space", {}), ("C2", "c2-slip", {"severity": "low"}), ("C1", "c1-slip", {"severity": "low"})]
        done = self.play(1, low)
        self.assertEqual((done["verdict"], done["loop"], done["open"]), ("OPEN", [], ["F-1-2"]),
                         "a high claim that fails is on top of the PR, however small the failure")
        self.assertEqual(self.play(1, low + [("C5", "c5-wrong", {})])["loop"], ["F-1-1", "F-1-2", "F-1-3", "F-1-4"])

    def test_high_loops_past_two_rounds_and_at_the_budget_stops_for_a_person(self):
        for n in (1, 2, 3):
            self.assertEqual(self.play(n, [("C2", "c2-hole-%d" % n, {})])["verdict"], "FINDINGS")
        self.status(costs={"wall_minutes": 61})
        dec = self.clock()
        self.assertEqual((dec["action"], dec["next_stage"]), ("escalate", "escalated"))
        self.assertIn("wall_minutes 61 > 60", dec["reason"])

    def test_at_the_budget_a_medium_finding_opens_the_pr(self):
        done = self.play(1, [("C1", "c1-wrong", {})], costs={"wall_minutes": 61})
        self.assertEqual(done["verdict"], "OPEN")
        self.assertEqual(self.last_triage["no_fix_rounds_left"], ["minutes 61/60"])
        self.assertEqual(self.clock()["next_stage"], "pr")
        # The limit was passed between the triage and the clock: still not a reason to stop for a medium one.
        self.play(1, [("C1", "c1-wrong", {})], costs={})
        self.status(costs={"wall_minutes": 61})
        self.assertNotEqual(self.clock()["action"], "escalate")

    def test_a_high_finding_of_the_first_round_gets_one_fix_round_past_the_time(self):
        both = [("C2", "c2-hole", {}), ("C1", "c1-wrong", {})]
        done = self.play(1, both, costs={"wall_minutes": 100})
        self.assertEqual((done["verdict"], done["loop"]), ("FINDINGS", ["F-1-1", "F-1-2"]), "the medium one goes along")
        self.assertEqual(self.clock()["action"], "next_round")
        self.status(costs={"wall_minutes": 121})
        self.assertIn("wall_minutes 121 > 120", self.clock()["reason"])
        done = self.play(1, both, costs={"wall_minutes": 121})
        self.assertEqual((done["loop"], done["open"]), (["F-1-1"], ["F-1-2"]))
        # Only once: after the second round the plain limit holds again.
        done = self.play(2, [("C2", "c2-hole-2", {}), ("C1", "c1-wrong-2", {})], costs={"wall_minutes": 100})
        self.assertEqual((done["loop"], done["open"]), (["F-2-1"], ["F-2-2"]))
        self.assertIn("wall_minutes 100 > 60", self.clock()["reason"])

    def test_what_was_built_is_verified_once_whatever_the_time(self):
        self.status(costs={"wall_minutes": 100})
        self.assertEqual(self.clock()["action"], "run_verify")
        self.status(costs={"wall_minutes": 121})
        self.assertEqual(self.clock()["action"], "escalate", "twice the budget is past any use")

    def test_the_time_budget_follows_the_size_and_a_configured_one_wins(self):
        import costs as costslib
        for size, minutes in (("S", 40), ("M", 60), ("L", 90), ("XL", 120)):
            self.assertEqual(costslib.effective_budget({"ticket": {"size": size}}, {})["max_wall_minutes"], minutes)
        self.assertEqual(costslib.effective_budget({"ticket": {"size": "S"}}, {"budget": {"max_wall_minutes": 200}})
                         ["max_wall_minutes"], 200)

    def test_lost_data_a_leak_or_a_hole_is_high_whatever_the_claim_says(self):
        self.stakes(C3="low")
        for impact in ("data-loss", "leak", "access"):
            done = self.play(1, [("C3", "c3-" + impact, {"impact": impact, "severity": "low"})])
            self.assertEqual((done["verdict"], done["loop"]), ("FINDINGS", ["F-1-1"]), impact)
            self.assertIn("- stakes: high", read(os.path.join(self.v, "round-1.md")))
        self.assertEqual(report.decide({"claim": "C3", "category": "security", "severity": "high"}, "low"), ("loop", "high"),
                         "a serious security finding that does not say what it exposes")

    def test_reviewers_findings_go_through_the_same_table(self):
        block = "# QA\n## Findings\n### F-1-qa-1  fingerprint: %s  blocking: yes\n- claim: %s  category: implementation-bug  severity: %s\n- kind: wrong-result\n- repro: x  observed: y\n"
        done = self.play(1, reviews={"qa.md": block % ("c1-qa", "C1", "medium")})
        self.assertEqual((done["verdict"], done["lane"], done["loop"]), ("FINDINGS", "fix", ["F-1-qa-1"]))
        self.assertIn("F-1-qa-1", self.report("loop-findings", 1)[1])
        self.stakes(C1="low")
        done = self.play(1, reviews={"qa.md": block % ("c1-qa", "C1", "medium")})
        self.assertEqual((done["verdict"], done["limits"]), ("CLEAN", 1))
        done = self.play(1, reviews={"qa.md": block % ("c1-qa", "C1", "low") + "- impact: leak\n"})
        self.assertEqual(done["loop"], ["F-1-qa-1"])

    def test_a_planned_reviewer_without_a_report_holds_the_verdict(self):
        write(os.path.join(self.run_dir, "build", "round-1", "builder.md"), "# Builder\n")
        plan = self.json("plan", 1)
        self.assertEqual(sorted(plan["review"]), ["burn_in", "mutation", "qa", "security", "ux"])
        with self.assertRaises(AssertionError) as e:
            self.play(1)
        self.assertIn("R11 no report: qa (qa.md)", str(e.exception))

    def test_later_rounds_review_only_what_changed(self):
        self.configure({"verify": {"partition": False}})
        self.passing_round_one()
        self.configure({})
        b = os.path.join(self.run_dir, "build", "round-2")
        write(os.path.join(b, "builder-fix-1.md"), "# Fix\n\n## Claims\n| claim | state | note |\n|---|---|---|\n| C5 | done | x |\n")
        plan = self.json("plan", 2)
        self.assertEqual((plan["targets"], plan["review"]["qa"]), (["C5"], {"mode": "retest", "claims": ["C5"]}))
        self.assertEqual(sorted(plan["not_reviewed"]), ["mutation", "security", "ux"])
        write(os.path.join(b, "builder-fix-1.md"), "# Fix\n\n## Claims\n| claim | state | note |\n|---|---|---|\n| C2 | done | x |\n")
        plan = self.json("plan", 2)
        self.assertEqual((plan["review"]["security"]["claims"], plan["personas"]),
                         (["C2"], {"retest": ["C2"], "attacker": ["C2"]}))
        os.remove(os.path.join(b, "builder-fix-1.md"))
        self.assertEqual(self.json("plan", 2)["review"], {}, "nothing was built")

    def test_a_failure_nobody_fixes_is_carried_and_not_attacked_again(self):
        self.stakes(C3="low")
        self.play(1, [("C3", "c3-space", {})])
        self.assertEqual(self.ledger()["c3-space"]["status"], "limit")
        self.configure({})
        spec_path = os.path.join(self.run_dir, "spec.md")
        write(os.path.join(self.run_dir, "history", "spec-round-1.md"), read(spec_path))
        write(os.path.join(self.v, "baseline-round-2.json"), json.dumps(
            {"head": HEAD_2, "results": {c: {"exit": 0} for c in ("C1", "C2", "C5", "C6")}}))
        write(os.path.join(self.run_dir, "build", "round-2", "builder-fix-1.md"),
              "# Fix\n\n## Claims\n| claim | state | note |\n|---|---|---|\n| C1 | done | x |\n")
        plan = self.json("plan", 2)
        self.assertEqual((plan["scope"], plan["targets"], list(plan["settled"])), ("delta", ["C1"], ["C3"]))

    def test_what_is_sent_back_is_split_into_batches_that_share_no_file(self):
        """...and the batches, built at the same time, join on the branch (spec-task/references/fixers.md)."""
        self.play(1, [("C1", "c1-a", {}), ("C2", "c2-a", {}), ("C5", "c5-a", {}), ("C6", "c6-a", {})])
        out = os.path.join(self.run_dir, "build", "round-2", "fixers")
        names = os.path.join(self.tmp, "files.json")
        cut = lambda: self.report("fix-groups", 1, "--files", names, "--out", out)
        write(names, json.dumps({"F-1-1": ["a.py"], "F-1-2": ["b.py", "shared.py"], "F-1-3": ["./shared.py"]}))
        self.assertEqual(cut()[:2], (1, "no files named for: F-1-4\n"))
        write(names, json.dumps({"F-1-1": ["a.py"], "F-1-2": ["b.py", "shared.py"], "F-1-3": ["./shared.py"], "F-1-4": ["d.py"]}))
        got = json.loads(cut()[1])
        self.assertEqual([p["findings"] for p in got["packages"]], [["F-1-1"], ["F-1-2", "F-1-3"], ["F-1-4"]])
        self.assertIn("### F-1-3 ", read(os.path.join(out, "X2.md")))
        self.configure({"fix": {"max_parallel": 2}})
        self.assertEqual(json.loads(cut()[1])["fixers"], 2)
        self.configure({})
        cut()

        repo = os.path.join(self.tmp, "fixrepo")
        for n in ("a.py", "b.py", "shared.py", "d.py", "extra.py"):
            write(os.path.join(repo, n), "old\n")
        git(repo, "init", "-q", "-b", "main")
        git(repo, "add", ".")
        git(repo, "commit", "-qm", "one")
        git(repo, "checkout", "-qb", "feat")
        wave = lambda cmd, *args: run_script("waves.py", cmd, "--run", out, *args)
        at = ("--repo", repo, "--target-branch", "feat", "--base", "main", "--round", "2")
        for pid, changed in (("X1", ["a.py"]), ("X2", ["b.py", "shared.py"]), ("X3", ["d.py", "extra.py"])):
            wt = os.path.join(out, "waves", "wt-" + pid)
            self.assertEqual(wave("seed-wave", "--package", pid, "--worktree", wt, *at)[0], 0)
            for n in changed:
                write(os.path.join(wt, n), "fixed by %s\n" % pid)
            git(wt, "commit", "-qam", pid)
            self.assertEqual(wave("mark", "--package", pid, "--status", "done")[0], 0)
        code, text, err = wave("consolidate", *at)
        self.assertEqual(code, 0, text + err)
        self.assertEqual([read(os.path.join(repo, n)) for n in ("a.py", "shared.py", "extra.py")],
                         ["fixed by X1\n", "fixed by X2\n", "fixed by X3\n"])
        self.assertEqual(git_out(repo, "status", "--porcelain"), "")
        self.assertEqual(len(git_out(repo, "worktree", "list").strip().split("\n")), 1)

    def test_a_person_drops_a_claim_or_sets_its_stakes(self):
        self.status(stage="spec", instructions=["drop C6", "stakes C1 high: money depends on it", "make it fast"])
        code, out, err = run_script("clock.py", "burst", "--run", self.run_dir, "--apply", "--no-fetch")
        self.assertEqual(code, 0, err)
        text = read(os.path.join(self.run_dir, "spec.md"))
        self.assertNotIn("C6", speclib.live_ids(text))
        self.assertEqual(speclib.run_stakes(self.run_dir, speclib.parse_claims(text))["C1"], "high")
        rows, _ = decisions.read(self.run_dir)
        self.assertEqual([(r["topic"], r["ref"], r["by"]) for r in rows if r.get("ref")],
                         [("added", "C6", "human"), ("stakes", "C1", "human")])

    def test_a_configured_area_is_always_high(self):
        self.configure({"stakes": {"always_high": ["integers"]}})
        text = read(os.path.join(self.run_dir, "spec.md"))
        got = speclib.run_stakes(self.run_dir, speclib.parse_claims(text))
        self.assertEqual((got["C1"], got["C3"]), ("high", "medium"))

    def test_a_spec_without_stakes_is_treated_as_high(self):
        path = os.path.join(self.run_dir, "spec.md")
        write(path, "\n".join(l for l in read(path).split("\n") if not l.startswith(("- stakes", "- origin"))))
        self.status(factory_version="0.4.2")
        self.assertEqual(run_script("spec.py", "lint", path, "--run", self.run_dir)[:2], (0, ""))
        for n in (1, 2, 3):
            self.assertEqual(self.play(n, [("C1", "c1-%d" % n, {})])["verdict"], "FINDINGS")
        self.status(factory_version="0.5.0")
        self.assertIn("STAKES C1 missing", run_script("spec.py", "lint", path, "--run", self.run_dir)[1])


class CalibrateTest(Rounds):
    """What a person says matters to them, and what the factory does with it."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        self.rules = os.path.join(self.home, "priorities.md")

    def test_a_rule_for_the_repository_wins(self):
        calibrate.save(self.home, "security", "list", "calibrated 2027-01-10")
        calibrate.save(self.home, "security", "fix", "you, 2027-01-12", repo="o/r")
        rules, problems = calibrate.load(self.home)
        self.assertEqual(problems, [])
        self.assertEqual([(r["repo"], r["source"]) for r in rules],
                         [(None, "calibrated 2027-01-10"), ("o/r", "you, 2027-01-12")])
        self.assertEqual(calibrate.rule_for(rules, "security", "o/r")["action"], "fix")
        self.assertEqual(calibrate.rule_for(rules, "security", "o/other")["action"], "list")
        self.assertIsNone(calibrate.rule_for(rules, "layout", "o/r"))

    def test_saving_again_replaces_the_rule(self):
        for action in ("fix", "ignore"):
            calibrate.save(self.home, "docs", action, "you, 2027-01-12")
        self.assertEqual([r["action"] for r in calibrate.load(self.home)[0]], ["ignore"])

    def test_a_typo_costs_one_line_not_the_file(self):
        write(self.rules, "# What matters to you\n\n- layot: list\n- docs: maybe\n- wording: ignore\nmy own note\n")
        rules, problems = calibrate.load(self.home)
        self.assertEqual([(r["kind"], r["action"]) for r in rules], [("wording", "ignore")])
        self.assertEqual(len(problems), 2)
        self.assertIn("layot", problems[0])
        calibrate.save(self.home, "layout", "list", "you, 2027-01-12")
        self.assertIn("my own note", read(self.rules))
        code, out, err = run_script("calibrate.py", "rules", "--home", self.home)
        self.assertEqual(code, 0)
        self.assertIn("layout: list", out)
        self.assertIn("layot", err)

    def test_what_loses_data_cannot_be_calibrated(self):
        for kind in ("data-loss", "leak", "access"):
            code, out, err = run_script("calibrate.py", "set", "--home", self.home, "--kind", kind, "--action", "list")
            self.assertEqual(code, 2)
            self.assertIn("always fixed", err)
        write(self.rules, "- leak: ignore\n")
        rules, problems = calibrate.load(self.home)
        self.assertEqual((rules, len(problems)), ([], 1))

    def test_no_home_is_no_rules(self):
        self.assertEqual(calibrate.load(os.path.join(self.tmp, "nowhere")), ([], []))

    def test_the_home_of_an_epic_is_the_factory_home(self):
        for name in ("TOY-1", "_epics/TOY-2", "_drafts/idea"):
            self.assertEqual(calibrate.home_of(os.path.join(self.home, name)), self.home)

    def rule(self, kind, action):
        calibrate.save(self.home, kind, action, "test")

    def test_two_people_get_different_rounds_from_the_same_problems(self):
        found = [("C1", "c1-off-screen", {"kind": "layout"}), ("C3", "c3-odd", {"kind": "wording", "severity": "low"})]
        self.rule("layout", "list")
        self.rule("wording", "fix")
        self.play(1, found)
        self.assertEqual((self.last_triage["loop"], self.last_triage["limit"]), (["F-1-2"], ["F-1-1"]))
        self.rule("layout", "fix")
        self.rule("wording", "ignore")
        self.play(1, found)
        self.assertEqual((self.last_triage["loop"], self.last_triage["ignored"]), (["F-1-1"], ["F-1-2"]))

    def test_no_rule_moves_data_loss_leaks_or_access(self):
        write(self.rules, "".join("- %s: ignore\n" % k for k in calibrate.KINDS))
        self.stakes(C1="low")
        for impact in ("data-loss", "leak", "access"):
            self.play(1, [("C1", "c1-bad", {"kind": "layout", "impact": impact})])
            self.assertEqual(self.last_triage["loop"], ["F-1-1"], impact)
            self.play(1, [("C1", "c1-bad", {"kind": impact})])
            self.assertEqual(self.last_triage["loop"], ["F-1-1"], impact)
        for fields in ({"category": "security", "severity": "high"}, {"kind": "security", "severity": "high"}):
            self.play(1, [("C2", "c2-bad", fields)])
            self.assertEqual(self.last_triage["loop"], ["F-1-1"], fields)

    def test_ignoring_a_failing_high_claim_still_lists_it_first(self):
        self.stakes(C2="high")
        for action in ("ignore", "list"):
            self.rule("wrong-result", action)
            done = self.play(1, [("C2", "c2-odd", {"kind": "wrong-result"})])
            self.assertEqual((done["verdict"], done["open"]), ("OPEN", ["F-1-1"]))
            self.assertIn("### Open problems", self.report("pr-notes", 1)[1])

    def test_ignored_is_recorded_and_stays_out_of_the_pr(self):
        self.rule("wording", "ignore")
        done = self.play(1, [("C3", "c3-word", {"kind": "wording"})])
        self.assertEqual((done["verdict"], done["ignored"]), ("CLEAN", 1))
        self.assertEqual(self.ledger()["c3-word"]["status"], "ignored")
        self.assertIn("c3-word", read(os.path.join(self.v, "deferred-findings.md")))
        self.assertNotIn("c3-word", self.report("pr-notes", 1)[1])
        self.rule("wording", "list")
        self.play(2, [("C3", "c3-word", {"kind": "wording"})])
        self.assertEqual(self.ledger()["c3-word"]["status"], "limit")

    def test_fix_once_is_the_run_s_one_round(self):
        self.rule("layout", "fix-once")
        self.assertEqual(self.play(1, [("C1", "c1-a", {"kind": "layout", "severity": "low"})])["loop"], ["F-1-1"])
        self.assertEqual(self.play(2, [("C1", "c1-b", {"kind": "layout", "severity": "low"})])["open"], ["F-2-1"])

    def test_fix_until_clean_does_not_use_up_the_one_round(self):
        self.rule("layout", "fix")
        for n in (1, 2, 3):
            self.assertEqual(self.play(n, [("C1", "c1-%d" % n, {"kind": "layout", "severity": "low"})])["loop"], ["F-%d-1" % n])
        self.play(4, [("C1", "c1-wrong", {"kind": "wrong-result"})])
        self.assertEqual(self.last_triage["loop"], ["F-4-1"])

    def test_what_a_rule_changed_is_recorded_where_no_verifier_looks(self):
        self.rule("layout", "list")
        self.rule("crash", "fix-once")
        self.play(1, [("C1", "c1-off", {"kind": "layout"}), ("C5", "c5-dies", {"kind": "crash"})])
        got = lambda: json.loads(read(os.path.join(self.v, "rules-round-1.json")))
        self.assertEqual(got(), [{"id": "F-1-1", "claim": "C1", "rule": "layout: list (without it: loop)", "triage": "limit"}])
        self.assertNotIn("without it", read(os.path.join(self.v, "round-1.md")), "the retest verifier reads this")
        os.remove(self.rules)
        self.report("triage", 1, "--offline")
        self.assertEqual(got(), [])

    def test_rules_leave_what_kept_a_claim_from_being_checked_and_the_spec_alone(self):
        for kind in calibrate.KINDS:
            if kind not in calibrate.FLOOR:
                self.rule(kind, "ignore")
        judge = report.Judge(report.at(self.run_dir, 1), "medium")
        for fields, blocks in (({"category": "env", "claim": "C1", "kind": "docs"}, ()),
                               ({"category": "spec-gap", "claim": "spec", "kind": "docs"}, ()),
                               ({"category": "implementation-bug", "claim": "C1", "kind": "crash"}, ["C2"])):
            self.assertIsNone(judge.rule(fields, blocks), fields)
        self.assertEqual(judge.rule({"category": "implementation-bug", "claim": "C1", "kind": "crash"})["action"], "ignore")

    def test_a_reviewer_s_finding_follows_the_rule_too(self):
        self.rule("layout", "ignore")
        self.rule("test-gap", "list")
        block = ("### F-1-ux-%d  fingerprint: c1-%s\n- claim: C1  category: %s  severity: medium\n%s- repro: open it\n"
                 "- observed: off\n- expected: on\n\n")
        self.play(1, reviews={"ux.md": block % (1, "off", "implementation-bug", "- kind: layout\n") + block % (2, "thin", "test-gap", "")})
        path = os.path.join(self.run_dir, "build", "round-1", "findings.json")
        self.assertEqual({f["id"]: (f["kind"], f["triage"]) for f in json.loads(read(path))},
                         {"F-1-ux-1": ("layout", "note"), "F-1-ux-2": ("test-gap", "limit")})
        self.assertEqual(self.last_triage["ignored"], ["F-1-ux-1"])
        self.assertEqual({r["id"]: r["rule"] for r in json.loads(read(os.path.join(self.v, "rules-round-1.json")))},
                         {"F-1-ux-1": "layout: ignore (without it: loop)", "F-1-ux-2": "test-gap: list (without it: note)"})
        self.assertEqual(self.ledger()["c1-off"]["status"], "ignored")

    def test_nothing_a_later_reviewer_opens_tells_a_rule(self):
        self.rule("layout", "ignore")
        self.rule("wrong-result", "list")
        block = ("### F-1-%s-1  fingerprint: c1-%s\n- claim: C1  category: implementation-bug  severity: medium\n- kind: %s\n"
                 "- repro: open it\n- observed: off\n- expected: on\n\n")
        self.play(1, [("C1", "c1-sum", {"kind": "wrong-result"})],
                  reviews={"ux.md": block % ("ux", "off", "layout"), "qa.md": block % ("qa", "total", "wrong-result")})
        for path in glob.glob(os.path.join(self.run_dir, "build", "**", "*"), recursive=True) + \
                [os.path.join(self.v, "round-1.md")]:
            if os.path.isfile(path):
                for word in ("without it", '"rule"', "ignored"):
                    self.assertNotIn(word, read(path), path)

    def test_every_finding_names_its_kind_before_it_is_sorted(self):
        block = ("### F-1-sec-1  fingerprint: c1-again\n- claim: C1  category: implementation-bug  severity: medium\n%s"
                 "- repro: send it twice\n- observed: counted twice\n")
        for line, said in (("", "missing"), ("- kind: replay\n", "replay")):
            with self.assertRaises(AssertionError) as e:
                self.play(1, reviews={"security.md": block % line})
            self.assertIn("R12 F-1-sec-1 kind %s (security.md)" % said, str(e.exception))
            self.assertFalse(os.path.exists(os.path.join(self.run_dir, "build", "round-1", "findings.json")))
        # Asked again and still none: it is sorted as if nobody had a rule for it.
        self.rule("wrong-result", "ignore")
        self.assertEqual(self.json("triage", 1, "--offline", "--without-kind")["loop"], ["F-1-sec-1"])
        self.play(1, reviews={"security.md": block % "- kind: wrong-result\n"})
        self.assertEqual(self.last_triage["ignored"], ["F-1-sec-1"])

    def test_the_lint_names_the_verifier_that_gave_no_kind(self):
        for fields, said in (({"kind": "crash"}, ""), ({}, "R12 F-1-1 kind missing (fuzzer)")):
            self.play(1, [("C1", "c1-sum", fields)])
            self.assertEqual([l for l in self.report("lint", 1)[1].split("\n") if l.startswith("R12")], [said] if said else [])

    def test_a_reviewer_must_name_a_kind_from_the_list(self):
        for line, want in (("- kind: layot\n", "R12 F-1-1 kind layot"), ("", "R12 F-1-1 kind missing"), ("- kind: crash\n", "")):
            write(os.path.join(self.v, "round-1-fuzzer.md"), FUZZER_1.replace("- kind: wrong-result\n", line))
            self.json("plan", 1)
            out = self.report("selfcheck", 1, "--persona", "fuzzer")[1]
            self.assertEqual([l for l in out.split("\n") if l.startswith("R12")], [want] if want else [])

    def test_the_merged_finding_has_the_kind_of_the_worst_report(self):
        write(os.path.join(self.v, "round-1-fuzzer.md"), FUZZER_1)
        write(os.path.join(self.v, "round-1-attacker.md"),
              ATTACKER_1.replace("c2-letters-exit-zero", "c2-word-accepted").replace("wrong-result", "misleading"))
        self.json("plan", 1)
        self.json("merge", 1, "--personas", "attacker,fuzzer")
        got = report.parse_report(read(os.path.join(self.v, "round-1.md")))["findings"]
        self.assertEqual(next(f for f in got if f["fp"] == "c2-word-accepted")["fields"]["kind"], "wrong-result")

    def calibrate(self, *args):
        code, out, err = run_script("calibrate.py", *args)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def test_a_new_person_gets_eight_examples(self):
        for home in (os.path.join(self.tmp, "nowhere"), self.home):
            got = self.calibrate("sample", "--home", home)
            self.assertTrue(got["examples"])
            self.assertEqual(len(got["questions"]), 8)
            kinds = {q["kind"] for q in got["questions"]}
            self.assertEqual(len(kinds), 8)
            self.assertFalse(kinds & set(calibrate.FLOOR))
            for q in got["questions"]:
                self.assertTrue(q["observed"] and q["effect"] and q["id"], q)

    def test_real_problems_come_first_one_of_each_kind(self):
        self.play(1, [("C1", "c1-a", {"kind": "layout"}), ("C1", "c1-b", {"kind": "layout"}),
                      ("C2", "c2-a", {"kind": "leak", "impact": "leak"}), ("C3", "c3-a", {"kind": "wording"}),
                      ("C5", "c5-a", {"category": "env"})])
        got = self.calibrate("sample", "--home", self.home)["questions"]
        self.assertEqual([(q["id"], q["kind"]) for q in got[:3]],
                         [("TOY-1/F-1-1", "layout"), ("TOY-1/F-1-4", "wording"), ("TOY-1/F-1-2", "layout")])
        self.assertEqual((got[0]["from"], got[0]["claim"], got[0]["observed"]), ("TOY-1", "adds integers", "c1-a seen"))
        self.assertEqual(len(got), 8)
        self.assertNotIn("leak", [q["kind"] for q in got])

    def test_the_newest_problems_win_and_repeats_are_asked_once(self):
        self.play(1, [("C1", "c1-old", {"kind": "layout"}), ("C1", "c1-same", {"kind": "docs"})])
        self.play(2, [("C1", "c1-new", {"kind": "layout"}), ("C1", "c1-same", {"kind": "docs"})])
        got = [q["id"] for q in self.calibrate("sample", "--home", self.home)["questions"] if q["from"]]
        self.assertEqual(got, ["TOY-1/F-2-1", "TOY-1/F-2-2", "TOY-1/F-1-1"])

    def test_what_has_a_rule_is_not_asked_again(self):
        self.rule("layout", "list")
        self.play(1, [("C1", "c1-a", {"kind": "layout"}), ("C3", "c3-a", {"kind": "wording"})])
        self.assertNotIn("layout", [q["kind"] for q in self.calibrate("sample", "--home", self.home)["questions"]])

    def test_problems_from_before_kinds_existed_are_still_asked(self):
        self.play(1, [("C1", "c1-a", {})])
        got = self.calibrate("sample", "--home", self.home)["questions"]
        self.assertEqual((got[0]["id"], got[0]["kind"]), ("TOY-1/F-1-1", None))

    def test_a_run_that_cannot_be_read_is_skipped(self):
        self.play(1, [("C1", "c1-a", {"kind": "layout"})])
        write(os.path.join(self.home, "TOY-0", "status.json"), "{")
        write(os.path.join(self.home, "TOY-0", "verification", "round-1.md"), "garbage")
        self.assertEqual(self.calibrate("sample", "--home", self.home)["questions"][0]["id"], "TOY-1/F-1-1")

    def test_answers_become_rules(self):
        a = lambda kind, answer, high=False: {"kind": kind, "answer": answer, "high": high}
        answers = [a("layout", "list"), a("layout", "list"), a("layout", "fix"), a("test-gap", "fix"),
                   a("wrong-result", "fix", True), a("docs", "ignore"), a("docs", "list")]
        got = calibrate.understood(answers)
        self.assertEqual({r["kind"]: r["action"] for r in got},
                         {"layout": "list", "test-gap": "fix-once", "wrong-result": "fix", "docs": "list"})
        path = os.path.join(self.tmp, "answers.json")
        write(path, json.dumps(answers))
        got = self.calibrate("understand", "--answers", path)
        self.assertIn("test-gap", got["text"])
        self.assertIn("fix, one round", got["text"])
        self.assertIn("fix until clean", got["text"])
        write(path, json.dumps(got["rules"]))
        self.assertEqual(run_script("calibrate.py", "save", "--home", self.home, "--rules", path)[0], 0)
        rules = calibrate.load(self.home)[0]
        self.assertEqual({r["kind"]: r["action"] for r in rules}, {r["kind"]: r["action"] for r in got["rules"]})
        self.assertTrue(all(re.match(r"calibrated \d{4}-\d\d-\d\d$", r["source"]) for r in rules))

    def test_an_answer_that_makes_no_sense_saves_nothing(self):
        path = os.path.join(self.tmp, "answers.json")
        for bad in ('[{"kind": "leak", "answer": "ignore"}]', '[{"kind": null, "answer": "fix"}]', '[{"kind": "docs"}]', "{", "3"):
            write(path, bad)
            self.assertEqual(run_script("calibrate.py", "understand", "--answers", path)[0], 2, bad)
        write(path, '[{"kind": "docs", "action": "list"}, {"kind": "leak", "action": "list"}]')
        self.assertEqual(run_script("calibrate.py", "save", "--home", self.home, "--rules", path)[0], 2)
        self.assertFalse(os.path.exists(self.rules))

    def signals(self):
        return [(x["kind"], x["wants"], x["did"], x["ref"]) for x in calibrate.signals(self.home)]

    def test_changed_stakes_say_what_the_person_thinks_of_the_problem(self):
        self.play(1, [("C1", "c1-off", {"kind": "layout"})])
        for _ in range(2):
            speclib.apply_instructions(self.run_dir, ["stakes C1 low"])
        self.assertEqual(self.signals(), [("layout", "list", "stakes", "C1")])
        self.assertEqual(read(os.path.join(self.home, "signals.jsonl")).count("\n"), 1)
        speclib.apply_instructions(self.run_dir, ["stakes C1 high"])
        self.assertEqual(self.signals(), [("layout", "fix", "stakes", "C1")], "the last word counts")
        speclib.apply_instructions(self.run_dir, ["stakes C1 medium"])
        self.assertEqual(self.signals(), [("layout", "fix-once", "stakes", "C1")])

    def test_a_claim_without_problems_gives_no_signal(self):
        self.play(1, [("C1", "c1-old", {}), ("C2", "c2-leak", {"kind": "leak"})])
        self.assertEqual(speclib.apply_instructions(self.run_dir, ["drop C3", "drop C1", "stakes C2 low"]),
                         ["drop C3", "drop C1", "stakes C2 low"])
        self.assertEqual(self.signals(), [])

    def test_dropping_a_claim_is_a_signal(self):
        self.play(1, [("C3", "c3-word", {"kind": "wording"})])
        speclib.apply_instructions(self.run_dir, ["drop C3"])
        self.assertEqual(self.signals(), [("wording", "list", "drop", "C3")])

    def test_asking_for_a_listed_problem_is_a_signal_and_still_an_instruction(self):
        self.stakes(C1="low")
        self.play(1, [("C1", "c1-off", {"kind": "layout"})])
        for _ in range(3):
            self.assertEqual(speclib.apply_instructions(self.run_dir, ["fix f-1-1"]), [])
        self.assertEqual(self.signals(), [("layout", "fix-once", "fix", "F-1-1")])
        self.assertEqual(read(os.path.join(self.home, "signals.jsonl")).count("\n"), 1)
        speclib.apply_instructions(self.run_dir, ["fix F-9-9", "fix the header"])
        self.assertEqual(len(self.signals()), 1)

    def test_a_review_comment_is_a_signal(self):
        block = "### F-1-ux-1  fingerprint: c1-off\n- claim: C1  category: implementation-bug  kind: layout  severity: low\n- repro: x\n"
        self.play(1, reviews={"ux.md": block})
        args = ("signal", "--run", self.run_dir, "--did", "review", "--finding", "F-1-ux-1", "--wants")
        self.assertEqual(run_script("calibrate.py", *args, "ignore")[0], 0)
        self.assertEqual(self.signals(), [("layout", "ignore", "review", "F-1-ux-1")])
        self.assertEqual(run_script("calibrate.py", *args, "perhaps")[0], 2)

    def test_a_signal_that_cannot_be_written_never_stops_a_run(self):
        self.play(1, [("C1", "c1-off", {"kind": "layout"})])
        os.mkdir(os.path.join(self.home, "signals.jsonl"))
        self.assertEqual(speclib.apply_instructions(self.run_dir, ["stakes C1 low"]), ["stakes C1 low"])
        self.assertEqual(calibrate.signals(self.home), [])

    def test_a_broken_signal_line_is_left_out(self):
        self.play(1, [("C1", "c1-off", {"kind": "layout"})])
        write(os.path.join(self.home, "signals.jsonl"), '{"half\n3\n{"run": "A-1"}\n')
        speclib.apply_instructions(self.run_dir, ["stakes C1 low"])
        self.assertEqual(len(self.signals()), 1)

    def given(self, *rows):
        """rows: (run, kind, wants), each a signal one minute after the one before."""
        write(os.path.join(self.home, "signals.jsonl"), "".join(
            json.dumps({"ts": "2027-01-10T10:%02d:00Z" % i, "run": run, "repo": "o/r", "did": "stakes",
                        "ref": "C%d" % i, "kind": kind, "wants": wants}) + "\n" for i, (run, kind, wants) in enumerate(rows)))

    def run_ok(self, *args):
        code, out, err = run_script("calibrate.py", *args)
        self.assertEqual(code, 0, out + err)
        return out

    def propose(self, run="TOY-1"):
        return calibrate.propose(self.home, os.path.join(self.home, run))

    def test_two_runs_that_agree_make_a_proposal(self):
        for rows, want in (([("A-1", "layout", "list")], None),
                           ([("A-1", "layout", "list"), ("A-1", "layout", "list")], None),
                           ([("A-1", "layout", "list"), ("A-2", "layout", "fix")], None),
                           ([("A-1", "layout", "list"), ("A-2", "layout", "list")], ("layout", "list"))):
            self.given(*rows)
            got = self.propose()
            self.assertEqual(got and (got["kind"], got["action"]), want, rows)
        out = self.run_ok("propose", "--run", self.run_dir)
        self.assertEqual(out, "Your rules may be out of date:\n  layout: no rule → list\n  because: A-1 stakes C0, A-2 stakes C1\n"
                              "  /factory calibrate yes layout     /factory calibrate no layout\n")

    def test_a_rule_that_already_says_so_is_not_proposed(self):
        calibrate.save(self.home, "layout", "list", "calibrated 2027-01-01")
        self.given(("A-1", "layout", "list"), ("A-2", "layout", "list"))
        self.assertIsNone(self.propose())
        self.assertEqual(self.run_ok("propose", "--run", self.run_dir), "")

    def test_what_happened_before_the_rule_does_not_argue_with_it(self):
        self.given(("A-1", "layout", "list"), ("A-2", "layout", "list"))
        calibrate.save(self.home, "layout", "fix", "calibrated 2027-01-11")
        self.assertIsNone(self.propose())
        calibrate.save(self.home, "layout", "fix", "calibrated 2027-01-09")
        self.assertEqual((self.propose()["now"], self.propose()["action"]), ("fix", "list"))

    def test_a_refused_rule_needs_new_evidence(self):
        rows = [("A-1", "layout", "list"), ("A-2", "layout", "list")]
        self.given(*rows)
        self.propose()
        self.run_ok("answer", "--home", self.home, "--kind", "layout", "--say", "no")
        self.assertEqual(calibrate.load(self.home)[0], [])
        self.assertIsNone(self.propose("TOY-2"))
        self.given(*rows + [("A-3", "layout", "list")])
        self.assertIsNone(self.propose(), "this run had its proposal")
        self.assertEqual(self.propose("TOY-3")["action"], "list")

    def test_one_proposal_per_run_and_nothing_without_a_yes(self):
        self.given(*[(r, k, "list") for k in ("layout", "docs") for r in ("A-1", "A-2")])
        first = self.propose()
        self.assertEqual(self.propose(), first)
        self.assertEqual(self.propose("TOY-2")["kind"], first["kind"], "an open one is shown again, not a second one")
        self.assertEqual(calibrate.load(self.home)[0], [])
        self.run_ok("answer", "--home", self.home, "--kind", first["kind"], "--say", "yes")
        self.assertEqual([(r["kind"], r["action"]) for r in calibrate.load(self.home)[0]], [(first["kind"], "list")])
        self.assertEqual(self.propose("TOY-3")["kind"], "docs")

    def test_a_proposal_that_no_longer_holds_is_not_shown_again(self):
        self.given(("A-1", "layout", "list"), ("A-2", "layout", "list"))
        self.propose()
        calibrate.save(self.home, "layout", "list", "you, 2027-01-11")
        self.assertIsNone(self.propose("TOY-2"))
        self.assertEqual(run_script("calibrate.py", "answer", "--home", self.home, "--kind", "layout", "--say", "no")[0], 2)

    def test_a_repository_with_its_own_rule_gets_its_own_proposal(self):
        calibrate.save(self.home, "layout", "list", "calibrated 2027-01-01")
        calibrate.save(self.home, "layout", "fix", "you, 2027-01-02", repo="o/r")
        self.given(("A-1", "layout", "ignore"), ("A-2", "layout", "ignore"))
        self.assertEqual((self.propose()["repo"], self.propose()["now"]), ("o/r", "fix"))
        self.run_ok("answer", "--home", self.home, "--kind", "layout", "--say", "yes")
        self.assertEqual([(r["repo"], r["action"]) for r in calibrate.load(self.home)[0]], [(None, "list"), ("o/r", "ignore")])

    def dashboard(self):
        code, out, err = run_script("dashboard.py", "--home", self.home, "--now", "2027-01-12T10:00:00Z")
        self.assertEqual(code, 0, out + err)
        page = read(os.path.join(self.home, "_dashboard.html"))
        return out, page[:page.index('<script id="factory-lattice-data"')]

    def test_the_dashboard_shows_the_rules_and_what_they_changed(self):
        self.rule("layout", "list")
        self.play(1, [("C1", "c1-off", {"kind": "layout"})])
        self.play(2, [])
        for text in self.dashboard():
            self.assertIn("What matters to you", text)
            self.assertIn("layout: list", text)
            self.assertIn("F-1-1 layout: list (without it: loop)", text)
            self.assertNotIn("may be out of date", text)

    def test_the_dashboard_without_rules_names_the_command_once(self):
        self.play(1, [])
        for text in self.dashboard():
            self.assertEqual(len(re.findall("/factory calibrate", re.sub(r'data-copy="[^"]*"', "", text))), 1)
            self.assertNotIn("Changed by your rules", text)

    def test_the_dashboard_shows_typos_and_escapes_what_people_write(self):
        self.play(1, [])
        write(self.rules, "- layot: list\n- docs: list (<b>me</b>)\n")
        md, page = self.dashboard()
        self.assertIn("layot", md)
        self.assertIn("layot", page)
        self.assertNotIn("<b>me</b>", page)
        self.assertIn("&lt;b&gt;me", page)

    def test_the_dashboard_shows_an_open_proposal(self):
        self.play(1, [])
        self.given(("A-1", "layout", "list"), ("A-2", "layout", "list"))
        self.propose()
        for text in self.dashboard():
            self.assertIn("layout: no rule → list", text)
            self.assertIn("/factory calibrate yes layout", text)
            self.assertIn("/factory calibrate no layout", text)
        self.run_ok("answer", "--home", self.home, "--kind", "layout", "--say", "no")
        self.assertNotIn("calibrate yes", self.dashboard()[1])

    def test_a_missing_test_is_not_something_broken(self):
        gap = {"category": "test-gap", "severity": "medium", "claim": "C1"}
        self.assertEqual([report.decide(gap, "high", tries_left=False, rule=r)[0] for r in ("list", "ignore")], ["limit", "ignored"])
        broken = {"category": "implementation-bug", "kind": "layout", "severity": "medium", "claim": "C1"}
        self.assertEqual(report.decide(broken, "high", rule="ignore")[0], "open")

    def test_merging_reports_never_loses_what_is_always_fixed(self):
        def member(persona, **fields):
            return {"persona": persona, "id": "F-1-" + persona, "fp": "c2-x", "fields": dict({"claim": "C2", "category": "implementation-bug"}, **fields)}
        crash = member("fuzzer", kind="crash", severity="high")
        for other, kind in ((member("attacker", kind="security", severity="high"), "security"),
                            (member("attacker", category="security", severity="high"), "security"),
                            (member("attacker", kind="leak", severity="medium"), "leak"),
                            (member("attacker", kind="security", severity="medium"), "crash")):
            for members in ([crash, other], [other, crash]):
                got = report.merged_finding(report.at(self.run_dir, 1), "c2-x", {"id": "F-1-1", "members": members}, {})
                self.assertIn("- kind: " + kind, got)

    def test_serious_security_is_fixed_whatever_the_claim_the_rule_or_the_rounds_left(self):
        for more in ({"kind": "security"}, {"category": "security"}, {"kind": "security", "impact": "none"}):
            fields = dict({"claim": "C2", "category": "implementation-bug", "severity": "high"}, **more)
            for stakes in ("high", "medium", "low"):
                self.assertEqual(report.decide(fields, stakes, tries_left=False), ("loop", "high"), (more, stakes))

    def test_ignoring_a_minor_failure_of_a_high_claim_lists_it(self):
        self.stakes(C2="high")
        self.rule("wrong-result", "ignore")
        done = self.play(1, [("C2", "c2-odd", {"kind": "wrong-result", "severity": "low"})])
        self.assertEqual((self.last_triage["limit"], done["ignored"]), (["F-1-1"], 0))
        self.assertIn("Known limits", self.report("pr-notes", 1)[1])

    def test_the_latest_two_runs_outweigh_an_older_one(self):
        self.given(("A-1", "layout", "fix"), ("A-2", "layout", "list"), ("A-3", "layout", "list"))
        p = self.propose()
        self.assertEqual((p["action"], len(p["evidence"])), ("list", 2))
        self.given(("A-1", "layout", "list"), ("A-2", "layout", "list"), ("A-3", "layout", "fix"))
        self.assertEqual(calibrate.due(self.home), [])

    def test_fix_and_fix_once_agree_on_the_weaker(self):
        self.rule("layout", "list")
        self.given(("A-1", "layout", "fix"), ("A-2", "layout", "fix-once"))
        self.assertEqual([(d["action"], d["now"]) for d in calibrate.due(self.home)], [("fix-once", "list")])
        self.rule("layout", "fix")
        self.assertEqual(calibrate.due(self.home), [], "nobody asked for less")

    def test_the_merged_report_does_not_say_what_the_person_ignores(self):
        self.rule("wording", "ignore")
        self.play(1, [("C3", "c3-word", {"kind": "wording"})])
        self.assertNotIn("ignored", read(os.path.join(self.v, "round-1.md")))
        self.assertIn("- triage: ignored", read(os.path.join(self.v, "deferred-findings.md")), "the spec-writer fixes what says note")

    def test_rules_that_cannot_be_read_are_said_and_never_overwritten(self):
        with open(self.rules, "wb") as fh:
            fh.write("- layout: list (José)\n".encode("latin-1"))
        before = open(self.rules, "rb").read()
        rules, problems = calibrate.load(self.home)
        self.assertEqual((rules, len(problems)), ([], 1))
        self.assertRaises(ValueError, calibrate.save, self.home, "wording", "list", "test")
        self.assertEqual(open(self.rules, "rb").read(), before)

    def test_a_person_can_be_asked_again(self):
        for kind in calibrate.KINDS:
            if kind not in calibrate.FLOOR:
                self.rule(kind, "list")
        got = self.calibrate("sample", "--home", self.home)
        self.assertEqual((got["questions"], got["examples"]), ([], False))
        self.assertEqual(len(self.calibrate("sample", "--home", self.home, "--again")["questions"]), 8)

    def test_a_reviewer_finding_without_a_kind_does_not_stop_the_next_round(self):
        self.play(1, [("C1", "c1-off", {"kind": "layout"})],
                  reviews={"ux.md": "### F-1-ux-1  fingerprint: c1-focus\n- claim: C1  category: spec-gap  severity: low\n- repro: x\n"})
        self.play(2, [("C1", "c1-off-2", {"kind": "layout"})])
        self.assertEqual(self.last_triage["loop"] + self.last_triage["open"] + self.last_triage["limit"], ["F-2-1"])

    def test_replaying_a_run_under_opposite_rules(self):
        self.play(1, [("C1", "c1-off", {"kind": "layout"}), ("C3", "c3-word", {}), ("C5", "c5-gone", {"impact": "data-loss"})],
                  reviews={"ux.md": "### F-1-ux-1  fingerprint: c1-focus\n- claim: C1  category: implementation-bug  severity: low\n- repro: x\n"},
                  sort=("--without-kind",))
        self.play(2, [("C1", "c1-off-2", {"kind": "layout"})])
        self.given(("A-1", "layout", "list"), ("A-2", "wording", "list"))
        paths = []
        for name, rules in (("a", "- layout: fix\n- wording: ignore\n- accessibility: list\n"),
                            ("b", "- layout: ignore\n- wording: fix\n- accessibility: fix\n")):
            paths.append(os.path.join(self.tmp, name + ".md"))
            write(paths[-1], rules)
        kinds = os.path.join(self.tmp, "kinds.json")
        write(kinds, json.dumps({"c3-word": "wording", "c1-focus": "accessibility"}))
        everything = lambda: {p: read(p) for p in glob.glob(os.path.join(self.home, "**", "*"), recursive=True) if os.path.isfile(p)}
        before = everything()
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "benchmark", "replay_rules.py"), self.run_dir, "--kinds", kinds,
                            "--rules", paths[0], "--rules", paths[1], "--json"], stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 0)
        a, b = json.loads(r.stdout)
        self.assertEqual([x["loop"] for x in a["rounds"]], [["F-1-1", "F-1-3"], ["F-2-1"]])
        self.assertEqual([x["loop"] for x in b["rounds"]], [["F-1-2", "F-1-3", "F-1-ux-1"], []])
        self.assertEqual((a["rounds"][0]["limit"], a["rounds"][0]["ignored"]), (["F-1-ux-1"], ["F-1-2"]))
        self.assertEqual((a["signals"], a["against"], b["against"]), (2, 2, 2))
        self.assertEqual(everything(), before)


class ClaimLintTest(Base):
    """What a claim may say about where it comes from and what it may promise."""

    INTAKE = ("# TOY-1\n\n## Acceptance criteria\n- AC-1: adds integers\n- AC-2: words are rejected\n"
              "- AC-3: readable output (assumed)\n- AC-4: answers within 2 seconds\n")

    def lint(self, claim="C1", version="0.5.0", **fields):
        text = SPEC.replace("origin: ticket (AC-3)", "origin: assumed (AC-3)")
        for k, v in fields.items():
            text = speclib.set_field(text, claim, k, v)
        path = os.path.join(self.run_dir, "spec.md")
        write(path, text)
        write(os.path.join(self.run_dir, "intake.md"), self.INTAKE)
        write(os.path.join(self.run_dir, "status.json"), json.dumps({"round": 1, "factory_version": version}))
        return run_script("spec.py", "lint", path, "--run", self.run_dir)[1]

    def test_origin(self):
        self.assertEqual(self.lint(), "")
        self.assertIn("ORIGIN C1 cites AC-9, which the ticket does not have", self.lint(origin="ticket (AC-9)"))
        self.assertIn("ORIGIN C1 says ticket, but AC-3 is a guess", self.lint(origin="ticket (AC-3)"))
        self.assertIn("ORIGIN C1 is added and does not say why", self.lint(origin="added"))
        self.assertIn("ORIGIN C1 unreadable", self.lint(origin="obviously"))
        self.assertEqual(self.lint(origin="added (nothing else covers it)"), "")

    def test_stakes(self):
        self.assertIn('STAKES C1 unreadable "huge"', self.lint(stakes="huge"))
        self.assertIn("STAKES C1 gives no reason", self.lint(stakes="low"))
        self.assertIn("STAKES C1 says a person set it", self.lint(stakes="low (person: fine)"))

    def test_a_resource_limit_needs_someone_who_asked_for_it(self):
        self.assertIn('RESOURCE C1 "256 MiB"', self.lint(expect="prints 6 and stays under 256 MiB"))
        self.assertIn('RESOURCE C1 "5 seconds"', self.lint(expect="prints 6 within 5 seconds"))
        self.assertEqual(self.lint(expect="prints 6 within 2 seconds"), "", "AC-4 asks for it")
        self.assertIn("a security claim carries no resource limit",
                      self.lint("C2", type="security", bounds="any argument, in bounded memory; out: none"))
        self.assertEqual(self.lint(expect="rejects more than 10 arguments with exit 2"), "", "an input check")

    def test_the_answer_of_a_person_makes_a_promise_theirs(self):
        self.lint()
        decisions.log(self.run_dir, "prepare", "human", topic="resources", question="A memory limit?", choice="256 MiB")
        self.assertEqual(self.lint(expect="prints 6 and stays under 256 MiB of memory"), "")
        decisions.log(self.run_dir, "prepare", "agent", role="prepare", topic="resources", question="A time limit?", choice="not promised")
        self.assertIn("### Not promised\n\n- A time limit: not promised", self.report("pr-notes", 1)[1])


class PromiseTest(Rounds):
    """A promise that cannot be kept is made smaller, with a reason a person can read, instead of repaired for ever."""

    def promises(self, n):
        return self.report("promises", n)[:2]

    def snapshot(self, n):
        write(os.path.join(self.run_dir, "history", "spec-round-%d.md" % n), read(os.path.join(self.run_dir, "spec.md")))

    def spec(self, claim, field, value):
        path = os.path.join(self.run_dir, "spec.md")
        write(path, speclib.set_field(read(path), claim, field, value))

    def decide(self, n, ref, choice="only numbers", question=None, **kw):
        return decisions.log(self.run_dir, "spec", "agent", role="spec-writer", topic="bounds", round_n=n, ref=ref,
                             question=question or "What does %s promise?" % ref, choice=choice, **kw)

    def test_a_changed_bound_needs_a_reason(self):
        self.snapshot(1)
        self.assertEqual(self.promises(2), (0, ""))
        self.spec("C1", "bounds", "up to 10 integers; out: words, which are refused")
        code, out = self.promises(2)
        self.assertEqual(code, 1)
        self.assertIn("PROMISE C1 bounds changed", out)
        self.assertIn("up to 10 integers", out)
        long = "any file of up to 5,000 rows " + "with every separator in use " * 9
        self.spec("C1", "bounds", long + "and a header")
        self.snapshot(1)
        self.spec("C1", "bounds", long + "and no header")
        self.assertIn('was "… and a header", now "… and no header"', self.promises(2)[1], "what differs is what is shown")
        self.decide(1, "C1")
        self.assertEqual(self.promises(2)[0], 1, "a reason given in an earlier round is about an earlier change")
        self.decide(2, "C1", choice="up to 10 integers")
        self.assertEqual(self.promises(2), (0, ""))

    def test_a_bound_changed_after_the_build_of_round_one_counts_too(self):
        self.assertEqual(self.promises(1), (0, ""), "before the snapshot the spec is still being written")
        self.snapshot(1)
        self.spec("C1", "bounds", "two integers; out: more")
        self.assertIn("PROMISE C1 bounds changed", self.promises(1)[1])

    def test_a_dropped_claim_needs_a_reason_unless_a_person_dropped_it(self):
        self.snapshot(1)
        path = os.path.join(self.run_dir, "spec.md")
        before = read(path)
        self.spec("C5", "status", "removed-r2")
        self.assertIn("PROMISE C5 dropped", self.promises(2)[1])
        write(path, before)
        speclib.person_change(self.run_dir, "C5")
        self.assertEqual(self.promises(2), (0, ""))

    def test_a_claim_that_failed_twice_is_decided_not_only_fixed(self):
        self.play(1, [("C2", "c2-hole", {})])
        self.assertEqual((self.promises(2), self.json("finish", 1)["lane"]), ((0, ""), "fix"))
        done = self.play(2, [("C2", "c2-other-hole", {})])
        self.assertEqual((done["repeat_claims"], done["lane"]), (["C2"], "spec"))
        self.snapshot(2)
        code, out = self.promises(3)
        self.assertEqual(code, 1)
        self.assertIn("PROMISE C2 failed in rounds 1 and 2", out)
        self.decide(3, "C2", choice="keep it: the ticket asks for it and the input shows it")
        self.assertEqual(self.promises(3), (0, ""))

    def test_what_counts_as_failing_twice(self):
        qa = ("### F-%d-qa-1  fingerprint: c2-%d\n- claim: C2  category: %s  severity: medium\n- kind: %s\n"
              "- repro: x\n- observed: y\n")
        bug = ("implementation-bug", "wrong-result")
        for n in (1, 2):
            done = self.play(n, reviews={"qa.md": qa % ((n, n) + bug)})
        self.assertEqual(done["repeat_claims"], ["C2"], "a reviewer's finding breaks a promise as well")
        for n in (1, 2):
            done = self.play(n, [("C2", "c2-far-%d" % n, {"scope": "out-of-bound", "severity": "high"})], reviews={"qa.md": ""})
        self.assertEqual((done["repeat_claims"], done["loop"]), ([], ["F-2-1"]), "it was never promised")
        self.rule("test-gap", "fix")
        for n in (1, 2):
            done = self.play(n, reviews={"qa.md": qa % (n, n, "test-gap", "test-gap")})
        self.assertEqual((done["repeat_claims"], done["loop"]), ([], ["F-2-qa-1"]), "a thin test breaks no promise")

    def rule(self, kind, action):
        calibrate.save(os.path.join(self.tmp, "home"), kind, action, "test")

    def test_a_limit_the_builder_met_is_decided(self):
        path = os.path.join(self.run_dir, "build", "round-2", "builder-X1.md")
        head = "# Builder\n\n## Limits\n"
        for nothing in ("none\n", "- none\n", "| claim | what cannot be known | what the software does there |\n|---|---|---|\n"):
            write(path, head + nothing + "\n## Fixes\n| C5 | x |\n")
            self.assertEqual(self.promises(2), (0, ""), nothing)
        write(path, head + "| claim | what cannot be known | what the software does there |\n|---|---|---|\n"
                           "| C1 | which column is the text, without a header | guesses |\n\n## Fixes\n")
        code, out = self.promises(2)
        self.assertEqual(code, 1)
        self.assertIn("PROMISE C1 cannot hold: which column is the text, without a header; there it guesses (builder-X1.md)", out)
        self.decide(2, "C1", choice="files with a header; without one it asks")
        self.assertEqual(self.promises(2), (0, ""))

    def test_what_nobody_explained_is_recorded_before_the_round_starts(self):
        self.snapshot(1)
        self.spec("C1", "bounds", "two integers; out: more")
        self.status(round=2)
        self.json("plan", 2)
        self.json("plan", 2)
        rows = [r for r in decisions.read(self.run_dir)[0] if r["topic"] == "bounds"]
        self.assertEqual([(r["ref"], r["by"], r["choice"]) for r in rows], [("C1", "script", "two integers; out: more")])
        self.assertIn("nobody gave a reason", rows[0]["why"])
        self.assertEqual(self.promises(2), (0, ""))

    def test_a_person_sees_every_promise_that_was_decided(self):
        self.play(1, [])
        self.decide(1, "C1", choice="files with a header; without one it asks", why="nothing in the file says which column it is")
        self.decide(1, "C2", question="What happens to a row whose typed entry was voided?", choice="It adds the row", why="")
        decisions.log(self.run_dir, "spec", "human", topic="bounds", round_n=1, ref="C3", question="What does C3 promise?", choice="all")
        notes = self.report("pr-notes", 1)[1]
        self.assertIn("### Promises to check\n\n- C1: files with a header; without one it asks. "
                      "Why: nothing in the file says which column it is\n", notes)
        self.assertIn("\n- C2: What happens to a row whose typed entry was voided? It adds the row\n", notes + "\n")
        self.assertNotIn("C3", notes.split("### Promises to check")[1])
        code, out, err = run_script("dashboard.py", "--home", os.path.join(self.tmp, "home"))
        self.assertEqual(code, 0, err)
        self.assertIn("files with a header; without one it asks", out)
        self.assertIn('TOY-1 "D', out)
        page = read(os.path.join(self.tmp, "home", "_dashboard.html"))
        self.assertIn("promise changed", page)


class SuiteTest(Base):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "repo")
        write(os.path.join(self.repo, "a.txt"), "a\n")
        git(self.repo, "init", "-q")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "one")
        self.log = os.path.join(self.tmp, "ran")
        self.cmd = "echo ran >> %s; grep -q a a.txt" % self.log
        write(os.path.join(self.run_dir, "status.json"), json.dumps({"round": 1, "factory_version": "0.5.0"}))

    def suite(self, sub="run", *args):
        return run_script("suite.py", sub, "--run", self.run_dir, "--repo", self.repo, *args)

    def runs(self):
        return read(self.log).count("ran")

    def test_one_run_per_commit(self):
        self.assertEqual(self.suite("show")[0], 3)
        self.assertEqual(self.suite()[0], 2, "no command yet")
        self.assertIn(", ran)", self.suite("run", "--cmd", self.cmd)[1])
        self.assertIn(", reused)", self.suite()[1])
        self.assertIn("suite pass", self.suite("show")[1])
        self.assertEqual(self.runs(), 1)
        write(os.path.join(self.repo, "a.txt"), "b\n")
        self.assertEqual(self.suite()[0], 0, "a known commit answers whatever the checkout holds")
        git(self.repo, "commit", "-qam", "two")
        write(os.path.join(self.repo, "a.txt"), "c\n")
        self.assertIn("uncommitted changes", self.suite()[2])
        git(self.repo, "checkout", "-q", "a.txt")
        self.assertEqual((self.suite()[0], self.runs()), (1, 2))
        self.suite("run", "--force")
        self.assertEqual(self.runs(), 3)

    def test_verification_waits_for_one_suite_result_of_the_round(self):
        import suite as suitelib
        self.assertIn("suite.py run", suitelib.missing(self.run_dir, 1))
        self.suite("run", "--cmd", "false")
        self.assertIn("passing full suite", suitelib.missing(self.run_dir, 1))
        self.assertEqual(self.suite("known", "--why", "fails on the base too")[0], 0)
        self.assertIsNone(suitelib.missing(self.run_dir, 1))
        self.assertIn("suite.py run", suitelib.missing(self.run_dir, 2))
        write(os.path.join(self.run_dir, "status.json"), json.dumps({"round": 2}))
        self.suite()
        self.assertIsNone(suitelib.missing(self.run_dir, 2), "the same commit counts for the new round")
        self.suite("run", "--none", "docs only")
        self.assertIsNone(suitelib.missing(self.run_dir, 2))

    def test_a_pass_before_a_failing_commit_does_not_count(self):
        import suite as suitelib
        self.suite("run", "--cmd", self.cmd)
        self.assertIsNone(suitelib.missing(self.run_dir, 1))
        write(os.path.join(self.repo, "a.txt"), "b\n")
        git(self.repo, "commit", "-qam", "two")
        self.suite()
        self.assertIn("passing full suite", suitelib.missing(self.run_dir, 1))
        git(self.repo, "checkout", "-q", "HEAD~1")
        self.suite()
        self.assertIsNone(suitelib.missing(self.run_dir, 1), "a recorded pass checked again is the newest one")

    def test_clock_names_the_missing_suite_and_the_untested_seam(self):
        import clock as clocklib
        write(os.path.join(self.run_dir, "waves.json"), json.dumps({"packages": [
            {"id": "P1", "status": "done", "contracts": ["contracts/api.md"]},
            {"id": "P2", "status": "done", "contracts": ["contracts/api.md"]}]}))
        got = clocklib.missing_role_artifacts(self.run_dir, 1, "spec")
        self.assertIn("integration.md does not name contract contracts/api.md", got)
        self.assertIn("full suite result (suite.py run)", got)
        write(os.path.join(self.run_dir, "build", "round-1", "integration.md"), "contract: contracts/api.md\nheld\n")
        self.suite("run", "--cmd", "true")
        got = clocklib.missing_role_artifacts(self.run_dir, 1, "spec")
        self.assertFalse([g for g in got if "suite" in g or "contract" in g], got)
        write(os.path.join(self.run_dir, "status.json"), json.dumps({"round": 1, "factory_version": "0.4.2"}))
        self.assertFalse([g for g in clocklib.missing_role_artifacts(self.run_dir, 2, "spec") if "suite" in g],
                         "a run started before 0.5 has no such file")

    def test_checks_already_run_at_this_commit_are_not_run_again(self):
        out = os.path.join(self.v, "baseline-round-1.json")
        spec_path = os.path.join(self.run_dir, "spec.md")
        write(spec_path, re.sub(r"(?m)^- check: .*$", "- check: echo ran >> %s" % self.log, SPEC))
        args = ("--spec", spec_path, "--repo", self.repo, "--out", out)
        run_script("baseline.py", *args)
        first = self.runs()
        self.assertGreater(first, 0)
        self.assertIn('"reused": true', run_script("baseline.py", *args)[1])
        self.assertEqual(self.runs(), first)
        write(os.path.join(self.repo, "a.txt"), "b\n")
        git(self.repo, "commit", "-qam", "two")
        run_script("baseline.py", *args)
        self.assertEqual(self.runs(), 2 * first)


class DirectivesTest(Base):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "repo")
        self.mark = os.path.join(self.tmp, "ran")
        write(os.path.join(self.repo, "Makefile"), "test:\n\t@echo ran >> %s\n" % self.mark)
        git(self.repo, "init", "-q")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "one")

    def go(self, *cmd):
        r = subprocess.run([sys.executable, "-B", os.path.join(SCRIPTS, "directives.py"), "test", "--run", self.run_dir,
                            "--role", "qa", "--round", "1", "--"] + list(cmd), cwd=self.repo, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True)
        return r.returncode, r.stdout, r.stderr

    def test_what_counts_as_the_full_suite(self):
        import directives as d
        full = ["make test", "make -s test && echo ok", "cd x && CI=1 timeout 60 make test 2>&1 | tail -5",
                "python3 -B -m unittest discover -s tests", "python3.12 -m pytest -q", "node --test 'test/**/*.test.js'",
                "node --test --test-reporter=tap", "go test -race ./...", "npm run test", "bash -c 'make test'",
                "./all.sh", "./all.sh -v",
                "env -u PORT A=1 make test", "$p -W error -m unittest discover -s tests -t . --durations 14",
                "node --test test/*.test.js"]
        part = ["python3 -m unittest tests.test_a.B", "python3 -m unittest discover -s tests -p test_a.py",
                "pytest tests/test_a.py", "pytest -k name", "node --test test/a.test.js", "npm test -- a.test.js",
                "node --test --test-name-pattern='^C7:' 'test/**/*.test.js'", "go test ./pkg", "go test ./... -run X",
                "make run", "node --test tests/frontend/*.test.mjs", "make test TEST=a", "echo 'make test'", "npm ci", "git status"]
        for c in full:
            self.assertTrue(d.full_run([c], "npm ci && ./all.sh", self.repo), c)
        for c in part:
            self.assertIsNone(d.full_run([c], "npm ci && ./all.sh", self.repo), c)

    def test_a_glob_the_shell_expanded_is_the_full_suite(self):
        import directives as d
        names = ["test/%s.test.js" % n for n in "abcde"]
        for n in names:
            write(os.path.join(self.repo, n), "")
        self.assertTrue(d.full_run(["node", "--test"] + names, None, self.repo))
        self.assertIsNone(d.full_run(["node", "--test"] + names[:4], None, self.repo))

    def test_the_full_suite_is_refused_then_answered(self):
        code, _, err = self.go("make", "test")
        self.assertEqual(code, 4)
        self.assertIn("runs once per round", err)
        run_script("suite.py", "run", "--run", self.run_dir, "--repo", self.repo, "--cmd", "make test")
        self.assertEqual(read(self.mark).count("ran"), 1)
        code, out, _ = self.go("make", "test")
        self.assertEqual(code, 0)
        self.assertIn("suite pass", out)
        write(os.path.join(self.repo, "Makefile"), "test:\n\tfalse\n")
        self.assertEqual(self.go("make", "test")[0], 4, "the recorded result is not about uncommitted work")
        self.assertEqual(read(self.mark).count("ran"), 1)

    def test_other_commands_pass_through(self):
        self.assertEqual(self.go("bash", "-c", "echo hi; exit 3")[:2], (3, "hi\n"))
        self.assertEqual(self.go("echo a | tr a b")[:2], (0, "b\n"))
        self.go("make", "test")
        self.assertIn("qa: 2 runs, 0.0 min, 1 full runs stopped",
                      run_script("directives.py", "report", "--run", self.run_dir)[1])

    def test_each_role_gets_its_own(self):
        def show(role, *args):
            return run_script("directives.py", "show", "--role", role, *args)[1]
        run = ("--run", self.run_dir, "--round", "2")
        self.assertIn("Run only your own attacks", show("fuzzer-2", *run))
        self.assertIn("--role fuzzer-2 --round 2 --", show("fuzzer-2", *run))
        self.assertIn("Run only the tests your change affects", show("builder-P1", *run))
        self.assertNotIn("attacks", show("qa", *run))
        for text in (show("sanity-reviewer"), show("cartographer"), show("qa")):
            self.assertIn("Never run the full test suite", text)
            self.assertNotIn("{test}", text)
        show("builder", "--suite", "./all.sh", *run)
        import suite as suitelib
        self.assertEqual(suitelib.load(self.run_dir)["cmd"], "./all.sh")


    def test_only_those_who_write_claims_see_the_person_s_rules(self):
        home = os.path.join(self.tmp, "home")
        self.assertNotIn("What matters", directives.show("spec-writer", self.run_dir))
        write(os.path.join(self.run_dir, "status.json"), json.dumps({"round": 1, "repo": {"remote": "o/r"}}))
        calibrate.save(home, "layout", "list", "calibrated 2027-01-10")
        calibrate.save(home, "docs", "ignore", "you", repo="o/other")
        calibrate.save(home, "wording", "ignore", "you")
        calibrate.save(home, "wording", "fix", "you", repo="o/r")
        for role in ("spec-writer", "spec-critic"):
            got = directives.show(role, self.run_dir)
            self.assertIn("## What matters to this person", got)
            self.assertIn("layout: list", got)
            self.assertIn("wording: fix", got)
            self.assertNotIn("ignore", got.split("## What matters")[1])
            self.assertNotIn("What matters", directives.show(role))
        for role in ("verifier", "fuzzer-2", "attacker", "stranger", "retest", "qa", "security", "ux", "builder-P1",
                     "mutation-auditor", "intent-verifier"):
            self.assertNotIn("What matters", directives.show(role, self.run_dir), role)

    def test_no_role_file_names_the_rules(self):
        for path in glob.glob(os.path.join(ROOT, "skills", "*", "agents", "*.md")):
            self.assertNotIn("priorities.md", read(path), path)
            self.assertNotIn("rules-round", read(path), path)


class ContractPackagesTest(Base):
    A = {"id": "P1", "parallel_group": 0, "files": ["server/app.py", "server/db.py", "docs/api.md", "tests/test_app.py"],
         "claims": ["C1", "C2"]}
    B = {"id": "P2", "parallel_group": 1, "files": ["web/app.js", "web/view.js", "tests/app.test.js"], "claims": ["C3", "C5"]}

    def normalise(self, a=None, b=None, version="0.5.0", **top):
        write(os.path.join(self.run_dir, "status.json"), json.dumps({"round": 1, "factory_version": version}))
        raw = os.path.join(self.run_dir, "waves.raw.json")
        write(raw, json.dumps(dict(top, packages=[dict(self.A, **(a or {})), dict(self.B, **(b or {}))])))
        return run_script("waves.py", "normalise", "--in", raw, "--out", os.path.join(self.run_dir, "waves.json"))

    def test_waiting_for_an_interface_is_refused(self):
        for reason in ("docs/api.md: the documented HTTP API", "interface: the endpoints of server/app.py"):
            code, out, _ = self.normalise(b={"waits_for": reason})
            self.assertEqual((code, out.split()[0]), (1, "INTERFACE_ONLY"), reason)
        self.assertIn("WAIT_REASON P2 waits for P1", self.normalise()[1])
        self.assertIn("WAIT_REASON P2 waits for P1", self.normalise(b={"waits_for": "it is cleaner"})[1])

    def test_waiting_for_code_is_fine_and_its_reason_is_logged(self):
        self.assertEqual(self.normalise(b={"waits_for": "server/db.py: calls its migrate()"})[0], 0)
        rows, _ = decisions.read(self.run_dir)
        self.assertIn("P2 waits for P1: server/db.py: calls its migrate()", rows[-1]["why"])
        self.assertEqual(self.normalise(version="0.4.2")[0], 0, "a run started before 0.5 gives no reasons")

    def test_a_shared_contract_makes_them_parallel(self):
        c = {"contracts": ["contracts/api.md"], "parallel_group": 0}
        self.assertIn("MISSING_CONTRACT contracts/api.md", self.normalise(a=c, b=c)[1])
        write(os.path.join(self.run_dir, "contracts", "api.md"), "GET /sum -> {total}\n")
        code, out, _ = self.normalise(a=c, b=c)
        self.assertEqual((code, json.loads(out)["groups"], json.loads(out)["contracts"]), (0, [0], ["contracts/api.md"]))
        doc = json.loads(read(os.path.join(self.run_dir, "waves.json")))
        self.assertEqual(waves.compute_next(doc)["ready_ids"], ["P1", "P2"])
        self.assertIn("P1 and P2 share a contract", decisions.read(self.run_dir)[0][-1]["why"])
        self.assertIn("LONE_CONTRACT contracts/api.md", self.normalise(a=c)[1])

    def test_a_tiny_package_is_pointed_out(self):
        self.assertNotIn("warnings", json.loads(self.normalise(b={"waits_for": "server/db.py"})[1]))
        out = json.loads(self.normalise(b={"waits_for": "server/db.py", "files": ["web/app.js"], "claims": ["C3"]})[1])
        self.assertIn("TINY_PACKAGE P2: 1 source file and 1 claim", out["warnings"][0])


class TimingTest(unittest.TestCase):
    """benchmark/timing.py on a small made-up session."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-timing-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    @staticmethod
    def session(*steps):
        """Transcript lines. A step is (minute, "say" | "user", text) or (from, to, tool, input, output)."""
        out = []
        at = lambda m: "2026-01-31T%02d:%02d:00.000Z" % (10 + m // 60, m % 60)
        for i, step in enumerate(steps):
            if len(step) == 3:
                kind = "user" if step[1] == "user" else "assistant"
                out.append({"timestamp": at(step[0]), "type": kind, "message": {"content": step[2]}})
                continue
            a, b, tool, given, result = step
            out.append({"timestamp": at(a), "type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "t%d" % i, "name": tool, "input": given}]}})
            out.append({"timestamp": at(b), "type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t%d" % i, "content": result}]}})
        return "".join(json.dumps(d) + "\n" for d in out)

    def timing(self, *args):
        p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "benchmark", "timing.py")] + list(args),
                           capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def test_first_build_roles_suites_waits_and_idle_time(self):
        sh = lambda cmd: {"command": cmd}
        builder, qa = "Your role file is /x/agents/builder.md", "QA the change"
        side = os.path.join(self.tmp, "after")
        write(os.path.join(side, "main.jsonl"), "not json\n" + json.dumps({"type": "summary"}) + "\n" + self.session(
            (0, "user", "the ticket"),
            (1, 2, "Agent", {"prompt": builder, "description": "backend"}, "started"),
            (2, 3, "Agent", {"prompt": qa, "description": "qa for KEY r1"}, "started"),
            (40, 45, "Bash", sh("until [ -s qa.md ]; do sleep 5; done"), ""),
            (60, "say", "done")))
        write(os.path.join(side, "main", "subagents", "a.jsonl"), self.session(
            (2, "user", builder),
            (3, 5, "Bash", sh("python3 suite.py run --cmd 'make test'"), "suite pass at abc (120s, ran): make test"),
            (6, 7, "Bash", sh("python3 suite.py run"), "suite pass at abc (120s, reused): make test"),
            (20, "say", "built"),
            (50, "user", "fix this"), (55, "say", "fixed")))
        write(os.path.join(side, "main", "subagents", "b.jsonl"), self.session(
            (22, "user", qa),
            (23, 26, "Bash", sh("cd x && make test"), "ok"),
            (26, 27, "Bash", sh("echo 'run make test' > notes; cat <<'E'\nmake test\nE"), ""),
            (27, 28, "Bash", sh("node server.js & sleep 1; curl localhost"), ""),
            (40, "say", "report")))
        code, out, err = self.timing("after=" + side, "--json")
        self.assertEqual(code, 0, err)
        r = json.loads(out)["after"]
        self.assertEqual((r["total_min"], r["first_build_min"], r["after_build_min"]), (60, 20, 40))
        self.assertEqual((r["suite_runs"], r["suite_min"], r["sleep_min"]), (2, 5, 5))
        self.assertEqual((r["roles"]["builder"]["agent_min"], r["roles"]["qa"]["agent_min"]), (23, 18))  # idle 20 to 50 left out
        self.assertEqual(r["agents_at_once_min"], {"0": 19, "1": 41})

        code, out, err = self.timing(side, "after=" + side, "--skip", "2026-01-31T10:10/2026-01-31T10:15")
        self.assertEqual(code, 0, err)
        self.assertIn("until the first full build", out)
        self.assertRegex(out, r"minutes in all +55\.0 +55\.0")

    def test_bad_input_is_named(self):
        self.assertIn("no transcript", self.timing(self.tmp)[2])
        self.assertIn("--skip needs", self.timing(self.tmp, "--skip", "noon")[2])


class PartitionTest(Base):
    def test_a_full_round_gives_each_claim_to_the_personas_for_its_type(self):
        self.configure({})
        plan = self.json("plan", 1)
        self.assertEqual(plan["personas"], {"fuzzer": ["C1", "C2", "C5", "C6"], "attacker": ["C2"], "stranger": ["C3"]})
        self.assertEqual(plan["attempts"], {"C1": [2, 4], "C2": [3, 6], "C3": [1, 2], "C5": [2, 4], "C6": [2, 4]})
        write(os.path.join(self.v, "round-1-fuzzer.md"), persona_report(
            "fuzzer", passed("C1", "fuzzer", 2) + passed("C2", "fuzzer") + passed("C5", "fuzzer", 2) +
            passed("C6", "fuzzer", 1)))
        write(os.path.join(self.v, "round-1-attacker.md"), persona_report("attacker", passed("C2", "attacker")))

        # The stranger was planned and never spawned: its claim is not verified, whatever --personas says.
        self.json("merge", 1, "--personas", "fuzzer,attacker")
        text = read(os.path.join(self.v, "round-1.md"))
        self.assertIn("personas: fuzzer, attacker, stranger", text)
        self.assertIn("### C3 — UNVERIFIABLE → F-1-1 (env)", text)
        self.assertIn("fingerprint: env-stranger-no-report", text)

        write(os.path.join(self.v, "round-1-stranger.md"), persona_report("stranger", passed("C3", "stranger", 1)))
        self.assertEqual(self.json("merge", 1, "--personas", "fuzzer,attacker,stranger")["verdict"], "CLEAN")
        text = read(os.path.join(self.v, "round-1.md"))
        self.assertNotIn("not reported by", text)
        self.assertEqual(self.report("lint", 1)[1], "R3 C6 fuzzer 1\n", "two attempts are enough on a functional claim")

    def test_partition_follows_the_configured_personas(self):
        self.configure({"personas": ["fuzzer", "auditor"]})
        every = ["C1", "C2", "C3", "C5", "C6"]
        self.assertEqual(self.json("plan", 1)["personas"], {"fuzzer": every, "auditor": every},
                         "a claim whose personas are not configured falls to the first; an unknown persona gets all")
        self.configure({"verify": {"partition": {"functional": ["attacker"]},
                                   "attempts": {"functional": [1, 2], "high": [4, 6]}}})
        plan = self.json("plan", 1)
        self.assertEqual(plan["personas"], {"fuzzer": ["C2"], "attacker": ["C1", "C2", "C5", "C6"], "stranger": ["C3"]})
        self.assertEqual((plan["attempts"]["C2"], plan["attempts"]["C1"]), ([4, 6], [1, 2]))
        self.configure({"verify": {"partition": False}})
        self.assertIsNone(self.json("plan", 1)["personas"])

    def test_a_long_list_is_split_into_parallel_shards(self):
        ids = ["C%d" % i for i in range(1, 33)]
        out = report.shard({"fuzzer": ids, "attacker": ids[:16], "stranger": ["C3"], "retest": ids, "empty": []}, 12, 3)
        self.assertEqual([len(out[k]) for k in ("fuzzer", "fuzzer-2", "fuzzer-3")], [11, 11, 10])
        self.assertEqual(sum((out[k] for k in ("fuzzer", "fuzzer-2", "fuzzer-3")), []), ids, "every claim once, in order")
        self.assertEqual([len(out[k]) for k in ("attacker", "attacker-2")], [8, 8])
        self.assertEqual(out["stranger"], ["C3"])
        self.assertNotIn("stranger-2", out)
        self.assertEqual(out["empty"], [])
        self.assertEqual(report.shard({"fuzzer": ids[:12]}, 12, 3), {"fuzzer": ids[:12]}, "at the size, no split")
        self.assertEqual(len(report.shard({"fuzzer": ids}, 4, 3)), 3, "never more than the cap")
        self.assertEqual(report.persona_type("fuzzer-2"), "fuzzer")
        self.assertEqual(report.persona_type("attacker"), "attacker")

    def test_a_verifier_can_check_its_own_report_before_the_merge(self):
        self.configure({})
        self.json("plan", 1)
        path = os.path.join(self.v, "round-1-attacker.md")
        self.assertEqual(self.report("selfcheck", 1, "--persona", "attacker")[0], 1, "no report yet")
        write(path, persona_report("attacker", passed("C2", "attacker", 2), files="calc.py\nsrc/guard.ts\n"))
        code, out, _ = self.report("selfcheck", 1, "--persona", "attacker")
        self.assertEqual((code, out), (1, "R3 C2 attacker 2 (needs 3)\nR5 src/guard.ts\n"))
        write(path, persona_report("attacker", "### C2 - FAIL\n- baseline: ran it → exit 0\n\n"))
        self.assertEqual(self.report("selfcheck", 1, "--persona", "attacker")[1], "R4 no finding: C2\n")
        write(path, persona_report("attacker", passed("C9", "attacker")))
        self.assertEqual(self.report("selfcheck", 1, "--persona", "attacker")[1], "R2 missing C2\nR2 unknown C9\n")
        write(path, persona_report("attacker", passed("C2", "attacker")))
        self.assertEqual(self.report("selfcheck", 1, "--persona", "attacker"), (0, "", ""))

    def test_the_retest_verifier_checks_its_rechecks_itself(self):
        self.passing_round_one(lambda t: t.replace("- severity: medium\n- scope: out-of-bound",
                                                   "- severity: high\n- scope: out-of-bound"))
        self.json("plan", 2)
        path = os.path.join(self.v, "round-2-retest.md")
        write(path, persona_report("retest", passed("C1", "retest"), n=2, scope="delta"))
        self.assertEqual(self.report("selfcheck", 2, "--persona", "retest")[1],
                         "R10 head abc123 (the round is at fff999)\nR9 no recheck: F-1-1 c1-float-crash (retest)\n")
        write(path, read(path).replace("abc123", HEAD_2))
        self.assertEqual(self.report("selfcheck", 2, "--persona", "retest")[1],
                         "R9 no recheck: F-1-1 c1-float-crash (retest)\n")

    def test_a_check_that_covers_the_whole_bound_and_can_fail_takes_the_claim_off_the_personas(self):
        self.configure({})
        spec_path = os.path.join(self.run_dir, "spec.md")
        cover = "- cover: exhaustive (3 cases: no, one and ten arguments)\n"
        write(spec_path, SPEC.replace("- source: AC-1\n", cover + "- source: AC-1\n", 1)
              .replace("- source: AC-2\n", cover + "- source: AC-2\n"))
        self.assertEqual(speclib.lint(read(spec_path)), [])
        check = 'test "$(python3 calc.py 1 2 3)" = 6'
        write(os.path.join(self.v, "baseline-round-1.json"), json.dumps(
            {"head": "abc123def", "results": {c: {"exit": 0} for c in ("C1", "C2", "C5", "C6")}, "none": ["C3"]}))

        def red(**claims):
            write(os.path.join(self.v, "red.json"), json.dumps({"base": "def456", "claims": claims}))

        self.assertEqual(self.json("plan", 1)["scripted"], [], "nobody has seen the check fail")
        red(C1={"check": check, "exit": 0, "red": False})
        self.assertEqual(self.json("plan", 1)["scripted"], [], "the check passes without the change")
        red(C1={"check": "true", "exit": 1, "red": True})
        self.assertEqual(self.json("plan", 1)["scripted"], [], "the check was reworded since it was seen failing")
        red(C1={"check": check, "exit": 1, "red": True}, C2={"check": "! python3 calc.py a", "exit": 1, "red": True})
        self.configure({"verify": {"scripted": False}})
        self.assertEqual(self.json("plan", 1)["scripted"], [])
        self.configure({})
        plan = self.json("plan", 1)
        self.assertEqual((plan["scripted"], plan["targets"]), (["C1"], ["C2", "C3", "C5", "C6"]),
                         "a negative claim stays with the personas")
        self.assertEqual(plan["personas"], {"fuzzer": ["C2", "C5", "C6"], "attacker": ["C2"], "stranger": ["C3"]})

        write(os.path.join(self.v, "round-1-fuzzer.md"), persona_report(
            "fuzzer", passed("C2", "fuzzer") + passed("C5", "fuzzer", 2) + passed("C6", "fuzzer", 2)))
        write(os.path.join(self.v, "round-1-attacker.md"), persona_report("attacker", passed("C2", "attacker")))
        write(os.path.join(self.v, "round-1-stranger.md"), persona_report("stranger", passed("C3", "stranger", 1)))
        self.assertEqual(self.report("selfcheck", 1, "--persona", "fuzzer"), (0, "", ""))
        self.assertEqual(self.json("merge", 1, "--personas", "fuzzer,attacker,stranger")["verdict"], "CLEAN")
        text = read(os.path.join(self.v, "round-1.md"))
        self.assertIn("### C1 — PASS (scripted)\n- baseline: check exit 0 at abc123def (scripted, covers the whole bound; "
                      "failed at the base)\n", text)
        self.assertEqual(self.report("lint", 1), (0, "", ""))
        self.json("triage", 1, "--offline")
        self.assertEqual((self.json("finish", 1)["verdict"], read(spec_path).count("- status: pass-r1")), ("CLEAN", 5))

        # A scripted verdict the plan did not grant is a claim nobody attacked.
        path = os.path.join(self.v, "plan-round-1.json")
        write(path, json.dumps(dict(json.loads(read(path)), scripted=[])))
        self.assertIn("R3 C1 scripted, but the plan does not say so", self.report("lint", 1)[1])

    def test_a_scripted_claim_that_broke_goes_back_to_the_personas(self):
        self.round_one()
        self.json("triage", 1, "--offline")
        self.json("finish", 1)
        spec_path = os.path.join(self.run_dir, "spec.md")
        text = read(spec_path)
        for source in ("AC-1", "AC-2"):
            text = text.replace("- source: %s\n" % source, "- cover: exhaustive (2 cases)\n- source: %s\n" % source)
        self.assertEqual(text.count("- type: negative\n"), 1)
        text = text.replace("- type: negative\n", "- type: functional\n")
        write(spec_path, text)
        write(os.path.join(self.v, "baseline-round-2.json"), json.dumps(
            {"head": HEAD_2, "results": {c: {"exit": 0} for c in ("C1", "C2", "C5", "C6")}, "none": ["C3"]}))
        claims = {c["id"]: c["fields"]["check"] for c in speclib.parse_claims(text) if c["live"]}
        write(os.path.join(self.v, "red.json"), json.dumps(
            {"base": "def456", "claims": {c: {"check": claims[c], "exit": 1, "red": True} for c in ("C1", "C2", "C5", "C6")}}))
        plan = self.json("plan", 2, "--max-share", "1")
        self.assertEqual(plan["scope"], "delta")
        self.assertEqual((plan["scripted"], plan["targets"]), (["C1", "C5", "C6"], ["C2"]),
                         "the reworded claims are settled by their checks; C2 failed last round and is attacked again")
        self.assertEqual(plan["personas"], {"retest": ["C2", "C3"], "attacker": ["C2"]})
        # A full round knows no more about C2 than a delta round does: its check passing settles nothing.
        for more in (("--delta", "off"), ("--max-share", "0")):
            plan = self.json("plan", 2, *more)
            self.assertEqual((plan["scope"], plan["scripted"]), ("full", ["C1", "C5", "C6"]), more)
            self.assertIn("C2", plan["targets"])

    def test_a_claim_sent_back_twice_asks_for_a_premise_check(self):
        self.round_one()
        self.json("triage", 1, "--offline")
        self.assertEqual(self.json("finish", 1)["repeat_claims"], [])
        self.assertNotIn("Premise", self.report("loop-findings", 1)[1])
        again = FUZZER_1.replace("round 1", "round 2").replace("F-1-", "F-2-")
        write(os.path.join(self.v, "round-2-fuzzer.md"), again.replace("c2-word-accepted", "c2-empty-word-accepted"))
        self.json("merge", 2, "--personas", "fuzzer")
        self.json("triage", 2, "--offline")
        self.assertEqual(self.json("finish", 2)["repeat_claims"], ["C2"])
        out = self.report("loop-findings", 2)[1]
        self.assertIn("## Premise checks\n", out)
        self.assertIn("- C2: round 1 F-1-1 c2-word-accepted; round 2 F-2-1 c2-empty-word-accepted\n", out)

    def test_after_round_one_a_new_claim_needs_a_finding_that_was_sent_back(self):
        self.round_one()
        self.json("triage", 1, "--offline")
        self.json("finish", 1)
        spec_path = os.path.join(self.run_dir, "spec.md")
        claim = "\n### C%d: late idea\n- type: functional\n- verify: x\n- expect: y\n- bounds: z\n- check: true\n- source: %s\n"
        sources = ["finding F-1-1", "critique SC-2", "finding F-1-2", "finding F-2-ci-1", "instruction of 2026-01-02", ""]
        write(spec_path, read(spec_path) + "".join(claim % (n, s) for n, s in enumerate(sources, 7)))
        self.assertEqual(run_script("spec.py", "freeze", "--run", self.run_dir, "--round", "1")[:2], (0, ""))
        code, out, _ = run_script("spec.py", "freeze", "--run", self.run_dir, "--round", "2")
        self.assertEqual(code, 1)
        self.assertEqual(out.split("\n")[:-1], ['FROZEN C8 source "critique SC-2"', 'FROZEN C9 source "finding F-1-2"',
                                                'FROZEN C12 source "none"'],
                         "F-1-2 was deferred, so it does not buy a claim")
        snap = os.path.join(self.run_dir, "history", "spec-round-1.md")
        write(snap, read(snap).split("### C6:")[0])
        self.assertNotIn("C6", run_script("spec.py", "freeze", "--run", self.run_dir, "--round", "2")[1],
                         "round 1 gave C6 a verdict, so it is not new even when the snapshot missed it")


class BlockingRuleTest(unittest.TestCase):
    def test_every_row_of_the_table(self):
        def f(claim="C1", category="implementation-bug", severity="low", scope="in-bound", **more):
            return dict({"claim": claim, "category": category, "severity": severity, "scope": scope}, **more)
        low_out = f(scope="out-of-bound")
        rows = [
            # What it shows beats what its claim says, wherever it sits.
            (dict(low_out, impact="data-loss"), "low", False, True, ("loop", "high")),
            (f(claim="spec", category="spec-gap", impact="access"), "medium", False, False, ("loop", "high")),
            (f(impact="leak"), "medium", False, False, ("loop", "high")),
            (f(impact="none", severity="medium"), "low", False, True, ("limit", "low")),
            # Notes: nothing was stopped by it.
            (f(category="env"), "high", False, True, ("note", "high")),
            (f(claim="spec", category="spec-gap"), "medium", False, True, ("note", "medium")),
            (f(category="test-gap", severity="high"), "medium", False, True, ("note", "medium")),
            (f(category="test-gap", severity="medium"), "high", False, True, ("loop", "high")),
            # Low never starts a round, not even when nobody could check it.
            (f(severity="high"), "low", False, True, ("limit", "low")),
            (f(category="env", severity="high"), "low", True, True, ("limit", "low")),
            # High loops until clean, whatever is left of the budget; a small failure of a high claim is not high.
            (f(severity="medium"), "high", False, False, ("loop", "high")),
            (f(), "high", False, True, ("open", "high")),
            (f(category="test-gap", severity="medium"), "high", False, False, ("note", "high")),
            (f(severity="high"), "high", False, False, ("loop", "high")),
            (low_out, "high", False, True, ("deferred", "high")),
            (f(severity="high", scope="out-of-bound"), "high", False, True, ("loop", "high")),
            # Medium loops while a fix round is left, then stays open.
            (f(severity="medium"), "medium", False, True, ("loop", "medium")),
            (f(severity="medium"), "medium", False, False, ("open", "medium")),
            (f(claim="spec", category="spec-gap", severity="medium"), "medium", False, False, ("open", "medium")),
            (f(category="env"), "medium", True, True, ("loop", "medium")),
            (f(category="env"), "medium", True, False, ("open", "medium")),
            (f(), "medium", False, True, ("deferred", "medium")),
            (f(severity="medium", scope="out-of-bound"), "medium", False, True, ("deferred", "medium")),
        ]
        for fields, stakes, blocks, left, want in rows:
            self.assertEqual(report.decide(fields, stakes, blocks, "medium", left), want, (fields, stakes, blocks, left))
        self.assertEqual(report.decide(f(severity="medium"), "medium", False, "high")[0], "deferred")
        self.assertEqual(report.decide(f(severity="low"), "medium", False, "low")[0], "open")
        for stakes in ("low", "medium", "high"):  # with a round due anyway, what is low goes along, once
            self.assertEqual(report.decide(f(), stakes, along=True), ("loop", stakes))
            self.assertNotEqual(report.decide(f(), stakes, tries_left=False, along=True)[0], "loop")
        self.assertEqual(report.decide({"claim": "C1", "severity": "medium"}, "medium")[0], "loop", "no scope is in-bound")


class RepoTest(Base):
    def setUp(self):
        super().setUp()
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        write(os.path.join(self.repo, "README.md"), "toy\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = subprocess.check_output(["git", "-C", self.repo, "rev-parse", "HEAD"]).decode().strip()
        write(os.path.join(self.repo, "calc.py"),
              "import sys\n\n\ndef total(numbers):\n    result = 0\n    for n in numbers:\n"
              "        result = result + n\n    return result\n\n\ndef is_big(n):\n    return n > 10\n\n\n"
              "if __name__ == '__main__':\n    # a comment with 1 + 2 in it\n"
              "    print(total(int(a) for a in sys.argv[1:]))\n")
        write(os.path.join(self.repo, "test_calc.py"),
              "import unittest\nimport calc\n\n\nclass T(unittest.TestCase):\n"
              "    def test_total(self):\n        self.assertEqual(calc.total([1, 2, 3]), 6)\n\n"
              "    def test_big(self):\n        self.assertTrue(calc.is_big(20))\n"
              "        self.assertFalse(calc.is_big(1))\n\n\nif __name__ == '__main__':\n    unittest.main()\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "change")

    def test_baseline_runs_each_check(self):
        out = os.path.join(self.tmp, "baseline.json")
        spec_path = os.path.join(self.run_dir, "spec.md")
        write(spec_path, SPEC.replace("- check: ! python3 calc.py a", "- check: python3 calc.py a"))
        code, stdout, err = run_script("baseline.py", "--spec", spec_path, "--repo", self.repo, "--out", out)
        self.assertEqual(code, 1, stdout + err)
        res = json.loads(read(out))
        self.assertEqual(res["failed"], ["C2"])
        self.assertEqual(res["none"], ["C3"])
        self.assertEqual(sorted(res["results"]), ["C1", "C2", "C5", "C6"])
        self.assertEqual(res["results"]["C1"]["exit"], 0)
        self.assertEqual(len(res["head"]), 40)
        self.assertEqual(res["dirty"], [])
        code, _, _ = run_script("baseline.py", "--spec", spec_path, "--repo", self.repo, "--out", out,
                                "--only", "C1,C6")
        self.assertEqual(code, 0)
        self.assertEqual(sorted(json.loads(read(out))["results"]), ["C1", "C6"])

    def red(self, spec_path, *more):
        out = os.path.join(self.v, "red.json")
        code, stdout, err = run_script("baseline.py", "--spec", spec_path, "--repo", self.repo, "--out", out,
                                       "--red-at", self.base, "--scratch", os.path.join(self.tmp, "scratch"), *more)
        return code, (json.loads(stdout) if stdout.strip() else None), err

    def test_checks_are_run_once_at_the_base_to_see_which_can_fail(self):
        spec_path = os.path.join(self.run_dir, "spec.md")
        write(spec_path, SPEC.replace('- check: test "$(python3 calc.py)" = 0', "- check: `test -f README.md`"))
        code, out, err = self.red(spec_path)
        self.assertEqual(code, 0, err)
        self.assertEqual((out["ran"], out["green"]), (["C1", "C2", "C5", "C6"], ["C6"]),
                         "C2 is a negative claim: passing before the change is not news")
        rec = json.loads(read(os.path.join(self.v, "red.json")))
        self.assertEqual({c: v["red"] for c, v in rec["claims"].items()},
                         {"C1": True, "C2": False, "C5": True, "C6": False})
        self.assertEqual((rec["base"], rec["claims"]["C6"]["check"]), (self.base, "test -f README.md"))
        self.assertEqual(os.listdir(os.path.join(self.tmp, "scratch")), [])
        self.assertEqual(git_out(self.repo, "worktree", "list").count("\n"), 1)
        self.assertEqual(git_out(self.repo, "status", "--porcelain"), "")

        # Only a reworded check is run again; a claim that lost its check loses its record.
        write(spec_path, read(spec_path).replace("- check: `test -f README.md`", "- check: test -f calc.py")
              .replace('- check: test "$(python3 calc.py 7)" = 7', "- check: none (by eye)"))
        code, out, err = self.red(spec_path)
        self.assertEqual((code, out["ran"], out["green"]), (0, ["C6"], []), err)
        self.assertEqual(sorted(json.loads(read(os.path.join(self.v, "red.json")))["claims"]), ["C1", "C2", "C6"])
        self.assertEqual(self.red(spec_path)[1]["ran"], [])

    def test_a_setup_that_fails_at_the_base_records_nothing(self):
        spec_path = os.path.join(self.run_dir, "spec.md")
        write(spec_path, SPEC.replace("- setup: none", "- setup: `test -f calc.py`"))
        code, out, err = self.red(spec_path, "--setup")
        self.assertEqual((code, out["ran"], out["setup"]["exit"]), (4, [], 1), err)
        self.assertEqual(json.loads(read(os.path.join(self.v, "red.json")))["claims"], {})
        self.assertEqual(os.listdir(os.path.join(self.tmp, "scratch")), [])
        self.assertEqual(self.red(spec_path, "--red-at", "nope")[0], 3)

    def test_a_check_that_runs_no_test_fails(self):
        spec_path = os.path.join(self.tmp, "spec.md")
        write(spec_path, "## Claims\n"
              "### C1: filter matched nothing\n- check: printf ' Tests  40 skipped (40)\\n'\n\n"
              "### C2: one ran\n- check: printf ' Tests  1 passed | 39 skipped (40)\\n'\n\n"
              "### C3: go\n- check: printf 'ok  \\tpkg\\t0.01s [no tests to run]\\n'\n")
        out = os.path.join(self.tmp, "b.json")
        code, stdout, err = run_script("baseline.py", "--spec", spec_path, "--repo", self.repo, "--out", out)
        res = json.loads(read(out))
        self.assertEqual((code, res["failed"], res["vacuous"]), (1, ["C1", "C3"], ["C1", "C3"]), stdout + err)
        self.assertEqual(res["results"]["C1"]["vacuous"], "Tests  40 skipped (40)")
        self.assertEqual(res["results"]["C1"]["exit"], 0)
        self.assertIn("C1 exit 0 (", err)
        self.assertIn("no test ran: Tests  40 skipped (40)", err)

    def test_baseline_times_out_and_notices_litter(self):
        spec_path = os.path.join(self.tmp, "spec.md")
        write(spec_path, "## Claims\n### C1: slow\n- check: sleep 30\n\n### C2: litter\n- check: `touch left-behind`\n")
        out = os.path.join(self.tmp, "b.json")
        code, _, _ = run_script("baseline.py", "--spec", spec_path, "--repo", self.repo, "--out", out,
                                "--timeout", "1")
        res = json.loads(read(out))
        self.assertEqual((code, res["results"]["C1"]["exit"], res["failed"]), (3, 124, ["C1"]),
                         "a failed check must not hide the files another check left")
        self.assertEqual(res["timeout"], ["C1"])
        self.assertEqual(res["dirty"], ["?? left-behind"])
        code, _, _ = run_script("baseline.py", "--spec", spec_path, "--repo", self.repo, "--out", out,
                                "--only", "C2")
        self.assertEqual(code, 0, "the file was already there, so this run added nothing")
        os.remove(os.path.join(self.repo, "left-behind"))
        code, _, _ = run_script("baseline.py", "--spec", spec_path, "--repo", self.repo, "--out", out,
                                "--only", "C2")
        self.assertEqual((code, json.loads(read(out))["failed"]), (2, []))

    def test_a_failed_setup_blocks_the_round_before_anyone_is_spawned(self):
        spec_path = os.path.join(self.run_dir, "spec.md")
        out = os.path.join(self.v, "baseline-round-1.json")
        args = ("baseline.py", "--spec", spec_path, "--repo", self.repo, "--out", out, "--setup")
        self.assertEqual(run_script(*args)[0], 0)
        self.assertIsNone(json.loads(read(out))["setup"], "setup: none runs nothing")

        write(spec_path, SPEC.replace("- setup: none", "- setup: from the root, `touch built.txt`; then `exit 9` never runs"))
        self.assertEqual(run_script(*args)[0], 0)
        res = json.loads(read(out))
        self.assertEqual((res["setup"]["cmd"], res["setup"]["exit"], res["dirty"]), ("touch built.txt", 0, []))
        self.assertEqual(len(res["results"]), 4)

        write(spec_path, SPEC.replace("- setup: none", "- setup: `echo no lockfile; exit 7`"))
        code, _, _ = run_script(*args)
        res = json.loads(read(out))
        self.assertEqual((code, res["setup"]["exit"], res["results"]), (4, 7, {}))
        plan = self.json("plan", 1)
        self.assertEqual((plan["reason"], plan["personas"], plan["preflight"]["exit"]), ("setup failed", {}, 7))
        self.json("merge", 1, "--personas", "none")
        text = read(os.path.join(self.v, "round-1.md"))
        self.assertIn("personas: preflight", text)
        self.assertIn("### C1 — UNVERIFIABLE → F-1-1 (env)", text)
        self.assertIn("- reason: setup command `echo no lockfile; exit 7` exited 7 before any claim was run: no lockfile",
                      text)
        self.assertEqual(self.report("lint", 1), (0, "", ""))
        self.assertEqual(self.json("triage", 1, "--offline")["loop"], ["F-1-1"])
        done = self.json("finish", 1)
        self.assertEqual((done["verdict"], done["lane"], done["unverifiable"]), ("BLOCKED", "spec", 5))

    def test_a_failed_setup_reports_the_files_it_left(self):
        spec_path = os.path.join(self.run_dir, "spec.md")
        out = os.path.join(self.v, "baseline-round-1.json")
        write(spec_path, SPEC.replace("- setup: none", "- setup: `touch half-installed; exit 7`"))
        code, stdout, _ = run_script("baseline.py", "--spec", spec_path, "--repo", self.repo, "--out", out, "--setup")
        self.assertEqual((code, json.loads(read(out))["dirty"], json.loads(stdout)["dirty"]),
                         (6, ["?? half-installed"], ["?? half-installed"]))

    def test_a_blocked_round_closes_nothing_in_the_ledger(self):
        self.round_one()
        self.json("triage", 1, "--offline")
        self.json("finish", 1)
        self.assertEqual(self.ledger()["c2-word-accepted"]["status"], "open")
        spec_path = os.path.join(self.run_dir, "spec.md")
        write(os.path.join(self.run_dir, "history", "spec-round-2.md"), read(spec_path))
        write(spec_path, read(spec_path).replace("- setup: none", "- setup: `exit 7`"))
        code, _, _ = run_script("baseline.py", "--spec", spec_path, "--repo", self.repo,
                                "--out", os.path.join(self.v, "baseline-round-2.json"), "--setup")
        self.assertEqual(code, 4)
        self.assertEqual(self.json("plan", 2)["recheck"], [])
        self.json("merge", 2, "--personas", "none")
        self.json("triage", 2, "--offline")
        self.assertEqual(self.json("finish", 2)["verdict"], "BLOCKED")
        self.assertEqual(self.ledger()["c2-word-accepted"]["status"], "open", "nothing was rerun")
        self.assertEqual(self.json("plan", 3)["scope"], "full")

    def mutate(self, test_cmd, *extra):
        out = os.path.join(self.tmp, "mutation.json")
        md = os.path.join(self.tmp, "mutation.md")
        code, stdout, err = run_script(
            "mutate.py", "--repo", self.repo, "--since", self.base, "--test-cmd", test_cmd,
            "--scratch", os.path.join(self.tmp, "scratch"), "--out", out, "--md", md,
            "--key", "TOY-1", "--round", "1", *extra)
        return code, json.loads(read(out)), (read(md) if os.path.exists(md) else ""), stdout + err

    def test_mutation_run_finds_the_unguarded_boundary(self):
        code, res, md, log = self.mutate("python3 -m unittest -q test_calc")
        self.assertEqual(code, 1, log)
        got = {(m["line"], m["operator"]): m["result"] for m in res["mutants"]}
        self.assertEqual(got[(7, "plus-to-minus")], "killed")
        self.assertEqual(got[(12, "gt-to-ge")], "survived")
        self.assertEqual(got[(12, "number-plus-one")], "survived")
        self.assertNotIn(16, [m["line"] for m in res["mutants"]], "comment lines are not mutated")
        self.assertNotIn("test_calc.py", res["files"])
        self.assertEqual(res["cleanup"], {"scratch_removed": True, "status_unchanged": True, "head_unchanged": True})
        self.assertIn("### F-1-mut-1  fingerprint: survivor-calc-l12-", md)
        self.assertIn("tool: scripts/mutate.py", md)
        worktrees = subprocess.check_output(["git", "-C", self.repo, "worktree", "list"]).decode()
        self.assertEqual(len(worktrees.strip().split("\n")), 1)
        self.assertEqual(subprocess.check_output(["git", "-C", self.repo, "status", "--porcelain"]), b"")

    def test_mutation_run_refuses_a_red_baseline(self):
        code, res, md, _ = self.mutate("false")
        self.assertEqual(code, 3)
        self.assertIn("unmutated tests fail", res["problem"])
        self.assertEqual(md, "")
        self.assertTrue(res["cleanup"]["scratch_removed"])

    def test_mutation_run_removes_only_the_worktrees_it_made(self):
        theirs = os.path.join(self.tmp, "scratch", "mut-wt-0", "keep.txt")
        write(theirs, "someone else's scratch\n")
        code, res, _, log = self.mutate("python3 -m unittest -q test_calc")
        self.assertEqual(code, 1, log)
        self.assertEqual(read(theirs), "someone else's scratch\n")
        self.assertTrue(res["cleanup"]["scratch_removed"])
        self.assertEqual(os.listdir(os.path.join(self.tmp, "scratch")), ["mut-wt-0"])

    def test_mutation_run_fails_when_a_mutant_could_not_be_run(self):
        # The baseline passes and then removes the file every mutant needs.
        code, res, md, log = self.mutate("python3 -m unittest -q test_calc && rm calc.py")
        self.assertEqual(code, 3, log)
        self.assertRegex(res["problem"], r"^0 of \d+ mutants ran: mutant \d+ calc\.py:")
        self.assertEqual(res["mutants"], [])
        self.assertIn("FileNotFoundError", res["problem"])
        self.assertEqual(md, "", "an incomplete run must not look like a finished mutation report")
        self.assertEqual(res["cleanup"], {"scratch_removed": True, "status_unchanged": True, "head_unchanged": True})

    def test_mutation_run_fails_when_a_mutant_could_not_be_applied(self):
        # The setup rewrites the file, so no line in the scratch worktree matches the diff.
        code, res, md, log = self.mutate("true", "--setup", "printf '# rewritten\\n' > calc.py")
        self.assertEqual(code, 3, log)
        self.assertRegex(res["problem"], r"^(\d+) of \1 mutants could not be applied")
        self.assertEqual((res["killed"], res["survived"], res["score"]), (0, 0, "n/a"))
        self.assertEqual(md, "", "mutants that never ran must not read as every mutant killed")
        self.assertEqual(res["cleanup"], {"scratch_removed": True, "status_unchanged": True, "head_unchanged": True})

    def test_mutation_run_uses_one_worktree_for_a_very_large_repository(self):
        self.assertEqual(mutate.default_jobs(self.repo), mutate.DEFAULT_JOBS)
        limit, mutate.LARGE_REPO_FILES = mutate.LARGE_REPO_FILES, 1
        self.addCleanup(setattr, mutate, "LARGE_REPO_FILES", limit)
        self.assertEqual(mutate.default_jobs(self.repo), 1)
        code, res, _, log = self.mutate("python3 -m unittest -q test_calc", "--jobs", "2")
        self.assertEqual((code, res["jobs"]), (1, 2), log)

    def test_mutation_run_stops_at_the_time_limit_and_keeps_what_ran(self):
        code, res, md, log = self.mutate("sleep 0.2 && python3 -m unittest -q test_calc",
                                         "--max-minutes", "0.01", "--jobs", "1")
        self.assertEqual(code, 3, log)
        m = re.match(r"^time limit of 0\.01 minutes: (\d+) of (\d+) mutants ran; run the same", res["problem"])
        self.assertTrue(m, res["problem"])
        self.assertEqual(int(m.group(1)), len(res["mutants"]))
        self.assertLess(len(res["mutants"]), int(m.group(2)), "it stopped early")
        self.assertEqual(md, "")
        self.assertTrue(res["cleanup"]["scratch_removed"])

    def test_mutation_run_resumes_from_the_mutants_already_recorded(self):
        cmd = "python3 -m unittest -q test_calc"
        code, full, _, log = self.mutate(cmd)
        self.assertEqual((code, full["resumed"]), (1, 0), log)
        # As if the run was killed after all but the first two mutants.
        cut = dict(full, mutants=full["mutants"][2:], problem="incomplete: killed")
        write(os.path.join(self.tmp, "mutation.json"), json.dumps(cut))
        code, res, md, log = self.mutate(cmd)
        self.assertEqual((code, res["resumed"]), (1, len(full["mutants"]) - 2), log)
        self.assertNotIn("problem", res)
        self.assertEqual([(m["n"], m["result"]) for m in res["mutants"]],
                         [(m["n"], m["result"]) for m in full["mutants"]])
        self.assertIn("## Survivors (QA findings)", md)
        # Everything recorded: no scratch worktree is made at all.
        shutil.rmtree(os.path.join(self.tmp, "scratch"))
        code, res, _, log = self.mutate(cmd)
        self.assertEqual((code, res["resumed"]), (1, len(full["mutants"])), log)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "scratch")))
        # A different test command starts again.
        code, res, _, log = self.mutate(cmd + " -v")
        self.assertEqual(res["resumed"], 0, log)

    def test_mutation_run_respects_the_limit(self):
        code, res, _, log = self.mutate("python3 -m unittest -q test_calc", "--max", "2", "--jobs", "1")
        self.assertEqual(len(res["mutants"]), 2, log)
        self.assertEqual(len({m["line"] for m in res["mutants"]}), 2, "spread over lines first")


class MutantsTest(unittest.TestCase):
    def test_operators(self):
        def ops(line):
            return dict(mutate.mutants_of(line))
        self.assertEqual(ops("if (a === b && c) {"), {"eq-to-ne": "if (a !== b && c) {", "and-to-or": "if (a === b || c) {"})
        self.assertEqual(ops("    if x != 3 or not y:")["ne-to-eq"], "    if x == 3 or not y:")
        self.assertEqual(ops("    if x != 3 or not y:")["drop-not"], "    if x != 3 or y:")
        self.assertEqual(ops("    if x != 3 or not y:")["number-plus-one"], "    if x != 4 or not y:")
        self.assertEqual(ops("return a <= b")["le-to-lt"], "return a < b")
        self.assertEqual(ops("ok = True"), {"true-to-false": "ok = False"})
        self.assertEqual(mutate.mutants_of("  // if (a == b)"), [])
        self.assertEqual(mutate.mutants_of("x = load(path)"), [])
        self.assertEqual(ops("List<String> v2 = f(1.5);"), {})

    def test_added_lines(self):
        diff = ("diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -3,0 +4,2 @@ def f():\n+    x = 1\n+    y = 2\n"
                "@@ -10 +12 @@\n-    old\n+    new\n")
        self.assertEqual(mutate.added_lines(diff), [("a.py", 4, "    x = 1"), ("a.py", 5, "    y = 2"),
                                                    ("a.py", 12, "    new")])


class CostsTest(Base):
    def test_add_reads_every_shape_and_counts_spawns(self):
        path = os.path.join(self.run_dir, "costs.json")
        write(path, '[{"stage":"prepare","role":"cartographer","started":"2026-01-01T00:00:00Z",'
                    '"ended":"2026-01-01T00:04:00Z"}]\n{"stage":"spec","role":"qa","at":"2026-01-01T00:05:00Z"}\n')
        write(os.path.join(self.run_dir, "status.json"),
              json.dumps({"key": "TOY-1", "costs": {"spawns": 2, "by_stage": {"spec": 1}, "wall_minutes": 0}}))
        write(os.path.join(self.run_dir, "run.log"), "2026-01-01T00:00:00Z prepare started\n")
        code, _, err = run_script("costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", "verifier",
                                  "--started", "2026-01-01T00:10:00Z", "--ended", "2026-01-01T00:40:00Z")
        self.assertEqual(code, 0, err)
        run_script("costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", "merge",
                   "--started", "2026-01-01T00:40:00Z", "--ended", "2026-01-01T00:41:00Z", "--same-session")
        rows = json.loads(read(path))
        self.assertEqual([r["role"] for r in rows], ["cartographer", "qa", "verifier", "merge"])
        status = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual((status["costs"]["spawns"], status["costs"]["by_stage"]), (3, {"spec": 1, "verify": 2}))
        code, out, _ = run_script("costs.py", "summary", "--run", self.run_dir)
        self.assertIn("verifier", out)
        self.assertIn("30.0", out)
        write(os.path.join(self.tmp, "home", "config.json"), json.dumps({"budget": {"max_agent_spawns": 3}}))
        code, out, _ = run_script("costs.py", "checkpoint", "--run", self.run_dir, "--round", "2", "--inner", "1")
        self.assertIn("checkpoint round=2 spawns=3/3 wall=", out)
        self.assertIn("/240min inner=1/3", out)
        self.assertEqual(code, 1, "wall minutes since January are over the budget")
        self.assertIn("over: wall", out)
        self.assertIn("checkpoint round=2", read(os.path.join(self.run_dir, "run.log")))

    def test_wall_minutes_leave_out_the_wait_for_an_answer(self):
        import costs
        write(os.path.join(self.run_dir, "run.log"), "".join(l + "\n" for l in (
            "2026-01-01T00:00:00Z prepare start round=1",
            "2026-01-01T01:00:00Z escalated valve=builder-decision round=1",
            "2026-01-01T01:00:00Z checkpoint round=1 spawns=3/60 wall=60/480min inner=0/3",
            "2026-01-09T09:00:00Z escalated answered: option A",
            "2026-01-09T09:00:00Z escalated resume",
            "2026-01-09T09:30:00Z prepare start round=2",
            "2026-01-09T10:00:00Z gated pending_gate=spec",
            "2026-01-10T10:00:00Z spec resume",
        )))
        rows = [{"started": "2026-01-01T00:10:00Z", "ended": "2026-01-01T00:50:00Z"}]
        real_now = costs.now
        costs.now = lambda: "2026-01-10T10:20:00Z"
        try:
            self.assertEqual(costs.wall_minutes(self.run_dir, rows), 60 + 60 + 20)
        finally:
            costs.now = real_now

    def test_checkpoint_stops_when_the_inner_passes_are_spent(self):
        code, out, err = run_script("costs.py", "checkpoint", "--run", self.run_dir, "--round", "1", "--inner", "3")
        self.assertEqual(code, 0, out + err)
        code, out, _ = run_script("costs.py", "checkpoint", "--run", self.run_dir, "--round", "1", "--inner", "4")
        self.assertIn("inner=4/3", out)
        self.assertEqual(code, 1)
        self.assertIn("over: inner", out)

    def test_checkpoint_reads_a_per_run_raise_capped_at_twice_the_config(self):
        write(os.path.join(self.tmp, "home", "config.json"), json.dumps({"budget": {"max_inner_passes": 2}}))
        write(os.path.join(self.run_dir, "status.json"), json.dumps({"key": "TOY-1", "budget": {"max_inner_passes": 3}}))
        code, out, _ = run_script("costs.py", "checkpoint", "--run", self.run_dir, "--round", "1", "--inner", "3")
        self.assertIn("inner=3/3", out)
        self.assertEqual(code, 0, out)
        write(os.path.join(self.run_dir, "status.json"), json.dumps({"key": "TOY-1", "budget": {"max_inner_passes": 9}}))
        code, out, _ = run_script("costs.py", "checkpoint", "--run", self.run_dir, "--round", "1", "--inner", "5")
        self.assertIn("inner=5/4", out)
        self.assertEqual(code, 1)

    def test_checkpoint_counts_fix_passes_and_reports_a_slow_round(self):
        import contextlib
        import io
        import costs
        write(os.path.join(self.run_dir, "run.log"), "".join(l + "\n" for l in (
            "2026-01-01T00:00:00Z prepare start round=1",
            "2026-01-01T01:00:00Z checkpoint round=1 spawns=3/60 wall=60/240min inner=0/3",
            "2026-01-01T01:00:00Z prepare start round=2",
            "2026-01-01T01:05:00Z spec start round=2",
        )))
        for k in (1, 2):
            write(os.path.join(self.run_dir, "build", "round-2", "builder-fix-%d.md" % k), "x\n")
        write(os.path.join(self.run_dir, "build", "round-2", "builder.md"), "x\n")
        real_now = costs.now

        def checkpoint(at, *extra):
            costs.now = lambda: at
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    code = costs.main(["checkpoint", "--run", self.run_dir, "--round", "2"] + list(extra))
            finally:
                costs.now = real_now
            return code, buf.getvalue()

        code, out = checkpoint("2026-01-01T01:50:00Z")
        self.assertEqual(code, 0, out)
        self.assertIn("inner=2/3 round_wall=50/60min", out)
        self.assertNotIn("slow:", out)
        code, out = checkpoint("2026-01-01T02:30:00Z")
        self.assertEqual(code, 0, "a slow round is reported, not a valve")
        self.assertIn("round_wall=90/60min", out)
        self.assertIn("slow: round 2 took 90 min, target 60", out)
        self.assertEqual(checkpoint("2026-01-01T01:50:00Z", "--inner", "4")[0], 1, "--inner still overrides")

    def test_add_cost_usd_and_tokens_updates_rows_status_and_summary(self):
        write(os.path.join(self.run_dir, "status.json"),
              json.dumps({"key": "TOY-1", "costs": {"spawns": 0, "by_stage": {}, "wall_minutes": 0}}))
        code, out1, err1 = run_script(
            "costs.py", "add", "--run", self.run_dir, "--stage", "spec", "--role", "builder", "--model", "opus",
            "--started", "2026-01-01T00:00:00Z", "--ended", "2026-01-01T00:10:00Z",
            "--cost-usd", "0.1", "--tokens-in", "1200", "--tokens-out", "350",
        )
        self.assertEqual(code, 0, out1 + err1)
        code, out2, err2 = run_script(
            "costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", "verifier",
            "--started", "2026-01-01T00:10:00Z", "--ended", "2026-01-01T00:25:00Z",
            "--cost-usd", "0.2", "--tokens-in", "800", "--tokens-out", "150",
        )
        self.assertEqual(code, 0, out2 + err2)
        rows = json.loads(read(os.path.join(self.run_dir, "costs.json")))
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0]["cost_usd"], rows[0]["tokens_in"], rows[0]["tokens_out"]), (0.1, 1200, 350))
        self.assertEqual((rows[1]["cost_usd"], rows[1]["tokens_in"], rows[1]["tokens_out"]), (0.2, 800, 150))
        status = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual(
            (status["costs"]["spawns"], status["costs"]["cost_usd"],
             status["costs"]["tokens_in"], status["costs"]["tokens_out"]),
            (2, 0.3, 2000, 500),
        )
        code, summary, err = run_script("costs.py", "summary", "--run", self.run_dir)
        self.assertEqual(code, 0, summary + err)
        self.assertIn("builder", summary)
        self.assertIn("cost $0.10", summary)
        self.assertIn("tokens 1200 in / 350 out", summary)
        self.assertIn("verifier", summary)
        self.assertIn("15.0", summary)
        self.assertIn("cost $0.20", summary)
        self.assertIn("total: rows 2  minutes 25.0  cost $0.30  tokens 2000 in / 500 out", summary)

    def test_checkpoint_enforces_max_cost_usd_when_positive_and_ignores_zero(self):
        import contextlib
        import io
        import costs

        write(os.path.join(self.run_dir, "status.json"),
              json.dumps({"key": "TOY-1", "costs": {"spawns": 0, "by_stage": {}, "wall_minutes": 0}}))
        write(os.path.join(self.run_dir, "run.log"), "2026-01-01T00:00:00Z spec start round=1\n")
        for role, amt in (("builder", "0.1"), ("qa", "0.2")):
            run_script("costs.py", "add", "--run", self.run_dir, "--stage", "spec", "--role", role,
                       "--started", "2026-01-01T00:01:00Z", "--ended", "2026-01-01T00:05:00Z",
                       "--cost-usd", amt)

        real_now = costs.now

        def run_cp():
            costs.now = lambda: "2026-01-01T00:10:00Z"
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    rc = costs.main(["checkpoint", "--run", self.run_dir, "--round", "1"])
            finally:
                costs.now = real_now
            return rc, buf.getvalue()

        # max_cost_usd == 0 (disabled): reports cost=$0.30 and exits 0 even with huge spend.
        self.configure({"budget": {"max_cost_usd": 0}})
        rc, out = run_cp()
        self.assertEqual(rc, 0, out)
        self.assertIn("cost=$0.30\n", out)
        self.assertNotIn("over:", out)

        # Exact float boundary 0.1 + 0.2 == 0.30 against max_cost_usd: 0.30 must NOT trip!
        self.configure({"budget": {"max_cost_usd": 0.3}})
        rc, out = run_cp()
        self.assertEqual(rc, 0, out)
        self.assertIn("cost=$0.30/$0.30", out)
        self.assertNotIn("over:", out)

        # Exceeding max_cost_usd trips exit 1 with over: cost_usd.
        run_script("costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", "verifier",
                   "--started", "2026-01-01T00:06:00Z", "--ended", "2026-01-01T00:08:00Z",
                   "--cost-usd", "0.05")
        rc, out = run_cp()
        self.assertEqual(rc, 1, out)
        self.assertIn("cost=$0.35/$0.30", out)
        self.assertIn("over: cost_usd", out)

    def test_rebase_preserves_lifetime_totals_and_opens_fresh_budget_window_with_clock(self):
        import contextlib
        import io
        import costs

        self.configure({"budget": {
            "max_rounds": 2, "max_inner_passes": 2, "max_agent_spawns": 2,
            "max_wall_minutes": 30, "max_cost_usd": 1.0,
        }})
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "stage": "verify", "round": 2, "lane": "fix",
            "costs": {"spawns": 0, "by_stage": {}, "wall_minutes": 0},
            "history": [{"ts": "2026-01-01T00:00:00Z", "event": "created"}],
        }))
        write(os.path.join(self.run_dir, "run.log"), "2026-01-01T00:00:00Z prepare start round=1\n")
        for role, s, e, amt in (
            ("builder", "2026-01-01T00:00:00Z", "2026-01-01T00:20:00Z", "0.60"),
            ("verifier", "2026-01-01T00:20:00Z", "2026-01-01T00:35:00Z", "0.50"),
        ):
            run_script("costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", role,
                       "--started", s, "--ended", e, "--cost-usd", amt)
        b2 = os.path.join(self.run_dir, "build", "round-2")
        write(os.path.join(b2, "builder-fix-1.md"), "# Fix\n\n## Decisions needed\n- none\n")
        write(os.path.join(b2, "summary.md"), "# Summary\noutcome: complete\n")
        write(os.path.join(self.v, "round-1.md"),
              "# Verification round 1 - TOY-1\nverdict: FINDINGS\nstarted: 2026-01-01T00:15:00Z  finished: 2026-01-01T00:20:00Z\n\n## Claims\n")
        write(os.path.join(self.v, "round-2.md"),
              "# Verification round 2 - TOY-1\nverdict: FINDINGS\nstarted: 2026-01-01T00:30:00Z  finished: 2026-01-01T00:35:00Z\n\n## Claims\n")

        real_now = costs.now

        def call_costs(at, argv):
            costs.now = lambda: at
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    rc = costs.main(argv)
            finally:
                costs.now = real_now
            return rc, buf.getvalue()

        # Before rebase: round 2 exceeds wall (35 > 30) and cost_usd ($1.10 > $1.00), and clock.py escalates.
        rc, cp_before = call_costs("2026-01-01T00:35:00Z", ["checkpoint", "--run", self.run_dir, "--round", "2"])
        self.assertEqual(rc, 1, cp_before)
        self.assertIn("over: wall, cost_usd", cp_before)

        _, dec_raw, _ = run_script("clock.py", "decide", "--run", self.run_dir)
        dec_before = json.loads(dec_raw)
        self.assertEqual((dec_before["action"], dec_before["valve_tripped"]), ("escalate", True))

        # Run escalates at 00:35, waits 3 hours for human, then rebases at 03:35!
        with open(os.path.join(self.run_dir, "run.log"), "a", encoding="utf-8") as fh:
            fh.write("2026-01-01T00:35:00Z escalated valve=budget\n")
        rc, reb_out = call_costs("2026-01-01T03:35:00Z", ["rebase", "--run", self.run_dir])
        self.assertEqual(rc, 0, reb_out)
        reb = json.loads(reb_out)
        self.assertEqual(reb, {
            "baseline_spawns": 2,
            "baseline_wall_minutes": 35,
            "baseline_cost_usd": 1.1,
            "baseline_rounds": 2,
        })
        st = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual(
            (st["costs"]["spawns"], st["costs"]["wall_minutes"], st["costs"]["cost_usd"], st["costs"]["by_stage"]),
            (2, 35, 1.1, {"verify": 2}),
        )
        self.assertIn("costs rebased spawns=2 wall=35min cost=$1.10 round=2",
                      read(os.path.join(self.run_dir, "run.log")))

        # Resume into round 3: 1 spawn, 10 active minutes, $0.40 -> within fresh window!
        with open(os.path.join(self.run_dir, "run.log"), "a", encoding="utf-8") as fh:
            fh.write("2026-01-01T03:35:00Z spec start round=3\n")
        st["round"] = 3
        st["stage"] = "verify"
        st["lane"] = "fix"
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st))
        b3 = os.path.join(self.run_dir, "build", "round-3")
        write(os.path.join(b3, "builder-fix-1.md"), "# Fix\n\n## Decisions needed\n- none\n")
        write(os.path.join(b3, "summary.md"), "# Summary\noutcome: complete\n")
        write(os.path.join(self.v, "round-3.md"),
              "# Verification round 3 - TOY-1\nverdict: FINDINGS\nstarted: 2026-01-01T03:40:00Z  finished: 2026-01-01T03:45:00Z\n\n## Claims\n")
        run_script("costs.py", "add", "--run", self.run_dir, "--stage", "spec", "--role", "builder",
                   "--started", "2026-01-01T03:35:00Z", "--ended", "2026-01-01T03:45:00Z", "--cost-usd", "0.40")

        rc, cp_after = call_costs("2026-01-01T03:45:00Z", ["checkpoint", "--run", self.run_dir, "--round", "3"])
        self.assertEqual(rc, 0, cp_after)
        self.assertIn("checkpoint round=3 spawns=1/2 wall=10/30min inner=1/2 round_wall=10/60min cost=$0.40/$1.00",
                      cp_after)
        _, dec_raw, _ = run_script("clock.py", "decide", "--run", self.run_dir)
        dec_after = json.loads(dec_raw)
        self.assertEqual((dec_after["action"], dec_after["valve_tripped"]), ("next_round", False))

        rc, sum_out = call_costs("2026-01-01T03:45:00Z", ["summary", "--run", self.run_dir])
        self.assertEqual(rc, 0, sum_out)
        self.assertIn("total: rows 3  minutes 45.0  cost $1.50  (window: spawns 1  wall 10min  cost $0.40)", sum_out)

        # Now exceed max_cost_usd inside the new window ($0.40 + $0.75 = $1.15 > $1.00) -> trips again!
        run_script("costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", "verifier",
                   "--started", "2026-01-01T03:45:00Z", "--ended", "2026-01-01T03:50:00Z", "--cost-usd", "0.75")
        rc, cp_over = call_costs("2026-01-01T03:50:00Z", ["checkpoint", "--run", self.run_dir, "--round", "3"])
        self.assertEqual(rc, 1, cp_over)
        self.assertIn("over: cost_usd", cp_over)
        _, dec_raw, _ = run_script("clock.py", "decide", "--run", self.run_dir)
        dec_over = json.loads(dec_raw)
        self.assertEqual((dec_over["action"], dec_over["valve_tripped"]), ("escalate", True))
        self.assertTrue(any("cost_usd 1.15 > 1.00" in b for b in dec_over["blockers"]))

    def test_subsession_isolation_counts_spawns_checkpoint_and_summary(self):
        import contextlib
        import io
        import costs

        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "costs": {"spawns": 0, "by_stage": {}, "wall_minutes": 0},
        }))
        write(os.path.join(self.run_dir, "run.log"), "2026-01-01T00:00:00Z spec start round=1\n")

        # 1. --subsession records isolation: subsession and increments spawns.
        c1, out1, err1 = run_script(
            "costs.py", "add", "--run", self.run_dir, "--stage", "spec", "--role", "builder", "--model", "opus",
            "--started", "2026-01-01T00:00:00Z", "--ended", "2026-01-01T00:12:00Z",
            "--subsession", "--cost-usd", "0.25", "--tokens-in", "1000", "--tokens-out", "200",
        )
        self.assertEqual(c1, 0, out1 + err1)
        self.assertEqual(json.loads(out1)["isolation"], "subsession")

        # 2. Explicit --isolation subsession wins even if --same-session is also passed.
        c2, out2, err2 = run_script(
            "costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", "verifier:fuzzer",
            "--started", "2026-01-01T00:12:00Z", "--ended", "2026-01-01T00:20:00Z",
            "--isolation", "subsession", "--same-session", "--cost-usd", "0.15",
            "--tokens-in", "600", "--tokens-out", "100",
        )
        self.assertEqual(c2, 0, out2 + err2)
        self.assertEqual(json.loads(out2)["isolation"], "subsession")

        # 3. Default subagent row + --same-session inline row + explicit --isolation same-session overriding --subsession.
        run_script(
            "costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", "verifier:attacker",
            "--started", "2026-01-01T00:20:00Z", "--ended", "2026-01-01T00:26:00Z", "--cost-usd", "0.10",
        )
        run_script(
            "costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", "merge",
            "--started", "2026-01-01T00:26:00Z", "--ended", "2026-01-01T00:27:00Z", "--same-session",
        )
        c5, out5, _ = run_script(
            "costs.py", "add", "--run", self.run_dir, "--stage", "nurse", "--role", "triage",
            "--started", "2026-01-01T00:27:00Z", "--ended", "2026-01-01T00:28:00Z",
            "--isolation", "same-session", "--subsession",
        )
        self.assertEqual((c5, json.loads(out5)["isolation"]), (0, "same-session"))

        # Invalid --isolation rejected by argparse.
        bad_rc, _, _ = run_script(
            "costs.py", "add", "--run", self.run_dir, "--stage", "spec", "--role", "qa",
            "--started", "2026-01-01T00:28:00Z", "--isolation", "bogus",
        )
        self.assertNotEqual(bad_rc, 0)

        rows = json.loads(read(os.path.join(self.run_dir, "costs.json")))
        self.assertEqual([r["isolation"] for r in rows],
                         ["subsession", "subsession", "subagent", "same-session", "same-session"])
        st = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual(st["costs"]["spawns"], 3, "2 subsession + 1 subagent = 3 isolated spawns")
        self.assertEqual(st["costs"]["by_isolation"], {"subsession": 2, "subagent": 1, "same-session": 2})

        # Checkpoint counts both subagent and subsession rows from costs.json even if status.costs.spawns was 0!
        st_zero = dict(st, costs={"spawns": 0, "by_stage": {}, "wall_minutes": 0})
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_zero))
        real_now = costs.now

        def run_cp(max_spawns):
            self.configure({"budget": {"max_agent_spawns": max_spawns}})
            costs.now = lambda: "2026-01-01T00:30:00Z"
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    rc = costs.main(["checkpoint", "--run", self.run_dir, "--round", "1"])
            finally:
                costs.now = real_now
            return rc, buf.getvalue()

        rc_ok, out_ok = run_cp(3)
        self.assertEqual(rc_ok, 0, out_ok)
        self.assertIn("spawns=3/3", out_ok)

        rc_over, out_over = run_cp(2)
        self.assertEqual(rc_over, 1, out_over)
        self.assertIn("spawns=3/2", out_over)
        self.assertIn("over: spawns", out_over)

        # Summary includes by isolation breakdown alongside stage, role, and total.
        s_rc, summary, s_err = run_script("costs.py", "summary", "--run", self.run_dir)
        self.assertEqual(s_rc, 0, summary + s_err)
        self.assertIn("by isolation:\n", summary)
        self.assertIn("subsession         rows   2  minutes   20.0  cost $0.40  tokens 1600 in / 300 out", summary)
        self.assertIn("subagent           rows   1  minutes    6.0  cost $0.10  tokens 0 in / 0 out", summary)
        self.assertIn("same-session       rows   2  minutes    2.0  cost $0.00  tokens 0 in / 0 out", summary)
        self.assertIn("total: rows 5  minutes 28.0  cost $0.50  tokens 1600 in / 300 out", summary)


class ClockTest(Base):
    def write_status(self, **overrides):
        base = {
            "key": "TOY-1",
            "profile": "discovered",
            "mode": "code",
            "epic": None,
            "stage": "prepare",
            "round": 1,
            "lane": None,
            "repo": {"path": None, "remote": "owner/repo", "base": "main", "base_sha": None},
            "branch": {"name": "feat-toy-1", "pushed_sha": "abc12345"},
            "ticket": {"url": "https://example.test/TOY-1", "summary": "Add sum cli", "size": "S"},
            "children": [],
            "pr": {"number": None, "url": None, "draft": True, "ready_at": None, "merged_sha": None},
            "nurse": {"done": False, "passes": 0, "last_head": None, "retries": {}, "blocked": None},
            "review": {"last_seen": None, "open_items": 0},
            "sanity": {"verdict": None, "head": None, "body_hash": None, "checked_at": None},
            "sentinel": {"live_at": None, "window_end": None, "passes": 0},
            "gates": ["merge"],
            "pending_gate": None,
            "overrides": {},
            "instructions": [],
            "gaps": [],
            "lock": {"owner": None, "since": None},
            "costs": {"spawns": 0, "by_stage": {}, "wall_minutes": 0},
            "history": [{"ts": "2026-01-01T00:00:00Z", "event": "created"}],
        }
        base.update(overrides)
        write(os.path.join(self.run_dir, "status.json"), json.dumps(base, indent=2) + "\n")
        return base

    def clock(self, subcmd, *args, env=None):
        run_env = os.environ.copy()
        if env:
            run_env.update(env)
        r = subprocess.run(
            [sys.executable, "-B", os.path.join(SCRIPTS, "clock.py"), subcmd, "--run", self.run_dir] + list(args),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=run_env,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def write_complete_build(self, n=1, outcome="complete", decisions="- none\n"):
        b = os.path.join(self.run_dir, "build", "round-%d" % n)
        if n == 1:
            write(os.path.join(b, "intent-checks.md"), "### IC-1: adds integers\n")
        write(os.path.join(b, "intent-gaps.md"), "# Intent gaps\n")
        write(os.path.join(b, "spec-critique.md"), "# Critique\n")
        write(os.path.join(b, "builder.md"),
              "# Builder\n\n## Claims\n| C1 | done | abc | ok |\n\n## Decisions needed\n" + decisions)
        write(os.path.join(b, "summary.md"), "# Summary\noutcome: %s\n" % outcome)

    def write_verdict(self, n, verdict, finished="2026-01-01T01:00:00Z"):
        write(
            os.path.join(self.v, "round-%d.md" % n),
            "# Verification round %d - TOY-1\nverdict: %s\nstarted: 2026-01-01T00:50:00Z  finished: %s\n\n## Claims\n"
            % (n, verdict, finished),
        )

    def test_role_artifact_guard_and_spec_gate_and_fix_lane(self):
        # Missing role artifacts in round 1 block verify and spec advance.
        self.write_status(stage="verify", round=1, gates=["spec", "merge"])
        b1 = os.path.join(self.run_dir, "build", "round-1")
        write(os.path.join(b1, "builder.md"), "# Builder\n\n## Decisions needed\n- none\n")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"]), ("run_spec", "spec"))
        self.assertEqual(dec["blockers"], ["intent-checks.md", "intent-gaps.md", "spec-critique.md", "summary.md"])

        # Round 1 intent-checks in $RUN/intent/checks-round-1.md satisfies pre-builder spec gate.
        os.remove(os.path.join(b1, "builder.md"))
        self.write_status(stage="spec", round=1, gates=["spec", "merge"])
        write(os.path.join(self.run_dir, "intent", "checks-round-1.md"), "### IC-1: ok\n")
        write(os.path.join(b1, "intent-gaps.md"), "# Gaps\n")
        write(os.path.join(b1, "spec-critique.md"), "# Critique\n")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["gate"], dec["next_stage"]), ("open_gate", "spec", "gated"))

        # Once gate spec is approved in history, spec proceeds to run_spec, then advances to verify when complete.
        self.write_status(
            stage="spec", round=1, gates=["spec", "merge"],
            history=[{"ts": "2026-01-01T00:05:00Z", "event": "gate spec go"}],
        )
        self.assertEqual(self.clock("decide")["action"], "run_spec")
        write(os.path.join(b1, "builder.md"), "# Builder\n\n## Decisions needed\n\n")
        write(os.path.join(b1, "summary.md"), "# Summary\noutcome: complete\n")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["lane"]), ("advance", "verify", None))

        # Rerouted and blocked outcomes on summary.md.
        write(os.path.join(b1, "summary.md"), "# Summary\noutcome: rerouted\n")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["lane"]), ("reroute_prepare", "prepare", "spec"))
        write(os.path.join(b1, "summary.md"), "# Summary\noutcome: blocked\n")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["valve_tripped"]), ("escalate", "escalated", True))

        # Fix lane in round 2 only requires summary.md and builder-fix-1.md (or builder.md).
        self.write_status(stage="verify", round=2, lane="fix")
        b2 = os.path.join(self.run_dir, "build", "round-2")
        write(os.path.join(b2, "builder-fix-1.md"), "# Fix 1\n\n## Decisions needed\n- none\n")
        write(os.path.join(b2, "summary.md"), "# Summary\noutcome: complete\n")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"]), ("run_verify", "verify"))

    def test_all_valve_triggers_and_baseline_rebasing(self):
        self.configure({"budget": {
            "max_rounds": 3, "max_inner_passes": 2, "max_agent_spawns": 10,
            "max_wall_minutes": 60, "max_cost_usd": 5.0,
        }})

        # 1. Builder Decisions needed trips valve immediately.
        self.write_status(stage="spec", round=1)
        self.write_complete_build(1, decisions="- C2: exit code 1 vs 2 on empty string\n")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["valve_tripped"]), ("escalate", "escalated", True))
        self.assertIn("decisions needed", dec["reason"])

        # Reset builder decisions to none.
        self.write_complete_build(1, decisions="- none\n")

        # 2. max_rounds on non-CLEAN verdict, while CLEAN on round max_rounds still advances!
        self.write_status(stage="verify", round=3)
        self.write_verdict(3, "CLEAN")
        self.assertEqual(self.clock("decide")["next_stage"], "pr")
        self.write_verdict(3, "FINDINGS")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["valve_tripped"]), ("escalate", True))
        self.assertTrue(any("max_rounds" in b for b in dec["blockers"]))

        # 3. A fingerprint open in three rounds; after two the spec decides about its claim first.
        self.write_verdict(1, "FINDINGS")
        for n in (2, 3):
            self.write_status(stage="verify", round=n)
            self.write_verdict(n, "FINDINGS")
            write(os.path.join(self.v, "ledger.json"), json.dumps({
                "c2-word-accepted": {"claim": "C2", "rounds": list(range(1, n + 1)), "status": "open", "ticket": None},
            }))
            dec = self.clock("decide")
            self.assertEqual((dec["action"], any("c2-word-accepted" in b for b in dec["blockers"])),
                             ("escalate", True) if n == 3 else ("next_round", False))
        os.remove(os.path.join(self.v, "ledger.json"))
        os.remove(os.path.join(self.v, "round-3.md"))
        self.write_status(stage="verify", round=2)

        # 4. Two consecutive BLOCKED rounds.
        self.write_verdict(1, "BLOCKED")
        self.write_verdict(2, "BLOCKED")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["valve_tripped"]), ("escalate", True))
        self.assertTrue(any("BLOCKED" in b for b in dec["blockers"]))

        # 5. Two consecutive INVALID rounds (single INVALID routes to verify, second escalates).
        self.write_verdict(1, "FINDINGS")
        self.write_verdict(2, "INVALID")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["lane"]), ("next_round", "verify", "verify"))
        self.write_verdict(1, "INVALID")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["valve_tripped"]), ("escalate", True))
        self.assertTrue(any("INVALID" in b for b in dec["blockers"]))

        # 6. Spawns, wall_minutes, inner_passes, and max_cost_usd budgets + baseline rebasing!
        self.write_verdict(1, "FINDINGS")
        self.write_verdict(2, "FINDINGS")
        self.write_verdict(3, "FINDINGS")
        self.write_verdict(4, "FINDINGS")
        b4 = os.path.join(self.run_dir, "build", "round-4")
        for k in (1, 2, 3):
            write(os.path.join(b4, "builder-fix-%d.md" % k), "# Fix\n")
        write(os.path.join(b4, "summary.md"), "# Summary\noutcome: complete\n")
        self.write_status(
            stage="verify", round=4, lane="fix",
            costs={"spawns": 15, "wall_minutes": 90, "cost_usd": 7.5},
        )
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["valve_tripped"]), ("escalate", True))
        joined = " | ".join(dec["blockers"])
        self.assertIn("max_rounds", joined)
        self.assertIn("spawns 15 > 10", joined)
        self.assertIn("wall_minutes 90 > 60", joined)
        self.assertIn("inner_passes 3 > 2", joined)
        self.assertIn("cost_usd 7.50 > 5.00", joined)

        # With baseline_* fields set after an escalation resume (and inner passes within cap), decide stays untripped!
        os.remove(os.path.join(b4, "builder-fix-3.md"))
        self.write_status(
            stage="verify", round=4, lane="fix",
            costs={
                "spawns": 15, "baseline_spawns": 10,
                "wall_minutes": 90, "baseline_wall_minutes": 50,
                "cost_usd": 7.5, "baseline_cost_usd": 4.0,
                "baseline_rounds": 3,
            },
        )
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["lane"], dec["valve_tripped"]),
                         ("next_round", "spec", "fix", False))

    def test_verify_routing_across_lanes(self):
        # Pending report -> run_verify
        self.write_status(stage="verify", round=1)
        self.write_verdict(1, "CLEAN", finished="pending")
        self.assertEqual(self.clock("decide")["action"], "run_verify")

        # CLEAN -> pr
        self.write_verdict(1, "CLEAN")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["lane"]), ("advance", "pr", None))

        # FINDINGS + fix -> spec
        self.write_status(stage="verify", round=1, lane="fix")
        self.write_verdict(1, "FINDINGS")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["lane"]), ("next_round", "spec", "fix"))

        # INVALID + verify -> verify
        self.write_status(stage="verify", round=1, lane="verify")
        self.write_verdict(1, "INVALID")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["lane"]), ("next_round", "verify", "verify"))

        # FINDINGS + spec -> prepare
        self.write_status(stage="verify", round=1, lane="spec")
        self.write_verdict(1, "FINDINGS")
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["lane"]), ("next_round", "prepare", "spec"))

    def test_nurse_draft_promotion_and_post_ready_green_and_approvals(self):
        # Draft PR that is green + sanity MATCH + 0 open review items -> promote_draft
        self.write_status(
            stage="nurse",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": True, "ready_at": None, "merged_sha": None},
            nurse={"done": True, "passes": 1, "last_head": "abc12345", "retries": {}, "blocked": None},
            sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            review={"last_seen": None, "open_items": 0},
        )
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"]), ("promote_draft", "nurse"))

        # Ready PR with a green build-nurse pass BEFORE pr.ready_at is rejected!
        write(
            os.path.join(self.run_dir, "nurse", "log.md"),
            "2026-01-01T01:00:00Z pass=1 head=abc1234 green\n",
        )
        self.write_status(
            stage="nurse",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            nurse={"done": True, "passes": 1, "last_head": "abc12345", "retries": {}, "blocked": None},
            sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            review={"last_seen": None, "open_items": 0},
            gates=["merge"],
        )
        dec = self.clock("decide", "--approvals", "1", "--required-approvals", "1")
        self.assertEqual(dec["action"], "wait_nurse")
        self.assertIn("no green build-nurse pass for current head after pr.ready_at", dec["blockers"])

        # Add a green pass strictly AFTER pr.ready_at, first with missing approvals, then with approvals met.
        write(
            os.path.join(self.run_dir, "nurse", "log.md"),
            "2026-01-01T01:00:00Z pass=1 head=abc1234 green\n"
            "2026-01-01T01:10:00Z pass=2 head=abc1234 GREEN\n",
        )
        dec = self.clock("decide", "--approvals", "0", "--required-approvals", "1")
        self.assertEqual((dec["action"], dec["blockers"]), ("wait_nurse", ["approvals 0/1"]))

        dec = self.clock("decide", "--approvals", "1", "--required-approvals", "1")
        self.assertEqual((dec["action"], dec["gate"], dec["next_stage"]), ("open_gate", "merge", "gated"))

        # With merge gate already approved (or gates=[]), returns action: merge.
        self.write_status(
            stage="nurse",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            nurse={"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
            sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            review={"last_seen": None, "open_items": 0, "approvals": 2, "required_approvals": 1},
            gates=["merge"],
            history=[{"ts": "2026-01-01T01:12:00Z", "event": "gate merge go"}],
        )
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"]), ("merge", "merge"))

    def test_real_git_rebase_and_stacked_predecessor_merge(self):
        origin = os.path.join(self.tmp, "origin.git")
        os.makedirs(origin)
        git(origin, "init", "--bare", "-q")

        fake_home = os.path.join(self.tmp, "fakehome")
        repo = os.path.join(fake_home, "work", "repo")
        os.makedirs(repo)
        git(repo, "init", "-q")
        git(repo, "checkout", "-q", "-b", "main")
        git(repo, "remote", "add", "origin", origin)
        write(os.path.join(repo, "a.txt"), "base\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base")
        git(repo, "push", "-q", "-u", "origin", "main")

        # Create slice 1 branch and slice 2 stacked on slice 1.
        git(repo, "checkout", "-q", "-b", "feat-s1")
        write(os.path.join(repo, "s1.txt"), "slice 1\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "s1")
        git(repo, "push", "-q", "-u", "origin", "feat-s1")

        git(repo, "checkout", "-q", "-b", "feat-s2")
        write(os.path.join(repo, "s2.txt"), "slice 2\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "s2")

        # Literal $HOME path expansion on status.repo.path; up-to-date stack needs no rebase.
        write(os.path.join(self.run_dir, "slices.json"), json.dumps({"slices": [
            {"id": "S1", "branch": "feat-s1", "base_branch": "main", "state": "open"},
            {"id": "S2", "branch": "feat-s2", "base_branch": "feat-s1", "state": "open"},
        ]}))
        self.write_status(
            stage="verify",
            repo={"path": "$HOME/work/repo", "remote": "owner/repo", "base": "feat-s1", "base_sha": None},
            branch={"name": "feat-s2", "pushed_sha": None},
        )
        dec = self.clock("decide", env={"HOME": fake_home})
        self.assertEqual(dec["action"], "run_verify")

        # Predecessor feat-s1 advances on origin -> child feat-s2 must rebase onto origin/feat-s1.
        git(repo, "checkout", "-q", "feat-s1")
        write(os.path.join(repo, "s1.txt"), "slice 1 updated\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "s1 fix")
        git(repo, "push", "-q", "origin", "feat-s1")
        git(repo, "checkout", "-q", "feat-s2")

        dec = self.clock("decide", env={"HOME": fake_home})
        self.assertEqual((dec["action"], dec["rebase_target"]), ("rebase", "origin/feat-s1"))

        # Rebase feat-s2 onto origin/feat-s1 -> clean again.
        git(repo, "rebase", "-q", "origin/feat-s1")
        self.assertEqual(self.clock("decide", env={"HOME": fake_home})["action"], "run_verify")

        # Now S1 squash-merges into main on origin, and train.json / slices.json marks S1 merged!
        git(repo, "checkout", "-q", "main")
        write(os.path.join(repo, "s1.txt"), "slice 1 squashed\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "squash merge s1")
        git(repo, "push", "-q", "origin", "main")
        git(repo, "checkout", "-q", "feat-s2")

        os.remove(os.path.join(self.run_dir, "slices.json"))
        epic_dir = os.path.join(self.tmp, "home", "EPIC-1")
        write(os.path.join(epic_dir, "train.json"), json.dumps({
            "parent": "EPIC-1",
            "children": [
                {"key": "TOY-0", "base_branch": "main", "state": "merged"},
                {"key": "TOY-1", "base_branch": "feat-s1", "state": "running"},
            ],
        }))
        self.write_status(
            stage="nurse", epic="EPIC-1",
            repo={"path": "$HOME/work/repo", "remote": "owner/repo", "base": "feat-s1", "base_sha": None},
            branch={"name": "feat-s2", "pushed_sha": None},
            pr={"number": 10, "url": "https://example.test/pull/10", "draft": True, "ready_at": None, "merged_sha": None},
        )
        dec = self.clock("decide", env={"HOME": fake_home})
        self.assertEqual((dec["action"], dec["rebase_target"], dec["next_stage"]),
                         ("rebase", "origin/main", "nurse"))

    def test_soak_settlement_transition_dedup_resync_and_burst(self):
        # Soak waiting then elapsed, plus anomaly detection.
        self.write_status(
            stage="sentinel",
            pr={"number": 7, "url": "https://example.test/pull/7", "draft": False,
                "ready_at": "2026-01-01T00:00:00Z", "merged_sha": "deadbeef"},
            sentinel={"live_at": "2026-01-01T02:00:00Z", "window_end": None, "passes": 1},
        )
        write(os.path.join(self.v, "soak.json"), json.dumps({
            "wait_minutes": 30, "started_at": "2026-01-01T02:00:00Z", "settled": False, "settled_at": None,
        }))
        dec = self.clock("decide", "--now", "2026-01-01T02:12:00Z")
        self.assertEqual((dec["action"], dec["soak"]),
                         ("wait_soak", {"settled": False, "remaining_minutes": 18}))

        dec = self.clock("decide", "--now", "2026-01-01T02:30:00Z")
        self.assertEqual((dec["action"], dec["next_stage"], dec["soak"]["settled"]), ("advance", "learn", True))

        # Dry-run burst from sentinel -> learn -> run_learn leaves status.json and soak.json untouched.
        burst_dry = self.clock("burst", "--now", "2026-01-01T02:35:00Z")
        self.assertEqual([s["kind"] for s in burst_dry["steps"]], ["transition", "execute"])
        self.assertEqual([s["action"] for s in burst_dry["steps"]], ["advance", "run_learn"])
        self.assertEqual((burst_dry["final_stage"], burst_dry["stopped_on"], burst_dry["applied"]),
                         ("learn", "run_learn", False))
        self.assertEqual(json.loads(read(os.path.join(self.run_dir, "status.json")))["stage"], "sentinel")
        self.assertFalse(json.loads(read(os.path.join(self.v, "soak.json")))["settled"])

        # Anomaly overrides soak settlement.
        write(os.path.join(self.run_dir, "sentinel", "anomaly-1.md"), "# Anomaly 1\n")
        self.assertEqual(self.clock("decide", "--now", "2026-01-01T02:35:00Z")["action"], "incident")
        os.remove(os.path.join(self.run_dir, "sentinel", "anomaly-1.md"))

        # Burst --apply advances sentinel -> learn and stamps soak.json settled: true!
        burst_applied = self.clock("burst", "--apply", "--now", "2026-01-01T02:35:00Z")
        self.assertEqual((burst_applied["final_stage"], burst_applied["stopped_on"], burst_applied["applied"]),
                         ("learn", "run_learn", True))
        soak_after = json.loads(read(os.path.join(self.v, "soak.json")))
        self.assertEqual((soak_after["settled"], soak_after["settled_at"]), (True, "2026-01-01T02:35:00Z"))

        # Transition: real UTC timestamp and consecutive history deduplication.
        t1 = self.clock("transition", "--to", "done", "--event", "learn done")
        self.assertRegex(t1["ts"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        hist_len = len(json.loads(read(os.path.join(self.run_dir, "status.json")))["history"])
        self.clock("transition", "--to", "done", "--event", "learn done")
        self.assertEqual(len(json.loads(read(os.path.join(self.run_dir, "status.json")))["history"]), hist_len,
                         "duplicate consecutive history event is skipped")
        self.assertIn("done learn done", read(os.path.join(self.run_dir, "run.log")))

        # Burst chaining verify CLEAN -> pr -> create_pr.
        self.write_status(stage="verify", round=1, gates=["merge"])
        self.write_verdict(1, "CLEAN")
        b_pr = self.clock("burst", "--apply", "--now", "2026-01-01T03:00:00Z")
        self.assertEqual([s["action"] for s in b_pr["steps"]], ["advance", "create_pr"])
        self.assertEqual((b_pr["final_stage"], b_pr["stopped_on"]), ("pr", "create_pr"))

        # Resync adopts an externally opened PR from gated(pr) / escalated without losing history!
        self.write_status(
            stage="gated", pending_gate="pr",
            branch={"name": "feat-toy-1", "pushed_sha": None},
            history=[
                {"ts": "2026-01-01T00:00:00Z", "event": "created"},
                {"ts": "2026-01-01T03:01:00Z", "event": "gated pending_gate=pr from pr"},
            ],
        )
        pr_json = os.path.join(self.tmp, "pr.json")
        write(pr_json, json.dumps({
            "number": 99,
            "url": "https://example.test/pull/99",
            "headRefOid": "cafebabe1234",
            "baseRefName": "main",
            "isDraft": False,
            "state": "OPEN",
        }))
        rs = self.clock("resync", "--pr-json", pr_json, "--now", "2026-01-01T03:05:00Z")
        self.assertEqual((rs["stage"], rs["pending_gate"], rs["pushed_sha"]), ("nurse", None, "cafebabe1234"))
        st = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual(st["pr"]["ready_at"], "2026-01-01T03:05:00Z")
        self.assertEqual(st["nurse"]["last_head"], "cafebabe1234")
        self.assertEqual(len(st["history"]), 3, "prior history preserved plus resync event")
        self.assertTrue(os.path.exists(os.path.join(self.run_dir, "pr.md")))

    def test_parked_stages_modes_train_and_invalid_burst(self):
        # Stopped waits until a reopen/go instruction arrives.
        self.write_status(stage="stopped", history=[{"ts": "2026-01-01T00:00:00Z", "event": "stopped by user"}])
        self.assertEqual(self.clock("decide")["action"], "none")
        self.write_status(
            stage="stopped",
            instructions=["go"],
            history=[{"ts": "2026-01-01T00:00:00Z", "event": "stopped by user"}],
        )
        self.assertEqual((self.clock("decide")["action"], self.clock("decide")["next_stage"]), ("resume", "prepare"))

        # Escalated waits until a new unapplied instruction arrives.
        self.write_status(
            stage="escalated",
            instructions=["old answer"],
            history=[{"ts": "2026-01-01T00:00:00Z", "event": "applied: old answer"}],
        )
        self.assertEqual(self.clock("decide")["action"], "wait_human")
        self.write_status(
            stage="escalated",
            instructions=["old answer", "use option B"],
            history=[{"ts": "2026-01-01T00:00:00Z", "event": "applied: old answer"}],
        )
        dec = self.clock("decide")
        self.assertEqual((dec["action"], dec["next_stage"], dec["lane"]),
                         ("resume_from_escalation", "prepare", "spec"))

        # Non-code mode (research) before and after research.md exists.
        self.write_status(mode="research", stage="prepare")
        self.assertEqual((self.clock("decide")["action"], self.clock("decide")["next_stage"]),
                         ("run_mode", "prepare"))
        write(os.path.join(self.run_dir, "research.md"), "# Research\n")
        self.assertEqual((self.clock("decide")["action"], self.clock("decide")["next_stage"]),
                         ("run_mode", "done"))

        # Train dispatch, escalation, and completion in prepare.
        self.write_status(mode="code", stage="prepare")
        tpath = os.path.join(self.run_dir, "train.json")
        write(tpath, json.dumps({"parent": "TOY-1", "children": [{"key": "TOY-2", "state": "pending"}]}))
        self.assertEqual(self.clock("decide")["action"], "dispatch_train")
        write(tpath, json.dumps({"parent": "TOY-1", "children": [{"key": "TOY-2", "state": "escalated"}]}))
        self.assertEqual(self.clock("decide")["action"], "escalate")
        write(tpath, json.dumps({"parent": "TOY-1", "children": [{"key": "TOY-2", "state": "done"}]}))
        self.assertEqual((self.clock("decide")["action"], self.clock("decide")["next_stage"]), ("advance", "done"))
        os.remove(tpath)

        # Burst on INVALID round copies spec.md to history/spec-round-2.md and stops at run_verify.
        self.write_status(stage="verify", round=1)
        self.write_verdict(1, "INVALID")
        b = self.clock("burst", "--apply", "--now", "2026-01-01T04:00:00Z")
        self.assertEqual([s["action"] for s in b["steps"]], ["next_round", "run_verify"])
        self.assertEqual((b["final_stage"], b["round"], b["stopped_on"]), ("verify", 2, "run_verify"))
        self.assertTrue(os.path.exists(os.path.join(self.run_dir, "history", "spec-round-2.md")))

    def test_event_driven_burst_progression_next_commands_and_config_burst_toggle(self):
        # 1. intake -> prepare -> run_prepare when context.md is not yet built.
        self.configure({})
        self.write_status(stage="intake", round=1, gates=["merge"])
        b0 = self.clock("burst", "--apply", "--now", "2026-01-01T00:01:00Z")
        self.assertEqual([s["action"] for s in b0["steps"]], ["advance", "run_prepare"])
        self.assertEqual(
            (b0["final_stage"], b0["stopped_on"], b0["handler"], b0["next_command"], b0["waiting"], b0["burst_enabled"]),
            ("prepare", "run_prepare", "prepare", "prepare TOY-1", False, True),
        )
        self.assertEqual(b0["steps"][-1]["next_command"], "prepare TOY-1")

        # 2. Multi-step burst across intake -> prepare -> spec -> verify -> pr -> create_pr!
        write(os.path.join(self.run_dir, "context.md"), "# Context\n")
        self.write_complete_build(1)
        self.write_verdict(1, "CLEAN")
        self.write_status(stage="intake", round=1, gates=["merge"])
        b_chain = self.clock("burst", "--apply", "--now", "2026-01-01T01:05:00Z")
        self.assertEqual(
            [(s["kind"], s["stage"], s["action"], s["next_stage"]) for s in b_chain["steps"]],
            [
                ("transition", "intake", "advance", "prepare"),
                ("transition", "prepare", "advance", "spec"),
                ("transition", "spec", "advance", "verify"),
                ("transition", "verify", "advance", "pr"),
                ("execute", "pr", "create_pr", "nurse"),
            ],
        )
        self.assertEqual(
            (b_chain["final_stage"], b_chain["stopped_on"], b_chain["handler"], b_chain["next_command"], b_chain["waiting"]),
            ("pr", "create_pr", "pr", "pr TOY-1", False),
        )

        # 3. verify FINDINGS on fix lane -> round 2 spec -> run_spec (spec-task TOY-1).
        self.write_status(stage="verify", round=1, lane="fix", gates=["merge"])
        self.write_verdict(1, "FINDINGS")
        b_fix = self.clock("burst", "--apply", "--now", "2026-01-01T01:10:00Z")
        self.assertEqual([s["action"] for s in b_fix["steps"]], ["next_round", "run_spec"])
        self.assertEqual(
            (b_fix["final_stage"], b_fix["round"], b_fix["handler"], b_fix["next_command"]),
            ("spec", 2, "spec-task", "spec-task TOY-1"),
        )

        # 4. nurse waiting vs draft promotion ready.
        self.write_status(
            stage="nurse",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": True, "ready_at": None, "merged_sha": None},
            nurse={"done": False, "passes": 0, "last_head": "abc12345", "retries": {}, "blocked": None},
        )
        b_wait = self.clock("burst", "--apply", "--now", "2026-01-01T01:15:00Z")
        self.assertEqual(
            (b_wait["stopped_on"], b_wait["waiting"], b_wait["handler"], b_wait["next_command"]),
            ("wait_nurse", True, None, None),
        )

        self.write_status(
            stage="nurse",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": True, "ready_at": None, "merged_sha": None},
            nurse={"done": True, "passes": 1, "last_head": "abc12345", "retries": {}, "blocked": None},
            sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:16:00Z"},
            review={"last_seen": None, "open_items": 0},
        )
        b_prom = self.clock("burst", "--apply", "--now", "2026-01-01T01:17:00Z")
        self.assertEqual(
            (b_prom["stopped_on"], b_prom["handler"], b_prom["next_command"], b_prom["waiting"]),
            ("promote_draft", "promote_draft", "promote_draft TOY-1", False),
        )

        # 5. Merged PR + elapsed soak bursts nurse -> sentinel -> learn -> run_learn, then learn -> done -> none.
        write(os.path.join(self.v, "soak.json"), json.dumps({
            "wait_minutes": 15, "started_at": "2026-01-01T02:00:00Z", "settled": False, "settled_at": None,
        }))
        self.write_status(
            stage="nurse",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:20:00Z", "merged_sha": "deadbeef"},
            sentinel={"live_at": "2026-01-01T02:00:00Z", "window_end": None, "passes": 1},
        )
        b_soak = self.clock("burst", "--apply", "--now", "2026-01-01T02:20:00Z")
        self.assertEqual([s["action"] for s in b_soak["steps"]], ["advance", "advance", "run_learn"])
        self.assertEqual(
            (b_soak["final_stage"], b_soak["stopped_on"], b_soak["handler"], b_soak["next_command"], b_soak["waiting"]),
            ("learn", "run_learn", "learner", "learner TOY-1", False),
        )
        self.assertTrue(json.loads(read(os.path.join(self.v, "soak.json")))["settled"])

        self.clock("transition", "--to", "done", "--event", "learn done", "--now", "2026-01-01T02:22:00Z")
        b_done = self.clock("burst", "--apply", "--now", "2026-01-01T02:23:00Z")
        self.assertEqual((b_done["final_stage"], b_done["stopped_on"], b_done["waiting"]), ("done", "none", True))

        # 6. config.burst = false stops after a single decide step unless --force-burst is given.
        self.configure({"burst": False})
        self.write_verdict(1, "CLEAN")
        self.write_status(stage="intake", round=1, gates=["merge"])
        b_off = self.clock("burst", "--apply", "--now", "2026-01-01T03:00:00Z")
        self.assertFalse(b_off["burst_enabled"])
        self.assertEqual(len(b_off["steps"]), 1)
        self.assertEqual(
            (b_off["steps"][0]["action"], b_off["final_stage"], b_off["stopped_on"]),
            ("advance", "prepare", "burst_disabled"),
        )

        b_forced = self.clock("burst", "--apply", "--force-burst", "--now", "2026-01-01T03:01:00Z")
        self.assertFalse(b_forced["burst_enabled"], "still reports config.burst=false truthfully")
        self.assertEqual(
            (b_forced["final_stage"], b_forced["stopped_on"], b_forced["handler"], b_forced["next_command"]),
            ("pr", "create_pr", "pr", "pr TOY-1"),
        )


class ThinnessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-thinness-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def score(self, *args):
        code, out, err = run_script("thinness.py", *args)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def test_thin_brief_fails_and_strips_derived_lines_and_assumptions(self):
        brief = os.path.join(self.tmp, "intake.md")
        write(
            brief,
            "# Brief\n"
            "make uploads faster\n\n"
            "## Acceptance criteria\n"
            "- AC-1: A 50 MB file uploads in under 5 s on web/uploader.ts (inferred)\n"
            "- AC-2: Uploads over 2 GB return HTTP 413 (drafted)\n"
            "- AC-3: Zero-byte uploads exit 2 (assumed)\n\n"
            "## Assumptions\n"
            "A user can upload 50 MB in under 5 s through web/uploader.ts with 0 errors and "
            "this paragraph has more than forty words so that machine assumptions would pass "
            "every single check if the scorer failed to strip them before evaluating the human text.\n",
        )
        res = self.score("--original", brief)
        self.assertFalse(res["ready"])
        self.assertEqual(res["ac_count"], 0)
        self.assertEqual(res["word_count"], 3)
        self.assertEqual(res["blocking_failed"], ["T1", "T2"])
        self.assertEqual(res["advisory_failed"], ["T3", "T4", "T6"])

        # Unverifiable fluff criteria are rejected by T2 too.
        fluff = os.path.join(self.tmp, "fluff.md")
        write(
            fluff,
            "# Refactor upload code\n\n"
            "## Acceptance criteria\n"
            "- code is clean\n"
            "- is refactored\n"
            "- handles errors well\n"
            "- is tested\n",
        )
        r_fluff = self.score("--original", fluff)
        self.assertFalse(r_fluff["ready"])
        self.assertEqual(r_fluff["ac_count"], 0)
        self.assertIn("T2", r_fluff["blocking_failed"])
        self.assertIn("T4", r_fluff["advisory_failed"])

    def test_concrete_bug_report_passes_blocking_checks(self):
        bug = os.path.join(self.tmp, "bug.md")
        write(
            bug,
            "# Reject non-integer input in src/calc.py\n\n"
            "Running `python3 src/calc.py abc` crashes with an unhandled ValueError traceback "
            "instead of printing a usage error for CLI callers.\n\n"
            "Steps to reproduce: run `python3 src/calc.py abc` from a clean checkout.\n"
            "Observed: exits 1 with a Python traceback.\n"
            "Expected: prints an error line to stderr and exits 2.\n",
        )
        res = self.score("--original", bug)
        self.assertTrue(res["ready"])
        self.assertEqual(res["blocking_failed"], [])
        self.assertEqual(res["advisory_failed"], [])
        self.assertGreaterEqual(res["ac_count"], 1)

    def test_decision_markers_and_transcript_rescoring(self):
        brief = os.path.join(self.tmp, "choice.md")
        write(
            brief,
            "# Limit upload payload size\n"
            "Should we reject oversized payloads at the gateway or in the worker? Max limit is TBD.\n",
        )
        r0 = self.score("--original", brief)
        self.assertFalse(r0["ready"])
        self.assertIn("T5", r0["blocking_failed"])

        # Transcript Q<n>: lines have question marks and "or", which must NOT fail T5!
        # With only 2 ACs + an "Enough" stop line, ready is still False (needs >= 3 ACs with --transcript).
        tx = os.path.join(self.tmp, "transcript.md")
        write(
            tx,
            "Q1: Should we enforce the limit at the gateway or in the worker, and what limit?\n"
            "A1: Reject at upload-gateway; uploads over 100 MB are refused with HTTP 413. (guess accepted)\n\n"
            "Q2: What should happen on a 0-byte file?\n"
            "A2: A 0-byte upload returns HTTP 400 and writes nothing to storage.\n\n"
            "Q3: Anything else?\n"
            "A3: Enough, write it up with your best guesses\n",
        )
        r1 = self.score("--original", brief, "--transcript", tx)
        self.assertTrue(r1["checks"]["T5"]["passed"], r1["checks"]["T5"]["evidence"])
        self.assertEqual(r1["ac_count"], 2)
        self.assertFalse(r1["ready"], "with --transcript, ready requires at least 3 valid ACs")

        # Add a third observable AC answer and write --out atomically.
        write(
            tx,
            read(tx) + "\nQ4: How fast must valid uploads complete?\n"
            "A4: A 50 MB upload returns HTTP 201 in under 3 s.\n",
        )
        out_path = os.path.join(self.tmp, "scored.json")
        r2 = self.score("--original", brief, "--transcript", tx, "--out", out_path)
        self.assertTrue(r2["ready"])
        self.assertEqual(r2["blocking_failed"], [])
        self.assertGreaterEqual(r2["ac_count"], 3)
        self.assertEqual(json.loads(read(out_path))["ready"], True)

    def test_repo_names_t6_container_t7_and_oversized_t8(self):
        # --repo-names satisfies T6 when the brief names that repo/component.
        b = os.path.join(self.tmp, "surface.md")
        write(b, "# Cap batch size in billing-ledger\nBatch imports above 500 rows return HTTP 400.\n")
        self.assertFalse(self.score("--original", b)["checks"]["T6"]["passed"])
        self.assertTrue(self.score("--original", b, "--repo-names", "org/billing-ledger,auth")["checks"]["T6"]["passed"])

        # --level 1 thin container with 0 children fails T7; passes once children exist.
        c = os.path.join(self.tmp, "epic.md")
        write(c, "# Billing overhaul\nShip new billing.\n")
        r_thin_epic = self.score("--original", c, "--level", "1", "--children-count", "0")
        self.assertIn("T7", r_thin_epic["blocking_failed"])
        r_has_kids = self.score("--original", c, "--level", "1", "--children-count", "3")
        self.assertNotIn("T7", r_has_kids["blocking_failed"])

        # T8 fails on multi-surface, schema migration + backfill, and > 9 ACs.
        big = os.path.join(self.tmp, "big.md")
        acs = "\n".join("- AC-%d: Endpoint /api/v%d returns HTTP 200 in under 50ms." % (i, i) for i in range(1, 12))
        write(
            big,
            "# Add tiered quotas across frontend, backend API and CLI\n"
            "Run a postgres schema migration and backfill existing rows behind a feature flag with a 7-day bake, "
            "updating the React modal, REST API handler, and CLI subcommand.\n\n"
            "## Acceptance criteria\n" + acs + "\n",
        )
        r_big = self.score("--original", big)
        self.assertIn("T8", r_big["advisory_failed"])
        self.assertIn("acceptance criteria", r_big["checks"]["T8"]["evidence"])
        self.assertIn("migration", r_big["checks"]["T8"]["evidence"])
        self.assertIn("3+ surfaces", r_big["checks"]["T8"]["evidence"])

    def test_research_mode_and_inline_transcript_format(self):
        rfile = os.path.join(self.tmp, "research.md")
        write(
            rfile,
            "# Compare queue backends for webhook-worker\n"
            "Which queue backend keeps p99 delivery latency under 200ms? "
            "Publish a table of throughput and cost tradeoffs in a comment on the ticket.\n",
        )
        res = self.score("--original", rfile, "--mode", "research")
        self.assertTrue(res["ready"])
        self.assertEqual(res["blocking_failed"], [])

        # Single-line Q<n>: ... / A<n>: ... transcript format.
        thin = os.path.join(self.tmp, "thin.md")
        write(thin, "make uploads faster\n")
        tx = os.path.join(self.tmp, "inline-tx.md")
        write(
            tx,
            "Q1: Target latency? / A1: Browser uploads of 50 MB finish in under 5 s.\n"
            "Q2: Max size? / A2: Files over 2 GB are refused with HTTP 413.\n"
            "Q3: Empty files? / A3: Zero-byte uploads return HTTP 400.\n",
        )
        r_tx = self.score("--original", thin, "--transcript", tx)
        self.assertTrue(r_tx["ready"])
        self.assertEqual(r_tx["ac_count"], 3)


class RigorTest(Base):
    def write_ticket_status(self, size="M", **extra):
        doc = {
            "key": "TOY-1",
            "stage": "verify",
            "round": 1,
            "ticket": {"url": "https://example.test/TOY-1", "summary": "Toy", "size": size},
            "overrides": {},
        }
        doc.update(extra)
        write(os.path.join(self.run_dir, "status.json"), json.dumps(doc))

    def test_auto_is_lean_only_for_a_small_ticket_without_a_high_claim(self):
        self.configure({})
        spec_path = os.path.join(self.run_dir, "spec.md")
        self.write_ticket_status(size="S")
        self.assertEqual(self.json("plan", 1)["rigor"], "standard", "C2 is high")
        write(spec_path, SPEC.replace("- stakes: high (guards the rest)", "- stakes: medium (a wrong sum)"))
        plan = self.json("plan", 1)
        self.assertEqual((plan["rigor"], plan["personas"]), ("lean", {"fuzzer": ["C1", "C2", "C3", "C5", "C6"]}))
        self.assertEqual(plan["attempts"], {c: [1, 2] for c in ("C1", "C2", "C3", "C5", "C6")})

        # Single-attempt fuzzer report satisfies selfcheck, merge and lint under lean rigor.
        write(os.path.join(self.v, "round-1-fuzzer.md"), persona_report(
            "fuzzer", "".join(passed(c, "fuzzer", 1) for c in ("C1", "C2", "C3", "C5", "C6"))))
        self.assertEqual(self.report("selfcheck", 1, "--persona", "fuzzer"), (0, "", ""))
        self.assertEqual(self.json("merge", 1, "--personas", "fuzzer")["verdict"], "CLEAN")
        self.assertEqual(self.report("lint", 1), (0, "", ""))

        self.write_ticket_status(size="L")
        self.assertEqual(self.json("plan", 1)["rigor"], "standard")
        self.write_ticket_status(size="M")
        self.assertEqual(self.json("plan", 1)["rigor"], "standard", "five claims")
        ux_spec = (
            "# Spec: TOY-1\nround: 1\n\n## Scope\nUI only.\n\n## How to run\n- setup: none\n- test: true\n\n"
            "## Entry points\n- app.tsx\n\n## Claims\n### C1: readable layout\n- type: ux\n- verify: inspect\n"
            "- expect: clean\n- bounds: 80 cols\n- check: none\n- source: AC-1\n- stakes: medium (hard to read)\n"
        )
        write(spec_path, ux_spec)
        plan = self.json("plan", 1)
        self.assertEqual((plan["rigor"], plan["personas"]), ("lean", {"stranger": ["C1"]}))
        write(os.path.join(self.run_dir, "waves.json"), json.dumps({"packages": [{"id": "P1"}]}))
        self.assertEqual(self.json("plan", 1)["rigor"], "standard")

    def test_strict_is_a_persons_choice_and_sends_everyone_to_the_high_claims(self):
        self.configure({"strict_security": True})
        self.write_ticket_status(size="XL")
        self.assertEqual(self.json("plan", 1)["rigor"], "standard", "nothing but a person makes a run strict")
        self.configure({"rigor": "strict"})
        plan = self.json("plan", 1)
        self.assertEqual(plan["personas"], {"fuzzer": ["C1", "C2", "C5", "C6"], "attacker": ["C2"], "stranger": ["C2", "C3"]})
        self.assertEqual((plan["attempts"]["C1"], plan["attempts"]["C2"]), ([3, 6], [3, 6]))

    def test_explicit_rigor_precedence_and_step_toggles_including_clock_sentinel(self):
        # Precedence: config.rigor < status.rigor < status.overrides.rigor < --rigor CLI flag.
        self.configure({
            "rigor": "lean",
            "mutation": False,
            "steps": {"ux": False, "sentinel": False, "split_pr": True, "request_reviewers": True},
        })
        self.write_ticket_status(size="M")
        p1 = self.json("plan", 1)
        self.assertEqual(p1["rigor"], "lean")
        self.assertEqual(dict(p1["steps"]), {
            "mutation": False, "ux": False, "sentinel": False, "split_pr": True, "request_reviewers": True,
        })

        self.write_ticket_status(size="M", rigor="standard")
        self.assertEqual(self.json("plan", 1)["rigor"], "standard")

        self.write_ticket_status(size="M", rigor="standard", overrides={"rigor": "strict"})
        p3 = self.json("plan", 1)
        self.assertEqual(p3["rigor"], "strict")
        self.assertFalse(p3["steps"]["mutation"], "config.mutation=False disables mutation in strict too")

        p4 = self.json("plan", 1, "--rigor", "lean")
        self.assertEqual(p4["rigor"], "lean")

        # clock.py respects steps.sentinel=False when advancing out of merge (and resyncing a merged PR).
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "merge", "round": 1, "gates": [],
            "pr": {"number": 5, "url": "https://example.test/pull/5", "draft": False,
                   "ready_at": "2026-01-01T00:00:00Z", "merged_sha": "deadbeef"},
            "history": [],
        }))
        _, dec_out, _ = run_script("clock.py", "decide", "--run", self.run_dir)
        dec = json.loads(dec_out)
        self.assertEqual((dec["action"], dec["next_stage"]), ("advance", "learn"))


class WavesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-waves-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.fhome = os.path.join(self.tmp, "home")
        self.run_dir = os.path.join(self.fhome, "TOY-1")
        os.makedirs(self.run_dir, exist_ok=True)
        write(os.path.join(self.run_dir, "spec.md"), SPEC)

    def waves_cmd(self, *args):
        return run_script("waves.py", *args)

    def waves_json(self, *args):
        code, out, err = self.waves_cmd(*args)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def test_normalise_wires_parallel_groups_skips_skipped_and_accepts_array_and_alias(self):
        raw_path = os.path.join(self.run_dir, "waves.raw.json")
        out_path = os.path.join(self.run_dir, "waves.json")
        raw = {
            "packages": [
                {
                    "id": "P1",
                    "title": "Parser module",
                    "summary": "Parse integer args",
                    "parallel_group": 0,
                    "depends_on": [],
                    "files": ["./src/parser.py", "tests/test_parser.py"],
                    "claims": ["C1"],
                    "status": "pending",
                },
                {
                    "id": "P2",
                    "title": "Validator module",
                    "summary": "Reject non-integers",
                    "parallel_group": 0,
                    "depends_on": [],
                    "files": ["src/validator.py", "tests/test_validator.py"],
                    "claims": ["C2"],
                    "status": "pending",
                },
                {
                    "id": "P0_SKIP",
                    "title": "Skipped legacy shim",
                    "summary": "No longer needed",
                    "parallel_group": 0,
                    "depends_on": [],
                    "files": ["src/parser.py"],
                    "claims": ["C4"],
                    "status": "skipped",
                },
                {
                    "id": "P3",
                    "title": "CLI entrypoint",
                    "summary": "Wire parser and validator",
                    "parallel_group": 1,
                    "depends_on": ["P1"],
                    "files": ["src/cli.py", "tests/test_cli.py"],
                    "claims": ["C5"],
                },
                {
                    "id": "P4",
                    "title": "Output formatter",
                    "summary": "Format output cleanly",
                    "parallel_group": 2,
                    "depends_on": [],
                    "files": ["src/fmt.py", "tests/test_fmt.py"],
                    "claims": ["C6"],
                },
            ]
        }
        write(raw_path, json.dumps(raw))
        res = self.waves_json("normalise", "--in", raw_path, "--out", out_path, "--spec", os.path.join(self.run_dir, "spec.md"))
        self.assertEqual((res["ok"], res["packages"], res["groups"]), (True, 5, [0, 1, 2]))

        doc = json.loads(read(out_path))
        self.assertEqual(doc["max_files_per_package"], 15)
        by_id = {p["id"]: p for p in doc["packages"]}
        self.assertEqual(by_id["P1"]["files"], ["src/parser.py", "tests/test_parser.py"])
        self.assertEqual(by_id["P1"]["depends_on"], [])
        # P3 (group 1) mechanically depends on P1 and P2, skipping P0_SKIP!
        self.assertEqual(by_id["P3"]["depends_on"], ["P1", "P2"])
        # P4 (group 2) mechanically depends on P3 (group 1)!
        self.assertEqual(by_id["P4"]["depends_on"], ["P3"])
        self.assertIsNone(by_id["P4"]["branch"])
        self.assertIsNone(by_id["P4"]["task_handle"])
        self.assertIsNone(by_id["P4"]["pr_number"])

        # When group 1 consists solely of skipped packages, group 2 falls back to group 0!
        raw_gap = [
            {"id": "P1", "parallel_group": 0, "files": ["src/a.py", "tests/test_a.py"], "claims": ["C1"]},
            {"id": "P2", "parallel_group": 1, "files": ["src/b.py"], "status": "skipped"},
            {"id": "P3", "parallel_group": 2, "files": ["src/c.py", "tests/test_c.py"], "claims": ["C2"]},
        ]
        gap_in = os.path.join(self.tmp, "gap.json")
        gap_out = os.path.join(self.tmp, "gap.out.json")
        write(gap_in, json.dumps(raw_gap))
        self.waves_json("normalize", "--in", gap_in, "--out", gap_out, "--spec", os.path.join(self.run_dir, "spec.md"))
        gap_doc = json.loads(read(gap_out))
        gap_by_id = {p["id"]: p for p in gap_doc["packages"]}
        self.assertEqual(gap_by_id["P3"]["depends_on"], ["P1"])

    def test_normalise_rejects_cycles_overlaps_max_files_deferred_tests_and_unknown_claims(self):
        spec_path = os.path.join(self.run_dir, "spec.md")

        # 1. Dependency cycle (P1 -> P2 -> P1) rejected without writing --out.
        cyc_in = os.path.join(self.tmp, "cyc.json")
        cyc_out = os.path.join(self.tmp, "cyc.out.json")
        write(cyc_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "depends_on": ["P2"], "files": ["src/a.py", "tests/test_a.py"]},
            {"id": "P2", "parallel_group": 0, "depends_on": ["P1"], "files": ["src/b.py", "tests/test_b.py"]},
        ]))
        code, out, _ = self.waves_cmd("normalise", "--in", cyc_in, "--out", cyc_out)
        self.assertEqual(code, 1)
        self.assertIn("CYCLE: P1 -> P2 -> P1", out)
        self.assertFalse(os.path.exists(cyc_out))

        # Cross-group backward dependency + mechanical cycle also rejected.
        write(cyc_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "depends_on": ["P2"], "files": ["src/a.py", "tests/test_a.py"]},
            {"id": "P2", "parallel_group": 1, "depends_on": [], "files": ["src/b.py", "tests/test_b.py"]},
        ]))
        code, out, _ = self.waves_cmd("normalise", "--in", cyc_in, "--out", cyc_out)
        self.assertEqual(code, 1)
        self.assertIn("BACKWARD_GROUP_DEP", out)
        self.assertIn("CYCLE:", out)

        # 2. Same-group file overlap fails OVERLAP, while sequential groups (0 and 1) succeed!
        ov_in = os.path.join(self.tmp, "ov.json")
        ov_out = os.path.join(self.tmp, "ov.out.json")
        write(ov_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "files": ["src/shared.py", "tests/test_p1.py"], "claims": ["C1"]},
            {"id": "P2", "parallel_group": 0, "files": ["src/shared.py", "tests/test_p2.py"], "claims": ["C2"]},
        ]))
        code, out, _ = self.waves_cmd("normalise", "--in", ov_in, "--out", ov_out, "--spec", spec_path)
        self.assertEqual(code, 1)
        self.assertIn("OVERLAP parallel_group=0 file=src/shared.py packages=P1,P2", out)

        # Sequential parallel_group 0 -> 1 touching src/shared.py is valid!
        write(ov_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "files": ["src/shared.py", "tests/test_p1.py"], "claims": ["C1"]},
            {"id": "P2", "parallel_group": 1, "files": ["src/shared.py", "tests/test_p2.py"], "claims": ["C2"]},
        ]))
        seq_res = self.waves_json("normalise", "--in", ov_in, "--out", ov_out, "--spec", spec_path)
        self.assertTrue(seq_res["ok"])

        # 3. MAX_FILES check via --max-files and via config.json.
        mf_in = os.path.join(self.tmp, "mf.json")
        mf_out = os.path.join(self.run_dir, "mf.out.json")
        write(mf_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "files": ["src/a.py", "src/b.py", "src/c.py", "tests/test_a.py"], "claims": ["C1"]},
        ]))
        code, out, _ = self.waves_cmd("normalise", "--in", mf_in, "--out", mf_out, "--max-files", "3", "--spec", spec_path)
        self.assertEqual(code, 1)
        self.assertIn("MAX_FILES P1: 4 > 3", out)

        write(os.path.join(self.fhome, "config.json"), json.dumps({"max_files_per_package": 2}))
        code, out, _ = self.waves_cmd("normalise", "--in", mf_in, "--out", mf_out, "--spec", spec_path)
        self.assertEqual(code, 1)
        self.assertIn("MAX_FILES P1: 4 > 2", out)
        os.remove(os.path.join(self.fhome, "config.json"))

        # 4. DEFERRED_TESTS check: (a) stem match on untested earlier source wave, and (b) split claim ID.
        dt_in = os.path.join(self.tmp, "dt.json")
        dt_out = os.path.join(self.tmp, "dt.out.json")
        write(dt_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "files": ["src/parser.py"], "claims": []},
            {"id": "P2", "parallel_group": 1, "files": ["tests/test_parser.py"], "claims": []},
        ]))
        code, out, _ = self.waves_cmd("normalise", "--in", dt_in, "--out", dt_out)
        self.assertEqual(code, 1)
        self.assertIn("DEFERRED_TESTS P2", out)

        write(dt_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "files": ["src/calc.py"], "claims": ["C1"]},
            {"id": "P2", "parallel_group": 1, "files": ["spec/integration_suite.rb"], "claims": ["C1"]},
        ]))
        code, out, _ = self.waves_cmd("normalise", "--in", dt_in, "--out", dt_out, "--spec", spec_path)
        self.assertEqual(code, 1)
        self.assertIn("DEFERRED_TESTS P2", out)

        # 5. UNKNOWN_CLAIM check for nonexistent C99 and removed claim C4; plus path traversal check.
        uc_in = os.path.join(self.tmp, "uc.json")
        uc_out = os.path.join(self.run_dir, "uc.out.json")
        write(uc_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "files": ["src/calc.py", "tests/test_calc.py"], "claims": ["C1", "C4", "C99"]},
        ]))
        code, out, _ = self.waves_cmd("normalise", "--in", uc_in, "--out", uc_out)
        self.assertEqual(code, 1)
        self.assertIn("UNKNOWN_CLAIM P1: C4", out)
        self.assertIn("UNKNOWN_CLAIM P1: C99", out)

        bad_path_in = os.path.join(self.tmp, "badpath.json")
        write(bad_path_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "files": ["../outside.py"]},
        ]))
        code, out, _ = self.waves_cmd("normalise", "--in", bad_path_in, "--out", uc_out)
        self.assertEqual(code, 1)
        self.assertIn("INVALID_FILE P1", out)

    def test_next_mark_and_clock_readiness_integration(self):
        raw_in = os.path.join(self.run_dir, "waves.raw.json")
        waves_out = os.path.join(self.run_dir, "waves.json")
        write(raw_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "files": ["src/a.py", "tests/test_a.py"], "claims": ["C1"]},
            {"id": "P2", "parallel_group": 0, "files": ["src/b.py", "tests/test_b.py"], "claims": ["C2"]},
            {"id": "P3", "parallel_group": 1, "files": ["src/c.py", "tests/test_c.py"], "claims": ["C5"]},
            {"id": "P4", "parallel_group": 1, "files": ["src/d.py", "tests/test_d.py"], "claims": ["C6"]},
        ]))
        self.waves_json("normalise", "--in", raw_in, "--out", waves_out)

        # Wave 0 is ready in parallel; wave 1 is blocked_pending.
        n0 = self.waves_json("next", "--run", self.run_dir)
        self.assertEqual(n0["ready_ids"], ["P1", "P2"])
        self.assertEqual(n0["blocked_pending"], ["P3", "P4"])
        self.assertFalse(n0["all_done"])

        # Mark P1 done and P2 running -> wave 1 still blocked until P2 finishes!
        m1 = self.waves_json("mark", "--run", self.run_dir, "--package", "P1",
                             "--status", "done", "--branch", "wave-p1", "--handle", "h-1", "--pr", "12")
        self.assertEqual((m1["status"], m1["branch"], m1["task_handle"], m1["pr_number"]),
                         ("done", "wave-p1", "h-1", 12))
        self.waves_json("mark", "--run", self.run_dir, "--package", "P2", "--status", "running", "--branch", "wave-p2")

        n1 = self.waves_json("next", "--run", self.run_dir)
        self.assertEqual(n1["ready_ids"], [])
        self.assertEqual(n1["done"], ["P1"])
        self.assertEqual(n1["running"], ["P2"])
        self.assertEqual(n1["blocked_pending"], ["P3", "P4"])
        self.assertFalse(n1["all_done"])

        # Verify clock.py holds spec stage while waves.json still has incomplete packages!
        bdir = os.path.join(self.run_dir, "build", "round-1")
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "spec", "round": 1, "gates": [], "history": [],
        }))
        for req in ("intent-checks.md", "intent-gaps.md", "spec-critique.md", "builder.md"):
            write(os.path.join(bdir, req), "# " + req + "\n")
        write(os.path.join(bdir, "summary.md"), "# Summary\noutcome: complete\n")
        _, dec_incomplete, _ = run_script("clock.py", "decide", "--run", self.run_dir)
        dec_inc = json.loads(dec_incomplete)
        self.assertEqual(dec_inc["action"], "run_spec")
        self.assertTrue(any("waves.json incomplete" in b for b in dec_inc["blockers"]))

        # Mark P2 skipped -> wave 1 (P3 and P4) unlocks in parallel!
        self.waves_json("mark", "--run", self.run_dir, "--package", "P2", "--status", "skipped")
        n2 = self.waves_json("next", "--run", self.run_dir)
        self.assertEqual(n2["ready_ids"], ["P3", "P4"])
        self.assertEqual(n2["skipped"], ["P2"])
        self.assertEqual(n2["blocked_pending"], [])

        # Mark P3 and P4 done -> all_done is True, and clock.py advances spec -> verify!
        self.waves_json("mark", "--run", self.run_dir, "--package", "P3", "--status", "done")
        self.waves_json("mark", "--run", self.run_dir, "--package", "P4", "--status", "done")
        n3 = self.waves_json("next", "--run", self.run_dir)
        self.assertEqual((n3["ready_ids"], n3["done"], n3["skipped"], n3["all_done"]),
                         ([], ["P1", "P3", "P4"], ["P2"], True))

        _, dec_complete, _ = run_script("clock.py", "decide", "--run", self.run_dir)
        dec_ok = json.loads(dec_complete)
        self.assertEqual((dec_ok["action"], dec_ok["next_stage"]), ("advance", "verify"))

        # Wave builder report builder-P1.md with Decisions needed trips clock.py escalate!
        write(os.path.join(bdir, "builder-P1.md"), "# Builder P1\n\n## Decisions needed\n- C1: pick A or B\n")
        _, dec_esc_out, _ = run_script("clock.py", "decide", "--run", self.run_dir)
        dec_esc = json.loads(dec_esc_out)
        self.assertEqual((dec_esc["action"], dec_esc["valve_tripped"]), ("escalate", True))

    def test_cleanup_worktrees_thrift_done_wave_and_post_build_stage_sweep(self):
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(repo, exist_ok=True)
        git(repo, "init", "-q", "-b", "main")
        write(os.path.join(repo, "calc.py"), "print(0)\n")
        git(repo, "add", "calc.py")
        git(repo, "commit", "-q", "-m", "initial")

        # 1. Verify READ_ONLY_ROLES report role_needs_worktree: False; mutating roles report True.
        for rname in waves.READ_ONLY_ROLES:
            res = self.waves_json("cleanup-worktrees", "--run", self.run_dir, "--repo", repo, "--role", rname)
            self.assertFalse(res["role_needs_worktree"], rname)
        for rname in ("builder", "qa", "mutation-auditor", "verifier"):
            res = self.waves_json("cleanup-worktrees", "--run", self.run_dir, "--repo", repo, "--role", rname)
            self.assertTrue(res["role_needs_worktree"], rname)

        # 2. Materialize real git worktrees for wave P1, wave P2, verifier, mutant, and red-check.
        wt_p1 = os.path.join(self.run_dir, "waves", "wt-P1")
        wt_p2 = os.path.join(self.run_dir, "waves", "wt-P2")
        wt_ver = os.path.join(self.run_dir, "verification", "wt-round-1-fuzzer")
        wt_mut = os.path.join(self.run_dir, "build", "round-1", "mutants", "mut-wt-1")
        wt_red = os.path.join(self.run_dir, "build", "round-1", "red", "red-wt-1")
        mutate_json = os.path.join(self.run_dir, "build", "round-1", "mutants", "mutate.json")
        os.makedirs(os.path.dirname(wt_p1), exist_ok=True)
        os.makedirs(os.path.dirname(wt_ver), exist_ok=True)
        os.makedirs(os.path.dirname(wt_mut), exist_ok=True)
        os.makedirs(os.path.dirname(wt_red), exist_ok=True)

        git(repo, "worktree", "add", "-q", "-b", "wave-p1", wt_p1, "main")
        git(repo, "worktree", "add", "-q", "-b", "wave-p2", wt_p2, "main")
        git(repo, "worktree", "add", "-q", "--detach", wt_ver, "main")
        write(wt_ver + ".status", "")
        git(repo, "worktree", "add", "-q", "--detach", wt_mut, "main")
        write(mutate_json, json.dumps({"killed": 3, "survived": 0}))
        git(repo, "worktree", "add", "-q", "--detach", wt_red, "main")

        # Seed waves.json: P1 done, P2 running; status.json in stage "spec".
        raw_in = os.path.join(self.run_dir, "waves.raw.json")
        waves_out = os.path.join(self.run_dir, "waves.json")
        write(raw_in, json.dumps([
            {"id": "P1", "parallel_group": 0, "files": ["src/a.py", "tests/test_a.py"],
             "claims": ["C1"], "status": "done", "branch": "wave-p1"},
            {"id": "P2", "parallel_group": 0, "files": ["src/b.py", "tests/test_b.py"],
             "claims": ["C2"], "status": "running", "branch": "wave-p2"},
        ]))
        self.waves_json("normalise", "--in", raw_in, "--out", waves_out)
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "spec", "round": 1,
        }))

        # Dry-run lists wt-P1 without deleting it.
        dry = self.waves_json("cleanup-worktrees", "--run", self.run_dir, "--repo", repo, "--dry-run")
        self.assertEqual(dry["removed"], [wt_p1])
        self.assertTrue(os.path.isdir(wt_p1))

        # Active spec cleanup removes wt-P1 (done), keeps wt-P2 (running) and scratch worktrees,
        # and keeps git branch wave-p1 alive in refs/heads/*!
        c_spec = self.waves_json("cleanup-worktrees", "--run", self.run_dir, "--repo", repo)
        self.assertEqual(c_spec["removed"], [wt_p1])
        self.assertFalse(os.path.exists(wt_p1))
        self.assertTrue(os.path.isdir(wt_p2))
        self.assertTrue(os.path.isdir(wt_ver))
        self.assertTrue(os.path.isdir(wt_mut))
        self.assertTrue(os.path.isdir(wt_red))
        self.assertEqual(c_spec["kept_branches"], ["main", "wave-p1", "wave-p2"])
        self.assertTrue(git_out(repo, "rev-parse", "--verify", "refs/heads/wave-p1").strip())

        # 3. Transition status.json to stage "pr": sweeps ALL remaining <RUN> worktrees,
        # preserves mutate.json, main repo, and all refs/heads/* branches!
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "pr", "round": 1,
        }))
        c_pr = self.waves_json("cleanup-worktrees", "--run", self.run_dir, "--repo", repo)
        self.assertEqual(sorted(c_pr["removed"]), sorted([wt_p2, wt_ver, wt_mut, wt_red]))
        for gone in (wt_p1, wt_p2, wt_ver, wt_ver + ".status", wt_mut, wt_red):
            self.assertFalse(os.path.exists(gone), gone)
        self.assertTrue(os.path.isfile(mutate_json), "mutate.json artifact must never be deleted")
        self.assertTrue(os.path.isdir(repo), "main repo must never be deleted")
        self.assertEqual(c_pr["kept_branches"], ["main", "wave-p1", "wave-p2"])

        # Confirm `stopped` and `done` stages also sweep any newly created worktrees under <RUN>
        # while wave-p1 / wave-p2 remain re-checkoutable on demand!
        for terminal_stage in ("stopped", "done"):
            wt_extra = os.path.join(self.run_dir, "waves", "wt-extra-" + terminal_stage)
            git(repo, "worktree", "add", "-q", "--detach", wt_extra, "wave-p1")
            write(os.path.join(self.run_dir, "status.json"), json.dumps({
                "key": "TOY-1", "mode": "code", "stage": terminal_stage, "round": 1,
            }))
            c_term = self.waves_json("cleanup-worktrees", "--run", self.run_dir, "--repo", repo)
            self.assertEqual(c_term["removed"], [wt_extra])
            self.assertFalse(os.path.exists(wt_extra))
            self.assertEqual(c_term["kept_branches"], ["main", "wave-p1", "wave-p2"])

    def test_consolidate_parallel_and_dependent_waves_separate_and_checked_out_branch(self):
        repo = os.path.join(self.tmp, "cons-repo")
        os.makedirs(repo, exist_ok=True)
        git(repo, "init", "-q", "-b", "main")
        write(os.path.join(repo, "README.md"), "# Toy\n")
        write(os.path.join(repo, "legacy.txt"), "obsolete\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "initial main")
        base_sha = git_out(repo, "rev-parse", "HEAD").strip()

        target = "feat-waves-1"
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1",
            "mode": "code",
            "stage": "spec",
            "round": 1,
            "repo": {"path": repo, "base": "main"},
            "branch": {"name": target},
        }))

        raw_in = os.path.join(self.run_dir, "waves.raw.json")
        waves_out = os.path.join(self.run_dir, "waves.json")
        write(raw_in, json.dumps([
            {"id": "P1", "title": "Core module", "parallel_group": 0,
             "files": ["core/a.py", "tests/test_a.py"], "claims": ["C1"]},
            {"id": "P2", "title": "CLI runner", "parallel_group": 0,
             "files": ["cli/b.py", "tests/test_b.py", "legacy.txt"], "claims": ["C2"]},
            {"id": "P0_SKIP", "title": "Skipped pkg", "parallel_group": 0,
             "files": ["core/skip.py"], "claims": ["C5"], "status": "skipped"},
            {"id": "P3", "title": "App integration", "parallel_group": 1, "depends_on": ["P1", "P2"],
             "files": ["app/c.py", "tests/test_c.py", "core/a.py"], "claims": ["C6"]},
        ]))
        self.waves_json("normalise", "--in", raw_in, "--out", waves_out, "--spec", os.path.join(self.run_dir, "spec.md"))

        # Wave 0: seed P1 and P2 in isolated worktrees.
        wt_p1 = os.path.join(self.run_dir, "waves", "wt-P1")
        wt_p2 = os.path.join(self.run_dir, "waves", "wt-P2")
        s1 = self.waves_json("seed-wave", "--run", self.run_dir, "--repo", repo, "--package", "P1", "--worktree", wt_p1)
        s2 = self.waves_json("seed-wave", "--run", self.run_dir, "--repo", repo, "--package", "P2", "--worktree", wt_p2)
        self.assertEqual((s1["branch"], s2["branch"]), (target + "-wave-P1", target + "-wave-P2"))

        write(os.path.join(wt_p1, "core", "a.py"), "VALUE = 1\n")
        write(os.path.join(wt_p1, "tests", "test_a.py"), "def test_a():\n    assert True\n")
        git(wt_p1, "add", "-A")
        git(wt_p1, "commit", "-q", "-m", "TOY-1: build P1")
        p1_sha = git_out(wt_p1, "rev-parse", "HEAD").strip()

        cli_b = os.path.join(wt_p2, "cli", "b.py")
        write(cli_b, "#!/usr/bin/env python3\nprint('cli')\n")
        os.chmod(cli_b, 0o755)
        write(os.path.join(wt_p2, "tests", "test_b.py"), "def test_b():\n    assert True\n")
        git(wt_p2, "rm", "-q", "legacy.txt")
        git(wt_p2, "add", "-A")
        git(wt_p2, "commit", "-q", "-m", "TOY-1: build P2")
        p2_sha = git_out(wt_p2, "rev-parse", "HEAD").strip()

        self.waves_json("mark", "--run", self.run_dir, "--package", "P1", "--status", "done", "--branch", s1["branch"])
        self.waves_json("mark", "--run", self.run_dir, "--package", "P2", "--status", "done", "--branch", s2["branch"])

        # Consolidating before P3 finishes must exit 1 naming incomplete P3.
        inc_code, inc_out, inc_err = self.waves_cmd("consolidate", "--run", self.run_dir, "--repo", repo)
        self.assertEqual(inc_code, 1)
        self.assertIn("P3", inc_out + inc_err)

        # Also verify seed-wave on P3 merges P1 + P2 cleanly without touching main repo.
        wt_p3_seeded = os.path.join(self.run_dir, "waves", "wt-P3-seed-check")
        s3_seed = self.waves_json(
            "seed-wave", "--run", self.run_dir, "--repo", repo,
            "--package", "P3", "--branch", target + "-seed-check", "--worktree", wt_p3_seeded,
        )
        self.assertEqual(s3_seed["seeded_from"], ["P1", "P2"])
        self.assertTrue(os.path.isfile(os.path.join(wt_p3_seeded, "core", "a.py")))
        self.assertTrue(os.access(os.path.join(wt_p3_seeded, "cli", "b.py"), os.X_OK))
        self.assertFalse(os.path.exists(os.path.join(wt_p3_seeded, "legacy.txt")))

        # Branch P3 directly from P1 ONLY (harder DAG case: P2 is NOT in P3's git ancestry!)
        # and evolve core/a.py on top of P1!
        wt_p3 = os.path.join(self.run_dir, "waves", "wt-P3")
        git(repo, "worktree", "add", "-q", "-B", target + "-wave-P3", wt_p3, p1_sha)
        write(os.path.join(wt_p3, "core", "a.py"), "VALUE = 1\nEVOLVED_BY_P3 = True\n")
        write(os.path.join(wt_p3, "app", "c.py"), "from core.a import VALUE, EVOLVED_BY_P3\n")
        write(os.path.join(wt_p3, "tests", "test_c.py"), "def test_c():\n    assert True\n")
        git(wt_p3, "add", "-A")
        git(wt_p3, "commit", "-q", "-m", "TOY-1: build P3 on P1")
        p3_sha = git_out(wt_p3, "rev-parse", "HEAD").strip()
        self.waves_json("mark", "--run", self.run_dir, "--package", "P3", "--status", "done", "--branch", target + "-wave-P3")

        # Verify the Git < 2.38 index fallback produces the exact same merged tree too!
        t12_fb, c12_fb, _, _ = waves.merge_commits_plumbing(repo, p1_sha, p2_sha, force_index_fallback=True)
        self.assertEqual(c12_fb, [])
        c12_commit = waves.commit_tree_plumbing(repo, t12_fb, [p1_sha, p2_sha], "fb-12")
        t123_fb, c123_fb, _, _ = waves.merge_commits_plumbing(repo, c12_commit, p3_sha, force_index_fallback=True)
        self.assertEqual(c123_fb, [])

        # Run consolidate while `main` (a separate branch!) is checked out in `repo`.
        write(os.path.join(repo, "untracked_local_note.txt"), "keep untouched\n")
        cons = self.waves_json("consolidate", "--run", self.run_dir, "--repo", repo)
        self.assertTrue(cons["ok"])
        self.assertEqual(cons["target_branch"], target)
        self.assertEqual(cons["order"], ["P1", "P2", "P3"])
        self.assertEqual(cons["base_sha"], base_sha)
        self.assertGreaterEqual(cons["files_verified"], 6)
        self.assertTrue(os.path.isfile(os.path.join(repo, "untracked_local_note.txt")))
        os.remove(os.path.join(repo, "untracked_local_note.txt"))
        self.assertEqual(git_out(repo, "rev-parse", "--abbrev-ref", "HEAD").strip(), "main")

        # Wave worktrees were pruned while wave branches stay in refs/heads/*.
        for wt_gone in (wt_p1, wt_p2, wt_p3):
            self.assertFalse(os.path.exists(wt_gone), wt_gone)
        git(repo, "worktree", "remove", "--force", wt_p3_seeded)

        # Verify target branch tree matches both merge-tree and index fallback byte-for-byte!
        target_tree = git_out(repo, "rev-parse", "refs/heads/" + target + "^{tree}").strip()
        self.assertEqual(target_tree, t123_fb)
        entries = waves.read_tree_entries(repo, target_tree)
        self.assertNotIn("legacy.txt", entries)
        self.assertEqual(entries["cli/b.py"][0], "100755")
        self.assertIn("app/c.py", entries)
        self.assertIn("tests/test_a.py", entries)
        self.assertIn("tests/test_b.py", entries)
        self.assertIn("tests/test_c.py", entries)
        a_text = git_out(repo, "show", "refs/heads/" + target + ":core/a.py")
        self.assertIn("EVOLVED_BY_P3 = True", a_text)

        # Re-running consolidate is SHA-idempotent.
        cons_again = self.waves_json("consolidate", "--run", self.run_dir, "--repo", repo)
        self.assertEqual(cons_again["head_sha"], cons["head_sha"])

        # Now test when `<target-branch>` itself is checked out in `repo`!
        target_co = "feat-checked-out"
        git(repo, "checkout", "-q", "-b", target_co, "main")
        # Dirty checked-out target branch is refused (exit 1) without losing local modifications.
        write(os.path.join(repo, "README.md"), "# Dirty edit\n")
        dirty_rc, dirty_out, dirty_err = self.waves_cmd(
            "consolidate", "--run", self.run_dir, "--repo", repo, "--target-branch", target_co
        )
        self.assertEqual(dirty_rc, 1)
        self.assertIn("uncommitted", dirty_out + dirty_err)
        self.assertEqual(read(os.path.join(repo, "README.md")), "# Dirty edit\n")

        # Clean checked-out target branch fast-forwards index + working tree cleanly!
        git(repo, "checkout", "-q", "--", "README.md")
        self.assertEqual(git_out(repo, "status", "--porcelain").strip(), "")
        cons_co = self.waves_json(
            "consolidate", "--run", self.run_dir, "--repo", repo, "--target-branch", target_co
        )
        self.assertEqual(git_out(repo, "rev-parse", "HEAD^{tree}").strip(), target_tree)
        self.assertEqual(git_out(repo, "status", "--porcelain").strip(), "")
        self.assertFalse(os.path.exists(os.path.join(repo, "legacy.txt")))
        self.assertTrue(os.access(os.path.join(repo, "cli", "b.py"), os.X_OK))
        self.assertIn("EVOLVED_BY_P3 = True", read(os.path.join(repo, "core", "a.py")))
        self.assertEqual(cons_co["order"], ["P1", "P2", "P3"])

    def test_consolidate_conflict_detection_writes_conflicts_json_and_keeps_repo_clean(self):
        repo = os.path.join(self.tmp, "conflict-repo")
        os.makedirs(repo, exist_ok=True)
        git(repo, "init", "-q", "-b", "main")
        write(os.path.join(repo, "shared", "common.py"), "MODE = 'base'\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "initial")
        main_sha = git_out(repo, "rev-parse", "HEAD").strip()

        target = "feat-conflict"
        git(repo, "checkout", "-q", "-b", target, "main")

        # P1 and P2 both edit the same line of undeclared shared/common.py differently.
        git(repo, "checkout", "-q", "-b", target + "-wave-P1", "main")
        write(os.path.join(repo, "core", "p1.py"), "X = 1\n")
        write(os.path.join(repo, "shared", "common.py"), "MODE = 'from_p1'\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "P1 edit")
        p1_sha = git_out(repo, "rev-parse", "HEAD").strip()

        git(repo, "checkout", "-q", "-b", target + "-wave-P2", "main")
        write(os.path.join(repo, "cli", "p2.py"), "Y = 2\n")
        write(os.path.join(repo, "shared", "common.py"), "MODE = 'from_p2'\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "P2 conflicting edit")
        p2_sha = git_out(repo, "rev-parse", "HEAD").strip()

        # Check out target branch cleanly in main repo before running consolidate!
        git(repo, "checkout", "-q", target)
        self.assertEqual(git_out(repo, "status", "--porcelain").strip(), "")

        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "spec", "round": 1,
            "repo": {"path": repo, "base": "main"},
            "branch": {"name": target},
        }))
        write(os.path.join(self.run_dir, "waves.json"), json.dumps({
            "max_files_per_package": 15,
            "packages": [
                {"id": "P1", "title": "Core", "parallel_group": 0, "depends_on": [],
                 "files": ["core/p1.py"], "claims": ["C1"], "status": "done", "branch": target + "-wave-P1"},
                {"id": "P2", "title": "CLI", "parallel_group": 0, "depends_on": [],
                 "files": ["cli/p2.py"], "claims": ["C2"], "status": "done", "branch": target + "-wave-P2"},
            ],
        }))

        rc, out, err = self.waves_cmd("consolidate", "--run", self.run_dir, "--repo", repo)
        self.assertEqual(rc, 2, out + err)
        summary = json.loads(out)
        cpath = os.path.join(self.run_dir, "build", "round-1", "consolidation-conflicts.json")
        self.assertTrue(os.path.isfile(cpath))
        cdoc = json.loads(read(cpath))
        self.assertEqual(cdoc["round"], 1)
        self.assertEqual(cdoc["reason"], "merge_conflict")
        self.assertEqual(cdoc["target_branch"], target)
        self.assertEqual(cdoc["base_sha"], main_sha)
        self.assertEqual(cdoc["failed_package"], "P2")
        self.assertEqual(cdoc["conflicting_packages"], ["P1", "P2"])
        self.assertEqual(cdoc["conflicting_files"], ["shared/common.py"])
        self.assertEqual(cdoc["partial_head_sha"], p1_sha)
        self.assertEqual(cdoc["theirs_sha"], p2_sha)
        self.assertEqual(cdoc["merge_base_sha"], main_sha)
        self.assertEqual(summary["conflicting_files"], ["shared/common.py"])

        # Main repo working tree and index must remain 100% clean, and target ref untouched!
        self.assertEqual(git_out(repo, "status", "--porcelain").strip(), "")
        self.assertEqual(git_out(repo, "rev-parse", "refs/heads/" + target).strip(), main_sha)

        # Also confirm index fallback detects the exact same conflict cleanly.
        fb_tree, fb_conf, fb_mb, _ = waves.merge_commits_plumbing(repo, p1_sha, p2_sha, force_index_fallback=True)
        self.assertIsNone(fb_tree)
        self.assertEqual(fb_conf, ["shared/common.py"])
        self.assertEqual(fb_mb, main_sha)

        # Confirm builder-consolidate.md counts toward max_inner_passes in clock.py and costs.py!
        import clock
        import costs
        write(os.path.join(self.run_dir, "build", "round-1", "builder-consolidate.md"), "# Builder consolidate\n")
        write(os.path.join(self.run_dir, "build", "round-1", "builder-fix-1.md"), "# Builder fix 1\n")
        self.assertEqual(clock.inner_passes_count(self.run_dir, 1), 2)
        self.assertEqual(costs.inner_passes(self.run_dir, 1), 2)

    def test_consolidate_no_silent_reversion_guard_and_min_heap_tie_breaking(self):
        # 1. Verify min-heap topological ordering breaks ties by (parallel_group, original_index, id)
        # and preserves transitive ordering across skipped intermediate packages!
        pkgs_for_sort = [
            {"id": "P10", "parallel_group": 0, "depends_on": [], "status": "done"},
            {"id": "P2", "parallel_group": 0, "depends_on": [], "status": "done"},
            {"id": "P_SKIP", "parallel_group": 1, "depends_on": ["P2"], "status": "skipped"},
            {"id": "P3", "parallel_group": 0, "depends_on": ["P_SKIP"], "status": "done"},
        ]
        ordered = waves.topological_order_packages(pkgs_for_sort)
        # P10 (idx 0) comes before P2 (idx 1), and P3 waits for P2 via transitive skipped P_SKIP!
        self.assertEqual([p["id"] for p in ordered], ["P10", "P2", "P3"])

        # 2. Verify mechanical no-silent-reversion guard catches when a non-dependent wave
        # accidentally overwrites/reverts an earlier wave's file back to base!
        repo = os.path.join(self.tmp, "reversion-repo")
        os.makedirs(repo, exist_ok=True)
        git(repo, "init", "-q", "-b", "main")
        write(os.path.join(repo, "core", "a.py"), "LINE_TOP = 'base'\nLINE_MID = 0\nLINE_BOT = 'base'\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "initial base")

        target = "feat-rev"
        # P1 updates core/a.py.
        git(repo, "checkout", "-q", "-b", target + "-wave-P1", "main")
        write(os.path.join(repo, "core", "a.py"), "LINE_TOP = 'p1_updated'\nLINE_MID = 0\nLINE_BOT = 'base'\n")
        write(os.path.join(repo, "tests", "test_a.py"), "def test_a():\n    assert True\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "P1 updates core/a.py")
        p1_sha = git_out(repo, "rev-parse", "HEAD").strip()

        # P2 (non-dependent, parallel_group=0, depends_on=[]) accidentally forked from P1
        # and reverted core/a.py back to `main`'s blob while adding cli/b.py!
        # Git's 3-way merge sees P1 as ancestor of P2 so Git merges with 0 textual conflicts!
        git(repo, "checkout", "-q", "-b", target + "-wave-P2-bad", p1_sha)
        write(os.path.join(repo, "core", "a.py"), "LINE_TOP = 'base'\nLINE_MID = 0\nLINE_BOT = 'base'\n")
        write(os.path.join(repo, "cli", "b.py"), "B = 1\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "P2 adds cli/b.py but accidentally reverts core/a.py")

        git(repo, "checkout", "-q", "main")
        rev_run = os.path.join(self.fhome, "REV-1")
        os.makedirs(rev_run, exist_ok=True)
        write(os.path.join(rev_run, "status.json"), json.dumps({
            "key": "REV-1", "mode": "code", "stage": "spec", "round": 1,
            "repo": {"path": repo, "base": "main"},
            "branch": {"name": target},
        }))
        write(os.path.join(rev_run, "waves.json"), json.dumps({
            "max_files_per_package": 15,
            "packages": [
                {"id": "P1", "title": "Core", "parallel_group": 0, "depends_on": [],
                 "files": ["core/a.py", "tests/test_a.py"], "claims": ["C1"],
                 "status": "done", "branch": target + "-wave-P1"},
                {"id": "P2", "title": "CLI", "parallel_group": 0, "depends_on": [],
                 "files": ["cli/b.py"], "claims": ["C2"],
                 "status": "done", "branch": target + "-wave-P2-bad"},
            ],
        }))

        rc_rev, out_rev, _ = self.waves_cmd("consolidate", "--run", rev_run, "--repo", repo)
        self.assertEqual(rc_rev, 2, out_rev)
        rev_doc = json.loads(read(os.path.join(rev_run, "build", "round-1", "consolidation-conflicts.json")))
        self.assertEqual(rev_doc["reason"], "silent_reversion")
        self.assertEqual(rev_doc["failed_package"], "P2")
        self.assertEqual(rev_doc["conflicting_packages"], ["P1", "P2"])
        self.assertEqual(rev_doc["conflicting_files"], ["core/a.py"])
        self.assertEqual(git_out(repo, "status", "--porcelain").strip(), "")
        # Target branch must NOT have been created on silent reversion!
        rc_ref, _, _ = waves.git_run(repo, "rev-parse", "--verify", "--quiet", "refs/heads/" + target)
        self.assertNotEqual(rc_ref, 0)

        # 3. Even when P2 DOES depend on P1, silently reverting an UNDECLARED file back to base is caught!
        write(os.path.join(rev_run, "waves.json"), json.dumps({
            "max_files_per_package": 15,
            "packages": [
                {"id": "P1", "title": "Core", "parallel_group": 0, "depends_on": [],
                 "files": ["core/a.py", "tests/test_a.py"], "claims": ["C1"],
                 "status": "done", "branch": target + "-wave-P1"},
                {"id": "P2", "title": "CLI", "parallel_group": 1, "depends_on": ["P1"],
                 "files": ["cli/b.py"], "claims": ["C2"],
                 "status": "done", "branch": target + "-wave-P2-bad"},
            ],
        }))
        rc_undec, _, _ = self.waves_cmd("consolidate", "--run", rev_run, "--repo", repo)
        self.assertEqual(rc_undec, 2)

        # 4. When dependent wave P3 (`depends_on: ["P1"]`) intentionally evolves core/a.py
        # (both when branched from P1 AND when branched from main on a non-conflicting hunk!),
        # consolidation PASSES cleanly!
        git(repo, "checkout", "-q", "-b", target + "-wave-P3-from-main", "main")
        write(os.path.join(repo, "core", "a.py"), "LINE_TOP = 'base'\nLINE_MID = 0\nLINE_BOT = 'p3_evolved'\n")
        write(os.path.join(repo, "cli", "b.py"), "B = 2\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "P3 evolves bottom hunk of core/a.py")
        git(repo, "checkout", "-q", "main")

        write(os.path.join(rev_run, "waves.json"), json.dumps({
            "max_files_per_package": 15,
            "packages": [
                {"id": "P1", "title": "Core", "parallel_group": 0, "depends_on": [],
                 "files": ["core/a.py", "tests/test_a.py"], "claims": ["C1"],
                 "status": "done", "branch": target + "-wave-P1"},
                {"id": "P3", "title": "CLI + evolve", "parallel_group": 1, "depends_on": ["P1"],
                 "files": ["core/a.py", "cli/b.py"], "claims": ["C2"],
                 "status": "done", "branch": target + "-wave-P3-from-main"},
            ],
        }))
        ok_evol = self.waves_json("consolidate", "--run", rev_run, "--repo", repo)
        self.assertTrue(ok_evol["ok"])
        merged_a = git_out(repo, "show", "refs/heads/" + target + ":core/a.py")
        self.assertIn("LINE_TOP = 'p1_updated'", merged_a)
        self.assertIn("LINE_BOT = 'p3_evolved'", merged_a)

        # 5. Prior-round commits on target-branch ahead of `main` are preserved in Round 2 consolidation!
        git(repo, "checkout", "-q", target)
        write(os.path.join(repo, "round1_note.py"), "ROUND_1 = True\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "Round 1 commit on target")
        r1_head = git_out(repo, "rev-parse", "HEAD").strip()

        git(repo, "checkout", "-q", "-b", target + "-r2-wave-P1", r1_head)
        write(os.path.join(repo, "r2_mod.py"), "ROUND_2 = 1\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "R2 P1")
        git(repo, "checkout", "-q", "main")

        write(os.path.join(rev_run, "status.json"), json.dumps({
            "key": "REV-1", "mode": "code", "stage": "spec", "round": 2,
            "repo": {"path": repo, "base": "main"},
            "branch": {"name": target},
        }))
        write(os.path.join(rev_run, "waves.json"), json.dumps({
            "max_files_per_package": 15,
            "packages": [
                {"id": "P1", "title": "R2 mod", "parallel_group": 0, "depends_on": [],
                 "files": ["r2_mod.py"], "claims": ["C1"],
                 "status": "done", "branch": target + "-r2-wave-P1"},
            ],
        }))
        ok_r2 = self.waves_json("consolidate", "--run", rev_run, "--repo", repo)
        self.assertTrue(ok_r2["ok"])
        r2_entries = waves.read_tree_entries(repo, "refs/heads/" + target + "^{tree}")
        self.assertIn("round1_note.py", r2_entries)
        self.assertIn("r2_mod.py", r2_entries)

        # 6. Handle commit_sha-only packages, zero-divergence wave branches, and --keep-worktrees!
        git(repo, "checkout", "-q", "--detach", "main")
        write(os.path.join(repo, "detached_pkg.py"), "DETACHED = 1\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "Detached commit_sha package")
        det_sha = git_out(repo, "rev-parse", "HEAD").strip()
        git(repo, "checkout", "-q", "main")
        git(repo, "branch", "-f", "noop-wave", "main")
        wt_keep = os.path.join(rev_run, "waves", "wt-P_NOOP")
        git(repo, "worktree", "add", "-q", "--detach", wt_keep, "main")

        write(os.path.join(rev_run, "waves.json"), json.dumps({
            "max_files_per_package": 15,
            "packages": [
                {"id": "P_SHA", "title": "Detached sha", "parallel_group": 0, "depends_on": [],
                 "files": ["detached_pkg.py"], "claims": ["C1"],
                 "status": "done", "branch": None, "commit_sha": det_sha},
                {"id": "P_NOOP", "title": "No divergence", "parallel_group": 0, "depends_on": [],
                 "files": [], "claims": ["C2"],
                 "status": "done", "branch": "noop-wave"},
            ],
        }))
        ok_keep = self.waves_json(
            "consolidate", "--run", rev_run, "--repo", repo,
            "--target-branch", "feat-sha-noop", "--keep-worktrees",
        )
        self.assertTrue(ok_keep["ok"])
        self.assertEqual(ok_keep["removed_worktrees"], [])
        self.assertTrue(os.path.isdir(wt_keep))
        self.assertIn("detached_pkg.py", waves.read_tree_entries(repo, "refs/heads/feat-sha-noop^{tree}"))


class SplitPrTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-split-pr-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.fhome = os.path.join(self.tmp, "home")
        self.run_dir = os.path.join(self.fhome, "TOY-1")
        os.makedirs(self.run_dir, exist_ok=True)

    def init_repo(self, name="repo"):
        repo = os.path.join(self.tmp, name)
        os.makedirs(repo, exist_ok=True)
        git(repo, "init", "-q", "-b", "main")
        return repo

    def split_cmd(self, *args):
        return run_script("split_pr.py", *args)

    def split_json(self, *args):
        code, out, err = self.split_cmd(*args)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def clock_json(self, subcmd, *args):
        code, out, err = run_script("clock.py", subcmd, "--run", self.run_dir, *args)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def test_codeowners_and_hierarchical_owners_parsing(self):
        repo = self.init_repo("owners-repo")
        write(
            os.path.join(repo, ".github", "CODEOWNERS"),
            "# Global fallback\n"
            "* @default-team\n"
            "*.sql @dba-team\n"
            "/Makefile @build-team\n"
            "docs/ @docs-team\n"
            "docs/getting\\ started.md @docs-writers\n"
            "single/*.py @single-seg\n"
            "**/deep/*.py @deep-team\n"
            "a/**/b @ab-team\n"
            "[Platform]\n"
            "/src/core/ @core-team @Alice\n"
            "/src/core/special.py @special-owner\n"
            "^[OptionalSection] @sec-default\n"
            "/src/opt/file.py\n"
            "[Generated]\n"
            "/src/generated/\n",
        )
        # Root OWNERS, nested YAML OWNERS, and isolated OWNERS with set noparent + per-file.
        write(os.path.join(repo, "OWNERS"), "@root-owner\n")
        write(
            os.path.join(repo, "src", "core", "OWNERS"),
            "owners:\n  - @core-owner\napprovers:\n  - alice\nreviewers:\n  - @core-reviewer\n"
            "labels:\n  - area/core\nper-file hotfix.py=@hotfix-lead, @core-team\n",
        )
        write(
            os.path.join(repo, "src", "isolated", "OWNERS"),
            "set noparent\n@iso-team\nuser@example.com\nper-file secret.py=set noparent\nper-file secret.py=@sec-lead\n",
        )
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "seed owner files")
        head_sha = git_out(repo, "rev-parse", "HEAD").strip()

        resolver = split_pr.RepoOwnerResolver(repo, head_sha)
        self.assertEqual(resolver.codeowners_path, ".github/CODEOWNERS")

        def owners_of(path):
            keys, _ = resolver.resolve_file(path)
            return resolver.registry.display_list(keys)

        # Anchored `/Makefile` matches root Makefile, while `sub/Makefile` falls back to `*`.
        self.assertEqual(owners_of("Makefile"), ["@root-owner", "@build-team"])
        self.assertEqual(owners_of("sub/Makefile"), ["@root-owner", "@default-team"])

        # Extension, unanchored `docs/`, escaped spaces, `**/deep`, and `a/**/b`.
        self.assertEqual(owners_of("db/query.sql"), ["@root-owner", "@dba-team"])
        self.assertEqual(owners_of("docs/guide.md"), ["@root-owner", "@docs-team"])
        self.assertEqual(owners_of("sub/docs/guide.md"), ["@root-owner", "@docs-team"])
        self.assertEqual(owners_of("docs/getting started.md"), ["@root-owner", "@docs-writers"])
        self.assertEqual(owners_of("single/top.py"), ["@root-owner", "@single-seg"])
        self.assertEqual(owners_of("single/nested/top.py"), ["@root-owner", "@default-team"])
        self.assertEqual(owners_of("x/y/deep/mod.py"), ["@root-owner", "@deep-team"])
        self.assertEqual(owners_of("a/b/item.txt"), ["@root-owner", "@ab-team"])
        self.assertEqual(owners_of("a/x/y/b/item.txt"), ["@root-owner", "@ab-team"])

        # Last-match-wins override + empty-owner rule clearing CODEOWNERS ownership!
        # Also verifies case-insensitive deduplication (`alice` in OWNERS + `@Alice` in CODEOWNERS -> `@Alice`)
        # and ignores non-owner YAML sections like `labels:`.
        self.assertEqual(
            owners_of("src/core/engine.py"),
            ["@core-owner", "@Alice", "@core-reviewer", "@root-owner", "@core-team"],
        )
        self.assertEqual(
            owners_of("src/core/special.py"),
            ["@core-owner", "@Alice", "@core-reviewer", "@root-owner", "@special-owner"],
        )
        # per-file rule in src/core/OWNERS takes top precedence before directory owners!
        self.assertEqual(
            owners_of("src/core/hotfix.py")[0:2],
            ["@hotfix-lead", "@core-team"],
        )
        # GitLab section default owner vs empty-owner reset rule under section without defaults.
        self.assertEqual(owners_of("src/opt/file.py"), ["@root-owner", "@sec-default"])
        self.assertEqual(
            owners_of("src/generated/out.py"),
            ["@root-owner"],
            "empty-owner CODEOWNERS rule clears @default-team while keeping root OWNERS",
        )

        # `set noparent` in src/isolated/OWNERS blocks walking up to root OWNERS!
        # Note src/isolated/app.py still gets `* @default-team` from CODEOWNERS after OWNERS.
        self.assertEqual(
            owners_of("src/isolated/app.py"),
            ["@iso-team", "user@example.com", "@default-team"],
        )
        # `per-file secret.py=set noparent` restricts OWNERS to per-file owners only!
        self.assertEqual(
            owners_of("src/isolated/secret.py"),
            ["@sec-lead", "@default-team"],
        )

    def test_plan_test_pairing_needs_split_max_files_and_minimal_set_cover_reviewers(self):
        repo = self.init_repo("plan-repo")
        write(
            os.path.join(repo, ".github", "CODEOWNERS"),
            "/src/core/ @core-team\n"
            "/src/api/ @api-team\n"
            "/src/ui/ @ui-team\n"
            "/tests/ @qa-team\n",
        )
        write(os.path.join(repo, "README.md"), "# Toy\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "initial")

        # 1. Small single-owner change with separate `src/` and `tests/` paths:
        # `tests/test_foo.py` pairs with `src/core/foo.py` -> 1 atomic unit, needs_split: False!
        git(repo, "checkout", "-q", "-b", "feat-small")
        write(os.path.join(repo, "src", "core", "foo.py"), "def foo():\n    return 1\n")
        write(os.path.join(repo, "tests", "test_foo.py"), "def test_foo():\n    assert True\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "add foo and test")

        plan_small_path = os.path.join(self.run_dir, "split-plan-small.json")
        res_small = self.split_json("plan", "--repo", repo, "--base", "main", "--out", plan_small_path)
        self.assertFalse(res_small["needs_split"])
        self.assertEqual(res_small["slices"], 1)
        plan_small = json.loads(read(plan_small_path))
        self.assertEqual(len(plan_small["slices"]), 1)
        self.assertEqual(plan_small["slices"][0]["files"], ["src/core/foo.py", "tests/test_foo.py"])
        self.assertEqual(plan_small["slices"][0]["reviewers"], ["@core-team", "@qa-team"])

        # 2. Disjoint owner groups (@core-team, @api-team, @ui-team) -> needs_split: True,
        # ordered bottom-up (core -> api -> ui), with tests co-located alongside their source files!
        git(repo, "checkout", "-q", "-b", "feat-disjoint", "main")
        write(os.path.join(repo, "src", "ui", "view.tsx"), "export const View = () => null;\n")
        write(os.path.join(repo, "tests", "test_view.tsx"), "test('view', () => {});\n")
        write(os.path.join(repo, "src", "api", "handler.py"), "def handle():\n    return 200\n")
        write(os.path.join(repo, "tests", "test_handler.py"), "def test_handle():\n    pass\n")
        write(os.path.join(repo, "src", "core", "model.py"), "class Model:\n    pass\n")
        write(os.path.join(repo, "tests", "fixtures", "model_fixture.json"), "{}\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "multi-layer change")

        plan_disj_path = os.path.join(self.run_dir, "split-plan-disjoint.json")
        res_disj = self.split_json("plan", "--repo", repo, "--base", "main", "--out", plan_disj_path)
        self.assertTrue(res_disj["needs_split"])
        plan_disj = json.loads(read(plan_disj_path))
        self.assertEqual([s["id"] for s in plan_disj["slices"]], ["S1", "S2", "S3"])
        self.assertEqual([s["base_slice"] for s in plan_disj["slices"]], [None, "S1", "S2"])
        # S1 is foundational (core + model_fixture), S2 is middle (api + test_handler), S3 is surface (ui + test_view)!
        self.assertEqual(plan_disj["slices"][0]["files"], ["src/core/model.py", "tests/fixtures/model_fixture.json"])
        self.assertEqual(plan_disj["slices"][1]["files"], ["src/api/handler.py", "tests/test_handler.py"])
        self.assertEqual(plan_disj["slices"][2]["files"], ["src/ui/view.tsx", "tests/test_view.tsx"])

        # 3. Single owner exceeding --max-files -> needs_split: True, keeping source+test pairs intact!
        git(repo, "checkout", "-q", "-b", "feat-many", "main")
        for idx in (1, 2, 3):
            write(os.path.join(repo, "src", "core", "m%d.py" % idx), "X = %d\n" % idx)
            write(os.path.join(repo, "src", "core", "test_m%d.py" % idx), "assert True\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "6 files in core")

        plan_many_path = os.path.join(self.run_dir, "split-plan-many.json")
        plan_many_res = self.split_json(
            "plan", "--repo", repo, "--base", "main", "--max-files", "4", "--out", plan_many_path
        )
        self.assertTrue(plan_many_res["needs_split"])
        plan_many = json.loads(read(plan_many_path))
        self.assertEqual(len(plan_many["slices"]), 2)
        self.assertLessEqual(len(plan_many["slices"][0]["files"]), 4)
        self.assertLessEqual(len(plan_many["slices"][1]["files"]), 4)
        # Every m<k>.py and test_m<k>.py must live in the same slice!
        for idx in (1, 2, 3):
            src_f = "src/core/m%d.py" % idx
            tst_f = "src/core/test_m%d.py" % idx
            containing = [s["id"] for s in plan_many["slices"] if src_f in s["files"] or tst_f in s["files"]]
            self.assertEqual(len(containing), 1, "pair %d split across slices: %r" % (idx, containing))

        # 4. Minimal set-cover `reviewers` picks `@alice` alone when `@alice` co-owns all files
        # alongside distinct secondary owners (`@bob`, `@charlie`, `@dave`)!
        git(repo, "checkout", "-q", "-b", "feat-setcover", "main")
        write(
            os.path.join(repo, ".github", "CODEOWNERS"),
            "/pkg/a.py @bob @alice\n"
            "/pkg/b.py @charlie @alice\n"
            "/pkg/c.py @dave @alice\n"
            ".github/CODEOWNERS @alice\n",
        )
        write(os.path.join(repo, "pkg", "a.py"), "A = 1\n")
        write(os.path.join(repo, "pkg", "b.py"), "B = 2\n")
        write(os.path.join(repo, "pkg", "c.py"), "C = 3\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "co-owned files")

        plan_cov_path = os.path.join(self.run_dir, "split-plan-cov.json")
        self.split_json("plan", "--repo", repo, "--base", "main", "--out", plan_cov_path)
        plan_cov = json.loads(read(plan_cov_path))
        self.assertFalse(plan_cov["needs_split"], "overlapping co-owner @alice means non-disjoint owners")
        self.assertEqual(plan_cov["reviewers"], ["@alice"])
        self.assertEqual(plan_cov["slices"][0]["reviewers"], ["@alice"])
        self.assertEqual(set(plan_cov["owners"]), {"@alice", "@bob", "@charlie", "@dave"})

    def test_apply_stacked_branches_byte_identical_tip_executable_mode_deletion_and_render_stack(self):
        repo = self.init_repo("apply-repo")
        write(
            os.path.join(repo, ".github", "CODEOWNERS"),
            "/src/core/ @core-team\n"
            "/scripts/ @ops-team\n"
            "/ui/ @ui-team\n",
        )
        write(os.path.join(repo, "src", "core", "config.py"), "VERSION = 1\n")
        write(os.path.join(repo, "ui", "legacy_widget.tsx"), "export const Legacy = 1;\n")
        write(os.path.join(repo, "ui", "app.tsx"), "export const App = 1;\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base commit")
        main_sha = git_out(repo, "rev-parse", "main").strip()

        # Build multi-slice branch: modify core + test, add 0755 executable script, modify ui + delete legacy_widget.tsx.
        git(repo, "checkout", "-q", "-b", "feat-stack")
        write(os.path.join(repo, "src", "core", "config.py"), "VERSION = 2\n")
        write(os.path.join(repo, "src", "core", "test_config.py"), "from .config import VERSION\nassert VERSION == 2\n")
        script_path = os.path.join(repo, "scripts", "health_check.sh")
        write(script_path, "#!/usr/bin/env bash\necho ok\n")
        os.chmod(script_path, 0o755)
        write(os.path.join(repo, "ui", "app.tsx"), "export const App = 2;\n")
        os.remove(os.path.join(repo, "ui", "legacy_widget.tsx"))
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "full feature across 3 owner layers")
        source_head = git_out(repo, "rev-parse", "feat-stack").strip()
        source_tree = git_out(repo, "rev-parse", "feat-stack^{tree}").strip()

        plan_path = os.path.join(self.run_dir, "split-plan.json")
        slices_path = os.path.join(self.run_dir, "slices.json")
        plan_res = self.split_json("plan", "--repo", repo, "--base", "main", "--head", "feat-stack", "--out", plan_path)
        self.assertTrue(plan_res["needs_split"])
        self.assertEqual(plan_res["slices"], 3)

        # Tampered plan missing a file must fail without creating slice branches!
        bad_plan_path = os.path.join(self.tmp, "bad-plan.json")
        bad_plan = json.loads(read(plan_path))
        bad_plan["slices"][0]["files"].pop()
        write(bad_plan_path, json.dumps(bad_plan))
        bad_code, _, bad_err = self.split_cmd(
            "apply", "--repo", repo, "--base", "main", "--source-branch", "feat-stack",
            "--plan", bad_plan_path, "--out", os.path.join(self.tmp, "bad-slices.json"),
        )
        self.assertNotEqual(bad_code, 0)
        self.assertIn("MISSING_FILES", bad_err)

        # Apply valid 3-slice plan while feat-stack is checked out in `repo`.
        apply_res = self.split_json(
            "apply", "--repo", repo, "--base", "main",
            "--source-branch", "feat-stack", "--plan", plan_path, "--out", slices_path,
        )
        self.assertTrue(apply_res["verified_identical"])

        # Working tree and checked-out branch of `repo` are completely undisturbed!
        self.assertEqual(git_out(repo, "status", "--porcelain"), "")
        self.assertEqual(git_out(repo, "rev-parse", "--abbrev-ref", "HEAD").strip(), "feat-stack")

        slices_doc = json.loads(read(slices_path))
        self.assertTrue(slices_doc["verified_identical"])
        self.assertEqual(slices_doc["base"], "main")
        self.assertEqual(slices_doc["base_sha"], main_sha)
        self.assertEqual(slices_doc["source_head"], source_head)
        self.assertEqual([s["branch"] for s in slices_doc["slices"]],
                         ["feat-stack-s1", "feat-stack-s2", "feat-stack-s3"])
        self.assertEqual([s["base_branch"] for s in slices_doc["slices"]],
                         ["main", "feat-stack-s1", "feat-stack-s2"])

        # Verify commit parentage and cumulative tree contents of s1, s2, s3!
        s1_parent = git_out(repo, "rev-parse", "feat-stack-s1^").strip()
        s2_parent = git_out(repo, "rev-parse", "feat-stack-s2^").strip()
        s3_parent = git_out(repo, "rev-parse", "feat-stack-s3^").strip()
        self.assertEqual(s1_parent, main_sha)
        self.assertEqual(s2_parent, slices_doc["slices"][0]["head_sha"])
        self.assertEqual(s3_parent, slices_doc["slices"][1]["head_sha"])

        # s1 has ONLY slice 1 changes vs main; legacy_widget.tsx still present, script absent.
        s1_diff = sorted(git_out(repo, "diff", "--name-only", "main..feat-stack-s1").splitlines())
        self.assertEqual(s1_diff, ["src/core/config.py", "src/core/test_config.py"])
        s1_ls = git_out(repo, "ls-tree", "-r", "feat-stack-s1")
        self.assertIn("ui/legacy_widget.tsx", s1_ls)
        self.assertNotIn("scripts/health_check.sh", s1_ls)

        # s2 adds scripts/health_check.sh with 100755 executable mode preserved!
        s2_diff = sorted(git_out(repo, "diff", "--name-only", "feat-stack-s1..feat-stack-s2").splitlines())
        self.assertEqual(s2_diff, ["scripts/health_check.sh"])
        s2_script_entry = git_out(repo, "ls-tree", "feat-stack-s2", "scripts/health_check.sh").strip()
        self.assertTrue(s2_script_entry.startswith("100755 blob "), s2_script_entry)

        # s3 modifies ui/app.tsx and deletes ui/legacy_widget.tsx; s3^{tree} == feat-stack^{tree}!
        s3_tree = git_out(repo, "rev-parse", "feat-stack-s3^{tree}").strip()
        self.assertEqual(s3_tree, source_tree, "tip slice tree must equal source-branch tree byte-for-byte")
        self.assertNotIn("ui/legacy_widget.tsx", git_out(repo, "ls-tree", "-r", "feat-stack-s3"))

        # Stamp PR numbers and states via render-stack and verify cross-linked ## Stack markdown!
        rendered = self.split_json(
            "render-stack", "--slices", slices_path,
            "--set-pr", "S1=11,S2=12,S3=13",
            "--set-state", "S1=merged",
        )
        for idx, sl in enumerate(rendered["slices"]):
            body = sl["pr_body_stack"]
            self.assertTrue(body.startswith("## Stack\n\n"))
            self.assertIn("#11", body)
            self.assertIn("#12", body)
            self.assertIn("#13", body)
            self.assertIn("(merged)", body)
            stack_lines = [l for l in body.splitlines() if re.match(r"^\d+\.", l)]
            self.assertEqual(len(stack_lines), 3)
            for l_i, line in enumerate(stack_lines):
                if l_i == idx:
                    self.assertIn("👈 THIS PR", line)
                else:
                    self.assertNotIn("👈 THIS PR", line)

        # Verify custom `--branch-prefix` also materializes byte-identical tip tree cleanly!
        pref_slices_path = os.path.join(self.run_dir, "pref-slices.json")
        pref_res = self.split_json(
            "apply", "--repo", repo, "--base", "main",
            "--source-branch", "feat-stack", "--plan", plan_path,
            "--out", pref_slices_path, "--branch-prefix", "stack/",
        )
        self.assertTrue(pref_res["verified_identical"])
        self.assertEqual([s["branch"] for s in pref_res["slices"]], ["stack/s1", "stack/s2", "stack/s3"])
        self.assertEqual(git_out(repo, "rev-parse", "stack/s3^{tree}").strip(), source_tree)

    def test_clock_split_gate_decline_and_bottom_up_sequential_slice_merge_blocker(self):
        # 1. `stage: pr` with split-plan.json (needs_split=True) and "split" in gates -> open_gate(split).
        write(os.path.join(self.run_dir, "split-plan.json"), json.dumps({
            "needs_split": True,
            "slices": [{"id": "S1", "files": ["a.py"]}, {"id": "S2", "files": ["b.py"]}],
        }))
        base_status = {
            "key": "TOY-1",
            "mode": "code",
            "stage": "pr",
            "round": 1,
            "lane": None,
            "branch": {"name": "feat-toy-1", "pushed_sha": "abc12345"},
            "pr": {"number": None, "url": None, "draft": True, "ready_at": None, "merged_sha": None},
            "nurse": {"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
            "sanity": {"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            "review": {"last_seen": None, "open_items": 0, "approvals": 1, "required_approvals": 1},
            "gates": ["split", "merge"],
            "pending_gate": None,
            "instructions": [],
            "history": [{"ts": "2026-01-01T00:00:00Z", "event": "created"}],
        }
        write(os.path.join(self.run_dir, "status.json"), json.dumps(base_status))
        dec_gate = self.clock_json("decide")
        self.assertEqual((dec_gate["action"], dec_gate["gate"], dec_gate["next_stage"]),
                         ("open_gate", "split", "gated"))

        # Transition to gated(split), then decline via `single` instruction -> records `split declined` and create_pr!
        self.clock_json("transition", "--to", "gated", "--pending-gate", "split")
        gated_doc = json.loads(read(os.path.join(self.run_dir, "status.json")))
        gated_doc["instructions"].append("single")
        write(os.path.join(self.run_dir, "status.json"), json.dumps(gated_doc))
        burst_declined = self.clock_json("burst", "--apply", "--now", "2026-01-01T00:10:00Z")
        self.assertEqual((burst_declined["final_stage"], burst_declined["stopped_on"]), ("pr", "create_pr"))
        after_decline = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertTrue(any(h["event"] == "split declined" for h in after_decline["history"]))

        # 2. Sequential bottom-up merge ordering across slices.json in both `nurse` and `merge` stages!
        write(os.path.join(self.run_dir, "slices.json"), json.dumps({
            "source_branch": "feat-toy-1",
            "base": "main",
            "slices": [
                {"id": "S1", "branch": "feat-toy-1-s1", "base_branch": "main", "pr_number": 101, "state": "open"},
                {"id": "S2", "branch": "feat-toy-1-s2", "base_branch": "feat-toy-1-s1", "pr_number": 102, "state": "open"},
            ],
        }))
        write(os.path.join(self.run_dir, "nurse", "log.md"), "2026-01-01T01:10:00Z pass=2 head=abc1234 green\n")

        # Bottom slice S1 has no predecessor -> merge-ready!
        s1_status = dict(base_status, stage="merge", gates=[], branch={"name": "feat-toy-1-s1", "pushed_sha": "abc12345"},
                         pr={"number": 101, "url": "https://example.test/pull/101", "draft": False,
                             "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None})
        write(os.path.join(self.run_dir, "status.json"), json.dumps(s1_status))
        self.assertEqual(self.clock_json("decide")["action"], "merge")

        # Slice S2 in `nurse` while S1 is still `open` -> blocked by `predecessor slice S1 not yet merged`!
        s2_nurse = dict(base_status, stage="nurse", gates=[], branch={"name": "feat-toy-1-s2", "pushed_sha": "abc12345"},
                        pr={"number": 102, "url": "https://example.test/pull/102", "draft": False,
                            "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None})
        write(os.path.join(self.run_dir, "status.json"), json.dumps(s2_nurse))
        dec_s2_nurse = self.clock_json("decide")
        self.assertEqual(dec_s2_nurse["action"], "wait_nurse")
        self.assertIn("predecessor slice S1 not yet merged", dec_s2_nurse["blockers"])

        # Slice S2 in `merge` while S1 is still `open` -> blocked by `predecessor slice S1 not yet merged`!
        s2_merge = dict(s2_nurse, stage="merge")
        write(os.path.join(self.run_dir, "status.json"), json.dumps(s2_merge))
        dec_s2_merge = self.clock_json("decide")
        self.assertEqual(dec_s2_merge["action"], "wait_nurse")
        self.assertIn("predecessor slice S1 not yet merged", dec_s2_merge["blockers"])

        # Mark S1 `merged` via split_pr.py render-stack -> S2 unblocks in both `nurse` and `merge`!
        self.split_json("render-stack", "--slices", os.path.join(self.run_dir, "slices.json"), "--set-state", "S1=merged")
        self.assertEqual(self.clock_json("decide")["action"], "merge")
        write(os.path.join(self.run_dir, "status.json"), json.dumps(s2_nurse))
        self.assertEqual(self.clock_json("decide")["action"], "merge")


class DecisionsTest(unittest.TestCase):
    """decisions.py, and the scripts that record what they decide."""

    def setUp(self):
        self.fhome = tempfile.mkdtemp(prefix="factory-decisions-")
        self.addCleanup(shutil.rmtree, self.fhome, ignore_errors=True)
        self.run_dir = os.path.join(self.fhome, "T-1")
        self.status(stage="spec", round=2, ticket={"size": "S"})
        self.ledger = os.path.join(self.run_dir, "decisions.jsonl")

    def status(self, **fields):
        write(os.path.join(self.run_dir, "status.json"), json.dumps(dict({"key": "T-1", "mode": "code"}, **fields)))

    def add(self, *args):
        return run_script("decisions.py", "add", "--run", self.run_dir, *args)

    def rows(self):
        rows, problems = decisions.read(self.run_dir)
        self.assertEqual(problems, [])
        return rows

    def test_add_fills_stage_and_round_and_repeats_nothing(self):
        args = ("--by", "agent", "--role", "builder", "--question", "Which lock?", "--choice", "flock",
                "--alt", "a pid file", "--alt", "none", "--why", "freed on kill", "--ref", "C3")
        self.assertEqual(self.add(*args), (0, "D1\n", ""))
        self.assertEqual(self.add(*args), (0, "D1 (already recorded)\n", ""))
        row, = self.rows()
        self.assertEqual((row["stage"], row["round"], row["role"], row["ref"]), ("spec", 2, "builder", "C3"))
        self.assertEqual(row["alternatives"], ["a pid file", "none"])
        self.assertEqual(self.add("--by", "human", "--question", "Which lock?", "--choice", "flock")[1], "D2\n",
                         "a person confirming an agent's choice is a decision of its own")

    def test_a_reversal_is_a_new_line_and_the_old_one_is_untouched(self):
        self.add("--by", "default", "--question", "Port?", "--choice", "8080")
        before = read(self.ledger)
        self.assertEqual(self.add("--by", "human", "--question", "Port?", "--choice", "9090", "--supersedes", "D1")[:2], (0, "D2\n"))
        self.assertTrue(read(self.ledger).startswith(before))
        old, new = self.rows()
        self.assertEqual((old["superseded_by"], new["superseded_by"]), ("D2", None))
        code, out, _ = run_script("decisions.py", "list", "--run", self.run_dir, "--active", "--json")
        self.assertEqual((code, [r["id"] for r in json.loads(out)]), (0, ["D2"]))
        code, _, err = self.add("--by", "human", "--question", "Port?", "--choice", "1", "--supersedes", "D1")
        self.assertEqual(code, 2)
        self.assertIn("already superseded by D2", err)

    def test_bad_input_is_refused_with_a_reason_and_writes_nothing(self):
        for args, want in (
            (("--by", "agent", "--question", "q", "--choice", "c"), "needs a role"),
            (("--by", "human", "--question", " ", "--choice", "c"), "question is empty"),
            (("--by", "human", "--question", "q", "--choice", "c" * 1001), "limit 1000"),
            (("--by", "human", "--question", "q", "--choice", "c", "--round", "0"), "round must be 1"),
            (("--by", "robot", "--question", "q", "--choice", "c"), "invalid choice"),
            (("--by", "human", "--question", "q", "--choice", "c", "--supersedes", "D9"), "no such decision"),
        ):
            code, out, err = self.add(*args)
            self.assertEqual((code, out), (2, ""), args)
            self.assertIn(want, err)
        self.assertEqual(self.rows(), [])
        code, _, err = run_script("decisions.py", "add", "--run", self.run_dir + "-typo", "--by", "human",
                                  "--question", "q", "--choice", "c")
        self.assertEqual(code, 2)
        self.assertIn("no such directory", err)

    def test_reading_skips_damaged_lines_and_appending_after_one_keeps_both(self):
        good = {"id": "D1", "ts": "2026-12-17T10:00:00Z", "stage": "spec", "round": 1, "by": "human",
                "question": "a\u2028b?", "choice": "yes"}
        write(self.ledger, json.dumps(good, ensure_ascii=False) + "\nnot json\n[1]\n{\"id\": \"D7\", \"question\": \"cut o")
        self.assertEqual(self.add("--by", "human", "--question", "next", "--choice", "ok")[1], "D8\n")
        rows, problems = decisions.read(self.run_dir)
        self.assertEqual([r["id"] for r in rows], ["D1", "D8"])
        self.assertEqual(len(problems), 3)
        code, out, _ = run_script("decisions.py", "validate", "--run", self.run_dir)
        self.assertEqual((code, len(out.splitlines())), (1, 3))
        self.assertIn("line 2: not JSON", out)

    def test_parallel_builders_lose_no_line_and_share_no_id(self):
        cmd = [sys.executable, "-B", os.path.join(SCRIPTS, "decisions.py"), "add", "--run", self.run_dir,
               "--by", "agent", "--role", "builder", "--choice", "x" * 900, "--question"]
        for batch in range(6):
            procs = [subprocess.Popen(cmd + ["q%d-%d" % (batch, i)], stdout=subprocess.DEVNULL) for i in range(4)]
            self.assertEqual([p.wait() for p in procs], [0] * 4)
        self.assertEqual(sorted(int(r["id"][1:]) for r in self.rows()), list(range(1, 25)))

    def test_appends_from_many_handles_at_once(self):
        import threading
        ts = [threading.Thread(target=lambda n=n: [decisions.append(self.run_dir, "spec", "human", "q%d-%d" % (n, i), "c")
                                                   for i in range(10)]) for n in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len({r["id"] for r in self.rows()}), 40)

    def test_light_is_recorded_once_and_again_when_it_turns_full(self):
        self.status(stage="prepare", round=1, ticket={"size": "S"})
        for _ in range(2):
            self.assertEqual(run_script("light.py", "decide", "--run", self.run_dir)[1], "light\n")
        self.assertEqual([(r["choice"], r["role"]) for r in self.rows()], [("light", "light.py")])
        run_script("light.py", "decide", "--run", self.run_dir, "--changed-lines", "900")
        run_script("light.py", "decide", "--run", self.run_dir, "--changed-lines", "900")
        light, full = self.rows()
        self.assertEqual((full["choice"], full["why"], light["superseded_by"]), ("full", "diff 900 lines > 150", "D2"))

    def test_a_ledger_that_cannot_be_written_stops_nothing(self):
        os.mkdir(self.ledger)
        code, out, err = run_script("light.py", "decide", "--run", self.run_dir)
        self.assertEqual((code, out), (0, "light\n"))
        self.assertIn("not recorded", err)

    def test_clock_records_escalation_and_the_answer_only_when_it_applies(self):
        self.status(stage="verify", round=5, ticket={"size": "M"}, light=False)
        write(os.path.join(self.run_dir, "verification", "round-5.md"), "# Verification\nverdict: FINDINGS\n")
        write(os.path.join(self.run_dir, "build", "round-5", "summary.md"), "outcome: complete\n")
        for f in ("intent-gaps.md", "spec-critique.md", "builder.md"):
            write(os.path.join(self.run_dir, "build", "round-5", f), "x\n")
        out = json.loads(run_script("clock.py", "burst", "--run", self.run_dir)[1])
        self.assertEqual(out["stopped_on"], "escalate")
        self.assertEqual(self.rows(), [], "a dry run records nothing")
        for _ in range(2):
            run_script("clock.py", "burst", "--run", self.run_dir, "--apply")
        row, = self.rows()
        self.assertEqual((row["stage"], row["by"], row["choice"]), ("verify", "script", "no, escalate"))
        self.assertIn("max_rounds reached (5/5)", row["why"])

        run_script("clock.py", "transition", "--run", self.run_dir, "--to", "escalated", "--event", "escalated: max_rounds")
        st = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st["instructions"] = ["answer: accept C4 as it is"]
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st))
        run_script("clock.py", "burst", "--run", self.run_dir, "--apply")
        run_script("clock.py", "go", "--run", self.run_dir)
        self.assertEqual([(r["by"], r["choice"]) for r in self.rows()[1:]], [("human", "answer: accept C4 as it is")])

    def test_clock_records_gate_answers(self):
        self.status(stage="pr", round=1, pr={"number": 7})
        run_script("clock.py", "transition", "--run", self.run_dir, "--to", "gated", "--pending-gate", "merge")
        run_script("clock.py", "go", "--run", self.run_dir)
        row, = self.rows()
        self.assertEqual((row["by"], row["stage"], row["topic"], row["ref"], row["choice"]), ("human", "merge", "gate", "merge", "go"))
        self.assertIn("PR #7", row["question"])
        run_script("clock.py", "transition", "--run", self.run_dir, "--to", "gated", "--pending-gate", "spec")
        run_script("clock.py", "transition", "--run", self.run_dir, "--to", "stopped")
        self.assertEqual(self.rows()[1]["choice"], "stop")

    def test_waves_normalise_records_the_split_with_its_reason(self):
        raw = {"why": "the parser and the CLI share no file", "packages": [
            {"id": "P1", "files": ["a.py"], "parallel_group": 0}, {"id": "P2", "files": ["b.py"], "parallel_group": 0}]}
        write(os.path.join(self.run_dir, "waves.raw.json"), json.dumps(raw))
        args = ("normalise", "--in", os.path.join(self.run_dir, "waves.raw.json"), "--out", os.path.join(self.run_dir, "waves.json"))
        for _ in range(2):
            self.assertEqual(run_script("waves.py", *args)[0], 0)
        row, = self.rows()
        self.assertEqual((row["choice"], row["why"], row["topic"]),
                         ("2 packages in 1 wave: P1, P2", "the parser and the CLI share no file", "packages"))

    def owed(self):
        code, out, _ = run_script("decisions.py", "check", "--run", self.run_dir)
        self.assertEqual(code, 0)
        return re.findall(r"(?:: |; )(size|assumptions|design|packages|deviations) \(", out)

    def ran(self, role, stage):
        """What costs.py says on stderr when `role` came back."""
        code, out, err = run_script("costs.py", "add", "--run", self.run_dir, "--stage", stage, "--role", role,
                                    "--isolation", "subagent", "--started", "2026-12-17T10:00:00Z")
        self.assertEqual((code, json.loads(out)["role"]), (0, role), err)
        return err

    def kinds(self):
        return [(r["kind"], r["stage"], r["topic"]) for r in self.rows()]

    def built(self, **fields):
        self.status(**dict({"stage": "spec", "round": 1, "factory_version": "0.4.2", "light": False}, **fields))
        for f in ("context.md", "spec.md", "build/round-1/builder.md", "build/round-2/builder-P1.md"):
            write(os.path.join(self.run_dir, f), "x\n")

    def test_a_stage_start_lists_what_to_log_and_the_command(self):
        def topics(stage, **fields):
            self.built(**fields)
            return run_script("decisions.py", "expect", "--run", self.run_dir, "--stage", stage)[1]
        full = topics("spec")
        for want in ("design (", "packages (", "deviations (", " add --run ", "--none"):
            self.assertIn(want, full)
        self.assertIn("assumptions (", topics("prepare"))
        light = topics("spec", light=True)
        self.assertIn("design (", light)
        self.assertNotIn("packages (", light)
        again = topics("spec", round=2)
        self.assertIn("deviations (", again)
        self.assertNotIn("design (", again)
        for quiet in ({"factory_version": "0.4.1"}, {"factory_version": None}, {"mode": "spike"},
                      {"history": [{"event": "factory version accepted: 0.4.1 -> 0.4.2"}]}):
            self.assertEqual(topics("spec", **quiet), "", quiet)

    def test_a_missing_decision_is_asked_for_once_then_shown_as_a_gap(self):
        self.built()
        self.add("--by", "agent", "--role", "decomposer", "--stage", "prepare", "--topic", "size", "--question", "Size?", "--choice", "M")
        self.add("--by", "agent", "--role", "decomposer", "--stage", "prepare", "--topic", "assumptions", "--none", "the ticket settles it")
        self.assertEqual(self.owed(), [])
        err = self.ran("spec-writer", "spec")
        self.assertIn("design (", err)
        self.assertNotIn("deviations (", err, "the builder has not run yet")
        self.assertEqual(self.ran("spec-writer", "spec"), "", "asked once, and the stage is not over")
        self.assertNotIn("gap", [k for k, _, _ in self.kinds()])
        self.add("--by", "agent", "--role", "spec-writer", "--topic", "design", "--question", "Store?", "--choice", "a file")
        self.assertIn("deviations (", self.ran("builder", "spec"))
        self.status(stage="verify", round=1, factory_version="0.4.2", light=False)
        for _ in range(2):
            self.assertEqual(self.ran("verifier-fuzzer", "verify"), "")
        self.assertEqual([k for k in self.kinds() if k[0] == "gap"],
                         [("gap", "spec", "packages"), ("gap", "spec", "deviations")])
        self.add("--by", "agent", "--role", "builder", "--stage", "spec", "--topic", "deviations", "--none", "built as specified")
        gap = [r for r in self.rows() if r["kind"] == "gap"]
        self.assertEqual([bool(r["superseded_by"]) for r in gap], [False, True])
        self.assertNotIn("Asked for:", run_script("decisions.py", "list", "--run", self.run_dir)[1])

    def test_the_clock_names_expected_and_missing_decisions_and_goes_on(self):
        self.built(stage="verify")
        first = json.loads(run_script("clock.py", "transition", "--run", self.run_dir, "--to", "pr")[1])
        self.assertEqual((first["stage"], len(first["decisions_missing"])), ("pr", 6))
        second = json.loads(run_script("clock.py", "transition", "--run", self.run_dir, "--to", "nurse")[1])
        self.assertEqual(second["stage"], "nurse")
        self.assertNotIn("decisions_missing", second)
        self.assertEqual(sum(k == "gap" for k, _, _ in self.kinds()), 5)
        self.built(factory_version="0.4.1", stage="verify")
        os.remove(self.ledger)
        old = json.loads(run_script("clock.py", "transition", "--run", self.run_dir, "--to", "pr")[1])
        self.assertNotIn("decisions_missing", old)
        self.assertFalse(os.path.exists(self.ledger))

    def test_a_run_that_skipped_the_build_owes_nothing_for_it(self):
        self.status(stage="nurse", round=1, factory_version="0.4.2")
        self.assertEqual(self.owed(), [])

    def test_the_verifier_check_catches_an_opened_ledger(self):
        self.assertEqual(report.builder_only(["- /h/T-1/decisions.jsonl", "`/h/T-1/spec-impl-notes.md`", "/h/T-1/spec.md"]),
                         {"/h/T-1/decisions.jsonl", "/h/T-1/spec-impl-notes.md"})


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-dash-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.fhome = os.path.join(self.tmp, "fhome")

    def dash(self, *args):
        return run_script("dashboard.py", "--home", self.fhome, *args)

    def test_empty_factory_home_renders_clean_markdown_and_self_contained_html(self):
        os.makedirs(self.fhome, exist_ok=True)
        code, out, err = self.dash("--now", "2026-12-17T10:00:00Z")
        self.assertEqual(code, 0, out + err)

        md_path = os.path.join(self.fhome, "_dashboard.md")
        html_path = os.path.join(self.fhome, "_dashboard.html")
        self.assertTrue(os.path.isfile(md_path))
        self.assertTrue(os.path.isfile(html_path))
        self.assertEqual(out, read(md_path))
        self.assertIn("# Factory — 2026-12-17T10:00:00Z", out)
        self.assertIn("Idle.", out)
        for heading in ("## Needs you", "## Running", "## Waiting on others", "## Epics", "## Recently done"):
            self.assertNotIn(heading, out)

        html_doc = read(html_path)
        self.assertIn("<svg", html_doc)
        self.assertIn("PLAN", html_doc)
        self.assertIn("BUILD &amp; VERIFY", html_doc)
        self.assertIn("SHIP", html_doc)
        self.assertIsNone(re.search(r"https?://", html_doc))

        jcode, jout, jerr = self.dash("--json", "--now", "2026-12-17T10:00:00Z")
        self.assertEqual(jcode, 0, jout + jerr)
        jdoc = json.loads(jout)
        self.assertEqual(jdoc["resumable"], [])
        self.assertEqual(jdoc["kpis"]["needs_you"], 0)

    def test_multi_run_fixture_markdown_lattice_svg_resumable_and_xss_safety(self):
        now_iso = "2026-12-17T12:00:00Z"
        write(os.path.join(self.fhome, "config.json"), json.dumps({
            "profile": "discovered",
            "front_door": "/factory",
            "budget": {"max_cost_usd": 5.0, "max_agent_spawns": 60, "max_wall_minutes": 240, "max_rounds": 5},
            "pending_questions": [{"key": "default_project", "question": "Pick default project",
                                   "resume": "/factory config default project CORE"}],
        }))
        write(os.path.join(self.fhome, "profile.md"), (
            "# Profile: discovered\n"
            "generated: 2026-12-10T00:00:00Z  by: /factory  harness: cursor\n\n"
            "## Gaps\n"
            "- obs: none -> deploy-sentinel skipped\n"
        ))
        write(os.path.join(self.fhome, "_heartbeat.json"), json.dumps({
            "last_tick": "2026-12-17T11:55:00Z",
            "loop": "started",
            "last_view": "2026-12-16T00:00:00Z",
        }))
        write(os.path.join(self.fhome, "_lessons", "INDEX.md"), (
            "# Lessons index\nupdated: 2026-12-17T11:00:00Z\n\n"
            "## Applied\n"
            "- 2026-12-17 burn_in_runs: 6 — flake caught on third pass\n"
        ))
        write(os.path.join(self.fhome, "_epics", "EP-1", "status.json"), json.dumps({
            "key": "EP-1", "mode": "epic", "stage": "dispatching",
            "ticket": {"summary": "Queue rollout"},
        }))
        write(os.path.join(self.fhome, "_epics", "EP-1", "graph.json"), json.dumps({
            "epic": "EP-1",
            "nodes": [
                {"key": "DONE-2", "status": "done", "ready": False, "gate_on_ready": False},
                {"key": "CORE-7", "status": "open", "ready": True, "gate_on_ready": False},
                {"key": "EP-3", "status": "open", "ready": True, "gate_on_ready": False},
                {"key": "EP-4", "status": "open", "ready": False, "gate_on_ready": False},
                {"key": "EP-5", "status": "open", "ready": True, "gate_on_ready": True},
            ],
        }))

        # Run 1 (UP-41): escalated + malicious XSS summary + rebased USD & subsession spawns + ledger + spec
        xss_summary = 'Fix upload </script><img src=x onerror=alert(1)> & retry'
        up_dir = os.path.join(self.fhome, "UP-41")
        write(os.path.join(up_dir, "status.json"), json.dumps({
            "key": "UP-41",
            "mode": "code",
            "stage": "escalated",
            "round": 3,
            "lane": "fix",
            "ticket": {"summary": xss_summary, "size": "M"},
            "costs": {
                "spawns": 18,
                "wall_minutes": 75,
                "cost_usd": 3.40,
                "baseline_spawns": 12,
                "baseline_wall_minutes": 50,
                "baseline_cost_usd": 2.15,
                "baseline_rounds": 2,
                "by_isolation": {"subagent": 4, "subsession": 14, "same-session": 1},
            },
            "instructions": [],
            "history": [{"ts": "2026-12-17T11:30:00Z", "event": "escalated"}],
        }))
        write(os.path.join(up_dir, "spec.md"), SPEC)
        write(os.path.join(up_dir, "escalation.md"), (
            "# Escalation: UP-41\n\n## Why\nC2 failed twice.\n\n"
            "## Unblocking question\nShould empty upload return exit 2 or 0?\n"
        ))
        write(os.path.join(up_dir, "verification", "ledger.json"), json.dumps({
            "c2-empty-upload": {"claim": "C2", "rounds": [2, 3], "status": "open", "ticket": None},
        }))

        # Run 2 (CORE-7): spec with waves.json (P1 done, P2 & P3 ready in wave 1) and rigor: "strict"
        core_dir = os.path.join(self.fhome, "CORE-7")
        write(os.path.join(core_dir, "status.json"), json.dumps({
            "key": "CORE-7",
            "mode": "code",
            "rigor": "strict",
            "stage": "spec",
            "round": 1,
            "lane": None,
            "ticket": {"summary": "Core wave refactor", "size": "L"},
            "costs": {"spawns": 5, "wall_minutes": 18, "cost_usd": 0.95,
                      "by_isolation": {"subagent": 2, "subsession": 3, "same-session": 0}},
            "history": [{"ts": "2026-12-17T11:40:00Z", "event": "spec start round=1"}],
        }))
        write(os.path.join(core_dir, "spec.md"), SPEC)
        write(os.path.join(core_dir, "waves.json"), json.dumps({
            "max_files_per_package": 15,
            "packages": [
                {"id": "P1", "title": "Base", "parallel_group": 0, "depends_on": [],
                 "status": "done", "files": ["src/base.py"], "claims": ["C1"]},
                {"id": "P2", "title": "API", "parallel_group": 1, "depends_on": ["P1"],
                 "status": "pending", "files": ["src/api.py"], "claims": ["C2"]},
                {"id": "P3", "title": "CLI", "parallel_group": 1, "depends_on": ["P1"],
                 "status": "pending", "files": ["src/cli.py"], "claims": ["C5"]},
            ],
        }))

        # Run 3 (UI-19): nurse with slices.json (S1 merged #101, S2 open #102 with @ui-team), sanity MATCH
        ui_dir = os.path.join(self.fhome, "UI-19")
        write(os.path.join(ui_dir, "status.json"), json.dumps({
            "key": "UI-19",
            "mode": "code",
            "stage": "nurse",
            "round": 1,
            "branch": {"name": "feat-ui-19-s2", "pushed_sha": "abc12345"},
            "pr": {"number": 102, "draft": False, "ready_at": "2026-12-17T11:00:00Z", "merged_sha": None},
            "nurse": {"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
            "sanity": {"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-12-17T11:05:00Z"},
            "review": {"open_items": 0, "approvals": 0, "required_approvals": 1},
            "gates": ["merge"],
            "costs": {"spawns": 7, "wall_minutes": 30, "cost_usd": 1.10},
            "history": [{"ts": "2026-12-17T11:10:00Z", "event": "nurse pass"}],
        }))
        write(os.path.join(ui_dir, "nurse", "log.md"), "2026-12-17T11:10:00Z pass=2 head=abc12345 green\n")
        write(os.path.join(ui_dir, "slices.json"), json.dumps({
            "source_branch": "feat-ui-19",
            "base": "main",
            "slices": [
                {"id": "S1", "title": "Core", "branch": "feat-ui-19-s1", "base_branch": "main",
                 "pr_number": 101, "state": "merged", "owners": ["@core-team"], "reviewers": ["@core-team"],
                 "files": ["src/core.py"]},
                {"id": "S2", "title": "UI", "branch": "feat-ui-19-s2", "base_branch": "feat-ui-19-s1",
                 "pr_number": 102, "state": "open", "owners": ["@ui-team"], "reviewers": ["@ui-team"],
                 "files": ["ui/view.tsx"]},
            ],
        }))

        # Run 4 (DONE-2): done (even with old lock, done is never resumable) + PARK-3 with expired lock > 2h
        done_dir = os.path.join(self.fhome, "DONE-2")
        write(os.path.join(done_dir, "status.json"), json.dumps({
            "key": "DONE-2",
            "mode": "code",
            "stage": "done",
            "round": 2,
            "pr": {"number": 88, "draft": False, "merged_sha": "deadbeef"},
            "sentinel": {"passes": 3},
            "lock": {"owner": "old-worker", "since": "2026-12-17T06:00:00Z"},
            "costs": {"spawns": 9, "wall_minutes": 42, "cost_usd": 1.50},
            "history": [{"ts": "2026-12-17T09:00:00Z", "event": "transition learn -> done"}],
        }))
        write(os.path.join(done_dir, "verification", "soak.json"), json.dumps({
            "wait_minutes": 60, "started_at": "2026-12-17T07:30:00Z", "settled": True, "settled_at": "2026-12-17T08:30:00Z",
        }))

        park_dir = os.path.join(self.fhome, "PARK-3")
        write(os.path.join(park_dir, "status.json"), json.dumps({
            "key": "PARK-3",
            "mode": "code",
            "stage": "prepare",
            "round": 1,
            "ticket": {"summary": "Stalled worker run", "size": "S"},
            "lock": {"owner": "host-1:999", "since": "2026-12-17T08:00:00Z"},
            "costs": {"spawns": 1, "wall_minutes": 5, "cost_usd": 0.10},
            "history": [{"ts": "2026-12-17T08:00:00Z", "event": "created"}],
        }))

        code, md_out, err = self.dash("--now", now_iso)
        self.assertEqual(code, 0, md_out + err)

        # Verify section ordering: Needs you comes first!
        needs_pos = md_out.index("## Needs you")
        running_pos = md_out.index("## Running")
        waiting_pos = md_out.index("## Waiting on others")
        epics_pos = md_out.index("## Epics")
        done_pos = md_out.index("## Recently done")
        self.assertLess(needs_pos, running_pos)
        self.assertLess(running_pos, waiting_pos)
        self.assertLess(waiting_pos, epics_pos)
        self.assertLess(epics_pos, done_pos)

        # UP-41 under Needs you with question & exact copyable resume command
        self.assertIn("| UP-41 | escalated | Should empty upload return exit 2 or 0? | `/factory UP-41 \"<answer>\" && /factory UP-41 go` |", md_out)
        # CORE-7 under Running with strict rigor and wave summary
        self.assertIn("| CORE-7 | code | strict | spec | 1 | waves 1/3 done (ready: P2,P3) |", md_out)
        # UI-19 under Waiting on others with S1/S2 stack, MATCH sanity, and @ui-team
        self.assertIn("| UI-19 | S1:#101(merged), S2:#102(open) | green | MATCH | 0 open, @core-team @ui-team | 0/1 |", md_out)
        # Epics, Gaps, Learned, Recently done
        self.assertIn("| EP-1 | 1 | 1 | 1 | 1 | 1 |", md_out)
        self.assertIn("obs: none -> deploy-sentinel skipped", md_out)
        self.assertIn("burn_in_runs: 6", md_out)
        self.assertIn("| DONE-2 |", md_out)

        # HTML assertions: self-contained, sheared plates, wave nodes, slice lanes, budget bars, XSS escaping
        html_doc = read(os.path.join(self.fhome, "_dashboard.html"))
        self.assertIn("<svg", html_doc)
        self.assertIn("PLAN", html_doc)
        self.assertIn("BUILD &amp; VERIFY", html_doc)
        self.assertIn("SHIP", html_doc)
        self.assertIn('data-node="wave:P1"', html_doc)
        self.assertIn('data-node="wave:P2"', html_doc)
        self.assertIn('data-node="wave:P3"', html_doc)
        self.assertIn('data-node="slice:S1"', html_doc)
        self.assertIn('data-node="slice:S2"', html_doc)
        self.assertIn("rebased window", html_doc)
        self.assertIn("subsession 14", html_doc)
        self.assertIn("Copy Resume Command", html_doc)
        self.assertIsNone(re.search(r"https?://", html_doc))
        self.assertNotIn("</script><img", html_doc)

        m_script = re.search(
            r'<script id="factory-lattice-data" type="application/json">(.*?)</script>',
            html_doc,
            re.S,
        )
        self.assertIsNotNone(m_script)
        raw_payload = m_script.group(1)
        self.assertIn("\\u003c/script\\u003e\\u003cimg src=x onerror=alert(1)\\u003e", raw_payload)
        parsed_payload = json.loads(raw_payload)
        up_payload = next(r for r in parsed_payload["runs"] if r["key"] == "UP-41")
        self.assertEqual(up_payload["summary"], xss_summary)
        self.assertEqual(up_payload["costs"]["cost_usd"], 1.25)
        self.assertEqual(up_payload["costs"]["lifetime_cost_usd"], 3.40)

        # --json resumable check: PARK-3 (expired lock) is resumable; DONE-2 and unanswered UP-41 are not
        jcode, jout, jerr = self.dash("--json", "--now", now_iso)
        self.assertEqual(jcode, 0, jout + jerr)
        jdoc = json.loads(jout)
        self.assertEqual([x["key"] for x in jdoc["resumable"]], ["PARK-3"])

        # Answering UP-41 makes UP-41 resumable too, and granting UI-19 approval moves UI-19 to Needs you (gate merge)!
        up_status = json.loads(read(os.path.join(up_dir, "status.json")))
        up_status["instructions"].append("answer: return exit 2")
        write(os.path.join(up_dir, "status.json"), json.dumps(up_status))

        ui_status = json.loads(read(os.path.join(ui_dir, "status.json")))
        ui_status["review"]["approvals"] = 1
        write(os.path.join(ui_dir, "status.json"), json.dumps(ui_status))

        jcode2, jout2, jerr2 = self.dash("--json", "--now", now_iso)
        self.assertEqual(jcode2, 0, jout2 + jerr2)
        jdoc2 = json.loads(jout2)
        self.assertEqual(sorted(x["key"] for x in jdoc2["resumable"]), ["PARK-3", "UP-41"])
        self.assertIn("UI-19", [x["key"] for x in jdoc2["needs_you"]])
        ui_need = next(x for x in jdoc2["needs_you"] if x["key"] == "UI-19")
        self.assertEqual((ui_need["waiting_on"], ui_need["resume_cmd"]), ("gate merge", "/factory UI-19 go"))


class DashboardDecisionsTest(unittest.TestCase):
    """What the dashboard shows of decisions and pending questions, and its watch mode."""

    def setUp(self):
        self.fhome = tempfile.mkdtemp(prefix="factory-dashdec-")
        self.addCleanup(shutil.rmtree, self.fhome, ignore_errors=True)

    def config(self, *pending):
        write(os.path.join(self.fhome, "config.json"), json.dumps({"front_door": "/factory", "pending_questions": list(pending)}))

    def run_home(self, key, **fields):
        st = {"key": key, "mode": "code", "stage": "spec", "round": 1, "ticket": {"summary": "s", "size": "S"}}
        st.update(fields)
        write(os.path.join(self.fhome, key, "status.json"), json.dumps(st))
        return os.path.join(self.fhome, key)

    def show(self):
        """(json summary, markdown, html)"""
        code, out, err = run_script("dashboard.py", "--home", self.fhome, "--json")
        self.assertEqual(code, 0, err)
        return json.loads(out), read(os.path.join(self.fhome, "_dashboard.md")), read(os.path.join(self.fhome, "_dashboard.html"))

    def test_both_old_shapes_with_a_default_are_defaults_and_not_needs_you(self):
        self.config(
            {"id": "notify.chat", "ts": "2026-12-17T10:00:00Z", "question": "Send DMs?", "options": ["yes", "no"], "default_taken": "yes"},
            {"key": "auto_merge", "question": "Allow unattended merge? Default taken: no, the merge gate stays.",
             "resume": "/factory config auto merge <yes|no>"},
            {"key": "rigor", "ts": "2026-12-17T10:00:00Z", "question": "How strict?", "options": ["auto", "strict", "light"],
             "default_taken": "auto", "change": "/factory config rigor <strict|light>"})
        out, md, page = self.show()
        self.assertEqual((out["needs_you"], out["kpis"]["needs_you"]), ([], 0))
        self.assertNotIn("## Needs you", md)
        self.assertEqual([(d["ref"], d["question"], d["choice"], d["mark"], d["change"]) for d in out["home_decisions"]], [
            ("notify.chat", "Send DMs?", "yes", "default", "/factory config notify.chat no"),
            ("auto_merge", "Allow unattended merge?", "no", "default", "/factory config auto merge yes"),
            ("rigor", "How strict?", "auto", "default", "/factory config rigor <strict|light>")])
        self.assertEqual(out["home_decisions"][1]["why"], "the merge gate stays")
        self.assertIn("| factory | default | Send DMs? yes | `/factory config notify.chat no` |", md)
        self.assertIn("Factory defaults", page)

    def test_a_question_without_a_default_blocks_in_every_shape(self):
        self.config({"key": "default_project", "question": "Which project?", "options": ["A", "B"], "default_taken": None},
                    {"id": "repo", "question": "Which repo? Default taken: none", "options": []},
                    "Who reviews?", {"key": "empty"}, 7, None)
        out, _, _ = self.show()
        self.assertEqual([(n["key"], n["question"], n["resume_cmd"]) for n in out["needs_you"]], [
            ("default_project", "Which project?", "/factory config default_project <A|B>"),
            ("repo", "Which repo?", "/factory config repo <value>"),
            ("config", "Who reviews?", "/factory config <answer>"),
            ("config", "7", "/factory config <answer>")])
        self.assertEqual(out["home_decisions"], [])

    def test_a_logged_config_decision_replaces_the_pending_default(self):
        self.config({"key": "auto_merge", "question": "Merge alone?", "options": ["no", "yes"], "default_taken": "no"})
        decisions.append(self.fhome, "config", "default", "Merge alone?", "no", ref="auto_merge")
        decisions.append(self.fhome, "config", "human", "Merge alone?", "yes", ref="auto_merge", supersedes="D1")
        out, md, _ = self.show()
        self.assertEqual([(d["id"], d["superseded_by"], d["change"]) for d in out["home_decisions"]], [("D1", "D2", None), ("D2", None, None)])
        self.assertNotIn("## Defaults and assumptions", md)

    def test_a_run_shows_marks_changes_and_superseded_decisions_by_stage(self):
        run = self.run_home("T-1")
        write(os.path.join(run, "waves.json"), json.dumps({"packages": [{"id": "P1", "files": ["a"], "parallel_group": 0}]}))
        decisions.append(run, "prepare", "agent", "In flight?", "finish", role="decomposer", assumed=True, round_n=1)
        decisions.append(run, "spec", "default", "Batch?", "100", round_n=1, ref="P1")
        decisions.append(run, "spec", "human", "Batch?", "500", round_n=1, ref="P1", supersedes="D2")
        decisions.log(run, "spec", "script", "What?", "not logged", role="decisions.py", topic="deviations", kind="gap", round_n=1)
        decisions.log(run, "spec", "script", "Asked", "asked", role="decisions.py", topic="design", kind="asked", round_n=1)
        out, md, page = self.show()
        rows = {d["id"]: d for d in out["runs"]["T-1"]["decisions"] if d["id"]}
        self.assertEqual(sorted(rows), ["D1", "D2", "D3", "D4"], "reminders are not shown")
        self.assertEqual([rows["D%d" % i]["mark"] for i in (1, 2, 3, 4)], ["assumption", "default", "", "gap"])
        self.assertEqual(rows["D1"]["change"], '/factory T-1 "D1: <what you want instead>"')
        self.assertIsNone(rows["D2"]["change"], "a superseded default offers nothing to change")
        self.assertEqual(rows["D3"]["nodes"], ["stage:spec", "wave:P1"])
        self.assertIn('| T-1 | assumption | In flight? finish | `/factory T-1 "D1: <what you want instead>"` |', md)
        self.assertIn("| T-1 | not logged | nothing logged on deviations in spec round 1 | – |", md)
        self.assertNotIn("Batch?", md)
        self.assertIn("superseded by D3", page)
        self.assertRegex(page, r'<li class="decision is-old m-default" data-stage="spec" data-review="0" data-nodes="stage:spec wave:P1">')

    def test_a_run_without_a_ledger_falls_back_to_its_other_files(self):
        run = self.run_home("OLD-1", instructions=["use exit 2"], history=[
            {"ts": "2026-12-17T10:00:00Z", "event": "light off: size M"}, {"ts": "2026-12-17T11:00:00Z", "event": "applied: use exit 2"}])
        write(os.path.join(run, "intake.md"), "# Intake\n\n## Assumptions\n- the CLI is the surface\n- none for the rest\n\n## Links\n- x\n")
        out, _, page = self.show()
        self.assertEqual([(d["question"], d["choice"], d["by"], d["mark"]) for d in out["runs"]["OLD-1"]["decisions"]], [
            ("Assumed at intake", "the CLI is the surface", "agent", "assumption"), ("Ticket size?", "S", "agent", ""),
            ("Light or full run?", "full", "script", ""), ("Instruction from a person", "use exit 2", "human", "")])
        self.assertTrue(all(d["derived"] for d in out["runs"]["OLD-1"]["decisions"]))
        self.assertIn("from status.json", page)
        self.assertFalse(os.path.exists(os.path.join(run, "decisions.jsonl")))
        write(os.path.join(run, "intake.md"), "## Assumptions\n- none taken at intake\n")
        self.assertNotIn("Assumed at intake", self.show()[2])

    def test_decision_text_cannot_break_out_of_the_page_or_its_script(self):
        run = self.run_home("X-1")
        evil = '</script><img src=x onerror=alert(1)>"\'&\u2028`|'
        decisions.append(run, "spec", "agent", evil, evil, role=evil, why=evil, alternatives=[evil], change=evil, assumed=True, ref=evil, round_n=1)
        with open(os.path.join(run, "decisions.jsonl"), "ab") as fh:
            fh.write(b'{"question": "a\\ud800b", "choice": "c\\ud800"}\n\xff\xfe broken\n')
        self.config({"key": evil, "question": evil, "default_taken": evil}, {"key": evil, "question": evil, "options": [evil]})
        _, _, page = self.show()
        self.assertNotIn("<img", page)
        self.assertEqual(page.count("</script>"), 3)
        payload = re.search(r'<script id="factory-lattice-data" type="application/json">(.*?)</script>', page, re.S).group(1)
        self.assertNotIn("\u2028", payload)
        self.assertIn("</script><img", json.loads(payload)["runs"][0]["decisions"][-2]["choice"])

    def test_the_page_names_no_outside_address_and_no_font_file(self):
        self.run_home("T-1")
        page = self.show()[2]
        self.assertIsNone(re.search(r"https?://|@font-face|@import|url\((?!#)", page))

    def sidecar(self):
        try:
            m = re.search(r'factoryRevision\("(\w+)", (\d+), [\d.]+, (true|false)\);\n$', read(os.path.join(self.fhome, "_dashboard.rev.js")))
        except FileNotFoundError:
            return None
        return m and (m.group(1), m.group(3))

    def wait(self, what, seconds=20):
        import time
        end = time.time() + seconds
        while time.time() < end:
            if what():
                return True
            time.sleep(0.1)
        return False

    def watcher(self, *args):
        p = subprocess.Popen([sys.executable, "-B", os.path.join(SCRIPTS, "dashboard.py"), "--home", self.fhome, "--watch", "0.2"] + list(args),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.communicate()))
        return p

    def test_the_revision_changes_with_the_state_and_not_with_the_time(self):
        self.run_home("T-1")
        self.show()
        first = self.sidecar()
        self.assertEqual(first[1], "false", "a single render does not claim to be live")
        self.assertIn('data-rev="%s" data-sidecar="_dashboard.rev.js"' % first[0], read(os.path.join(self.fhome, "_dashboard.html")))
        self.show()
        self.assertEqual(self.sidecar(), first)
        self.run_home("T-1", round=2)
        self.show()
        self.assertNotEqual(self.sidecar()[0], first[0])

    def test_watch_follows_the_state_without_touching_it_and_stops_on_interrupt(self):
        import signal
        run = self.run_home("T-1")
        write(os.path.join(self.fhome, "_heartbeat.json"), '{"last_view": "2026-12-17T10:00:00Z"}\n')
        p = self.watcher()
        self.assertTrue(self.wait(lambda: self.sidecar() and self.sidecar()[1] == "true"))
        first = self.sidecar()[0]
        status = os.path.join(run, "status.json")
        good = read(status)
        write(status, good[:20])
        self.assertFalse(self.wait(lambda: self.sidecar()[0] != first, 0.6), "a half-written file is waited for")
        self.assertIn("T-1", read(os.path.join(self.fhome, "_dashboard.md")))
        write(status, good.replace('"round": 1', '"round": 2'))
        self.assertTrue(self.wait(lambda: self.sidecar()[0] != first))
        second = self.watcher()
        self.assertEqual(second.wait(20), 0)
        self.assertIn("already being watched", second.stderr.read())
        self.show()
        self.assertTrue(self.wait(lambda: self.sidecar()[1] == "true", 2), "a single render leaves the watcher's sidecar alone")
        p.send_signal(signal.SIGINT)
        self.assertEqual(p.wait(20), 0)
        self.assertEqual(self.sidecar()[1], "false")
        self.assertEqual(sorted(os.listdir(run)), ["status.json"])

    def test_watch_does_not_count_as_a_view_and_ends_when_idle(self):
        self.run_home("T-1")
        hb = os.path.join(self.fhome, "_heartbeat.json")
        write(hb, '{"last_view": "2026-12-17T10:00:00Z", "last_tick": "x"}\n')
        p = self.watcher("--idle", "0.01")
        self.assertEqual(p.wait(20), 0)
        self.assertIn("nothing changed", p.stderr.read())
        self.assertEqual(read(hb), '{"last_view": "2026-12-17T10:00:00Z", "last_tick": "x"}\n')
        self.assertEqual(self.sidecar()[1], "false")

    def test_watch_refuses_options_that_do_not_go_with_it(self):
        for args in (("--watch", "--json"), ("--watch", "--tick"), ("--open",), ("--watch", "0"), ("--watch", "nan")):
            self.assertEqual(run_script("dashboard.py", "--home", self.fhome, *args)[0], 2, args)
        self.assertEqual(os.listdir(self.fhome), [])


class DashboardLiveServeAndAnalyticsTest(unittest.TestCase):
    def setUp(self):
        self.fhome = tempfile.mkdtemp(prefix="factory-servesse-")
        self.addCleanup(shutil.rmtree, self.fhome, ignore_errors=True)

    def test_analytics_extracts_active_wall_union_timeline_roles_rounds_and_persona_reports(self):
        import dashboard

        run_dir = os.path.join(self.fhome, "FIN-1")
        write(os.path.join(run_dir, "status.json"), json.dumps({
            "key": "FIN-1",
            "mode": "code",
            "stage": "verify",
            "round": 2,
            "ticket": {"summary": "Personal finance ledger", "size": "XL"},
            "costs": {"spawns": 4, "wall_minutes": 0},
        }))
        write(os.path.join(run_dir, "spec.md"), (
            "## Claims\n"
            "### C1: Startup honours PORT and DATA_DIR\n"
            "- type: functional\n- stakes: medium\n- origin: ticket (AC-1)\n- status: pass-r1\n\n"
            "### C2: Journal entries always balance to zero\n"
            "- type: functional\n- stakes: high\n- origin: ticket (AC-2)\n- status: open\n\n"
            "### C3: CSV import deduplicates disguised rows\n"
            "- type: security\n- stakes: high\n- origin: ticket (AC-3)\n- status: open\n\n"
            "### C4: Retired v0 endpoint\n"
            "- type: compat\n- stakes: low\n- origin: ticket (AC-4)\n- status: removed-r2\n"
        ))
        write(os.path.join(run_dir, "costs.json"), json.dumps([
            {"stage": "spec", "role": "builder:P1", "isolation": "subagent",
             "started": "2026-12-31T06:00:00Z", "ended": "2026-12-31T06:10:00Z"},
            {"stage": "spec", "role": "builder:P2", "isolation": "subagent",
             "started": "2026-12-31T06:00:00Z", "ended": "2026-12-31T06:12:00Z"},
            {"stage": "verify", "role": "verifier:attacker", "isolation": "subagent",
             "started": "2026-12-31T06:32:00Z", "ended": "2026-12-31T06:40:00Z"},
            {"stage": "verify", "role": "verifier:fuzzer", "isolation": "subagent",
             "started": "2026-12-31T06:32:00Z", "ended": "2026-12-31T06:42:00Z"},
        ]))
        write(os.path.join(run_dir, "run.log"), (
            "2026-12-31T06:12:00Z verify round 1 FINDINGS fail=2 loop=2 lane=spec\n"
            "2026-12-31T06:12:00Z checkpoint round=1 spawns=2/60 wall=12/120min round_wall=12/60min\n"
            "2026-12-31T06:32:00Z verify round 2 start\n"
        ))
        write(os.path.join(run_dir, "verification", "round-1.md"), (
            "# Verification round 1\nverdict: FINDINGS\n\n"
            "## Coverage\nclaims: 3  pass: 1  fail: 2  unverifiable: 0  attempts: 12  deferred: 0\n"
        ))
        write(os.path.join(run_dir, "verification", "round-2-attacker.md"), (
            "# Verification round 2 — FIN-1\nverdict: CLEAN\npersonas: attacker\n\n"
            "## Claims\n### C1 — PASS\n- held\n\n### C2 — PASS\n- held\n\n"
            "## Findings\nnone\n\n"
            "## Coverage\nclaims: 2  pass: 2  fail: 0  unverifiable: 0  attempts: 8  deferred: 0\n"
        ))
        write(os.path.join(run_dir, "verification", "round-2-fuzzer.md"), (
            "# Verification round 2 — FIN-1\nverdict: FINDINGS\npersonas: fuzzer\n\n"
            "## Claims\n### C2 — PASS\n- held\n\n### C3 — FAIL\n- broke on semicolon CSV\n\n"
            "## Findings\n### F-2-1 fingerprint: fp-csv-dup personas: fuzzer\n"
            "- claim: C3\n- severity: high\n- category: import\n- triage: loop\n"
            "- observed: semicolon CSV imported twice\n\n"
            "## Coverage\nclaims: 2  pass: 1  fail: 1  unverifiable: 0  attempts: 14  deferred: 0\n"
        ))

        code, _, err = run_script("dashboard.py", "--home", self.fhome, "--now", "2026-12-31T06:43:00Z")
        self.assertEqual(code, 0, err)
        page = read(os.path.join(self.fhome, "_dashboard.html"))
        payload = json.loads(re.search(
            r'<script id="factory-lattice-data" type="application/json">(.*?)</script>', page, re.S
        ).group(1))
        r = payload["runs"][0]
        an = r["analytics"]

        self.assertEqual(r["decision"]["action"], "run_verify")
        self.assertAlmostEqual(an["active_wall_min"], 22.0, delta=0.5)
        self.assertEqual(an["peak_concurrency"], 2)
        self.assertGreaterEqual(len(an["timeline"]), 10)
        self.assertEqual({e["role"] for e in an["role_efforts"]}, {"builder", "verifier"})
        self.assertEqual([rm["round"] for rm in an["rounds"]], [1, 2])
        self.assertEqual((an["rounds"][1]["pass_count"], an["rounds"][1]["fail_count"]), (2, 1))

        by_id = {c["id"]: c["status"] for c in r["claims"]}
        self.assertEqual((by_id["C1"], by_id["C2"], by_id["C3"]), ("pass-r1", "pass", "fail"))
        self.assertEqual([f["fingerprint"] for f in r["findings"]], ["fp-csv-dup"])

        # fingerprint() skips _tools/ and verification/wt-* while catching persona reports
        fp0 = dashboard.fingerprint(self.fhome)
        write(os.path.join(self.fhome, "_tools", "cnt.py"), "x = 1\n")
        write(os.path.join(run_dir, "verification", "wt-round-2-stranger", "server.py"), "y = 2\n")
        self.assertEqual(dashboard.fingerprint(self.fhome), fp0)
        write(os.path.join(run_dir, "verification", "round-2-stranger.md"), "# Verification round 2\nverdict: CLEAN\n")
        self.assertNotEqual(dashboard.fingerprint(self.fhome), fp0)

    def test_demo_mode_renders_rich_multi_run_fixtures_without_mutating_runs(self):
        code, out, err = run_script("dashboard.py", "--home", self.fhome, "--demo", "--json", "--now", "2026-12-31T04:00:00Z")
        self.assertEqual(code, 0, out + err)
        doc = json.loads(out)
        self.assertIn("RENDER-204", doc["runs"])
        self.assertIn("CORE-412", doc["runs"])
        self.assertIn("AUTH-89", doc["runs"])
        self.assertGreaterEqual(doc["kpis"]["needs_you"], 2)
        self.assertGreaterEqual(doc["kpis"]["running"], 2)
        self.assertFalse(os.path.exists(os.path.join(self.fhome, "RENDER-204")))

    def test_serve_streams_sse_snapshots_and_controls_over_loopback(self):
        import http.client
        import signal
        import time

        run_dir = os.path.join(self.fhome, "LIVE-1")
        write(os.path.join(run_dir, "status.json"), json.dumps({
            "key": "LIVE-1", "mode": "code", "stage": "spec", "round": 1,
            "ticket": {"summary": "Stream SSE state", "size": "M"},
            "costs": {"spawns": 1, "wall_minutes": 2, "cost_usd": 0.40},
        }))
        hb_path = os.path.join(self.fhome, "_heartbeat.json")
        write(hb_path, '{"last_view": "2026-12-17T10:00:00Z"}\n')

        proc = subprocess.Popen(
            [sys.executable, "-B", os.path.join(SCRIPTS, "dashboard.py"),
             "--home", self.fhome, "--serve", "--port", "0", "--poll-ms", "80"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.communicate()))

        port = None
        deadline = time.time() + 10.0
        while time.time() < deadline and port is None:
            line = proc.stderr.readline()
            m = re.search(r"127\.0\.0\.1:(\d+)", line)
            if m:
                port = int(m.group(1))
        self.assertIsNotNone(port, "server did not announce bound port on stderr")

        # 1. Root page serves HTML with live serve attributes
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("GET", "/")
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
        self.assertEqual(resp.status, 200)
        self.assertIn('data-serve="1"', body)
        self.assertIn("LIVE-1", body)

        # 2. SSE /events pushes initial snapshot and streams live file updates within ~300ms
        sse_conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(sse_conn.close)
        sse_conn.request("GET", "/events")
        sse_resp = sse_conn.getresponse()
        self.assertEqual(sse_resp.status, 200)

        def read_sse_event():
            data_lines = []
            while True:
                raw = sse_resp.fp.readline().decode("utf-8")
                if not raw or raw in ("\n", "\r\n"):
                    if data_lines:
                        return json.loads("".join(data_lines))
                    if not raw:
                        return None
                    continue
                if raw.startswith("data:"):
                    data_lines.append(raw[5:].strip())

        snap1 = read_sse_event()
        self.assertEqual(snap1["state"]["runs"][0]["costs"]["spawns"], 1)

        write(os.path.join(run_dir, "costs.json"), json.dumps([
            {"stage": "prepare", "role": "cartographer", "isolation": "subagent",
             "started": "2026-12-31T06:00:00Z", "ended": "2026-12-31T06:02:00Z", "cost_usd": 0.40},
            {"stage": "spec", "role": "builder", "isolation": "subagent",
             "started": "2026-12-31T06:02:00Z", "ended": "2026-12-31T06:08:00Z", "cost_usd": 1.10},
        ]))
        snap2 = read_sse_event()
        self.assertNotEqual(snap2["rev"], snap1["rev"])
        self.assertEqual(snap2["state"]["runs"][0]["costs"]["spawns"], 2)
        self.assertIn("costs.json", snap2.get("changed") or "")

        # 3. POST /api/control toggles demo fixtures without mutating disk
        ctrl_conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(ctrl_conn.close)
        ctrl_conn.request("POST", "/api/control", body=json.dumps({"action": "toggle_demo"}),
                          headers={"Content-Type": "application/json"})
        ctrl_resp = ctrl_conn.getresponse()
        ctrl_doc = json.loads(ctrl_resp.read().decode("utf-8"))
        self.assertEqual(ctrl_resp.status, 200)
        self.assertTrue(ctrl_doc["demo"])
        self.assertIn("RENDER-204", [r["key"] for r in ctrl_doc["state"]["runs"]])
        self.assertFalse(os.path.exists(os.path.join(self.fhome, "RENDER-204")))

        proc.send_signal(signal.SIGINT)
        self.assertEqual(proc.wait(10), 0)
        self.assertEqual(read(hb_path), '{"last_view": "2026-12-17T10:00:00Z"}\n')

    def serving(self):
        """A running --serve of the test home: (process, port)."""
        proc = subprocess.Popen([sys.executable, "-B", os.path.join(SCRIPTS, "dashboard.py"), "--home", self.fhome,
                                 "--serve", "--port", "0"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (proc.poll() is None and proc.kill(), proc.communicate()))
        m = re.search(r"127\.0\.0\.1:(\d+)", proc.stderr.readline())
        self.assertIsNotNone(m, "server did not announce its port")
        return proc, int(m.group(1))

    def test_serve_answers_only_this_machine_s_own_pages(self):
        import http.client
        _, port = self.serving()

        def status(method, path, **headers):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request(method, path, body="{}" if method == "POST" else None, headers=headers)
                return conn.getresponse().status
            finally:
                conn.close()
        here = "127.0.0.1:%d" % port
        for host in (here, "localhost:%d" % port, "LOCALHOST", "[::1]:%d" % port):
            self.assertEqual(status("GET", "/api/state", Host=host), 200, host)
        for host in ("evil.example", "evil.example:%d" % port, "127.0.0.1.evil.example", "localhost.evil.example", ""):
            for path in ("/", "/api/state", "/events"):
                self.assertEqual(status("GET", path, Host=host), 403, (host, path))
            self.assertEqual(status("POST", "/api/control", Host=host), 403, host)
        self.assertEqual(status("POST", "/api/control", Host=here, Origin="http://" + here), 200)
        for origin in ("http://evil.example", "null", "http://127.0.0.1:1"):
            self.assertEqual(status("POST", "/api/control", Host=here, Origin=origin), 403, origin)

    def test_serve_says_nothing_when_a_page_is_closed(self):
        import signal
        import socket
        import struct
        import time
        proc, port = self.serving()
        for sent in (b"", b"GET / HTTP/1.1\r\n", b"GET /events HTTP/1.1\r\nHost: localhost\r\n\r\n"):
            sock = socket.create_connection(("127.0.0.1", port), timeout=5)
            sock.sendall(sent)
            time.sleep(0.2)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))  # close with a reset
            sock.close()
        time.sleep(0.3)
        proc.send_signal(signal.SIGINT)
        self.assertEqual(proc.wait(10), 0)
        self.assertEqual(proc.stderr.read(), "dashboard.py: stopped\n")

    def test_the_demo_leaves_the_real_dashboard_alone(self):
        for name in ("_dashboard.html", "_dashboard.md"):
            write(os.path.join(self.fhome, name), "real")
        code, _, err = run_script("dashboard.py", "--home", self.fhome, "--demo")
        self.assertEqual(code, 0, err)
        for name in ("_dashboard.html", "_dashboard.md"):
            self.assertEqual(read(os.path.join(self.fhome, name)), "real")
        self.assertIn("RENDER-204", read(os.path.join(self.fhome, "_dashboard.demo.html")))

    def test_html_renders_7_themes_horizontal_blueprint_lattice_sparklines_and_telemetry_charts(self):
        code, _, err = run_script("dashboard.py", "--home", self.fhome, "--demo", "--now", "2026-12-31T04:00:00Z")
        self.assertEqual(code, 0, err)
        page = read(os.path.join(self.fhome, "_dashboard.demo.html"))

        # 7 theme presets in selector
        self.assertIn('id="theme-select"', page)
        for tid in ("obsidian-slate", "bamboo-forest", "tokyo-night", "catppuccin-mocha",
                    "nordic-frost", "drafting-vellum", "solarized-paper"):
            self.assertIn('value="%s"' % tid, page)

        # Horizontal 1160px 3-zone blueprint lattice + claim progress bar + round dots + frontier comet
        self.assertRegex(page, r'viewBox="0 0 1160 (?:192|244)"')
        self.assertIn('class="claim-prog"', page)
        self.assertIn('class="round-dot ', page)
        self.assertIn('class="comet"', page)

        # 4 stat-card sparklines + 3 telemetry chart SVGs
        self.assertGreaterEqual(page.count('class="spark-svg"'), 4)
        for chart_id, heading in (("activity", "Agent activity"), ("convergence", "Round convergence"), ("roles", "Effort by role")):
            self.assertIn('data-chart="%s"' % chart_id, page)
            self.assertIn(heading, page)

        # Self-containment & script tag invariants stay strict
        self.assertEqual(page.count("</script>"), 3)
        self.assertIsNone(re.search(r"https?://|@font-face|@import|url\((?!#)", page))


class AuditEdgeCaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-audit-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.fhome = os.path.join(self.tmp, "fhome")
        self.run_dir = os.path.join(self.fhome, "AUD-1")
        os.makedirs(self.run_dir, exist_ok=True)

    def test_python38_stdlib_ast_compatibility_across_all_scripts_and_tests(self):
        import ast
        import glob

        py_files = sorted(
            glob.glob(os.path.join(ROOT, "skills", "*", "scripts", "*.py"))
            + glob.glob(os.path.join(ROOT, "tests", "*.py"))
        )
        self.assertGreaterEqual(len(py_files), 12)
        self.assertIn("pain_points.py", {os.path.basename(p) for p in py_files})
        banned_attrs = {"removeprefix", "removesuffix", "fromisoformat", "is_relative_to", "readlink", "bit_count"}
        generic_builtins = {"list", "dict", "tuple", "set", "frozenset", "type"}
        banned_modules = {"zoneinfo", "graphlib", "tomllib"}

        for path in py_files:
            src = read(path)
            tree = ast.parse(src, filename=path)
            has_future_annot = any(
                isinstance(n, ast.ImportFrom) and n.module == "__future__"
                and any(a.name == "annotations" for a in n.names)
                for n in tree.body
            )
            for node in ast.walk(tree):
                if hasattr(ast, "Match"):
                    self.assertNotIsInstance(node, ast.Match, "%s:%d uses Python 3.10 match/case" % (path, getattr(node, "lineno", 0)))
                if isinstance(node, ast.Attribute):
                    self.assertNotIn(node.attr, banned_attrs, "%s:%d uses .%s" % (path, node.lineno, node.attr))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "zip":
                    self.assertFalse(any(kw.arg == "strict" for kw in node.keywords),
                                     "%s:%d uses zip(strict=...)" % (path, node.lineno))
                if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
                    if node.value.id in generic_builtins and not has_future_annot:
                        self.fail("%s:%d subscripts %s without __future__.annotations" % (path, node.lineno, node.value.id))
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    mods = [node.module] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
                    for m in mods:
                        if m:
                            self.assertNotIn(m.split(".")[0], banned_modules, "%s:%d imports %s" % (path, node.lineno, m))

    def test_thinness_empty_file_code_blocks_with_question_marks_and_multiline_answers(self):
        empty = os.path.join(self.tmp, "empty.md")
        write(empty, "")
        c0, out0, err0 = run_script("thinness.py", "--original", empty)
        self.assertEqual(c0, 0, out0 + err0)
        d0 = json.loads(out0)
        self.assertFalse(d0["ready"])
        self.assertEqual(d0["blocking_failed"], ["T1", "T2"])
        self.assertTrue(d0["checks"]["T5"]["passed"])

        # Fenced code blocks and inline backticks with `?`, `or`, `maybe` must NOT trigger T5 decision!
        code_bug = os.path.join(self.tmp, "code-bug.md")
        write(
            code_bug,
            "# Fix optional chaining crash in src/parser.ts\n\n"
            "Calling `node?.value` on `/api/items?limit=10` crashes with TypeError.\n\n"
            "```ts\n"
            "// maybe null?\n"
            "const out = cond ? left : right;\n"
            "```\n\n"
            "Observed: crashes with TypeError.\n"
            "Expected: returns null with 0 errors.\n",
        )
        c1, out1, err1 = run_script("thinness.py", "--original", code_bug)
        self.assertEqual(c1, 0, out1 + err1)
        d1 = json.loads(out1)
        self.assertTrue(d1["checks"]["T5"]["passed"], d1["checks"]["T5"])
        self.assertTrue(d1["ready"])

        # Multi-line A1 answer with wrapped bullets, prose + bullets, and fenced code comment `#` inside answer!
        tx = os.path.join(self.tmp, "multiline-tx.md")
        write(
            tx,
            "Q1: What are the exact criteria?\n"
            "A1: Callers can query `/api/items` with 0 errors:\n"
            "```sh\n"
            "# sample invocation\n"
            "curl /api/items?limit=10\n"
            "```\n"
            "- Requests over 100 items through `src/parser.ts`\n"
            "  are rejected with HTTP 400.\n"
            "- Empty payloads\n"
            "  return HTTP 204 in under 50ms.\n",
        )
        c2, out2, err2 = run_script("thinness.py", "--original", empty, "--transcript", tx)
        self.assertEqual(c2, 0, out2 + err2)
        d2 = json.loads(out2)
        self.assertTrue(d2["ready"], d2)
        self.assertGreaterEqual(d2["ac_count"], 3)

    def test_clock_fix_lane_burst_to_verify_and_round_5_to_10_rebase_math_and_timezones(self):
        import contextlib
        import io
        import costs

        # 1. Fix-lane Round 2 burst: spec (lane=fix) -> verify clears lane to None,
        # and verify must NOT bounce back to run_spec demanding spec-critique.md / intent-gaps.md!
        write(os.path.join(self.fhome, "config.json"), json.dumps({
            "gates": ["spec", "merge"],
            "budget": {"max_rounds": 5},
        }))
        write(os.path.join(self.run_dir, "spec.md"), SPEC)
        write(os.path.join(self.run_dir, "build", "round-2", "builder-fix-1.md"), "# Fix\n\n## Decisions needed\n- none\n")
        write(os.path.join(self.run_dir, "build", "round-2", "summary.md"), "# Summary\noutcome: complete\n")
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "AUD-1",
            "mode": "code",
            "stage": "spec",
            "round": 2,
            "lane": "fix",
            "gates": ["spec", "merge"],
            "history": [
                {"ts": "2026-01-01T00:00:00Z", "event": "gate spec go"},
                {"ts": "2026-01-01T00:20:00Z", "event": "next_round 2 (fix): verify -> spec"},
            ],
        }))
        rc, bout, berr = run_script("clock.py", "burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T00:25:00Z")
        self.assertEqual(rc, 0, bout + berr)
        bdoc = json.loads(bout)
        self.assertEqual((bdoc["final_stage"], bdoc["stopped_on"]), ("verify", "run_verify"))

        # Also verify round_history_slice isolates Round 2 from Round 1's `gate spec go` across `next_round 2 (spec)`!
        write(os.path.join(self.run_dir, "build", "round-3", "intent-gaps.md"), "# Gaps\n")
        write(os.path.join(self.run_dir, "build", "round-3", "spec-critique.md"), "# Critique\n")
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "AUD-1",
            "mode": "code",
            "stage": "spec",
            "round": 3,
            "lane": "spec",
            "gates": ["spec"],
            "history": [
                {"ts": "2026-01-01T00:00:00Z", "event": "gate spec go"},
                {"ts": "2026-01-01T00:30:00Z", "event": "next_round 3 (spec): verify -> prepare"},
            ],
        }))
        _, g_out, _ = run_script("clock.py", "decide", "--run", self.run_dir)
        g_dec = json.loads(g_out)
        self.assertEqual((g_dec["action"], g_dec["gate"]), ("open_gate", "spec"))

        # 2. Exact Round 5 / rebase / Round 10 math between costs.py and clock.py!
        real_now = costs.now
        costs.now = lambda: "2026-01-01T01:00:00Z"
        try:
            write(os.path.join(self.run_dir, "run.log"), "2026-01-01T00:50:00Z spec start round=5")  # no trailing \n!
            write(os.path.join(self.run_dir, "status.json"), json.dumps({
                "key": "AUD-1", "mode": "code", "stage": "verify", "round": 5, "lane": "fix",
                "costs": {"spawns": 5, "wall_minutes": 10}, "history": [],
            }))
            write(os.path.join(self.run_dir, "build", "round-5", "builder-fix-1.md"), "# Fix\n\n## Decisions needed\n- none\n")
            write(os.path.join(self.run_dir, "build", "round-5", "summary.md"), "# Summary\noutcome: complete\n")
            write(os.path.join(self.run_dir, "verification", "round-5.md"),
                  "# Verification round 5 — AUD-1\nverdict: FINDINGS\nstarted: 2026-01-01T00:55:00Z  finished: 2026-01-01T00:59:00Z\n\n## Claims\n")

            # Round 5 checkpoint does NOT fail on rounds (5 <= 5), while clock.py decide DOES trip (5 >= 5 on FINDINGS)!
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cp5_rc = costs.main(["checkpoint", "--run", self.run_dir, "--round", "5"])
            self.assertEqual(cp5_rc, 0, buf.getvalue())
            # Confirm missing trailing newline on run.log was preserved cleanly on its own line!
            self.assertEqual(len(read(os.path.join(self.run_dir, "run.log")).splitlines()), 2)

            _, d5_out, _ = run_script("clock.py", "decide", "--run", self.run_dir)
            d5 = json.loads(d5_out)
            self.assertEqual((d5["action"], d5["valve_tripped"]), ("escalate", True))
            self.assertIn("max_rounds reached (5/5)", d5["blockers"])

            # Rebase at round 5 -> baseline_rounds = 5 -> rounds 6..10 can run; checkpoint --round 10 exits 0,
            # and if round 10 ends FINDINGS, clock.py decide trips at eff_rounds = 5 >= 5!
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(costs.main(["rebase", "--run", self.run_dir]), 0)
            st_reb = json.loads(read(os.path.join(self.run_dir, "status.json")))
            self.assertEqual(st_reb["costs"]["baseline_rounds"], 5)

            for rn in (6, 9):
                st_reb["round"] = rn
                write(os.path.join(self.run_dir, "status.json"), json.dumps(st_reb))
                write(os.path.join(self.run_dir, "build", "round-%d" % rn, "builder-fix-1.md"), "# Fix\n")
                write(os.path.join(self.run_dir, "build", "round-%d" % rn, "summary.md"), "# Summary\noutcome: complete\n")
                write(os.path.join(self.run_dir, "verification", "round-%d.md" % rn),
                      "# Verification round %d — AUD-1\nverdict: FINDINGS\nstarted: 2026-01-01T00:55:00Z  finished: 2026-01-01T00:59:00Z\n\n## Claims\n" % rn)
                _, dr_out, _ = run_script("clock.py", "decide", "--run", self.run_dir)
                self.assertEqual(json.loads(dr_out)["action"], "next_round")

            st_reb["round"] = 10
            write(os.path.join(self.run_dir, "status.json"), json.dumps(st_reb))
            write(os.path.join(self.run_dir, "build", "round-10", "builder-fix-1.md"), "# Fix\n")
            write(os.path.join(self.run_dir, "build", "round-10", "summary.md"), "# Summary\noutcome: complete\n")
            write(os.path.join(self.run_dir, "verification", "round-10.md"),
                  "# Verification round 10 — AUD-1\nverdict: FINDINGS\nstarted: 2026-01-01T00:55:00Z  finished: 2026-01-01T00:59:00Z\n\n## Claims\n")
            buf10 = io.StringIO()
            with contextlib.redirect_stdout(buf10):
                self.assertEqual(costs.main(["checkpoint", "--run", self.run_dir, "--round", "10"]), 0, buf10.getvalue())
            _, d10_out, _ = run_script("clock.py", "decide", "--run", self.run_dir)
            d10 = json.loads(d10_out)
            self.assertEqual((d10["action"], d10["valve_tripped"]), ("escalate", True))
            self.assertIn("max_rounds reached (5/5)", d10["blockers"])
        finally:
            costs.now = real_now

        # 3. Timezone offset + fractional-second timestamps in costs.minutes() and report.utc().
        self.assertAlmostEqual(
            costs.minutes({"started": "2026-12-10T04:00:00+11:00", "ended": "2026-12-09T17:15:00Z"}),
            15.0,
        )
        self.assertEqual(report.utc("2026-12-10T04:13:56.789+11:00"), "2026-12-09T17:13:56Z")

    def test_split_pr_df_replacement_renames_spaces_master_detached_and_waves_confinement(self):
        # 1. Master-branch repo with D/F replacement (`mod` -> `mod/sub.py` alongside `mod- sibling`),
        # renamed file, spaces in filename, root no-extension file, and detached HEAD apply!
        repo = os.path.join(self.tmp, "master-repo")
        os.makedirs(repo, exist_ok=True)
        git(repo, "init", "-q", "-b", "master")
        write(os.path.join(repo, ".github", "CODEOWNERS"), "/mod* @mod-owners\n/cli\\ dir/ @cli-owners\n/LICENSE @cli-owners\n")
        write(os.path.join(repo, "mod"), "legacy blob\n")
        write(os.path.join(repo, "old_entry.py"), "def run():\n    return 1\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "init master")

        git(repo, "checkout", "-q", "-b", "feat-edge")
        os.remove(os.path.join(repo, "mod"))
        write(os.path.join(repo, "mod", "sub.py"), "VAL = 2\n")
        write(os.path.join(repo, "mod-helper.py"), "H = 1\n")
        git(repo, "mv", "old_entry.py", "moved_entry.py")
        write(os.path.join(repo, "cli dir", "my cmd.py"), "print('ok')\n")
        write(os.path.join(repo, "LICENSE"), "MIT\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "edge changes")
        edge_tree = git_out(repo, "rev-parse", "HEAD^{tree}").strip()

        # Auto-detect `master` without passing `--base`, then apply from detached HEAD!
        plan_path = os.path.join(self.run_dir, "edge-plan.json")
        slices_path = os.path.join(self.run_dir, "edge-slices.json")
        pc, pout, perr = run_script("split_pr.py", "plan", "--repo", repo, "--out", plan_path)
        self.assertEqual(pc, 0, pout + perr)
        pdoc = json.loads(read(plan_path))
        self.assertEqual(pdoc["base"], "master")
        self.assertTrue(pdoc["needs_split"])
        # Confirm `mod` and `mod/sub.py` stayed paired in the same slice despite `mod-helper.py` sorting between them!
        mod_slices = [s["id"] for s in pdoc["slices"] if "mod" in s["files"] or "mod/sub.py" in s["files"]]
        self.assertEqual(len(mod_slices), 1, pdoc["slices"])

        git(repo, "checkout", "-q", "--detach", "HEAD")
        ac, aout, aerr = run_script(
            "split_pr.py", "apply", "--repo", repo, "--source-branch", "HEAD",
            "--plan", plan_path, "--out", slices_path,
        )
        self.assertEqual(ac, 0, aout + aerr)
        adoc = json.loads(aout)
        self.assertTrue(adoc["verified_identical"])
        self.assertEqual(git_out(repo, "rev-parse", adoc["tip_head"] + "^{tree}").strip(), edge_tree)

        # 2. waves.py: single-wave plan with Windows backslashes + outside-run worktree confinement + bracketed run_dir!
        bracket_run = os.path.join(self.fhome, "BRK-[1]")
        os.makedirs(bracket_run, exist_ok=True)
        raw_w = os.path.join(bracket_run, "waves.raw.json")
        out_w = os.path.join(bracket_run, "waves.json")
        write(raw_w, json.dumps([
            {"id": "P1", "parallel_group": 0, "files": ["core\\adder.py"], "claims": [], "status": "done", "branch": "ext-wave"},
        ]))
        wc, wout, werr = run_script("waves.py", "normalise", "--in", raw_w, "--out", out_w)
        self.assertEqual(wc, 0, wout + werr)
        self.assertEqual(json.loads(read(out_w))["packages"][0]["files"], ["core/adder.py"])

        outside_wt = os.path.join(self.tmp, "outside-dev-wt")
        inside_wt = os.path.join(bracket_run, "waves", "wt-P1")
        os.makedirs(os.path.dirname(inside_wt), exist_ok=True)
        git(repo, "worktree", "add", "-q", "-b", "ext-wave", outside_wt, "master")
        git(repo, "worktree", "add", "-q", "--detach", inside_wt, "master")
        cc, cout, cerr = run_script("waves.py", "cleanup-worktrees", "--run", bracket_run, "--repo", repo)
        self.assertEqual(cc, 0, cout + cerr)
        self.assertTrue(os.path.isdir(outside_wt), "worktree outside <RUN> must NEVER be deleted")
        self.assertFalse(os.path.exists(inside_wt), "worktree inside bracketed <RUN> must be cleaned up")

    def test_dashboard_resilience_on_partial_non_dict_fields_zero_soak_and_thinness_json(self):
        write(os.path.join(self.fhome, "config.json"), json.dumps({"sentinel": True, "pending_questions": ["Pick tracker?"]}))
        write(os.path.join(self.fhome, "_epics", "EP-BAD", "status.json"), "[]")
        write(os.path.join(self.fhome, "_factory", "shift.json"), json.dumps({"mode": "label", "tickets": None}))
        pdir = os.path.join(self.fhome, "PARTIAL-1")
        write(os.path.join(pdir, "status.json"), json.dumps({
            "key": "PARTIAL-1",
            "stage": "sentinel",
            "round": None,
            "branch": "feat-string-branch",
            "repo": "not-a-dict",
            "ticket": None,
            "pr": None,
            "nurse": None,
            "review": None,
            "sanity": None,
            "sentinel": {"live_at": "2026-12-17T01:00:00Z"},
            "overrides": [],
            "gaps": None,
            "lock": None,
            "costs": None,
            "history": None,
        }))
        write(os.path.join(pdir, "slices.json"), json.dumps([{"id": "S1", "branch": "b1", "state": "merged"}]))
        write(os.path.join(pdir, "verification", "soak.json"), json.dumps({
            "wait_minutes": 0, "started_at": "2026-12-17T01:00:00Z", "settled": False,
        }))
        write(os.path.join(pdir, "refine", "thinness.json"), json.dumps({
            "ready": True, "ac_count": 3, "blocking_failed": [],
        }))

        dc, dout, derr = run_script("dashboard.py", "--home", self.fhome, "--json", "--now", "2026-12-17T01:00:00Z")
        self.assertEqual(dc, 0, dout + derr)
        ddoc = json.loads(dout)
        self.assertEqual(ddoc["running"], ["PARTIAL-1"])
        self.assertTrue(os.path.isfile(os.path.join(self.fhome, "_dashboard.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.fhome, "_dashboard.html")))

    def test_waves_delete_recreate_add_delete_multi_round_and_filter_idempotency(self):
        # 1. Wave 0 P1 deletes old.py + adds temp_shim.py; P2 adds file with comma;
        # dependent Wave 1 P3 (seeded from P1+P2) recreates old.py and deletes temp_shim.py!
        repo = os.path.join(self.tmp, "del-rec-repo")
        os.makedirs(repo, exist_ok=True)
        git(repo, "init", "-q", "-b", "main")
        write(os.path.join(repo, "old.py"), "OLD = 1\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base with old.py")

        wrun = os.path.join(self.fhome, "WD-1")
        target = "feat-wd-1"
        write(os.path.join(wrun, "status.json"), json.dumps({
            "key": "WD-1", "mode": "code", "stage": "spec", "round": 1,
            "repo": {"path": repo, "base": "main"}, "branch": {"name": target},
        }))
        write(os.path.join(wrun, "waves.json"), json.dumps({
            "max_files_per_package": 15,
            "packages": [
                {"id": "P1", "title": "Drop old & add shim", "parallel_group": 0, "depends_on": [],
                 "files": ["old.py", "temp_shim.py", "core/a.py"], "claims": ["C1"], "status": "pending"},
                {"id": "P2", "title": "Comma path", "parallel_group": 0, "depends_on": [],
                 "files": ["cli/b,1.py"], "claims": ["C2"], "status": "pending"},
                {"id": "P3", "title": "Recreate old & drop shim", "parallel_group": 1, "depends_on": ["P1", "P2"],
                 "files": ["./old.py", "temp_shim.py", "app/c.py"], "claims": ["C3"], "status": "pending"},
            ],
        }))

        wt1 = os.path.join(wrun, "waves", "wt-P1")
        wt2 = os.path.join(wrun, "waves", "wt-P2")
        for pid, wt in (("P1", wt1), ("P2", wt2)):
            c, o, e = run_script("waves.py", "seed-wave", "--run", wrun, "--repo", repo, "--package", pid, "--worktree", wt)
            self.assertEqual(c, 0, o + e)

        git(wt1, "rm", "-q", "old.py")
        write(os.path.join(wt1, "temp_shim.py"), "SHIM = True\n")
        write(os.path.join(wt1, "core", "a.py"), "A = 1\n")
        git(wt1, "add", "-A")
        git(wt1, "commit", "-q", "-m", "P1 delete old + add shim")
        p1_sha = git_out(wt1, "rev-parse", "HEAD").strip()

        write(os.path.join(wt2, "cli", "b,1.py"), "B = 2\n")
        git(wt2, "add", "-A")
        git(wt2, "commit", "-q", "-m", "P2 add comma file")
        p2_sha = git_out(wt2, "rev-parse", "HEAD").strip()

        run_script("waves.py", "mark", "--run", wrun, "--package", "P1", "--status", "done", "--branch", target + "-wave-P1")
        run_script("waves.py", "mark", "--run", wrun, "--package", "P2", "--status", "done", "--branch", target + "-wave-P2")

        wt3 = os.path.join(wrun, "waves", "wt-P3")
        c3, o3, e3 = run_script("waves.py", "seed-wave", "--run", wrun, "--repo", repo, "--package", "P3", "--worktree", wt3)
        self.assertEqual(c3, 0, o3 + e3)
        self.assertFalse(os.path.exists(os.path.join(wt3, "old.py")))
        self.assertTrue(os.path.isfile(os.path.join(wt3, "temp_shim.py")))

        # Recreate old.py (even matching base content!) and delete temp_shim.py!
        write(os.path.join(wt3, "old.py"), "OLD = 1\n")
        git(wt3, "rm", "-q", "temp_shim.py")
        write(os.path.join(wt3, "app", "c.py"), "C = 3\n")
        git(wt3, "add", "-A")
        git(wt3, "commit", "-q", "-m", "P3 recreate old + delete shim")
        p3_sha = git_out(wt3, "rev-parse", "HEAD").strip()
        run_script("waves.py", "mark", "--run", wrun, "--package", "P3", "--status", "done", "--branch", target + "-wave-P3")

        # Verify index fallback handles delete->recreate, add->delete, and comma filenames identically!
        fb12, cf12, _, _ = waves.merge_commits_plumbing(repo, p1_sha, p2_sha, force_index_fallback=True)
        self.assertEqual(cf12, [])
        c12_sha = waves.commit_tree_plumbing(repo, fb12, [p1_sha, p2_sha], "m12")
        fb123, cf123, _, _ = waves.merge_commits_plumbing(repo, c12_sha, p3_sha, force_index_fallback=True)
        self.assertEqual(cf123, [])

        cc, cout, cerr = run_script("waves.py", "consolidate", "--run", wrun, "--repo", repo)
        self.assertEqual(cc, 0, cout + cerr)
        cons = json.loads(cout)
        self.assertEqual(git_out(repo, "rev-parse", cons["head_sha"] + "^{tree}").strip(), fb123)
        entries = waves.read_tree_entries(repo, fb123)
        self.assertIn("old.py", entries)
        self.assertNotIn("temp_shim.py", entries)
        self.assertIn("cli/b,1.py", entries)

        # Undeclared delete of temp_shim.py back to root_base MUST trigger silent_reversion (exit 2).
        wdoc = json.loads(read(os.path.join(wrun, "waves.json")))
        wdoc["packages"][2]["files"] = ["old.py", "app/c.py"]
        write(os.path.join(wrun, "waves.json"), json.dumps(wdoc))
        git(repo, "branch", "-D", target)
        rc_sr, out_sr, _ = run_script("waves.py", "consolidate", "--run", wrun, "--repo", repo)
        self.assertEqual(rc_sr, 2, out_sr)
        self.assertIn("temp_shim.py", json.loads(out_sr)["conflicting_files"])

        # Restore target at Round 1 consolidated_sha and verify Round 2 wave edits on top of it do NOT falsely revert!
        wdoc["packages"][2]["files"] = ["./old.py", "temp_shim.py", "app/c.py"]
        write(os.path.join(wrun, "waves.json"), json.dumps(wdoc))
        self.assertEqual(run_script("waves.py", "consolidate", "--run", wrun, "--repo", repo)[0], 0)
        # Round 2: P1 updates core/a.py and P2 updates cli/b,1.py starting from Round 1 consolidated_sha!
        wdoc2 = json.loads(read(os.path.join(wrun, "waves.json")))
        wdoc2["packages"][0]["status"] = "pending"
        wdoc2["packages"][1]["status"] = "pending"
        wdoc2["packages"][2]["status"] = "skipped"
        write(os.path.join(wrun, "waves.json"), json.dumps(wdoc2))
        wt1_r2 = os.path.join(wrun, "waves", "wt-P1")
        wt2_r2 = os.path.join(wrun, "waves", "wt-P2")
        self.assertEqual(run_script("waves.py", "seed-wave", "--run", wrun, "--repo", repo, "--package", "P1", "--worktree", wt1_r2)[0], 0)
        self.assertEqual(run_script("waves.py", "seed-wave", "--run", wrun, "--repo", repo, "--package", "P2", "--worktree", wt2_r2)[0], 0)
        write(os.path.join(wt1_r2, "core", "a.py"), "A = 2\n")
        git(wt1_r2, "add", "-A")
        git(wt1_r2, "commit", "-q", "-m", "R2 P1")
        write(os.path.join(wt2_r2, "cli", "b,1.py"), "B = 22\n")
        git(wt2_r2, "add", "-A")
        git(wt2_r2, "commit", "-q", "-m", "R2 P2")
        run_script("waves.py", "mark", "--run", wrun, "--package", "P1", "--status", "done")
        run_script("waves.py", "mark", "--run", wrun, "--package", "P2", "--status", "done")
        rc_r2, out_r2, err_r2 = run_script("waves.py", "consolidate", "--run", wrun, "--repo", repo, "--round", "2")
        self.assertEqual(rc_r2, 0, out_r2 + err_r2)
        self.assertEqual(git_out(repo, "show", "refs/heads/" + target + ":cli/b,1.py"), "B = 22\n")

        # 2. filter-findings: Spec-level findings, Windows/dot paths, "is pushed" stack safety, and 2-pass idempotency!
        write(os.path.join(wrun, "waves.json"), json.dumps({
            "max_files_per_package": 15,
            "packages": [
                {"id": "P1", "parallel_group": 0, "depends_on": [], "files": ["src/a.py"], "claims": [], "status": "running"},
                {"id": "P2", "parallel_group": 0, "depends_on": [], "files": ["src/b.py", "root_sib.py"], "claims": ["C2"], "status": "pending"},
            ],
        }))
        rep_md = os.path.join(wrun, "ver.md")
        write(rep_md, (
            "# Report\n## Findings\n"
            "### F-1-1  fingerprint: stack-push-bug\n"
            "- claim: C1\n- category: implementation-bug\n- severity: high\n"
            "- observed: When an item is pushed onto an empty stack, pop() returns None (see C:\\abs\\b.py:9).\n\n"
            "### F-1-2  fingerprint: win-sib-path\n"
            "- claim: C2\n- category: implementation-bug\n- severity: medium\n"
            "- observed: .\\src\\b.py:12 and ./root_sib.py reject valid input.\n\n"
            "## Spec-level findings\n"
            "### F-1-3  fingerprint: spec-c2-gap\n"
            "- claim: C2\n- category: spec-gap\n- severity: medium\n"
            "- observed: C2 bound is ambiguous.\n\n"
            "### F-1-4  fingerprint: pre-pr-noise\n"
            "- claim: spec\n- category: env\n- severity: low\n"
            "- observed: Local branch was not pushed to origin.\n\n"
            "## Filtered out of scope\n"
            "- F-0-prior: pre_pr_procedural (already filtered)\n\n"
            "## Coverage\nclaims: 2  pass: 1  fail: 1\n"
        ))
        # Pass 1 (without --pre-pr, stage is post-PR nurse): drops F-1-2 and F-1-3, keeps F-1-1 and F-1-4!
        write(os.path.join(wrun, "status.json"), json.dumps({
            "key": "WD-1", "mode": "code", "stage": "nurse", "round": 1, "pr": {"number": 9},
        }))
        fc1, fo1, fe1 = run_script("waves.py", "filter-findings", "--run", wrun, "--package", "P1", "--in", rep_md, "--out", rep_md)
        self.assertEqual(fc1, 0, fo1 + fe1)
        f1 = json.loads(fo1)
        self.assertEqual((f1["kept_count"], f1["dropped_count"]), (2, 2))
        self.assertEqual({d["id"] for d in f1["filtered_out_of_scope"]}, {"F-1-2", "F-1-3"})
        # Pass 2 (with --pre-pr): drops F-1-4, keeps F-1-1 (stack "is pushed" MUST NOT drop!), single audit section!
        fc2, fo2, fe2 = run_script("waves.py", "filter-findings", "--run", wrun, "--package", "P1", "--in", rep_md, "--out", rep_md, "--pre-pr")
        self.assertEqual(fc2, 0, fo2 + fe2)
        f2 = json.loads(fo2)
        self.assertEqual((f2["kept_count"], f2["dropped_count"]), (1, 1))
        self.assertEqual(f2["filtered_out_of_scope"][0]["id"], "F-1-4")
        after_p2 = read(rep_md)
        self.assertEqual(after_p2.count("## Filtered out of scope"), 1)
        self.assertIn("## Coverage\nclaims: 2  pass: 1  fail: 1\n", after_p2)
        self.assertIn("### F-1-1", after_p2)
        # Pass 3 (exact repeat): 100% byte-identical idempotency!
        fc3, fo3, _ = run_script("waves.py", "filter-findings", "--run", wrun, "--package", "P1", "--in", rep_md, "--out", rep_md, "--pre-pr")
        self.assertEqual((fc3, json.loads(fo3)["dropped_count"], read(rep_md)), (0, 0, after_p2))

    def test_dashboard_lists_running_wave_packages_when_none_is_ready(self):
        run = os.path.join(self.fhome, "WAVE-1")
        write(os.path.join(run, "status.json"), json.dumps({"key": "WAVE-1", "mode": "code", "stage": "spec", "round": 1}))
        for states, want in (
            (("done", "running", "running", "pending"), "waves 1/4 done (running: P2,P3)"),
            (("done", "running", "pending", "pending"), "waves 1/4 done (ready: P3)"),
        ):
            write(os.path.join(run, "waves.json"), json.dumps({"max_files_per_package": 15, "packages": [
                {"id": "P%d" % (i + 1), "parallel_group": 1 if i == 3 else 0,
                 "depends_on": ["P1", "P2", "P3"] if i == 3 else [],
                 "files": ["src/%d.py" % i], "claims": [], "status": st}
                for i, st in enumerate(states)
            ]}))
            code, out, err = run_script("dashboard.py", "--home", self.fhome, "--now", "2026-12-31T01:00:00Z")
            self.assertEqual(code, 0, out + err)
            self.assertIn(want, out)

    def test_pain_points_clock_and_dashboard_corrupt_state_and_slice_resync_edge_cases(self):
        # 1. pain_points.py resilience on corrupt sibling status.json, mixed/truncated costs.json, and non-UTF8 run.log!
        pp_home = os.path.join(self.tmp, "pp-corrupt-home")
        write(os.path.join(pp_home, "config.json"), json.dumps({"budget": {"max_cost_usd": 1.00}}))
        bad_sib = os.path.join(pp_home, "CORRUPT-SIB")
        os.makedirs(bad_sib, exist_ok=True)
        write(os.path.join(bad_sib, "status.json"), "{truncated json")
        with open(os.path.join(bad_sib, "run.log"), "wb") as bfh:
            bfh.write(b"2026-12-30T01:00:00Z spec \xff\xfe bad utf8\n")

        bad_types = os.path.join(pp_home, "BAD-ROUND")
        write(os.path.join(bad_types, "status.json"), json.dumps({"key": "BAD-ROUND", "round": "nan", "costs": {"spawns": "bad"}}))

        target_run = os.path.join(pp_home, "COST-OVER")
        write(os.path.join(target_run, "status.json"), json.dumps({"key": "COST-OVER", "stage": "learn", "round": 1}))
        # Mixed JSON array + JSONL + truncated trailing row in costs.json exceeding max_cost_usd ($1.30 > $1.00)!
        write(os.path.join(target_run, "costs.json"), (
            '[{"stage": "spec", "role": "builder", "cost_usd": 0.70}]\n'
            '{"stage": "verify", "role": "fuzzer", "cost_usd": 0.60}\n'
            '[{"stage": "verify", "role": "truncated", "cost_usd": 9.99\n'
        ))
        with open(os.path.join(target_run, "run.log"), "wb") as bfh:
            bfh.write(b"2026-12-30T01:00:00Z spec start round=1 \xff\n")

        nested_out = os.path.join(self.tmp, "nested", "dir", "pp.json")
        pc, pout, perr = run_script("pain_points.py", "--run", target_run, "--home", pp_home, "--out", nested_out)
        self.assertEqual(pc, 0, pout + perr)
        pdoc = json.loads(read(nested_out))
        self.assertFalse(os.path.exists(nested_out + ".tmp"))
        self.assertTrue(pdoc["should_run_retrospector"])
        self.assertIn("slow_or_over_budget_round", {s["category"] for s in pdoc["strong_signals"]})

        # 2. clock.py: S1 -> S2 resync clears merge_requested_at/head, merged_at, ci_pending & updates head;
        # gated S1 external merge heals to nurse; nurse.done=True overrides stale ci_pending/log pending!
        s_run = os.path.join(pp_home, "SLICE-EDGE")
        write(os.path.join(s_run, "slices.json"), json.dumps({
            "slices": [
                {"id": "S1", "branch": "b-s1", "base_branch": "main", "pr_number": 101, "state": "open", "head_sha": "1111aaaa"},
                {"id": "S2", "branch": "b-s2", "base_branch": "b-s1", "pr_number": 102, "state": "open", "head_sha": "2222bbbb"},
            ],
        }))
        write(os.path.join(s_run, "status.json"), json.dumps({
            "key": "SLICE-EDGE", "mode": "code", "stage": "gated", "pending_gate": "merge", "round": 1, "slice": "S1",
            "branch": {"name": "b-s1", "pushed_sha": "1111aaaa"},
            "pr": {
                "number": 101, "draft": False, "ready_at": "2026-01-01T01:00:00Z",
                "merged_sha": "9999eeee", "merge_requested_head": "1111aaaa", "merge_requested_at": "2026-01-01T01:05:00Z",
            },
            "nurse": {"done": True, "passes": 2, "last_head": "1111aaaa", "ci_pending": True},
        }))
        # Gated on S1 merge while S1 has merged_sha and S2 is still open -> advances to nurse (not stuck on gate)!
        _, dg_out, _ = run_script("clock.py", "decide", "--run", s_run, "--now", "2026-01-01T01:06:00Z")
        self.assertEqual((json.loads(dg_out)["action"], json.loads(dg_out)["next_stage"]), ("advance", "nurse"))

        pr101_f = os.path.join(self.tmp, "pr101-edge.json")
        write(pr101_f, json.dumps({
            "number": 101, "state": "MERGED", "mergedAt": "2026-01-01T01:05:30Z", "mergeCommit": {"oid": "9999eeee"},
        }))
        rc_rs, rs_out, rs_err = run_script("clock.py", "resync", "--run", s_run, "--pr-json", pr101_f, "--now", "2026-01-01T01:06:00Z")
        self.assertEqual(rc_rs, 0, rs_out + rs_err)
        st_s2 = json.loads(read(os.path.join(s_run, "status.json")))
        self.assertEqual((st_s2["stage"], st_s2["slice"], st_s2["pr"]["number"]), ("nurse", "S2", 102))
        self.assertIsNone(st_s2["pr"]["merge_requested_at"])
        self.assertIsNone(st_s2["pr"]["merge_requested_head"])
        self.assertNotIn("merged_at", st_s2["pr"])
        self.assertEqual(st_s2["branch"]["pushed_sha"], "2222bbbb")
        self.assertNotIn("ci_pending", st_s2["nurse"])

        # Confirm S2 at stage=merge does NOT see S1's merge_requested_at (returns merge, NOT wait_merge_queue)!
        st_s2["stage"] = "merge"
        st_s2["gates"] = []
        write(os.path.join(s_run, "slices.json"), json.dumps({
            "slices": [
                {"id": "S1", "branch": "b-s1", "base_branch": "main", "pr_number": 101, "state": "merged"},
                {"id": "S2", "branch": "b-s2", "base_branch": "main", "pr_number": 102, "state": "open", "head_sha": "2222bbbb"},
            ],
        }))
        write(os.path.join(s_run, "status.json"), json.dumps(st_s2))
        _, dm_out, _ = run_script("clock.py", "decide", "--run", s_run, "--now", "2026-01-01T01:07:00Z")
        self.assertEqual(json.loads(dm_out)["action"], "merge")

        # Verify is_ci_actively_pending returns False when nurse.done=True (even if ci_pending=True or log ended pending)
        # and when `new head` resets an older headless pending line!
        import clock
        write(os.path.join(s_run, "nurse", "log.md"), "2026-01-01T01:00:00Z pass=1 pending 2\n2026-01-01T01:02:00Z new head 2222bbb\n")
        self.assertFalse(clock.is_ci_actively_pending(s_run, {"nurse": {"done": False, "last_head": "2222bbbb"}}))
        write(os.path.join(s_run, "nurse", "log.md"), "2026-01-01T01:03:00Z pass=2 head=2222bbb pending 1\n")
        self.assertTrue(clock.is_ci_actively_pending(s_run, {"nurse": {"done": False, "last_head": "2222bbbb"}}))
        self.assertFalse(clock.is_ci_actively_pending(s_run, {"nurse": {"done": True, "ci_pending": True, "last_head": "2222bbbb"}}))

        # 3. dashboard.py: soak_minutes=0 matches clock.py `check`, malformed sentinel.stages / pain_points.json & </script>!
        d_home = os.path.join(self.tmp, "dash-edge")
        write(os.path.join(d_home, "config.json"), json.dumps({
            "sentinel": {
                "window_minutes": "bad",
                "environments": [
                    {"name": "dev", "soak_minutes": 0, "recheck_minutes": 0},
                    {"name": "prod", "soak_minutes": "bad", "recheck_minutes": "bad"},
                ],
            },
        }))
        d_run = os.path.join(d_home, "D-EDGE")
        write(os.path.join(d_run, "status.json"), json.dumps({
            "key": "D-EDGE", "stage": "incident", "round": "bad",
            "pr": {"number": 88, "merged_sha": "abc"},
            "sentinel": {
                "passes": "bad",
                "stages": {
                    "dev": {"live_at": "2026-12-30T01:00:00Z", "passes": "bad"},
                    "prod": {"soak_settled": True, "passes": []},
                    "extra": "not-a-dict",
                },
            },
        }))
        write(os.path.join(d_run, "pain_points.json"), json.dumps({
            "should_run_retrospector": True,
            "improvement_for": "</script><script>alert(9)</script>",
            "reason": "edge </script>",
            "strong_signals": ["not-a-dict", {"fingerprint": "pp-1", "category": "escalation"}],
            "summaries": ["not-a-dict", {"fingerprint": "pp-1", "category": "escalation", "signature": "sig </script>", "count": "bad"}],
        }))
        dc2, dout2, derr2 = run_script("dashboard.py", "--home", d_home, "--json", "--now", "2026-12-30T01:00:00Z")
        self.assertEqual(dc2, 0, dout2 + derr2)
        dj = json.loads(dout2)["runs"]["D-EDGE"]
        # soak_minutes=0 at live_at == now MUST be `dev: check` (not `dev: soak (120m)`), and active_env MUST be first unsettled `dev`!
        self.assertEqual(dj["rollout"]["active_env"], "dev")
        self.assertEqual(dj["rollout"]["summary"], "dev: check -> prod: healthy")
        self.assertEqual(dj["pain_points"]["strong_count"], 1)
        html_edge = read(os.path.join(d_home, "_dashboard.html"))
        self.assertNotIn("</script><script>", html_edge)
        self.assertIn("\\u003c/script\\u003e", html_edge)


class EndToEndPipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-e2e-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.fake_home = os.path.join(self.tmp, "fakehome")
        self.fhome = os.path.join(self.fake_home, ".factory")
        self.key = "E2E-1"
        self.run_dir = os.path.join(self.fhome, self.key)
        os.makedirs(self.run_dir, exist_ok=True)

    def cli(self, script_name, *args):
        env = os.environ.copy()
        env["HOME"] = self.fake_home
        env["FACTORY_HOME"] = self.fhome
        r = subprocess.run(
            [sys.executable, "-B", os.path.join(SCRIPTS, script_name)] + list(args),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, env=env,
        )
        return r.returncode, r.stdout, r.stderr

    def cli_json(self, script_name, *args):
        rc, out, err = self.cli(script_name, *args)
        self.assertEqual(rc, 0, "%s %r failed:\n%s\n%s" % (script_name, args, out, err))
        return json.loads(out)

    def review_reports(self, plan):
        """What the build reviewers the plan names leave behind when they found nothing."""
        for role in plan["review"]:
            path = os.path.join(self.run_dir, "build", "round-%d" % plan["round"], report.REVIEWS[role])
            if not os.path.exists(path):
                write(path, "# %s\nverdict: CLEAN\n" % role)

    def test_full_ten_script_pipeline_simulation(self):
        import datetime

        now_start = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        write(os.path.join(self.fhome, "config.json"), json.dumps({
            "profile": "discovered",
            "front_door": "/factory",
            "gates": ["merge"],
            "merge_stale_seconds": 900,
            "sentinel": {
                "window_minutes": 15,
                "recheck_minutes": 15,
                "environments": [
                    {"name": "staging", "soak_minutes": 10, "recheck_minutes": 15},
                    {"name": "prod", "soak_minutes": 20, "recheck_minutes": 15},
                ],
            },
            "budget": {
                "max_rounds": 5, "max_inner_passes": 3,
                "max_agent_spawns": 60, "max_wall_minutes": 240, "max_cost_usd": 1.00,
            },
        }))
        write(os.path.join(self.fhome, "profile.md"), (
            "# Profile: discovered\ngenerated: 2026-12-17T00:00:00Z  by: /factory  harness: cursor\n\n"
            "## Gaps\n- design: none -> UX reviewer skips design-system checks\n"
        ))

        # 1. thinness.py: thin brief fails T1 & T2, then 3-answer transcript makes ready=True (ac_count >= 3).
        intake_path = os.path.join(self.run_dir, "intake.md")
        write(intake_path, "# Brief\nmake sum safer\n\n## Acceptance criteria\n- AC-1: Sums valid ints (inferred)\n")
        t_before = self.cli_json("thinness.py", "--original", intake_path)
        self.assertFalse(t_before["ready"])
        self.assertEqual(t_before["blocking_failed"], ["T1", "T2"])

        tx_path = os.path.join(self.run_dir, "refine", "transcript.md")
        thin_out = os.path.join(self.run_dir, "refine", "thinness.json")
        write(
            tx_path,
            "Q1: Valid integer behaviour?\n"
            "A1: Running `python3 cli/sum_cli.py 2 3 4` prints `9` and exits 0.\n\n"
            "Q2: Non-integer handling?\n"
            "A2: Non-integer arguments like `abc` are rejected with exit 2.\n\n"
            "Q3: Unsafe characters?\n"
            "A3: Arguments containing shell metacharacters like `;id` are refused with exit 2.\n",
        )
        t_after = self.cli_json("thinness.py", "--original", intake_path, "--transcript", tx_path, "--out", thin_out)
        self.assertTrue(t_after["ready"])
        self.assertGreaterEqual(t_after["ac_count"], 3)

        # Seed real git repo + bare origin remote with .github/CODEOWNERS (@core-owners vs @cli-owners).
        origin = os.path.join(self.tmp, "origin.git")
        repo = os.path.join(self.fake_home, "work", "toy")
        os.makedirs(origin)
        os.makedirs(repo)
        git(origin, "init", "--bare", "-q")
        git(repo, "init", "-q", "-b", "main")
        git(repo, "remote", "add", "origin", origin)
        write(os.path.join(repo, ".gitignore"), "__pycache__/\n*.pyc\n")
        write(
            os.path.join(repo, ".github", "CODEOWNERS"),
            "/core/ @core-owners\n/cli/ @cli-owners\n/tests/test_adder.py @core-owners\n/tests/test_cli.py @cli-owners\n",
        )
        write(os.path.join(repo, "core", "__init__.py"), "")
        write(os.path.join(repo, "core", "adder.py"), "def add_ints(items):\n    return 0\n")
        write(os.path.join(repo, "cli", "__init__.py"), "")
        cli_init = (
            "#!/usr/bin/env python3\nimport os, sys\n"
            "sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
            "from core.adder import add_ints\nif __name__ == '__main__':\n    print(add_ints(sys.argv[1:]))\n"
        )
        write(os.path.join(repo, "cli", "sum_cli.py"), cli_init)
        os.chmod(os.path.join(repo, "cli", "sum_cli.py"), 0o755)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "initial skeleton")
        git(repo, "push", "-q", "-u", "origin", "main")
        base_sha = git_out(repo, "rev-parse", "HEAD").strip()

        # 2. spec.py: lint spec.md (C1 exhaustive functional, C2 negative, C3 security) and check ic-diff.
        ic_path = os.path.join(self.run_dir, "build", "round-1", "intent-checks.md")
        write(ic_path, "### IC-1: sums valid ints\n### IC-2: rejects words with exit 2\n### IC-3: refuses ;id with exit 2\n")
        write(os.path.join(self.run_dir, "intent", "checks-round-1.md"), read(ic_path))
        spec_path = os.path.join(self.run_dir, "spec.md")
        spec_md = (
            "# Spec: E2E-1\nround: 1\n\n## Scope\nSafe integer sum CLI.\n\n"
            "## How to run\n- setup: none\n- test: python3 -m unittest discover -s tests -q\n\n"
            "## Entry points\n- cli/sum_cli.py\n\n## Claims\n"
            "### C1: sums bounded integer lists\n- type: functional\n- verify: `python3 cli/sum_cli.py 2 3 4`\n"
            "- expect: prints 9 and exits 0\n- bounds: 0 to 5 integers in [-100, 100]; out: floats\n"
            "- check: test \"$(python3 cli/sum_cli.py)\" = 0 && test \"$(python3 cli/sum_cli.py 7)\" = 7"
            " && test \"$(python3 cli/sum_cli.py -2 5 6)\" = 9\n"
            "- cover: exhaustive (3 cases: empty, single, signed multi-arg)\n"
            "- source: AC-1, intent-check IC-1\n- status: built\n\n"
            "### C2: rejects non-integer words\n- type: negative\n- verify: `python3 cli/sum_cli.py abc`\n"
            "- expect: exits 2 on non-integer token\n- bounds: alphabetic strings; out: none\n"
            "- check: python3 -c 'import subprocess,sys; r=subprocess.run([sys.executable,\"cli/sum_cli.py\",\"abc\"]);"
            " sys.exit(0 if r.returncode != 0 else 1)'\n- source: AC-2, intent-check IC-2\n- status: built\n\n"
            "### C3: refuses unsafe metacharacters\n- type: security\n- verify: `python3 cli/sum_cli.py \";id\"`\n"
            "- expect: exits 2 without invoking a shell\n- bounds: untrusted CLI argv; out: OS limits\n"
            "- check: python3 -c 'import subprocess,sys; r=subprocess.run([sys.executable,\"cli/sum_cli.py\",\";id\"]);"
            " sys.exit(0 if r.returncode == 2 else 1)'\n- source: AC-3, intent-check IC-3\n- status: built\n\n"
            "## Changelog\n- r1: created, 3 claims\n"
        )
        write(spec_path, spec_md)
        self.assertEqual(self.cli("spec.py", "lint", spec_path), (0, "", ""))
        self.assertEqual(self.cli("spec.py", "ic-diff", "--checks", ic_path, "--spec", spec_path), (0, "", ""))
        write(os.path.join(self.run_dir, "history", "spec-round-1.md"), spec_md)

        # 3. baseline.py (--red-at base_sha) + waves.py (normalise -> seed-wave -> parallel wave commits -> consolidate -> filter-findings).
        red_path = os.path.join(self.run_dir, "verification", "red.json")
        self.cli_json("baseline.py", "--spec", spec_path, "--repo", repo, "--red-at", base_sha,
                      "--scratch", os.path.join(self.run_dir, "build", "round-1", "red"), "--out", red_path)
        red_doc = json.loads(read(red_path))
        self.assertTrue(all(red_doc["claims"][c]["red"] for c in ("C1", "C2", "C3")))

        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": self.key, "mode": "code", "stage": "spec", "round": 1,
            "repo": {"path": "$HOME/work/toy", "remote": "owner/toy", "base": "main", "base_sha": base_sha},
            "branch": {"name": "feat-e2e-1", "pushed_sha": None},
            "pr": {"number": None, "url": None, "draft": True},
        }))
        raw_waves = os.path.join(self.run_dir, "waves.raw.json")
        waves_json = os.path.join(self.run_dir, "waves.json")
        write(raw_waves, json.dumps({"packages": [
            {"id": "P1", "title": "Adder", "parallel_group": 0, "files": ["core/adder.py", "tests/test_adder.py"], "claims": ["C1"]},
            {"id": "P2", "title": "Guard", "parallel_group": 0, "files": ["core/guard.py", "tests/test_guard.py"], "claims": ["C3"]},
            {"id": "P3", "title": "CLI", "parallel_group": 1, "files": ["cli/sum_cli.py", "tests/test_cli.py"], "claims": ["C2"]},
        ]}))
        self.cli_json("waves.py", "normalise", "--in", raw_waves, "--out", waves_json, "--spec", spec_path)
        n0 = self.cli_json("waves.py", "next", "--run", self.run_dir)
        self.assertEqual((n0["ready_ids"], n0["blocked_pending"]), (["P1", "P2"], ["P3"]))

        # Seed Wave 0 isolated worktrees and commit P1 and P2 in parallel!
        wt_p1 = os.path.join(self.run_dir, "waves", "wt-P1")
        wt_p2 = os.path.join(self.run_dir, "waves", "wt-P2")
        sw1 = self.cli_json("waves.py", "seed-wave", "--run", self.run_dir, "--repo", repo, "--package", "P1", "--worktree", wt_p1)
        sw2 = self.cli_json("waves.py", "seed-wave", "--run", self.run_dir, "--repo", repo, "--package", "P2", "--worktree", wt_p2)
        self.assertEqual((sw1["branch"], sw2["branch"]), ("feat-e2e-1-wave-P1", "feat-e2e-1-wave-P2"))

        write(os.path.join(wt_p1, "core", "adder.py"), (
            "def add_ints(values):\n    total = 0\n    for raw in values:\n        val = int(raw)\n"
            "        if val < -100 or val > 100:\n            raise ValueError('out of bounds')\n"
            "        total += val\n    return total\n"
        ))
        write(os.path.join(wt_p1, "tests", "test_adder.py"), (
            "import unittest\nfrom core.adder import add_ints\n\n\n"
            "class AdderTest(unittest.TestCase):\n    def test_bounds(self):\n"
            "        self.assertEqual(add_ints([]), 0)\n        self.assertEqual(add_ints(['-100', '100']), 0)\n"
            "        self.assertEqual(add_ints(['2', '3', '4']), 9)\n"
            "        with self.assertRaises(ValueError):\n            add_ints(['-101'])\n"
            "        with self.assertRaises(ValueError):\n            add_ints(['101'])\n"
        ))
        git(wt_p1, "add", "-A")
        git(wt_p1, "commit", "-q", "-m", "E2E-1: wave P1 adder")

        write(os.path.join(wt_p2, "core", "guard.py"), (
            "FORBIDDEN = set(';|&$`\\n\\x00')\n\n\n"
            "def is_safe_token(tok):\n    return bool(tok) and not any(ch in FORBIDDEN for ch in tok)\n"
        ))
        write(os.path.join(wt_p2, "tests", "test_guard.py"), (
            "import unittest\nfrom core.guard import is_safe_token\n\n\n"
            "class GuardTest(unittest.TestCase):\n    def test_guard(self):\n"
            "        self.assertTrue(is_safe_token('42'))\n        self.assertFalse(is_safe_token(''))\n"
            "        self.assertFalse(is_safe_token(';id'))\n"
        ))
        git(wt_p2, "add", "-A")
        git(wt_p2, "commit", "-q", "-m", "E2E-1: wave P2 guard")

        self.cli_json("waves.py", "mark", "--run", self.run_dir, "--package", "P1", "--status", "done", "--branch", sw1["branch"])
        self.cli_json("waves.py", "mark", "--run", self.run_dir, "--package", "P2", "--status", "done", "--branch", sw2["branch"])
        self.assertEqual(self.cli_json("waves.py", "next", "--run", self.run_dir)["ready_ids"], ["P3"])

        # Seed Wave 1 worktree P3 from settled P1 + P2 and commit CLI!
        wt_p3 = os.path.join(self.run_dir, "waves", "wt-P3")
        sw3 = self.cli_json("waves.py", "seed-wave", "--run", self.run_dir, "--repo", repo, "--package", "P3", "--worktree", wt_p3)
        self.assertEqual(sw3["seeded_from"], ["P1", "P2"])
        self.assertTrue(os.path.isfile(os.path.join(wt_p3, "core", "guard.py")))
        write(os.path.join(wt_p3, "cli", "sum_cli.py"), (
            "#!/usr/bin/env python3\nimport os, sys\n"
            "sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
            "from core.adder import add_ints\nfrom core.guard import is_safe_token\n\n\n"
            "def run_cli(argv):\n    if len(argv) > 5:\n        return 2\n"
            "    for tok in argv:\n        if not is_safe_token(tok):\n            return 2\n"
            "    try:\n        print(add_ints(argv))\n        return 0\n"
            "    except ValueError:\n        return 1\n\n\n"
            "if __name__ == '__main__':\n    sys.exit(run_cli(sys.argv[1:]))\n"
        ))
        os.chmod(os.path.join(wt_p3, "cli", "sum_cli.py"), 0o755)
        write(os.path.join(wt_p3, "tests", "test_cli.py"), (
            "import contextlib, io, subprocess, sys, unittest\nfrom cli.sum_cli import run_cli\n\n\n"
            "class CliTest(unittest.TestCase):\n    def test_cli(self):\n        buf = io.StringIO()\n"
            "        with contextlib.redirect_stdout(buf):\n            self.assertEqual(run_cli(['1','2','3','4','5']), 0)\n"
            "        self.assertEqual(buf.getvalue().strip(), '15')\n"
            "        self.assertEqual(run_cli(['1','2','3','4','5','6']), 2)\n"
            "        self.assertEqual(run_cli([';id']), 2)\n        self.assertEqual(run_cli(['abc']), 1)\n"
            "        p = subprocess.run([sys.executable, 'cli/sum_cli.py', '2', '3'],"
            " stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)\n"
            "        self.assertEqual((p.returncode, p.stdout.strip()), (0, '5'))\n"
        ))
        git(wt_p3, "add", "-A")
        git(wt_p3, "commit", "-q", "-m", "E2E-1: wave P3 cli")
        self.cli_json("waves.py", "mark", "--run", self.run_dir, "--package", "P3", "--status", "done", "--branch", sw3["branch"])
        self.assertTrue(self.cli_json("waves.py", "next", "--run", self.run_dir)["all_done"])

        # Topologically consolidate P1, P2, P3 onto single target branch `feat-e2e-1` and prune wave worktrees!
        cons_res = self.cli_json("waves.py", "consolidate", "--run", self.run_dir, "--repo", repo)
        self.assertTrue(cons_res["ok"])
        self.assertEqual(cons_res["order"], ["P1", "P2", "P3"])
        for wt_gone in (wt_p1, wt_p2, wt_p3):
            self.assertFalse(os.path.exists(wt_gone))
        git(repo, "checkout", "-q", "feat-e2e-1")
        git(repo, "push", "-q", "-u", "origin", "feat-e2e-1")
        head_r1 = git_out(repo, "rev-parse", "HEAD").strip()

        # Filter build findings via `waves.py filter-findings` (drops sibling P2 + pre-PR noise, keeps P1 note)!
        qa_raw = os.path.join(self.run_dir, "build", "round-1", "qa.raw.md")
        qa_md = os.path.join(self.run_dir, "build", "round-1", "qa.md")
        filt_log = os.path.join(self.run_dir, "build", "round-1", "filtered-findings.json")
        write(qa_raw, (
            "# QA Report: E2E-1\n## Findings\n"
            "### F-1-qa-1  fingerprint: c1-doc-note  blocking: no\n"
            "- claim: C1\n- category: test-gap\n- severity: low\n"
            "- observed: `core/adder.py:2` docstring omitted.\n\n"
            "### F-1-qa-2  fingerprint: c3-sibling-guard  blocking: yes\n"
            "- claim: C3\n- category: implementation-bug\n- kind: wrong-result\n- severity: medium\n"
            "- observed: `core/guard.py:5` check belongs to sibling P2.\n\n"
            "### F-1-qa-3  fingerprint: pre-pr-not-pushed  blocking: yes\n"
            "- claim: spec\n- category: env\n- severity: medium\n"
            "- observed: Feature branch has not been pushed to origin and no open PR exists.\n"
        ))
        f_res = self.cli_json(
            "waves.py", "filter-findings", "--run", self.run_dir, "--package", "P1",
            "--in", qa_raw, "--out", qa_md, "--log", filt_log, "--pre-pr",
        )
        self.assertEqual((f_res["kept_count"], f_res["dropped_count"]), (1, 2))
        self.assertEqual({d["reason"] for d in f_res["filtered_out_of_scope"]}, {"exclusive_to_sibling_package", "pre_pr_procedural"})
        self.assertIn("## Filtered out of scope", read(qa_md))

        # 4. baseline.py: head check after consolidating Round 1 wave implementation.
        base_r1_path = os.path.join(self.run_dir, "verification", "baseline-round-1.json")
        self.cli_json("baseline.py", "--spec", spec_path, "--repo", repo, "--out", base_r1_path)

        # 5. mutate.py: mechanical mutants against unit tests -> 0 survivors!
        mut_res = self.cli_json(
            "mutate.py", "--repo", repo, "--since", base_sha,
            "--test-cmd", "python3 -m unittest discover -s tests -q",
            "--scratch", os.path.join(self.run_dir, "build", "round-1", "mutants"),
            "--out", os.path.join(self.run_dir, "build", "round-1", "mutants", "mutate.json"),
            "--md", os.path.join(self.run_dir, "build", "round-1", "mutation.md"),
            "--key", self.key, "--round", "1", "--jobs", "2",
        )
        self.assertEqual(mut_res["survived"], 0)
        self.assertGreater(mut_res["killed"], 0)

        # 6. report.py + costs.py + clock.py: Round 1 FINDINGS -> escalate -> rebase -> Round 2 delta CLEAN!
        write(os.path.join(self.run_dir, "context.md"), "# Context\n")
        for fn in ("intent-gaps.md", "spec-critique.md", "builder.md"):
            write(os.path.join(self.run_dir, "build", "round-1", fn), "# %s\n" % fn)
        write(os.path.join(self.run_dir, "build", "round-1", "summary.md"), "# Summary\noutcome: complete\n")
        write(os.path.join(self.run_dir, "run.log"), "%s spec start round=1\n" % now_start)
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": self.key, "profile": "discovered", "mode": "code", "stage": "verify", "round": 1, "lane": None,
            "harness": "cursor",
            "repo": {"path": "$HOME/work/toy", "remote": "owner/toy", "base": "main", "base_sha": base_sha},
            "branch": {"name": "feat-e2e-1", "pushed_sha": head_r1},
            "ticket": {"url": "https://example.test/E2E-1", "summary": "Add safe integer sum CLI", "size": "M"},
            "pr": {"number": None, "url": None, "draft": True, "ready_at": None, "merged_sha": None},
            "nurse": {"done": False, "passes": 0, "last_head": None, "retries": {}, "blocked": None},
            "review": {"last_seen": None, "open_items": 0, "approvals": 0, "required_approvals": 1},
            "sanity": {"verdict": None, "head": None, "body_hash": None, "checked_at": None},
            "sentinel": {"live_at": None, "window_end": None, "passes": 0},
            "gates": ["merge"], "pending_gate": None, "overrides": {}, "instructions": [], "gaps": [],
            "lock": {"owner": None, "since": None},
            "costs": {"spawns": 0, "by_stage": {}, "wall_minutes": 0},
            "history": [{"ts": now_start, "event": "created"}],
        }))

        plan1 = self.cli_json("report.py", "plan", "--run", self.run_dir, "--round", "1")
        self.assertEqual((plan1["scripted"], plan1["targets"]), (["C1"], ["C2", "C3"]))
        self.assertEqual(set(plan1["personas"].keys()), {"fuzzer", "attacker"})
        self.review_reports(plan1)

        for p_name in ("fuzzer", "attacker"):
            write(os.path.join(self.run_dir, "verification", "round-1-%s.md" % p_name), (
                "# Verification round 1 — E2E-1\nverdict: FINDINGS\n"
                "head: %s  base: %s  spec_hash: x\nisolation: subsession\npersonas: %s\nscope: full\n"
                "started: 2026-12-17T01:05:00Z  finished: 2026-12-17T01:08:00Z\n\n"
                "## Environment\n- ran cli/sum_cli.py\n\n## Claims\n"
                "### C2 — FAIL → F-1-1\n- baseline: `python3 cli/sum_cli.py abc; echo $?` → exit 1\n\n"
                "### C3 — PASS\n- baseline: check exit 0 at %s (scripted)\n- attempts (%s):\n"
                "  1. `;id` → exit 2 → held\n  2. `|cat` → exit 2 → held\n  3. `&&id` → exit 2 → held\n\n"
                "## Findings\n### F-1-1  fingerprint: c2-exits-one-not-two  repeat-of: none\n"
                "- claim: C2\n- category: implementation-bug\n- kind: wrong-result\n- severity: high\n- scope: in-bound\n"
                "- repro: python3 cli/sum_cli.py abc; echo $?\n- observed: exit 1\n- expected: exit 2\n\n"
                "## Spec-level findings\n\n## Files opened\ncli/sum_cli.py\n\n"
                "## Coverage\nclaims: 2  pass: 1  fail: 1  unverifiable: 0  attempts: 3  deferred: 0\n"
            ) % (head_r1, base_sha, p_name, head_r1, p_name))
            self.assertEqual(self.cli("report.py", "selfcheck", "--run", self.run_dir, "--round", "1", "--persona", p_name),
                             (0, "", ""))

        m1 = self.cli_json("report.py", "merge", "--run", self.run_dir, "--round", "1",
                           "--personas", "fuzzer,attacker", "--head", head_r1, "--base", base_sha, "--isolation", "subsession")
        self.assertEqual(m1["isolation"], "subsession")
        self.assertEqual(self.cli("report.py", "lint", "--run", self.run_dir, "--round", "1"), (0, "", ""))
        self.cli_json("report.py", "triage", "--run", self.run_dir, "--round", "1", "--offline")
        fin1 = self.cli_json("report.py", "finish", "--run", self.run_dir, "--round", "1")
        self.assertEqual((fin1["verdict"], fin1["lane"]), ("FINDINGS", "fix"))

        st1 = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st1["lane"] = "fix"
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st1))

        self.cli_json("costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", "verifier:fuzzer",
                      "--subsession", "--started", now_start, "--ended", now_start, "--cost-usd", "0.45")
        self.assertEqual(self.cli("costs.py", "checkpoint", "--run", self.run_dir, "--round", "1")[0], 0)
        dec1 = self.cli_json("clock.py", "decide", "--run", self.run_dir)
        self.assertEqual((dec1["action"], dec1["lane"], dec1["next_stage"]), ("next_round", "fix", "spec"))

        # Blow max_cost_usd ($1.20 > $1.00) -> escalate -> answer + rebase -> burst resumes into Round 2!
        self.cli_json("costs.py", "add", "--run", self.run_dir, "--stage", "verify", "--role", "verifier:attacker",
                      "--subsession", "--started", now_start, "--ended", now_start, "--cost-usd", "0.75")
        dec_esc = self.cli_json("clock.py", "decide", "--run", self.run_dir)
        self.assertEqual((dec_esc["action"], dec_esc["valve_tripped"]), ("escalate", True))
        self.cli_json("clock.py", "transition", "--run", self.run_dir, "--to", "escalated", "--lane", "fix", "--now", "2026-12-17T01:10:00Z")
        st_esc = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st_esc["instructions"].append("answer: return 2 on ValueError")
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_esc))
        b_res = self.cli_json("clock.py", "burst", "--run", self.run_dir, "--apply", "--now", "2026-12-17T01:11:00Z")
        self.assertEqual(b_res["stopped_on"], "resume_from_escalation")
        self.cli_json("costs.py", "rebase", "--run", self.run_dir)
        self.cli_json("clock.py", "transition", "--run", self.run_dir, "--to", "verify", "--lane", "fix",
                      "--event", "applied: answer: return 2 on ValueError", "--now", "2026-12-17T01:12:00Z")
        b_r2 = self.cli_json("clock.py", "burst", "--run", self.run_dir, "--apply", "--now", "2026-12-17T01:12:00Z")
        self.assertEqual((b_r2["final_stage"], b_r2["round"], b_r2["stopped_on"]), ("spec", 2, "run_spec"))

        # Round 2 (delta): fix bug, burst spec -> verify, plan carries C1 & C3 and rechecks F-1-1 -> CLEAN!
        write(os.path.join(self.run_dir, "history", "spec-round-2.md"), read(spec_path))
        write(os.path.join(repo, "cli", "sum_cli.py"), read(os.path.join(repo, "cli", "sum_cli.py")).replace("return 1", "return 2"))
        write(os.path.join(repo, "tests", "test_cli.py"),
              read(os.path.join(repo, "tests", "test_cli.py")).replace("run_cli(['abc']), 1", "run_cli(['abc']), 2"))
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "E2E-1: fix F-1-1 exit 2")
        git(repo, "push", "-q", "origin", "feat-e2e-1")
        head_r2 = git_out(repo, "rev-parse", "HEAD").strip()

        write(os.path.join(self.run_dir, "build", "round-2", "builder-fix-1.md"),
              "# Builder r2\n\n## Claims\n| claim | status | commits | evidence |\n|---|---|---|---|\n| C2 | done | %s | ok |\n\n## Decisions needed\n- none\n" % head_r2)
        write(os.path.join(self.run_dir, "build", "round-2", "summary.md"), "# Summary\noutcome: complete\n")
        st2 = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st2["branch"]["pushed_sha"] = head_r2
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st2))

        b_ver2 = self.cli_json("clock.py", "burst", "--run", self.run_dir, "--apply", "--now", "2026-12-17T01:20:00Z")
        self.assertEqual((b_ver2["final_stage"], b_ver2["stopped_on"]), ("verify", "run_verify"))

        self.cli_json("baseline.py", "--spec", spec_path, "--repo", repo,
                      "--out", os.path.join(self.run_dir, "verification", "baseline-round-2.json"))
        plan2 = self.cli_json("report.py", "plan", "--run", self.run_dir, "--round", "2")
        self.assertEqual((plan2["scope"], plan2["personas"]), ("delta", {"retest": ["C2"], "attacker": ["C2"]}))
        self.assertEqual(set(plan2["carried"].keys()), {"C1", "C3"})
        self.assertEqual(plan2["recheck"][0]["id"], "F-1-1")
        self.review_reports(plan2)

        write(os.path.join(self.run_dir, "verification", "round-2-retest.md"), (
            "# Verification round 2 — E2E-1\nverdict: CLEAN\n"
            "head: %s  base: %s  spec_hash: x\nisolation: subsession\npersonas: retest\nscope: delta\n"
            "started: 2026-12-17T01:21:00Z  finished: 2026-12-17T01:24:00Z\n\n"
            "## Environment\n- ran cli/sum_cli.py\n\n## Claims\n### C2 — PASS\n"
            "- baseline: check exit 0 at %s (scripted)\n- attempts (retest):\n"
            "  1. `python3 cli/sum_cli.py abc; echo $?` → exit 2 → held\n"
            "  2. `python3 cli/sum_cli.py 1.5; echo $?` → exit 2 → held\n"
            "  3. `python3 cli/sum_cli.py --bad; echo $?` → exit 2 → held\n\n"
            "## Findings\n\n## Spec-level findings\n\n## Rechecks\n"
            "- F-1-1 c2-exits-one-not-two: fixed\n  1. `python3 cli/sum_cli.py abc; echo $?` → exit 2\n\n"
            "## Files opened\ncli/sum_cli.py\n\n"
            "## Coverage\nclaims: 1  pass: 1  fail: 0  unverifiable: 0  attempts: 3  deferred: 0\n"
        ) % (head_r2, base_sha, head_r2))
        v2 = os.path.join(self.run_dir, "verification")
        retest = read(os.path.join(v2, "round-2-retest.md"))
        write(os.path.join(v2, "round-2-attacker.md"), re.sub(
            r"## Rechecks\n.*?(?=## Files)", "", retest, flags=re.S).replace("personas: retest", "personas: attacker").replace(
            "(retest)", "(attacker)"))
        self.assertEqual(self.cli("report.py", "selfcheck", "--run", self.run_dir, "--round", "2", "--persona", "retest"),
                         (0, "", ""))
        self.cli_json("report.py", "merge", "--run", self.run_dir, "--round", "2", "--personas", "retest",
                      "--head", head_r2, "--base", base_sha, "--isolation", "subsession")
        self.assertEqual(self.cli("report.py", "lint", "--run", self.run_dir, "--round", "2"), (0, "", ""))
        self.cli_json("report.py", "triage", "--run", self.run_dir, "--round", "2", "--offline")
        fin2 = self.cli_json("report.py", "finish", "--run", self.run_dir, "--round", "2")
        self.assertEqual((fin2["verdict"], fin2["lane"]), ("CLEAN", None))

        # 7. clock.py burst --apply: verify (CLEAN) -> pr (create_pr).
        b_pr = self.cli_json("clock.py", "burst", "--run", self.run_dir, "--apply", "--now", "2026-12-17T01:26:00Z")
        self.assertEqual((b_pr["final_stage"], b_pr["stopped_on"]), ("pr", "create_pr"))

        # 8. split_pr.py: plan (2 disjoint CODEOWNERS groups), apply (byte-identical tip), render-stack S1=101,S2=102.
        splan_path = os.path.join(self.run_dir, "split-plan.json")
        slices_path = os.path.join(self.run_dir, "slices.json")
        splan = self.cli_json("split_pr.py", "plan", "--repo", repo, "--base", "main", "--head", "feat-e2e-1", "--out", splan_path)
        self.assertEqual((splan["needs_split"], splan["slices"]), (True, 2))
        sapp = self.cli_json("split_pr.py", "apply", "--repo", repo, "--base", "main",
                             "--source-branch", "feat-e2e-1", "--plan", splan_path, "--out", slices_path)
        self.assertTrue(sapp["verified_identical"])
        self.assertEqual([s["branch"] for s in sapp["slices"]], ["feat-e2e-1-s1", "feat-e2e-1-s2"])
        self.assertEqual(git_out(repo, "rev-parse", "feat-e2e-1-s2^{tree}").strip(),
                         git_out(repo, "rev-parse", "feat-e2e-1^{tree}").strip())
        git(repo, "push", "-q", "-u", "origin", "feat-e2e-1-s1", "feat-e2e-1-s2")
        self.cli_json("split_pr.py", "render-stack", "--slices", slices_path, "--set-pr", "S1=101,S2=102")

        # 9. clock.py shipping lifecycle: owner-merge + merge-queue stale retry on S1 (#101),
        # resync S1->S2, pending-CI rebase suppression, external-merge self-healing, and multi-env sentinel!
        s1_sha = git_out(repo, "rev-parse", "feat-e2e-1-s1").strip()
        s2_sha = git_out(repo, "rev-parse", "feat-e2e-1-s2").strip()
        pr101_open = os.path.join(self.tmp, "pr101_open.json")
        write(pr101_open, json.dumps({
            "number": 101, "url": "https://example.test/pull/101",
            "headRefName": "feat-e2e-1-s1", "headRefOid": s1_sha, "baseRefName": "main",
            "isDraft": False, "state": "OPEN",
        }))
        rs_s1 = self.cli_json("clock.py", "resync", "--run", self.run_dir, "--pr-json", pr101_open, "--now", "2026-12-17T01:28:00Z")
        self.assertEqual((rs_s1["stage"], rs_s1["pr"]["number"], rs_s1["pr"]["draft"]), ("nurse", 101, False))

        # Owner-merge mode (`overrides.pr_require_approvals: False`, `steps.request_reviewers: False`) waives
        # unchecked approvals on S1 once post-ready green CI and sanity MATCH hold!
        write(os.path.join(self.run_dir, "nurse", "log.md"), "2026-12-17T01:29:00Z pass=1 head=%s green\n" % s1_sha)
        st_s1 = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st_s1["slice"] = "S1"
        st_s1["nurse"].update({"done": True, "passes": 1, "last_head": s1_sha})
        st_s1["sanity"] = {"verdict": "MATCH", "head": s1_sha, "body_hash": "bh1", "checked_at": "2026-12-17T01:28:30Z"}
        st_s1["review"] = {"last_seen": None, "open_items": 0}
        st_s1["overrides"] = {"pr_require_approvals": False, "steps": {"request_reviewers": False}}
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_s1))
        dec_s1_gate = self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T01:29:10Z")
        self.assertEqual((dec_s1_gate["action"], dec_s1_gate["gate"]), ("open_gate", "merge"))

        self.cli_json("clock.py", "transition", "--run", self.run_dir, "--to", "gated", "--pending-gate", "merge", "--now", "2026-12-17T01:29:15Z")
        self.cli_json("clock.py", "go", "--run", self.run_dir, "--now", "2026-12-17T01:29:20Z")
        self.assertEqual(self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T01:29:25Z")["action"], "merge")

        # Record S1 merge submission -> wait_merge_queue before 900s (waiting=True), stale retry after 900s!
        self.cli_json("clock.py", "mark-merge-requested", "--run", self.run_dir, "--head", s1_sha, "--now", "2026-12-17T01:30:00Z")
        b_mq = self.cli_json("clock.py", "burst", "--run", self.run_dir, "--now", "2026-12-17T01:35:00Z")
        self.assertEqual((b_mq["stopped_on"], b_mq["waiting"], b_mq["handler"]), ("wait_merge_queue", True, None))
        d_mq_stale = self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T01:45:05Z")
        self.assertEqual(d_mq_stale["action"], "merge")
        self.assertIn("merge request stale", d_mq_stale["reason"])

        # Merge S1 on origin/main + advance origin/main, then resync S1 MERGED -> advances cleanly to S2 (#102)!
        git(repo, "checkout", "-q", "main")
        git(repo, "merge", "-q", "--no-ff", "feat-e2e-1-s1", "-m", "Merge S1")
        s1_merged_oid = git_out(repo, "rev-parse", "HEAD").strip()
        write(os.path.join(repo, "CHANGELOG.md"), "# Changelog\n")
        git(repo, "add", "CHANGELOG.md")
        git(repo, "commit", "-q", "-m", "advance main")
        git(repo, "push", "-q", "origin", "main")
        git(repo, "checkout", "-q", "feat-e2e-1-s2")

        pr101_merged = os.path.join(self.tmp, "pr101_merged.json")
        write(pr101_merged, json.dumps({
            "number": 101, "state": "MERGED", "mergedAt": "2026-12-17T01:45:30Z", "mergeCommit": {"oid": s1_merged_oid},
        }))
        rs_s2 = self.cli_json("clock.py", "resync", "--run", self.run_dir, "--pr-json", pr101_merged, "--now", "2026-12-17T01:46:00Z")
        self.assertEqual((rs_s2["stage"], rs_s2["pr"]["number"], rs_s2["pr"]["merge_requested_at"]), ("nurse", 102, None))

        # S2 starts as draft -> promote_draft -> non-draft with explicit approval requirement.
        st_n = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st_n["overrides"] = {}
        st_n["pr"].update({"draft": True, "ready_at": None})
        st_n["nurse"].update({"done": True, "passes": 2, "last_head": s2_sha})
        st_n["sanity"] = {"verdict": "MATCH", "head": s2_sha, "body_hash": "bh2", "checked_at": "2026-12-17T01:46:30Z"}
        st_n["review"] = {"last_seen": None, "open_items": 0, "approvals": 1, "required_approvals": 1}
        # Note: origin/main is ahead, so while nurse.done=False and CI is `pending`, rebase is suppressed (`wait_nurse`)!
        st_n["nurse"]["done"] = False
        write(os.path.join(self.run_dir, "nurse", "log.md"), "2026-12-17T01:47:00Z pass=2 head=%s pending 2\n" % s2_sha)
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_n))
        self.assertEqual(self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T01:47:10Z")["action"], "wait_nurse")

        # Once CI finishes (`green`), pending-CI suppression lifts and `clock.py decide` returns `rebase` onto origin/main!
        write(os.path.join(self.run_dir, "nurse", "log.md"),
              read(os.path.join(self.run_dir, "nurse", "log.md")) + ("2026-12-17T01:48:00Z pass=3 head=%s green\n" % s2_sha))
        dec_reb = self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T01:48:10Z")
        self.assertEqual((dec_reb["action"], dec_reb["rebase_target"]), ("rebase", "origin/main"))

        git(repo, "rebase", "-q", "origin/main")
        git(repo, "push", "-q", "--force", "origin", "feat-e2e-1-s2")
        s2_rebased = git_out(repo, "rev-parse", "HEAD").strip()
        st_n = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st_n["branch"]["pushed_sha"] = s2_rebased
        st_n["nurse"].update({"done": True, "passes": 3, "last_head": s2_rebased})
        st_n["sanity"]["head"] = s2_rebased
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_n))
        self.assertEqual(self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T01:48:30Z")["action"], "promote_draft")

        st_n["pr"].update({"draft": False, "ready_at": "2026-12-17T01:49:00Z"})
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_n))
        write(os.path.join(self.run_dir, "nurse", "log.md"),
              read(os.path.join(self.run_dir, "nurse", "log.md")) + ("2026-12-17T01:50:00Z pass=4 head=%s green\n" % s2_rebased))
        dec_mg = self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T01:50:10Z")
        self.assertEqual((dec_mg["action"], dec_mg["gate"]), ("open_gate", "merge"))
        self.cli_json("clock.py", "transition", "--run", self.run_dir, "--to", "gated", "--pending-gate", "merge", "--now", "2026-12-17T01:51:00Z")

        # External-merge self-healing: S2 merges externally while parked in `gated` -> burst heals straight to `sentinel`!
        self.cli_json("split_pr.py", "render-stack", "--slices", slices_path, "--set-state", "S2=merged")
        st_ext = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st_ext["pr"]["merged_sha"] = s2_rebased
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_ext))
        b_heal = self.cli_json("clock.py", "burst", "--run", self.run_dir, "--apply", "--now", "2026-12-17T02:00:00Z")
        self.assertEqual((b_heal["final_stage"], b_heal["stopped_on"], b_heal["waiting"]), ("sentinel", "wait_deploy", True))

        # 10. Staged multi-environment rollout (`staging` -> `prod` with periodic upstream `recheck`)!
        self.cli_json(
            "clock.py", "sentinel-update", "--run", self.run_dir, "--env", "staging",
            "--live-at", "2026-12-17T02:00:00Z", "--version", "v1.0.0", "--now", "2026-12-17T02:00:00Z",
        )
        d_stg_soak = self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T02:04:00Z")
        self.assertEqual((d_stg_soak["action"], d_stg_soak["rollout"]["env"], d_stg_soak["rollout"]["remaining_minutes"]),
                         ("wait_soak", "staging", 6))

        b_stg_chk = self.cli_json("clock.py", "burst", "--run", self.run_dir, "--now", "2026-12-17T02:11:00Z")
        self.assertEqual(
            (b_stg_chk["stopped_on"], b_stg_chk["next_command"], b_stg_chk["waiting"]),
            ("run_sentinel", "deploy-sentinel E2E-1 --env staging", False),
        )
        self.cli_json(
            "clock.py", "sentinel-update", "--run", self.run_dir, "--env", "staging",
            "--checked", "--settled", "--now", "2026-12-17T02:11:00Z",
        )
        self.assertEqual(
            self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T02:12:00Z")["rollout"]["env"],
            "prod",
        )
        self.cli_json(
            "clock.py", "sentinel-update", "--run", self.run_dir, "--env", "prod",
            "--live-at", "2026-12-17T02:12:00Z", "--version", "v1.0.0", "--now", "2026-12-17T02:12:00Z",
        )
        # At 02:27Z (16m >= 15m since staging check at 02:11Z), upstream `staging` triggers periodic `recheck` while `prod` bakes!
        d_rechk = self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T02:27:00Z")
        self.assertEqual((d_rechk["action"], d_rechk["rollout"]["phase"], d_rechk["rollout"]["env"]),
                         ("run_sentinel", "recheck", "staging"))
        self.cli_json("clock.py", "sentinel-update", "--run", self.run_dir, "--env", "staging", "--checked", "--now", "2026-12-17T02:27:00Z")

        # At 02:33Z, `prod` soak (20m) elapsed -> post-soak `check` -> settle -> burst advances to `learn`!
        d_prod_chk = self.cli_json("clock.py", "decide", "--run", self.run_dir, "--now", "2026-12-17T02:33:00Z")
        self.assertEqual((d_prod_chk["action"], d_prod_chk["rollout"]["phase"], d_prod_chk["rollout"]["env"]),
                         ("run_sentinel", "check", "prod"))
        self.cli_json("clock.py", "sentinel-update", "--run", self.run_dir, "--env", "prod", "--checked", "--settled", "--now", "2026-12-17T02:33:00Z")
        b_learn = self.cli_json("clock.py", "burst", "--run", self.run_dir, "--apply", "--now", "2026-12-17T02:34:00Z")
        self.assertEqual((b_learn["final_stage"], b_learn["stopped_on"]), ("learn", "run_learn"))

        # 11. pain_points.py + dashboard.py: multi-round E2E-1 triggers retrospector; clean run & improvement_for skip!
        pp_e2e = self.cli_json("pain_points.py", "--run", self.run_dir, "--home", self.fhome)
        self.assertTrue(pp_e2e["should_run_retrospector"])
        self.assertGreaterEqual(len(pp_e2e["strong_signals"]), 1)
        self.cli_json("clock.py", "transition", "--run", self.run_dir, "--to", "done", "--event", "learn done", "--now", "2026-12-17T02:36:00Z")

        clean_dir = os.path.join(self.fhome, "E2E-CLEAN")
        write(os.path.join(clean_dir, "status.json"), json.dumps({
            "key": "E2E-CLEAN", "mode": "code", "stage": "learn", "round": 1,
            "pr": {"number": 201, "draft": False, "merged_sha": "abcdef01"},
            "costs": {"spawns": 4, "wall_minutes": 10, "cost_usd": 0.20},
            "history": [{"ts": "2026-12-17T02:30:00Z", "event": "transition sentinel -> learn"}],
        }))
        write(os.path.join(clean_dir, "verification", "round-1.md"), "# Verification round 1 — E2E-CLEAN\nverdict: CLEAN\n")
        pp_clean = self.cli_json("pain_points.py", "--run", clean_dir, "--home", self.fhome)
        self.assertFalse(pp_clean["should_run_retrospector"])
        st_cl = json.loads(read(os.path.join(clean_dir, "status.json")))
        st_cl["history"].append({"ts": "2026-12-17T02:31:00Z", "event": "learn done (no pain points)"})
        write(os.path.join(clean_dir, "status.json"), json.dumps(st_cl))
        self.assertEqual(
            self.cli_json("clock.py", "burst", "--run", clean_dir, "--apply", "--now", "2026-12-17T02:32:00Z")["final_stage"],
            "done",
        )

        imp_dir = os.path.join(self.fhome, "E2E-IMP")
        write(os.path.join(imp_dir, "status.json"), json.dumps({
            "key": "E2E-IMP", "mode": "code", "stage": "learn", "round": 1, "improvement_for": "E2E-1",
            "pr": {"number": 202, "draft": False, "merged_sha": "abcdef02"},
            "costs": {"spawns": 2, "wall_minutes": 5, "cost_usd": 0.10},
            "history": [{"ts": "2026-12-17T02:35:00Z", "event": "transition sentinel -> learn"}],
        }))
        write(os.path.join(imp_dir, "escalation.md"), "# Escalation\n- anti-recursion check\n")
        pp_imp = self.cli_json("pain_points.py", "--run", imp_dir, "--home", self.fhome)
        self.assertTrue(pp_imp["is_improvement_run"])
        self.assertFalse(pp_imp["should_run_retrospector"])
        self.cli_json("clock.py", "transition", "--run", imp_dir, "--to", "done",
                      "--event", "learn done (no pain points)", "--now", "2026-12-17T02:35:30Z")

        dash_summary = self.cli_json("dashboard.py", "--home", self.fhome, "--json", "--now", "2026-12-17T02:40:00Z")
        self.assertIn("E2E-1", dash_summary["recently_done"])
        self.assertEqual(dash_summary["kpis"]["done"], 3)
        self.assertEqual(dash_summary["runs"]["E2E-1"]["rollout"]["summary"], "staging: healthy -> prod: healthy")
        self.assertTrue(dash_summary["runs"]["E2E-1"]["pain_points"]["should_run_retrospector"])
        self.assertFalse(dash_summary["runs"]["E2E-CLEAN"]["pain_points"]["should_run_retrospector"])
        self.assertFalse(dash_summary["runs"]["E2E-IMP"]["pain_points"]["should_run_retrospector"])
        md_text = read(os.path.join(self.fhome, "_dashboard.md"))
        html_text = read(os.path.join(self.fhome, "_dashboard.html"))
        self.assertIn("| E2E-1 |", md_text)
        self.assertIn("staging: healthy -> prod: healthy", md_text)
        self.assertIn("<svg", html_text)
        self.assertIn('data-node="wave:P1"', html_text)
        self.assertIn('data-node="slice:S1"', html_text)
        self.assertIn('data-node="slice:S2"', html_text)
        self.assertIn("Pain Points", html_text)
        self.assertIn("Rollout Environments", html_text)
        self.assertIsNone(re.search(r'(?:src|href)=["\']https?://', html_text))


class BugbotRegressionsTest(Base):
    def clock_json(self, *args):
        code, out, err = run_script("clock.py", *args)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def test_gate_restore_clock_go_and_preapplied_escalation_answer(self):
        # 1. Restoring a gated stage via transition (without explicit event) or `clock.py go` preserves gate approval.
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "gated", "round": 1, "lane": None,
            "gates": ["pr", "merge"], "pending_gate": "pr",
            "pr": {"number": None, "url": None, "draft": True, "ready_at": None, "merged_sha": None},
            "instructions": [],
            "history": [
                {"ts": "2026-01-01T00:00:00Z", "event": "created"},
                {"ts": "2026-01-01T00:05:00Z", "event": "gated pending_gate=pr from pr"},
            ],
        }))
        self.clock_json("transition", "--run", self.run_dir, "--to", "pr", "--now", "2026-01-01T00:06:00Z")
        b1 = self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T00:06:05Z")
        self.assertEqual((b1["final_stage"], b1["stopped_on"]), ("pr", "create_pr"))

        # 2. `clock.py go` on gated, escalated (with rebase), and stopped runs.
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "escalated", "round": 2, "lane": None,
            "gates": ["merge"], "pending_gate": None,
            "costs": {"spawns": 12, "wall_minutes": 95, "cost_usd": 1.25},
            "instructions": ["use option B"],
            # Simulate a caller that already appended `applied: use option B` before invoking clock.py!
            "history": [
                {"ts": "2026-01-01T01:00:00Z", "event": "escalated valve tripped"},
                {"ts": "2026-01-01T01:10:00Z", "event": "applied: use option B"},
            ],
        }))
        d_esc = self.clock_json("decide", "--run", self.run_dir)
        self.assertEqual((d_esc["action"], d_esc["next_stage"]), ("resume_from_escalation", "prepare"))

        go_esc = self.clock_json("go", "--run", self.run_dir, "--now", "2026-01-01T01:11:00Z")
        self.assertEqual((go_esc["stage"], go_esc["round"]), ("prepare", 3))
        st_after = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual(st_after["costs"]["baseline_spawns"], 12)

    def test_unchecked_approvals_block_burst_and_split_decline_resets_next_round(self):
        # 1. Non-draft PR in nurse with no required_approvals recorded blocks burst (`wait_nurse`).
        write(os.path.join(self.run_dir, "nurse", "log.md"), "2026-01-01T01:10:00Z pass=2 head=abc1234 green\n")
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "nurse", "round": 1, "lane": None,
            "branch": {"name": "feat-1", "pushed_sha": "abc12345"},
            "pr": {"number": 42, "url": "https://example.test/pull/42", "draft": False,
                   "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            "nurse": {"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
            "sanity": {"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            "review": {"last_seen": None, "open_items": 0},
            "gates": [],
        }))
        b_unchecked = self.clock_json("burst", "--run", self.run_dir, "--apply")
        self.assertEqual(b_unchecked["stopped_on"], "wait_nurse")
        dec_unchecked = self.clock_json("decide", "--run", self.run_dir)
        self.assertIn("required approvals not yet checked", dec_unchecked["blockers"])

        # 2. Split decline in round 1 (`single` already applied) does NOT suppress gate `split` in round 2!
        write(os.path.join(self.run_dir, "split-plan.json"), json.dumps({"needs_split": True, "slices": []}))
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "pr", "round": 2, "lane": None,
            "pr": {"number": None, "url": None, "draft": True, "ready_at": None, "merged_sha": None},
            "gates": ["split", "merge"], "pending_gate": None,
            "instructions": ["single"],
            "history": [
                {"ts": "2026-01-01T00:05:00Z", "event": "applied: single"},
                {"ts": "2026-01-01T00:05:00Z", "event": "split declined"},
                {"ts": "2026-01-01T01:00:00Z", "event": "ci-findings -> prepare round 2"},
            ],
        }))
        dec_r2 = self.clock_json("decide", "--run", self.run_dir)
        self.assertEqual((dec_r2["action"], dec_r2["gate"]), ("open_gate", "split"))

    def test_multi_slice_merge_keeps_later_slices_in_nurse_and_unfetched_origin_rebase(self):
        # 1. Merging slice S1 via resync (or status.pr.merged_sha) advances to slice S2 in nurse, not sentinel!
        write(os.path.join(self.run_dir, "slices.json"), json.dumps({
            "source_branch": "feat-all", "base": "main",
            "slices": [
                {"id": "S1", "branch": "feat-s1", "base_branch": "main", "pr_number": 101, "state": "open"},
                {"id": "S2", "branch": "feat-s2", "base_branch": "feat-s1", "pr_number": 102, "state": "open"},
            ],
        }))
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "merge", "round": 1, "slice": "S1",
            "branch": {"name": "feat-s1", "pushed_sha": "1111aaaa"},
            "pr": {"number": 101, "url": "https://example.test/pull/101", "draft": False,
                   "ready_at": "2026-01-01T01:00:00Z", "merged_sha": None},
            "gates": [],
        }))
        dec_m1 = self.clock_json("decide", "--run", self.run_dir)
        self.assertEqual((dec_m1["action"], dec_m1["next_stage"]), ("merge", "nurse"))

        pr101 = os.path.join(self.tmp, "pr101.json")
        write(pr101, json.dumps({"number": 101, "state": "MERGED", "mergeCommit": {"oid": "9999ffff"}}))
        rs1 = self.clock_json("resync", "--run", self.run_dir, "--pr-json", pr101)
        self.assertEqual((rs1["stage"], rs1["pr"]["number"], rs1["pr"]["merged_sha"]), ("nurse", 102, None))

        # Merging the final slice S2 advances to sentinel!
        pr102 = os.path.join(self.tmp, "pr102.json")
        write(pr102, json.dumps({"number": 102, "state": "MERGED", "mergeCommit": {"oid": "aaaa0000"}}))
        rs2 = self.clock_json("resync", "--run", self.run_dir, "--pr-json", pr102)
        self.assertEqual(rs2["stage"], "sentinel")

        # 2. Unfetched remote base commit on origin/main is fetched and caught by check_rebase!
        origin = os.path.join(self.tmp, "unfetched-origin.git")
        other = os.path.join(self.tmp, "other-clone")
        repo = os.path.join(self.tmp, "worker-clone")
        os.makedirs(origin)
        git(origin, "init", "--bare", "-q")
        os.makedirs(repo)
        git(repo, "init", "-q")
        git(repo, "checkout", "-q", "-b", "main")
        git(repo, "remote", "add", "origin", origin)
        write(os.path.join(repo, "f.txt"), "v1\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "v1")
        git(repo, "push", "-q", "-u", "origin", "main")
        git(repo, "checkout", "-q", "-b", "feat-unfetched")
        write(os.path.join(repo, "feat.txt"), "x\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "feat")

        # Push a new commit to `origin/main` from `other-clone` WITHOUT running `git fetch` in `worker-clone`!
        subprocess.run(["git", "clone", "-q", origin, other], check=True)
        git(other, "checkout", "-q", "main")
        write(os.path.join(other, "f.txt"), "v2\n")
        git(other, "add", "-A")
        git(other, "commit", "-q", "-m", "v2")
        git(other, "push", "-q", "origin", "main")

        os.remove(os.path.join(self.run_dir, "slices.json"))
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "verify", "round": 1,
            "repo": {"path": repo, "remote": "o/r", "base": "main", "base_sha": None},
            "branch": {"name": "feat-unfetched", "pushed_sha": None},
        }))
        dec_unfetched = self.clock_json("decide", "--run", self.run_dir)
        self.assertEqual((dec_unfetched["action"], dec_unfetched["rebase_target"]), ("rebase", "origin/main"))

    def test_disabled_burst_returns_entered_stage_handler_and_dashboard_persists_last_view(self):
        # 1. config.burst=False still populates handler/next_command for the entered stage after a pure transition.
        self.configure({"burst": False})
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "intake", "round": 1, "gates": ["merge"],
        }))
        b_off = self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T00:00:00Z")
        self.assertEqual(
            (b_off["final_stage"], b_off["stopped_on"], b_off["handler"], b_off["next_command"], b_off["waiting"]),
            ("prepare", "burst_disabled", "prepare", "prepare TOY-1", False),
        )

        # 2. dashboard.py `--tick` keeps lessons unread; interactive `dashboard.py` updates `last_view` & `seen_lessons`.
        fhome = os.path.join(self.tmp, "dash-home")
        write(os.path.join(fhome, "_lessons", "INDEX.md"), "## Applied\n- 2026-12-30 default_project: VE\n")
        _, md_tick, err1 = run_script("dashboard.py", "--home", fhome, "--tick", "--now", "2026-12-30T05:00:00Z")
        self.assertEqual(err1, "")
        self.assertIn("default_project: VE", md_tick)
        hb1 = json.loads(read(os.path.join(fhome, "_heartbeat.json")))
        self.assertEqual(hb1.get("last_tick"), "2026-12-30T05:00:00Z")
        self.assertIsNone(hb1.get("last_view"))

        _, md_view1, _ = run_script("dashboard.py", "--home", fhome, "--now", "2026-12-30T05:05:00Z")
        self.assertIn("default_project: VE", md_view1)
        hb2 = json.loads(read(os.path.join(fhome, "_heartbeat.json")))
        self.assertEqual(hb2.get("last_view"), "2026-12-30T05:05:00Z")

        _, md_view2, _ = run_script("dashboard.py", "--home", fhome, "--now", "2026-12-30T05:10:00Z")
        self.assertNotIn("## Learned since last view", md_view2)


class FilterFindingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-filter-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.fhome = os.path.join(self.tmp, "home")
        self.run_dir = os.path.join(self.fhome, "TOY-1")
        os.makedirs(self.run_dir, exist_ok=True)
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1",
            "mode": "code",
            "stage": "spec",
            "round": 1,
            "pr": {"number": None, "url": None, "draft": True},
        }))
        write(os.path.join(self.run_dir, "waves.json"), json.dumps({
            "max_files_per_package": 15,
            "packages": [
                {
                    "id": "P1",
                    "title": "Parser",
                    "summary": "Parse numeric args",
                    "parallel_group": 0,
                    "depends_on": [],
                    "files": ["src/parser.py", "tests/test_parser.py"],
                    "claims": ["C1"],
                    "status": "running",
                },
                {
                    "id": "P2",
                    "title": "Validator",
                    "summary": "Validate ranges",
                    "parallel_group": 0,
                    "depends_on": [],
                    "files": ["src/validator.py", "tests/test_validator.py"],
                    "claims": ["C2"],
                    "status": "pending",
                },
                {
                    "id": "P3_SKIP",
                    "title": "Legacy shim",
                    "summary": "Skipped package",
                    "parallel_group": 1,
                    "depends_on": [],
                    "files": ["src/legacy.py"],
                    "claims": ["C4"],
                    "status": "skipped",
                },
            ],
        }))

    def filter_json(self, *args):
        code, out, err = run_script("waves.py", "filter-findings", *args)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def test_markdown_and_json_sibling_package_filtering_and_audit_trail(self):
        md_in = os.path.join(self.run_dir, "qa-p1.md")
        md_out = os.path.join(self.run_dir, "qa-p1.filtered.md")
        log_out = os.path.join(self.run_dir, "qa-p1.filtered-log.json")

        write(md_in, """# QA Report: TOY-1 — round 1
| suite | passed | failed |
|---|---|---|
| unit | 10 | 2 |

## Tests run
command: `python3 -m unittest`

## Findings
### F-1-qa-1  fingerprint: c1-parser-overflow  blocking: yes
- claim: C1
- category: implementation-bug
- severity: high
- repro:
  ```bash
  # run parser edge test
  pytest tests/test_parser.py
  ```
- observed: `src/parser.py:42` overflows on 10 args
- expected: returns sum

### F-1-qa-2  fingerprint: c2-validator-not-built  blocking: yes
- claim: C2
- category: implementation-bug
- severity: high
- repro: `pytest tests/test_validator.py --maxfail=1`
- observed: `src/validator.py:18:4` missing check (see https://example.test/blob/main/foo.py, $HOME/.factory/TOY-1/spec.md, $FACTORY_HOME/TOY-1/status.json, /tmp/scratch/foo.py, v1.2.3)
- expected: rejects negative bounds

### F-1-qa-3  fingerprint: shared-config-broken  blocking: yes
- claim: C1
- category: implementation-bug
- severity: medium
- observed: unclaimed file src/shared_config.json:10 has invalid default
- expected: valid JSON default

### F-1-qa-4  fingerprint: mixed-p1-p2-mismatch  blocking: yes
- claim: C1
- category: implementation-bug
- severity: high
- observed: `src/parser.py:12` passes tuple while `src/validator.py:20` expects list
- expected: consistent interface

### F-1-qa-5  fingerprint: skipped-pkg-file  blocking: yes
- claim: spec
- category: implementation-bug
- severity: medium
- observed: `src/legacy.py:5` raises DeprecationWarning
- expected: clean import

### F-1-qa-6  fingerprint: c2-claim-only-gap  blocking: yes
- claim: C2
- category: spec-gap
- severity: medium
- observed: range rejection error text is unspecified
- expected: explicit message
""")

        summary = self.filter_json(
            "--run", self.run_dir, "--package", "P1",
            "--in", md_in, "--out", md_out, "--log", log_out,
        )
        self.assertEqual((summary["kept_count"], summary["dropped_count"]), (4, 2))
        dropped_by_id = {d["id"]: d for d in summary["filtered_out_of_scope"]}
        self.assertEqual(set(dropped_by_id.keys()), {"F-1-qa-2", "F-1-qa-6"})
        self.assertEqual(dropped_by_id["F-1-qa-2"]["reason"], "exclusive_to_sibling_package")
        self.assertEqual(dropped_by_id["F-1-qa-2"]["owning_packages"], ["P2"])
        self.assertEqual(
            dropped_by_id["F-1-qa-2"]["cited_paths"],
            ["tests/test_validator.py", "src/validator.py"],
        )
        self.assertEqual(dropped_by_id["F-1-qa-6"]["owning_packages"], ["P2"])

        filtered_md = read(md_out)
        self.assertIn("# QA Report: TOY-1 — round 1", filtered_md)
        self.assertIn("| unit | 10 | 2 |", filtered_md)
        self.assertIn("## Tests run", filtered_md)
        self.assertIn("### F-1-qa-1", filtered_md)
        self.assertIn("### F-1-qa-3", filtered_md)
        self.assertIn("### F-1-qa-4", filtered_md)
        self.assertIn("### F-1-qa-5", filtered_md)
        self.assertNotIn("### F-1-qa-2", filtered_md)
        self.assertNotIn("### F-1-qa-6", filtered_md)
        self.assertIn("## Filtered out of scope", filtered_md)
        self.assertIn("- F-1-qa-2: exclusive_to_sibling_package", filtered_md)
        self.assertIn("- F-1-qa-6: exclusive_to_sibling_package", filtered_md)

        log_doc = json.loads(read(log_out))
        self.assertEqual((log_doc["kept_count"], log_doc["dropped_count"]), (4, 2))

        # JSON input (`{"findings": [...]}`) filtering
        json_in = os.path.join(self.run_dir, "findings.json")
        json_out = os.path.join(self.run_dir, "findings.filtered.json")
        write(json_in, json.dumps({
            "findings": [
                {"id": "F-1", "fingerprint": "p2-only", "claim": "C2", "summary": "Bug in `src/validator.py:9`"},
                {"id": "F-2", "fingerprint": "p1-own", "claim": "C1", "summary": "Bug in `src/parser.py:3`"},
                {"id": "F-3", "fingerprint": "unclaimed", "claim": "C2", "summary": "Bug in `src/common.py:7`"},
            ]
        }))
        js_res = self.filter_json("--run", self.run_dir, "--package", "P1", "--in", json_in, "--out", json_out)
        self.assertEqual((js_res["kept_count"], js_res["dropped_count"]), (2, 1))
        js_doc = json.loads(read(json_out))
        self.assertEqual([f["id"] for f in js_doc["findings"]], ["F-2", "F-3"])
        self.assertEqual(js_doc["filtered_out_of_scope"][0]["id"], "F-1")

        # Top-level JSON list `[...]` input + in-place `--in == --out` atomic filtering
        arr_path = os.path.join(self.run_dir, "arr-findings.json")
        write(arr_path, json.dumps([
            {"id": "F-10", "fp": "sib-only", "files": ["tests/test_validator.py"], "summary": "Validator test"},
            {"id": "F-11", "fp": "own-file", "files": ["src/parser.py"], "summary": "Parser bug"},
        ]))
        arr_res = self.filter_json("--run", self.run_dir, "--package", "P1", "--in", arr_path, "--out", arr_path)
        self.assertEqual((arr_res["kept_count"], arr_res["dropped_count"]), (1, 1))
        self.assertEqual([f["id"] for f in json.loads(read(arr_path))["findings"]], ["F-11"])

    def test_pre_pr_procedural_false_positives_vs_real_security_and_code_findings(self):
        md_in = os.path.join(self.run_dir, "security-and-qa.md")
        md_out = os.path.join(self.run_dir, "security-and-qa.out.md")
        write(md_in, """# Build Findings
## Findings
### F-1-qa-1  fingerprint: env-not-pushed  blocking: yes
- claim: spec
- category: env
- severity: medium
- observed: Feature branch has not been pushed to origin yet.
- expected: Branch pushed to origin.

### F-1-qa-2  fingerprint: env-no-pr  blocking: yes
- claim: spec
- category: implementation-bug
- severity: medium
- observed: There is no open pull request for this branch.
- expected: Open PR exists.

### F-1-sec-1  fingerprint: cors-origin-wildcard  blocking: yes
- claim: C1
- category: security
- severity: high
- observed: Branch has not been pushed to origin and wildcard PR origin header allows reflection.
- expected: Strict origin allowlist.

### F-1-qa-3  fingerprint: code-mentions-origin-and-pr  blocking: yes
- claim: C1
- category: implementation-bug
- severity: high
- observed: `src/parser.py:22` crashes when branch is not pushed to origin during PR metadata parse.
- expected: Graceful fallback.

### F-1-qa-4  fingerprint: assertion-error-no-path  blocking: yes
- claim: C1
- category: implementation-bug
- severity: high
- observed: Branch has not been pushed to origin; test failed with AssertionError: expected 200 got 500.
- expected: Exit 0.
""")

        res = self.filter_json("--run", self.run_dir, "--package", "P1", "--in", md_in, "--out", md_out)
        self.assertEqual((res["kept_count"], res["dropped_count"]), (3, 2))
        dropped_ids = [d["id"] for d in res["filtered_out_of_scope"]]
        self.assertEqual(dropped_ids, ["F-1-qa-1", "F-1-qa-2"])
        self.assertTrue(all(d["reason"] == "pre_pr_procedural" for d in res["filtered_out_of_scope"]))

        kept_md = read(md_out)
        self.assertIn("### F-1-sec-1", kept_md)
        self.assertIn("### F-1-qa-3", kept_md)
        self.assertIn("### F-1-qa-4", kept_md)

        # Once a PR is open in stage `nurse` (without `--pre-pr`), missing-push findings are NOT dropped!
        write(os.path.join(self.run_dir, "status.json"), json.dumps({
            "key": "TOY-1", "mode": "code", "stage": "nurse", "round": 1,
            "pr": {"number": 42, "url": "https://example.test/pull/42", "draft": False},
        }))
        post_pr_out = os.path.join(self.run_dir, "post-pr.out.md")
        res_post = self.filter_json("--run", self.run_dir, "--in", md_in, "--out", post_pr_out)
        self.assertEqual((res_post["kept_count"], res_post["dropped_count"]), (5, 0))


class PainPointsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-pain-points-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.fhome = os.path.join(self.tmp, "home")
        os.makedirs(self.fhome, exist_ok=True)

    def pp_json(self, *args):
        code, out, err = run_script("pain_points.py", *args)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def seed_clean_run(self, key="CLEAN-1"):
        rdir = os.path.join(self.fhome, key)
        os.makedirs(rdir, exist_ok=True)
        write(os.path.join(rdir, "status.json"), json.dumps({
            "key": key,
            "mode": "code",
            "stage": "learn",
            "round": 1,
            "lane": None,
            "pr": {"number": 10, "url": "https://example.test/pull/10", "draft": False, "merged_sha": "abcdef123456"},
            "nurse": {"done": True, "passes": 1, "last_head": "abcdef12", "retries": {}, "blocked": None},
            "sanity": {"verdict": "MATCH"},
            "costs": {"spawns": 6, "wall_minutes": 18, "cost_usd": 0.42},
            "gaps": [],
            "history": [
                {"ts": "2026-12-30T01:00:00Z", "event": "created from /factory"},
                {"ts": "2026-12-30T01:05:00Z", "event": "gated pending_gate=merge from nurse"},
                {"ts": "2026-12-30T01:15:00Z", "event": "gate merge go"},
            ],
        }))
        write(os.path.join(rdir, "run.log"), "\n".join([
            "2026-12-30T01:00:05Z spec start round=1",
            "2026-12-30T01:03:00Z checkpoint round=1 spawns=6/60 wall=18/240min inner=0/3 round_wall=18/60min",
            "2026-12-30T01:20:00Z learn transition sentinel -> learn",
        ]) + "\n")
        write(os.path.join(rdir, "verification", "round-1.md"), "# Verification round 1 — %s\nverdict: CLEAN\n" % key)
        write(os.path.join(rdir, "verification", "ledger.json"), "{}\n")
        write(os.path.join(rdir, "nurse", "log.md"), "2026-12-30T01:04:00Z pass=1 head=abcdef1 green\n")
        write(os.path.join(rdir, "sentinel", "log.md"), "2026-12-30T01:19:00Z pass=1 state=healthy remaining=0\n")
        return rdir

    def test_clean_round_one_skips_retrospector_and_clock_advances_on_no_pain_points(self):
        rdir = self.seed_clean_run("CLEAN-1")
        res = self.pp_json("--run", rdir, "--home", self.fhome)
        self.assertFalse(res["should_run_retrospector"])
        self.assertEqual(res["strong_signals"], [])
        self.assertEqual(res["soft_signals"], [])
        self.assertEqual(res["recurring_fingerprints"], [])
        self.assertTrue(os.path.isfile(os.path.join(rdir, "pain_points.json")))

        # Verify learner's zero-spawn `learn done (no pain points)` event advances `clock.py` to `done`!
        st = json.loads(read(os.path.join(rdir, "status.json")))
        st["history"].append({"ts": "2026-12-30T01:20:05Z", "event": "learn done (no pain points)"})
        write(os.path.join(rdir, "status.json"), json.dumps(st))
        code, c_out, c_err = run_script("clock.py", "burst", "--run", rdir, "--apply", "--now", "2026-12-30T01:20:10Z")
        self.assertEqual(code, 0, c_out + c_err)
        b_doc = json.loads(c_out)
        self.assertEqual((b_doc["final_stage"], b_doc["waiting"]), ("done", True))

    def test_strong_signals_trigger_retrospector_on_single_run(self):
        # 1. escalation.md
        r_esc = self.seed_clean_run("STRONG-ESC")
        write(os.path.join(r_esc, "escalation.md"), "# Escalation\n- max_rounds reached (5/5)\n")
        res_esc = self.pp_json("--run", r_esc, "--home", self.fhome)
        self.assertTrue(res_esc["should_run_retrospector"])
        self.assertIn("escalation", {s["category"] for s in res_esc["strong_signals"]})

        # 2. sentinel/anomaly-1.md
        r_anom = self.seed_clean_run("STRONG-ANOM")
        write(os.path.join(r_anom, "sentinel", "anomaly-1.md"), "# Anomaly 1\nerror_ratio > 2x\n")
        res_anom = self.pp_json("--run", r_anom, "--home", self.fhome)
        self.assertTrue(res_anom["should_run_retrospector"])
        self.assertIn("sentinel_anomaly", {s["category"] for s in res_anom["strong_signals"]})

        # 3. nurse_fix_loops: 1 loop is soft (False), 2+ loops is strong (True)
        r_nurse = self.seed_clean_run("STRONG-NURSE")
        write(os.path.join(r_nurse, "nurse", "ci-findings.md"), "### F-1-ci-1  fingerprint: ci-lint\n- triage: loop\n")
        res_n1 = self.pp_json("--run", r_nurse, "--home", self.fhome)
        self.assertFalse(res_n1["should_run_retrospector"])
        self.assertEqual([s["category"] for s in res_n1["soft_signals"]], ["nurse_fix_loops"])

        write(os.path.join(r_nurse, "nurse", "review-findings.md"), "### F-2-R1  fingerprint: rev-1\n- triage: loop\n")
        res_n2 = self.pp_json("--run", r_nurse, "--home", self.fhome)
        self.assertTrue(res_n2["should_run_retrospector"])
        self.assertIn("nurse_fix_loops", {s["category"] for s in res_n2["strong_signals"]})

        # 4. repeated open fingerprint in ledger.json
        r_led = self.seed_clean_run("STRONG-LEDGER")
        write(os.path.join(r_led, "verification", "ledger.json"), json.dumps({
            "c2-word-accepted": {"claim": "C2", "rounds": [1, 2], "status": "open", "ticket": None}
        }))
        res_led = self.pp_json("--run", r_led, "--home", self.fhome)
        self.assertTrue(res_led["should_run_retrospector"])
        self.assertIn("repeated_findings", {s["category"] for s in res_led["strong_signals"]})

        # 5. over: wall in run.log
        r_over = self.seed_clean_run("STRONG-OVER")
        write(os.path.join(r_over, "run.log"), "2026-12-30T02:00:00Z checkpoint round=1 wall=250/240min\nover: wall\n")
        res_over = self.pp_json("--run", r_over, "--home", self.fhome)
        self.assertTrue(res_over["should_run_retrospector"])
        self.assertIn("slow_or_over_budget_round", {s["category"] for s in res_over["strong_signals"]})

        # 6. consolidation-conflicts.json, pr_or_split_failure, and manual_resume (strong vs >60m gate soft)
        r_conf = self.seed_clean_run("STRONG-CONF")
        write(os.path.join(r_conf, "build", "round-1", "consolidation-conflicts.json"), json.dumps({"reason": "merge_conflict"}))
        res_conf = self.pp_json("--run", r_conf, "--home", self.fhome)
        self.assertTrue(res_conf["should_run_retrospector"])
        self.assertIn("repeated_findings", {s["category"] for s in res_conf["strong_signals"]})

        r_pr = self.seed_clean_run("STRONG-PR")
        st_pr = json.loads(read(os.path.join(r_pr, "status.json")))
        st_pr["sanity"]["verdict"] = "MISMATCHES"
        st_pr["history"].append({"ts": "2026-12-30T02:00:00Z", "event": "resync pr #10 (OPEN)"})
        write(os.path.join(r_pr, "status.json"), json.dumps(st_pr))
        res_pr = self.pp_json("--run", r_pr, "--home", self.fhome)
        self.assertTrue(res_pr["should_run_retrospector"])
        self.assertTrue({"pr_or_split_failure", "manual_resume"}.issubset({s["category"] for s in res_pr["strong_signals"]}))

        r_gate = self.seed_clean_run("SOFT-GATE")
        st_gate = json.loads(read(os.path.join(r_gate, "status.json")))
        st_gate["history"] = [
            {"ts": "2026-12-30T01:00:00Z", "event": "gated pending_gate=merge from nurse"},
            {"ts": "2026-12-30T02:35:00Z", "event": "gate merge go"},
        ]
        write(os.path.join(r_gate, "status.json"), json.dumps(st_gate))
        res_gate = self.pp_json("--run", r_gate, "--home", self.fhome)
        self.assertFalse(res_gate["should_run_retrospector"])
        self.assertEqual([s["category"] for s in res_gate["soft_signals"]], ["manual_resume"])

    def test_normalization_cross_run_recurrence_and_anti_recursion_guard(self):
        r1 = self.seed_clean_run("ABC-1")
        write(
            os.path.join(r1, "run.log"),
            "2026-12-30T01:05:00Z spec slow: round 1 took 75 min, target 60 "
            "(uuid 11111111-2222-3333-4444-555555555555, sha deadbeef1234, pr #12, run ABC-1)\n",
        )

        # 1st occurrence alone -> soft signal only, should_run_retrospector is False
        res1 = self.pp_json("--run", r1, "--home", self.fhome)
        self.assertFalse(res1["should_run_retrospector"])
        self.assertEqual(len(res1["soft_signals"]), 1)
        fp1 = res1["soft_signals"][0]["fingerprint"]
        self.assertTrue(fp1.startswith("pp-slow_or_over_budget_round-"))
        self.assertEqual(res1["recurring_fingerprints"], [])

        # Add a self-improvement sibling run (`improvement_for: "ABC-1"`) AND a `LEARN-1` run with the SAME soft signal!
        r_imp = self.seed_clean_run("IMP-1")
        st_imp = json.loads(read(os.path.join(r_imp, "status.json")))
        st_imp["improvement_for"] = "ABC-1"
        write(os.path.join(r_imp, "status.json"), json.dumps(st_imp))
        write(
            os.path.join(r_imp, "run.log"),
            "2026-12-30T03:10:00Z spec slow: round 1 took 81 min, target 60 "
            "(uuid 22222222-3333-4444-5555-666666666666, sha abcdef012345, pr #44, run IMP-1)\n",
        )
        write(os.path.join(r_imp, "escalation.md"), "# Escalation\n- even a strong signal on IMP-1 must not recurse\n")

        r_learn = self.seed_clean_run("LEARN-7")
        write(
            os.path.join(r_learn, "run.log"),
            "2026-12-30T04:10:00Z spec slow: round 1 took 90 min, target 60 "
            "(uuid 33333333-4444-5555-6666-777777777777, sha 9876543210ab, pr #55, run LEARN-7)\n",
        )

        # Self-improvement runs MUST be excluded from ABC-1's recurrence counts!
        res1_with_imp = self.pp_json("--run", r1, "--home", self.fhome)
        self.assertFalse(res1_with_imp["should_run_retrospector"])
        self.assertEqual(res1_with_imp["recurring_fingerprints"], [])

        # Running pain_points.py on IMP-1 returns False unless --force is passed!
        res_imp = self.pp_json("--run", r_imp, "--home", self.fhome)
        self.assertTrue(res_imp["is_improvement_run"])
        self.assertFalse(res_imp["should_run_retrospector"])
        self.assertIn("improvement_for=ABC-1", res_imp["reason"])

        res_imp_force = self.pp_json("--run", r_imp, "--home", self.fhome, "--force")
        self.assertTrue(res_imp_force["should_run_retrospector"])

        # Now add a real 2nd non-improvement run `XYZ-99` with different UUID, timestamp, SHA, round, and PR #!
        r2 = self.seed_clean_run("XYZ-99")
        write(
            os.path.join(r2, "run.log"),
            "2026-12-31T18:45:59Z spec slow: round 2 took 94 min, target 60 "
            "(uuid aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee, sha cafebabe9999, pr #209, run XYZ-99)\n",
        )

        res2 = self.pp_json("--run", r2, "--home", self.fhome)
        self.assertEqual(len(res2["soft_signals"]), 1)
        fp2 = res2["soft_signals"][0]["fingerprint"]
        self.assertEqual(fp1, fp2)
        self.assertTrue(res2["should_run_retrospector"])
        self.assertEqual(len(res2["recurring_fingerprints"]), 1)
        rec = res2["recurring_fingerprints"][0]
        self.assertEqual((rec["fingerprint"], rec["count"], rec["runs"]), (fp1, 2, ["ABC-1", "XYZ-99"]))


class WaveCRolloutMergeResilienceTest(Base):
    def clock_json(self, *args):
        code, out, err = run_script("clock.py", *args)
        self.assertEqual(code, 0, out + err)
        return json.loads(out)

    def write_run_status(self, **overrides):
        st = {
            "key": "TOY-1",
            "profile": "discovered",
            "mode": "code",
            "stage": "sentinel",
            "round": 1,
            "lane": None,
            "repo": {"path": None, "remote": "owner/repo", "base": "main", "base_sha": None},
            "branch": {"name": "feat-toy-1", "pushed_sha": "abc12345"},
            "ticket": {"url": "https://example.test/TOY-1", "summary": "Staged rollout", "size": "S"},
            "pr": {
                "number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T00:00:00Z", "merged_sha": "deadbeef",
            },
            "nurse": {"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
            "review": {"last_seen": None, "open_items": 0},
            "sanity": {"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T00:05:00Z"},
            "sentinel": {"live_at": None, "window_end": None, "passes": 0},
            "gates": ["merge"],
            "pending_gate": None,
            "overrides": {},
            "instructions": [],
            "gaps": [],
            "lock": {"owner": None, "since": None},
            "costs": {"spawns": 0, "by_stage": {}, "wall_minutes": 0},
            "history": [{"ts": "2026-01-01T00:00:00Z", "event": "created"}],
        }
        st.update(overrides)
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st, indent=2) + "\n")
        return st

    def test_multi_env_rollout_progression_periodic_recheck_and_anomaly(self):
        self.configure({
            "sentinel": {
                "window_minutes": 10,
                "recheck_minutes": 15,
                "environments": [
                    "dev",
                    {"name": "staging", "soak_minutes": 20, "recheck_minutes": 15},
                    {"name": "prod", "soak_minutes": 30, "recheck_minutes": 15},
                ],
            },
        })
        self.write_run_status(stage="sentinel")

        # 1. Starts at wait_deploy (phase: release, env: dev).
        d0 = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T01:00:00Z")
        self.assertEqual(d0["action"], "wait_deploy")
        self.assertEqual(d0["rollout"], {"phase": "release", "env": "dev", "index": 0, "total": 3})

        # 2. sentinel-update --env dev --live-at T0 -> wait_soak (phase: soak, env: dev).
        self.clock_json(
            "sentinel-update", "--run", self.run_dir, "--env", "dev",
            "--live-at", "2026-01-01T01:00:00Z", "--version", "v1.2.3", "--now", "2026-01-01T01:00:00Z",
        )
        d_soak = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T01:04:00Z")
        self.assertEqual(d_soak["action"], "wait_soak")
        self.assertEqual(
            d_soak["rollout"],
            {"phase": "soak", "env": "dev", "remaining_minutes": 6, "index": 0, "total": 3},
        )

        # 3. At T0 + 11m -> run_sentinel (phase: check, env: dev) + burst formats next_command.
        d_chk = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T01:11:00Z")
        self.assertEqual((d_chk["action"], d_chk["next_stage"]), ("run_sentinel", "sentinel"))
        self.assertEqual(d_chk["rollout"], {"phase": "check", "env": "dev", "index": 0, "total": 3})
        b_chk = self.clock_json("burst", "--run", self.run_dir, "--now", "2026-01-01T01:11:00Z")
        self.assertEqual(
            (b_chk["stopped_on"], b_chk["handler"], b_chk["next_command"], b_chk["waiting"]),
            ("run_sentinel", "deploy-sentinel", "deploy-sentinel TOY-1 --env dev", False),
        )

        # 4. sentinel-update --env dev --checked --settled --now T0+11m -> frontier advances to staging (release).
        self.clock_json(
            "sentinel-update", "--run", self.run_dir, "--env", "dev",
            "--checked", "--settled", "--now", "2026-01-01T01:11:00Z",
        )
        d_stg_rel = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T01:12:00Z")
        self.assertEqual(d_stg_rel["action"], "wait_deploy")
        self.assertEqual(d_stg_rel["rollout"], {"phase": "release", "env": "staging", "index": 1, "total": 3})

        # 5. staging goes live at T0+12m (soaks 20m until T0+32m); at T0+27m (>= 15m since dev at T0+11m) -> recheck dev!
        self.clock_json(
            "sentinel-update", "--run", self.run_dir, "--env", "staging",
            "--live-at", "2026-01-01T01:12:00Z", "--now", "2026-01-01T01:12:00Z",
        )
        d_rechk = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T01:27:00Z")
        self.assertEqual(d_rechk["action"], "run_sentinel")
        self.assertEqual(
            d_rechk["rollout"],
            {"phase": "recheck", "env": "dev", "frontier_env": "staging", "index": 0, "total": 3},
        )
        self.assertIn("periodic recheck due on dev while staging bakes", d_rechk["reason"])

        # Refreshing dev check at T0+27m returns clock to staging wait_soak (5m left).
        self.clock_json("sentinel-update", "--run", self.run_dir, "--env", "dev", "--checked", "--now", "2026-01-01T01:27:00Z")
        d_stg_soak = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T01:27:00Z")
        self.assertEqual((d_stg_soak["action"], d_stg_soak["rollout"]["env"], d_stg_soak["rollout"]["remaining_minutes"]),
                         ("wait_soak", "staging", 5))

        # recheck_minutes=0 disables periodic recheck on an environment even after 60m.
        self.configure({
            "sentinel": {
                "environments": [
                    {"name": "dev", "soak_minutes": 10, "recheck_minutes": 0},
                    {"name": "staging", "soak_minutes": 20, "recheck_minutes": 15},
                    {"name": "prod", "soak_minutes": 30, "recheck_minutes": 15},
                ],
            },
        })
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T01:30:00Z")["action"], "wait_soak")
        self.configure({
            "sentinel": {
                "window_minutes": 10,
                "recheck_minutes": 15,
                "environments": [
                    "dev",
                    {"name": "staging", "soak_minutes": 20, "recheck_minutes": 15},
                    {"name": "prod", "soak_minutes": 30, "recheck_minutes": 15},
                ],
            },
        })

        # Anomaly file immediately overrides multi-env rollout with incident.
        anom_path = os.path.join(self.run_dir, "sentinel", "anomaly-1.md")
        write(anom_path, "# Anomaly 1\n")
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T01:28:00Z")["action"], "incident")
        os.remove(anom_path)

        # 6. Settle staging at T0+33m and prod (live T0+34m, post-soak check T0+65m) -> complete -> learn!
        self.clock_json("sentinel-update", "--run", self.run_dir, "--env", "staging", "--checked", "--settled", "--now", "2026-01-01T01:33:00Z")
        self.clock_json("sentinel-update", "--run", self.run_dir, "--env", "prod", "--live-at", "2026-01-01T01:34:00Z", "--now", "2026-01-01T01:34:00Z")
        # Refresh dev & staging at T0+55m while prod soaks, then check prod at T0+65m (without --settled to test auto-stamp).
        self.clock_json("sentinel-update", "--run", self.run_dir, "--env", "dev", "--checked", "--now", "2026-01-01T01:55:00Z")
        self.clock_json("sentinel-update", "--run", self.run_dir, "--env", "staging", "--checked", "--now", "2026-01-01T01:55:00Z")
        d_prod_chk = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T02:05:00Z")
        self.assertEqual((d_prod_chk["action"], d_prod_chk["rollout"]["phase"], d_prod_chk["rollout"]["env"]),
                         ("run_sentinel", "check", "prod"))

        # Simulate a stage entry with live_at + last_checked_at >= soak_end but soak_settled=False before transition.
        st_pre = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st_pre["sentinel"]["stages"]["prod"] = {
            "live_at": "2026-01-01T01:34:00Z", "version": "v1.2.3",
            "last_checked_at": "2026-01-01T02:05:00Z",
            "soak_settled": False, "soak_settled_at": None, "passes": 1, "healthy": True,
        }
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_pre))

        d_done = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T02:05:00Z")
        self.assertEqual((d_done["action"], d_done["next_stage"]), ("advance", "learn"))
        self.assertEqual(d_done["rollout"], {"phase": "complete", "environments": ["dev", "staging", "prod"]})

        b_fin = self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T02:06:00Z")
        self.assertEqual((b_fin["final_stage"], b_fin["stopped_on"]), ("learn", "run_learn"))
        st_after = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertTrue(st_after["sentinel"]["stages"]["prod"]["soak_settled"])
        self.assertEqual(st_after["sentinel"]["stages"]["prod"]["soak_settled_at"], "2026-01-01T02:06:00Z")

    def test_owner_merge_and_instruction_approval_waivers(self):
        write(os.path.join(self.run_dir, "nurse", "log.md"), "2026-01-01T01:10:00Z pass=2 head=abc1234 green\n")

        # 1. Owner-merge: config.pr_require_approvals=False + steps.request_reviewers=False waives unchecked approvals!
        self.configure({"pr_require_approvals": False, "steps": {"request_reviewers": False}})
        self.write_run_status(
            stage="nurse",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            review={"last_seen": None, "open_items": 0},
            gates=["merge"],
        )
        d_gate = self.clock_json("decide", "--run", self.run_dir)
        self.assertEqual((d_gate["action"], d_gate["gate"], d_gate["next_stage"]), ("open_gate", "merge", "gated"))

        self.write_run_status(
            stage="nurse",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            review={"last_seen": None, "open_items": 0},
            gates=[],
        )
        d_mrg = self.clock_json("decide", "--run", self.run_dir)
        self.assertEqual((d_mrg["action"], d_mrg["next_stage"]), ("merge", "merge"))

        # Open review items or missing post-ready green pass STILL block even in owner-merge mode!
        self.write_run_status(
            stage="nurse",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            review={"last_seen": None, "open_items": 1},
            gates=[],
        )
        self.assertIn("review.open_items > 0", self.clock_json("decide", "--run", self.run_dir)["blockers"])

        # When steps.request_reviewers is True, pr_require_approvals=False alone does NOT waive approvals.
        self.configure({"pr_require_approvals": False, "steps": {"request_reviewers": True}})
        self.write_run_status(
            stage="nurse",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            review={"last_seen": None, "open_items": 0},
            gates=[],
        )
        self.assertIn("required approvals not yet checked", self.clock_json("decide", "--run", self.run_dir)["blockers"])

        # 2. Instruction "waive approvals" waives approvals for that round (and resets on round 2).
        self.configure({})
        self.write_run_status(
            stage="nurse", round=1,
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            review={"last_seen": None, "open_items": 0, "approvals": 0, "required_approvals": 2},
            instructions=["waive approvals"],
            gates=[],
        )
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "merge")

        self.write_run_status(
            stage="nurse", round=2,
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            review={"last_seen": None, "open_items": 0, "approvals": 0, "required_approvals": 2},
            instructions=["waive approvals"],
            history=[
                {"ts": "2026-01-01T01:06:00Z", "event": "applied: waive approvals"},
                {"ts": "2026-01-01T01:08:00Z", "event": "ci-findings -> prepare round 2"},
            ],
            gates=[],
        )
        self.assertIn("approvals 0/2", self.clock_json("decide", "--run", self.run_dir)["blockers"])

    def test_merge_queue_per_head_dedup_and_stale_retry(self):
        self.configure({"merge_stale_seconds": 900})
        self.write_run_status(
            stage="merge",
            branch={"name": "feat-toy-1", "pushed_sha": "abc12345"},
            nurse={"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:00:00Z", "merged_sha": None},
            gates=[],
        )
        m_req = self.clock_json("mark-merge-requested", "--run", self.run_dir, "--head", "abc12345", "--now", "2026-01-01T02:00:00Z")
        self.assertEqual(m_req["merge_requested_head"], "abc12345")

        # At T0 + 300s -> wait_merge_queue (and burst reports waiting=True!).
        d_wait = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T02:05:00Z")
        self.assertEqual((d_wait["action"], d_wait["next_stage"]), ("wait_merge_queue", "merge"))
        self.assertEqual(d_wait["blockers"], ["merge in flight for abc1234 (300s/900s)"])
        b_wait = self.clock_json("burst", "--run", self.run_dir, "--now", "2026-01-01T02:05:00Z")
        self.assertEqual((b_wait["stopped_on"], b_wait["waiting"], b_wait["handler"]), ("wait_merge_queue", True, None))

        # At T0 + 901s -> stale retry returns merge!
        d_retry = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T02:15:01Z")
        self.assertEqual((d_retry["action"], d_retry["next_stage"]), ("merge", "sentinel"))
        self.assertIn("merge request stale (901s >= 900s); retrying merge", d_retry["reason"])

        # Pushing a new head def67890 resets immediately at T0 + 300s without waiting 900s!
        st = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st["nurse"]["last_head"] = "def67890"
        st["branch"]["pushed_sha"] = "def67890"
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st))
        d_new_head = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T02:05:00Z")
        self.assertEqual(d_new_head["action"], "merge")
        self.assertNotIn("stale", d_new_head["reason"])

        # Also deduplicates in un-gated `stage == "nurse"` when merge was already requested for current head.
        write(os.path.join(self.run_dir, "nurse", "log.md"), "2026-01-01T01:10:00Z pass=1 head=def6789 green\n")
        self.write_run_status(
            stage="nurse",
            branch={"name": "feat-toy-1", "pushed_sha": "def67890"},
            nurse={"done": True, "passes": 1, "last_head": "def67890", "retries": {}, "blocked": None},
            sanity={"verdict": "MATCH", "head": "def67890", "body_hash": "h", "checked_at": "2026-01-01T00:05:00Z"},
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            review={"last_seen": None, "open_items": 0, "approvals": 1, "required_approvals": 1},
            gates=[],
        )
        self.clock_json("mark-merge-requested", "--run", self.run_dir, "--now", "2026-01-01T02:00:00Z")
        self.assertEqual(
            self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T02:03:00Z")["action"],
            "wait_merge_queue",
        )

    def test_pending_ci_rebase_suppression(self):
        origin = os.path.join(self.tmp, "ci-origin.git")
        repo = os.path.join(self.tmp, "ci-repo")
        os.makedirs(origin)
        git(origin, "init", "--bare", "-q")
        os.makedirs(repo)
        git(repo, "init", "-q")
        git(repo, "checkout", "-q", "-b", "main")
        git(repo, "remote", "add", "origin", origin)
        write(os.path.join(repo, "a.txt"), "v1\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "v1")
        git(repo, "push", "-q", "-u", "origin", "main")

        git(repo, "checkout", "-q", "-b", "feat-ci")
        write(os.path.join(repo, "b.txt"), "feat\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "feat")
        feat_sha = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], universal_newlines=True).strip()

        # Advance origin/main ahead of feat-ci merge-base.
        git(repo, "checkout", "-q", "main")
        write(os.path.join(repo, "a.txt"), "v2\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "v2")
        git(repo, "push", "-q", "origin", "main")
        git(repo, "checkout", "-q", "feat-ci")

        # 1. Latest nurse/log.md line for current head is `pending 3` -> suppresses rebase and returns wait_nurse!
        log_md = os.path.join(self.run_dir, "nurse", "log.md")
        write(log_md, "2026-01-01T01:00:00Z pass=1 head=%s pending 3\n" % feat_sha[:7])
        self.write_run_status(
            stage="nurse",
            repo={"path": repo, "remote": "o/r", "base": "main", "base_sha": None},
            branch={"name": "feat-ci", "pushed_sha": feat_sha},
            pr={"number": 11, "url": "https://example.test/pull/11", "draft": True, "ready_at": None, "merged_sha": None},
            nurse={"done": False, "passes": 1, "last_head": feat_sha, "retries": {}, "blocked": None},
        )
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "wait_nurse")

        # 2. `retry` also suppresses rebase; `nurse.ci_pending: True` suppresses rebase even without log.md.
        write(log_md, "2026-01-01T01:02:00Z pass=2 head=%s retry unit-tests (1/2)\n" % feat_sha[:7])
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "wait_nurse")

        # 3. Once nurse/log.md records `green` (or `findings`), check_rebase runs and returns `rebase`!
        write(log_md, "2026-01-01T01:05:00Z pass=3 head=%s findings F-1-ci-1\n" % feat_sha[:7])
        d_reb1 = self.clock_json("decide", "--run", self.run_dir)
        self.assertEqual((d_reb1["action"], d_reb1["rebase_target"]), ("rebase", "origin/main"))

        write(log_md, "2026-01-01T01:06:00Z pass=4 head=%s green\n" % feat_sha[:7])
        d_reb2 = self.clock_json("decide", "--run", self.run_dir)
        self.assertEqual((d_reb2["action"], d_reb2["rebase_target"]), ("rebase", "origin/main"))

        # Explicit nurse.ci_pending=True holds off rebase even without log.md; ci_pending=False re-enables rebase.
        os.remove(log_md)
        st_ci = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st_ci["nurse"]["ci_pending"] = True
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_ci))
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "wait_nurse")

        st_ci["nurse"]["ci_pending"] = False
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_ci))
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "rebase")

    def test_external_merge_self_healing_from_escalated_gated_and_stopped(self):
        # 1. Escalated run with pr.merged_sha set self-heals straight to sentinel via burst --apply!
        self.configure({})
        self.write_run_status(
            stage="escalated", lane="fix",
            pr={"number": 55, "url": "https://example.test/pull/55", "draft": False,
                "ready_at": "2026-01-01T00:10:00Z", "merged_sha": "deadbeef99"},
            sentinel={"live_at": None, "window_end": None, "passes": 0},
        )
        d_esc = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T01:00:00Z")
        self.assertEqual((d_esc["action"], d_esc["next_stage"], d_esc["lane"]), ("advance", "sentinel", None))
        b_esc = self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T01:00:00Z")
        self.assertEqual((b_esc["final_stage"], b_esc["stopped_on"], b_esc["waiting"]), ("sentinel", "wait_deploy", True))

        # 2. Gated run with sentinel disabled self-heals to learn -> run_learn!
        self.configure({"steps": {"sentinel": False}})
        self.write_run_status(
            stage="gated", pending_gate="merge",
            pr={"number": 56, "url": "https://example.test/pull/56", "draft": False,
                "ready_at": "2026-01-01T00:10:00Z", "merged_sha": "feedface11"},
        )
        b_gated = self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T01:05:00Z")
        self.assertEqual((b_gated["final_stage"], b_gated["stopped_on"]), ("learn", "run_learn"))
        self.assertIsNone(json.loads(read(os.path.join(self.run_dir, "status.json")))["pending_gate"])

        # 3. Stopped run healed via `clock.py resync` when PR state is MERGED!
        self.configure({})
        self.write_run_status(
            stage="stopped",
            pr={"number": 57, "url": "https://example.test/pull/57", "draft": False,
                "ready_at": "2026-01-01T00:10:00Z", "merged_sha": None},
        )
        pr_merged = os.path.join(self.tmp, "pr57.json")
        write(pr_merged, json.dumps({"number": 57, "state": "MERGED", "mergeCommit": {"oid": "cafe1234"}}))
        rs = self.clock_json("resync", "--run", self.run_dir, "--pr-json", pr_merged, "--now", "2026-01-01T01:10:00Z")
        self.assertEqual((rs["stage"], rs["previous_stage"], rs["pr"]["merged_sha"]), ("sentinel", "stopped", "cafe1234"))

    def test_dashboard_multi_env_rollout_and_pain_points_rendering(self):
        dash_home = os.path.join(self.tmp, "dash-wave-c")
        write(os.path.join(dash_home, "config.json"), json.dumps({
            "profile": "discovered",
            "front_door": "/factory",
            "sentinel": {
                "environments": [
                    {"name": "dev", "soak_minutes": 10, "recheck_minutes": 30},
                    {"name": "staging", "soak_minutes": 20, "recheck_minutes": 30},
                    {"name": "prod", "soak_minutes": 30, "recheck_minutes": 30},
                ],
            },
        }))

        # Run A: active in sentinel (dev settled, staging soaking 12m left, prod awaiting release) + pain_points.json with XSS payload!
        r_act = os.path.join(dash_home, "ROLL-1")
        write(os.path.join(r_act, "status.json"), json.dumps({
            "key": "ROLL-1", "mode": "code", "stage": "sentinel", "round": 2,
            "ticket": {"summary": "Multi-env rollout run", "size": "M"},
            "pr": {"number": 77, "draft": False, "merged_sha": "abc777"},
            "sentinel": {
                "passes": 2,
                "stages": {
                    "dev": {
                        "live_at": "2026-12-30T01:00:00Z", "version": 'v1</script><img src=x onerror=alert(1)>',
                        "last_checked_at": "2026-12-30T01:12:00Z", "soak_settled": True,
                        "soak_settled_at": "2026-12-30T01:12:00Z", "passes": 1, "healthy": True,
                    },
                    "staging": {
                        "live_at": "2026-12-30T01:12:00Z", "version": "v1",
                        "last_checked_at": None, "soak_settled": False,
                        "soak_settled_at": None, "passes": 0, "healthy": False,
                    },
                },
            },
            "costs": {"spawns": 4, "wall_minutes": 20, "cost_usd": 0.45},
            "history": [{"ts": "2026-12-30T01:12:00Z", "event": "sentinel update"}],
        }))
        write(os.path.join(r_act, "pain_points.json"), json.dumps({
            "key": "ROLL-1",
            "should_run_retrospector": True,
            "is_improvement_run": False,
            "improvement_for": None,
            "reason": '1 strong signal(s) </script><svg onload=alert(2)>',
            "strong_signals": [{"fingerprint": "pp-nurse_fix_loops-111122223333", "category": "nurse_fix_loops"}],
            "soft_signals": [],
            "recurring_fingerprints": [{"fingerprint": "pp-nurse_fix_loops-111122223333", "count": 2, "runs": ["ROLL-0", "ROLL-1"]}],
            "summaries": [{
                "fingerprint": "pp-nurse_fix_loops-111122223333",
                "category": "nurse_fix_loops",
                "signature": "repeated nurse fix loops",
                "strong": True,
                "count": 2,
                "runs": ["ROLL-0", "ROLL-1"],
                "sample_details": ["2 nurse fix loops"],
            }],
        }))

        # Run B: completed multi-env run in Recently done
        r_done = os.path.join(dash_home, "ROLL-2")
        write(os.path.join(r_done, "status.json"), json.dumps({
            "key": "ROLL-2", "mode": "code", "stage": "done", "round": 1,
            "pr": {"number": 78, "draft": False, "merged_sha": "def888"},
            "sentinel": {"passes": 3},
            "costs": {"spawns": 3, "wall_minutes": 12, "cost_usd": 0.25},
            "history": [{"ts": "2026-12-30T01:15:00Z", "event": "transition learn -> done"}],
        }))

        code, md_out, err = run_script("dashboard.py", "--home", dash_home, "--now", "2026-12-30T01:20:00Z")
        self.assertEqual(code, 0, md_out + err)
        self.assertIn("dev: healthy -> staging: soak (12m) -> prod: release", md_out)
        self.assertIn("dev: healthy -> staging: healthy -> prod: healthy", md_out)

        html_doc = read(os.path.join(dash_home, "_dashboard.html"))
        self.assertIn("dev: healthy -&gt; staging: soak (12m) -&gt; prod: release", html_doc)
        self.assertIn("Pain Points", html_doc)
        self.assertIn("Rollout Environments", html_doc)
        self.assertNotIn("</script><img", html_doc)
        self.assertNotIn("</script><svg", html_doc)

        jcode, jout, jerr = run_script("dashboard.py", "--home", dash_home, "--json", "--now", "2026-12-30T01:20:00Z")
        self.assertEqual(jcode, 0, jout + jerr)
        jdoc = json.loads(jout)
        r1_meta = jdoc["runs"]["ROLL-1"]
        self.assertEqual(r1_meta["rollout"]["summary"], "dev: healthy -> staging: soak (12m) -> prod: release")
        self.assertTrue(r1_meta["pain_points"]["should_run_retrospector"])
        self.assertEqual((r1_meta["pain_points"]["strong_count"], r1_meta["pain_points"]["recurring_count"]), (1, 1))
        self.assertEqual(r1_meta["pain_points"]["summaries"][0]["fingerprint"], "pp-nurse_fix_loops-111122223333")

    def test_followup_bugbot_guards(self):
        import clock

        # 1. Stage directive ("skip ux") left while gated stays unapplied for the resumed stage!
        self.write_run_status(
            stage="gated", pending_gate="spec",
            pr={"number": None, "url": None, "draft": True, "ready_at": None, "merged_sha": None},
            instructions=["skip ux"],
            history=[
                {"ts": "2026-01-01T00:00:00Z", "event": "created"},
                {"ts": "2026-01-01T00:05:00Z", "event": "gated pending_gate=spec from spec"},
            ],
        )
        b_dir = self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T00:06:00Z")
        self.assertEqual(b_dir["final_stage"], "spec")
        st_spec = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual(clock.unapplied_instructions(st_spec), ["skip ux"])

        # 2. Negated waiver strings do NOT waive approvals; empty review_decision after review pass passes 0-req repos.
        write(os.path.join(self.run_dir, "nurse", "log.md"), "2026-01-01T01:10:00Z pass=2 head=abc1234 green\n")
        for neg_txt in ("do not waive approvals", "never skip reviewers", "no owner-merge", "skip reviewers", "no reviewers required"):
            self.write_run_status(
                stage="nurse",
                branch={"name": "feat-1", "pushed_sha": "abc12345"},
                pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                    "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
                nurse={"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
                sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
                review={"last_seen": None, "open_items": 0},
                instructions=[neg_txt],
                gates=[],
            )
            d_neg = self.clock_json("decide", "--run", self.run_dir)
            self.assertEqual(d_neg["action"], "wait_nurse", neg_txt)

        # Repo with zero required reviews (`review_decision: ""` populated by review-nurse) advances cleanly,
        # while `REVIEW_REQUIRED` blocks!
        self.write_run_status(
            stage="nurse",
            branch={"name": "feat-1", "pushed_sha": "abc12345"},
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            nurse={"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
            sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            review={"last_seen": "2026-01-01T01:11:00Z", "open_items": 0, "review_decision": "REVIEW_REQUIRED"},
            gates=[],
        )
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "wait_nurse")

        self.write_run_status(
            stage="nurse",
            branch={"name": "feat-1", "pushed_sha": "abc12345"},
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            nurse={"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
            sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            review={"last_seen": "2026-01-01T01:11:00Z", "open_items": 0, "review_decision": ""},
            gates=[],
        )
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "merge")

        # 3. Direct slice merge (`pr.merged_sha` set without resync) retargets status to S2 via burst --apply!
        write(os.path.join(self.run_dir, "slices.json"), json.dumps({
            "source_branch": "feat-all", "base": "main",
            "slices": [
                {"id": "S1", "branch": "feat-s1", "base_branch": "main", "pr_number": 201, "state": "open"},
                {"id": "S2", "branch": "feat-s2", "base_branch": "feat-s1", "pr_number": None, "state": "pending"},
            ],
        }))
        self.write_run_status(
            stage="merge", slice="S1",
            branch={"name": "feat-s1", "pushed_sha": "aaaa1111"},
            pr={"number": 201, "url": "https://example.test/pull/201", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": "bbbb2222"},
            gates=[],
        )
        b_slice = self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T01:20:00Z")
        self.assertEqual((b_slice["final_stage"], b_slice["stopped_on"]), ("pr", "create_pr"))
        st_s2 = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual((st_s2["slice"], st_s2["branch"]["name"], st_s2["pr"]["number"]), ("S2", "feat-s2", None))
        slices_disk = json.loads(read(os.path.join(self.run_dir, "slices.json")))
        self.assertEqual(slices_disk["slices"][0]["state"], "merged")

        # 4. sentinel-update refuses --checked / --settled when an anomaly file exists!
        os.remove(os.path.join(self.run_dir, "slices.json"))
        self.write_run_status(
            stage="sentinel",
            pr={"number": 42, "draft": False, "merged_sha": "bbbb2222"},
            sentinel={"environments": ["staging", "prod"], "stages": {}},
        )
        write(os.path.join(self.run_dir, "sentinel", "anomaly-1.md"), "# Anomaly 1\n")
        bad_code, _, bad_err = run_script(
            "clock.py", "sentinel-update", "--run", self.run_dir, "--env", "staging", "--checked", "--settled",
        )
        self.assertEqual(bad_code, 1)
        self.assertIn("anomaly", bad_err)

        # 5. dashboard.py does NOT run git fetch on remotes AND does NOT resurface config._learned after INDEX seen!
        dhome = os.path.join(self.tmp, "dash-followup")
        origin = os.path.join(self.tmp, "dash-origin.git")
        other = os.path.join(self.tmp, "dash-other")
        worker = os.path.join(self.tmp, "dash-worker")
        os.makedirs(origin)
        git(origin, "init", "--bare", "-q")
        git(origin, "symbolic-ref", "HEAD", "refs/heads/main")
        os.makedirs(worker)
        git(worker, "init", "-q")
        git(worker, "checkout", "-q", "-b", "main")
        git(worker, "remote", "add", "origin", origin)
        write(os.path.join(worker, "a.txt"), "1\n")
        git(worker, "add", "-A")
        git(worker, "commit", "-q", "-m", "1")
        git(worker, "push", "-q", "-u", "origin", "main")
        old_origin_sha = git_out(worker, "rev-parse", "origin/main").strip()

        subprocess.run(["git", "clone", "-q", origin, other], check=True)
        git(other, "checkout", "-q", "main")
        write(os.path.join(other, "a.txt"), "2\n")
        git(other, "add", "-A")
        git(other, "commit", "-q", "-m", "2")
        git(other, "push", "-q", "origin", "main")

        write(os.path.join(dhome, "config.json"), json.dumps({"_learned": {"burn_in_runs": "learned on 2026-12-01"}}))
        write(os.path.join(dhome, "_lessons", "INDEX.md"), "## Applied\n- 2026-12-30 parallel: 3\n")
        write(os.path.join(dhome, "RUN-1", "status.json"), json.dumps({
            "key": "RUN-1", "mode": "code", "stage": "verify", "round": 1,
            "repo": {"path": worker, "remote": "o/r", "base": "main", "base_sha": None},
            "branch": {"name": "main", "pushed_sha": None},
        }))

        _, md_1, _ = run_script("dashboard.py", "--home", dhome, "--now", "2026-12-30T08:00:00Z")
        self.assertEqual(git_out(worker, "rev-parse", "origin/main").strip(), old_origin_sha, "dashboard stayed read-only")
        self.assertIn("parallel: 3", md_1)
        self.assertNotIn("burn_in_runs", md_1)

        _, md_2, _ = run_script("dashboard.py", "--home", dhome, "--now", "2026-12-30T08:05:00Z")
        self.assertNotIn("## Learned since last view", md_2)
        self.assertNotIn("burn_in_runs", md_2)

        # 6. Final Bugbot polish:
        #    - gate_instruction_cursor prevents a pre-existing instruction (e.g. duplicate "go" or "skip ux")
        #      from auto-clearing a newly opened gate, and burst consumes all duplicate gate controls on resume
        #    - chronological waiver revocation ("waive approvals" then "do not waive approvals")
        #    - draft-phase last_seen (< ready_at) does NOT satisfy 0-req review check
        #    - slice retarget defaults draft=True, resets sanity/review, and advances parked stopped/escalated runs
        #    - sentinel-update --skipped marks soak_settled=True, skipped=True, healthy=False
        self.write_run_status(
            stage="gated", pending_gate="spec",
            pr={"number": None, "url": None, "draft": True, "ready_at": None, "merged_sha": None},
            instructions=["go", "go"],
            gates=["spec", "merge"],
            history=[
                {"ts": "2026-01-01T00:00:00Z", "event": "created"},
                {"ts": "2026-01-01T00:05:00Z", "event": "gated pending_gate=spec from spec"},
            ],
        )
        b_dup_go = self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T00:06:00Z")
        self.assertEqual(b_dup_go["final_stage"], "spec")
        # Later opening gate=merge must NOT auto-clear from any pre-gate instruction,
        # while a post-cursor untrimmed instruction ("  go  ") clears it cleanly:
        self.clock_json("transition", "--run", self.run_dir, "--to", "gated", "--pending-gate", "merge", "--now", "2026-01-01T01:12:00Z")
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "wait_gate")
        st_cur = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st_cur["instructions"].append("  go  ")
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_cur, indent=2) + "\n")
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "resume")

        # Waiver granted is NOT revoked by unrelated "do not skip ux" or "do not skip review comments":
        for non_rev in ("do not skip ux", "do not skip review comments", "require reviewers", "never skip reviewers"):
            self.write_run_status(
                stage="nurse",
                branch={"name": "feat-1", "pushed_sha": "abc12345"},
                pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                    "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
                nurse={"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
                sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
                review={"last_seen": "2026-01-01T01:11:00Z", "open_items": 0, "review_decision": "REVIEW_REQUIRED"},
                instructions=["waive approvals", non_rev],
                gates=[],
            )
            self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "merge", non_rev)

        # Waiver granted then revoked chronologically (including determiners/modifiers):
        for rev_txt in ("do not waive approvals", "do not waive the approvals", "never skip required approvals"):
            self.write_run_status(
                stage="nurse",
                branch={"name": "feat-1", "pushed_sha": "abc12345"},
                pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                    "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
                nurse={"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
                sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
                review={"last_seen": "2026-01-01T01:11:00Z", "open_items": 0, "review_decision": "REVIEW_REQUIRED"},
                instructions=["waive approvals", rev_txt],
                gates=[],
            )
            self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "wait_nurse", rev_txt)

        # Draft-phase last_seen (< ready_at) does NOT satisfy review check,
        # while a quiet zero-comment PR with review.checked_at >= ready_at DOES advance:
        self.write_run_status(
            stage="nurse",
            branch={"name": "feat-1", "pushed_sha": "abc12345"},
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:15:00Z", "merged_sha": None},
            nurse={"done": True, "passes": 2, "last_head": "abc12345", "retries": {}, "blocked": None},
            sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            review={"last_seen": "2026-01-01T01:11:00Z", "open_items": 0, "review_decision": ""},
            gates=[],
        )
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "wait_nurse")

        write(os.path.join(self.run_dir, "nurse", "log.md"), "2026-01-01T01:16:00Z pass=3 head=abc1234 green\n")
        self.write_run_status(
            stage="nurse",
            branch={"name": "feat-1", "pushed_sha": "abc12345"},
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:15:00Z", "merged_sha": None},
            nurse={"done": True, "passes": 3, "last_head": "abc12345", "retries": {}, "blocked": None},
            sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            review={"last_seen": None, "checked_at": "2026-01-01T01:17:00Z", "open_items": 0, "review_decision": ""},
            gates=[],
        )
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "merge")

        # Stale unapplied "waive approvals" does NOT override a later applied revocation ("applied: require approvals"):
        self.write_run_status(
            stage="nurse",
            branch={"name": "feat-1", "pushed_sha": "abc12345"},
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:15:00Z", "merged_sha": None},
            nurse={"done": True, "passes": 3, "last_head": "abc12345", "retries": {}, "blocked": None},
            sanity={"verdict": "MATCH", "head": "abc12345", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            review={"last_seen": None, "checked_at": "2026-01-01T01:17:00Z", "open_items": 0, "review_decision": "REVIEW_REQUIRED"},
            instructions=["waive approvals", "require approvals"],
            history=[
                {"ts": "2026-01-01T00:00:00Z", "event": "created"},
                {"ts": "2026-01-01T01:18:00Z", "event": "applied: require approvals"},
            ],
            gates=[],
        )
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "wait_nurse")

        # Merge-gated stacked run on S1 with S1 merged externally advances to S2,
        # while stopped/escalated stacked runs stay parked until `go`:
        write(os.path.join(self.run_dir, "slices.json"), json.dumps({
            "source_branch": "feat-all", "base": "main",
            "slices": [
                {"id": "S1", "branch": "feat-s1", "base_branch": "main", "pr_number": 201, "state": "open"},
                {"id": "S2", "branch": "feat-s2", "base_branch": "feat-s1", "pr_number": 202, "state": "open"},
            ],
        }))
        self.write_run_status(
            stage="stopped", slice="S1",
            branch={"name": "feat-s1", "pushed_sha": "aaaa1111"},
            pr={"number": 201, "url": "https://example.test/pull/201", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": "bbbb2222"},
            gates=[],
        )
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "none")
        go_stop = self.clock_json("go", "--run", self.run_dir, "--now", "2026-01-01T01:19:00Z")
        self.assertEqual(go_stop["stage"], "nurse")
        self.assertEqual(json.loads(read(os.path.join(self.run_dir, "status.json")))["slice"], "S2")

        write(os.path.join(self.run_dir, "slices.json"), json.dumps({
            "source_branch": "feat-all", "base": "main",
            "slices": [
                {"id": "S1", "branch": "feat-s1", "base_branch": "main", "pr_number": 201, "state": "open"},
                {"id": "S2", "branch": "feat-s2", "base_branch": "feat-s1", "pr_number": 202, "state": "open"},
            ],
        }))
        self.write_run_status(
            stage="gated", pending_gate="merge", slice="S1",
            branch={"name": "feat-s1", "pushed_sha": "aaaa1111"},
            pr={"number": 201, "url": "https://example.test/pull/201", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": "bbbb2222"},
            sanity={"verdict": "MATCH", "head": "aaaa1111", "body_hash": "h", "checked_at": "2026-01-01T01:00:00Z"},
            review={"last_seen": "2026-01-01T01:11:00Z", "open_items": 0, "review_decision": "APPROVED"},
            gates=["merge"],
        )
        b_esc = self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T01:20:00Z")
        self.assertEqual((b_esc["final_stage"], b_esc["stopped_on"]), ("nurse", "wait_nurse"))
        st_esc = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual((st_esc["slice"], st_esc["pr"]["number"], st_esc["pr"]["draft"]), ("S2", 202, True))
        self.assertIsNone(st_esc["sanity"]["verdict"])
        self.assertIsNone(st_esc["review"]["last_seen"])

        # Under config.pr_ready=true, retargeting S2 defaults draft=False and preserves ready_at:
        self.configure({"pr_ready": True})
        write(os.path.join(self.run_dir, "slices.json"), json.dumps({
            "source_branch": "feat-all", "base": "main",
            "slices": [
                {"id": "S1", "branch": "feat-s1", "base_branch": "main", "pr_number": 201, "state": "open"},
                {"id": "S2", "branch": "feat-s2", "base_branch": "feat-s1", "pr_number": 202, "state": "open"},
            ],
        }))
        self.write_run_status(
            stage="merge", slice="S1",
            branch={"name": "feat-s1", "pushed_sha": "aaaa1111"},
            pr={"number": 201, "url": "https://example.test/pull/201", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": "bbbb2222"},
            gates=[],
        )
        self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T01:20:00Z")
        st_ready_s2 = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual(
            (st_ready_s2["slice"], st_ready_s2["pr"]["draft"], st_ready_s2["pr"]["ready_at"]),
            ("S2", False, "2026-01-01T01:05:00Z"),
        )
        self.configure({})
        os.remove(os.path.join(self.run_dir, "slices.json"))

        # sentinel-update --skipped marks soak_settled=True, skipped=True, healthy=False:
        if os.path.exists(os.path.join(self.run_dir, "sentinel", "anomaly-1.md")):
            os.remove(os.path.join(self.run_dir, "sentinel", "anomaly-1.md"))
        self.write_run_status(
            stage="sentinel",
            pr={"number": 42, "draft": False, "merged_sha": "bbbb2222"},
            sentinel={"environments": ["staging", "prod"], "stages": {}},
        )
        sk_out = self.clock_json("sentinel-update", "--run", self.run_dir, "--env", "staging", "--skipped", "--now", "2026-01-01T02:00:00Z")
        self.assertEqual(
            (sk_out["stage_state"]["soak_settled"], sk_out["stage_state"]["skipped"], sk_out["stage_state"]["healthy"]),
            (True, True, False),
        )
        # Even 3 hours later, skipped upstream `staging` never triggers periodic recheck while `prod` awaits release:
        d_after_skip = self.clock_json("decide", "--run", self.run_dir, "--now", "2026-01-01T05:00:00Z")
        self.assertEqual((d_after_skip["action"], d_after_skip["rollout"]["env"]), ("wait_deploy", "prod"))

        # Stopped stack after `resync` (which clears pr.merged_sha) still reopens to `nurse` on S2:
        write(os.path.join(self.run_dir, "slices.json"), json.dumps({
            "source_branch": "feat-all", "base": "main",
            "slices": [
                {"id": "S1", "branch": "feat-s1", "base_branch": "main", "pr_number": 201, "state": "open"},
                {"id": "S2", "branch": "feat-s2", "base_branch": "feat-s1", "pr_number": 202, "state": "open"},
            ],
        }))
        self.write_run_status(
            stage="stopped", slice="S1",
            branch={"name": "feat-s1", "pushed_sha": "aaaa1111"},
            pr={"number": 201, "url": "https://example.test/pull/201", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": None},
            gates=[],
        )
        pr201 = os.path.join(self.tmp, "pr201.json")
        write(pr201, json.dumps({"number": 201, "state": "MERGED", "mergeCommit": {"oid": "bbbb2222"}}))
        rs_stop = self.clock_json("resync", "--run", self.run_dir, "--pr-json", pr201, "--now", "2026-01-01T02:10:00Z")
        self.assertEqual(rs_stop["stage"], "stopped")
        go_after_rs = self.clock_json("go", "--run", self.run_dir, "--now", "2026-01-01T02:11:00Z")
        self.assertEqual(go_after_rs["stage"], "nurse")
        self.assertEqual(json.loads(read(os.path.join(self.run_dir, "status.json")))["slice"], "S2")

        # Ordinary stopped stack BEFORE any slice merge still reopens to `prepare`:
        write(os.path.join(self.run_dir, "slices.json"), json.dumps({
            "source_branch": "feat-all", "base": "main",
            "slices": [
                {"id": "S1", "branch": "feat-s1", "base_branch": "main", "pr_number": 201, "state": "open"},
                {"id": "S2", "branch": "feat-s2", "base_branch": "feat-s1", "pr_number": 202, "state": "open"},
            ],
        }))
        self.write_run_status(
            stage="stopped", slice="S1",
            branch={"name": "feat-s1", "pushed_sha": "aaaa1111"},
            pr={"number": 201, "url": "https://example.test/pull/201", "draft": True,
                "ready_at": None, "merged_sha": None},
            gates=[],
        )
        go_pre_merge = self.clock_json("go", "--run", self.run_dir, "--now", "2026-01-01T02:12:00Z")
        self.assertEqual(go_pre_merge["stage"], "prepare")

        # Non-merge gate `go` and `resume_from_escalation` burst retarget S1 -> S2 cleanly:
        write(os.path.join(self.run_dir, "slices.json"), json.dumps({
            "source_branch": "feat-all", "base": "main",
            "slices": [
                {"id": "S1", "branch": "feat-s1", "base_branch": "main", "pr_number": 201, "state": "open"},
                {"id": "S2", "branch": "feat-s2", "base_branch": "feat-s1", "pr_number": 202, "state": "open"},
            ],
        }))
        self.write_run_status(
            stage="gated", pending_gate="pr", slice="S1",
            branch={"name": "feat-s1", "pushed_sha": "aaaa1111"},
            pr={"number": 201, "url": "https://example.test/pull/201", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": "bbbb2222"},
            gates=["pr"],
        )
        go_pr_gate = self.clock_json("go", "--run", self.run_dir, "--now", "2026-01-01T02:15:00Z")
        self.assertEqual(go_pr_gate["stage"], "nurse")
        self.assertEqual(json.loads(read(os.path.join(self.run_dir, "status.json")))["slice"], "S2")

        write(os.path.join(self.run_dir, "slices.json"), json.dumps({
            "source_branch": "feat-all", "base": "main",
            "slices": [
                {"id": "S1", "branch": "feat-s1", "base_branch": "main", "pr_number": 201, "state": "open"},
                {"id": "S2", "branch": "feat-s2", "base_branch": "feat-s1", "pr_number": 202, "state": "open"},
            ],
        }))
        self.write_run_status(
            stage="escalated", slice="S1",
            branch={"name": "feat-s1", "pushed_sha": "aaaa1111"},
            pr={"number": 201, "url": "https://example.test/pull/201", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": "bbbb2222"},
            costs={"spawns": 42, "by_stage": {}, "wall_minutes": 90},
            instructions=["proceed with approach B"],
            gates=[],
        )
        b_esc_res = self.clock_json("burst", "--run", self.run_dir, "--apply", "--now", "2026-01-01T02:20:00Z")
        self.assertEqual((b_esc_res["final_stage"], b_esc_res["stopped_on"]), ("nurse", "wait_nurse"))
        st_esc_after = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual(st_esc_after["slice"], "S2")
        self.assertEqual(st_esc_after["costs"]["baseline_spawns"], 42)
        self.assertEqual(clock.unapplied_instructions(st_esc_after), ["proceed with approach B"])
        # A subsequent valve trip to `escalated` stamps `escalation_instruction_cursor` so the
        # leftover unapplied directive does NOT auto-resume without a fresh human answer:
        self.clock_json("transition", "--run", self.run_dir, "--to", "escalated", "--now", "2026-01-01T02:25:00Z")
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "wait_human")
        st_esc2 = json.loads(read(os.path.join(self.run_dir, "status.json")))
        st_esc2["instructions"].append("use approach C")
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st_esc2, indent=2) + "\n")
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "resume_from_escalation")
        os.remove(os.path.join(self.run_dir, "slices.json"))

        # Final merge with no remaining slices advances even from a non-merge gate:
        self.write_run_status(
            stage="gated", pending_gate="spec",
            pr={"number": 42, "url": "https://example.test/pull/42", "draft": False,
                "ready_at": "2026-01-01T01:05:00Z", "merged_sha": "bbbb2222"},
            gates=["spec"],
        )
        self.assertEqual(self.clock_json("decide", "--run", self.run_dir)["action"], "advance")



class LightTest(Base):
    SMALL = SPEC.replace("- stakes: high (guards the rest)", "- stakes: medium (a wrong sum)")

    def setUp(self):
        super().setUp()
        write(os.path.join(self.run_dir, "spec.md"), self.SMALL)

    def status(self, **fields):
        st = {"key": "TOY-1", "mode": "code", "stage": "prepare", "round": 1, "ticket": {"size": "S"}, "history": []}
        st.update(fields)
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st))

    def decide(self, *args):
        code, out, err = run_script("light.py", "decide", "--run", self.run_dir, *args)
        self.assertEqual(code, 0, out + err)
        return out.strip()

    def recorded(self):
        st = json.loads(read(os.path.join(self.run_dir, "status.json")))
        return st.get("light"), [h["event"] for h in st.get("history", [])]

    def merged(self, n, verdict):
        write(os.path.join(self.v, "round-%d.md" % n), "# Verification round %d\nverdict: %s\n" % (n, verdict))

    def test_a_small_code_ticket_is_light_and_says_so_once(self):
        self.status()
        self.assertEqual(self.decide(), "light")
        self.assertEqual(self.decide(), "light")
        self.assertEqual(self.recorded(), (True, ["light on"]))

    def test_anything_but_a_small_code_ticket_is_full(self):
        self.status(ticket={"size": "M"})
        self.assertEqual(self.decide(), "full: size M")
        self.status(light=None, ticket={})
        self.assertEqual(self.decide(), "full: size unknown")
        self.status(mode="research")
        self.assertEqual(self.decide(), "full: mode research")
        self.status()
        self.configure({"light": {"mode": "off"}})
        self.assertEqual(self.decide(), "full: config light.mode=off")

    def test_a_high_claim_turns_a_light_run_full_for_good(self):
        self.status()
        self.assertEqual(self.decide(), "light")
        spec = os.path.join(self.run_dir, "spec.md")
        write(spec, SPEC)
        self.assertEqual(self.decide(), "full: high-stakes claim C2")
        write(spec, self.SMALL)
        self.assertEqual(self.decide(), "full", "a run that turned full stays full")
        self.assertEqual(self.recorded(), (False, ["light on", "light off: high-stakes claim C2"]))

    def test_stakes_decide_and_not_the_type_or_a_dropped_claim(self):
        self.status()
        spec = os.path.join(self.run_dir, "spec.md")
        write(spec, self.SMALL.replace("- type: negative", "- type: security"))
        self.assertEqual(self.decide(), "light", "C4 is dropped and has no stakes; C2 is a medium security claim")

    def test_a_confirmed_security_finding_turns_it_full(self):
        self.status()
        sec = os.path.join(self.run_dir, "build", "round-%d", "security.md")
        write(sec % 1, "# Security: TOY-1 — round 1\nverdict: CLEAN\ndepth: light\n")
        self.assertEqual(self.decide(), "light")
        write(sec % 10, "# Security: TOY-1 — round 10\nverdict: FINDINGS\ndepth: light\n")
        write(sec % 2, "# Security: TOY-1 — round 2\nverdict: FINDINGS\ndepth: light\n")
        self.assertEqual(self.decide(), "full: security finding in round-2")

    def test_a_large_diff_turns_it_full(self):
        self.status()
        self.assertEqual(self.decide("--changed-lines", "150"), "light")
        self.assertEqual(self.decide("--changed-lines", "151"), "full: diff 151 lines > 150")
        self.status()
        self.configure({"light": {"max_changed_lines": 400}})
        self.assertEqual(self.decide("--changed-lines", "151"), "light")

    def test_two_rounds_that_were_not_clean_turn_it_full(self):
        self.status()
        self.merged(1, "FINDINGS")
        self.merged(2, "INVALID")
        self.assertEqual(self.decide(), "light", "an INVALID round says nothing about the code")
        self.merged(3, "BLOCKED")
        self.assertEqual(self.decide(), "full: 2 rounds not clean")

    def test_spending_past_the_light_limits_turns_it_full(self):
        self.status(costs={"spawns": 25, "wall_minutes": 300})
        self.assertEqual(self.decide(), "light")
        self.status(costs={"spawns": 26})
        self.assertEqual(self.decide(), "full: spawns 26 > 25")

    def test_an_unreadable_status_exits_2_with_nothing_on_stdout(self):
        code, out, _ = run_script("light.py", "decide", "--run", self.run_dir)
        self.assertEqual((code, out), (2, ""))
        write(os.path.join(self.run_dir, "status.json"), "{")
        code, out, _ = run_script("light.py", "decide", "--run", self.run_dir)
        self.assertEqual((code, out), (2, ""))

    def test_a_light_plan_sends_ux_claims_to_the_fuzzer_and_spawns_no_stranger(self):
        self.configure({})
        self.status(light=False)
        full = self.json("plan", 1)["personas"]
        self.assertEqual(full.get("stranger"), ["C3"])
        self.status(light=True)
        light = self.json("plan", 1)["personas"]
        self.assertNotIn("stranger", light)
        self.assertIn("C3", light["fuzzer"])
        self.assertEqual(list(light), ["fuzzer"], "a light run is lean: one verifier")
        self.configure({"rigor": "standard"})
        light = self.json("plan", 1)["personas"]
        self.assertNotIn("stranger", light)
        self.assertIn("C3", light["fuzzer"])

    def test_an_explicit_rigor_wins_over_the_light_path(self):
        for tier in ("standard", "strict"):
            self.status(light=None, rigor=tier)
            self.assertEqual(self.decide(), "full: rigor " + tier)
        self.status(light=None, overrides={"rigor": "lean"})
        self.assertEqual(self.decide(), "light")

    def test_a_light_run_is_lean_but_keeps_mutation_and_its_burn_in(self):
        self.configure({"light": {"burn_in_runs": 3}})
        self.status(light=True)
        write(os.path.join(self.run_dir, "build", "round-1", "builder.md"), "# Builder\n")
        plan = self.json("plan", 1)
        self.assertEqual((plan["rigor"], plan["review"]["mutation"]["auditor"], plan["review"]["security"]["depth"]),
                         ("lean", "no", "light"))
        self.assertEqual(plan["review"]["burn_in"]["runs"]["C1"], 3)
        self.configure({"mutation": False})
        self.assertEqual(self.json("plan", 1)["not_reviewed"]["mutation"], "steps.mutation=false")
        self.configure({})
        self.status(light=False)
        self.assertEqual(self.json("plan", 1)["rigor"], "standard", "a run that turned full is not lean again")

    def test_a_new_round_turns_a_light_run_full_in_the_same_transition(self):
        for n in (1, 2):
            write(os.path.join(self.v, "round-%d.md" % n),
                  "# Verification round %d\nstarted: x finished: y\nverdict: FINDINGS\n\n## Findings\n" % n)
        self.status(light=True, stage="verify", round=2, lane="spec")
        code, out, err = run_script("clock.py", "burst", "--run", self.run_dir, "--apply", "--no-fetch")
        self.assertEqual(code, 0, out + err)
        st = json.loads(read(os.path.join(self.run_dir, "status.json")))
        self.assertEqual((st["round"], st["stage"], st["light"]), (3, "prepare", False))
        self.assertIn("light off: 2 rounds not clean", [h["event"] for h in st["history"]])

    def test_a_train_child_is_found_when_its_key_is_not_its_directory(self):
        write(os.path.join(self.run_dir, "train.json"), json.dumps({"children": [{"key": "own/repo#3"}]}))
        write(os.path.join(os.path.dirname(self.run_dir), "repo-3", "status.json"),
              json.dumps({"key": "own/repo#3", "mode": "code", "stage": "escalated", "round": 1}))
        self.status()
        code, out, err = run_script("clock.py", "decide", "--run", self.run_dir, "--no-fetch")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out)["blockers"], ["escalated child: own/repo#3"])


class ValveTest(Base):
    """The valve rules valve.sh was tested on, now evaluated by clock.py."""

    def setUp(self):
        super().setUp()
        self.st = {"key": "TOY-1", "mode": "code", "stage": "verify", "round": 2, "lane": "spec",
                   "costs": {"spawns": 10, "by_stage": {}, "wall_minutes": 30}}
        self.verdicts("FINDINGS", "FINDINGS")
        self.put("verification/ledger.json", {"a": {"rounds": [1, 2], "status": "fixed"},
                                              "b": {"rounds": [2], "status": "open"}})

    def put(self, rel, value):
        write(os.path.join(self.run_dir, rel), value if isinstance(value, str) else json.dumps(value))

    def verdicts(self, *names):
        for n, name in enumerate(names, 1):
            self.put("verification/round-%d.md" % n, "# Round\nstarted: x finished: y\nverdict: %s\n\n## Findings\n" % name)

    def blockers(self, **fields):
        self.st.update(fields)
        self.put("status.json", self.st)
        code, out, err = run_script("clock.py", "decide", "--run", self.run_dir, "--no-fetch")
        self.assertEqual(code, 0, out + err)
        dec = json.loads(out)
        self.assertEqual(dec["action"], "escalate" if dec["valve_tripped"] else "next_round", dec)
        return dec["blockers"]

    def test_a_run_under_every_limit_goes_on(self):
        self.assertEqual(self.blockers(), [])
        self.assertEqual(self.blockers(costs={"spawns": 60, "wall_minutes": 240.9}), [], "at the limit is not over it")

    def test_rounds_and_budgets_read_config_then_the_capped_raise(self):
        self.configure({"budget": {"max_rounds": 2}})
        self.assertEqual(self.blockers(), ["max_rounds reached (2/2)"])
        self.assertEqual(self.blockers(budget={"max_rounds": 3}), [], "a raise typed by a human wins")
        self.configure({"budget": {"max_agent_spawns": 4}})
        self.assertEqual(self.blockers(budget={"max_agent_spawns": 100}), ["spawns 10 > 8"], "at most twice the config")
        self.configure({"budget": None})
        self.assertEqual(self.blockers(budget={"max_wall_minutes": 9999}, costs={"wall_minutes": 481}),
                         ["wall_minutes 481 > 480"], "at most twice the default")
        self.assertEqual(self.blockers(budget={"max_sheep": 1, "max_rounds": None}, costs={}), [], "unknown keys do nothing")

    def test_a_repeat_in_the_ledger(self):
        self.put("verification/ledger.json", {
            "z": {"rounds": [3, 2, 1], "status": "open"}, "b": {"rounds": [1, 2, 3], "status": "open"},
            "twice": {"rounds": [2, 3], "status": "open"}, "old": {"rounds": [1], "status": "open"}})
        self.verdicts("FINDINGS", "FINDINGS", "FINDINGS")
        self.assertEqual(self.blockers(round=3), ['repeat open fingerprint "b" in rounds 1, 2 and 3',
                                                  'repeat open fingerprint "z" in rounds 1, 2 and 3'])
        self.put("verification/ledger.json", {"x\n\x1b[31m\x7f\u202e": {"rounds": [1, 2, 3], "status": "open"}})
        self.assertEqual(self.blockers(),
                         ['repeat open fingerprint "x\\n\\u001b[31m\\u007f\\u202e" in rounds 1, 2 and 3'])

    def test_a_repeat_in_the_ci_findings(self):
        line = "### F-2-1 fingerprint: ci-x repeat-of: %s\n"
        self.put("nurse/ci-findings.md", "# CI findings round 2\n" + line % "none")
        self.assertEqual(self.blockers(), [])
        self.put("nurse/ci-findings.md", line % "F-0-1" + "# CI findings round 1\n### F-1-1 fingerprint: b repeat-of:\n")
        self.assertEqual(self.blockers(), [], "before any section, or repeat-of left empty")
        for rnd in (1, 2):
            self.put("nurse/ci-findings.md", "# CI findings round %d\n" % rnd + line % "F-1-1")
            self.assertEqual(self.blockers(), ['repeat CI finding "ci-x" in round %d' % rnd])
        self.verdicts("FINDINGS", "FINDINGS", "FINDINGS", "FINDINGS")
        self.assertEqual(self.blockers(round=4), [], "too old")

    def test_two_bad_rounds_in_a_row(self):
        for name in ("BLOCKED", "INVALID"):
            self.verdicts(name, name)
            self.assertEqual(self.blockers(), ["two consecutive %s rounds (1, 2)" % name])
        self.verdicts("BLOCKED", "INVALID")
        self.assertEqual(self.blockers(lane="spec"), [])
        self.verdicts("BLOCKED-ish", "BLOCKED")
        self.assertEqual(self.blockers(), [], "a look-alike is no verdict")

    def test_a_decision_ends_at_the_next_heading(self):
        report = "# Builder\n\n## Decisions needed\n- (none)\n\n# Appendix\n- not a decision\n"
        self.put("build/round-2/builder.md", report)
        self.assertEqual(self.blockers(), [])
        self.put("build/round-2/builder-fix-1.md", "## Decisions needed\n- which exit code?\n")
        self.assertTrue(self.blockers())

    def test_spawns_and_wall_take_the_larger_record(self):
        row = {"stage": "spec", "role": "qa"}
        for text in (json.dumps([row] * 61), "\n".join([json.dumps(row)] * 61)):
            self.put("costs.json", text)
            self.assertEqual(self.blockers(), ["spawns 61 > 60"])
        self.put("costs.json", [dict(row, isolation="same-session")] * 61)
        self.assertEqual(self.blockers(), [], "same-session roles are not spawns")
        ck = "%s checkpoint round=2 spawns=1/60 wall=%s/240min\n"
        self.put("run.log", ck % ("2026-01-01T00:00:00Z", "250.5"))
        self.assertEqual(self.blockers(), ["wall_minutes 250 > 240"])
        self.put("run.log", ck % ("2026-01-01T00:00:00Z", "250") + ck % ("2026-01-02T00:00:00Z", "20"))
        self.assertEqual(self.blockers(), [], "the last checkpoint counts")
        self.put("run.log", ck % ("2026-01-01T00:00:00Z", "250") + "2026-01-02T00:00:00Z costs rebased spawns=1 wall=250min\n")
        self.assertEqual(self.blockers(), [], "a checkpoint of the window before the resume does not count")
        for stamp in ("stderr: 2026-01-01T00:00:00Z", "2026-13-01T00:00:00Z", "2026-01-00T00:00:00Z", "2026-01-01T24:00:00Z",
                      "2026-01-01T00:60:00Z", "2026-01-01T00:00:00.5Z", "2026-01-01T00:00:00+00:00", "20260101T000000Z",
                      " 2026-01-01T00:00:00Z", "2026-01-01T00:00:00Zx"):
            self.put("run.log", ck % (stamp, "250"))
            self.assertEqual(self.blockers(), [], stamp)

    def test_inner_passes_count_a_pass_that_left_no_report(self):
        for k in range(1, 5):
            self.put("build/round-2/fix-pass-%d.md" % k, "x")
        self.put("build/round-2/builder-fix-1.md", "x")
        self.put("build/round-2/summary.md", "outcome: complete\n")
        self.assertEqual(self.blockers(), ["inner_passes 4 > 3"])

    def test_every_condition_is_listed_in_order(self):
        self.verdicts("BLOCKED", "BLOCKED")
        self.configure({"budget": {"max_rounds": 2, "max_agent_spawns": 1, "max_wall_minutes": 1}})
        self.verdicts("FINDINGS", "BLOCKED", "BLOCKED")
        self.put("verification/ledger.json", {"b": {"rounds": [1, 2, 3], "status": "open"}})
        self.assertEqual([b.split()[0] for b in self.blockers(round=3)], ["max_rounds", "repeat", "two", "spawns", "wall_minutes"])

    def test_an_input_it_cannot_evaluate_escalates(self):
        def bad(want, **fields):
            got = self.blockers(**fields)
            self.assertEqual(len(got), 1)
            self.assertTrue(got[0].startswith("valve could not evaluate: " + want), got)
        for value in ("{", [], {"a": 1}, {"a": {"rounds": "1", "status": "open"}}, {"a": {"rounds": [1]}}):
            self.put("verification/ledger.json", value)
            bad("verification/ledger.json")
        os.remove(os.path.join(self.v, "ledger.json"))
        for text in ("", "  \n", "{oops", "[1]"):
            self.put("costs.json", text)
            bad("costs.json")
        os.remove(os.path.join(self.run_dir, "costs.json"))
        os.makedirs(os.path.join(self.v, "ledger.json"))
        bad("verification/ledger.json: not a readable file")
        os.rmdir(os.path.join(self.v, "ledger.json"))
        self.put("nurse/ci-findings.md", "# CI findings round 2\n### F-2-1 repeat-of: F-1-1\n")
        bad("nurse/ci-findings.md")
        os.remove(os.path.join(self.run_dir, "nurse", "ci-findings.md"))
        for value in ("big", [], {"max_rounds": 0}, {"max_rounds": -1}, {"max_rounds": 1.5}, {"max_cost_usd": "5"}):
            bad("status.json: budget", budget=value)
        self.st.pop("budget")
        for value in ("big", [], {"max_rounds": 0}):
            self.configure({"budget": value})
            bad("config.json: budget")
        self.configure({})
        bad("status.json: costs.spawns", costs={"spawns": "10"})

    def test_a_config_that_is_not_json_exits_2_with_nothing_on_stdout(self):
        self.put("status.json", self.st)
        for text in ("", " \n", "{oops"):
            write(os.path.join(os.path.dirname(self.run_dir), "config.json"), text)
            code, out, err = run_script("clock.py", "decide", "--run", self.run_dir, "--no-fetch")
            self.assertEqual((code, out), (2, ""))
            self.assertIn("config.json", err)


class VersionTest(Base):
    def setUp(self):
        super().setUp()
        code, out, _ = run_script("version.py")
        self.assertEqual(code, 0)
        self.cur = out.strip()
        m = re.match(r"^(\d+)\.(\d+)\.(\d+)", self.cur)
        self.assertIsNotNone(m, "VERSION must hold a semantic version, got %r" % self.cur)
        self.major, self.minor, self.patch = map(int, m.groups())

    def status(self, **fields):
        st = {"key": "TOY-1", "mode": "code", "stage": "prepare", "round": 1, "history": []}
        st.update(fields)
        write(os.path.join(self.run_dir, "status.json"), json.dumps(st))

    def stamped(self):
        st = json.loads(read(os.path.join(self.run_dir, "status.json")))
        return st.get("factory_version"), [h["event"] for h in st.get("history", [])]

    def check(self, *args):
        return run_script("version.py", "check", "--run", self.run_dir, *args)

    def test_the_version_file_matches_the_changelog_head(self):
        log = read(os.path.join(ROOT, "CHANGELOG.md"))
        first = re.search(r"^## \[([^\]]+)\]", log, re.M)
        self.assertEqual(first.group(1), self.cur)

    def test_a_new_run_is_stamped_with_a_watch_command_and_then_passes(self):
        self.status()
        code, out, err = self.check()
        self.assertEqual((code, err, out.count("\n")), (0, "", 1))
        self.assertRegex(out, r'^note: watch this run live: python3 ".*dashboard\.py" --home ".+" --watch --open\n$')
        self.assertEqual(self.stamped(), (self.cur, []))
        self.assertEqual(self.check(), (0, "", ""))

    def test_a_patch_change_passes_with_a_note(self):
        other = "%d.%d.%d" % (self.major, self.minor, self.patch + 1)
        self.status(factory_version=other)
        code, out, _ = self.check()
        self.assertEqual((code, out), (0, "note: run started on factory %s, this is factory %s\n" % (other, self.cur)))
        self.assertEqual(self.stamped(), (other, []))

    def test_a_breaking_change_stops_until_accepted(self):
        other = "%d.%d.0" % (self.major, self.minor + 1) if self.major == 0 else "%d.0.0" % (self.major + 1)
        self.status(factory_version=other)
        code, out, _ = self.check()
        self.assertEqual((code, out), (3, "run started on factory %s, this is factory %s\n" % (other, self.cur)))
        self.assertEqual(self.stamped(), (other, []))
        self.assertEqual(self.check("--accept"), (0, "", ""))
        self.assertEqual(self.stamped(), (self.cur, ["factory version accepted: %s -> %s" % (other, self.cur)]))
        self.assertEqual(self.check(), (0, "", ""))

    def test_an_unreadable_status_exits_2_with_empty_stdout(self):
        write(os.path.join(self.run_dir, "status.json"), "{not json")
        code, out, err = self.check()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("version.py: cannot read an input", err)
        write(os.path.join(self.run_dir, "status.json"), "[]")
        self.assertEqual(self.check()[0], 2)


class ForgeTest(unittest.TestCase):
    """benchmark/forge.py: pull requests and a test check on a repository whose origin is a local directory."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-forge-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.origin, self.repo = os.path.join(self.tmp, "bench", "app.git"), os.path.join(self.tmp, "work")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        git(self.repo, "symbolic-ref", "HEAD", "refs/heads/main")
        write(os.path.join(self.repo, "Makefile"), "test:\n\t@echo checking; test ! -f broken\n")
        write(os.path.join(self.repo, "notes.txt"), "one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "start")
        subprocess.run(["git", "clone", "-q", "--bare", self.repo, self.origin], check=True)
        git(self.repo, "remote", "add", "origin", self.origin)
        self.assertEqual(self.forge("init")[0], 0)

    def forge(self, *args):
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "benchmark", "forge.py"), "--repo", self.repo] + list(args),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        return r.returncode, r.stdout, r.stderr

    def json(self, *args):
        code, out, err = self.forge(*args)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def branch(self, name, files, push=True):
        git(self.repo, "checkout", "-q", "-B", name, "origin/main" if self.has_remote_main() else "main")
        for path, text in files.items():
            write(os.path.join(self.repo, path), text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "change on " + name)
        if push:
            git(self.repo, "push", "-q", "-f", "origin", name)

    def has_remote_main(self):
        git(self.repo, "fetch", "-q", "origin")
        return True

    def pr(self, head, title="A change", ready=True):
        n = self.json("create", "--base", "main", "--head", head, "--title", title, "--body", "Why.", "--draft")["number"]
        if ready:
            self.json("ready", str(n))
        return str(n)

    def main_tip(self):
        return git_out(self.origin, "rev-parse", "refs/heads/main").strip()

    def test_a_pull_request_needs_a_pushed_branch_and_starts_as_a_draft(self):
        self.branch("feature", {"a.txt": "a\n"}, push=False)
        code, _, err = self.forge("create", "--base", "main", "--head", "feature", "--title", "Add a")
        self.assertEqual(code, 1)
        self.assertIn("push", err)
        git(self.repo, "push", "-q", "origin", "feature")
        made = self.json("create", "--base", "main", "--head", "feature", "--title", "Add a", "--body", "Why.", "--draft")
        self.assertEqual((made["number"], made["state"], made["draft"]), (1, "open", True))
        seen = self.json("view", "1")
        self.assertEqual(seen["head_sha"], git_out(self.repo, "rev-parse", "feature").strip())
        self.assertEqual((seen["base"], seen["head"], seen["mergeable"], seen["body"]), ("main", "feature", True, "Why."))
        self.assertEqual(self.json("files", "1"), ["a.txt"])
        self.assertIn("+a", self.forge("diff", "1")[1])
        self.assertEqual(self.forge("create", "--base", "main", "--head", "feature", "--title", "Again")[0], 1)
        self.assertEqual([p["number"] for p in self.json("list", "--head", "feature")], [1])

    def test_the_check_runs_the_tests_once_and_keeps_the_log(self):
        self.branch("good", {"a.txt": "a\n"})
        self.branch("bad", {"broken": "x\n"})
        good, bad = self.pr("good"), self.pr("bad")
        first = self.json("checks", good)
        self.assertEqual([(c["name"], c["state"]) for c in first], [("make test", "success")])
        self.assertEqual(self.json("checks", good), first)
        failed = self.json("checks", bad)
        self.assertEqual(failed[0]["state"], "failure")
        self.assertIn("checking", self.forge("logs", failed[0]["job"])[1])
        self.assertEqual([j["name"] for j in self.json("failed-jobs", bad)], ["make test"])
        self.assertEqual(self.json("failed-jobs", good), [])

    def test_a_merge_needs_a_ready_pull_request_with_passing_tests(self):
        self.branch("good", {"a.txt": "a\n"})
        self.branch("bad", {"broken": "x\n"})
        good, bad = self.pr("good", "Add a", ready=False), self.pr("bad")
        before = self.main_tip()
        code, _, err = self.forge("merge", good)
        self.assertEqual(code, 1)
        self.assertIn("draft", err)
        code, _, err = self.forge("merge", bad)
        self.assertEqual(code, 1)
        self.assertIn("check", err)
        self.assertEqual(self.main_tip(), before)
        self.json("ready", good)
        merged = self.json("merge", good)
        self.assertEqual((merged["state"], merged["merged_sha"]), ("merged", self.main_tip()))
        self.assertEqual(git_out(self.origin, "log", "--format=%s", "-1", "main").strip(), "Add a (#1)")
        self.assertEqual(git_out(self.origin, "rev-list", "--count", before + "..main").strip(), "1")
        self.assertEqual(git_out(self.origin, "show", "main:a.txt"), "a\n")
        self.assertEqual(self.forge("merge", good)[0], 1)
        self.assertEqual(self.json("checks", good)[0]["state"], "success")

    def test_a_conflict_with_main_fails_the_check_and_the_merge(self):
        self.branch("first", {"notes.txt": "first\n"})
        self.branch("second", {"notes.txt": "second\n"})
        first, second = self.pr("first"), self.pr("second")
        old_job = self.json("checks", second)[0]["job"]
        self.json("merge", first)
        seen = self.json("view", second)
        self.assertEqual((seen["state"], seen["mergeable"]), ("open", False))
        now = self.json("checks", second)
        self.assertEqual(now[0]["state"], "failure")
        self.assertNotEqual(now[0]["job"], old_job)
        self.assertIn("conflict", self.forge("logs", now[0]["job"])[1])
        code, _, err = self.forge("merge", second)
        self.assertEqual(code, 1)
        self.assertIn("conflict", err)

    def test_comments_edits_and_search(self):
        self.branch("good", {"a.txt": "a\n"})
        n = self.pr("good", "Add a")
        self.assertEqual(self.json("comments", n), [])
        self.assertEqual(self.json("reviews", n), [])
        self.json("comment", n, "--body", "Looks fine.")
        self.assertEqual([c["body"] for c in self.json("comments", n)], ["Looks fine."])
        body = os.path.join(self.tmp, "body.md")
        write(body, "A longer text.\n")
        edited = self.json("edit", n, "--title", "Add the file a", "--body-file", body)
        self.assertEqual((edited["title"], edited["body"]), ("Add the file a", "A longer text.\n"))
        self.assertEqual([p["number"] for p in self.json("search", "file a")], [1])
        self.assertEqual(self.json("search", "nothing like it"), [])
        self.assertEqual(self.json("close", n)["state"], "closed")
        self.assertEqual(self.json("list", "--state", "open"), [])

    def test_a_remote_that_is_not_a_local_directory_is_refused(self):
        git(self.repo, "remote", "set-url", "origin", "https://example.invalid/bench/app.git")
        code, _, err = self.forge("list")
        self.assertEqual(code, 2)
        self.assertIn("local", err)



class DispatchTest(unittest.TestCase):
    """benchmark/dispatch.py: one headless session per ticket, each in its own clone. `claude` is a stand-in here."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-dispatch-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.w = os.path.join(self.tmp, "bench", "epic")
        toy, origin = os.path.join(self.w, "toy"), os.path.join(self.w, "remote", "bench", "app.git")
        os.makedirs(toy)
        git(toy, "init", "-q")
        git(toy, "symbolic-ref", "HEAD", "refs/heads/main")
        write(os.path.join(toy, "README.md"), "app\n")
        git(toy, "add", "-A")
        git(toy, "commit", "-q", "-m", "start")
        subprocess.run(["git", "clone", "-q", "--bare", toy, origin], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        git(toy, "remote", "add", "origin", origin)
        write(os.path.join(self.w, "factory", "skills", "factory", "SKILL.md"), "front door\n")
        os.makedirs(os.path.join(self.w, "home"))
        self.settings(ticket_budget=5, total_budget=10, model="some-model")
        self.seen = os.path.join(self.tmp, "seen")
        self.claude = os.path.join(self.tmp, "claude")
        write(self.claude, "#!/usr/bin/env bash\n"
              "{ pwd -P; echo \"$FACTORY_HOME\"; printf '%s\\n' \"$@\"; } >> \"$SEEN\"\n"
              "sleep \"${NAP:-0}\"\necho '{\"total_cost_usd\": 4}'\n")
        os.chmod(self.claude, 0o755)

    def settings(self, **kw):
        write(os.path.join(self.w, "bench.json"), json.dumps(kw))

    def stage(self, key, stage):
        write(os.path.join(self.w, "home", key, "status.json"), json.dumps({"key": key, "stage": stage}))

    def dispatch(self, *args, nap="0"):
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "benchmark", "dispatch.py"), "--work", self.w] + list(args),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                           env=dict(os.environ, BENCH_CLAUDE=self.claude, SEEN=self.seen, NAP=nap))
        return r.returncode, r.stdout.strip(), r.stderr

    def test_a_ticket_gets_its_own_clone_with_the_skills_and_one_session(self):
        self.assertEqual(self.dispatch("spawn", "LOCAL-2", "/factory LOCAL-2")[:2], (0, "LOCAL-2"))
        self.assertEqual(self.dispatch("wait", "--timeout", "20")[0], 0)
        clone = os.path.join(self.w, "work", "LOCAL-2")
        self.assertEqual(read(os.path.join(clone, ".claude", "skills", "factory", "SKILL.md")), "front door\n")
        self.assertEqual(git_out(clone, "status", "--porcelain").strip(), "")
        self.assertEqual(git_out(clone, "config", "user.email").strip(), "bench@example.invalid")
        seen = read(self.seen).splitlines()
        self.assertEqual(seen[:2], [os.path.realpath(clone), os.path.realpath(os.path.join(self.w, "home"))])
        self.assertIn("/factory LOCAL-2", seen)
        self.assertEqual(seen[seen.index("--model") + 1], "some-model")
        self.assertEqual(seen[seen.index("--max-budget-usd") + 1], "5")
        self.assertEqual(json.loads(read(os.path.join(self.w, "sessions", "LOCAL-2.json"))), {"total_cost_usd": 4})

    def test_status_tells_a_waiting_run_from_one_that_stopped_early(self):
        self.assertEqual(self.dispatch("status", "LOCAL-2")[1], "unknown: no session was started for LOCAL-2")
        self.dispatch("spawn", "LOCAL-2", "/factory LOCAL-2", nap="2")
        self.assertEqual(self.dispatch("status", "LOCAL-2")[1], "running")
        self.assertEqual(self.dispatch("spawn", "LOCAL-2", "/factory LOCAL-2")[:2], (0, "LOCAL-2"))
        self.dispatch("wait", "--timeout", "20")
        self.assertEqual(sorted(f for f in os.listdir(os.path.join(self.w, "sessions")) if f.endswith(".json")), ["LOCAL-2.json"])
        self.stage("LOCAL-2", "nurse")
        self.assertTrue(self.dispatch("status", "LOCAL-2")[1].startswith("idle: "))
        self.stage("LOCAL-2", "verify")
        self.assertEqual(self.dispatch("status", "LOCAL-2")[1], "ended: the session stopped with the run at stage verify (exit 0)")
        self.stage("LOCAL-2", "done")
        self.assertEqual(self.dispatch("status", "LOCAL-2")[1], "ended: the run is done")

    def test_a_second_session_for_a_ticket_keeps_the_first_result(self):
        self.dispatch("spawn", "LOCAL-2", "/factory LOCAL-2")
        self.dispatch("wait", "--timeout", "20")
        write(os.path.join(self.w, "work", "LOCAL-2", "kept.txt"), "work in progress\n")
        self.dispatch("spawn", "LOCAL-2", "/factory LOCAL-2 go")
        self.dispatch("wait", "--timeout", "20")
        names = sorted(f for f in os.listdir(os.path.join(self.w, "sessions")) if f.endswith(".json"))
        self.assertEqual(names, ["LOCAL-2-2.json", "LOCAL-2.json"])
        self.assertEqual(read(os.path.join(self.w, "work", "LOCAL-2", "kept.txt")), "work in progress\n")

    def test_nothing_starts_once_the_money_is_spent(self):
        write(os.path.join(self.w, "sessions", "plan.json"), json.dumps({"total_cost_usd": 3}))
        for key in ("LOCAL-2", "LOCAL-3"):
            self.dispatch("spawn", key, "/factory " + key)
            self.dispatch("wait", "--timeout", "20")
        self.assertEqual(self.dispatch("spent")[1], "11.00")
        code, out, err = self.dispatch("spawn", "LOCAL-5", "/factory LOCAL-5")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("11.00 of 10", err)
        self.assertFalse(os.path.exists(os.path.join(self.w, "work", "LOCAL-5")))

    def test_stop_ends_a_running_session(self):
        self.dispatch("spawn", "LOCAL-2", "/factory LOCAL-2", nap="60")
        self.dispatch("spawn", "LOCAL-3", "/factory LOCAL-3", nap="60")
        self.assertEqual(self.dispatch("stop", "LOCAL-2")[0], 0)
        self.assertEqual(self.dispatch("status", "LOCAL-3")[1], "running")
        self.assertEqual(self.dispatch("stop-all")[0], 0)
        self.assertTrue(self.dispatch("status", "LOCAL-3")[1].startswith("ended: "))
        self.assertEqual(self.dispatch("wait", "--timeout", "10")[0], 0)
        self.assertTrue(self.dispatch("status", "LOCAL-2")[1].startswith("ended: "))

    def test_a_ticket_key_cannot_name_a_path(self):
        self.assertEqual(self.dispatch("spawn", "../x", "/factory x")[0], 2)



class EpicCollectTest(unittest.TestCase):
    """benchmark/collect_epic.py on what a small made-up epic run left behind."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="factory-epic-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.w = os.path.join(self.tmp, "epic")
        self.home = os.path.join(self.w, "home")
        os.makedirs(os.path.join(self.w, "toy"))
        write(os.path.join(self.w, "bench.json"), json.dumps({"model": "m", "parallel": 2, "ticket": "app", "ref": "abc1234"}))
        self.ticket("LOCAL-1", "The app", type="container")
        self.ticket("LOCAL-2", "Store", parent="LOCAL-1", status="done", blocks=["LOCAL-3", "LOCAL-4"])
        self.ticket("LOCAL-3", "Pages", parent="LOCAL-1", status="in_review")
        self.ticket("LOCAL-4", "Export", parent="LOCAL-1")
        self.ticket("LOCAL-5", "Found on the way: decide about empty names")
        self.ticket("LOCAL-6", "Found on the way and filed under the epic", parent="LOCAL-1", labels="[factory-followup]")
        self.run_dir("LOCAL-2", stage="done", pr={"number": 1}, ticket={"size": "M"})
        self.run_dir("LOCAL-3", stage="nurse", pr={"number": 2})
        self.pull(1, "merged")
        self.pull(2, "open")
        self.start = 1800000000
        write(os.path.join(self.w, "epic.time"), "start=%d end=closed seconds=6000 ticks=2\n" % self.start)
        self.session("plan", 0, 10, 3.0)
        self.session("LOCAL-2", 10, 50, 20.0)
        self.session("LOCAL-3", 30, 70, 10.0)
        self.session("LOCAL-3-2", 75, 80, 1.5)
        self.session("tick-1", 50, 52, 0.5)

    def ticket(self, key, summary, type="item", parent="null", status="open", blocks=(), labels="[factory-auto]"):
        links = "".join("\n  - {type: blocks, key: %s}" % b for b in blocks)
        write(os.path.join(self.home, "tickets", key + ".md"),
              "---\nkey: %s\nsummary: %s\nstatus: %s                  # open | done\ntype: %s\nlabels: %s\nparent: %s\nlinks:%s\n---\n\n## Problem\n"
              % (key, summary, status, type, labels, parent, links or " []"))

    def run_dir(self, key, **status):
        rd = os.path.join(self.home, key)
        write(os.path.join(rd, "status.json"), json.dumps(dict(status, key=key, round=1)))
        write(os.path.join(rd, "spec.md"), "### C1: a\n- type: functional\n\n### C2: b\n- type: ux\n")
        write(os.path.join(rd, "verification", "round-1.md"), "verdict: CLEAN\nscope: full\n")
        write(os.path.join(rd, "costs.json"), json.dumps([{"role": "builder"}, {"role": "qa"}, {"role": "ux"}]))

    def pull(self, n, state):
        write(os.path.join(self.w, "remote", "bench", "app.git", "forge", "pulls", "%d.json" % n),
              json.dumps({"number": n, "state": state, "draft": False, "head": "bench/x%d" % n}))

    def session(self, name, start_min, end_min, cost):
        base = os.path.join(self.w, "sessions", name)
        write(base + ".json", json.dumps({"total_cost_usd": cost, "duration_api_ms": 60000, "num_turns": 3}))
        write(base + ".pid", "999999999\n")
        write(base + ".time", "exit=0 seconds=%d\n" % ((end_min - start_min) * 60))
        for ext in (".time", ".pid"):
            os.utime(base + ext, (self.start + end_min * 60,) * 2)

    def collect(self, *args):
        r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "benchmark", "collect_epic.py")] + list(args),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        return r.returncode, r.stdout, r.stderr

    def state(self):
        code, out, err = self.collect("state", self.w)
        self.assertEqual(code, 0, err)
        return dict(pair.split("=") for pair in out.split())

    def test_the_numbers_of_an_epic_its_tickets_and_its_sessions(self):
        out = os.path.join(self.tmp, "out")
        code, _, err = self.collect(self.w, "--out", out)
        self.assertEqual(code, 0, err)
        s = json.loads(read(os.path.join(out, "summary.json")))[0]
        want = {"ticket": "app", "ref": "abc1234", "model": "m", "end": "closed", "wall_min": 100.0, "cost_usd": 35.0,
                "sessions": 5, "ticks": 1, "tick_cost_usd": 0.5, "epic": True, "tickets": 3, "followups": 2, "done": 1, "runs_done": 1, "open": 2,
                "never_started": 1, "pull_requests": 2, "merged": 1, "most_at_once": 2, "claims": 4, "rounds": 2, "spawns": 6}
        self.assertEqual({k: s[k] for k in want}, want)
        rows = {r["key"]: r for r in json.loads(read(os.path.join(out, "tickets.json")))}
        self.assertEqual(sorted(rows), ["LOCAL-2", "LOCAL-3", "LOCAL-4"])
        self.assertEqual([rows["LOCAL-2"][k] for k in ("status", "stage", "size", "pr", "cost_usd", "from_min", "to_min", "final_verdict")],
                         ["done", "done", "M", "merged", 20.0, 10.0, 50.0, "CLEAN"])
        self.assertEqual([rows["LOCAL-3"][k] for k in ("sessions", "cost_usd", "blocked_by", "pr")], [2, 11.5, ["LOCAL-2"], "open"])
        self.assertEqual([rows["LOCAL-4"][k] for k in ("stage", "sessions", "blocked_by")], [None, 0, ["LOCAL-2"]])
        kinds = {x["name"]: x["kind"] for x in json.loads(read(os.path.join(out, "sessions.json")))}
        self.assertEqual(kinds, {"plan": "plan", "LOCAL-2": "ticket", "LOCAL-3": "ticket", "LOCAL-3-2": "ticket", "tick-1": "tick"})
        self.assertNotIn(self.tmp, "".join(read(os.path.join(out, f)) for f in os.listdir(out)))

    def test_state_says_when_the_epic_is_over_and_when_something_moved(self):
        write(os.path.join(self.home, "_factory", "shift.json"), json.dumps({"closed": None, "tickets": [{"key": "LOCAL-3", "state": "running"}]}))
        first = self.state()
        self.assertEqual((first["finished"], first["running"], first["heartbeat"]), ("0", "0", "1"))
        self.assertEqual(self.state()["fingerprint"], first["fingerprint"])
        self.pull(2, "merged")
        self.assertNotEqual(self.state()["fingerprint"], first["fingerprint"])
        self.run_dir("LOCAL-3", stage="done")
        os.rename(os.path.join(self.home, "_factory", "shift.json"), os.path.join(self.home, "_factory", "shift-2027-01-01-1000.json"))
        last = self.state()
        self.assertEqual((last["finished"], last["heartbeat"]), ("1", "0"))

    def test_a_run_that_its_session_is_building_does_not_count_as_something_that_moved(self):
        self.run_dir("LOCAL-4", stage="spec")
        first = self.state()["fingerprint"]
        write(os.path.join(self.home, "LOCAL-4", "status.json"), json.dumps({"key": "LOCAL-4", "stage": "verify", "round": 2}))
        self.assertEqual(self.state()["fingerprint"], first)
        self.run_dir("LOCAL-4", stage="pr")
        self.assertNotEqual(self.state()["fingerprint"], first)

    def orphans(self, *args):
        code, out, err = self.collect("orphans", self.w, *args)
        self.assertEqual(code, 0, err)
        return out.strip().split("\n") if out.strip() else []

    def test_runs_that_wait_for_a_person_or_lost_their_session_are_the_ones_to_take_up(self):
        self.assertEqual(self.orphans(), [])
        self.run_dir("LOCAL-4", stage="escalated")
        self.session("LOCAL-4", 60, 90, 30.0)
        self.assertEqual(self.orphans(), ["LOCAL-4 escalated 1"])
        self.run_dir("LOCAL-4", stage="spec")
        self.session("LOCAL-4-2", 91, 95, 2.0)
        self.assertEqual(self.orphans(), ["LOCAL-4 spec 2"])
        self.assertEqual(self.orphans("--max", "2"), [])
        for stage in ("nurse", "done", "stopped", "gated"):
            self.run_dir("LOCAL-4", stage=stage)
            self.assertEqual(self.orphans(), [], stage)

    def test_a_run_whose_session_is_at_work_is_left_alone(self):
        self.run_dir("LOCAL-4", stage="escalated")
        write(os.path.join(self.w, "sessions", "LOCAL-4.pid"), "%d\n" % os.getpid())
        self.assertEqual(self.orphans(), [])

    def test_an_empty_side_is_not_finished(self):
        shutil.rmtree(self.home)
        self.assertEqual(self.state()["finished"], "0")


class EpicDriverTest(unittest.TestCase):
    """benchmark/epic.sh from start to end, in a copy of the benchmark directory. `claude` is a stand-in that does nothing."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="factory-epic-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = os.path.join(self.tmp, "repo")
        shutil.copytree(os.path.join(ROOT, "benchmark"), os.path.join(self.repo, "benchmark"),
                        ignore=shutil.ignore_patterns("results", "__pycache__"))
        write(os.path.join(self.repo, "skills", "factory", "SKILL.md"), "front door\n")
        git(self.repo, "init", "-q")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "start")
        self.seen = os.path.join(self.tmp, "seen")
        self.claude = os.path.join(self.tmp, "claude")
        write(self.claude, "#!/usr/bin/env bash\nprintf '%s\\n' \"$2\" >> \"$SEEN\"\n"
              "case \"$2\" in *LOCAL-9*go) printf '{\"key\": \"LOCAL-9\", \"stage\": \"done\"}' > \"$FACTORY_HOME/LOCAL-9/status.json\";; esac\n"
              "if [ \"$(wc -l < \"$SEEN\")\" -ge \"${FAIL_FROM:-999}\" ]; then\n"
              "  echo '{\"is_error\": true, \"total_cost_usd\": 0, \"result\": \"Failed to authenticate: the login ran out\"}'; exit 1\nfi\n"
              "echo '{\"total_cost_usd\": 1}'\n")
        os.chmod(self.claude, 0o755)
        self.w = os.path.join(self.tmp, "work", "epic")

    def epic(self, *args, **env):
        settings = dict(os.environ, BENCH_CLAUDE=self.claude, SEEN=self.seen, BENCH_WORK=os.path.join(self.tmp, "work"),
                        BENCH_RESULTS=os.path.join(self.tmp, "results"), BENCH_TICK_PAUSE="0", BENCH_MODEL="some-model")
        settings.update(env)
        r = subprocess.run(["bash", os.path.join(self.repo, "benchmark", "epic.sh")] + list(args), env=settings,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        return r.returncode, r.stdout, r.stderr

    def smoke(self, **env):
        return self.epic("HEAD", os.path.join(self.repo, "benchmark", "tickets", "epic-smoke"), **env)

    def summary(self):
        found = glob.glob(os.path.join(self.tmp, "results", "*-epic-smoke-some-model", "summary.json"))
        self.assertEqual(len(found), 1)
        return json.loads(read(found[0]))[0]

    def test_the_ticket_is_filed_as_an_epic_and_the_run_starts_from_its_key(self):
        code, out, err = self.smoke()
        self.assertEqual(code, 0, err)
        ticket = read(os.path.join(self.w, "home", "tickets", "LOCAL-1.md"))
        self.assertIn("type: container", ticket)
        self.assertIn("parent: null", ticket)
        self.assertIn("Build `tally`", ticket)
        self.assertEqual(read(os.path.join(self.w, "home", "tickets", ".next")).strip(), "2")
        self.assertEqual(read(self.seen).split("\n")[0], "/factory LOCAL-1")

    def test_a_run_that_does_not_move_stops_after_six_quiet_ticks_and_says_stalled(self):
        code, out, err = self.smoke()
        self.assertEqual(code, 0, err)
        self.assertEqual(read(self.seen).strip().split("\n")[1:], ["/factory tick"] * 7)
        self.assertIn("ended: stalled", out)
        s = self.summary()
        self.assertEqual((s["end"], s["ticks"], s["sessions"], s["cost_usd"], s["model"]), ("stalled", 7, 8, 8, "some-model"))

    def test_how_many_quiet_ticks_mean_stalled_can_be_set(self):
        self.smoke(BENCH_STALL="2")
        self.assertEqual(self.summary()["ticks"], 3)

    def test_the_run_has_a_local_origin_pull_requests_and_the_factory_settings(self):
        self.smoke(BENCH_PARALLEL="3", BENCH_ROLE_MODELS='{"builder": "other-model"}')
        origin = os.path.join(self.w, "remote", "bench", "epic-smoke.git")
        self.assertEqual(git_out(os.path.join(self.w, "toy"), "remote", "get-url", "origin").strip(), origin)
        self.assertEqual(json.loads(read(os.path.join(origin, "forge", "config.json")))["check"], "make test")
        config = json.loads(read(os.path.join(self.w, "home", "config.json")))
        self.assertEqual((config["parallel"], config["models"], config["offline"], config["gates"]),
                         (3, {"builder": "other-model"}, False, []))
        profile = read(os.path.join(self.w, "home", "profile.md"))
        self.assertNotIn("@", profile.replace("example.invalid", ""))
        self.assertIn("python3 %s merge {n}" % os.path.join(self.repo, "benchmark", "forge.py"), profile)
        self.assertIn("--work %s spawn" % self.w, profile)

    def test_every_role_can_be_given_the_session_model(self):
        self.smoke(BENCH_ROLE_MODELS="all")
        models = json.loads(read(os.path.join(self.w, "home", "config.json")))["models"]
        self.assertEqual(set(models.values()), {"some-model"})
        self.assertIn("builder", models)
        self.assertIn("build-nurse", models)

    def test_the_text_can_be_handed_over_as_a_sentence_instead(self):
        self.smoke(BENCH_BRIEF="1")
        self.assertFalse(os.path.exists(os.path.join(self.w, "home", "tickets")))
        self.assertTrue(read(self.seen).startswith('/factory "Build `tally`'))

    def test_no_session_starts_once_the_money_is_spent(self):
        code, out, err = self.smoke(BENCH_TOTAL_BUDGET="2")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.summary()["end"], "money")
        self.assertEqual(len(read(self.seen).strip().split("\n/factory")), 2)

    def test_a_run_taken_up_again_keeps_its_tickets_and_plans_when_it_never_got_a_shift(self):
        self.smoke(BENCH_TOTAL_BUDGET="1")
        shutil.rmtree(os.path.join(self.tmp, "results"))
        write(os.path.join(self.w, "home", "tickets", "LOCAL-2.md"), "---\nkey: LOCAL-2\ntype: item\nstatus: open\nparent: LOCAL-1\n---\n")
        code, out, err = self.smoke(BENCH_RESUME="1", BENCH_TOTAL_BUDGET="3")
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.exists(os.path.join(self.w, "home", "tickets", "LOCAL-2.md")))
        self.assertEqual(read(self.seen).strip().split("\n")[:3], ["/factory LOCAL-1", "/factory LOCAL-1", "/factory tick"])
        s = self.summary()
        self.assertEqual((s["tickets"], s["sessions"], s["ticks"]), (1, 3, 1))
        self.assertEqual([r["kind"] for r in json.loads(read(os.path.join(os.path.dirname(
            glob.glob(os.path.join(self.tmp, "results", "*", "summary.json"))[0]), "sessions.json")))], ["plan", "plan", "tick"])

    def test_a_run_taken_up_again_with_a_shift_goes_straight_to_the_heartbeat(self):
        self.smoke(BENCH_TOTAL_BUDGET="1")
        shutil.rmtree(os.path.join(self.tmp, "results"))
        write(os.path.join(self.w, "home", "_factory", "shift.json"), json.dumps({"mode": "epic", "epic": "LOCAL-1", "tickets": []}))
        self.smoke(BENCH_RESUME="1", BENCH_TOTAL_BUDGET="2")
        self.assertEqual(read(self.seen).strip().split("\n"), ["/factory LOCAL-1", "/factory tick"])

    def test_there_is_nothing_to_take_up_without_a_run(self):
        code, out, err = self.smoke(BENCH_RESUME="1")
        self.assertEqual(code, 2)
        self.assertIn("nothing to go on with", err)

    def test_a_planning_session_that_cannot_start_ends_the_run_with_its_reason_and_no_results(self):
        code, out, err = self.smoke(FAIL_FROM="1")
        self.assertEqual(code, 1)
        self.assertIn("Failed to authenticate: the login ran out", err)
        self.assertEqual(read(self.seen).strip().split("\n"), ["/factory LOCAL-1"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "results")))

    def test_a_heartbeat_that_cannot_start_ends_the_run_as_failed_and_keeps_what_there_is(self):
        code, out, err = self.smoke(FAIL_FROM="3")
        self.assertEqual(code, 1)
        self.assertEqual(read(self.seen).strip().split("\n"), ["/factory LOCAL-1", "/factory tick", "/factory tick"])
        self.assertIn("ended: failed", out)
        self.assertIn("Failed to authenticate: the login ran out", err)
        self.assertIn("BENCH_RESUME=1", err)
        self.assertEqual(self.summary()["end"], "failed")

    @unittest.skipIf(any(os.path.exists(os.path.join(d, "rg")) for d in ("/usr/bin", "/bin")), "rg is a system command here")
    def test_a_machine_without_a_needed_command_is_told_before_anything_starts(self):
        code, out, err = self.smoke(PATH="/usr/bin:/bin")
        self.assertEqual(code, 2)
        self.assertIn("rg", err)
        self.assertFalse(os.path.exists(self.w))

    def test_a_ticket_that_waits_for_a_person_is_told_to_go_on_and_that_is_counted(self):
        self.smoke(BENCH_TOTAL_BUDGET="1")
        shutil.rmtree(os.path.join(self.tmp, "results"))
        home = os.path.join(self.w, "home")
        write(os.path.join(home, "tickets", "LOCAL-9.md"), "---\nkey: LOCAL-9\ntype: item\nstatus: open\nlabels: []\nparent: LOCAL-1\n---\n")
        write(os.path.join(home, "LOCAL-9", "status.json"), json.dumps({"key": "LOCAL-9", "stage": "escalated"}))
        write(os.path.join(home, "_factory", "shift.json"), json.dumps({"mode": "epic", "epic": "LOCAL-1", "tickets": []}))
        code, out, err = self.smoke(BENCH_RESUME="1", BENCH_TOTAL_BUDGET="50", BENCH_STALL="2")
        self.assertEqual(code, 0, err)
        self.assertIn("/factory LOCAL-9 go", read(self.seen).split("\n"))
        self.assertIn("took up LOCAL-9 again", out)
        s = self.summary()
        self.assertEqual((s["taken_up_again"], s["runs_done"]), (1, 1))

    def test_a_results_directory_is_never_overwritten(self):
        self.smoke()
        code, out, err = self.smoke()
        self.assertEqual(code, 2)
        self.assertIn("exists", err)


if __name__ == "__main__":
    unittest.main()
