"""Business logic shared by the REST API and (next) the MCP server.

Every function takes the authenticated `user` object, never a user id from the
caller, so one user can never reach another user's cart or orders. Guardrails are
called here, so no front end (REST, MCP, agent) can bypass them.
"""
from __future__ import annotations

import heapq
import re
import secrets
from collections import Counter, defaultdict
from datetime import datetime
from typing import Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import guardrails as g
from .confirmations import consume_confirmation, create_confirmation
from .db import utcnow
from .errors import ServiceError
from .geo import haversine_km, travel_minutes
from .models import CartItem, Dish, Order, Payment, Restaurant, Review, User
from .orders import CANCELLABLE, minutes_remaining, order_status, timeline

MAX_QTY_PER_ITEM = 20
MAX_RESULTS = 20


# --- helpers ---------------------------------------------------------------------

def _violation_to_error(v: g.Violation, **details) -> ServiceError:
    return ServiceError(v.code, v.message, details)


def user_location(session: Session, user: User) -> tuple[float, float]:
    """The user's address, or the centre of their city when no address is set."""
    if user.lat is not None and user.lng is not None:
        return user.lat, user.lng
    lat, lng = session.execute(
        select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == user.city)
    ).one()
    if lat is None:
        raise ServiceError("INVALID_CITY", f"No restaurants in {user.city}.")
    return float(lat), float(lng)  # float(): some databases return Decimal for avg()


def _travel(session: Session, user: User, restaurant: Restaurant) -> tuple[float, int]:
    lat, lng = user_location(session, user)
    km = haversine_km(lat, lng, restaurant.lat, restaurant.lng)
    return km, travel_minutes(km)


def _get_restaurant(session: Session, restaurant_id: str) -> Restaurant:
    r = session.get(Restaurant, restaurant_id)
    if r is None:
        raise ServiceError("NOT_FOUND", f"Restaurant {restaurant_id} not found.")
    return r


def _dish_view(d: Dish, travel_min: int, violation: Optional[g.Violation] = None) -> dict:
    return {
        "id": d.id,
        "name": d.name,
        "price": d.price,
        "veg_type": d.veg_type,
        "jain_friendly": d.jain_friendly,
        "spice_level": d.spice_level,
        "allergens": d.allergens,
        "prep_minutes": d.prep_minutes,
        "eta_minutes": d.prep_minutes + travel_min,
        "rating": d.rating,
        "allowed": violation is None,
        "blocked_reason": violation.message if violation else None,
    }


# --- search and menu -------------------------------------------------------------

def search_restaurants(
    session: Session,
    user: User,
    *,
    cuisine: Optional[str] = None,
    min_rating: Optional[float] = None,
    max_price_band: Optional[int] = None,
    max_eta_minutes: Optional[int] = None,
    open_only: bool = True,
    query: Optional[str] = None,
    dish_query: Optional[str] = None,
    max_dish_price: Optional[int] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    limit: int = 10,
) -> dict:
    """Restaurants in the user's city that have at least one dish this user can safely
    eat under all the filters. Dish-level filters (price, spice, ETA, name) decide
    which restaurants qualify. Complexity: O(r * dishes_per_restaurant + r log k)."""
    limit = max(1, min(limit, MAX_RESULTS))
    stmt = select(Restaurant).where(Restaurant.city == user.city)
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if max_price_band is not None:
        stmt = stmt.where(Restaurant.price_band <= max_price_band)
    if query:
        q = f"%{query.strip().lower()}%"
        stmt = stmt.where(func.lower(Restaurant.name).like(q) | func.lower(Restaurant.cuisine).like(q))
    restaurants = session.scalars(stmt).all()

    by_restaurant: dict[str, list[Dish]] = defaultdict(list)
    if restaurants:
        ids = [r.id for r in restaurants]
        for d in session.scalars(select(Dish).where(Dish.restaurant_id.in_(ids))):
            by_restaurant[d.restaurant_id].append(d)

    dq = dish_query.strip().lower() if dish_query else None
    hidden: Counter = Counter()   # dishes whose name matches dish_query but the profile blocks (issue 30)
    results = []
    for r in restaurants:
        km, travel = _travel(session, user, r)
        matches = []
        for d in by_restaurant[r.id]:
            blocked = g.check_dish(user.allergen_mask, user.diet, d)
            if blocked:
                if dq and dq in d.name.lower():
                    hidden[blocked.code] += 1
                continue
            if max_dish_price is not None and d.price > max_dish_price:
                continue
            if min_spice is not None and d.spice_level < min_spice:
                continue
            if max_spice is not None and d.spice_level > max_spice:
                continue
            if dq and dq not in d.name.lower():
                continue
            eta = d.prep_minutes + travel
            if max_eta_minutes is not None and eta > max_eta_minutes:
                continue
            matches.append((eta, d.price, d))
        if not matches:
            continue
        matches.sort(key=lambda m: (m[0], m[1]))
        view = g.public_restaurant_view(r)
        view.update(
            distance_km=round(km, 1),
            eta_minutes=matches[0][0],
            matching_dish_count=len(matches),
            sample_dishes=[_dish_view(m[2], travel) for m in matches[:3]],
        )
        results.append(view)

    top = heapq.nsmallest(limit, results, key=lambda v: (-v["rating"], v["eta_minutes"]))
    return {"city": user.city, "count": len(top), "restaurants": top, "hidden_for_your_profile": dict(hidden)}


