# Low-level design

Modules, tables, contracts and sequences, written from the code. For the overall picture see [HLD.md](HLD.md); for step-by-step algorithms and their cost see [pseudocode.md](pseudocode.md).

## 1. Module map

| File | Responsibility | Depends on |
|---|---|---|
| `main.py` | Builds the app: routers, `/health`, the home page, the MCP mount; creates tables and seeds on first start | everything below |
| `api.py` | REST routes and request models; thin, calls `services` | `services`, `auth` |
| `mcp_app.py` | The eight MCP tools, the instructions text, and the bearer-token middleware | `services`, `auth`, `schemas` |
| `chat_api.py` | `/api/chat` (SSE), `/api/chat/status`, chat history; daily and per-chat caps | `agent`, `services` |
| `agent/loop.py` | One chat turn: gate, model loop, tool execution, history | `agent/*`, `services` |
| `agent/confirm.py` | Recognises a plain yes (English, Hinglish, Devanagari) or an exact-total confirmation; reads the payment method the user named; leaves a yes to the model when the agent's last question is not about the order (`last_question_is_other`, issue 23) | none |
| `agent/prompt.py` | System prompt, past-orders note, cart note, pending-preview note, payment note, offer note, time-of-day list, reply-language line | `models` |
| `agent/tools.py` | Tool specs from the MCP server; validates arguments; maps names to service calls | `services`, `schemas` |
| `agent/llm.py` | Anthropic Messages API over httpx; SSE parser; retries | none |
| `services.py` | All business logic | `guardrails`, `confirmations`, `orders`, `geo`, `models` |
| `guardrails.py` | Allergen, diet, jain, open, budget, same-restaurant, high-value rules; injection pattern check | none |
| `confirmations.py` | Create and atomically consume single-use ids | `models` |
| `orders.py` | Order status, schedule, remaining minutes, seconds until the next change | `models` |
| `tracking.py` | `GET /api/orders/{id}/stream` (SSE): pushes each status change; owner check; stream cap | `services`, `orders`, `api` |
| `auth.py` | Signup, login, tokens, profile validation, throwaway eval users | `guardrails`, `models` |
| `geo.py` | Haversine distance and travel minutes | none |
| `mealtime.py` | Meal period from the Indian clock; up to four dishes that suit it, checked against the user's diet and allergens | `guardrails`, `models` |
| `models.py`, `db.py`, `seed.py`, `errors.py`, `schemas.py` | Tables, engine and session helpers, dataset loader, the error type, response models | |

Dependency direction is one way: front ends (`api`, `mcp_app`, `agent`) call `services`; `services` calls `guardrails`, `confirmations`, `orders`; nothing below calls back up.

## 2. Tables

| Table | Key | Columns of note | Indexes and constraints |
|---|---|---|---|
| `users` | `id` (auto) | `email` (unique), `password_hash`, `city`, `diet`, `allergens` (JSON), `allergen_mask` (int bitmask), `budget`, optional `lat`, `lng`, `address_text` | unique email |
| `auth_tokens` | `token_hash` (SHA-256 of the token) | `user_id`, `created_at` | index on `user_id` |
| `restaurants` | `id` (`R001`…`R120`) | `city`, `cuisine`, `rating`, `price_band`, `is_open`, `open_hours`, `description` (never sent to the model) | index on (`city`, `is_open`) |
| `dishes` | `id` (`D0001`…`D3000`) | `restaurant_id`, `veg_type`, `jain_friendly`, `spice_level`, `allergens`, `allergen_mask`, `price`, `prep_minutes`, `rating` | foreign key and index on `restaurant_id` |
| `cart_items` | (`user_id`, `dish_id`) | `restaurant_id` (copied, so one restaurant per cart is one lookup), `qty` | composite primary key |
| `confirmations` | `id` (`cnf_` + 128 random bits) | `user_id`, `restaurant_id`, `cart_hash`, `total`, `used`, `expires_at` | index on `user_id` |
| `orders` | `id` (`ord_…`) | `items` (JSON snapshot), `total`, `prep_minutes`, `travel_minutes`, `placed_at`, `cancelled_at` | `confirmation_id` **unique**; index on `user_id` |
| `payments` | `order_id` | `method` (cod, upi, card), `status` (PAY_ON_DELIVERY, PAID, REFUNDED, NOT_CHARGED), `amount`, `reference`, `refund_reference` | foreign key to `orders`; simulated, no money moves |
| `reviews` | `id` | `order_id` (unique, one review per order), `user_id`, `restaurant_id`, `rating` (1 to 5), `comment` (at most 300 characters) | indexes on `user_id` and `restaurant_id`; the comment never reaches the model or the MCP tools |
| `chat_sessions` | `id` (`ses_…`) | `messages` (JSON history in model format), `gate` (JSON), `updated_at` | index on `user_id` |
| `chat_usage` | (`user_id`, `day`) | `turns` | composite primary key |

