Build a simple finance ledger: a web app where one person keeps track of their money, with a backend that stores the data and a frontend to use it from a browser.

What it should do:

- Accounts: keep several, such as a bank account, cash, a credit card and savings, and always see what each one holds and the total.
- Transactions: record income, spending and transfers between accounts. Money never appears or disappears: every entry moves an amount from one place to another, and the books always balance.
- Corrections: fix a mistake without rewriting history, so it stays clear what was changed and when.
- Categories: sort spending into categories the user can manage.
- Search: find transactions by date, account, category, amount or text.
- Budgets: set a monthly limit for a category and see how much is left, or how far over it is.
- Reports: spending by category, income against spending by month, and how the total has changed over time, with charts.
- Import and export: bring in a bank's CSV file without creating duplicates, and get everything out again as CSV.

What matters:

- The numbers are always right, to the cent, and the same everywhere they appear.
- Nothing is lost when the app restarts.
- Adding a transaction is quick, and the app is pleasant to use on a laptop and on a phone.

It runs on one machine with one command and needs no outside services. The technology is up to you. There is one user and one currency, so logins, sharing, exchange rates and connections to banks are out of scope.

Ship it as one pull request.