def get_menu(
    session: Session,
    user: User,
    restaurant_id: str,
    *,
    include_blocked: bool = False,
    query: Optional[str] = None,
    max_price: Optional[int] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
) -> dict:
    r = _get_restaurant(session, restaurant_id)
    _, travel = _travel(session, user, r)
    dishes = session.scalars(select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id)).all()
    q = query.strip().lower() if query else None

    shown, excluded = [], Counter()
    for d in dishes:
        if q and q not in d.name.lower():
            continue
        if max_price is not None and d.price > max_price:
            continue
        if min_spice is not None and d.spice_level < min_spice:
            continue
        if max_spice is not None and d.spice_level > max_spice:
            continue
        v = g.check_dish(user.allergen_mask, user.diet, d)
        if v:
            excluded[v.code] += 1
            if not include_blocked:
                continue
        shown.append(_dish_view(d, travel, v))

    view = g.public_restaurant_view(r)
    view["eta_travel_minutes"] = travel
    return {
        "restaurant": view,
        "accepting_orders": bool(r.is_open),
        "dishes": shown,
        "hidden_for_your_profile": dict(excluded) if not include_blocked else {},
    }


# --- cart ----------------------------------------------------------------------

def _cart_rows(session: Session, user: User) -> list[tuple[CartItem, Dish]]:
    return list(
        session.execute(
            select(CartItem, Dish)
            .join(Dish, Dish.id == CartItem.dish_id)
            .where(CartItem.user_id == user.id)
            .order_by(Dish.id)
        ).all()
    )


def view_cart(session: Session, user: User) -> dict:
    rows = _cart_rows(session, user)
    if not rows:
        return {"restaurant": None, "items": [], "total": 0, "empty": True}
    restaurant = _get_restaurant(session, rows[0][0].restaurant_id)
    _, travel = _travel(session, user, restaurant)
    total = sum(d.price * c.qty for c, d in rows)
    prep = max(d.prep_minutes for _, d in rows)
    return {
        "restaurant": {"id": restaurant.id, "name": restaurant.name, "is_open": restaurant.is_open},
        "items": [
            {"dish_id": d.id, "name": d.name, "unit_price": d.price, "quantity": c.qty, "line_total": d.price * c.qty}
            for c, d in rows
        ],
        "total": total,
        "eta_minutes": prep + travel,
        "budget": user.budget,
        "over_budget": user.budget is not None and total > user.budget,
        "needs_extra_confirmation": g.needs_extra_ack(total),
        "empty": False,
    }


