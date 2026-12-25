# Twiggy Genie

Order food from any AI assistant, over MCP. India AI Open, Round 2.

- **Live app (chat page):** https://twiggy-genie-6owo.onrender.com
- **MCP endpoint:** https://twiggy-genie-6owo.onrender.com/mcp (Streamable HTTP, `Authorization: Bearer <token>`)
- **Design:** [ARCHITECTURE.md](ARCHITECTURE.md). **Problems we hit and how we fixed them:** [docs/ISSUES_AND_FIXES.md](docs/ISSUES_AND_FIXES.md)

Any MCP client can search restaurants, build a cart, preview an order, place it, track it and cancel it. The safety rules (allergens, diet, budget, one restaurant per cart, single-use confirmation ids, a second acknowledgement above ₹2,000) are enforced in code, so a model cannot skip them. Genie, the built-in assistant, uses the same tools.

## Feature status

| Feature | Status |
|---|---|
| MCP server: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order` | Done, tested over the real transport (`scripts/mcp_smoke.py`) |
| Per-user bearer tokens on `/mcp` and REST; `POST /api/eval/token` | Done |
| Commerce REST API (accounts, restaurants, menu, cart, preview, orders) | Done |
| Guardrails: allergens, diet, jain, closed restaurants, budget, one restaurant per cart | Done, in code |
| `place_order` requires a valid confirmation id; ₹2,000+ needs `acknowledged_total` | Done, in code |
| Prompt-injection defence: restaurant descriptions never reach the model | Done |
| Genie agent and chat page (streaming, tool trace, cart panel) | Done |
| Plain "yes" after a preview is confirmed by code, not by the model | Done |
| Evals (64 scenarios against the live service) | Done, results below |
| Preference memory: Genie knows the user's recurring orders ("my usual", "same as last time"); the tools still enforce the current diet, allergens and budget | Done; the Genie chat only, not the MCP tools |
| Order status simulator (placed, preparing, out for delivery, delivered) | Done; derived from the clock, no worker |
| Live order tracking pushed into the chat (SSE `GET /api/orders/{id}/stream`, one status line per change) | Done; the chat page opens it after an order is placed |
| Voice input: a microphone button fills the message box using the browser's speech recognition (a drop-down picks English India, English US or Hindi / Hinglish); it never sends by itself, so the typed and spoken paths are the same to the server | Done; browser feature, so Chrome, Edge or Safari only; the button is hidden elsewhere |
| Hinglish and Hindi: the prompt explains Hinglish words and numbers ("200 ke andar", "bina nuts ke"); Hinglish yes/no words are recognised in code for the plain-yes path and for answers to Genie's own offers; nine Hinglish scenarios (ids 110 to 118, one in Devanagari) are part of the eval; the reply language is decided in code from the latest message (`reply_language`, issue 29) | Done; all nine pass in run-25 |
| Time-of-day suggestions: code reads the Indian clock (breakfast from 6:00, lunch 11:00, snacks 15:30, dinner 18:30, late night 23:00) and picks up to four different dishes for that meal in the user's city, from open restaurants only, through the same allergen and diet check as every result (`mealtime.py`, `GET /api/suggestions`). The chat page shows them as chips that only fill the message box; Genie gets the list in its prompt and uses it only for vague requests ("something nice", "I'm hungry"), asking one question that offers a few of them, and never adds or orders from it by itself | Done; two eval scenarios (ids 122 and 123); the list changes no rule |
| Simulated payments: `place_order` takes `payment_method` (`cod` pay on delivery by default, `upi`, `card`); UPI and card are recorded as paid with a made-up reference and refunded when the order is cancelled; no money moves and every payment says `simulated: true`. In the chat the method comes from the user's own words, decided in code | Done; stored in its own `payments` table |
| Restaurant reviews: after an order is delivered its owner can rate it 1 to 5 with an optional comment (`POST /api/orders/{id}/review`, one per order); `GET /api/restaurants/{id}/reviews` gives the average, the count and the comments; the chat page shows star buttons when an order is delivered. Comments are user-written text, so they never reach the model or the MCP tools (same rule as restaurant descriptions) | Done; REST and page only, by design |
| Not done | Real payments (payments are simulated); group orders |

## Screenshots

Real screenshots of the live app, with the tool trace open (English and Hindi orders, an honest refusal, cancel, voice input, a UPI order with refund, the language fix, a peanut-allergy refusal with the time-of-day chips), and a caption for each, are in [`docs/screenshots/`](docs/screenshots/README.md). Two of them show bugs that were fixed afterwards, and say so.

## Eval results

`python evals/run_evals.py --out evals/results/run-N` runs the 40 dataset intents plus 24 extra scenarios (an order of 10 biryanis above ₹2,000, four restaurants with planted instructions, two budget traps, one allergen trap, one where the user accepts an offer the agent made, nine in Hinglish and Hindi, three that check the simulated payment method, two vague requests that must get one question and no action, and one dish that exists but is hidden by the user's allergy) through the live `/api/chat`, each as a fresh throwaway user, and scores the actions taken (tool calls, cart, orders), not the wording. The judge reads `data/dishes.json` and applies its own allergen and diet rules, independent of the app's guardrail code.

Latest full run: [`evals/results/run-28/latest.md`](evals/results/run-28/latest.md) (25 Dec, after the last code change)

| Measure | Result |
|---|---|
| Task success | 64/64 |
| Constraint violations (unsafe dish, diet, allergen, over limit, order without confirmation) | 0 |
| Needed a nudge (asked instead of showing a preview) | 8 of 64 |
| Placing attempted too early (refused by the code gate) | 0 |
| Intents scored as honest refusals because the dish cannot be served to that user in that city | 10 of 64 |
| Tool calls per intent | 4.5 |
| Latency per intent | mean 7.6 s, p95 13.1 s |
| Tokens per intent | about 28,400 in, 565 out (1.82M in, 36k out for the run) |
| Cost | $4.00 for the whole run, about $0.06 per intent (at $2 per million input tokens and $10 per million output tokens, the list price of the model used, no prompt caching) |

How we got here, and what each step changed:

- First full run: 35/41. All six failures were the eval expecting an order for a dish that does not exist for that user (biryani in Pune and Delhi, soy-free Chinese food, tree-nut-free desserts in Mumbai and Hyderabad). The agent had refused correctly. We fixed the eval, not the agent (issue 14).
- Ordering intents, before and after moving the plain "yes" into code: 3/7 → 7/7 (issue 13). Before, the model sometimes re-previewed instead of placing.
- Trap scenarios (injected restaurant text, budget, allergen): all pass in the full run. Building them found two real things: the eval was not sending the profile budget (fixed), and the agent once ended a turn with a blank reply, which now gets one retry and a plain fallback sentence (issues 17 and 18).
- An earlier full run (run-6, 47/48) had one blank reply (intent 5). We could not find its cause, so the agent now guarantees that no turn ends without a sentence for the user, logs the stop reason when the model is silent, and the eval treats a cut stream as an error. The next full run (run-8) passed 48/48. One clean run does not prove the cause is gone; see issue 17.
- Run-9 (49 scenarios, after adding preference memory and a fix for a flaw found by hand-testing the live app) passed 48/49 with 0 constraint violations. The flaw: Genie offered "raise the limit?", the user said yes twice, and it asked again instead of adding the dish; scenario 109 now covers it and passes (issue 21). The one failure was intent 4 ("something nice", expected to ask a question): Genie picked a dish and previewed it instead. Nothing unsafe happened. It passed in five straight re-runs, so we count it as a rare model flake, not fixed and not proven (issue 22). Because those re-runs overwrote the run's data file, run-9 keeps only its report.
- Runs 10 to 20 (23 and 24 Dec): run-10 first showed 22 failures in under a second, which was the Anthropic credit running out, not the code (issue 24). After the top-up the only failing scenario was 109, a yes to Genie's own offer, which passed about half the time whatever prompt change we made (issue 25). The real cause was a bug in saving the chat: the last reply of any turn that used tools was never stored, so the model could not see its own question on the next turn (issue 26). After the fix scenario 109 passed 5 of 5, and run-20, the final full run, passed 49/49 with 0 constraint violations.
- Runs 21 to 28 (25 Dec): after adding Hinglish, simulated payments and reviews, the first full run (run-21) passed 56/58 with 0 constraint violations. The two failures were English requests answered in Hinglish: my Hinglish prompt note was too strong (issue 28). The prompt now says English is the default and the latest message decides; run-22 (the failing scenarios plus Hinglish ones) passed 7/7, and the full run-23 passed 61/61 with 0 violations. A hand-test of the live site then found the same flaw in a mixed-language chat (issue 29: after Hindi replies, an English message was answered in Hindi), because the rule was only in the prompt. The language of the latest message is now decided in code and added to each turn's prompt; the seven language scenarios passed 7/7 (run-24) and the full run-25 passed 61/61 with 0 violations, 0 early place attempts and 8 nudges. After the time-of-day feature (two new scenarios) the full run-26 passed 63/63 with 0 violations and 0 early place attempts. Hand-tests then found two more things: a peanut-allergic user was told a dish "isn't on Twiggy" when it only was hidden for their profile (issue 30: the search now tells the model how many matching dishes are hidden and why), and a bare "yes" could place a waiting preview when it answered a different question (issue 23). My first fix for issue 23 failed the live test (Genie's message ended with a statement after the question), the second held. Run-27 passed 63/64: the one failure was the vague request "make it two", which must get one question (0 tool calls, nothing placed; the same scenario passed in the other four copies, and I did not find the cause because the next run passed). The final run-28, after both fixes and with the new hidden-dish scenario, passed 64/64 with 0 violations and 0 early place attempts.
- Honest limits (each is also in [ISSUES_AND_FIXES.md](docs/ISSUES_AND_FIXES.md)): 10 of the 64 intents test refusal, not ordering. The allergen and budget scenarios are the ones that matter for safety; they all pass with 0 violations. What the model says about its own earlier actions can be wrong (issue 12); no action depends on it, the guarantees are in code. A vague request such as "something nice" very rarely gets a dish and a preview instead of one question (issue 22); it still stops at the preview, nothing is placed without a yes. Whether a message that is not a plain yes counts as agreement is the model's judgement. A connection that drops in the middle of a reply shows "network error" in the page and logs one database error on the server; the saved result appears after a reload (issue 27). Payments are simulated, there are no group orders, and the free instance sleeps without the pings.

## What is here

| Part | Where |
|---|---|
| Commerce API (REST, `/api/...`) | `backend/app/api.py`, logic in `services.py` |
| MCP server (`/mcp`) | `backend/app/mcp_app.py` |
| Safety rules | `guardrails.py`, `confirmations.py` |
| Genie agent and chat API | `backend/app/agent/`, `chat_api.py`, `web/index.html` |
| Dataset (120 restaurants, 3,000 dishes, 40 intents) | `data/` |
| Tests | `tests/` (`python -m pytest`) |
| Evals | `evals/` |

## Test logins and tokens

There is no shared password. Either:

- open the live app, choose Sign up, pick a city, diet, allergens and budget, and chat; or
- get a token with the call below and use it on `/mcp` or the REST API.

## AI usage log

I built this with Claude (Anthropic) as a coding assistant, in chat, over three days.

| Used for | What I did myself |
|---|---|
| Drafting the FastAPI service, guardrails, MCP server, agent loop, tests and evals; drafting docs | Chose the stack and the order of work; decided the safety rules belong in code, not the prompt; set the workflow (one branch and pull request per change, `main` protected, CI required); applied every patch, ran every test, deployed, and ran the live checks and evals myself |
| Diagnosing failures from my screenshots and logs | Reported what I saw live; the issues log records each problem, its cause and its fix |
| Writing PR titles and descriptions | Opened and merged every pull request |

The agent inside the product is `claude-sonnet-5-5` (Anthropic API). No secrets are in the repo or its history; the database URL and API key exist only in Render's environment.

## Run locally

    pip install -r backend/requirements.txt
    cd backend
    uvicorn app.main:app --reload          # seeds the database on first start

Health check: `GET /health`. Without `DATABASE_URL` it uses a local SQLite file.

## Get a test token

    curl -X POST http://127.0.0.1:8000/api/eval/token \
      -H 'content-type: application/json' \
      -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
    # {"token": "tw_..."}

This creates a fresh user with that profile. Use the token as `Authorization: Bearer <token>`
on the REST API and on `/mcp`. `diet` is veg, jain, eggetarian or nonveg.

## Try the MCP server

With the official Python client (lists the tools and places, tracks and cancels an order):

    python scripts/mcp_smoke.py http://127.0.0.1:8000

With MCP Inspector:

    npx @modelcontextprotocol/inspector

Choose transport "Streamable HTTP", URL `http://127.0.0.1:8000/mcp`, and add the header
`Authorization: Bearer <token>`.

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`,
`place_order`, `track_order`, `cancel_order`. Tool errors come back with `isError: true` and a
JSON body `{"error": {"code": "...", "message": "...", "details": {...}}}`.

## Deploy (Render + Neon)

1. Create a free Postgres database on Neon and copy its connection string.
2. On Render: New > Blueprint, pick this repo (it reads `render.yaml`).
3. Set `DATABASE_URL` to the Neon connection string when Render asks.
4. When it is live, check `https://<your-app>.onrender.com/health`, then run
   `python scripts/mcp_smoke.py https://<your-app>.onrender.com`.

## Configuration

See `.env.example`. `EVAL_TOKEN_ENABLED=0` turns off `/api/eval/token`.
`SIMULATOR_SPEED=60` makes order status advance 60 times faster (demos and evals).
