# Calibration

People weigh the same problem differently. `/factory calibrate` asks this
person, and `report.py triage` then sorts problems by their rules
(`$FACTORY_HOME/priorities.md`). It needs a person: with nobody to ask, print
`calibrate needs a person; nothing was changed` and end. Never answer for them,
from a job title or from anything else you know about them.

`CAL` is `../pipeline/scripts/calibrate.py`, `H` is `$FACTORY_HOME`.

## `calibrate`

1. `python3 "$CAL" sample --home "$H"` prints up to eight `questions`. With
   `examples: true` say once that these are examples, since there are no past
   problems to ask about. No questions: every kind has a rule. Show them
   (`rules`, below) and offer to change one, or to be asked again (`sample
   --again`, which also asks about kinds that have a rule).
2. A question with `kind: null` comes from an older run: name its kind from
   "Kinds" in `../../adversarial-review/references/report-template.md`. One that
   turns out to be `data-loss`, `leak` or `access` is not asked: those are
   always fixed.
3. Ask one problem at a time, with the harness's question tool when it has one:

   ```
   3 of 8   from LOCAL-1
   On a phone, the message after an import is off screen.
   The import worked. Nothing is lost.

     [1] fix it before the PR   [2] list it in the PR   [3] ignore it
   ```

   Say in two short sentences, in plain words, what a person sees and what it
   did or did not break, from `observed`, `expected`, `repro` and `claim`; no ids
   of claims, no code. Do not say how serious the factory found it, and do not
   recommend an answer. "I don't know" skips the problem.
4. Write the answers to a scratch file as `[{"kind", "answer": "fix" | "list" |
   "ignore", "high"}]`, with `high` as it came, and run
   `python3 "$CAL" understand --answers <file>`. No answers: say that nothing
   was changed, and end.
5. Print its `text` and ask `Save these? [yes] [change one] [no]`. A change can
   be any of: fix until clean (`fix`), fix, one round (`fix-once`), list it in
   the PR (`list`), ignore it (`ignore`). It can also be for one repository
   (`"repo": "owner/repo"` on that rule). Say once that until clean is for
   what a spec promised and is more than a small flaw: a small one, or a case
   outside the promise, gets one round.
6. After a yes: write the rules to a scratch file and run `python3 "$CAL" save
   --home "$H" --rules <file>`. Say where they are and that they can be edited
   there. Stopping before the yes keeps nothing.

Rules that are not in the answers stay as they were.

## `calibrate yes|no <kind>`

`python3 "$CAL" answer --home "$H" --kind <kind> --say yes|no`, and print what it
prints. Exit 2: there is nothing to answer; say so.

## `calibrate rules`

`python3 "$CAL" rules --home "$H"`. A line it warns about is a typo in the file:
show it with the fix, and change the file only when the person agrees. No rules:
name `/factory calibrate`.
