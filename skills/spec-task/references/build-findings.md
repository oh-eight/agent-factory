# Findings in build reports

Every role that reports a problem uses the verification finding shape
(`../../adversarial-review/references/report-template.md`) with a role token
in the id so it cannot collide with the verifiers' `F-N-n`:

```markdown
### F-N-<role>-<n>  fingerprint: <claim-id>-<three-to-five-word-slug>  blocking: yes | no
- claim: C4 | spec
- category: implementation-bug | spec-gap | env | test-gap
- severity: high | medium | low
- repro: <exact steps or command a developer can rerun>
- observed: <what happened>
- expected: <what the spec says>
```

Role tokens: `qa`, `sec`, `ux`, `mut`, `flake`, `check`. `blocking: yes` for
`high` and `medium`; `low` is `no`, except security findings, which are
always `yes`. `test-gap` is for weak, missing or flaky tests and routes
to qa; the other categories route to the builder.
