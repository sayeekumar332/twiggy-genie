# Architecture

Twiggy Genie lets any AI assistant order food through one MCP endpoint (`/mcp`). It also ships its own assistant, Genie, with a small chat page (`/`) that calls the same service code.

## Diagram

```
 Any MCP client                    Browser chat page (web/index.html)
 (Claude, Inspector, tests)                    |
        |  Bearer tw_...                       |  POST /api/chat (SSE)
        v                                      v
 +---------------+                 +----------------------+
 |  /mcp         |                 |  Genie agent loop    |-----> Anthropic Messages API
 |  FastMCP      |                 |  loop.py, confirm.py |       (tool use, streaming)
 |  8 tools      |                 |  order gate in code  |
 +-------+-------+                 +----------+-----------+
         |                                    |  same tool schemas, same functions
         v                                    v
 +-------------------------------------------------------+
 |  services.py  (search, cart, preview, place, track,   |
 |                cancel)                                |
 |    guardrails.py       allergens, diet, budget,       |
 |                        closed, one restaurant         |
 |    confirmations.py    single-use cnf_ ids            |
 |    orders.py           lazy order status simulator    |
 +---------------------------+---------------------------+
                             v
                SQLAlchemy 2.0  ->  Postgres (Neon) / SQLite (tests, local)
```

REST (`/api/...`) is a third door onto the same `services.py`. Nothing in the three doors has its own copy of a rule.

## Data model

| Table | Purpose |
|---|---|
| `users` | profile: diet, allergens (+ bitmask), city, budget |
| `auth_tokens` | `tw_` bearer tokens; only the SHA-256 is stored |
| `restaurants`, `dishes` | the 120 / 3,000 dataset rows; dishes carry `veg_type`, `jain_friendly`, allergen list and bitmask, price, prep time |
| `cart_items` | one cart per user, key (user, dish); `restaurant_id` denormalised so "one restaurant per cart" is one lookup |
| `confirmations` | `cnf_` id, user, restaurant, cart hash, total, `used`, `expires_at` |
| `orders` | items, total, prep and travel minutes, `confirmation_id` **unique** (one confirmation, at most one order), `cancelled_at` |
| `payments` | one simulated payment per order: method (cod, upi, card), status, made-up reference; no money moves; a cancel marks it REFUNDED or NOT_CHARGED |
| `reviews` | one per delivered order: rating 1 to 5 and a short comment; only the REST API and the page see the text, never the model or the MCP tools |
| `chat_sessions` | Anthropic-format history and the gate state, per conversation |
| `chat_usage` | chat turns per user per day (cost cap) |

Order status is not stored. It is derived from `placed_at`, the prep and travel minutes and the clock, so there is no background worker to keep alive on a free instance.

Live tracking (G3) keeps that rule. `GET /api/orders/{id}/stream` is a loop per tracked order: it asks the same status function, sends an event only when the status changed, then sleeps until the next scheduled change (at most 5 seconds). The chat page opens it after `place_order` and shows each change as a line in the conversation. If the stream drops, nothing is lost, because the status is still computed on read.

## Where each rule lives

| Rule | Where | Why there |
|---|---|---|
| Allergen, diet, jain, closed restaurant | `guardrails.py`, called by search, add, preview | Allergens are bitmasks (O(1)); search filters unsafe dishes out and `add_to_cart` refuses them anyway |
| Budget | add to cart and preview | refused with a clear error, never trimmed silently |
| One restaurant per cart | `add_to_cart` | the model is told what the cart holds, but the service is the authority |
| `place_order` needs a valid confirmation id | `confirmations.py`: one atomic `UPDATE ... WHERE` | the id is 128 random bits, bound to user and cart hash, expires in 300 s, single use. Another user's id is reported as NOT_FOUND |
| Orders above ₹2,000 | the same consume step requires `acknowledged_total` equal to the total | a second, exact acknowledgement |
| Prompt injection | restaurant descriptions never leave the backend; review text never reaches the model or the MCP tools | the model cannot be told what it never sees |
| Payment method | `confirm.payment_from_text` and `loop._with_payment` | the method is read from the user's own words and forced on `place_order`; the model's value is ignored. Always simulated |
| Time-of-day suggestions | `mealtime.suggest_for_now` | the meal period and the dishes are chosen in code, through the same allergen and diet check as every result; the prompt only receives the list and may not order from it unasked |
| Reply language | `prompt.reply_language` | decided in code from the user's latest message and added to that turn's prompt, so the model does not copy its own earlier replies (issue 29) |
| Order gate in the agent | `loop.py` | `place_order` is refused unless the user has written a message since the last `preview_order` (two for high-value). Add and place reset it. At most 10 model calls per turn |