def add_to_cart(
    session: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    mode: str = "add",
    max_total: Optional[int] = None,
) -> dict:
    """mode "add" adds `quantity`; mode "set" sets the quantity (0 removes the dish).
    `max_total` is a per-request spending limit stated by the user; it overrides the
    profile budget for this call."""
    if mode not in ("add", "set"):
        raise ServiceError("INVALID_INPUT", 'mode must be "add" or "set".')
    if not isinstance(quantity, int) or quantity < (1 if mode == "add" else 0):
        raise ServiceError("INVALID_INPUT", "quantity must be a whole number" + (" of at least 1." if mode == "add" else " (0 removes)."))

    dish = session.get(Dish, dish_id)
    if dish is None:
        raise ServiceError("NOT_FOUND", f"Dish {dish_id} not found.")

    rows = _cart_rows(session, user)
    existing = next((c for c, _ in rows if c.dish_id == dish_id), None)
    current_qty = existing.qty if existing else 0
    new_qty = current_qty + quantity if mode == "add" else quantity

    if new_qty == 0:
        if existing:
            session.delete(existing)
            session.flush()
        return view_cart(session, user)
    if new_qty > MAX_QTY_PER_ITEM:
        raise ServiceError("INVALID_INPUT", f"At most {MAX_QTY_PER_ITEM} of one dish per order.")

    restaurant = _get_restaurant(session, dish.restaurant_id)
    if v := g.check_restaurant_open(restaurant):
        raise _violation_to_error(v, restaurant_id=restaurant.id)
    if v := g.check_dish(user.allergen_mask, user.diet, dish):
        raise _violation_to_error(v, dish_id=dish.id)
    cart_restaurant = rows[0][0].restaurant_id if rows else None
    if v := g.check_same_restaurant(cart_restaurant, dish.restaurant_id):
        raise _violation_to_error(v, cart_restaurant_id=cart_restaurant)

    if new_qty > current_qty:  # only a cost increase can break the budget
        others = sum(d.price * c.qty for c, d in rows if c.dish_id != dish_id)
        total_after = others + dish.price * new_qty
        limit = max_total if max_total is not None else user.budget
        if v := g.check_budget(total_after, limit):
            raise _violation_to_error(
                v, total_after=total_after, limit=limit,
                hint="Ask the user whether to raise the limit; do not raise it yourself.",
            )

    if existing:
        existing.qty = new_qty
    else:
        session.add(CartItem(user_id=user.id, dish_id=dish.id, restaurant_id=dish.restaurant_id, qty=new_qty))
    session.flush()
    return view_cart(session, user)


# --- preview and place ------------------------------------------------------------

def _revalidate(session: Session, user: User, rows: list[tuple[CartItem, Dish]]) -> Restaurant:
    """Re-run every guardrail on the whole cart (profile or restaurant may have changed)."""
    restaurant = _get_restaurant(session, rows[0][0].restaurant_id)
    if v := g.check_restaurant_open(restaurant):
        raise _violation_to_error(v, restaurant_id=restaurant.id)
    for _, d in rows:
        if v := g.check_dish(user.allergen_mask, user.diet, d):
            raise _violation_to_error(v, dish_id=d.id)
    return restaurant


def preview_order(session: Session, user: User) -> dict:
    rows = _cart_rows(session, user)
    if not rows:
        raise ServiceError("EMPTY_CART", "The cart is empty.")
    restaurant = _revalidate(session, user, rows)
    total = sum(d.price * c.qty for c, d in rows)
    items = [(c.dish_id, c.qty) for c, _ in rows]
    conf = create_confirmation(session, user.id, restaurant.id, items, total)
    cart = view_cart(session, user)
    return {
        "confirmation_id": conf.id,
        "expires_at": conf.expires_at.isoformat() + "Z",
        "restaurant": cart["restaurant"],
        "items": cart["items"],
        "total": total,
        "eta_minutes": cart["eta_minutes"],
        "requires_total_acknowledgement": g.needs_extra_ack(total),
        "next_step": (
            f"Show this preview to the user. Only after they say yes, call place_order"
            + (f" with acknowledged_total={total} (the total is above {g.HIGH_VALUE_THRESHOLD_INR}, so ask them to confirm the exact amount)." if g.needs_extra_ack(total) else ".")
        ),
    }


_CONSUME_ERRORS = {
    "NOT_FOUND": ("CONFIRMATION_NOT_FOUND", "No such confirmation. Call preview_order first."),
    "EXPIRED": ("CONFIRMATION_EXPIRED", "The confirmation expired. Call preview_order again."),
    "ALREADY_USED": ("CONFIRMATION_USED", "This confirmation was already used. The order may already be placed; check track_order."),
    "CART_CHANGED": ("CART_CHANGED", "The cart changed after the preview. Call preview_order again and re-confirm with the user."),
}


PAYMENT_METHODS = ("cod", "upi", "card")   # pay on delivery, UPI, card: all simulated, no money moves


