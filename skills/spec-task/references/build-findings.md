# Findings in build reports

Every role that reports a problem uses the verification finding shape
(`../../adversarial-review/references/report-template.md`) with a role token
in the id so it cannot collide with the verifiers' `F-N-n`:

```markdown
### F-N-<role>-<n>  fingerprint: <claim-id>-<three-to-five-word-slug>
- claim: C4 | spec
- category: implementation-bug | spec-gap | env | test-gap
- kind: wrong-result | crash | layout | …
- severity: high | medium | low
- impact: data-loss | leak | access | none
- repro: <exact steps or command a developer can rerun>
- observed: <what happened>
- expected: <what the spec says>
```

`kind` is one word from the list in
`../../adversarial-review/references/report-template.md`.

Role tokens: `qa`, `sec`, `ux`, `mut`, `flake`, `check`. `test-gap` is for
weak, missing or flaky tests. `impact` says what the failure you saw does,
not what it might grow into: anything but `none` is fixed whatever the claim's
stakes. Whether a finding is fixed, left open or noted is decided by
`report.py triage`; roles report and do not argue for a round.