**Why the confirmation id is in code.** If safety lived in the prompt, one persuasive restaurant description or one confused turn could place an order. In code, the worst a model can do is fail to place one.

## How the agent decides to ask or act

- A yes to one of Genie's own yes-or-no offers ("raise the limit?") means do it now; it must not search or ask again (issues 21 and 25). One sentence in the base prompt was not enough (scenario 109 passed about half the time), so the code adds a note for that turn: when the user's message starts with an agreement and Genie's last message ended with a question, the loop puts that question into the system prompt (`confirm.offered_question`, `prompt._offer_note`). The note alone still did not stop the loop (the model searched again and asked again), so after a yes the search and menu tools are removed for that one turn unless the closing question itself offers a new lookup ("look for something cheaper?"); the dish ids are already in the conversation. A first version listed the action words that allow the restriction and missed phrasings such as "Do you want to go with one of these?", so the rule is now the other way round: restrict by default, allow a lookup only when the question asks for one.
- The prompt also lists the user's recurring baskets (`services.past_orders`, up to three) so "my usual" can be understood. It is data from the user's own history; adding one is an ordinary `add_to_cart`, so the current diet, allergens, budget and opening hours still apply.
- The system prompt carries the user's profile, the rules for when to ask (vague request: "something nice", no quantity, ambiguous dish) and when to act (clear request: search, pick the best match inside the profile, preview).
- Every turn the prompt is rebuilt with two short notes: what the cart holds (leftover carts from earlier chats are common) and, if a preview is pending, its total and what the next message means.
- **A plain "yes" never reaches the model** (`confirm.py`). If a preview is pending and the whole message is an agreement, the loop calls `place_order` itself through the same gate and service checks, then stores a synthetic tool call and a templated reply in the history. Above ₹2,000 the first plain yes gets a coded "please confirm the exact amount" reply, and the order is placed only when a later message contains the exact total, an agreement and no hedging.
- Anything else ("yes but make it two", "no", a new request) goes to the model.
- Limit to state honestly: for messages that are not plain yeses, whether the user agreed is the model's judgement. Code guarantees only that the user spoke after the preview.

## Trade-offs

| Decision | Chosen | Instead of | Cost |
|---|---|---|---|
| Plain yes handled in code | deterministic, no extra model call | model decides every time | tiny regex surface to maintain; hedged yeses fall back to the model. Evidence: 3/7 → 7/7 on ordering intents |
| Status derived from the clock | no worker, survives free-tier sleep | scheduler or queue | status is a function, not an event log |
| Live tracking as a loop per stream | no worker, no pub/sub; a dropped stream loses nothing | one shared ticker or a queue | each open stream holds a connection and polls the database about every 5 s, so it is capped at 50 per process |
| Agent over plain `httpx` + SSE | few dependencies, full control of thinking blocks | an SDK | we own the stream parser (it had one bug, issue 4) |
| Earlier turns' thinking blocks dropped when calling the API | per-turn prompt notes keep working | keep every block | the model re-derives its reasoning each turn (issue 10) |
| Plain text in the chat UI (`textContent`) | model output cannot inject HTML | markdown renderer | no bold or lists |
| SQLite in tests, Postgres in deploy | fast tests, real database live | Postgres everywhere | SQLite hides foreign-key errors, so tests enable `PRAGMA foreign_keys=ON` (issue 1) |
| Render free + UptimeRobot | zero cost | paid instance | a cold start of about 30 s if the pings stop |

## Testing and evals

- `tests/`: unit and API tests for guardrails, confirmations, the service layer, the MCP tools, the agent loop and notes, the confirmation logic and the eval judge. CI runs them on every PR; `main` requires the `test` check.
- `evals/run_evals.py` runs the 40 dataset intents (plus extras) through the live `/api/chat` as throwaway users and scores the actions (tool calls, cart, orders), not the wording. Its judge reads `data/dishes.json` and applies its own allergen and diet rules, independent of the app's guardrail code. Intents whose dish does not exist for that user in that city are scored as honest refusals.
- `scripts/mcp_smoke.py` exercises all eight tools over the real `/mcp` transport.
