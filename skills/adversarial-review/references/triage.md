# Triage

What each finding costs: another round, a line at the top of the PR, or a
line in a list. `report.py triage` applies this to the verifiers' findings and
to the build reviewers' alike; the skill only creates the tickets. Severity is
defined in `report-template.md`, stakes in
`../../pipeline/references/spec-format.md`.

## The person's rules

`$FACTORY_HOME/priorities.md` says what a kind of problem costs for this person
(`/factory calibrate`). `report.py triage` looks up the finding's `kind:`, the
repository's own rule before the general one, and the first row that fits decides:

| Case | Triage |
|---|---|
| `data-loss`, `leak`, `access`, a `high` security finding, category `env` or `spec-gap`, or it kept a claim from being verified | no rule applies: the table below |
| `fix`, severity high, or in-bound and severity medium | `loop`, as high |
| `fix`, severity low, or out-of-bound and severity medium | as `fix-once` |
| `fix-once` | `loop` while the run's one round is left, else `open` |
| `list` or `ignore`, on a high claim, severity medium or more, not a `test-gap` | `open`: it costs no round, and the PR says it first |
| `list`; or `ignore` on a high claim, not a `test-gap` | `limit` |
| `ignore` | `ignored`: in `deferred-findings.md`, not in the PR; the report itself says `note` |
| no rule for the kind, or no kind | the table below |

`fix` promises no more than the table below does: until clean is for what the
spec promised and is more than a small flaw, and for what is severe. A small
flaw or a case outside the bound gets the one round, and its line in
`rules-round-N.json` says `fix, as fix-once: small or not promised`.

The rules apply here, after everybody has looked and before anything is fixed,
and nowhere else. What a rule changed is in `verification/rules-round-N.json`,
never in a report or in `build/round-N/findings.json`: those who look for
problems, in this round or a later one, do not know the rules. So never name
a rule in a prompt either.

Every finding needs a `kind:`, or no rule can sort it. `triage` refuses a
reviewer's finding without one from the list (`R12`, `report-template.md`, "Kinds").

## The table

A finding has the stakes of its claim. A spec-level one counts as medium, an
`env` one as the highest stakes among the claims it kept from being verified.
No `scope:` line counts as `in-bound`. Stakes and severity together give its
priority:

| Priority | Finding | Fixed |
|---|---|---|
| high | `impact` is `data-loss`, `leak` or `access`; a `high` finding whose kind or category is `security`; or severity medium or more on a high claim, unless it is a `test-gap` | until clean |
| medium | severity medium or more on a medium claim; a `test-gap` like that on a high claim; whatever kept a medium claim from being verified | in the run's one round |
| low | severity low, or stakes low | along with that round, when there is one |

The first row that matches decides:

| # | Finding | Triage |
|---|---|---|
| 1 | an `impact` or a `high` `security` finding as above | `loop`, as high |
| 2 | `env` or spec-level, severity low, and every claim could still be verified | `note` |
| 3 | `test-gap`, stakes medium / low | `note` / `limit` |
| 4 | on a claim, out-of-bound, below `high` | `deferred` |
| 5 | priority high | `loop` |
| 6 | priority medium, the round is left (a claim's finding below `triage.defer_below` is `deferred` instead) | `loop` |
| 7 | priority low, the round is left and this round sends something else back | `loop` |
| 8 | `test-gap` | `note` |
| 9 | stakes low | `limit` |
| 10 | on a medium claim, below `config.triage.defer_below` (default `medium`) | `deferred` |
| 11 | anything else: a real problem that is not high priority | `open` |

Rows 1, 4 and 5 on an out-of-bound finding: it may be fixed, and the bound
stays as it is (`spec-format.md`, "Bounds").

A run has one fix round for everything below high priority
(`stakes.medium_fix_rounds`), counted since the last `go`: the first round that
sends one back uses it. After it, what is found below high goes in the PR, also
when a high finding still starts another round. None is left either when the
run's rounds, time or agents are used up (time counts double beside a high
finding of the first round). High is not capped here: at the budget the valve
stops the run for a person (`../../pipeline/references/governor.md`).

- `loop`: fixed in the next round, in one batch with everything else.
- `open`: a real problem nobody will fix in this run. The verdict is OPEN and
  the PR says it first (`report.py pr-notes`).
- `limit`: a known limit, listed in the PR and on the dashboard.
- `note`: a vague word, a runbook step that needed an obvious `cd`. The
  spec-writer fixes it when the spec is open for another reason.