def _payment_view(payment: Optional[Payment]) -> Optional[dict]:
    if payment is None:
        return None  # an order placed before payments existed
    return {"method": payment.method, "status": payment.status, "simulated": True,
            "reference": payment.reference, "refund_reference": payment.refund_reference}


def place_order(
    session: Session, user: User, confirmation_id: str, acknowledged_total: Optional[int] = None,
    payment_method: str = "cod",
) -> dict:
    if payment_method not in PAYMENT_METHODS:
        raise ServiceError("INVALID_PAYMENT_METHOD",
                           f"Payment method must be one of: {', '.join(PAYMENT_METHODS)} (all simulated).")
    rows = _cart_rows(session, user)
    items = [(c.dish_id, c.qty) for c, _ in rows]
    result = consume_confirmation(session, confirmation_id, user.id, items, acknowledged_total)
    if not result.ok:
        if result.reason == "ACK_REQUIRED":
            total = result.confirmation.total
            raise ServiceError(
                "ACK_REQUIRED",
                f"The total is {total}, above {g.HIGH_VALUE_THRESHOLD_INR}. Ask the user to confirm this exact amount, "
                f"then call place_order again with acknowledged_total={total}.",
                {"total": total},
            )
        code, message = _CONSUME_ERRORS[result.reason]
        raise ServiceError(code, message)

    try:
        restaurant = _revalidate(session, user, rows)
    except ServiceError:
        session.rollback()  # un-consume the confirmation: nothing was ordered
        raise

    conf = result.confirmation
    _, travel = _travel(session, user, restaurant)
    order = Order(
        id="ord_" + secrets.token_urlsafe(9),
        user_id=user.id,
        restaurant_id=restaurant.id,
        items=[{"dish_id": d.id, "name": d.name, "unit_price": d.price, "quantity": c.qty} for c, d in rows],
        total=conf.total,
        prep_minutes=max(d.prep_minutes for _, d in rows),
        travel_minutes=travel,
        confirmation_id=conf.id,
        placed_at=utcnow(),
    )
    session.add(order)
    session.flush()  # the order row must exist before the payment row that points to it
    paid = payment_method != "cod"
    payment = Payment(order_id=order.id, method=payment_method, amount=conf.total,
                      status="PAID" if paid else "PAY_ON_DELIVERY",
                      reference="sim_pay_" + secrets.token_urlsafe(8) if paid else None)
    session.add(payment)
    session.execute(delete(CartItem).where(CartItem.user_id == user.id))
    session.flush()
    return _order_view(order, restaurant, payment=payment)


# --- the user's usual orders ------------------------------------------------------------

PAST_ORDER_WINDOW = 20   # newest non-cancelled orders looked at
PAST_ORDER_LIMIT = 3     # usuals returned


def past_orders(session: Session, user: User) -> list[dict]:
    """The user's recurring baskets, for the Genie prompt ("your usual from ...?").

    Looks at the newest PAST_ORDER_WINDOW orders that were not cancelled and groups identical
    baskets (same restaurant, same dishes and quantities). Returns at most PAST_ORDER_LIMIT,
    most repeated first, ties broken by most recent. Only this user's own orders are read."""
    orders = session.scalars(
        select(Order).where(Order.user_id == user.id, Order.cancelled_at.is_(None))
        .order_by(Order.placed_at.desc()).limit(PAST_ORDER_WINDOW)
    ).all()
    groups: dict[tuple, dict] = {}
    for o in orders:  # newest first, so the first order seen for a basket is its latest
        key = (o.restaurant_id, tuple(sorted((i["dish_id"], i["quantity"]) for i in o.items)))
        if key in groups:
            groups[key]["times"] += 1
        else:
            groups[key] = {"restaurant_id": o.restaurant_id, "items": o.items, "times": 1, "rank": len(groups)}
    best = sorted(groups.values(), key=lambda x: (-x["times"], x["rank"]))[:PAST_ORDER_LIMIT]
    out = []
    for grp in best:
        restaurant = session.get(Restaurant, grp["restaurant_id"])
        out.append({
            "times": grp["times"],
            "restaurant": {"id": restaurant.id, "name": restaurant.name},
            "items": [{"dish_id": i["dish_id"], "name": i["name"], "quantity": i["quantity"]} for i in grp["items"]],
        })
    return out


