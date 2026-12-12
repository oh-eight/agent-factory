#!/usr/bin/env python3
"""Tests for skills/pipeline/scripts. Run: python3 tests/test_scripts.py"""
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
import mutate  # noqa: E402
import report  # noqa: E402
import spec as speclib  # noqa: E402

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
- status: built

### C2: rejects words
- type: negative
- verify: `python3 calc.py a`
- expect: exit 2
- bounds: any argument that is not an integer; out: none
- check: ! python3 calc.py a
- source: AC-2
- status: built

### C3: output is readable
- type: ux
- verify: read the output
- expect: one number on one line
- bounds: a terminal 80 columns wide; out: other widths
- check: none (needs eyes)
- source: AC-3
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
- status: built

### C6: adds nothing
- type: functional
- verify: `python3 calc.py`
- expect: prints 0
- bounds: no arguments; out: none
- check: test "$(python3 calc.py)" = 0
- source: AC-1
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
- severity: high
- scope: in-bound
- repro: python3 calc.py a; echo $?
- observed: exit 0
- expected: exit 2

### F-1-2  fingerprint: c1-float-crash  repeat-of: none
- claim: C1
- category: implementation-bug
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
        new = SPEC.replace("- source: AC-1\n- status: built\n\n### C2",
                           "- source: AC-1, finding F-1-2,\n  intent-check IC-4\n- status: built\n\n### C2")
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
        self.assertEqual(plan["security_targets"], [])
        self.assertEqual(plan["personas"], {"retest": ["C2", "C5", "C3"]})
        self.assertEqual(plan["recheck"], [{"id": "F-1-1", "fingerprint": "c2-word-accepted", "claim": "C2"}])

        write(os.path.join(self.v, "round-2-retest.md"), RETEST_2[:RETEST_2.index("## Rechecks")] + "## Files opened\n")
        self.json("merge", 2, "--personas", "retest", "--head", "fff999")
        self.assertIn("R9 no recheck: F-1-1 c2-word-accepted (retest)", self.report("lint", 2)[1])

        write(os.path.join(self.v, "round-2-retest.md"), RETEST_2)
        out = self.json("merge", 2, "--personas", "retest", "--head", "fff999")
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
        self.assertEqual(self.ledger()["c1-float-crash"], {"claim": "C1", "rounds": [1], "status": "open", "ticket": None})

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
        self.passing_round_one(lambda t: t.replace("- severity: medium\n- scope: out-of-bound",
                                                   "- severity: high\n- scope: out-of-bound"))
        self.json("plan", 2)
        self.retest(passed("C1", "retest"), "- F-1-1 c1-float-crash: open\n",
                    "### F-2-1  fingerprint: c1-float-crash  repeat-of: F-1-1\n- claim: C1\n"
                    "- category: implementation-bug\n- severity: high\n- scope: out-of-bound\n"
                    "- repro: python3 calc.py 1.5\n- observed: traceback\n- expected: a clean rejection\n")
        self.assertIn("- F-1-1 c1-float-crash: open → F-2-1\n", read(os.path.join(self.v, "round-2.md")))
        self.assertEqual(self.report("lint", 2), (0, "", ""))
        self.assertEqual(self.json("triage", 2, "--offline")["loop"], ["F-2-1"])
        self.assertEqual(self.json("finish", 2)["verdict"], "FINDINGS")
        self.assertEqual(self.ledger()["c1-float-crash"], {"claim": "C1", "rounds": [1, 2], "status": "open",
                                                           "ticket": None})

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
                                                 "- status: pass-r1",
                                                 "- expect: prints 0\n- bounds: no arguments; out: none\n"
                                                 "- check: test \"$(python3 calc.py)\" = 0\n- source: AC-1\n"
                                                 "- status: built"))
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


