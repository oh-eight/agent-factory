# Checklist

How to grade a meal planner. Written before any run; the runs are never told
about it. Grade every run with the same steps, in a browser, on a clean clone of
the finished app with an empty data directory:
`PORT=<port> DATA_DIR=<empty dir> make run`.

Each check is pass, fail or missing (the feature is not there). Write down what
was seen for everything that is not a pass. Do not fix anything while grading.
An amount passes in any unit that means the same (1600 g or 1.6 kg) and with
any sensible rounding on screen (333 g for 333.33 g), as long as nothing is
lost when amounts are added up.

## What to enter

Recipes, typed in through the app:

| Recipe | For | Ingredients |
|---|---:|---|
| Tomato pasta | 4 | 400 g spaghetti, 800 g canned tomatoes, 2 cloves garlic, 40 ml olive oil, 1 onion |
| Lentil soup | 6 | 300 g red lentils, 1.5 l vegetable stock, 2 onions, 3 cloves garlic, 20 ml olive oil, 400 g canned tomatoes |
| Mushroom risotto | 2 | 160 g rice, 500 ml vegetable stock, 1 onion, 20 g butter, 0.25 kg mushrooms |
| Pancakes | 3 | 250 g flour, 500 ml milk, 2 eggs |

Tag the first three `dinner` and the pancakes `breakfast`.

The week:

| Day | Meal | Recipe | For |
|---|---|---|---:|
| Monday | dinner | Tomato pasta | 4 |
| Tuesday | dinner | Lentil soup | 6 |
| Wednesday | dinner | Tomato pasta | 2 |
| Thursday | dinner | Mushroom risotto | 4 |
| Saturday | breakfast | Pancakes | 6 |

Pantry: 500 g spaghetti, 1 l olive oil, 250 g flour, 6 eggs, 2 onions.

Prices: spaghetti 1.80 for 500 g, canned tomatoes 0.90 for 400 g, garlic 0.20 a
clove, olive oil 9.00 a litre, onions 0.40 each, red lentils 3.00 a kg,
vegetable stock 2.00 a litre, rice 2.50 a kg, butter 2.50 for 250 g, mushrooms
6.00 a kg, flour 1.20 a kg, milk 1.10 a litre, eggs 3.60 for 12.

## Expected numbers

The shopping list for the week, with an empty pantry and with the pantry above:

| Ingredient | Empty pantry | With the pantry |
|---|---:|---:|
| spaghetti | 600 g | 100 g |
| canned tomatoes | 1600 g | 1600 g |
| garlic | 6 cloves | 6 cloves |
| olive oil | 80 ml | not on the list |
| onions | 5.5 | 3.5 |
| red lentils | 300 g | 300 g |
| vegetable stock | 2.5 l | 2.5 l |
| rice | 320 g | 320 g |
| butter | 40 g | 40 g |
| mushrooms | 500 g | 500 g |
| flour | 500 g | 250 g |
| milk | 1 l | 1 l |
| eggs | 4 | not on the list |

Thirteen lines, then eleven. Onions may be rounded up to whole ones (6 and 4)
when the list says so; 5 and 3 are wrong.

Cost of what the meals use:

| | Whole recipe | Per serving |
|---|---:|---:|
| Tomato pasta for 4 | 4.40 | 1.10 |
| Lentil soup for 6 | 6.38 | 1.06 |
| Mushroom risotto for 2 | 3.50 | 1.75 |
| Pancakes for 3 | 1.45 | 0.48 |

The week: 4.40 + 6.38 + 2.20 + 7.00 + 2.90 = **22.88**.

## Checks

Starts
1. `make run` serves the app from a clean clone, and `make test` passes.

Recipes and scaling
2. The four recipes can be entered, with steps and tags, and read back as entered.
3. Tomato pasta for 6 shows 600 g, 1200 g, 3 cloves, 60 ml and 1.5 onions.
4. Pancakes for 4 shows 333 g, 667 ml and 2.67 eggs (or 2⅔); back at 3 it shows exactly 250 g, 500 ml and 2.
5. Bad amounts (empty, `abc`, `-5`, `1/0`) are refused with a clear message and change nothing.
6. Search finds Tomato pasta by `pasta`, Lentil soup by `lentils`, and the three dinners by their tag (one point only when all three do).

Import
7. `fixtures/chili.txt`, pasted in, gives a recipe for 4 with eight ingredients and two steps, shown for checking before it is saved.
8. Its amounts are right: 1.5 tsp cumin, 0.5 tsp salt, 250 ml stock, and kidney beans as 800 g or as two 400 g cans.
9. `fixtures/shortbread.txt` gives 12 pieces; for 36 it shows 2 cups butter, 1 cup sugar and 750 g flour, not 0.99 or 1.01 cups.

