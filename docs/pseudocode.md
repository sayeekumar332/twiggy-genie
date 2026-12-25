# Algorithms, with worst-case time and space

These are the ten algorithms that carry the behaviour of Twiggy Genie, written as algorithm boxes. Each is derived from the code (file and function named under each box). The worst-case inputs, the line-by-line cost accounting and worked numbers are in [complexity-proofs.md](complexity-proofs.md). The numbers were checked by running the real code (`scripts/verify_complexity.py`).

**Symbols**

| Symbol | Meaning | Value in our dataset |
|---|---|---|
| r | restaurants in the user's city | 20 |
| d | dishes of one restaurant | 25 |
| D | dishes in the user's city, D = Σ dᵢ | 500 |
| k | result limit (at most 20) | 10 by default |
| mᵢ | dishes of restaurant i that survive the filters | at most d |
| ℓ | length of a dish name | at most 36 (column allows 160) |
| n | distinct dishes in the cart (one restaurant only) | at most d = 25 |
| S | model calls allowed in one chat turn | 10 |
| M | messages already in the chat history | grows with the chat |

---

## Algorithm 1: SearchRestaurants

`services.search_restaurants`

```
Algorithm 1  SearchRestaurants(u, F, k)
// u: user (city, diet, allergen mask, optional coordinates)      F: filters (cuisine, rating, price, ETA, dish name, spice)
// R[1..r]: restaurants of u.city that pass the restaurant filters   DISH[ρ]: dishes of restaurant ρ
// M: matching dishes of one restaurant      V: result views      limit: k clamped to 1..20
// H: count of dishes that match F.dishName but are blocked for u, by reason (ALLERGEN, DIET, JAIN)
 1  limit ← max(1, min(k, 20))
 2  R ← { ρ : ρ.city = u.city ∧ restaurantFilters(ρ, F) }                // city index
 3  DISH ← dishes of every ρ ∈ R, grouped by restaurant                  // one query, D rows
 4  V ← ∅ ;  H ← { }
 5  for each ρ ∈ R do
 6      if u has coordinates then (la, ln) ← u.coordinates
 7      else (la, ln) ← AVG(lat, lng) over the r restaurants of u.city   // one query, scans r rows, run once per ρ
 8      travel ← max(1, ⌈haversine((la, ln), ρ) / 30 × 60⌉)
 9      M ← ∅
10      for each δ ∈ DISH[ρ] do
11          if CheckDish(u, δ) = v ≠ ∅ then
                if F.dishName ≠ ∅ and F.dishName ⊆ δ.name then H[v.code] ← H[v.code] + 1
                continue                                                    // the blocked dish is never returned
12          if δ fails the price, spice or name filter then continue
13          eta ← δ.prep + travel
14          if eta > F.maxEta then continue
15          M ← M ∪ { (eta, δ.price, δ) }
16      end for
17      if M = ∅ then continue
18      sort M by (eta, price)
19      V ← V ∪ { view(ρ, first 3 of M, |M|) }
20  end for
21  return (the limit best of V, ordered by (rating descending, ETA ascending), H)   // heap of size limit
    // H ≠ { } with V = ∅ means: the dish exists but cannot be served to u (issue 30)
```

| | Worst case |
|---|---|
| Time | O(D·ℓ + Σ mᵢ log mᵢ + r² + r log k), which is O(D·(ℓ + log d) + r²) |
| Space | O(D + r) |
| Worst input | no coordinates on the user, no filters except a name that appears in every dish, a user whom no rule blocks, so every dish matches (mᵢ = dᵢ) |

---

## Algorithm 2: AddToCart

`services.add_to_cart`

```
Algorithm 2  AddToCart(u, id, q, mode, cap)
// u: user      id: dish id      q: quantity      mode ∈ {add, set}      cap: optional spending limit stated by the user
// rows[1..n]: cart rows of u joined with their dishes      ρ: the dish's restaurant
 1  if mode ∉ {add, set} or q is not a whole number (≥ 1 for add, ≥ 0 for set) then fail INVALID_INPUT
 2  δ ← dish id                          if none then fail NOT_FOUND
 3  rows ← cart rows of u                                                   // one query, n rows
 4  cur ← quantity of δ in rows, or 0                                       // scan of rows
 5  new ← cur + q if mode = add else q
 6  if new = 0 then delete the row of δ; return ViewCart(u)
 7  if new > 20 then fail INVALID_INPUT
 8  ρ ← restaurant of δ
 9  if ρ is closed then fail CLOSED
10  if CheckDish(u, δ) ≠ ∅ then fail ALLERGEN / DIET / JAIN
11  if rows ≠ ∅ and rows[1].restaurant ≠ ρ then fail MIXED_RESTAURANT
12  if new > cur then
13      others ← Σ price × qty over rows with dish ≠ δ
14      limit ← cap if given else u.budget
15      if limit is set and others + δ.price × new > limit then fail BUDGET
16  end if
17  store (u, δ, new)
18  return ViewCart(u)
```

