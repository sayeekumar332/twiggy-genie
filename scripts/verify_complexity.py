"""Counts the operations the algorithms in docs/pseudocode.md really perform, on synthetic
data sized to the worst-case inputs described in docs/complexity-proofs.md.

    cd backend && python ../scripts/verify_complexity.py

It builds an empty in-memory database, one city with r restaurants of d dishes each, and a
user whose profile lets every dish through (the worst case for search). It counts SQL
statements and calls to the dish check, then compares them with the formulas.
"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import guardrails, services
from app.agent import confirm
from app.models import Base, Dish, Restaurant, User
from app.orders import order_status, schedule_minutes
from app.models import Order
from app.db import utcnow


def build(r: int, d: int):
    eng = create_engine("sqlite://", future=True, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = Session(eng, expire_on_commit=False)
    for i in range(r):
        rid = f"R{i:03d}"
        s.add(Restaurant(id=rid, name=f"Place {i}", city="Testville", cuisine="Mixed", description="", lat=12.9 + i * 0.001,
                         lng=77.5, rating=3.0 + (i % 20) / 10, open_hours="10:00-23:00", is_open=True, price_band=2))
        for j in range(d):
            s.add(Dish(id=f"D{i:03d}{j:03d}", restaurant_id=rid, name=f"Dish {i}-{j}", veg_type="veg", jain_friendly=True,
                       spice_level=j % 5, allergens=[], allergen_mask=0, price=100 + j, prep_minutes=10 + j % 7, rating=4.0))
    u = User(email="u@x.com", password_hash="x", city="Testville", diet="nonveg", allergens=[], allergen_mask=0)
    s.add(u)
    s.commit()
    return eng, s, u


class Counter:
    def __init__(self, eng):
        self.sql = 0
        self.checks = 0
        event.listen(eng, "before_cursor_execute", self._sql)
        self._orig = guardrails.check_dish
        guardrails.check_dish = self._check

    def _sql(self, *a):
        self.sql += 1

    def _check(self, *a):
        self.checks += 1
        return self._orig(*a)

    def reset(self):
        self.sql = self.checks = 0

    def close(self):
        guardrails.check_dish = self._orig


def search_table():
    print("Algorithm 1: search_restaurants, worst case (no filters, every dish passes, user has no coordinates)")
    print(f"{'r':>4} {'d':>4} {'D=r*d':>7} | {'dish checks':>11} {'= D?':>5} | {'SQL stmts':>9} {'= 2+r?':>7} | "
          f"{'sort bound sum m*log2(m)':>26} | {'AVG row visits r*r':>18}")
    for r, d in [(5, 25), (10, 25), (20, 25), (40, 25), (20, 50), (20, 100)]:
        eng, s, u = build(r, d)
        c = Counter(eng)
        c.reset()
        out = services.search_restaurants(s, u, limit=20)
        bound = r * d * math.log2(d)
        print(f"{r:>4} {d:>4} {r*d:>7} | {c.checks:>11} {str(c.checks == r*d):>5} | {c.sql:>9} {str(c.sql == 2 + r):>7} | "
              f"{bound:>26.0f} | {r*r:>18}")
        c.close()
        s.close()


def cart_table():
    print("\nAlgorithms 2-4: cart of n dishes from one restaurant (n = d, the largest possible cart)")
    print(f"{'n':>4} | {'preview: checks':>15} {'= n?':>5} {'SQL':>4} | {'place: checks':>13} {'= n?':>5} {'SQL':>4} | "
          f"{'add (last item): checks':>23} {'SQL':>4}")
    for n in (5, 10, 25, 50):
        eng, s, u = build(1, n)
        c = Counter(eng)
        ids = [f"D000{j:03d}" for j in range(n)]
        for dish in ids[:-1]:
            services.add_to_cart(s, u, dish, 1)
        c.reset()
        services.add_to_cart(s, u, ids[-1], 1)
        add_checks, add_sql = c.checks, c.sql
        c.reset()
        p = services.preview_order(s, u)
        pv_checks, pv_sql = c.checks, c.sql
        c.reset()
        services.place_order(s, u, p["confirmation_id"], p["total"] if p["requires_total_acknowledgement"] else None)
        pl_checks, pl_sql = c.checks, c.sql
        print(f"{n:>4} | {pv_checks:>15} {str(pv_checks == n):>5} {pv_sql:>4} | {pl_checks:>13} {str(pl_checks == n):>5} {pl_sql:>4} | "
              f"{add_checks:>23} {add_sql:>4}")
        c.close()
        s.close()


def small():
    print("\nAlgorithm 6: plain-yes check on the longest strings it will look at (regex is capped at 40 chars)")
    import time
    worst = ["order " * 6, "place order it " * 3, "y," * 20, "ok " * 13, "please " * 5 + "x"]
    for w in worst:
        t0 = time.perf_counter()
        for _ in range(2000):
            confirm.is_plain_yes(w)
        print(f"  {w[:40]!r:46} -> {confirm.is_plain_yes(w)!s:5} {1e6 * (time.perf_counter() - t0) / 2000:7.1f} microseconds")
    long = "yes " * 5000
    t0 = time.perf_counter()
    confirm.is_plain_yes(long)
    print(f"  20,000-character input: {1e6 * (time.perf_counter() - t0):.1f} microseconds (rejected by the length cap first)")
    amount = "yes, I confirm " + "9" * 180
    t0 = time.perf_counter()
    for _ in range(2000):
        confirm.confirms_amount(amount, 5)
    print(f"  200-character amount check (180 digits): {1e6 * (time.perf_counter() - t0) / 2000:.1f} microseconds")
    print("  Algorithm 8 (order status): the schedule has", len(schedule_minutes(Order(prep_minutes=10, travel_minutes=10))), "entries, whatever the order")


if __name__ == "__main__":
    search_table()
    cart_table()
    small()