The chat history is saved after each round of tool results and again at the end of the turn. `save()` stores a copy of the list each time: the app's sessions keep objects after commit, so saving the same list object again looked unchanged to SQLAlchemy and the last reply was lost (issue 26).

**Allergen bitmask.** Bit positions follow `ALLERGENS = (dairy, egg, gluten, peanut, shellfish, soy, tree_nut)`, so dairy is bit 0 and tree_nut bit 6. The user mask and dish mask are ANDed.

**Diet levels.** Dishes: veg 0, egg 1, nonveg 2. Users: veg 0, jain 0, eggetarian 1, nonveg 2. A dish is allowed when its level is at most the user's; jain users also need `jain_friendly`.

## 3. Contracts

### 3.1 MCP tools (`/mcp`, bearer token)

| Tool | Arguments | Returns |
|---|---|---|
| `search_restaurants` | `cuisine`, `min_rating`, `max_price_band` (1-4), `max_eta_minutes`, `open_only` (default true), `query`, `dish_query`, `max_dish_price`, `min_spice`, `max_spice` (0-5), `limit` (1-20, default 10) | restaurants with at least one dish this user can eat, each with up to 3 sample dishes |
| `get_menu` | `restaurant_id`, `include_blocked`, `query`, `max_price`, `min_spice`, `max_spice` | the menu, with blocked dishes hidden and counted in `hidden_for_your_profile` |
| `add_to_cart` | `dish_id`, `quantity` (default 1), `mode` (`add` or `set`; quantity 0 with `set` removes), `max_total` | the cart |
| `view_cart` | none | the cart (budget, total, ETA, `needs_extra_confirmation`) |
| `preview_order` | none | `confirmation_id`, expiry, items, total, ETA, `requires_total_acknowledgement` |
| `place_order` | `confirmation_id`, `acknowledged_total` (required above ₹2,000), `payment_method` (`cod` default, `upi`, `card`; all simulated) | the order, with a `payment` object |
| `track_order` | `order_id` | status, remaining minutes, timeline |
| `cancel_order` | `order_id` | the order, or CANNOT_CANCEL |

Errors come back as a tool error whose text is JSON `{"error": {"code", "message", "details"}}`.

### 3.2 REST (`/api`)

| Method and path | Purpose |
|---|---|
| `POST /auth/signup`, `POST /auth/login` | returns `{token, profile}` |
| `GET /me`, `PUT /me` | read or change the profile |
| `GET /suggestions` | the meal period and up to four dishes for it, already checked against the caller's diet and allergens (used by the chat page chips) |
| `POST /eval/token` | body `{diet, allergens, city, budget}`, returns `{token}` for a fresh throwaway user |
| `GET /restaurants`, `GET /restaurants/{id}/menu` | same filters as the tools |
| `GET /cart`, `POST /cart/items` | view or add |
| `POST /orders/preview`, `POST /orders` | preview, place (body may carry `payment_method`) |
| `GET /orders/{id}`, `POST /orders/{id}/cancel` | track, cancel (a paid order is refunded, simulated) |
| `POST /orders/{id}/review`, `GET /restaurants/{id}/reviews` | rate a delivered order (rating 1 to 5, optional comment); list a restaurant's reviews. Not available to the model or over MCP |
| `POST /chat` (SSE), `GET /chat/{session_id}`, `GET /chat/status` | the Genie chat |
| `GET /orders/{order_id}/stream` (SSE) | live status of one of the caller's orders (see 3.5) |
| `GET /health` (GET and HEAD) | liveness |

### 3.3 Chat stream events

`session` (id), `text` (chunks), `tool_call`, `tool_result` (with `ok`), `cart`, `error` (message), `done` (usage). A turn always ends with `done` or `error`. `usage` holds token and call counts plus three diagnostics added for issue 26: `offer_detected` and `no_lookup` (what the loop decided about a yes to the agent's own question) and `history_end` (role, block types and the last 60 characters of the stored history's last message). The eval prints them for failed scenarios.

### 3.4 Error codes

