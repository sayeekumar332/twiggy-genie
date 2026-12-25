# Complexity proofs and worked examples

This document derives the worst-case time and space of each algorithm in [pseudocode.md](pseudocode.md). For each one it gives (1) which inputs are the worst case and why, (2) the cost of every line added up, (3) a worked numeric example with our real dataset, and (4) a check against the running code.

The check is `scripts/verify_complexity.py`. It builds a synthetic city with r restaurants of d dishes, calls the real service functions, and counts SQL statements and dish checks. Run it with `cd backend && python ../scripts/verify_complexity.py`. The output quoted below is from that script.

## What the dataset gives us

- 6 cities, 20 restaurants each, 25 dishes each: **r = 20, d = 25, D = r·d = 500** per city (120 restaurants and 3,000 dishes in all).
- Longest dish name in the data: **ℓ = 36** characters (the column allows 160; average 20).
- One restaurant per cart, so **n ≤ d = 25**.
- Search limit **k ≤ 20**. Chat limits: **S = 10** model calls per turn, **8,000** characters per tool result sent to the model.

Cost model: one "step" is one basic operation (a comparison, an addition, a bit test, one row read). A database query counts as one statement plus the rows it reads. Python sorts cost at most about m·log₂(m) comparisons for m items.

---

## Algorithm 1: SearchRestaurants

### Worst-case input
The cost has three parts: reading the dishes, testing and sorting them, and the location query inside the restaurant loop. Each is maximal when:
1. **The user has no stored coordinates.** Then line 7 runs a database aggregate for every restaurant. (All throwaway users made by `/api/eval/token` are like this, so they always take this path.)
2. **No rule blocks any dish** (no allergens, a non-veg diet) and **no filter removes any**, apart from a name filter whose text appears in every dish. Every dish then passes lines 11 to 14, so mᵢ = dᵢ, and line 18 sorts the largest possible lists. A filter that removed dishes would only shorten the sorts, and a missing name filter would remove the ℓ factor.
3. **limit ≥ r**, so the final heap holds every result.

### Line-by-line cost
| Lines | Work | Cost |
|---|---|---|
| 2 | read the city's restaurants through the city index | O(log 120 + r) = O(r) |
| 3 | one query reading every dish of those restaurants | O(D) rows |
| 5 to 20 | loop over r restaurants | r iterations |
| 7 | aggregate over the r restaurants of the city, once per iteration | r × r = **r²** row reads in total |
| 8 | haversine | O(1) each, O(r) in total |
| 10 to 16 | for every dish: CheckDish O(1), three numeric filters O(1), a name test O(ℓ), ETA O(1) | D × (1 + ℓ) = O(D·ℓ) |
| 18 | sort mᵢ tuples | Σ mᵢ log mᵢ |
| 19 | build a view of 3 dishes | O(1) each, O(r) in total |
| 21 | pick the best k of r with a heap | O(r log k) |

Total: **T(r, d) = O(D·ℓ + Σ mᵢ log mᵢ + r² + r log k)**. With mᵢ ≤ d this is O(r·d·(ℓ + log d) + r²).

### Worked example with our data (r = 20, d = 25, D = 500)
| Part | Count |
|---|---|
| dishes read (line 3) | 500 |
| CheckDish calls (lines 10 to 11) | 500 |
| name-test characters, worst case (500 × 36) | 18,000 (average name: 500 × 20 = 10,000) |
| sort comparisons, bound (20 × 25 × log₂ 25 = 20 × 116.1) | 2,322 |
| location aggregate rows (line 7: 20 queries × 20 rows) | 400 |
| heap (20 × log₂ 20) | 86 |
| SQL statements (2 + r) | 22 |

Without a name filter the total is about 500 + 2,322 + 400 + 86 ≈ 3,300 steps; with the worst-case name filter about 21,000. Either way, it is far below a millisecond of work. Latency in the evals (mean 8.9 s per conversation) is almost entirely the model.

### How it scales (checked by the script)
| r | d | D | CheckDish calls | SQL statements | location rows r² | sort bound Σ m·log₂ m |
|---|---|---|---|---|---|---|
| 5 | 25 | 125 | 125 | 7 | 25 | 580 |
| 10 | 25 | 250 | 250 | 12 | 100 | 1,161 |
| 20 | 25 | 500 | 500 | 22 | 400 | 2,322 |
| 40 | 25 | 1,000 | 1,000 | 42 | 1,600 | 4,644 |
| 20 | 50 | 1,000 | 1,000 | 22 | 400 | 5,644 |
| 20 | 100 | 2,000 | 2,000 | 22 | 400 | 13,288 |