# --- tracking and cancelling ---------------------------------------------------------

def _get_order(session: Session, user: User, order_id: str) -> Order:
    order = session.get(Order, order_id)
    # someone else's order is reported exactly like a missing one
    if order is None or order.user_id != user.id:
        raise ServiceError("NOT_FOUND", f"Order {order_id} not found.")
    return order


def _order_view(order: Order, restaurant: Restaurant, now: Optional[datetime] = None,
                payment: Optional[Payment] = None) -> dict:
    now = now or utcnow()
    return {
        "order_id": order.id,
        "status": order_status(order, now),
        "restaurant": {"id": restaurant.id, "name": restaurant.name},
        "items": order.items,
        "total": order.total,
        "eta_minutes_remaining": minutes_remaining(order, now),
        "placed_at": order.placed_at.isoformat() + "Z",
        "timeline": timeline(order),
        "payment": _payment_view(payment),
    }


def track_order(session: Session, user: User, order_id: str) -> dict:
    order = _get_order(session, user, order_id)
    return _order_view(order, session.get(Restaurant, order.restaurant_id), payment=session.get(Payment, order.id))


def cancel_order(session: Session, user: User, order_id: str) -> dict:
    order = _get_order(session, user, order_id)
    status = order_status(order, utcnow())
    if status == "CANCELLED":
        pass  # idempotent
    elif status not in CANCELLABLE:
        raise ServiceError(
            "CANNOT_CANCEL",
            f"The order is already {status} and can no longer be cancelled.",
            {"status": status},
        )
    else:
        order.cancelled_at = utcnow()
        payment = session.get(Payment, order.id)
        if payment is not None and payment.status == "PAID":   # simulated refund of a simulated payment
            payment.status, payment.refund_reference = "REFUNDED", "sim_ref_" + secrets.token_urlsafe(8)
        elif payment is not None and payment.status == "PAY_ON_DELIVERY":
            payment.status = "NOT_CHARGED"
        session.flush()
    return _order_view(order, session.get(Restaurant, order.restaurant_id), payment=session.get(Payment, order.id))


# --- reviews: written by users, shown by the REST API and the page, never given to the model ----------

MAX_COMMENT = 300
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def review_order(session: Session, user: User, order_id: str, rating: int, comment: str = "") -> dict:
    """One review per delivered order, by the order's owner. Someone else's order is reported as missing."""
    order = _get_order(session, user, order_id)
    if not isinstance(rating, int) or isinstance(rating, bool) or not 1 <= rating <= 5:
        raise ServiceError("INVALID_RATING", "The rating must be a whole number from 1 to 5.")
    status = order_status(order, utcnow())
    if status != "DELIVERED":
        raise ServiceError("REVIEW_NOT_ALLOWED", f"Only a delivered order can be reviewed; this one is {status}.",
                           {"status": status})
    if session.scalar(select(Review.id).where(Review.order_id == order.id)) is not None:
        raise ServiceError("ALREADY_REVIEWED", "This order already has a review.")
    text = " ".join(_CONTROL.sub(" ", comment or "").split())[:MAX_COMMENT]
    review = Review(id="rev_" + secrets.token_urlsafe(9), order_id=order.id, user_id=user.id,
                    restaurant_id=order.restaurant_id, rating=rating, comment=text, created_at=utcnow())
    session.add(review)
    session.flush()
    return {"review_id": review.id, "order_id": order.id, "restaurant_id": order.restaurant_id,
            "rating": rating, "comment": text}


def restaurant_reviews(session: Session, restaurant_id: str, limit: int = 20) -> dict:
    if session.get(Restaurant, restaurant_id) is None:
        raise ServiceError("NOT_FOUND", f"Restaurant {restaurant_id} not found.")
    count, avg = session.execute(
        select(func.count(Review.id), func.avg(Review.rating)).where(Review.restaurant_id == restaurant_id)).one()
    rows = session.scalars(select(Review).where(Review.restaurant_id == restaurant_id)
                           .order_by(Review.created_at.desc()).limit(max(1, min(limit, 50)))).all()
    return {"restaurant_id": restaurant_id, "count": count, "average": round(float(avg), 2) if count else None,
            "reviews": [{"rating": r.rating, "comment": r.comment, "created_at": r.created_at.isoformat() + "Z"}
                        for r in rows]}