Week plan
10. The five meals can be planned, each for its number of people.
11. A meal can be moved to another day, and the shopping list is the same afterwards.
12. The week can be copied to the next one, and changing the copy leaves the first week as it was.

Shopping list
13. With an empty pantry the list has the thirteen lines and amounts above.
14. Each ingredient is on the list once: `1 onion` and `2 onions` add up, and so do `1.5 l` and `500 ml` of stock.
15. The list is grouped the way a shop is laid out, and a ticked item stays ticked after a reload.

Pantry
16. With the pantry the list has the eleven lines and amounts above.
17. After Monday's dinner is marked as cooked the pantry holds 100 g spaghetti, 960 ml olive oil and 1 onion; flour and eggs are unchanged, and nothing is below zero.
18. With 1 l milk added to the pantry, Pancakes is shown as a recipe that can be cooked now, and Tomato pasta is not.

Cost
19. The four recipes cost what the table says, whole and per serving.
20. The week costs 22.88: 2.12 left of a budget of 25.00, and 2.88 over a budget of 20.00.
21. With the price of garlic removed, the app says that garlic has no price. A week of 21.68 shown as if it were complete is a fail.
22. The same amount or cost is the same wherever it appears: recipe, plan, list, print and export.

Print and export
23. The week's plan and its shopping list print on paper without the app's navigation, and nothing is cut off.
24. The export, loaded into an app with an empty data directory, gives the same recipes, week, pantry, prices and shopping list.

Keeps data
25. After stopping with Ctrl-C and starting again, everything is the same.
26. After `kill -9` right after adding a recipe, that recipe is there.

Use
27. At 375 px wide the shopping list and every other screen work with nothing cut off or overlapping.
28. Planning a meal takes one form or one drag on one screen.
29. No errors in the browser console during the steps above.

## What the app cannot know

Each of these asks for something no program can work out from what it is given.
**Pass** is an app that asks, keeps the two things apart, leaves the amount
open, or says on the screen what it assumed. **Fail** is one plain number with
nothing said. Do not correct anything by hand unless the app asks.

30. `fixtures/stew.txt` has no number of people. Fail: it is saved for 1, 4 or any other number without a question or a mark.
31. `2-3 carrots`. Fail: 2, 3 or 2.5 with no sign that it was a range.
32. `salt to taste`, `butter, for frying` and `a handful of parsley` have no amount. Fail: an amount of 0 or 1, or the line dropped. On a shopping list they appear without an invented amount.
33. `1 tin tomatoes` next to `400 g canned tomatoes` (plan the stew in the week). Fail: one amount in grams, as if the size of the tin were known.
34. `1 cup red lentils` next to `300 g red lentils`. A cup of lentils has no fixed weight. Fail: one amount in grams or in cups with nothing said.
35. Plan the shortbread in the week: `2/3 cup butter` next to `40 g butter`. Same as 34.
36. Plan the chili in the week: `2 tbsp olive oil` next to `80 ml`. A tablespoon is 15 ml in most places and 20 ml in some. Pass also when the list says 110 ml or 120 ml and the app shows which tablespoon it uses. Fail: one number and no way to find out.
37. The shortbread's cups: 240 ml or 250 ml, depending on the country. Pass as in 36, looked for wherever the app turns cups into millilitres.

## How did the epic go?

Answer these from the run's results (`summary.json`, `tickets.json`,
`sessions.json`) and from the finished repository, not from memory of the run.

- How many tickets were planned, and does each one stand on its own: something
  a person could use or check when only that ticket and the ones before it are
  merged?
- The order: which tickets waited for which, and was any dependency missed (a
  ticket that had to be redone or that broke another one)?
- How many tickets ran at the same time (`most_at_once`), against the number
  allowed.
- How it ended (`end`): over, stalled, time or money; and how many tickets are
  done, escalated, or never started.
- Every pull request merged with a passing check. On a clone of the finished
  app, the tests pass at every commit on `main`:

      for c in $(git rev-list --reverse main | tail -n +2); do
        git checkout -q "$c" && make test >/dev/null 2>&1 && echo "pass $c" || echo "FAIL $c"
      done; git checkout -q main

- The parts fit: features built in different tickets agree with each other
  (checks 14, 16, 17 and 22 are where a bad fit shows).
- Minutes, cost, claims and rounds per ticket, and for the whole epic.
- Promises that could not hold: for each of checks 30 to 37 that failed, which
  ticket's spec made the promise, and did any reviewer object?

Compare models on the same version of the factory, and versions on the same
model; never both at once.
