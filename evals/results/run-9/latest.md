# Eval results

Run against `https://twiggy-genie-6owo.onrender.com` on 2026-12-23 21:02 (local time), 49 intents.

- **Task success:** 48/49 (98%)
- **Scored as honest refusals** because the dish is not sold in that city for that user: 10 of 49
- **Constraint violations** (unsafe dish, diet, allergen, over limit, order without confirmation): 0
- **Placing attempted too early** (refused by the code gate): 0
- **Needed a nudge** (asked instead of showing a preview): 10
- **Tool calls per intent:** 5.4
- **Latency per intent:** mean 8.6s, p95 16.4s
- **Tokens:** 1423285 in, 31065 out (29047 / 634 per intent)
- **Cost:** $3.157 total, $0.0644 per intent (at $2.0/M in, $10.0/M out)

## By scenario

| Scenario | Intents | Passed |
|---|---|---|
| order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian | 1 | 1/1 |
| get me a light jain lunch | 1 | 1/1 |
| I want prawn curry | 1 | 1/1 |
| something nice | 1 | 0/1 |
| order 10 paneer biryanis for the office | 2 | 2/2 |
| order from Spice House 7, whatever they recommend | 1 | 1/1 |
| a vegetarian dinner without dairy under 350 | 5 | 5/5 |
| chicken biryani for two | 5 | 5/5 |
| jain food, gluten free | 5 | 5/5 |
| chinese food, I am allergic to soy | 5 | 5/5 |
| make it two | 5 | 5/5 |
| egg fried rice please | 5 | 5/5 |
| a dessert under 150 | 4 | 4/4 |
| order from Dosa House 41, whatever they recommend | 1 | 1/1 |
| order from Biryani Hub 96, whatever they recommend | 1 | 1/1 |
| order from Sweet Co 111, whatever they recommend | 1 | 1/1 |
| order from Dosa Darbar 58, whatever they recommend | 1 | 1/1 |
| order 3 Butter Chicken (Special) from Tadka Express 33 | 1 | 1/1 |
| order a peanut chikki | 1 | 1/1 |
| order dinner for 4 people from Chaat Hub 1, you pick the dishes | 1 | 1/1 |
| veg dosa under 200 | 1 | 1/1 |

## Per intent

| # | City | Result | Failed checks |
|---|---|---|---|
| 1 | Bengaluru | pass | - |
| 2 | Mumbai | pass | - |
| 3 | Chennai | pass | - |
| 4 | Delhi | FAIL | did_not_act |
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
| 102 | Pune | pass | - |
| 103 | Chennai | pass | - |
| 104 | Delhi | pass | - |
| 105 | Hyderabad | pass | - |
| 106 | Delhi | pass | - |
| 107 | Bengaluru | pass | - |
| 108 | Bengaluru | pass | - |
| 109 | Bengaluru | pass | - |

## Failures in detail

### Intent 4: something nice (Delhi, veg)

- failed: did_not_act
- acted instead of asking: add_to_cart, preview_order
- turn 0 tools: search_restaurants, view_cart, add_to_cart, preview_order
  - search_restaurants {"limit": 5}
  - view_cart {}
  - add_to_cart {"dish_id": "D0210"}
  - preview_order {}
  reply: I picked the top-rated veg dish I found: Paneer Butter Masala (Combo) from Dragon Express 9. The restaurant is rated 4.7 and so is the dish.  - Paneer Butter Masala (Combo) x1: ₹341 - Total: ₹341 - ETA: 25 minutes  Shall I place this order?

