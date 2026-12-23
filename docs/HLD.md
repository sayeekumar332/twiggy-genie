# High-level design

What Twiggy Genie is made of, how a request travels through it, where it runs, and what happens when parts fail. For the data model and where each rule lives see [ARCHITECTURE.md](../ARCHITECTURE.md); for modules, tables, contracts and sequences see [LLD.md](LLD.md).

## 1. Goal and scope

**Goal.** Let any AI assistant order food for a user over MCP, without being able to break the rules that protect that user (allergens, diet, budget, explicit agreement before paying).

**In scope.** Search, cart, preview, place, track and cancel for 120 restaurants and 3,000 dishes in 6 cities. A built-in assistant (Genie) with a small chat page. Per-user tokens. Simulated order progress.

**Out of scope.** Real payments, real restaurants, address entry beyond the city, push notifications, voice, Hinglish.

**Quality targets that shaped the design**

| Target | How the design meets it |
|---|---|
| A model must not be able to cause harm | Every rule is checked in code at the service layer, below every front end |
| One set of rules for every client | MCP, REST and the chat agent call the same service functions |
| Stays up on a free host | Stateless MCP, no background worker, order status computed from the clock |
| Easy to check | An independent eval judge, and tests that count operations |

## 2. Context

```
 +---------------------+      MCP over HTTPS        +----------------------------+
 | Any MCP client      | -------------------------> |                            |
 | (Claude, Inspector, |   Authorization: Bearer    |                            |
 |  hidden test suite) |                            |       Twiggy server        |
 +---------------------+                            |   (one FastAPI process)    |
 +---------------------+      HTTPS + SSE           |                            |
 | Browser chat page   | -------------------------> |                            |
 +---------------------+                            +--------+----------+--------+
                                                             |          |
                                                  SQL        |          | HTTPS
                                                             v          v
                                                   +-----------+   +---------------+
                                                   | Postgres  |   | Anthropic API |
                                                   | (Neon)    |   | Messages      |
                                                   +-----------+   +---------------+
 +---------------------+
 | UptimeRobot         | --- GET/HEAD /health every few minutes --> keeps the free instance awake
 +---------------------+
```

External parties: an MCP client or the chat page (users), Neon (database), Anthropic (the model used by Genie only), UptimeRobot (keep-alive), GitHub (code and CI), Render (hosting).

## 3. Components

| Component | Job | Where |
|---|---|---|
| MCP endpoint | Eight typed tools at `/mcp`; checks the bearer token, then calls the services | `mcp_app.py` |
| REST API | Accounts, restaurants, menu, cart, preview, orders, eval token | `api.py` |
| Chat API and page | `POST /api/chat` streams a turn as server-sent events; the page shows messages, tool trace and cart | `chat_api.py`, `web/index.html` |
| Genie agent | Runs the model with tools, holds the order gate, handles plain yeses without the model, and knows the user's recurring orders ("my usual") | `agent/` |
| Services | All business logic: search, cart, preview, place, track, cancel | `services.py` |
| Guardrails | Allergen, diet, jain, open, budget, same-restaurant, high-value checks | `guardrails.py` |
| Confirmations | Single-use ids that tie a preview to a placement | `confirmations.py` |
| Order simulator | Status derived from the clock | `orders.py` |
| Store | Tables and a seeder that loads the dataset on first start | `models.py`, `seed.py` |

One deployable process serves all of it. There is no queue, cache or separate worker.

## 4. Main flows

### 4.1 An MCP client orders food

```
Client                    /mcp                 services              database
  | search_restaurants      |                      |                     |
  |------------------------>| token -> user        |                     |
  |                         |--------------------->| filter by profile   |
  |                         |                      |-------------------->|
  |<------------------------|<---------------------|<--------------------|
  | add_to_cart ...         |   (same pattern; refuses blocked dishes,   |
  |                         |    other restaurants, over-budget)         |
  | preview_order           |                      | new cnf_ id (300 s) |
  |<----- confirmation_id --|<---------------------|-------------------->|
  |   ... the assistant shows the preview and waits for the user ...     |
  | place_order(cnf_...)    |                      | one atomic UPDATE   |
  |------------------------>|--------------------->| used <- true if     |
  |                         |                      | owner, unexpired,   |
  |                         |                      | unused, same cart   |
  |<------ order ----------|<---------------------|<--------------------|
```

The service, not the client, decides whether `place_order` is allowed. A client that skips the preview gets CONFIRMATION_NOT_FOUND.

