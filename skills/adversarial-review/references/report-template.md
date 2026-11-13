# Verification report

One file per persona (`verification/round-N-<persona>.md`) in this exact
shape, then one merged file (`verification/round-N.md`) in the same shape
with the attempts of every persona under each claim. The merged file is
written by `scripts/report.py merge`, never by hand. The lint below runs on
the merged file; a report that fails it is INVALID, whatever its verdict
says.

```markdown
# Verification round N — KEY
verdict: CLEAN | FINDINGS | BLOCKED
head: <sha>  base: <sha>  spec_hash: <sha256 of spec.md>
isolation: subagent | same-session
personas: fuzzer, attacker, stranger          # merged file only; single-persona files name one
scope: full | delta                           # delta: see "Delta rounds"
started: <iso>  finished: <iso>

## Environment
<Exactly how the system was brought up and exercised: commands run from
"How to run", versions seen, fixtures used. Anything that did not work as
written is a finding of category env.>

## Claims
### C1 — PASS
- baseline: <the verify line as run> → <observed>
- attempts (fuzzer):
  1. <what was tried> → <observed> → held
  2. …
  3. <an input outside the claim's bounds> → <observed> → broke (out-of-bound, F-N-3)
- attempts (attacker): …
- attempts (stranger): …

### C4 — FAIL → F-N-1
- baseline: … → <observed, differs from expect>

### C7 — UNVERIFIABLE → F-N-2 (env)
- reason: <what in "How to run" or "Entry points" was missing>

### C9 — PASS (carried r2)
- baseline: check exit 0 at <head> (scripted)

## Findings
### F-N-1  fingerprint: <claim-id>-<short-slug>  repeat-of: F-(N-1)-2 | none  personas: fuzzer, stranger
- claim: C4
- category: implementation-bug | spec-gap | env
- severity: high | medium | low
- scope: in-bound | out-of-bound
- triage: loop | deferred → <follow-up key> | note   # filled by the skill, not the verifier
- repro: <exact steps or command a stranger can rerun>
- observed: <what happened>
- expected: <what the spec says>
- note: <one line of interpretation, optional>

## Spec-level findings
<Contradictions between claims, validation statements with no negative
claim, claims that cannot be verified as written, bounds too vague to
decide membership. Each becomes a finding with category spec-gap and
claim "spec".>

## Rechecks
<Delta rounds only, when the plan has a `recheck` list. One entry per
finding the previous round sent back.>
- F-(N-1)-2 <fingerprint>: fixed
  1. <its repro as rerun> → <observed>
- F-(N-1)-5 <fingerprint>: open        # the finding is reported again, same fingerprint

## Files opened
<Every path read during the run, one per line, including scratch files.>

## Coverage
claims: 12  pass: 11  fail: 1  unverifiable: 0  attempts: 123  deferred: 0
```

## Bounds and scope

Each claim in the spec has a `bounds:` line. Attempts stay inside it. A
break on an input outside it is written as an attempt ending
`→ broke (out-of-bound, F-N-k)` and as a finding with
`scope: out-of-bound`; it does not change the claim's verdict. A claim is
FAIL only for a break inside its bound (`scope: in-bound`). When personas
disagree about scope for the same fingerprint, `in-bound` wins.

## Delta rounds

After a valid round, `report.py plan` may choose `scope: delta`: one
verifier (`persona: retest`) attacks only the target claims (not PASS last
round, or new, reworded or regressed since). Every other live claim is
**carried**: the merged file shows `### C9 — PASS (carried rK)` with the
round `K` it last earned a PASS in and a baseline line. The baseline is the
claim's scripted `check:` at the new head, or, for `check: none`, the
baseline the retest verifier ran by hand (no attempts). A carried claim
whose baseline fails is not carried: it becomes a target or a FAIL. The
header carries `scope: delta`; `personas:` names who ran.

A claim's verdict does not say everything the previous round sent back: a
high break outside a claim's bounds leaves the claim PASS, and a
spec-level or env finding has no claim. So the plan also lists every
`triage: loop` finding of the previous round under `recheck`. A claim with
one is a target, and the retest verifier runs even when no claim is.
Each entry ends the round in one of two ways: reported again under the
same fingerprint, or `fixed` under `## Rechecks` with the rerun that shows
it. The merged file names which (`fixed (retest)`, `open → F-N-k`, or
`missing` when the verifier left it out). Passing scripted checks never
close a finding. The one finding not listed is the merge's own
`env-<persona>-no-report`: the claims that persona owed are UNVERIFIABLE,
so they are targets already.

## Fingerprints

`<claim id>-<three to five word slug of the failure>`, lower-case, hyphens.
The verifier compares against its own previous reports (given as inputs)
and sets `repeat-of` when the same claim fails the same way. The skill uses
fingerprints for `ledger.json` and the valve.

Before merging, cluster findings on the same claim that quote the same
spec or plan line and the same failing input. The cluster takes the
fingerprint of the earliest report (an earlier round's slug first, then
persona order) and lists every persona. The other slugs go to `note:` as
`also reported as <slug>`, so the ledger and the valve see one fingerprint
per defect. Clusters are the one judgement in the merge: the skill writes
them to `verification/clusters-round-N.json` (`{"<member slug>":
"<cluster slug>"}`) and `report.py merge` applies them.

## Severity

- `high`: data loss, security, a stated acceptance criterion not met, a
  crash on plausible input.
- `medium`: wrong result on edge input, misleading error, missing rejection
  that the spec promised.
- `low`: cosmetic, wording, a nice-to-have the spec did not promise.

## Lint (`report.py lint` and `report.py finish` on the merged file)

1. `verdict:` line present with one of the three values.
2. Every `### C<n>:` in `spec.md` (except `status: removed-*`) appears as
   `### C<n> — PASS|FAIL|UNVERIFIABLE`.
3. Every PASS that is not carried has at least `min_attempts` numbered
   attempts under **each** persona in `personas:` (default 3; 1 for
   `type: ux`). `max_attempts` is an instruction to the verifier, not a
   lint rule: extra attempts are wasted time, not an invalid report.
4. Every FAIL and UNVERIFIABLE has a finding with a `repro:` line (or
   `reason:` for env).
5. `## Files opened` contains no repo-relative path with a source extension
   (`.java .kt .ts .tsx .js .py .go .rs .rb .cs .swift .scala .c .cpp .h`)
   that is not listed under `## Entry points` in the spec. Absolute paths
   (the verifier's own scratch payloads and scripts) are not checked.
6. `verdict: CLEAN` only if no finding is `triage: loop` and
   unverifiable = 0 (`triage.md`).
7. `## Coverage` counts match the claim sections.
8. For every merged `### F-` block, earlier `round-*.md` files are searched
   for its fingerprint; when one matches, `repeat-of:` names that file's
   id. A merged block with `repeat-of: none` whose fingerprint appears in an
   earlier merged report, or whose persona block carried a `repeat-of`,
   fails lint.
9. Every entry of the plan's `recheck` list is either a finding of this
   round with the same fingerprint or a `fixed` line under `## Rechecks`
   with at least one numbered rerun. `report.py finish` refuses the round
   while this rule fails, unless it is recorded `--invalid`.

A report that says CLEAN and fails any rule is INVALID. The skill re-prompts
the persona once with the failing rule numbers, then records INVALID.
