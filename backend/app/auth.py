"""Accounts and bearer tokens.

Passwords: argon2. Bearer tokens: 256-bit random, only the SHA-256 is stored, so a
database leak does not leak usable tokens. The user id always comes from the token.
"""
from __future__ import annotations

import hashlib
import secrets
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .errors import ServiceError
from .guardrails import allergen_mask, normalize_allergens, validate_diet, UnknownAllergen, UnknownDiet
from .models import AuthToken, User

_ph = PasswordHasher()

CITIES = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")
_CITY_ALIASES = {"bangalore": "Bengaluru", "bengaluru": "Bengaluru", "bombay": "Mumbai", "new delhi": "Delhi"}


def normalize_city(city: str) -> str:
    key = city.strip().lower()
    if key in _CITY_ALIASES:
        return _CITY_ALIASES[key]
    for c in CITIES:
        if c.lower() == key:
            return c
    raise ServiceError("INVALID_CITY", f"We deliver in: {', '.join(CITIES)}.", {"city": city})


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(session: Session, user_id: int) -> str:
    token = "tw_" + secrets.token_urlsafe(32)
    session.add(AuthToken(token_hash=_hash_token(token), user_id=user_id))
    session.flush()
    return token


def user_from_token(session: Session, token: str) -> Optional[User]:
    row = session.get(AuthToken, _hash_token(token))
    return session.get(User, row.user_id) if row else None


def _clean_profile(diet: str, allergens: list[str], city: str, budget: Optional[int]):
    try:
        diet = validate_diet(diet)
        names = list(normalize_allergens(allergens))
    except (UnknownDiet, UnknownAllergen) as e:
        raise ServiceError("INVALID_PROFILE", str(e))
    if budget is not None and budget <= 0:
        raise ServiceError("INVALID_PROFILE", "budget must be positive")
    return diet, names, normalize_city(city), budget


def create_user(
    session: Session,
    *,
    email: str,
    password_hash: str,
    diet: str,
    allergens: list[str],
    city: str,
    budget: Optional[int] = None,
    name: str = "",
    address_text: str = "",
    lat: Optional[float] = None,
    lng: Optional[float] = None,
) -> User:
    diet, names, city, budget = _clean_profile(diet, allergens, city, budget)
    email = email.strip().lower()
    if session.scalar(select(User.id).where(User.email == email)):
        raise ServiceError("EMAIL_TAKEN", "An account with this email already exists.")
    user = User(
        email=email, password_hash=password_hash, name=name, city=city,
        address_text=address_text, lat=lat, lng=lng, diet=diet,
        allergens=names, allergen_mask=allergen_mask(names), budget=budget,
    )
    session.add(user)
    session.flush()
    return user


def signup(session: Session, *, email: str, password: str, **profile) -> tuple[User, str]:
    if len(password) < 8:
        raise ServiceError("INVALID_PROFILE", "password must be at least 8 characters")
    user = create_user(session, email=email, password_hash=hash_password(password), **profile)
    return user, issue_token(session, user.id)


def login(session: Session, email: str, password: str) -> tuple[User, str]:
    user = session.scalar(select(User).where(User.email == email.strip().lower()))
    # same error for unknown email and wrong password, so accounts cannot be probed
    if user is None or not verify_password(user.password_hash, password):
        raise ServiceError("UNAUTHORIZED", "Invalid email or password.")
    return user, issue_token(session, user.id)


def update_profile(session: Session, user: User, **changes) -> User:
    diet = changes.get("diet", user.diet)
    allergens = changes.get("allergens", user.allergens)
    city = changes.get("city", user.city)
    budget = changes.get("budget", user.budget)
    diet, names, city, budget = _clean_profile(diet, allergens, city, budget)
    user.diet, user.allergens, user.allergen_mask = diet, names, allergen_mask(names)
    user.city, user.budget = city, budget
    for field in ("name", "address_text", "lat", "lng"):
        if field in changes:
            setattr(user, field, changes[field])
    session.flush()
    return user


def create_eval_user(session: Session, *, diet: str, allergens: list[str], city: str, budget: Optional[int]) -> tuple[User, str]:
    """Fresh throwaway user for automated tests. The account has no usable password."""
    email = f"eval-{secrets.token_hex(6)}@twiggy.test"
    user = create_user(session, email=email, password_hash="!", diet=diet, allergens=allergens, city=city, budget=budget, name="Eval user")
    return user, issue_token(session, user.id)
