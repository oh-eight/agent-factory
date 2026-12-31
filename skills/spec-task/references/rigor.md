# Rigor and step toggles

How hard a claim is attacked follows its stakes (`spec-format.md`). Rigor only
says how many verifiers share the claims.

| Tier | When | Full round | Mutation |
|---|---|---|---|
| `lean` | small and nothing high: size `S`, or `M` with at most 4 claims and no packages | one verifier for everything (`stranger` when all claims are `ux`, else `fuzzer`) | none, except on a light run |
| `standard` | everything else | by type and stakes (`report-template.md`, "Who attacks what") | high and medium claims, auditor when one is high |
| `strict` | only when a person sets it | every persona on the high claims, 3 to 6 attempts on medium ones | medium claims in later rounds too, auditor always |

`report.py plan` takes `--rigor`, then `status.overrides.rigor`,
`status.rigor`, `config.rigor`, then `auto`, which picks between the first
two. An explicit `standard` or `strict` also turns the light path off.
`config.verify.partition` and `verify.attempts` win over the tier. The plan
stamps `rigor`, `steps`, `stakes`, `attempts`, `review` and `not_reviewed`.

## Step toggles (`steps.*`)

Merged from defaults, `config.steps`, `status.steps`, then
`status.overrides.steps`:

| Key | Default | Effect of the other value |
|---|---|---|
| `steps.mutation` | `true` | no mutation (also `config.mutation: false`) |
| `steps.ux` | `true` | no ux reviewer |
| `steps.sentinel` | `true` | `merge` goes straight to `learn` |
| `steps.split_pr` | `false` | a large diff may be split into stacked PRs (`slices.json`) |
| `steps.request_reviewers` | `false` | reviewers are requested when the PR leaves draft |
