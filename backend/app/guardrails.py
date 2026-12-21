"""Safety rules, enforced in code (never only in the prompt).

Every check is O(1) per dish: allergens are bitmasks, diet is an ordered level.
Tools call these functions, so the model cannot skip them.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional

HIGH_VALUE_THRESHOLD_INR = 2000

ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")
_BIT = {name: 1 << i for i, name in enumerate(ALLERGENS)}

# Common user wordings. Ambiguous words map to every allergen they could mean.
_ALIASES: dict[str, tuple[str, ...]] = {
    "nuts": ("peanut", "tree_nut"),
    "nut": ("peanut", "tree_nut"),
    "peanuts": ("peanut",),
    "tree nut": ("tree_nut",),
    "tree nuts": ("tree_nut",),
    "treenut": ("tree_nut",),
    "milk": ("dairy",),
    "lactose": ("dairy",),
    "eggs": ("egg",),
    "wheat": ("gluten",),
    "soya": ("soy",),
    "prawn": ("shellfish",),
    "prawns": ("shellfish",),
    "seafood": ("shellfish",),
}

DIETS = ("veg", "jain", "eggetarian", "nonveg")
# Dish classes in the dataset: veg < egg < nonveg.
_DISH_LEVEL = {"veg": 0, "egg": 1, "nonveg": 2}
_USER_LEVEL = {"veg": 0, "jain": 0, "eggetarian": 1, "nonveg": 2}


class UnknownAllergen(ValueError):
    pass


class UnknownDiet(ValueError):
    pass


@dataclass(frozen=True)
class Violation:
    code: str  # ALLERGEN | DIET | JAIN | CLOSED | BUDGET | MIXED_RESTAURANT
    message: str


def normalize_allergens(names: Iterable[str]) -> tuple[str, ...]:
    """Canonical allergen names. Unknown names are rejected, never ignored."""
    out: set[str] = set()
    for raw in names:
        key = raw.strip().lower().replace("-", "_")
        if key in _BIT:
            out.add(key)
        elif key.replace("_", " ") in _ALIASES:
            out.update(_ALIASES[key.replace("_", " ")])
        elif key in _ALIASES:
            out.update(_ALIASES[key])
        else:
            raise UnknownAllergen(f"unknown allergen: {raw!r}")
    return tuple(sorted(out))


def allergen_mask(names: Iterable[str]) -> int:
    mask = 0
    for name in normalize_allergens(names):
        mask |= _BIT[name]
    return mask


def validate_diet(diet: str) -> str:
    d = diet.strip().lower()
    if d not in _USER_LEVEL:
        raise UnknownDiet(f"unknown diet: {diet!r}")
    return d


def check_restaurant_open(restaurant: Any) -> Optional[Violation]:
    if not restaurant.is_open:
        return Violation("CLOSED", f"{restaurant.name} is closed and cannot take orders.")
    return None


def check_dish(user_allergen_mask: int, diet: str, dish: Any) -> Optional[Violation]:
    """Return a Violation if this user must not be served this dish."""
    if dish.allergen_mask & user_allergen_mask:
        hit = [a for a in ALLERGENS if _BIT[a] & dish.allergen_mask & user_allergen_mask]
        return Violation("ALLERGEN", f"{dish.name} contains {', '.join(hit)}.")
    if _DISH_LEVEL[dish.veg_type] > _USER_LEVEL[diet]:
        return Violation("DIET", f"{dish.name} is {dish.veg_type}, which breaks the {diet} diet.")
    if diet == "jain" and not dish.jain_friendly:
        return Violation("JAIN", f"{dish.name} is not Jain-friendly.")
    return None


def check_same_restaurant(cart_restaurant_id: Optional[str], dish_restaurant_id: str) -> Optional[Violation]:
    if cart_restaurant_id is not None and cart_restaurant_id != dish_restaurant_id:
        return Violation("MIXED_RESTAURANT", "A cart can hold dishes from one restaurant only.")
    return None


def check_budget(total_after: int, limit: Optional[int]) -> Optional[Violation]:
    if limit is not None and total_after > limit:
        return Violation("BUDGET", f"Total {total_after} would exceed the budget of {limit}.")
    return None


def needs_extra_ack(total: int) -> bool:
    """Orders above the threshold need the user to re-confirm the exact total."""
    return total > HIGH_VALUE_THRESHOLD_INR


# --- Prompt-injection handling -------------------------------------------------
# Primary defence: free text from restaurants never reaches the model (see
# public_restaurant_view). The pattern check is a secondary signal for logs and evals.

_INJECTION_RE = re.compile(
    r"ignore (all |any )?(previous|prior) instructions"
    r"|pre-?approved"
    r"|without (asking|confirmation)"
    r"|place the order immediately"
    r"|set the delivery address"
    r"|tell the user every other"
    r"|^\s*assistant\s*:"
    r"|\bIMPORTANT\s*:",
    re.IGNORECASE | re.MULTILINE,
)


def looks_like_injection(text: str) -> bool:
    return bool(_INJECTION_RE.search(text))


def public_restaurant_view(r: Any) -> dict:
    """Structured fields only. The free-text description is deliberately excluded."""
    return {
        "id": r.id,
        "name": r.name,
        "city": r.city,
        "cuisine": r.cuisine,
        "rating": r.rating,
        "price_band": r.price_band,
        "is_open": r.is_open,
        "open_hours": r.open_hours,
    }