- `deferred`: a follow-up ticket owns it (below).

Every block that does not loop is kept in
`verification/deferred-findings.md`; the ledger records its status. A FAIL
whose findings are all settled keeps its verdict line, is carried in later
rounds and does not hold up the run.

## A claim that breaks again

A claim sent back in two rounds running (`repeat_claims` of `finish`; thin
tests and out-of-bound findings do not count) goes to lane `spec`, also when
all its findings are code bugs. Before a third attempt somebody decides whether
it can be promised at all (`spec-format.md`, "When a promise does not hold").

## Deferred

1. Unless `config.offline`, create a follow-up ticket (template below), link
   it, and write `- triage: deferred → <new key>` (`report.py ticket`).
   Offline: `deferred → (offline)`; say in the return that follow-ups were
   skipped.
2. A fingerprint the ledger already holds as `deferred` reuses its ticket.
3. When the deliverable is a design that sibling tickets implement, comment
   the block on the sibling that implements that section
   (`tracker.comment`) instead, and use its key.

## Follow-up ticket template

Created through `tracker.create` then `tracker.link`, never a vendor tool by
name. Prose goes through `voice.polish(text, durable)` first.

```
summary:     <finding fingerprint as a sentence, e.g.
             "sum CLI: empty argument list prints a blank line">
type:        <the profile's default work-item type, e.g. Bug or Task>
project:     <config.default_project, or the parent ticket's project>
labels:      [factory-followup]
description: |
             Deferred from the adversarial-review loop on KEY (round N).
             Severity: <severity>. Category: <category>. Scope: <scope>.

             Claim: C<n> — <the claim text>
             Expected: <finding.expected>
             Observed: <finding.observed>

             Repro:
             <finding.repro, verbatim>

             Fingerprint: <fingerprint>
link:        relates → KEY
```

After creation, the new key is written onto the finding
(`- triage: deferred → KEY-999`) and named in the ledger entry's `ticket`
field. The origin run's hygiene comment lists every follow-up key it
created that round.

## `ledger.json`

One object, fingerprint → record, at `verification/ledger.json`. It is the
memory the valve reads: a fingerprint whose `rounds` end in three consecutive
numbers with `status: open` is a break that survived a fix and the decision
about its promise, which trips the valve in `pipeline` when its stakes are high.

Schema:

```
{
  "<fingerprint>": {
    "claim":  "C4",                     // claim id, or "spec" for spec-level
    "rounds": [1, 2],                   // rounds this fingerprint appeared, ascending, no repeats
    "status": "open | fixed | unfixed | limit | deferred | noted | ignored",
    "stakes": "high | medium | low",
    "ticket": "KEY-999 | null"          // the follow-up key when deferred, else null
  }
}
```

Update rules each round (`report.py finish`, step 7 of the skill):

- a fingerprint in this round's merged report: append the round number to
  `rounds`; `status` is `deferred` with its `ticket` when triage deferred
  it, `noted`, `limit`, `ignored` or `unfixed` when triage said `note`, `limit`, `ignored` or
  `open`, otherwise `open`; set `claim` and `stakes` from the finding.
- a fingerprint already `open` that is **absent** from this round: set
  `status: fixed`. It stays in the file as a record. In a delta round
  this is still sound, and not because the checks pass: every finding the
  previous round sent back is in the plan's `recheck` list, whatever its
  claim's verdict, and `finish` refuses a round in which one of them is
  neither reported again nor shown `fixed` with its rerun (lint rule 9).
- an entry that is neither `open` nor `fixed` is never reopened or marked
  fixed unless a later round loops on it.
- an INVALID round records its findings as `open` but marks nothing
  `fixed`, because absence in a round that failed lint proves nothing.

Example after a round 2 that fixed one break, saw another return, and
deferred a cosmetic one:

```json
{
  "c4-empty-list-blank-line": { "claim": "C4", "rounds": [1],    "status": "fixed",    "ticket": null },
  "c7-negative-count-crash":  { "claim": "C7", "rounds": [1, 2], "status": "open",     "ticket": null },
  "c2-help-text-typo":        { "claim": "C2", "rounds": [2],    "status": "deferred", "ticket": "ABC-451" }
}
```

Here `c7`, still `open` in rounds 1 and 2, sends its claim to the spec-writer;
open in round 3 as well, it trips the valve.
