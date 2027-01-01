Build a meal planner for one household: a web app to keep recipes, plan the week's meals and get one shopping list for the week, with a backend that stores the data and a frontend to use it from a browser.

What it should do:

- Recipes: keep recipes with their ingredients (an amount, a unit and a name each), steps, tags and how many people they serve. See any recipe for a different number of people.
- Import: paste a recipe as plain text, the way it comes from a message or a web page, and get a recipe that can be checked and corrected before it is saved.
- Search: find recipes by name, ingredient or tag.
- Week plan: put recipes on the days and meals of a week, each for a number of people, move them around, and copy a week to start the next one.
- Shopping list: one list for a week that adds up the same ingredient across all its meals, in sensible units, grouped the way a shop is laid out. Tick things off while shopping.
- Pantry: keep track of what is at home and how much. The shopping list leaves out what the pantry already covers, cooking a planned meal uses it up, and the app can say which recipes can be cooked from what is there.
- Cost: give ingredients a price, and see what a recipe costs per serving and what a week's meals cost against a weekly budget.
- Print and export: print a week's plan and its shopping list, and get all the data out as a file that can be loaded again.

What matters:

- The amounts are always right and the same everywhere they appear. Adding up and scaling never lose or invent anything.
- Nothing is lost when the app restarts.
- The shopping list works well on a phone in a shop, and planning is pleasant on a laptop.

It runs on one machine with one command and needs no outside services. The technology is up to you. There is one household, so logins and sharing are out of scope, and so are nutrition values, looking up recipes or prices online, and ordering groceries.

This is too much for one pull request. Split it into tickets that each ship as their own pull request, in an order that works, so that the app starts and its tests pass after every one of them.
