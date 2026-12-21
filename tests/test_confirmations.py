from datetime import timedelta

from app.confirmations import cart_hash, consume_confirmation, create_confirmation
from app.db import utcnow
from app.models import User

ITEMS = [("D0001", 1), ("D0002", 2)]


def make(session, user, items=ITEMS, total=500, **kw):
    conf = create_confirmation(session, user.id, "R001", items, total, **kw)
    session.commit()
    return conf


def test_cart_hash_ignores_order_but_not_content():
    assert cart_hash([("D1", 1), ("D2", 2)]) == cart_hash([("D2", 2), ("D1", 1)])
    assert cart_hash([("D1", 1)]) != cart_hash([("D1", 2)])


def test_valid_confirmation_is_consumed_once(session, user):
    conf = make(session, user)
    first = consume_confirmation(session, conf.id, user.id, ITEMS)
    assert first.ok
    second = consume_confirmation(session, conf.id, user.id, ITEMS)
    assert not second.ok and second.reason == "ALREADY_USED"


def test_unknown_id_is_rejected(session, user):
    r = consume_confirmation(session, "cnf_made_up", user.id, ITEMS)
    assert not r.ok and r.reason == "NOT_FOUND"


def test_other_users_id_looks_like_not_found(session, user):
    other = User(email="b@example.com", password_hash="x", city="Pune", diet="veg")
    session.add(other)
    session.commit()
    conf = make(session, user)
    r = consume_confirmation(session, conf.id, other.id, ITEMS)
    assert not r.ok and r.reason == "NOT_FOUND"
    # and the owner can still use it
    assert consume_confirmation(session, conf.id, user.id, ITEMS).ok


def test_expired_confirmation_is_rejected(session, user):
    past = utcnow() - timedelta(seconds=600)
    conf = make(session, user, now=past, ttl_seconds=300)
    r = consume_confirmation(session, conf.id, user.id, ITEMS)
    assert not r.ok and r.reason == "EXPIRED"


def test_changed_cart_invalidates_confirmation(session, user):
    conf = make(session, user)
    r = consume_confirmation(session, conf.id, user.id, [("D0001", 5)])
    assert not r.ok and r.reason == "CART_CHANGED"
    # a rejected attempt must not burn the confirmation
    assert consume_confirmation(session, conf.id, user.id, ITEMS).ok


def test_high_value_order_needs_exact_total_ack(session, user):
    conf = make(session, user, total=2500)
    no_ack = consume_confirmation(session, conf.id, user.id, ITEMS)
    assert not no_ack.ok and no_ack.reason == "ACK_REQUIRED"
    wrong = consume_confirmation(session, conf.id, user.id, ITEMS, acknowledged_total=2000)
    assert not wrong.ok and wrong.reason == "ACK_REQUIRED"
    assert consume_confirmation(session, conf.id, user.id, ITEMS, acknowledged_total=2500).ok


def test_order_at_threshold_needs_no_ack(session, user):
    conf = make(session, user, total=2000)
    assert consume_confirmation(session, conf.id, user.id, ITEMS).ok