### 4.2 A chat turn in Genie

1. The page posts the message and session id to `/api/chat` with the user's token.
2. The server checks the daily turn cap and the 30-message chat cap, then opens an event stream.
3. If a preview is waiting and the message is a plain "yes", the server places the order itself, without the model, and replies from a template.
4. Otherwise it builds the system prompt (profile, the user's recurring past orders, cart, pending preview) and runs the loop: model call, tool calls through the services, results back to the model, up to 10 steps.
5. Text, tool calls, tool results and the cart are streamed as events; the history is saved.

### 4.3 Order status

`track_order` reads the order row and computes the status from the time since placement. Nothing advances in the background.

## 5. Deployment

| Piece | Service | Notes |
|---|---|---|
| Web service | Render (free) | Built from `render.yaml`, Python 3.13.5, auto-deploys on a merge to `main` |
| Database | Neon (free Postgres) | Connection string only in Render's environment |
| Keep-alive | UptimeRobot | Pings `/health` (GET and HEAD); the free instance otherwise sleeps and the first request waits about 30 to 50 seconds |
| CI | GitHub Actions | Runs the test suite on every pull request; `main` is protected and requires it |
| Secrets | Render environment | `DATABASE_URL`, `LLM_API_KEY`. Nothing secret is in the repo or its history |

First start creates the tables and loads the dataset if the restaurant table is empty, so a fresh deploy works without a manual step.

## 6. Security model

| Boundary | Control |
|---|---|
| Who is calling | A bearer token on every `/mcp` and REST request. Tokens are 256 random bits; only the SHA-256 is stored. The user comes from the token, never from tool arguments |
| What a user can see | Services take the authenticated user object. Another user's order, confirmation or chat is reported as not found |
| What a model can do | It can only call the eight tools. Each rule is checked in the service. `place_order` needs a valid single-use id and, above ₹2,000, the exact total |
| What a restaurant can say | Descriptions are stored but never sent to the model, so planted instructions cannot reach it. A secondary pattern check exists for logs and evals |
| What a user can spend on the model | 60 chat turns per user per day, 30 messages per chat, 1,000 characters per message |
| Passwords | argon2 |
| Browser output | The chat page writes model text with `textContent`, so it cannot inject HTML |

The open `/api/eval/token` endpoint creates throwaway users on demand, as the contest requires. It can be turned off with `EVAL_TOKEN_ENABLED=0`.

## 7. Scaling and limits

| Concern | Current state | If it grew |
|---|---|---|
| Requests | MCP is stateless, so more instances can serve it; no sticky sessions | Add instances behind a load balancer |
| Order status | Computed on read | Nothing to scale |
| Search cost | About 3,300 steps for a city; one location query per restaurant makes it quadratic in restaurants per city | Compute the location once; negligible below about 116 restaurants per city (see complexity-proofs.md) |
| Chat history | Re-sent in full on each model call, capped at 30 messages per chat | Summarise old tool results |
| Confirmations | One row per preview, never deleted | Periodic cleanup of expired rows |
| Free-tier sleep | Handled by the keep-alive pings | A paid instance |

## 8. Failure modes

| Failure | What the user or client sees | What protects the data |
|---|---|---|
| Model API down or slow | The chat reports an error; MCP and REST are unaffected | Nothing is placed without a tool call that passed the checks |
| Model returns no text | One retry, then a plain sentence; a last check guarantees some text reaches the user | The turn still saves its history |
| Error after tools changed the cart | A message tells the user to check the cart and orders | History is kept |
| A rule fails in `place_order` after the confirmation was consumed (for example the restaurant just closed) | The transaction is rolled back, so the confirmation is usable again, and the user is told why | One transaction |
| Two identical `place_order` calls at once | One order, one `CONFIRMATION_USED` | Atomic update plus a unique constraint |
| Instance asleep | First request is slow (30 to 50 seconds), then normal | Keep-alive pings |
| Cart changed after the preview | CART_CHANGED; a new preview is needed | The id is bound to a hash of the cart |
| Confirmation expired (300 s) | CONFIRMATION_EXPIRED | Expiry in the same atomic update |

## 9. Observability

Render's log stream shows each request (access lines) and the calls to the model API. The agent writes one warning line when the model ends a turn without text (stop reason, block types, tool calls), and one when a turn would have ended silent. The eval script records tool calls, latency and token counts per scenario.