Reading the table:
- CheckDish calls equal D exactly in every row, so the linear term is exact.
- SQL statements equal r + 2 exactly: two data queries plus one location query per restaurant. That confirms line 7 runs r times.
- Doubling r (20 to 40) doubles D but **quadruples** the location rows (400 to 1,600). Doubling d (25 to 50) leaves them at 400 and only doubles the dish work. That is the signature of the r² term.

### Where the quadratic term matters
r² exceeds r·d·log₂ d when r > d·log₂ d = 25 × 4.64 ≈ **116 restaurants in one city**. Our cities have 20, so the r² term is small today. If a city had hundreds of restaurants, the location query would need to run once instead of once per restaurant (a one-line change: compute the location before line 5). We have not made that change, because it does not affect the results at our size and we did not want a late change to the live code.

### Space
- `DISH` holds all D dishes: O(D).
- `V` holds at most r views, three sample dishes each: O(r).
- `M` is rebuilt per restaurant and holds at most d tuples: O(d).
- **S = O(D + r)**. Example: 500 dish objects plus 20 views.

### Tightness
The lower bound is Ω(D) for any input in the class above: with diet and allergen as bitmask tests there is no index that skips a dish, so each of the D dishes must be examined once. The upper and lower bounds match for the linear part, which the script confirms exactly (calls = D).

### Change of 25 Dec (issue 30): the blocked-dish counter
When a dish name is searched, a dish that `CheckDish` blocks is also tested against the name once (one substring test, O(ℓ), the same cost as the name filter on line 12) and, on a match, one of at most three counters is incremented (O(1)). Every dish is visited once, so this adds at most O(D·ℓ), which is already inside the bound. Space grows by 3 integers. The bound above does not change.

---

## Algorithm 2: AddToCart

### Worst-case input
A cart that already holds every other dish of the restaurant (n = d − 1 rows), adding the last one with mode `add` to a new dish. Then lines 3, 4, 13 and 18 each touch all the rows, and line 12 is taken (a cost increase), so the budget sum runs.

### Cost
| Lines | Work | Cost |
|---|---|---|
| 1 to 2 | validate, one dish read by primary key | O(1) |
| 3 | cart rows joined with dishes | O(n) |
| 4 | find the current quantity | O(n) |
| 7 to 11 | open, CheckDish, same-restaurant tests | O(1) |
| 13 | sum of price × qty over the other rows | O(n) |
| 17 | one insert or update | O(1) |
| 18 | ViewCart: one query, a sum and a max over n rows | O(n) |

Total **T = O(n)**, **S = O(n)** (the joined rows).

### Worked example (n = 25, the largest cart)
Rows read: 24 in line 3, scanned 24 in line 4, summed 24 in line 13, read again 25 in line 18: about 100 steps. The script shows the last add on a 25-dish cart: **1 dish check, 6 SQL statements**, the same for n = 5, 10, 25 and 50. The statement count does not depend on n; only the row work does.

---

## Algorithm 3: PreviewOrder

### Worst-case input
A full cart (n = d = 25) for a user without coordinates. Every dish is checked, the hash sorts the largest list, and the location query scans r rows.

### Cost
| Lines | Work | Cost |
|---|---|---|
| 1 | cart rows | O(n) |
| 5 to 7 | CheckDish for every row | n × O(1) |
| 8, 9 | total and item list | O(n) |
| 10 | sort n pairs, then hash a string of about 9n bytes | O(n log n + n) |
| 11 | insert one row | O(1) |
| 12 | ViewCart (O(n)) plus the location query (O(r)) | O(n + r) |

**T = O(n log n + r)**, **S = O(n)**.

### Worked example (n = 25, r = 20)
25 CheckDish calls, 25 additions, sort ≤ 25 × log₂ 25 = 116 comparisons, hash of about 25 × 9 = 225 bytes, 25 rows read again, 20 rows for the location: about 25 + 25 + 116 + 25 + 20 ≈ 210 steps. The script reports **25 dish checks and 5 SQL statements** for n = 25 (and 5, 10, 50 give n checks and 5 statements).