| | Worst case |
|---|---|
| Time | O(n) |
| Space | O(n) |
| Worst input | a cart that already holds every other dish of the restaurant, so n = d − 1 rows are read, scanned and summed |

---

## Algorithm 3: PreviewOrder

`services.preview_order`, `confirmations.create_confirmation`, `confirmations.cart_hash`

```
Algorithm 3  PreviewOrder(u)
// rows[1..n]: cart rows of u with dishes      items: (dish id, qty) pairs      H: cart hash      c: new confirmation
 1  rows ← cart rows of u                                              // n rows
 2  if rows = ∅ then fail EMPTY_CART
 3  ρ ← restaurant of rows[1]
 4  if ρ is closed then fail CLOSED
 5  for each (row, δ) ∈ rows do
 6      if CheckDish(u, δ) ≠ ∅ then fail
 7  end for
 8  total ← Σ δ.price × row.qty
 9  items ← [(row.dish, row.qty) for each row]
10  H ← SHA-256( join("|", sort(items)) )                               // sort: n log n
11  c ← new confirmation (id ← "cnf_" + 128 random bits, owner u, restaurant ρ, hash H, total, used ← false, expires ← now + 300 s)
12  cart ← ViewCart(u)                                                  // n rows, plus one location query
13  return (c.id, c.expires, cart, total, needsAcknowledgement(total))
```

| | Worst case |
|---|---|
| Time | O(n log n + r) |
| Space | O(n) |
| Worst input | a full cart (n = d) for a user with no coordinates (the location query scans r rows) |

---

## Algorithm 4: PlaceOrder (confirmation consume)

`services.place_order`, `confirmations.consume_confirmation`

```
Algorithm 4  PlaceOrder(u, token, ack)
// token: confirmation id      ack: acknowledged total, optional      rows[1..n]: cart rows of u with dishes
 1  rows ← cart rows of u                                              // n rows
 2  items ← [(row.dish, row.qty) for each row]
 3  c ← confirmation with id token                                     // primary key lookup
 4  if c = ∅ or c.user ≠ u then fail NOT_FOUND                         // another user's id looks like a missing one
 5  if c.total > 2000 and ack ≠ c.total then fail ACK_REQUIRED
 6  H ← SHA-256( join("|", sort(items)) )                               // n log n
 7  won ← UPDATE confirmations SET used ← true
 8         WHERE id = token ∧ user = u ∧ used = false ∧ expires > now ∧ hash = H     // one atomic statement
 9  if won ≠ 1 then fail ALREADY_USED, EXPIRED or CART_CHANGED
10  for each (row, δ) ∈ rows do
11      if ρ is closed or CheckDish(u, δ) ≠ ∅ then roll back (the confirmation is un-consumed); fail
12  end for
13  travel ← travelMinutes(u, ρ)                                        // one location query, r rows if no coordinates
14  order ← new order (items from rows, total ← c.total, prep ← max δ.prep, travel, confirmation ← c.id)
15  delete the cart rows of u
16  return view(order)
```

| | Worst case |
|---|---|
| Time | O(n log n + r) |
| Space | O(n) |
| Worst input | a full cart (n = d) and a user with no coordinates |
| Concurrency | the update in lines 7 to 9 changes at most one row, so two simultaneous calls with the same id cannot both succeed; the unique constraint on `orders.confirmation_id` is a second guard |

---

## Algorithm 5: CheckDish (allergen and diet rule)

`guardrails.check_dish`

```
Algorithm 5  CheckDish(mask, diet, δ)
// mask: the user's allergens as a bitmask      diet ∈ {veg, jain, eggetarian, nonveg}
// δ.mask: the dish's allergens as a bitmask    level(veg) = 0, level(egg) = 1, level(nonveg) = 2    userLevel(veg) = userLevel(jain) = 0, userLevel(eggetarian) = 1, userLevel(nonveg) = 2
 1  if δ.mask AND mask ≠ 0 then
 2      hit ← { a ∈ ALLERGENS : bit(a) ∈ δ.mask AND mask }             // names for the message
 3      return ALLERGEN(hit)
 4  if level(δ.veg_type) > userLevel(diet) then return DIET
 5  if diet = jain and δ.jain_friendly = false then return JAIN
 6  return ∅
```

