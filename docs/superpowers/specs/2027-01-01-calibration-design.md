# Calibration: the factory learns what matters to you

Status: draft, waiting for approval. Planned for 0.6.0.

## Why

People weigh the same problem differently. A security engineer, a product
engineer, a PM and a designer would each send different findings back. Today
the factory rates every problem the same way for everyone. In one benchmark run
it spent a third round on messages that were off screen on a phone, while no
claim was failing. `learner` tunes the factory's own settings, never this.

## What you get

**`/factory calibrate`**, about two minutes. It shows up to eight real problems
from your past runs, one at a time, and you answer *fix*, *list it* or *ignore*:

```
3 of 8   from the finance ledger run
On a phone, the message after an import is off screen.
The import worked. Nothing is lost.

  [1] fix it before the PR   [2] list it in the PR   [3] ignore it
```

It ends with the rules it understood and asks you to confirm or edit them:

```
From your answers:
  layout and placement      list it
  missing tests             fix, one round
  security, not reachable   list it
  wrong amounts             fix until clean
Save these? [yes] [change one] [no]
```

**It stays current.** What you do afterwards counts as a signal: changing a
claim's stakes, dropping an added claim, asking for a listed problem to be
fixed, or saying in a review that one did not matter. When two signals from
different runs agree with each other and not with your rules, the final report
proposes one rule with its evidence. Nothing changes until you say yes, and a
rule you refuse is not proposed again for the same evidence.

## How it works

- `$FACTORY_HOME/priorities.md` holds the rules: one line each, readable and
  editable, with where it came from. A rule can be for one repository.

  ```
  - layout: list          (calibrated 2027-01-10)
  - test-gap: fix-once    (calibrated 2027-01-10)
  - security: fix         owner/repo only (you, 2027-01-12)
  ```
- Each finding gets a `kind:` from a fixed list: `wrong-result`, `data-loss`,
  `leak`, `access`, `security`, `crash`, `misleading`, `layout`,
  `accessibility`, `performance`, `wording`, `test-gap`, `docs`. The reviewer
  names the kind; it does not see your rules, so they cannot colour what it
  reports.
- `report.py triage` looks up the kind and applies the rule: *fix* is until
  clean, *fix-once* is the run's one round, *list* is a known limit, *ignore* is
  recorded but not in the PR. No rule means today's table.
- `directives.py` gives the rules to the spec-writer and spec-critic, so that
  claims and their stakes start out right. Verifiers do not get them.
- Signals are written to `$FACTORY_HOME/signals.jsonl` by the commands that
  already handle these actions. A script counts them; no agent guesses.
- The dashboard shows your rules and what each one changed in a run.

## Limits that calibration cannot move

- Data loss, leaks and open access are always fixed until clean. For one run you
  can still say otherwise, as today (`/factory KEY stakes C7 low`).
- *ignore* never hides a failing high-stakes claim: it is listed.
- Rules decide what is done about a problem, never whether it is looked for.

## With no past runs

A new user gets eight example problems that ship with the factory, chosen to
separate security, product, design and data priorities. Nobody picks a role: two
people with the same job still answer differently.

## Approaches considered

1. **Pick a role at setup.** Quick, but a stereotype, and nobody updates it.
2. **Learn only from actions.** Accurate, but takes many runs to be useful.
3. **A short session on real problems.** Useful at once, but goes stale alone.

Chosen: 3 to start, 2 to keep it current.

## Not in this version

- Sharing rules across a team, or several people in one home.
- Changing how hard verifiers attack. That stays with the claim's stakes.
- Rewriting skill text for each person: rules are data, skills stay the same.

## How we know it works

- Replay past runs with two opposite sets of rules: they must send back
  different problems, and both must still fix every data loss, leak and access
  hole.
- After calibrating on past runs, count how often a later action contradicts a
  rule. It should fall from run to run.

## My calls, to check while reading

- Two agreeing signals before a proposal, from different runs.
- At most one proposal per run.
- The list of kinds above.