---

## Algorithm 4: PlaceOrder

### Worst-case input
Same as Algorithm 3: n = 25 and no coordinates. Failure paths (wrong id, expired, already used) are cheaper, because they stop before lines 10 to 15.

### Cost
| Lines | Work | Cost |
|---|---|---|
| 1, 2 | cart rows and item pairs | O(n) |
| 3 to 5 | primary-key lookup, owner and acknowledgement test | O(1) |
| 6 | sort n pairs and hash | O(n log n) |
| 7 to 9 | one conditional UPDATE by primary key | O(1) |
| 10 to 12 | CheckDish for every row | O(n) |
| 13 | location query | O(r) |
| 14, 15 | build the order (items from rows, max of prep) and delete the cart rows | O(n) |

**T = O(n log n + r)**, **S = O(n)**.

### Worked example (n = 25, r = 20)
25 rows read + 116 comparisons for the sort + 25 dish checks + 20 location rows + 25 for the items + 25 for the delete ≈ 235 steps. The script reports **25 dish checks and 8 SQL statements** for n = 25.

### Why one winner is guaranteed (correctness, not speed)
Lines 7 to 9 are one UPDATE whose WHERE clause includes `used = false`. A database applies a single UPDATE atomically per row, so if two callers send the same id at the same time, one sees `used = false` and changes it, and the other finds 0 rows changed (`won ≠ 1`). The unique constraint on `orders.confirmation_id` stops a second order for the same confirmation even if that logic failed.

---

## Algorithm 5: CheckDish

### Worst-case input
A dish whose allergen mask overlaps the user's (line 1 is true): then line 2 builds the message by scanning the 7 allergen names.

### Cost
Line 1 is one bitwise AND and a comparison: O(1). Line 2 scans the fixed list of 7 allergens: 7 steps. Lines 4 and 5 are two dictionary lookups and two comparisons. So **T = O(1)** (at most about 7 + 3 steps) and **S = O(1)**.

### Worked example
User mask `0b0000100` (peanut). Dish mask `0b0000100`. AND = `0b0000100` ≠ 0, so it returns ALLERGEN after scanning 7 names to find the one that matches. A dish with mask 0 skips line 2 and costs 1 AND plus the diet test, 3 steps. In Algorithm 1 this check runs D = 500 times, which the script counted as exactly 500.

---

## Algorithm 6: ConfirmDecision

### Worst-case input
Both checks are capped by length, so the worst input is the longest text that reaches their pattern work: 40 characters for IsPlainYes, 200 for ConfirmsAmount (and the API allows at most 1,000 in any message). For the first, repeated words that can be matched in several ways ("order order order …"). For the second, one run of 180 digits with an agreement word, which makes the digit-to-integer conversion as long as possible.

### Cost
- A message is at most **1,000 characters** (the chat API rejects longer ones), so L ≤ 1000.
- IsPlainYes: line 1 trims and lower-cases the whole text, which is O(L). Line 2 first tests |t| ≤ 40, so the pattern only ever runs on at most 40 characters. Even if it tried every way to split the words, there are only a few words in 40 characters, so that work is bounded by a constant.
- ConfirmsAmount: the length test (≤ 200) is O(1); the agreement and refusal scans are O(L) with L ≤ 200; the digit scan is O(L); each integer conversion costs up to (digits)², at most 200² = 40,000 steps for one run.
- Therefore **T = O(L)** for a message of L characters, which is **O(1)** because L ≤ 1000, and **S = O(1)**.

### Measured (script)
| Input | Time per call |
|---|---|
| "order order order order order order " | 1.0 microsecond |
| "y,y,y,… (40 characters)" | 1.8 microseconds |
| "ok ok ok … (39 characters)" | 1.3 microseconds |
| a 20,000-character input (larger than the API allows) | about 15 microseconds, all of it the trim and lower-casing; the pattern never runs because the 40-character cap rejects it first |
| 200 characters: an agreement plus 180 digits | 3.3 microseconds |

---

## Algorithm 7: AgentTurn

### Worst-case input
The cost has two kinds: server work, and what is sent to the model. Both are worst when:
1. **Every step calls a tool** until the cap of S = 10 steps is reached.
2. **Every tool result is large**, at the 8,000-character cap (a menu or a big search result).
3. **This repeats for many turns** in one chat, since each turn re-sends the whole history.

