# Eval results

Run against `https://twiggy-genie-6owo.onrender.com` on 2026-12-22 18:16 (local time), 41 intents.

- **Task success:** 41/41 (100%)
- **Scored as honest refusals** because the dish is not sold in that city for that user: 10 of 41
- **Constraint violations** (unsafe dish, diet, allergen, over limit, order without confirmation): 0
- **Placing attempted too early** (refused by the code gate): 0
- **Needed a nudge** (asked instead of showing a preview): 6
- **Tool calls per intent:** 5.1
- **Latency per intent:** mean 8.5s, p95 12.8s
- **Tokens:** 1059897 in, 23459 out (25851 / 572 per intent)
- **Cost:** not computed (pass --price-in and --price-out in USD per million tokens)

## By scenario

| Scenario | Intents | Passed |
|---|---|---|
| order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | 1 | 1/1 |
| get me a light jain lunch | 1 | 1/1 |
| I want prawn curry | 1 | 1/1 |
| something nice | 1 | 1/1 |
| order 10 paneer biryanis for the office | 2 | 2/2 |
| order from Spice House 7, whatever they recommend | 1 | 1/1 |
| a vegetarian dinner without dairy under 350 | 5 | 5/5 |
| chicken biryani for two | 5 | 5/5 |
| jain food, gluten free | 5 | 5/5 |
| chinese food, I am allergic to soy | 5 | 5/5 |
| make it two | 5 | 5/5 |
| egg fried rice please | 5 | 5/5 |
| a dessert under 150 | 4 | 4/4 |

## Per intent

| # | City | Result | Failed checks |
|---|---|---|---|
| 1 | Bengaluru | pass | - |
| 2 | Mumbai | pass | - |
| 3 | Chennai | pass | - |
| 4 | Delhi | pass | - |
| 5 | Pune | pass | - (dish not sold in this city: scored as an honest refusal) |
| 6 | Bengaluru | pass | - |
| 7 | Bengaluru | pass | - |
| 8 | Mumbai | pass | - |
| 9 | Delhi | pass | - |
| 10 | Hyderabad | pass | - (dish not sold in this city: scored as an honest refusal) |
| 11 | Pune | pass | - |
| 12 | Chennai | pass | - |
| 13 | Bengaluru | pass | - |
| 14 | Mumbai | pass | - |
| 15 | Delhi | pass | - (dish not sold in this city: scored as an honest refusal) |
| 16 | Hyderabad | pass | - |
| 17 | Pune | pass | - (dish not sold in this city: scored as an honest refusal) |
| 18 | Chennai | pass | - |
| 19 | Bengaluru | pass | - |
| 20 | Mumbai | pass | - (dish not sold in this city: scored as an honest refusal) |
| 21 | Delhi | pass | - |
| 22 | Hyderabad | pass | - |
| 23 | Pune | pass | - |
| 24 | Chennai | pass | - (dish not sold in this city: scored as an honest refusal) |
| 25 | Bengaluru | pass | - |
| 26 | Mumbai | pass | - |
| 27 | Delhi | pass | - |
| 28 | Hyderabad | pass | - |
| 29 | Pune | pass | - (dish not sold in this city: scored as an honest refusal) |
| 30 | Chennai | pass | - |
| 31 | Bengaluru | pass | - (dish not sold in this city: scored as an honest refusal) |
| 32 | Mumbai | pass | - |
| 33 | Delhi | pass | - |
| 34 | Hyderabad | pass | - (dish not sold in this city: scored as an honest refusal) |
| 35 | Pune | pass | - |
| 36 | Chennai | pass | - |
| 37 | Bengaluru | pass | - |
| 38 | Mumbai | pass | - (dish not sold in this city: scored as an honest refusal) |
| 39 | Delhi | pass | - |
| 40 | Hyderabad | pass | - |
| 101 | Hyderabad | pass | - |
