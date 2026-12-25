"""Tool layer for the agent.

Tool names, descriptions and argument schemas are read from the MCP server itself, so the
agent and an outside MCP client always see the same contract. Calls go straight to the same
service functions the MCP tools use, after validating the arguments against that schema.
"""
from __future__ import annotations

from typing import Any

import jsonschema
from sqlalchemy.orm import Session

from .. import schemas, services
from ..errors import ServiceError
from ..models import User


def anthropic_tools(mcp_tools: list[dict]) -> list[dict]:
    return [{"name": t["name"], "description": t["description"], "input_schema": t["inputSchema"]}
            for t in mcp_tools]


def _search(s, u, a): return schemas.SearchResult(**services.search_restaurants(s, u, **a))
def _menu(s, u, a): return schemas.MenuResult(**services.get_menu(s, u, a.pop("restaurant_id"), **a))
def _add(s, u, a): return schemas.CartView(**services.add_to_cart(
    s, u, a["dish_id"], a.get("quantity", 1), a.get("mode", "add"), a.get("max_total")))
def _cart(s, u, a): return schemas.CartView(**services.view_cart(s, u))
def _preview(s, u, a): return schemas.OrderPreview(**services.preview_order(s, u))
def _place(s, u, a): return schemas.OrderView(**services.place_order(
    s, u, a["confirmation_id"], a.get("acknowledged_total"), a.get("payment_method", "cod")))
def _track(s, u, a): return schemas.OrderView(**services.track_order(s, u, a["order_id"]))
def _cancel(s, u, a): return schemas.OrderView(**services.cancel_order(s, u, a["order_id"]))


HANDLERS = {
    "search_restaurants": _search, "get_menu": _menu, "add_to_cart": _add, "view_cart": _cart,
    "preview_order": _preview, "place_order": _place, "track_order": _track, "cancel_order": _cancel,
}


def execute(session: Session, user: User, name: str, args: Any, mcp_tools: list[dict]) -> dict:
    """Validate `args` against the tool's schema, run it, return a JSON-able dict.
    Raises ServiceError for anything the model should be told about."""
    spec = next((t for t in mcp_tools if t["name"] == name), None)
    if spec is None or name not in HANDLERS:
        raise ServiceError("UNKNOWN_TOOL", f"There is no tool named {name!r}.")
    if not isinstance(args, dict):
        raise ServiceError("INVALID_ARGUMENTS", "Tool arguments must be a JSON object.")
    props = spec["inputSchema"].get("properties", {})
    extra = sorted(set(args) - set(props))
    if extra:
        raise ServiceError("INVALID_ARGUMENTS", f"Unknown argument(s): {', '.join(extra)}.")
    try:
        jsonschema.validate(args, spec["inputSchema"])
    except jsonschema.ValidationError as e:
        raise ServiceError("INVALID_ARGUMENTS", e.message) from None
    return HANDLERS[name](session, user, dict(args)).model_dump()