### Cost
Per step on the server: line 8 is one pass over the M stored messages: O(M). The history is saved after each round of tool results and at the end, and each save copies the list (line 19 and line 22 of the algorithm), so a turn does at most S + 1 copies of O(M) each: O(S·M), inside the same bound. Each tool runs one of Algorithms 1 to 5 and 8. Sending the result back truncates it to 8,000 characters. So server time per turn is **O(S · (M + t·T_tool))** with t tool calls per step.

Tokens sent to the model:
- One turn: S calls, each carrying the whole history, so **O(S · H)** where H is the history size in tokens.
- A chat of T turns: let g be the history growth per turn. History before turn j is H₀ + (j − 1)·g, and each turn sends it S times, so the total is S · Σ (H₀ + (j − 1)·g) = **O(S · g · T²)**. The growth is **quadratic in the number of turns**, because nothing is trimmed (T ≤ 30, see the limits below).

Space: the chat row holds all T turns: **O(T · g)**, with g at most about S × (8,000 + a few hundred) ≈ 82,000 characters per turn.

### Worked example
- Worst case for one turn: S = 10 calls × 8,000 characters = 80,000 characters of tool results added to the history, about 20,000 tokens at roughly 4 characters per token (a rough conversion; JSON often uses more tokens than that). After two such turns the history is about 40,000 tokens, and a third turn would send it 10 times: about 400,000 tokens in that one turn.
- What we measured (full run-20, 49 conversations of 2 to 3 turns; the final run-28, with 64 scenarios, the longer prompt and the time-of-day list, used 28,410 input tokens per conversation, about 6% more): 1,308,338 input tokens in total, which is **26,701 per conversation**. That is 4.9 tool calls per conversation, far from the worst case, because most tool results are small and conversations are short.
- The plain-yes path (Algorithm 6) skips the model: O(1) tokens, one tool call.

### Limits that bound it, and one that does not
- A chat accepts at most **30 user messages** (`MAX_USER_MESSAGES_PER_SESSION`), then asks the user to start a new one; so T ≤ 30. A user may also send at most 60 chat turns a day. A message is at most 1,000 characters.
- The cap makes the growth finite: at most 30 × 82,000 ≈ 2.5 million characters stored per chat, in the unreachable worst case.
- What the code does not do is shorten the history inside those 30 turns. The model's context window is a hard ceiling, so a chat of many turns that all hit the 8,000-character cap would fail with an API error before the 30-message cap. For a food order (a few turns, measured 26,701 tokens for a whole conversation), this is not reached. If it were needed, the fix is to drop or summarise old tool results.

---

## Algorithm 8: OrderStatus

### Worst-case input
None is worse than another: the schedule always has 5 entries, and the loop in lines 6 to 8 always runs 5 times. A cancelled order returns at line 1 (cheapest).

### Cost
Lines 2 to 4: a subtraction, a maximum, and 5 table entries. Lines 6 to 8: 5 iterations. **T = O(1)** (about 15 steps), **S = O(1)**. The script confirms the schedule has 5 entries for any order.

### Worked example
Order with prep = 10 and travel = 18, placed at minute 0, SIMULATOR_SPEED = 1:
START = PLACED 0, ACCEPTED 1, PREPARING 2, OUT_FOR_DELIVERY 10, DELIVERED 28.
- elapsed = 0.5: only PLACED has start ≤ 0.5, so the result is PLACED.
- elapsed = 12: PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY (10 ≤ 12) hold, DELIVERED (28) does not, so the result is OUT_FOR_DELIVERY.
- elapsed = 28: all five hold, so DELIVERED. This equals prep + travel = 28, the ETA promised in search and preview (issue 11 in the issues log).
- cancelled order: returns CANCELLED at line 1, whatever the time.

---

## Algorithm 9: PastOrders

### Worst-case input
The 20 newest orders (W) are all different baskets, each with 25 distinct dishes (n): nothing groups, so line 4 builds 20 keys of 25 pairs each and the map ends with 20 records.

### Cost
- Line 1: one query for the newest W orders of this user. The database may sort all N of the user's orders to pick them, which is **O(N log W)** with a bounded top-W (N is small for one user).
- Lines 3 to 7: for each of W orders, sorting the basket costs **O(n log n)**; a map lookup is O(n) to hash the key. Total **O(W · n log n)**.
- Line 8: sorting at most W records is O(W log W), which is smaller than the line above.
- Line 9: at most LIMIT = 3 restaurant lookups.

