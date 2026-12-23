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
