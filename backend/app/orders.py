"""Order lifecycle: PLACED > ACCEPTED > PREPARING > OUT_FOR_DELIVERY > DELIVERED.

The status is derived from the time since the order was placed, not stored and not
advanced by a background worker. That makes it O(1) per read, deterministic, and it
keeps working on a free-tier host that sleeps. CANCELLED overrides everything.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Optional

from .models import Order

STATUSES = ("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
CANCELLABLE = ("PLACED", "ACCEPTED")  # once the kitchen starts, it is too late

ACCEPT_AFTER_MIN = 1
PREP_START_AFTER_MIN = 2


def _speed() -> float:
    """Simulator speed-up (1 = real time). Evals and demos can set e.g. 60."""
    return float(os.environ.get("SIMULATOR_SPEED", "1"))


def schedule_minutes(order: Order) -> dict[str, float]:
    """Minute (since placement) at which each status begins.

    Delivery lands at prep_minutes + travel_minutes, the ETA promised in search, cart and
    preview (the dataset's definition). Accepting and starting the kitchen happen inside that
    window, not on top of it."""
    prep_ends = max(order.prep_minutes, PREP_START_AFTER_MIN + 1)
    return {
        "PLACED": 0,
        "ACCEPTED": ACCEPT_AFTER_MIN,
        "PREPARING": PREP_START_AFTER_MIN,
        "OUT_FOR_DELIVERY": prep_ends,
        "DELIVERED": prep_ends + order.travel_minutes,
    }


def order_status(order: Order, now: datetime) -> str:
    if order.cancelled_at is not None:
        return "CANCELLED"
    elapsed = (now - order.placed_at).total_seconds() / 60 * _speed()
    current = "PLACED"
    for status, start in schedule_minutes(order).items():
        if elapsed >= start:
            current = status
    return current


def timeline(order: Order) -> list[dict]:
    speed = _speed()
    return [
        {"status": s, "at": (order.placed_at + timedelta(minutes=m / speed)).isoformat() + "Z"}
        for s, m in schedule_minutes(order).items()
    ]


def minutes_remaining(order: Order, now: datetime) -> Optional[int]:
    if order.cancelled_at is not None:
        return None
    elapsed = (now - order.placed_at).total_seconds() / 60 * _speed()
    left = schedule_minutes(order)["DELIVERED"] - elapsed
    return max(0, round(left / _speed()))


def seconds_until_next_status(order: Order, now: datetime) -> Optional[float]:
    """Real seconds until the status next changes by the clock, or None if it will not
    (cancelled, or already delivered). Cancelling is not a clock event; the stream polls for it."""
    if order.cancelled_at is not None:
        return None
    speed = _speed()
    elapsed = (now - order.placed_at).total_seconds() / 60 * speed
    upcoming = [start for start in schedule_minutes(order).values() if start > elapsed]
    if not upcoming:
        return None
    return (min(upcoming) - elapsed) / speed * 60
