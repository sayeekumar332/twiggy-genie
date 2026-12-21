# Twiggy Genie

Order food from any AI assistant over MCP. India AI Open, Round 2.

Status: work in progress. Eval results, feature status and the AI usage log will
be added as the build progresses.

## What is here

| Part | Where |
|---|---|
| Commerce API (REST, `/api/...`) | `backend/app/api.py`, logic in `services.py` |
| MCP server (Streamable HTTP, `/mcp`) | `backend/app/mcp_app.py` |
| Safety rules (allergens, diet, budget, confirmation ids) | `guardrails.py`, `confirmations.py` |
| Dataset (120 restaurants, 3,000 dishes, 40 intents) | `data/` |
| Tests | `tests/` (`python -m pytest`) |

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