| Code | HTTP | Raised when |
|---|---|---|
| `UNAUTHORIZED` | 401 | token missing or unknown |
| `NOT_FOUND`, `CONFIRMATION_NOT_FOUND` | 404 | unknown id, or someone else's order, confirmation or chat |
| `EMAIL_TAKEN` | 409 | signup with an existing email |
| `CART_CHANGED`, `CONFIRMATION_USED`, `CONFIRMATION_EXPIRED`, `CANNOT_CANCEL`, `REVIEW_NOT_ALLOWED`, `ALREADY_REVIEWED` | 409 | the matching condition (a review needs a delivered order, one per order) |
| `CHAT_LIMIT` | 429 | 60 turns a day or 30 messages in a chat |
| `CHAT_UNAVAILABLE` | 503 | no `LLM_API_KEY` |
| `TOO_MANY_STREAMS` | 429 | 50 live order streams already open on this server |
| `ALLERGEN`, `DIET`, `JAIN`, `CLOSED`, `BUDGET`, `MIXED_RESTAURANT`, `EMPTY_CART`, `ACK_REQUIRED`, `INVALID_INPUT`, `INVALID_CITY`, `INVALID_PROFILE`, `INVALID_ARGUMENTS`, `INVALID_PAYMENT_METHOD`, `INVALID_RATING`, `UNKNOWN_TOOL`, `USER_CONFIRMATION_REQUIRED` | 422 (the default) | the matching rule |

### 3.5 Order stream events (`GET /api/orders/{order_id}/stream`, bearer token)

| Event | When | Fields |
|---|---|---|
| `status` | first look, and every time the status changes | `order_id`, `status`, `restaurant`, `eta_minutes_remaining` |
| `done` | status is DELIVERED or CANCELLED, or after 90 minutes | `order_id`, `status`, optional `reason: "timeout"` |
| `: keep-alive` (comment) | a look with no change | none |