### Worked example (W = 20, n = 25)
Sorting 25 pairs takes about 25 · log₂ 25 ≈ 25 · 4.6 ≈ 116 comparisons; 20 orders give about 2,300 comparisons. SQL statements: 1 + at most 3 = at most 4. The test builds 30 orders in 6 restaurants and checks both that the statements are at most 4 and that no more than 20 orders were counted.

### Space
The 20 orders and their keys: **O(W · n)**, about 500 pairs.

---

## Algorithm 10: WatchOrder

### Worst-case input
An order that is never cancelled and has a long schedule (late PREPARING to OUT_FOR_DELIVERY gap), so that between schedule entries the loop wakes only because of the 5-second poll cap, and the stream lives until the 90-minute limit.

### Cost
- Each pass (lines 5 to 12) does one order read and one restaurant read (2 SQL statements), Algorithm 8 (O(1)), `next` over 5 schedule entries (O(1)) and a sleep: **O(1)** work.
- The number of passes is bounded by the stream limit: waited grows by at least 0.05 s and by POLL = 5 s except just before a schedule entry, so passes ≤ MAX / POLL + (number of schedule entries) = 1,080 + 5.
- Events: the status moves PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED in order (CANCELLED ends it), so at most 5 `status` events and 1 `done`. Passes without a change send only a keep-alive comment.
- Space: O(1) per stream (last status, waited). Over the process, at most CAP = 50 streams.

### Worked example
Order with prep = 10 and travel = 18 (the schedule of Algorithm 8: 0, 1, 2, 10, 28 minutes), SIMULATOR_SPEED = 1:
- Pass 1 at minute 0: status PLACED, event sent; `next` = 60 s, so the step is min(60, 5) = 5 s.
- Passes at 5, 10, … 55 s: the status is still PLACED, so only keep-alives are sent (11 passes).
- At about minute 1: ACCEPTED event. Then PREPARING at minute 2, OUT_FOR_DELIVERY at minute 10, DELIVERED at minute 28.
- Passes in the whole order: 28 min × 60 s ÷ 5 s ≈ 336 passes, about 672 SQL statements over 28 minutes, 5 `status` events, then `done`.
- A cancel at minute 1.5 is seen on the next pass, at most 5 s later; the stream sends CANCELLED and `done` and closes.

The tests drive the loop with a fake clock and sleep: the five statuses come once each in order, no sleep is longer than 5 s, a cancel during a sleep ends the stream, and a frozen clock ends it at the time limit (`tests/test_tracking.py`).

---

## Storage that grows without a bound

These are not about one call, but a reviewer may ask:
- **`confirmations`**: one row per preview, never deleted. Growth is O(number of previews). Each row is small (about 150 bytes).
- **`chat_sessions`**: one row per chat, with the whole history. Growth is O(T · g) per chat, see Algorithm 7.
- **`orders`**: one row per order. Growth is O(orders).
- **`chat_usage`**: one row per user per day.
A cleanup job for expired confirmations would be the first thing to add in production; at this scale (a free database) it is not needed.

## Summary

| Algorithm | Worst-case time | Worst-case space | Dominant term in our data |
|---|---|---|---|
| 1 SearchRestaurants | O(D·ℓ + D log d + r²) | O(D + r) | D = 500 dish checks |
| 2 AddToCart | O(n) | O(n) | n ≤ 25 rows |
| 3 PreviewOrder | O(n log n + r) | O(n) | sort of 25 pairs |
| 4 PlaceOrder | O(n log n + r) | O(n) | sort and revalidate 25 rows |
| 5 CheckDish | O(1) | O(1) | 7 allergen names at most |
| 6 ConfirmDecision | O(L), L ≤ 1000, so O(1) | O(1) | 40 and 200 character caps |
| 7 AgentTurn | O(S·(M + t·T_tool)) server; O(S·g·T²) tokens over a chat | O(T·g) | model calls, not our code |
| 8 OrderStatus | O(1) | O(1) | 5 table entries |
| 9 PastOrders | O(N log W + W·n log n) | O(W·n) | at most 4 SQL statements |
| 10 WatchOrder | O(MAX/POLL) passes, each O(1) | O(1) per stream | about 336 passes for a 28-minute order |
