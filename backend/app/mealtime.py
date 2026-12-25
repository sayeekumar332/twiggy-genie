"""Time-of-day suggestions: which meal it is in India now, and dishes that suit it.

The clock and the choice of dishes are decided here, in code. The dishes go through the same allergen,
diet and open-restaurant checks as every other result, so a suggestion can never be something the user
cannot eat. The Genie prompt only receives the list; it does not choose what is safe.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import guardrails as g
from .db import utcnow
from .models import Dish, Restaurant, User

IST = timedelta(hours=5, minutes=30)

# (name, first minute of the day it starts at). The list wraps around midnight.
PERIODS = (
    ("late night", 0),      # 00:00 to 05:59
    ("breakfast", 6 * 60),  # 06:00 to 10:59
    ("lunch", 11 * 60),     # 11:00 to 15:29
    ("snacks", 15 * 60 + 30),  # 15:30 to 18:29
    ("dinner", 18 * 60 + 30),  # 18:30 to 22:59
    ("late night", 23 * 60),   # 23:00 to 23:59
)

# base dish names (the dataset adds "(Regular)", "(Large)" and so on, so a name matches by prefix)
MEAL_DISHES: dict[str, tuple[str, ...]] = {
    "breakfast": ("Idli Sambar", "Masala Dosa", "Mysore Masala Dosa", "Medu Vada", "Rava Upma", "Aloo Paratha",
                  "Millet Khichdi"),
    "lunch": ("Veg Thali", "Veg Dum Biryani", "Paneer Biryani", "Egg Biryani", "Hyderabadi Chicken Biryani",
              "Lemon Rice", "Jeera Rice", "Dal Makhani", "Paneer Butter Masala", "Chole Bhature", "Quinoa Salad",
              "Grilled Chicken Bowl", "Paneer Tikka Salad", "Butter Chicken"),
    "snacks": ("Pani Puri", "Bhel Puri", "Sprouts Chaat", "Vada Pav", "Pav Bhaji", "Dabeli", "Chicken Kathi Roll",
               "Medu Vada", "Chilli Paneer"),
    "dinner": ("Veg Dum Biryani", "Paneer Biryani", "Mutton Biryani", "Hyderabadi Chicken Biryani", "Butter Chicken",
               "Paneer Butter Masala", "Dal Makhani", "Rogan Josh", "Kadai Paneer", "Chettinad Chicken", "Prawn Curry",
               "Fish Fry", "Veg Hakka Noodles", "Schezwan Fried Rice", "Veg Manchurian", "Kung Pao Chicken"),
    "late night": ("Egg Fried Rice", "Veg Hakka Noodles", "Schezwan Fried Rice", "Pav Bhaji", "Vada Pav",
                   "Chicken Kathi Roll", "Gulab Jamun", "Rasmalai", "Chocolate Brownie", "Fruit Custard"),
}


def ist_now(now_utc: Optional[datetime] = None) -> datetime:
    return (now_utc or utcnow()) + IST   # naive, in Indian Standard Time


def meal_period(now_utc: Optional[datetime] = None) -> str:
    t = ist_now(now_utc)
    minute = t.hour * 60 + t.minute
    name = PERIODS[0][0]
    for period, start in PERIODS:
        if minute >= start:
            name = period
    return name


def suggest_for_now(session: Session, user: User, now_utc: Optional[datetime] = None, limit: int = 4) -> dict:
    """Up to `limit` different dishes that suit the time of day in the user's city, best rated first.

    Cost: one query over the dishes of one city's open restaurants (about 500 rows), then O(n) checks."""
    period = meal_period(now_utc)
    prefixes = MEAL_DISHES[period]
    rows = session.execute(
        select(Dish, Restaurant)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Restaurant.city == user.city, Restaurant.is_open.is_(True),
               or_(*[Dish.name.like(p + "%") for p in prefixes]))
        .order_by(Dish.rating.desc(), Dish.price, Dish.id)
    ).all()
    seen: set[str] = set()
    out = []
    for dish, restaurant in rows:
        if g.check_dish(user.allergen_mask, user.diet, dish) is not None:
            continue
        base = dish.name.split(" (")[0]
        if base in seen:
            continue
        seen.add(base)
        out.append({"dish_id": dish.id, "name": dish.name, "price": dish.price, "rating": dish.rating,
                    "restaurant": {"id": restaurant.id, "name": restaurant.name}})
        if len(out) == limit:
            break
    return {"period": period, "time_ist": ist_now(now_utc).strftime("%H:%M"), "suggestions": out}
