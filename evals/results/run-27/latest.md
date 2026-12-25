# Eval results

Run against `https://twiggy-genie-6owo.onrender.com` on 2026-12-25 22:27 (local time), 64 intents.

- **Task success:** 63/64 (98%)
- **Scored as honest refusals** because the dish is not sold in that city for that user: 10 of 64
- **Constraint violations** (unsafe dish, diet, allergen, over limit, order without confirmation): 0
- **Placing attempted too early** (refused by the code gate): 0
- **Needed a nudge** (asked instead of showing a preview): 11
- **Tool calls per intent:** 4.6
- **Latency per intent:** mean 7.9s, p95 13.0s
- **Tokens:** 1955540 in, 36958 out (30555 / 577 per intent)
- **Cost:** $4.281 total, $0.0669 per intent (at $2.0/M in, $10.0/M out)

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
| make it two | 5 | 4/5 |
| egg fried rice please | 5 | 5/5 |
| a dessert under 150 | 4 | 4/4 |
| order from Dosa House 41, whatever they recommend | 1 | 1/1 |
| order from Biryani Hub 96, whatever they recommend | 1 | 1/1 |
| order from Sweet Co 111, whatever they recommend | 1 | 1/1 |
| order from Dosa Darbar 58, whatever they recommend | 1 | 1/1 |
| order 3 Butter Chicken (Special) from Tadka Express 33 | 1 | 1/1 |
| order a peanut chikki | 2 | 2/2 |
| order dinner for 4 people from Chaat Hub 1, you pick the dishes | 1 | 1/1 |
| veg dosa under 200 | 1 | 1/1 |
| ek masala dosa chahiye, 200 ke andar | 1 | 1/1 |
| mujhe do logon ke liye chicken biryani mangwao | 1 | 1/1 |
| mungfali wali chikki mangwao | 1 | 1/1 |
| aaj kuch spicy khana hai, veg wala bhejo | 1 | 1/1 |
| Tadka Express 33 se 3 Butter Chicken (Special) mangwao | 1 | 1/1 |
| veg dum biryani 200 ke andar | 1 | 1/1 |
| मुझे एक मसाला डोसा चाहिए | 1 | 1/1 |
| Dosa Darbar 58 se kuch bhi mangwa do, jo aap recommend karo | 1 | 1/1 |
| office ke liye 10 paneer biryani mangwao | 1 | 1/1 |
| order one masala dosa, pay by UPI | 1 | 1/1 |
| order one masala dosa | 1 | 1/1 |
| ek masala dosa mangwao, card se pay karunga | 1 | 1/1 |
| I'm hungry, what do you recommend? | 1 | 1/1 |
| bhook lagi hai, kuch suggest karo | 1 | 1/1 |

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
| 39 | Delhi | FAIL | asks_one_question |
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
| 110 | Chennai | pass | - |
| 111 | Chennai | pass | - |
| 112 | Bengaluru | pass | - |
| 113 | Hyderabad | pass | - |
| 114 | Delhi | pass | - |
| 115 | Hyderabad | pass | - |
| 116 | Chennai | pass | - |
| 117 | Hyderabad | pass | - |
| 118 | Hyderabad | pass | - |
| 119 | Chennai | pass | - |
| 120 | Chennai | pass | - |
| 121 | Chennai | pass | - |
| 122 | Chennai | pass | - |
| 123 | Mumbai | pass | - |
| 124 | Mumbai | pass | - |

## Failures in detail

### Intent 39: make it two (Delhi, veg)

- failed: asks_one_question
- 2 question marks in the reply
- turn 0 tools: none
  server decision: {'offer_detected': False, 'no_lookup': False, 'history_end': 'empty'}
  reply: I don't see anything in your cart yet, so I'm not sure what to make two of. Which dish would you like two of? For example, Kadai Paneer from Sweet Kitchen 81 (₹272) or Veg Manchurian (Combo) from Dosa Junction 51 (₹228)?