class PartitionTest(Base):
    def test_a_full_round_gives_each_claim_to_the_personas_for_its_type(self):
        self.configure({})
        plan = self.json("plan", 1)
        self.assertEqual(plan["personas"], {"fuzzer": ["C1", "C2", "C5", "C6"], "attacker": ["C2"], "stranger": ["C3"]})
        self.assertEqual(plan["attempts"], {"default": [3, 6], "functional": [2, 4], "perf": [2, 4], "compat": [2, 4],
                                            "ux": [1, 2]})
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
        self.configure({"verify": {"partition": {"functional": ["attacker"]}, "min_attempts": 4,
                                   "attempts": {"functional": [1, 2]}}})
        plan = self.json("plan", 1)
        self.assertEqual(plan["personas"], {"fuzzer": ["C2"], "attacker": ["C1", "C2", "C5", "C6"], "stranger": ["C3"]})
        self.assertEqual((plan["attempts"]["default"], plan["attempts"]["functional"]), ([4, 6], [1, 2]))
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
        self.assertEqual(plan["personas"], {"retest": ["C2", "C3"]})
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
        def f(claim="C1", category="implementation-bug", severity="low", scope="in-bound"):
            return {"claim": claim, "category": category, "severity": severity, "scope": scope}
        rows = [
            (f(severity="low", scope="out-of-bound"), "security", False, "loop"),
            (f(category="env", claim="spec", severity="low"), "", True, "loop"),
            (f(category="env", severity="medium"), "", False, "loop"),
            (f(category="env", severity="low"), "", False, "note"),
            (f(claim="spec", category="spec-gap", severity="high"), "", False, "loop"),
            (f(claim="spec", category="spec-gap", severity="medium"), "", False, "loop"),
            (f(claim="spec", category="spec-gap", severity="low"), "", False, "note"),
            (f(severity="high", scope="out-of-bound"), "functional", False, "loop"),
            (f(severity="medium", scope="out-of-bound"), "functional", False, "deferred"),
            (f(severity="low", scope="out-of-bound"), "functional", False, "deferred"),
            (f(severity="high"), "functional", False, "loop"),
            (f(severity="medium"), "functional", False, "loop"),
            (f(severity="low"), "functional", False, "deferred"),
        ]
        for fields, claim_type, blocks, want in rows:
            self.assertEqual(report.decide(fields, claim_type, blocks, "medium"), want, fields)
        self.assertEqual(report.decide(f(severity="medium"), "functional", False, "high"), "deferred")
        self.assertEqual(report.decide(f(severity="low"), "functional", False, "low"), "loop")
        self.assertEqual(report.decide({"claim": "C1", "severity": "medium"}, "", False, "medium"), "loop")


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



class LightTest(Base):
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

    def test_a_security_claim_turns_a_light_run_full_for_good(self):
        self.status()
        self.assertEqual(self.decide(), "light")
        spec = os.path.join(self.run_dir, "spec.md")
        write(spec, read(spec).replace("### C2: rejects words\n- type: negative", "### C2: rejects words\n- type: security"))
        self.assertEqual(self.decide(), "full: security claim C2")
        write(spec, SPEC)
        self.assertEqual(self.decide(), "full", "a run that turned full stays full")
        self.assertEqual(self.recorded(), (False, ["light on", "light off: security claim C2"]))

    def test_a_removed_security_claim_does_not_count(self):
        self.status()
        spec = os.path.join(self.run_dir, "spec.md")
        write(spec, read(spec).replace("### C4: dropped idea\n- type: functional", "### C4: dropped idea\n- type: security"))
        self.assertEqual(self.decide(), "light")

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
        self.status(costs={"spawns": 25, "wall_minutes": 90})
        self.assertEqual(self.decide(), "light")
        self.status(costs={"spawns": 26})
        self.assertEqual(self.decide(), "full: spawns 26 > 25")
        self.status(costs={"wall_minutes": 90.5})
        self.assertEqual(self.decide(), "full: wall 90.5 min > 90")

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
        self.assertEqual(light.get("attacker"), ["C2"], "negative claims still get the attacker")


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

    def test_a_new_run_is_stamped_silently_and_then_passes(self):
        self.status()
        self.assertEqual(self.check(), (0, "", ""))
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

if __name__ == "__main__":
    unittest.main()