| | Worst case |
|---|---|
| Time | O(1): one AND, two table lookups; building the message scans the 7 allergen names |
| Space | O(1) |
| Worst input | a dish that breaks the rule through an allergen, which also builds the message |

---

## Algorithm 6: ConfirmDecision (plain yes)

`agent.confirm.decide`, `last_question_is_other`, `is_plain_yes`, `confirms_amount`

```
Algorithm 6  ConfirmDecision(text, gate, history)
// text: the user's message      gate.pending: waiting preview (id, total, highValue) or ∅      gate.since: user messages since the preview
// history: the conversation so far (the agent's last message is its last element)
 1  if gate.pending = ∅ or gate.since < 1 then return ∅                 // leave it to the model
 1a if LastQuestionIsOther(history) then return ∅                       // the yes answers another question (issue 23)
 2  p ← gate.pending
 3  if not p.highValue then
 4      if IsPlainYes(text) then return place(p.id)
 5      return ∅
 6  if gate.since ≥ 2 and ConfirmsAmount(text, p.total) then return place(p.id, p.total)
 7  if IsPlainYes(text) or ConfirmsAmount(text, p.total) then return askExactTotal(p)
 8  return ∅

Algorithm 6c  LastQuestionIsOther(history)
 1  m ← text of the last message if its author is the agent, else return false
 2  Q ← sentences of m that end with "?"                                // the last question counts wherever it sits in m
 3  if Q = ∅ then return false
 4  return Q[|Q|] has no order word (place, order, confirm, total, pay, okay, right, ...)   // a price alone is not an order word

Algorithm 6a  IsPlainYes(text)
 1  t ← trim(lowercase(text))
 2  return t ≠ "" and |t| ≤ 40 and t matches ^(YES | PLACE)( separator (YES | PLACE | FILLER) )* separator*$

Algorithm 6b  ConfirmsAmount(text, total)
 1  if |text| > 200 or text has no agreement word or text has a refusal word then return false
 2  nums ← all digit runs in text, commas removed, converted to integers
 3  return total ∈ nums
```

| | Worst case |
|---|---|
| Time | O(L) for a message of L characters (trim and lower-case); 6c is O(M) for the agent's last message of M characters (at most 4,000 in practice), and L ≤ 1000, so O(1); the pattern work is capped at 40 and 200 characters; the largest single cost is converting a run of up to 200 digits to an integer, at most 200² character steps |
| Space | O(1) |
| Worst input | a 200-character message made of one long digit run, or a 40-character string of repeated words such as "order order order" |

---

## Algorithm 7: AgentTurn

`agent.loop.run_turn`

```
Algorithm 7  AgentTurn(u, chat, text)
// chat.messages: history (M messages)      gate: pending preview and user-message counter      S ← 10 model calls at most
// tools: the eight tools      MAX ← 8000 characters per tool result sent back to the model
 1  if gate.since ≠ ∅ then gate.since ← gate.since + 1                // the user spoke after the preview
 2  append text to chat.messages
 3  d ← ConfirmDecision(text, gate)
 4  if d = place(...) then run place_order through the same gate; return a templated reply          // no model call
    if d = askExactTotal then return a templated reply                                              // no model call
 5  system ← base prompt + PastOrders(u) note + cart note + pending-preview note + offer note   // offer note: the last assistant question, when text is a yes to it; O(|text|)
    tools ← all tools minus {search_restaurants, get_menu} unless the closing question offers a lookup        // same turn only
 6  spoke ← false;  retried ← false
 7  for step ← 1 to S do
 8      msgs ← chat.messages without thinking blocks of earlier turns                           // one pass over M
 9      reply ← model(system, msgs, tools)
10      if reply has no text and asks for no tool then
11          if not retried then retried ← true; continue
12          reply.text ← a plain "could not put an answer together" sentence
13      if reply asks for no tool then append reply; break
14      for each tool call t in reply do
15          if t = place_order and gate.since ≠ ∅ and gate.since < needed then result ← error USER_CONFIRMATION_REQUIRED
16          else result ← run t through the service functions (Algorithms 1 to 5, 8)
17          send min(|result|, MAX) characters of result back to the model
18      end for
19      append reply and the tool results to chat.messages;  save a copy of chat.messages          // a new list each time (issue 26)
20  end for
21  if no text was sent this turn then send one plain sentence
22  save a copy of chat.messages, and gate                                                       // the last reply is stored too (issue 26)
```

