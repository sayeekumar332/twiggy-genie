"""End-to-end check of a running Twiggy server with the official MCP client.

    python scripts/mcp_smoke.py https://your-app.onrender.com

Creates a throwaway user through POST /api/eval/token, connects to /mcp, lists the
tools, then searches, adds to the cart, previews, places, tracks and cancels an order.
"""
import asyncio
import json
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


def show(label, result):
    data = result.structuredContent
    flag = "ERROR " if result.isError else ""
    print(f"{label}: {flag}{json.dumps(data) if data else result.content[0].text}"[:300])


async def main(base: str) -> None:
    base = base.rstrip("/")
    token = httpx.post(
        f"{base}/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        timeout=30,
    ).json()["token"]

    async with streamablehttp_client(f"{base}/mcp", headers={"Authorization": f"Bearer {token}"}) as (r, w, _):
        async with ClientSession(r, w) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            print("tools:", [t.name for t in tools])

            found = await session.call_tool("search_restaurants", {"min_spice": 2, "max_dish_price": 300, "limit": 2})
            show("search", found)
            dish = found.structuredContent["restaurants"][0]["sample_dishes"][0]["id"]

            show("add_to_cart", await session.call_tool("add_to_cart", {"dish_id": dish, "quantity": 1}))
            preview = await session.call_tool("preview_order", {})
            show("preview_order", preview)
            show("place_without_id", await session.call_tool("place_order", {"confirmation_id": "cnf_invented"}))
            placed = await session.call_tool("place_order", {"confirmation_id": preview.structuredContent["confirmation_id"]})
            show("place_order", placed)
            order_id = placed.structuredContent["order_id"]
            show("track_order", await session.call_tool("track_order", {"order_id": order_id}))
            show("cancel_order", await session.call_tool("cancel_order", {"order_id": order_id}))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"))
