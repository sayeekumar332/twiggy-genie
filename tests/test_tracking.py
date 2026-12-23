"""G3: live order status pushed over server-sent events."""
import asyncio
import json
from datetime import timedelta

import pytest
from sqlalchemy.orm import sessionmaker

from app import auth, orders, tracking
from app.models import Order
from test_services import place


def parse(text):
    out = []
    for block in text.split("\n\n"):
        lines = [l for l in block.split("\n") if l.startswith("data:")]
        if lines:
            out.append(json.loads(lines[0][5:]))
    return out


class Clock:
    def __init__(self, t0):
        self.t = t0

    def now(self):
        return self.t

    def advance(self, sec):
        self.t = self.t + timedelta(seconds=sec)


def watch(engine, oid, clock, on_sleep=None, **kw):
    factory = sessionmaker(engine, expire_on_commit=False)
    sleeps = []

    async def go():
        async def sleep(s):
            sleeps.append(s)
            clock.advance(s)
            if on_sleep:
                on_sleep(factory, len(sleeps))
        return [c async for c in tracking.watch_order(factory, oid, sleep=sleep, clock=clock.now, **kw)]
    return "".join(asyncio.run(go())), sleeps


def test_stream_pushes_each_status_once_in_order_then_done(session, engine, make_user):
    oid = place(session, make_user())
    clock = Clock(session.get(Order, oid).placed_at)
    text, sleeps = watch(engine, oid, clock)
    events = parse(text)
    statuses = [e["status"] for e in events if e["type"] == "status"]
    assert statuses == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert events[-1] == {"type": "done", "order_id": oid, "status": "DELIVERED"}
    assert max(sleeps) <= tracking.POLL_SECONDS
    assert [e for e in events if e["type"] == "status"][-1]["eta_minutes_remaining"] == 0


def test_stream_notices_a_cancel_within_one_poll(session, engine, make_user):
    oid = place(session, make_user())
    clock = Clock(session.get(Order, oid).placed_at)

    def cancel(factory, n):
        if n == 1:
            with factory() as s2:
                s2.get(Order, oid).cancelled_at = clock.now()
                s2.commit()
    events = parse(watch(engine, oid, clock, on_sleep=cancel)[0])
    assert [e["status"] for e in events if e["type"] == "status"] == ["PLACED", "CANCELLED"]
    assert events[-1]["type"] == "done"


def test_stream_stops_after_the_time_limit(session, engine, make_user):
    oid = place(session, make_user())
    clock = Clock(session.get(Order, oid).placed_at)
    factory = sessionmaker(engine, expire_on_commit=False)

    async def go():
        async def sleep(s):
            pass                                           # time never moves, so the status never changes
        return [c async for c in tracking.watch_order(factory, oid, sleep=sleep, clock=clock.now, max_seconds=12)]
    events = parse("".join(asyncio.run(go())))
    assert events[-1] == {"type": "done", "order_id": oid, "status": "PLACED", "reason": "timeout"}


def test_seconds_until_next_status(session, make_user, monkeypatch):
    order = session.get(Order, place(session, make_user()))
    t0 = order.placed_at
    monkeypatch.setenv("SIMULATOR_SPEED", "1")
    assert orders.seconds_until_next_status(order, t0) == pytest.approx(60)    # ACCEPTED at minute 1
    monkeypatch.setenv("SIMULATOR_SPEED", "60")
    assert orders.seconds_until_next_status(order, t0) == pytest.approx(1)     # 60x faster
    monkeypatch.setenv("SIMULATOR_SPEED", "1")
    late = t0 + timedelta(minutes=orders.schedule_minutes(order)["DELIVERED"] + 1)
    assert orders.seconds_until_next_status(order, late) is None
    order.cancelled_at = t0
    assert orders.seconds_until_next_status(order, t0) is None


def test_http_stream_is_owner_only_and_streams(client, session, make_user, monkeypatch):
    monkeypatch.setenv("SIMULATOR_SPEED", "6000")          # the whole order passes in a fraction of a second
    u, other = make_user(), make_user()
    oid = place(session, u)
    h = {"Authorization": "Bearer " + auth.issue_token(session, u.id)}
    h2 = {"Authorization": "Bearer " + auth.issue_token(session, other.id)}
    session.commit()
    assert client.get(f"/api/orders/{oid}/stream").status_code == 401
    r = client.get(f"/api/orders/{oid}/stream", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    statuses = [e["status"] for e in parse(r.text) if e["type"] == "status"]
    assert statuses[-1] == "DELIVERED"
    assert client.get(f"/api/orders/{oid}/stream", headers=h2).status_code == 404   # someone else's order
    assert client.get("/api/orders/ord_nope/stream", headers=h).status_code == 404


def test_stream_refuses_when_too_many_are_open(client, session, make_user, monkeypatch):
    u = make_user()
    oid = place(session, u)
    h = {"Authorization": "Bearer " + auth.issue_token(session, u.id)}
    session.commit()
    monkeypatch.setattr(tracking, "_open_streams", tracking.MAX_OPEN_STREAMS)
    r = client.get(f"/api/orders/{oid}/stream", headers=h)
    assert r.status_code == 429 and r.json()["error"]["code"] == "TOO_MANY_STREAMS"
