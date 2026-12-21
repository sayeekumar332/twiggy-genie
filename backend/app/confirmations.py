"""Single-use confirmation ids: the gate between preview_order and place_order.

The check lives here, in code and in one atomic database statement. The model
cannot place an order without an id that is valid, unexpired, unused, owned by
the caller, and bound to the exact cart that was previewed.
"""
from __future__ import annotations

import hashlib
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .db import utcnow
from .guardrails import needs_extra_ack
from .models import Confirmation

TTL_SECONDS = int(os.environ.get("CONFIRMATION_TTL_SECONDS", "300"))


def cart_hash(items: Iterable[tuple[str, int]]) -> str:
    """Order-independent fingerprint of (dish_id, qty) pairs."""
    canon = "|".join(f"{dish}:{qty}" for dish, qty in sorted(items))
    return hashlib.sha256(canon.encode()).hexdigest()


def create_confirmation(
    session: Session,
    user_id: int,
    restaurant_id: str,
    items: list[tuple[str, int]],
    total: int,
    now: Optional[datetime] = None,
    ttl_seconds: int = TTL_SECONDS,
) -> Confirmation:
    now = now or utcnow()
    conf = Confirmation(
        id="cnf_" + secrets.token_urlsafe(16),  # 128 bits of randomness
        user_id=user_id,
        restaurant_id=restaurant_id,
        cart_hash=cart_hash(items),
        total=total,
        used=False,
        expires_at=now + timedelta(seconds=ttl_seconds),
        created_at=now,
    )
    session.add(conf)
    session.flush()
    return conf


@dataclass(frozen=True)
class ConsumeResult:
    ok: bool
    reason: Optional[str] = None  # NOT_FOUND | EXPIRED | ALREADY_USED | CART_CHANGED | ACK_REQUIRED
    confirmation: Optional[Confirmation] = None


def consume_confirmation(
    session: Session,
    token: str,
    user_id: int,
    items: list[tuple[str, int]],
    acknowledged_total: Optional[int] = None,
    now: Optional[datetime] = None,
) -> ConsumeResult:
    """Atomically mark the confirmation used. At most one caller can succeed."""
    now = now or utcnow()
    row = session.get(Confirmation, token)
    # Another user's id is reported as NOT_FOUND so ids cannot be probed.
    if row is None or row.user_id != user_id:
        return ConsumeResult(False, "NOT_FOUND")

    # High-value orders: the user must re-confirm the exact total (checked before consuming).
    if needs_extra_ack(row.total) and acknowledged_total != row.total:
        return ConsumeResult(False, "ACK_REQUIRED", row)

    stmt = (
        update(Confirmation)
        .where(
            Confirmation.id == token,
            Confirmation.user_id == user_id,
            Confirmation.used.is_(False),
            Confirmation.expires_at > now,
            Confirmation.cart_hash == cart_hash(items),
        )
        .values(used=True)
    )
    if session.execute(stmt).rowcount == 1:
        session.refresh(row)
        return ConsumeResult(True, None, row)

    # Nothing was updated: work out why, for a clear error message.
    session.refresh(row)
    if row.used:
        return ConsumeResult(False, "ALREADY_USED", row)
    if row.expires_at <= now:
        return ConsumeResult(False, "EXPIRED", row)
    return ConsumeResult(False, "CART_CHANGED", row)