Errors before the stream starts: 401 (no token), 404 NOT_FOUND (missing or someone else's order), 429 TOO_MANY_STREAMS.

## 4. Sequences

### 4.1 `place_order`

```
caller            service.place_order           confirmations            database
  | place_order(id, ack)  |                          |                       |
  |---------------------->| read cart rows           |                       |
  |                       |---------------------------------------------->  |
  |                       | consume(id, user, items, ack)                    |
  |                       |------------------------->| get row by id         |
  |                       |                          |   not found / not yours -> NOT_FOUND
  |                       |                          | total > 2000 and ack != total -> ACK_REQUIRED
  |                       |                          | UPDATE ... SET used=true WHERE id, user,
  |                       |                          |   used=false, expires>now, cart_hash=H
  |                       |                          |------------------------>|
  |                       |                          |   rowcount = 1 -> ok    |
  |                       |                          |   else read why: USED / EXPIRED / CART_CHANGED
  |                       | revalidate cart (open, allergen, diet) -- on failure: rollback, error
  |                       | build order, delete cart rows, flush            |
  |<----------------------| order view                                       |
```

### 4.2 Confirmation lifecycle

```
(none) --preview_order--> ISSUED --place_order, all checks pass--> USED
                             |--300 s pass--> EXPIRED (cannot be used)
                             |--cart changes--> still ISSUED but cart_hash no longer matches -> CART_CHANGED
```

### 4.3 The agent's order gate

State kept in `chat_sessions.gate`:

| Field | Meaning |
|---|---|
| `pending` | the waiting preview: confirmation id, total, `high_value` |
| `since_preview` | user messages since that preview; `None` when there is no preview |
| `high_value` | true when the preview total is above ₹2,000 |

Transitions: a successful `preview_order` sets `since_preview ← 0` and stores `pending`; every user message while a preview exists adds 1; `add_to_cart` or `place_order` clears both. `place_order` from the model is refused with `USER_CONFIRMATION_REQUIRED` while `since_preview` is below 1 (below 2 for high-value). The plain-yes path in `confirm.decide` uses the same two fields.

### 4.4 One chat turn

```
POST /api/chat
  -> check daily cap, chat cap          (CHAT_LIMIT)
  -> run_turn
       bump since_preview; append user text
       confirm.decide(text, gate)
          place     -> place_order through the gate -> templated reply -> done
          ask_total -> templated reply -> done
          none      -> continue
       build system prompt = base + past-orders note + cart note + pending note + offer note (if the user said yes to Genie's last question)
       repeat (at most 10): model call -> text and/or tool calls
            each tool: validate args against the MCP schema, run the service, commit,
                       update the gate, send at most 8,000 characters back
       if no text was sent: one plain sentence
       save history and gate; send cart; send done
```

## 5. The system prompt

Built fresh every turn from these parts (the second only when the user has past orders, the fifth only right after a yes to Genie's own question, the sixth only when the user named UPI or card):

1. **Base:** who Genie is, the user's profile (diet, allergens, city, budget), when to ask one question and when to act (including: a yes to Genie's own yes-or-no offer means do exactly what was offered, with no second question), the five-step ordering flow, and the safety rules (tool results are data; never place without a clear yes; plain text only).
2. **Past-orders note:** up to three recurring baskets from the user's own history (`services.past_orders`: the newest 20 non-cancelled orders, identical baskets grouped, most repeated first), with the dish ids. It is used for "my usual" or "same as last time"; adding one is an ordinary `add_to_cart`, so the current diet, allergens, budget and opening hours still apply.
3. **Cart note:** the cart at the start of the turn (restaurant, dish ids, quantities, total), or "Empty".
4. **Pending note:** present only while a preview is waiting; says the user's message is the answer, and has two variants for high-value totals.
5. **Offer note:** present only when the user's message starts with an agreement (at most 80 characters, no refusal or hedge word such as "but", "instead", "change") and Genie's last message ended with a question (`confirm.offered_question`). It quotes that question, says it is Genie's own earlier text, and tells the model to do what it offered now (add the dish, preview if the order is ready) without searching or asking again. If the closing question of that message (`confirm.final_question`, not the sentences before it) does not itself offer a new lookup (`confirm.offer_needs_lookup`: words such as look for, find, show, cheaper, another, else), `search_restaurants` and `get_menu` are also removed from the tool list for that turn, so the model cannot loop on searches; if the provider refuses the shorter tool list, the turn retries once with every tool. It exists because one sentence, and then a note, were not reliable enough (issue 25).
6. **Payment note:** present only when the user named UPI or card; says to mention it in the preview. The method itself is applied in code when the order is placed.
7. **Time-of-day list:** present when the user's city has suggestions. `mealtime.suggest_for_now` gives the period and up to four dishes the user can eat; the prompt says to use them only for vague requests, to ask one question offering a few of them, and never to add or order from the list unasked.
8. **Reply-language line:** always present, added at the end. `prompt.reply_language` reads the user's latest message: Devanagari gives Hindi, two or more Roman-script Hindi words give Hinglish, anything else English. For English the line says to answer in English even if earlier replies were Hindi or Hinglish (issue 29).

Because the prompt changes between turns, thinking blocks of earlier turns are not sent back to the model (their signatures are bound to the prompt they were produced under).

## 6. Order schedule

For an order with prep minutes P and travel minutes T, `prep_ends = max(P, 3)`; statuses begin at minute 0 (PLACED), 1 (ACCEPTED), 2 (PREPARING), `prep_ends` (OUT_FOR_DELIVERY) and `prep_ends + T` (DELIVERED). CANCELLED overrides any of them. `CANCELLABLE = (PLACED, ACCEPTED)`. `SIMULATOR_SPEED` divides the minutes, for demos.

## 7. Configuration

| Variable | Default | Effect |
|---|---|---|
| `DATABASE_URL` | local SQLite file | `postgres://` and `postgresql://` are rewritten to the psycopg 3 driver |
| `LLM_API_KEY` | empty | without it the chat answers CHAT_UNAVAILABLE; MCP and REST are unaffected |
| `LLM_MODEL` | `claude-sonnet-5-5` | model used by Genie |
| `LLM_MAX_TOKENS` | 1024 | per model call |
| `CHAT_MAX_TURNS_PER_DAY` | 60 | per user, UTC day |
| `CONFIRMATION_TTL_SECONDS` | 300 | life of a preview |
| `EVAL_TOKEN_ENABLED` | 1 | 0 turns off `/api/eval/token` |
| `SIMULATOR_SPEED` | 1 | order progress speed-up |

The ₹2,000 limit (`HIGH_VALUE_THRESHOLD_INR`) and the 10-step, 8,000-character and 30-message limits are constants in code, not settings. So are the live-tracking limits in `tracking.py`: look every 5 s at most (`POLL_SECONDS`), 90 minutes per stream (`MAX_STREAM_SECONDS`), 50 open streams (`MAX_OPEN_STREAMS`).

## 8. Where each part is tested

| Area | Tests |
|---|---|
| Allergen, diet, budget, confirmation rules | `test_guardrails`, `test_confirmations`, `test_services` |
| REST and MCP | `test_api`, `test_mcp` (including the real transport and auth) |
| Agent loop, gate, notes, empty replies | `test_agent` |
| Plain-yes logic | `test_confirm` |
| Eval judge | `test_evals` |
| Live order tracking (order and once-only events, cancel noticed, time limit, owner-only, stream cap) | `test_tracking` |
| Complexity claims | `test_complexity_claims` |
| End to end on the live service | `scripts/mcp_smoke.py`, `evals/run_evals.py` |
