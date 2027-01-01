# Verification report

One file per persona (`verification/round-N-<persona>.md`) in this exact
shape, then one merged file (`verification/round-N.md`) in the same shape
with the attempts of every persona that attacked a claim under it. The merged file is
written by `scripts/report.py merge`, never by hand. The lint below runs on
the merged file; a report that fails it is INVALID, whatever its verdict
says.

```markdown
# Verification round N — KEY
verdict: CLEAN | OPEN | FINDINGS | BLOCKED
head: <sha>  base: <sha>  spec_hash: <sha256 of spec.md>
isolation: subagent | subsession | same-session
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

### C10 — FAIL (carried r2) → F-2-3              # nobody is fixing it: open or a known limit

### C11 — PASS (scripted)
- baseline: check exit 0 at <head> (scripted, covers the whole bound; failed at the base)

## Findings
### F-N-1  fingerprint: <claim-id>-<short-slug>  repeat-of: F-(N-1)-2 | none  personas: fuzzer, stranger
- claim: C4
- category: implementation-bug | spec-gap | env
- kind: wrong-result | crash | layout | …       # what kind of problem it is, from the list below
- severity: high | medium | low
- scope: in-bound | out-of-bound
- impact: data-loss | leak | access | none     # what the break you saw does
- stakes: high | medium | low                   # this line and the next: filled by report.py triage
- triage: loop | open | limit | deferred → <follow-up key> | note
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

## Who attacks what

`report.py plan` gives each claim to the personas that fit its type and
stakes, as the plan's `personas` map (persona → claim ids), and to each claim
its fewest and most attempts per persona (`attempts`):

| Claim | Personas | Attempts |
|---|---|---|
| high, any type | the persona for its type, attacker and fuzzer | 3 to 6 |
| medium | one: attacker for `security`, stranger for `ux`, else fuzzer | 2 to 4 (`ux` 1 to 2) |
| low | the same one; none when its check passes | 1 |

`lean` and `strict` change this (`../../spec-task/references/rigor.md`). A
persona missing from config `personas` passes its claims to the first one
configured. Config `verify.partition` replaces the types' personas or, set to
`false`, sends every claim to every persona (the plan then has
`personas: null`); `verify.attempts` replaces ranges by stakes or type.

In the merged file a claim carries attempts only from the personas that
owed it, and `personas:` names who ran. A persona the plan names that
left no report, because it returned nothing or was never spawned, becomes
the finding `env-<persona>-no-report` and its claims are UNVERIFIABLE.

When the setup command of `## How to run` fails (`baseline.py --setup`,
exit 4), nobody is spawned. The merged file has `personas: preflight`,
the single finding `env-setup-failed` and every claim UNVERIFIABLE, which
is a BLOCKED round.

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
whose baseline fails is not carried: it becomes a target or a FAIL. A claim
that failed while triage sent nothing back is carried as the FAIL it is. The
header carries `scope: delta`; `personas:` names who ran.

## Scripted claims

In any round the plan may list a claim under `scripted`: the spec marks
its check `cover: exhaustive`, the check passes at this head, and
`baseline.py --red-at` saw the same command fail at the base commit. No
persona is given the claim; the merge writes `### C11 — PASS (scripted)`.
A low-stakes claim needs only the passing check. Otherwise
only `functional`, `perf` and `compat` claims qualify, and never one that
failed, was UNVERIFIABLE or had a finding sent back in the round the plan
builds on. A verifier never writes `(scripted)` itself.

## Head

The `head:` line of a persona file is the `head_sha` it was given. A file
with another head is dropped by the merge (finding
`env-<persona>-no-report`), and `selfcheck` prints `R10 head …` for it.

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

- `high`: data loss; a security or tenancy break; a stated acceptance
  criterion not met; a crash on plausible input.
- `medium`: a wrong result on edge input; a misleading error; a rejection
  the spec promised that does not happen.
- `low`: cosmetic, wording, a nice-to-have the spec did not promise. Layout too:
  something off screen, cut off, misplaced or badly focused, as long as the
  person can still finish what they came to do.

## Kinds

`- kind:` says what went wrong, whatever it costs. Take the first that fits; a
spec-level or `env` finding has none.

| Kind | Use it when |
|---|---|
| `data-loss`, `leak`, `access` | the break you saw does this; the `impact` says the same |
| `security` | a weakness, and nothing reached through it yet |
| `wrong-result` | the answer, the total or the saved value is wrong |
| `crash` | it stops, hangs or shows a stack trace |
| `misleading` | it works, and tells the person something untrue |
| `accessibility` | someone using a keyboard, a screen reader or low vision is left out |
| `layout` | off screen, cut off, overlapping, misplaced |
| `performance` | right, and too slow or too heavy |
| `wording` | true, and unclear or badly put |
| `test-gap` | the product is fine; a test is missing, weak or flaky |
| `docs` | a README, a comment or help text disagrees with the product |

## Lint (`report.py lint` and `report.py finish` on the merged file)

1. `verdict:` line present with one of its values; when `isolation:`
   is present in the header, its value is `subagent`, `subsession`, or
   `same-session` (`R1 isolation <value>` otherwise).
2. Every `### C<n>:` in `spec.md` (except `status: removed-*`) appears as
   `### C<n> — PASS|FAIL|UNVERIFIABLE`.
3. Every PASS that is not carried or scripted has at least the fewest attempts the
   plan's `attempts` map gives it, numbered, under **each** persona
   that owed the claim (the plan's `personas` map; every persona in
   `personas:` when the map is `null`). The upper number is an
   instruction to the verifier, not a lint rule: extra attempts are
   wasted time, not an invalid report.
4. Every FAIL and UNVERIFIABLE has a finding with a `repro:` line (or
   `reason:` for env).
5. `## Files opened` contains no repo-relative path with a source extension
   (`.java .kt .ts .tsx .js .py .go .rs .rb .cs .swift .scala .c .cpp .h`)
   that is not listed under `## Entry points` in the spec. Absolute paths
   (the verifier's own scratch payloads and scripts) are not checked.
6. `verdict: CLEAN` only if no finding is `loop` or `open` and nothing is
   UNVERIFIABLE without a settled finding (`triage.md`).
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

`R12`: every finding but a spec-level or `env` one has a `kind:` from "Kinds".
`triage` asks the same of the build reviewers.

Each verifier runs rules 1 to 5 and 9 on its own file before it returns
(`report.py selfcheck --persona <persona>`) and does the missing work
then, so the lint of the merged file is a second check, not the first.

A report that says CLEAN and fails any rule is INVALID. The skill re-prompts
the persona once with the failing rule numbers, then records INVALID.
