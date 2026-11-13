# Triage

After the merged report passes lint, `adversarial-review` decides for each
finding whether it goes back into the loop, waits as a follow-up ticket, or
is only noted. This file holds the severity definitions, the blocking rule,
the follow-up template, and the ledger schema. The rule is mechanical:
`scripts/report.py triage` applies it, the skill only creates the tickets.

## Severity

Same definitions the report template uses; repeated here so triage is
self-contained.

- `high`: data loss; any security or tenancy break; a stated acceptance
  criterion not met; a crash on plausible input.
- `medium`: a wrong result on edge input; a misleading error; a rejection
  the spec promised that does not happen.
- `low`: cosmetic; wording; a nice-to-have the spec never promised.

Category comes from the verifier:

- `implementation-bug`: the code does the wrong thing against a claim.
- `spec-gap`: the spec is contradictory, vague, or silent where it should
  not be. All `## Spec-level findings` are this category.
- `env`: `## How to run` or `## Entry points` did not let the verifier run
  the system as written.

## The blocking rule

Another round costs hours, so only three things buy one: a break a user
would hit inside what the claim promised, a security break, and a spec or
environment problem that stops a claim from being verified. Everything
else is written down and leaves the loop.

Each finding carries `scope:` from the verifier: `in-bound` when the
failing input is inside the claim's `bounds:` (`spec-format.md`),
`out-of-bound` when it is not. A finding with no `scope:` line counts as
`in-bound`. The first row that matches decides:

| # | Finding | Triage |
|---|---|---|
| 1 | on a claim with `type: security`, any severity, any scope | `loop` |
| 2 | `env`, and a claim is UNVERIFIABLE because of it, or severity is `high` or `medium` | `loop` |
| 3 | `env`, `low` (the runbook was off but every claim still ran) | `note` |
| 4 | spec-level (`claim: spec`), `high` or `medium` | `loop` |
| 5 | spec-level, `low` | `note` |
| 6 | on a claim, `out-of-bound`, `high` | `loop` |
| 7 | on a claim, `out-of-bound`, `medium` or `low` | `deferred` |
| 8 | on a claim, `in-bound`, severity at or above `config.triage.defer_below` (default `medium`) | `loop` |
| 9 | on a claim, `in-bound`, below it (`low` by default) | `deferred` |

A security or tenancy break is `high` by definition, so it loops through
row 6 or 8 even when the claim is not `type: security`. Row 6 loops
because data loss or a crash is worth a round wherever it sits; the next
round widens the bound or adds a claim (a spec change, not a code-only
fix).

A round is CLEAN when no finding is `triage: loop` and no claim is
UNVERIFIABLE. Deferred and noted findings do not block CLEAN.

`deferred` means a follow-up ticket owns it:

1. Its full `### F-` block is appended to
   `verification/deferred-findings.md` under a `## Round N — <date>`
   heading, so the record outlives the round file.
2. Unless `config.offline`, create a follow-up ticket (template below),
   link it, and write `- triage: deferred → <new key>` on the finding
   (`report.py ticket`).
3. `config.offline` → `- triage: deferred → (offline)`; note in the return
   that follow-ups were skipped.
4. A fingerprint the ledger already holds as `deferred` reuses its ticket:
   no second ticket, no second block.

`note` means real, small, and worth neither a round nor a ticket: a vague
word in the spec, a runbook step that needed an obvious extra `cd`. The
block goes to `deferred-findings.md` with `- triage: note`, the ledger
records `status: noted`, and the spec-writer fixes the wording for free
the next time it edits the spec for another reason. A run that goes CLEAN
first lists its notes in the final report.

The rule holds for docs-only and design-spec tickets too. "The fix is only
a doc edit" is not a reason to loop a low finding.

When the deliverable is a design that sibling tickets implement (an epic
child that blocks others), a deferred finding goes to the sibling that
implements the affected section instead of a new follow-up: comment the
full `### F-` block on that sibling through `tracker.comment`, write
`- triage: deferred → <sibling key>`, and set the ledger `ticket` to the
sibling key.

A FAIL whose only finding is deferred keeps its `FAIL` verdict line but is
not counted as a loop finding, so it does not by itself block CLEAN. If the
same claim also has a loop finding, the claim blocks CLEAN through that one.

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
memory the valve reads: a fingerprint whose `rounds` end in two consecutive
numbers with `status: open` is a break that survived a fix, which trips the
valve in `pipeline`.

Schema:

```
{
  "<fingerprint>": {
    "claim":  "C4",                     // claim id, or "spec" for spec-level
    "rounds": [1, 2],                   // rounds this fingerprint appeared, ascending, no repeats
    "status": "open | fixed | deferred | noted",
    "ticket": "KEY-999 | null"          // the follow-up key when deferred, else null
  }
}
```

Update rules each round (`report.py finish`, step 7 of the skill):

- a fingerprint in this round's merged report: append the round number to
  `rounds`; `status` is `deferred` with its `ticket` when triage deferred
  it, `noted` when triage noted it, otherwise `open`; set `claim` from the
  finding.
- a fingerprint already `open` that is **absent** from this round: set
  `status: fixed`. It stays in the file as a record. In a delta round
  this is still sound, and not because the checks pass: every finding the
  previous round sent back is in the plan's `recheck` list, whatever its
  claim's verdict, and `finish` refuses a round in which one of them is
  neither reported again nor shown `fixed` with its rerun (lint rule 9).
- a `deferred` or `noted` entry is never reopened or marked fixed.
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

Here `c7` appearing in rounds 1 and 2 while still `open` is exactly the
signal the valve trips on.
