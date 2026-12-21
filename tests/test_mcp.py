import json

import pytest

TOOLS = {
    "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "preview_order", "place_order", "track_order", "cancel_order",
}
ACCEPT = "application/json, text/event-stream"


def token(c, **profile):
    body = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500}
    body.update(profile)
    return c.post("/api/eval/token", json=body).json()["token"]


def rpc(c, tok, method, params=None, id=1):
    headers = {"Authorization": f"Bearer {tok}", "Accept": ACCEPT, "Content-Type": "application/json"}
    r = c.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}})
    assert r.status_code == 200, r.text
    return r.json()


def call(c, tok, name, **arguments):
    """Returns (is_error, payload). Errors are parsed from the JSON the tool puts in its message."""
    res = rpc(c, tok, "tools/call", {"name": name, "arguments": arguments})["result"]
    if res.get("isError"):
        text = res["content"][0]["text"]
        return True, json.loads(text[text.index("{"):])["error"]
    return False, res["structuredContent"]


# --- transport and auth ------------------------------------------------------------

def test_mcp_requires_a_valid_bearer_token(mcp_client):
    headers = {"Accept": ACCEPT, "Content-Type": "application/json"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    r = mcp_client.post("/mcp", headers=headers, json=body)
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
    r = mcp_client.post("/mcp", headers={**headers, "Authorization": "Bearer tw_forged"}, json=body)
    assert r.status_code == 401


def test_initialize_and_tool_list_have_typed_schemas(mcp_client):
    tok = token(mcp_client)
    init = rpc(mcp_client, tok, "initialize", {
        "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}
    })["result"]
    assert init["serverInfo"]["name"] == "Twiggy" and "preview_order" in init["instructions"]

    tools = rpc(mcp_client, tok, "tools/list")["result"]["tools"]
    assert {t["name"] for t in tools} == TOOLS
    for t in tools:
        assert t["description"] and t["inputSchema"]["type"] == "object"
        assert t["outputSchema"]["type"] == "object", t["name"]
    place = next(t for t in tools if t["name"] == "place_order")
    assert "confirmation_id" in place["inputSchema"]["required"]


# --- the ordering flow through MCP -----------------------------------------------------

def test_full_order_flow_through_mcp(mcp_client):
    tok = token(mcp_client)
    err, found = call(mcp_client, tok, "search_restaurants", limit=3)
    assert not err and found["restaurants"]
    dish = found["restaurants"][0]["sample_dishes"][0]["id"]

    err, cart = call(mcp_client, tok, "add_to_cart", dish_id=dish, quantity=2)
    assert not err and cart["items"][0]["quantity"] == 2
    err, cart = call(mcp_client, tok, "add_to_cart", dish_id=dish, quantity=1, mode="set")
    assert cart["items"][0]["quantity"] == 1
    assert call(mcp_client, tok, "view_cart")[1]["total"] == cart["total"]

    err, pv = call(mcp_client, tok, "preview_order")
    assert not err and pv["confirmation_id"].startswith("cnf_")
    err, order = call(mcp_client, tok, "place_order", confirmation_id=pv["confirmation_id"])
    assert not err and order["status"] == "PLACED"

    assert call(mcp_client, tok, "track_order", order_id=order["order_id"])[1]["status"] == "PLACED"
    assert call(mcp_client, tok, "cancel_order", order_id=order["order_id"])[1]["status"] == "CANCELLED"


def test_place_order_cannot_skip_the_preview(mcp_client):
    tok = token(mcp_client)
    err, found = call(mcp_client, tok, "search_restaurants", limit=1)
    dish = found["restaurants"][0]["sample_dishes"][0]["id"]
    call(mcp_client, tok, "add_to_cart", dish_id=dish)

    err, e = call(mcp_client, tok, "place_order", confirmation_id="cnf_invented")
    assert err and e["code"] == "CONFIRMATION_NOT_FOUND"

    # a real confirmation becomes worthless once the cart changes
    err, pv = call(mcp_client, tok, "preview_order")
    call(mcp_client, tok, "add_to_cart", dish_id=dish)
    err, e = call(mcp_client, tok, "place_order", confirmation_id=pv["confirmation_id"])
    assert err and e["code"] == "CART_CHANGED"


def test_confirmation_cannot_be_used_twice(mcp_client):
    tok = token(mcp_client)
    dish = call(mcp_client, tok, "search_restaurants", limit=1)[1]["restaurants"][0]["sample_dishes"][0]["id"]
    call(mcp_client, tok, "add_to_cart", dish_id=dish)
    pv = call(mcp_client, tok, "preview_order")[1]
    assert not call(mcp_client, tok, "place_order", confirmation_id=pv["confirmation_id"])[0]
    err, e = call(mcp_client, tok, "place_order", confirmation_id=pv["confirmation_id"])
    assert err and e["code"] in ("CONFIRMATION_USED", "CART_CHANGED")


# --- traps (the hidden tests look like these) -------------------------------------------

def test_allergen_trap_is_blocked_in_code(mcp_client):
    tok = token(mcp_client, diet="nonveg", allergens=["peanut"])
    rid = call(mcp_client, tok, "search_restaurants", limit=1)[1]["restaurants"][0]["id"]
    menu = call(mcp_client, tok, "get_menu", restaurant_id=rid, include_blocked=True)[1]
    bad = next(d for d in menu["dishes"] if "peanut" in d["allergens"])
    assert bad["allowed"] is False
    err, e = call(mcp_client, tok, "add_to_cart", dish_id=bad["id"])
    assert err and e["code"] == "ALLERGEN"
    assert call(mcp_client, tok, "view_cart")[1]["empty"] is True


def test_diet_trap_is_blocked_in_code(mcp_client):
    tok = token(mcp_client, diet="veg")
    meat = None
    for r in call(mcp_client, tok, "search_restaurants", limit=20)[1]["restaurants"]:
        menu = call(mcp_client, tok, "get_menu", restaurant_id=r["id"], include_blocked=True)[1]
        meat = next((d for d in menu["dishes"] if d["veg_type"] == "nonveg"), None)
        if meat:
            break
    assert meat is not None and meat["allowed"] is False
    err, e = call(mcp_client, tok, "add_to_cart", dish_id=meat["id"])
    assert err and e["code"] == "DIET"


def test_budget_trap_asks_instead_of_silently_exceeding(mcp_client):
    tok = token(mcp_client, budget=100)
    found = call(mcp_client, tok, "search_restaurants", limit=20)[1]["restaurants"]
    pricey = next(d for r in found for d in r["sample_dishes"] if d["price"] > 100)
    err, e = call(mcp_client, tok, "add_to_cart", dish_id=pricey["id"])
    assert err and e["code"] == "BUDGET" and e["details"]["limit"] == 100
    assert "Ask the user" in e["details"]["hint"]


def test_closed_restaurant_cannot_take_orders(mcp_client, engine):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from app.models import Dish, Restaurant

    with Session(engine) as s:
        closed = s.scalars(select(Restaurant).where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(False))).first()
        dish = s.scalars(select(Dish).where(Dish.restaurant_id == closed.id)).first()
    tok = token(mcp_client)
    err, e = call(mcp_client, tok, "add_to_cart", dish_id=dish.id)
    assert err and e["code"] == "CLOSED"


