"""The operation counts quoted in docs/complexity-proofs.md, checked on every test run."""
import importlib.util
from pathlib import Path

import pytest

from app import services

SPEC = importlib.util.spec_from_file_location("verify_complexity", Path(__file__).resolve().parents[1] / "scripts" / "verify_complexity.py")
vc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(vc)


@pytest.mark.parametrize("r,d", [(5, 10), (10, 25), (20, 25)])
def test_search_checks_every_dish_once_and_runs_one_location_query_per_restaurant(r, d):
    eng, s, u = vc.build(r, d)
    c = vc.Counter(eng)
    try:
        c.reset()
        services.search_restaurants(s, u, limit=20)
        assert c.checks == r * d          # linear term: D dish checks
        assert c.sql == r + 2             # two data queries + one location query per restaurant
    finally:
        c.close()
        s.close()


@pytest.mark.parametrize("n", [5, 25])
def test_preview_and_place_check_each_cart_row_once(n):
    eng, s, u = vc.build(1, n)
    c = vc.Counter(eng)
    try:
        ids = [f"D000{j:03d}" for j in range(n)]
        for dish in ids:
            services.add_to_cart(s, u, dish, 1)
        c.reset()
        p = services.preview_order(s, u)
        assert c.checks == n
        c.reset()
        services.place_order(s, u, p["confirmation_id"], p["total"] if p["requires_total_acknowledgement"] else None)
        assert c.checks == n
    finally:
        c.close()
        s.close()


def test_past_orders_reads_a_bounded_window_with_one_query_plus_at_most_three_lookups():
    """Algorithm 9: the window is the newest 20 orders and at most 3 baskets come back."""
    from datetime import timedelta

    from app.db import utcnow
    from app.models import Order

    eng, s, u = vc.build(6, 25)
    c = vc.Counter(eng)
    try:
        base = utcnow()
        for k in range(30):                                   # 30 orders in 6 restaurants, 25 dishes each
            rid = f"R{k % 6:03d}"
            items = [{"dish_id": f"D{k % 6:03d}{j:03d}", "name": f"Dish {j}", "unit_price": 100, "quantity": 1}
                     for j in range(25)]
            s.add(Order(id=f"ord_{k}", user_id=u.id, restaurant_id=rid, items=items, total=2500, prep_minutes=10,
                        travel_minutes=10, confirmation_id=f"cnf_{k}", placed_at=base - timedelta(minutes=k)))
        s.commit()
        c.reset()
        past = services.past_orders(s, u)
        assert len(past) == services.PAST_ORDER_LIMIT == 3
        assert sum(p["times"] for p in past) <= services.PAST_ORDER_WINDOW == 20
        assert c.sql <= 1 + services.PAST_ORDER_LIMIT          # one orders query + at most 3 restaurant lookups
    finally:
        c.close()
        s.close()


def test_watch_order_makes_two_sql_statements_per_look_and_at_most_the_bounded_number_of_looks():
    """Algorithm 10: O(1) work per look; the number of looks is at most MAX/POLL plus the schedule entries."""
    import asyncio

    from app import tracking
    from app.models import Order

    eng, s, u = vc.build(1, 2)
    c = vc.Counter(eng)
    try:
        from sqlalchemy.orm import sessionmaker
        s.add(Order(id="ord_w", user_id=u.id, restaurant_id="R000", items=[], total=100, prep_minutes=10, travel_minutes=18,
                    confirmation_id="cnf_w", placed_at=__import__("app.db", fromlist=["utcnow"]).utcnow()))
        s.commit()
        looks = []

        async def go():
            async def sleep(_):
                looks.append(c.sql)
            frozen = __import__("app.db", fromlist=["utcnow"]).utcnow()
            return [x async for x in tracking.watch_order(sessionmaker(eng, expire_on_commit=False), "ord_w", sleep=sleep,
                                                          clock=lambda: frozen, max_seconds=tracking.MAX_STREAM_SECONDS)]
        c.reset()
        asyncio.run(go())
        assert len(looks) == tracking.MAX_STREAM_SECONDS // tracking.POLL_SECONDS == 1080   # frozen clock: the worst case
        assert looks[0] == 2 and looks[1] - looks[0] == 2             # two statements per look
    finally:
        c.close()
        s.close()
