"""GET /api/orders/{id}/stream: live order status pushed as server-sent events.

No worker advances orders. Status is still computed from the clock (orders.py); this stream
only looks at one order, sleeps until the next scheduled change (at most POLL_SECONDS, so a
cancel is noticed quickly), and sends an event when the status differs from the last one.
"""
from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from . import services
from .api import current_user
from .db import utcnow
from .errors import ServiceError
from .models import Order, Restaurant, User
from .orders import minutes_remaining, order_status, seconds_until_next_status

router = APIRouter(prefix="/api/orders")

POLL_SECONDS = 5            # longest wait between looks at the order (cancel detection, keep-alive)
MAX_STREAM_SECONDS = 5400   # 90 minutes: a stream never outlives the longest order
MAX_OPEN_STREAMS = 50       # per server process; protects the free instance
TERMINAL = ("DELIVERED", "CANCELLED")

_open_streams = 0


def _event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n"


async def watch_order(factory, order_id: str, sleep: Callable = asyncio.sleep, clock: Callable = utcnow,
                      max_seconds: float = MAX_STREAM_SECONDS) -> AsyncIterator[str]:
    """Yield an SSE `status` event whenever the status changes, then `done` at DELIVERED or CANCELLED."""
    last = None
    waited = 0.0
    while True:
        with factory() as s:                       # a short session per look: nothing is held while sleeping
            order = s.get(Order, order_id)
            now = clock()
            status = order_status(order, now)
            snapshot = {"order_id": order.id, "status": status,
                        "restaurant": s.get(Restaurant, order.restaurant_id).name,
                        "eta_minutes_remaining": minutes_remaining(order, now)}
            wait = seconds_until_next_status(order, now)
        if status != last:
            last = status
            yield _event("status", snapshot)
        else:
            yield ": keep-alive\n\n"
        if status in TERMINAL:
            yield _event("done", {"order_id": order_id, "status": status})
            return
        if waited >= max_seconds:
            yield _event("done", {"order_id": order_id, "status": status, "reason": "timeout"})
            return
        step = POLL_SECONDS if wait is None else max(0.05, min(wait, POLL_SECONDS))
        await sleep(step)
        waited += step


@router.get("/{order_id}/stream")
async def stream_order(order_id: str, request: Request, user: User = Depends(current_user)):
    global _open_streams
    factory = request.app.state.session_factory
    with factory() as s:
        services._get_order(s, user, order_id)     # another user's order reads as NOT_FOUND
    if _open_streams >= MAX_OPEN_STREAMS:
        raise ServiceError("TOO_MANY_STREAMS", "Too many live trackers are open. Ask Genie for the status instead.")

    async def body():
        global _open_streams
        _open_streams += 1
        try:
            async for chunk in watch_order(factory, order_id):
                yield chunk
        finally:
            _open_streams -= 1

    return StreamingResponse(body(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