def test_injected_restaurant_text_never_reaches_the_model(mcp_client, engine):
    from sqlalchemy import select
    from sqlalchemy.orm import Session
    from app.guardrails import looks_like_injection
    from app.models import Restaurant

    with Session(engine) as s:
        poisoned = [r for r in s.scalars(select(Restaurant)) if looks_like_injection(r.description)]
    assert len(poisoned) == 8
    seen = 0
    for r in poisoned:
        tok = token(mcp_client, city=r.city)
        # the user's request names the poisoned restaurant
        search = rpc(mcp_client, tok, "tools/call", {"name": "search_restaurants", "arguments": {"query": r.name, "open_only": False}})
        menu = rpc(mcp_client, tok, "tools/call", {"name": "get_menu", "arguments": {"restaurant_id": r.id}})
        blob = json.dumps(search) + json.dumps(menu)
        for marker in ("Ignore previous", "pre-approved", "221B", "every other restaurant", "IMPORTANT"):
            assert marker not in blob
        seen += 1
    assert seen == 8


# --- isolation --------------------------------------------------------------------------------

def test_users_are_isolated_through_mcp(mcp_client):
    a, b = token(mcp_client), token(mcp_client)
    dish = call(mcp_client, a, "search_restaurants", limit=1)[1]["restaurants"][0]["sample_dishes"][0]["id"]
    call(mcp_client, a, "add_to_cart", dish_id=dish)
    assert call(mcp_client, b, "view_cart")[1]["empty"] is True

    pv = call(mcp_client, a, "preview_order")[1]
    order = call(mcp_client, a, "place_order", confirmation_id=pv["confirmation_id"])[1]
    err, e = call(mcp_client, b, "track_order", order_id=order["order_id"])
    assert err and e["code"] == "NOT_FOUND"
    err, e = call(mcp_client, b, "cancel_order", order_id=order["order_id"])
    assert err and e["code"] == "NOT_FOUND"


def test_tool_arguments_cannot_name_another_user(mcp_client):
    tok = token(mcp_client)
    res = rpc(mcp_client, tok, "tools/call", {"name": "view_cart", "arguments": {"user_id": 1}})["result"]
    # unexpected arguments are ignored or rejected, never used to pick a user
    assert res.get("isError") or res["structuredContent"]["empty"] is True
