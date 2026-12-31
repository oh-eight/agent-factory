# Calibration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The factory asks a person what matters to them, sorts problems by the answers, and proposes a change when their later actions disagree.

**Architecture:** One new script, `calibrate.py`, owns the rules file, the questions, the signals and the proposals. `report.py` asks it for the rule that fits a finding and applies it inside the existing triage table. Skills only call the script and pass on its text; reviewers never see the rules.

**Tech Stack:** Python 3 standard library, Markdown skills, `unittest`.

**Spec:** `docs/superpowers/specs/2027-01-01-calibration-design.md`

## Global Constraints

- Kinds, exactly: `wrong-result`, `data-loss`, `leak`, `access`, `security`, `crash`, `misleading`, `layout`, `accessibility`, `performance`, `wording`, `test-gap`, `docs`.
- Actions, exactly: `fix` (until clean), `fix-once` (the run's one round), `list` (known limit), `ignore` (recorded, not in the PR).
- `data-loss`, `leak` and `access` cannot be calibrated: no question, no rule, no proposal. A `high` `security` finding keeps today's treatment too.
- No rule for a kind, or no kind on a finding: today's table, unchanged. Every existing triage test passes unedited.
- Two agreeing signals from different runs before a proposal; at most one proposal per run; nothing changes without a yes; a refused rule is not proposed again for the same evidence.
- At most eight questions in a session.
- Verifiers, QA, security and UX never get the rules, in a prompt or an input file.
- Rules and signals live in `$FACTORY_HOME` only, never in a repository, a PR or a commit.
- Standard library only; no vendor, employer or personal names; `skills/*/SKILL.md` under 500 lines; `tests/lint.sh` passes.
- Run single tests while working (`python3 -B -m unittest tests.test_scripts.CalibrateTest.<name>`), the whole suite with `python3 -B tests/run.py`.

## Decisions made while planning

- `list` on a finding of a high-stakes claim gives `open`, not `limit`: it costs no round, but the PR leads with it and a person has to merge. `ignore` there gives the same.
- Rules do not apply to a finding that kept a claim from being verified, nor to category `env`: nobody can weigh what was not checked.
- An answer "fix it" becomes `fix` when today's table already calls the problem high priority, else `fix-once`. Several answers for one kind: the most frequent wins, a tie goes to the stronger (`fix` > `fix-once` > `list` > `ignore`).
- A changed stake says what the person thinks of the findings on that claim: high → `fix`, medium → `fix-once`, low or dropped → `list`. With no finding on the claim there is no signal.

## Review Focus

- `priorities.md` edited by hand with a typo (`layot: list`) or an unknown action: the line is named in a warning, the other rules still apply, no run stops. (Task 1)
- `/factory KEY stakes C7 low` sent twice, or the pipeline resumed after it: one signal, not two that look like agreement. (Task 4)
- Runs from before 0.6 whose findings have no `kind`: calibrating still works. (Task 3)
- A first-time user with an empty or missing `$FACTORY_HOME`: eight examples, no traceback. (Task 3)
- Nobody there to answer (a headless run): no rule is written and the run does not wait. (Task 6)

---

### Task 1: The rules file

**Files:**
- Create: `skills/pipeline/scripts/calibrate.py`
- Test: `tests/test_scripts.py` (new `class CalibrateTest(Base)` after `StakesTest`)

**Interfaces:**
- Produces:
  - `KINDS`, `FLOOR = ("data-loss", "leak", "access")`, `ACTIONS = ("ignore", "list", "fix-once", "fix")` (weakest first)
  - `home_of(run_dir: str) -> str`: the factory home of a run, also under `_epics` and `_drafts`
  - `load(home: str) -> (rules, problems)`; `rules` is a list of `{"kind", "action", "repo": str | None, "source": str}`, `problems` a list of strings
  - `rule_for(rules, kind: str, repo: str | None) -> dict | None`: a rule for the repository wins over a general one
  - `save(home, kind, action, source, repo=None) -> None`: replaces the rule with the same kind and repo, keeps every other line of the file as it is; `ValueError` for a floor kind, an unknown kind or an unknown action
  - CLI: `calibrate.py rules --home H [--repo owner/repo]`, `calibrate.py set --home H --kind K --action A [--repo R] [--source S]` (exit 2 on `ValueError`, message on stderr)
- Line format: `- layout: list          (calibrated 2027-01-10)`, and `- security: fix         owner/repo only (you, 2027-01-12)`. The file starts with `# What matters to you` and two lines that say how to edit it.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_rule_for_the_repository_wins(self):
    calibrate.save(self.home, "security", "list", "calibrated 2027-01-10")
    calibrate.save(self.home, "security", "fix", "you, 2027-01-12", repo="o/r")
    rules, problems = calibrate.load(self.home)
    self.assertEqual(problems, [])
    self.assertEqual(calibrate.rule_for(rules, "security", "o/r")["action"], "fix")
    self.assertEqual(calibrate.rule_for(rules, "security", "o/other")["action"], "list")
    self.assertIsNone(calibrate.rule_for(rules, "layout", "o/r"))

def test_a_typo_costs_one_line_not_the_file(self):
    write(self.rules, "# What matters to you\n\n- layot: list\n- docs: maybe\n- wording: ignore\nmy own note\n")
    rules, problems = calibrate.load(self.home)
    self.assertEqual([(r["kind"], r["action"]) for r in rules], [("wording", "ignore")])
    self.assertEqual(len(problems), 2)
    self.assertIn("layot", problems[0])
    calibrate.save(self.home, "layout", "list", "you, 2027-01-12")
    self.assertIn("my own note", read(self.rules))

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
```

`setUp` adds `self.home = os.path.join(self.tmp, "home")` and `self.rules = os.path.join(self.home, "priorities.md")`.

- [ ] **Step 2: Run them; expect** `ModuleNotFoundError: No module named 'calibrate'`
- [ ] **Step 3: Implement the interfaces above.** Write with `speclib.write_whole`. Take `home_of` out of `report.Run.config()` and let `config()` call it.
- [ ] **Step 4: Run** `python3 -B -m unittest tests.test_scripts.CalibrateTest`; **expect** OK
- [ ] **Step 5: Commit** `Calibration: rules in priorities.md, readable and editable`

### Task 2: A kind on every finding, and the rule applied to it

**Files:**
- Modify: `skills/pipeline/scripts/report.py` (`merged_finding`, `cmd_selfcheck`, `rank`, `decide`, `sent_back_below_high`, `Judge`, `read_build_findings`, `triage_build`, `cmd_triage`, `update_ledger`)
- Modify: `skills/adversarial-review/references/report-template.md`, `skills/spec-task/references/build-findings.md`, `skills/adversarial-review/references/triage.md`
- Modify: `skills/adversarial-review/agents/verifier.md` and the build reviewers' role files where they list a finding's fields
- Test: `tests/test_scripts.py` (`CalibrateTest`; add `- kind:` lines to the finding fixtures that go through `selfcheck`)

**Interfaces:**
- Consumes: `calibrate.load`, `rule_for`, `home_of`, `FLOOR`, `KINDS`; `speclib.repo_name(status)`
- Produces:
  - finding field `- kind: <one of KINDS>`, after `category`
  - `kind_of(fields) -> str | None`: `impact` when it is in `IMPACTS`, else a valid `kind`, else `"test-gap"` when that is the category, else `None`
  - `rank(fields, stakes, blocks_a_claim=False, rule=None)` and `decide(..., rule=None)`, where `rule` is an action string; `Judge.rule(fields, blocks=()) -> dict | None`
  - triage value `ignored`; ledger status `ignored`; `cmd_triage` JSON gains `"ignored": []`
  - finding field `- rule: layout: list (without it: loop)`, written only when the rule changed the outcome; `findings.json` rows gain `kind` and `rule`

What `rule` does, in order, before the table of `triage.md`:

| Case | Result |
|---|---|
| kind in `FLOOR`, `high` `security`, category `env`, or the finding blocks a claim | the rule is not used |
| `fix` | priority high, `loop` |
| `fix-once` | priority medium: `loop` while the round is left, else `open` |
| `list` or `ignore`, the claim has high stakes and severity is medium or more | `open` |
| `list` | `limit` |
| `ignore` | `ignored` |

- [ ] **Step 1: Write the failing tests** (they use `StakesTest`'s `play`; make `CalibrateTest` a subclass of `StakesTest`'s helpers by moving `status`, `stakes`, `play` and `clock` to a `Rounds(Base)` class both inherit)

```python
def rule(self, kind, action):
    calibrate.save(self.home, kind, action, "test")

def test_two_people_get_different_rounds_from_the_same_problems(self):
    found = [("C1", "c1-off-screen", {"kind": "layout"}), ("C2", "c2-odd", {"kind": "wording", "severity": "low"})]
    self.rule("layout", "list"); self.rule("wording", "fix")
    self.play(1, found)
    self.assertEqual((self.last_triage["loop"], self.last_triage["limit"]), (["F-1-2"], ["F-1-1"]))
    self.rule("layout", "fix"); self.rule("wording", "ignore")
    self.play(1, found)
    self.assertEqual((self.last_triage["loop"], self.last_triage["ignored"]), (["F-1-1"], ["F-1-2"]))

def test_no_rule_moves_data_loss_leaks_or_access(self):
    write(self.rules, "".join("- %s: ignore\n" % k for k in calibrate.KINDS))
    self.stakes(C1="low")
    for impact in ("data-loss", "leak", "access"):
        self.play(1, [("C1", "c1-bad", {"kind": "layout", "impact": impact})])
        self.assertEqual(self.last_triage["loop"], ["F-1-1"], impact)

def test_ignoring_a_failing_high_claim_still_lists_it_first(self):
    self.stakes(C2="high"); self.rule("wrong-result", "ignore")
    done = self.play(1, [("C2", "c2-odd", {"kind": "wrong-result"})])
    self.assertEqual((done["verdict"], done["open"]), ("OPEN", ["F-1-1"]))
    self.assertIn("### Open problems", self.report("pr-notes", 1)[1])

def test_ignored_is_recorded_and_stays_out_of_the_pr(self):
    self.stakes(C3="medium"); self.rule("wording", "ignore")
    self.play(1, [("C3", "c3-word", {"kind": "wording"})])
    self.assertEqual(self.ledger()["c3-word"]["status"], "ignored")
    self.assertIn("c3-word", read(os.path.join(self.v, "deferred-findings.md")))
    self.assertNotIn("c3-word", self.report("pr-notes", 1)[1])

def test_fix_once_is_the_run_s_one_round(self):
    self.rule("layout", "fix-once")
    self.assertEqual(self.play(1, [("C1", "c1-a", {"kind": "layout", "severity": "low"})])["loop"], ["F-1-1"])
    self.assertEqual(self.play(2, [("C1", "c1-b", {"kind": "layout", "severity": "low"})])["open"], ["F-2-1"])

def test_the_finding_says_what_the_rule_changed(self):
    self.rule("layout", "list")
    self.play(1, [("C1", "c1-off", {"kind": "layout"})])
    self.assertIn("- rule: layout: list (without it: loop)", read(os.path.join(self.v, "round-1.md")))
```

Also: `selfcheck` prints `R11 F-1-1 kind layot` for a kind that is not on the list and `R11 F-1-1 kind missing` for none; `merged_finding` keeps the kind of the most severe member; a build finding with `kind: layout` in `ux.md` follows the rule and has it in `findings.json`.

- [ ] **Step 2: Run them; expect** FAIL with `KeyError: 'ignored'` and missing `rule`
- [ ] **Step 3: Implement.** `Judge.__init__` loads the rules and the repo once per call. `cmd_lint` does not check kinds, so rounds from before 0.6 still pass.
- [ ] **Step 4: Update the references.** `report-template.md` and `build-findings.md`: the `kind` line and one line per kind that says when to use it (`misleading`: it works but tells the person something untrue; `wording`: true but unclear; `security`: a weakness nobody can reach yet, otherwise the `impact` says it). `triage.md`: the table above, before today's, and the ledger status.
- [ ] **Step 5: Run** `python3 -B tests/run.py` and `bash tests/lint.sh`; **expect** all pass, with no existing triage expectation edited
- [ ] **Step 6: Commit** `Triage: each problem has a kind, and the person's rule for it decides what it costs`

### Task 3: The questions and the answers

**Files:**
- Modify: `skills/pipeline/scripts/calibrate.py`
- Create: `skills/pipeline/references/calibration-examples.json`
- Test: `tests/test_scripts.py` (`CalibrateTest`)

**Interfaces:**
- Consumes: `report.parse_report`, `report.build_findings`, `report.kind_of`, `report.rank`, `report.at` (import `report` inside the functions, since `report` imports `calibrate`)
- Produces:
  - `sample(home, most=8) -> list` of `{"id": "TOY-1/F-1-2", "from": "TOY-1", "kind": str | None, "observed", "expected", "claim": title, "high": bool}`, newest runs first
  - `understood(answers) -> list` of `{"kind", "action", "answers": int}`; `answers` is a list of `{"kind", "answer": "fix" | "list" | "ignore", "high": bool}`
  - CLI: `calibrate.py sample --home H` prints `{"questions": [...], "examples": bool}`; `calibrate.py understand --answers FILE` prints the rules as JSON and as the text block of the spec; `calibrate.py save --home H --rules FILE` writes them all with source `calibrated <date>`

Choice of questions: skip floor kinds, `env`, and findings a rule already covers; one of each kind first, then the newest; no two with the same fingerprint. A finding without a kind is offered with `"kind": null` and the skill names it before asking. Fewer than eight: fill up with shipped examples of kinds not asked yet.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_new_person_gets_eight_examples(self):
    for home in (os.path.join(self.tmp, "nowhere"), self.tmp + "/empty"):
        got = self.calibrate("sample", "--home", home)
        self.assertTrue(got["examples"])
        self.assertEqual(len(got["questions"]), 8)
        self.assertEqual(len({q["kind"] for q in got["questions"]}), 8)
        self.assertFalse({q["kind"] for q in got["questions"]} & set(calibrate.FLOOR))

def test_real_problems_come_first_one_of_each_kind(self):
    self.play(1, [("C1", "c1-a", {"kind": "layout"}), ("C1", "c1-b", {"kind": "layout"}),
                  ("C2", "c2-a", {"kind": "leak", "impact": "leak"}), ("C3", "c3-a", {"kind": "wording"})])
    got = self.calibrate("sample", "--home", self.home)["questions"]
    self.assertEqual([q["kind"] for q in got[:2]], ["layout", "wording"])
    self.assertNotIn("leak", [q["kind"] for q in got])

def test_problems_from_before_kinds_existed_are_still_asked(self):
    self.play(1, [("C1", "c1-a", {})])
    self.assertIn(None, [q["kind"] for q in self.calibrate("sample", "--home", self.home)["questions"]])

def test_answers_become_rules(self):
    a = lambda kind, answer, high=False: {"kind": kind, "answer": answer, "high": high}
    got = calibrate.understood([a("layout", "list"), a("layout", "list"), a("layout", "fix"), a("test-gap", "fix"),
                                a("wrong-result", "fix", True), a("docs", "ignore"), a("docs", "list")])
    self.assertEqual({r["kind"]: r["action"] for r in got},
                     {"layout": "list", "test-gap": "fix-once", "wrong-result": "fix", "docs": "list"})
```

`self.calibrate(*args)` runs the script, asserts exit 0 and returns the parsed JSON.

- [ ] **Step 2: Run them; expect** FAIL (`invalid choice: 'sample'`)
- [ ] **Step 3: Implement**, and write the eight examples: one each of `wrong-result`, `security`, `misleading`, `layout`, `accessibility`, `performance`, `wording`, `test-gap`; each with what happened and what it did or did not break, in two short sentences, from no real product. An unreadable run directory is skipped.
- [ ] **Step 4: Run** the class; **expect** OK
- [ ] **Step 5: Commit** `Calibration: up to eight real problems to answer, examples for a new person`

### Task 4: Signals from what the person does

**Files:**
- Modify: `skills/pipeline/scripts/calibrate.py`, `skills/pipeline/scripts/spec.py` (`person_change`, `apply_instructions`)
- Modify: `skills/review-nurse/SKILL.md`, `skills/review-nurse/references/comment-classes.md`, `skills/factory/references/grammar.md`
- Test: `tests/test_scripts.py` (`CalibrateTest`)

**Interfaces:**
- Produces:
  - `signal(run_dir, did: str, ref: str, wants: str, finding: str | None = None) -> int`: appends one row per kind to `<home>/signals.jsonl`: `{"ts", "run", "repo", "did": "stakes" | "drop" | "fix" | "review", "ref", "kind", "wants"}`; returns the rows written. `ref` is a claim (its findings of the newest round give the kinds) unless `finding` names one. Floor kinds and findings without a kind give no row. A later row with the same `run`, `did`, `ref` and `kind` replaces the earlier one when read.
  - `signals(home) -> list`, with replaced and unreadable rows left out
  - instruction `/factory <KEY> fix F-2-3`: recorded as a signal that wants `fix-once`, then handled as any instruction is today (`apply_instructions` does not return it)
  - CLI: `calibrate.py signal --run D --did review --finding F-2-3 --wants list|fix-once|fix`

- [ ] **Step 1: Write the failing tests**

```python
def test_changed_stakes_say_what_the_person_thinks_of_the_problem(self):
    self.play(1, [("C1", "c1-off", {"kind": "layout"})])
    for _ in range(2):
        speclib.apply_instructions(self.run_dir, ["stakes C1 low"])
    self.assertEqual([(s["kind"], s["wants"], s["did"]) for s in calibrate.signals(self.home)], [("layout", "list", "stakes")])

def test_a_claim_without_problems_gives_no_signal(self):
    self.play(1, [])
    speclib.apply_instructions(self.run_dir, ["drop C3"])
    self.assertEqual(calibrate.signals(self.home), [])

def test_asking_for_a_listed_problem_is_a_signal_and_still_an_instruction(self):
    self.stakes(C1="low")
    self.play(1, [("C1", "c1-off", {"kind": "layout"})])
    self.assertEqual(speclib.apply_instructions(self.run_dir, ["fix F-1-1"]), [])
    self.assertEqual([(s["kind"], s["wants"]) for s in calibrate.signals(self.home)], [("layout", "fix-once")])

def test_a_signal_that_cannot_be_written_never_stops_a_run(self):
    self.play(1, [("C1", "c1-off", {"kind": "layout"})])
    os.mkdir(os.path.join(self.home, "signals.jsonl"))
    self.assertEqual(speclib.apply_instructions(self.run_dir, ["stakes C1 low"]), ["stakes C1 low"])
```

- [ ] **Step 2: Run them; expect** FAIL (`module 'calibrate' has no attribute 'signals'`)
- [ ] **Step 3: Implement.** `spec.py` imports `calibrate` inside `person_change` and `apply_instructions`.
- [ ] **Step 4: Update the skills.** `review-nurse`: when a comment says that a problem named in the PR's open problems or known limits does not matter, or has to be fixed, run the `signal` command with that problem's id; never for a problem the comment does not name. `grammar.md`: the `fix F-2-3` row under Instructions.
- [ ] **Step 5: Run** the class and `bash tests/lint.sh`; **expect** OK
- [ ] **Step 6: Commit** `Calibration: what the person does afterwards is recorded as a signal`

### Task 5: One proposal, with its evidence

**Files:**
- Modify: `skills/pipeline/scripts/calibrate.py`, `skills/pipeline/SKILL.md` ("Final report")
- Test: `tests/test_scripts.py` (`CalibrateTest`)

**Interfaces:**
- Produces:
  - `propose(home, run_dir) -> dict | None`: `{"kind", "action", "now": str | None, "evidence": ["TOY-1 stakes C1", ...]}`, kept in `<home>/proposals.json` with `"run"` and `"state": "open" | "yes" | "no"`
  - CLI: `calibrate.py propose --run D` prints the text below or nothing; `calibrate.py answer --home H --kind K --say yes|no` (yes saves the rule with source `from what you did, <date>`)

A kind qualifies when the signals newer than its rule come from at least two runs, all want the same action, and that is not the rule's action. Of several, the one with the most signals. Refused with evidence E: proposed again only when there is a signal outside E. A second call for the same run returns the same proposal. A proposal still open from an earlier run is shown again instead of a new one.

```
Your rules may be out of date:
  layout: fix-once → list
  because: TOY-1 stakes C1, TOY-2 drop C4
  /factory calibrate yes layout     /factory calibrate no layout
```

- [ ] **Step 1: Write the failing tests**

```python
def given(self, *rows):
    """rows: (run, kind, wants), each a signal one minute after the one before."""
    with open(os.path.join(self.home, "signals.jsonl"), "w") as fh:
        for i, (run, kind, wants) in enumerate(rows):
            fh.write(json.dumps({"ts": "2027-01-10T10:%02d:00Z" % i, "run": run, "repo": "o/r", "did": "stakes",
                                 "ref": "C1", "kind": kind, "wants": wants}) + "\n")

def test_two_runs_that_agree_make_a_proposal(self):
    for rows, want in (([("A-1", "layout", "list")], None),
                       ([("A-1", "layout", "list"), ("A-1", "layout", "list")], None),
                       ([("A-1", "layout", "list"), ("A-2", "layout", "fix")], None),
                       ([("A-1", "layout", "list"), ("A-2", "layout", "list")], ("layout", "list"))):
        self.given(*rows)
        got = calibrate.propose(self.home, self.run_dir)
        self.assertEqual(got and (got["kind"], got["action"]), want, rows)

def test_a_rule_that_already_says_so_is_not_proposed(self):
    calibrate.save(self.home, "layout", "list", "calibrated 2027-01-01")
    self.given(("A-1", "layout", "list"), ("A-2", "layout", "list"))
    self.assertIsNone(calibrate.propose(self.home, self.run_dir))

def test_a_refused_rule_needs_new_evidence(self):
    self.given(("A-1", "layout", "list"), ("A-2", "layout", "list"))
    calibrate.propose(self.home, self.run_dir)
    self.run_ok("answer", "--home", self.home, "--kind", "layout", "--say", "no")
    self.assertEqual(calibrate.load(self.home)[0], [])
    self.assertIsNone(calibrate.propose(self.home, self.run_dir))
    self.given(("A-1", "layout", "list"), ("A-2", "layout", "list"), ("A-3", "layout", "list"))
    self.assertEqual(calibrate.propose(self.home, self.run_dir)["action"], "list")

def test_one_proposal_per_run_and_nothing_without_a_yes(self):
    self.given(*[(r, k, "list") for k in ("layout", "docs") for r in ("A-1", "A-2")])
    first = calibrate.propose(self.home, self.run_dir)
    self.assertEqual(calibrate.propose(self.home, self.run_dir), first)
    self.assertEqual(calibrate.load(self.home)[0], [])
    self.run_ok("answer", "--home", self.home, "--kind", first["kind"], "--say", "yes")
    self.assertEqual([r["kind"] for r in calibrate.load(self.home)[0]], [first["kind"]])
```

`self.run_ok(*args)` runs `calibrate.py` and asserts exit 0. The date in a rule's source is what "newer than its rule" compares with; a source without a date counts as older than everything.

- [ ] **Step 2: Run them; expect** FAIL (`no attribute 'propose'`)
- [ ] **Step 3: Implement**, and add to the final report in `pipeline/SKILL.md`: run `calibrate.py propose --run "<run dir>"` and print what it prints, last.
- [ ] **Step 4: Run** the class; **expect** OK
- [ ] **Step 5: Commit** `Calibration: two runs that agree make one proposal, never a silent change`

### Task 6: `/factory calibrate`, and the rules where claims are written

**Files:**
- Create: `skills/factory/references/calibration.md`
- Modify: `skills/factory/SKILL.md` (grammar table), `skills/factory/references/grammar.md` (table and Precedence)
- Modify: `skills/pipeline/scripts/directives.py` (`show`)
- Test: `tests/test_scripts.py` (`DirectivesTest`, `RepoTest`)

**Interfaces:**
- Consumes: every CLI command above
- Produces:
  - `/factory calibrate`, `/factory calibrate yes|no <kind>`, `/factory calibrate rules`; `calibrate` as the first token always means this form
  - `directives.show(role, run, round_n)` ends with `## What matters to this person` and one line per rule, for `spec-writer` and `spec-critic` only, and only with a run and at least one rule

- [ ] **Step 1: Write the failing tests**

```python
def test_only_those_who_write_claims_see_the_person_s_rules(self):
    calibrate.save(os.path.join(self.tmp, "home"), "layout", "list", "calibrated 2027-01-10")
    for role in ("spec-writer", "spec-critic"):
        self.assertIn("layout: list", directives.show(role, self.run_dir))
    for role in ("verifier", "fuzzer-2", "attacker", "stranger", "retest", "qa", "security", "ux", "builder", "intent-verifier"):
        self.assertNotIn("layout", directives.show(role, self.run_dir), role)

def test_no_reviewer_file_names_the_rules(self):
    for path in glob.glob(os.path.join(ROOT, "skills", "*", "agents", "*.md")):
        self.assertNotIn("priorities.md", read(path), path)
```

- [ ] **Step 2: Run them; expect** the first to FAIL
- [ ] **Step 3: Implement `show`.** Text after the heading: "Set the stakes of claims with these in mind. They do not change what a claim promises or how it is checked."
- [ ] **Step 4: Write `calibration.md`:** run `sample`; name a missing kind from the list; ask one problem at a time in the layout of the spec, with the harness's question tool when it has one; `understand`; show the rules and let the person change any; `save` only after a yes. Say so when the questions are examples. Stopping half way keeps nothing. With nobody to ask, print `calibrate needs a person; nothing was changed` and end.
- [ ] **Step 5: Run** `python3 -B tests/run.py` and `bash tests/lint.sh`; **expect** all pass
- [ ] **Step 6: Commit** `/factory calibrate: two minutes of real problems, then your own rules`

### Task 7: The dashboard shows the rules and what they changed

**Files:**
- Modify: `skills/pipeline/scripts/dashboard.py` (`collect_run`, `collect_state`, `render_markdown`), `skills/pipeline/scripts/lattice.py`, `skills/pipeline/references/dashboard.md`
- Test: `tests/test_scripts.py` (`DashboardTest`)

**Interfaces:**
- Produces: state key `priorities: {"rules": [...], "problems": [...], "proposal": dict | None}` from `calibrate.load` and `proposals.json`; run key `by_rule: [{"id", "claim", "rule"}]` from the newest round's `- rule:` lines and `findings.json`

- [ ] **Step 1: Write the failing test:** with `layout: list` and one played round, `_dashboard.md` holds `What matters to you`, `layout: list` and `F-1-1 layout: list (without it: loop)`; `_dashboard.html` holds the same three; with no rules it holds `/factory calibrate` once and no empty heading; a broken line in `priorities.md` shows its warning; a rule source with `<b>` is escaped in the HTML.
- [ ] **Step 2: Run it; expect** FAIL
- [ ] **Step 3: Implement** with the page's existing section markup, then open the page at 1280 and 375 px and look at it.
- [ ] **Step 4: Run** `DashboardTest` and `DashboardDecisionsTest`; **expect** OK
- [ ] **Step 5: Commit** `Dashboard: your rules, and what each one changed`

### Task 8: Proof on real runs, docs, 0.6.0

**Files:**
- Create: `benchmark/replay_rules.py`
- Modify: `skills/pipeline/references/state-schema.md` (three new files in the home), `README.md`, `CHANGELOG.md`, `VERSION`, and the version in `tests/test_scripts.py` where a test pins the current one
- Test: `tests/test_scripts.py` (`CalibrateTest`)

**Interfaces:**
- Produces: `replay_rules.py <run dir> --kinds FILE --rules FILE [--rules FILE]`: works on a temporary copy of the run, and prints per rule set and round what is sent back, open, listed and ignored; also how many recorded signals contradict each rule set. `--kinds` maps fingerprints to kinds for runs from before 0.6.

- [ ] **Step 1: Write the failing test:** a played run with a layout, a wording and a data-loss finding, replayed under two opposite rule sets, sends back different ids, both include the data-loss one, and the run directory is byte for byte unchanged.
- [ ] **Step 2: Run it; expect** FAIL
- [ ] **Step 3: Implement**
- [ ] **Step 4: Replay the finance ledger runs** (0.4.2 and 0.5.0) under a security-minded and a design-minded rule set. Expect different problems sent back, and every data-loss, leak and access finding sent back under both. Put the counts, not the run data, in the changelog's PR.
- [ ] **Step 5: Docs.** README: a short section "What matters to you" after the one on stakes. CHANGELOG: `## [0.6.0]`. `VERSION`: `0.6.0`.
- [ ] **Step 6: Run** `python3 -B tests/run.py`, `bash tests/scripts.sh` and `bash tests/lint.sh`; **expect** all pass
- [ ] **Step 7: Commit** `Release 0.6.0: calibration`

## Not covered by a test

Whether the questions feel right to a person, and whether reviewers pick kinds consistently. After Task 6, do one `/factory calibrate` session by hand on the finance runs, and compare the kinds two reviewers gave the same problem in the next benchmark run.