| | Worst case |
|---|---|
| Server time (without model latency) | O(S · (M + t · T_tool)), t tool calls per step |
| Tokens sent to the model, one turn | O(S · H), H = tokens in the history |
| Tokens sent over a chat of T turns | O(S · g · T²), because every turn re-sends everything before it (g = growth per turn); T ≤ 30 turns per chat |
| Space | O(T · g) stored in the chat row; g is at most S · 8000 characters |
| Worst input | every step calls tools and every tool result is at the 8000-character cap, turn after turn |

---

## Algorithm 8: OrderStatus

`orders.order_status`, `orders.schedule_minutes`

```
Algorithm 8  OrderStatus(order, now)
// order.placed, order.prep, order.travel, order.cancelledAt      speed: simulator speed-up (1 = real time)
// START: the minute at which each of the 5 statuses begins
 1  if order.cancelledAt ≠ ∅ then return CANCELLED
 2  elapsed ← (now − order.placed) in minutes × speed
 3  prepEnds ← max(order.prep, 3)
 4  START ← { PLACED: 0, ACCEPTED: 1, PREPARING: 2, OUT_FOR_DELIVERY: prepEnds, DELIVERED: prepEnds + order.travel }
 5  current ← PLACED
 6  for each (status, start) ∈ START, in order do
 7      if elapsed ≥ start then current ← status
 8  end for
 9  return current
```

| | Worst case |
|---|---|
| Time | O(1): the table always has 5 entries |
| Space | O(1) |
| Note | the status is computed from the clock, so no worker process runs and nothing is stored per status change |

---

## Algorithm 9: PastOrders (the user's usual orders)

`services.past_orders`

```
Algorithm 9  PastOrders(u)
// W ← 20 newest non-cancelled orders looked at      LIMIT ← 3 baskets returned
// order.items: list of (dish, quantity), at most n = 25 distinct dishes      groups: map from basket key to a record
 1  O ← the W newest orders of u that are not cancelled, newest first               // one query, only u's own rows
 2  groups ← empty map
 3  for each order o ∈ O do
 4      key ← (o.restaurant, sorted list of (dish, quantity) in o.items)
 5      if key ∈ groups then groups[key].times ← groups[key].times + 1
 6      else groups[key] ← { restaurant: o.restaurant, items: o.items, times: 1, rank: |groups| }
 7  end for
 8  best ← the first LIMIT records of groups sorted by (times descending, rank ascending)
 9  for each g ∈ best do add the restaurant name to g                               // at most LIMIT lookups
10  return best
```

| | Worst case |
|---|---|
| Time | O(N log W + W · n log n), N = all orders of the user (the query takes the newest W); with W = 20 and n = 25 the term W · n log n is about 2,300 steps |
| Space | O(W · n) |
| Database | 1 query for the orders plus at most LIMIT = 3 restaurant lookups (checked by `tests/test_complexity_claims.py`) |
| Worst input | the 20 newest orders are all different baskets of 25 distinct dishes each: no grouping happens, 20 keys are built and sorted |

---

## Algorithm 10: WatchOrder (live order tracking)

`tracking.watch_order`, `tracking.stream_order`

```
Algorithm 10  WatchOrder(u, id)
// POLL ← 5 s     MAX ← 5400 s     CAP ← 50 streams      open: number of streams open in this process
// OrderStatus is Algorithm 8       next(order, now): seconds until the first schedule entry later than elapsed, or none
 1  if order id does not belong to u then return NOT_FOUND                     // same answer as a missing order
 2  if open ≥ CAP then return TOO_MANY_STREAMS
 3  open ← open + 1;   last ← none;   waited ← 0
 4  while true do
 5      order ← read the order and its restaurant                              // one short database session
 6      status ← OrderStatus(order, now);   wait ← next(order, now)
 7      if status ≠ last then send "status" event;   last ← status
 8      else send keep-alive
 9      if status ∈ {DELIVERED, CANCELLED} then send "done";   break
10      if waited ≥ MAX then send "done" with reason timeout;   break
11      step ← POLL if wait = none else max(0.05, min(wait, POLL))
12      sleep(step);   waited ← waited + step
13  end while
14  open ← open − 1                                                            // also when the client disconnects
```

| | Worst case |
|---|---|
| Time per stream | at most MAX / POLL = 1,080 passes of lines 5 to 12, each O(1) (Algorithm 8 plus 2 SQL statements) |
| Events sent | at most 5 `status` events and 1 `done`, because the status only moves forward (or to CANCELLED) |
| Space | O(1) per stream; O(CAP) per process |
| Worst input | a long order nobody cancels: the loop wakes every 5 s between schedule entries |

