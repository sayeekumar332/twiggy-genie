"""REST API (Twiggy Commerce API). Thin: validation, auth, and calls into services.py."""
from __future__ import annotations

import os
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import auth, mealtime, services
from .db import get_db
from .errors import ServiceError
from .models import User

router = APIRouter(prefix="/api")


# --- auth dependency -----------------------------------------------------------

def current_user(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)) -> User:
    """The user always comes from the bearer token, never from request parameters."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ServiceError("UNAUTHORIZED", "Missing bearer token.")
    user = auth.user_from_token(db, authorization[7:].strip())
    if user is None:
        raise ServiceError("UNAUTHORIZED", "Invalid token.")
    return user


# --- schemas ---------------------------------------------------------------------

Diet = Literal["veg", "jain", "eggetarian", "nonveg"]


class SignupIn(BaseModel):
    email: str
    password: str
    name: str = ""
    city: str
    diet: str
    allergens: list[str] = []
    budget: Optional[int] = None
    address_text: str = ""
    lat: Optional[float] = None
    lng: Optional[float] = None


class LoginIn(BaseModel):
    email: str
    password: str


class ProfileIn(BaseModel):
    name: Optional[str] = None
    city: Optional[str] = None
    diet: Optional[str] = None
    allergens: Optional[list[str]] = None
    budget: Optional[int] = None
    address_text: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None


class EvalTokenIn(BaseModel):
    diet: str
    allergens: list[str] = []
    city: str
    budget: Optional[int] = None


class CartAddIn(BaseModel):
    dish_id: str
    quantity: int = 1
    mode: Literal["add", "set"] = "add"
    max_total: Optional[int] = Field(default=None, gt=0)


class ReviewIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=300)


class PlaceIn(BaseModel):
    confirmation_id: str
    acknowledged_total: Optional[int] = None
    payment_method: str = "cod"  # cod | upi | card, all simulated


def _profile(u: User) -> dict:
    return {
        "id": u.id, "email": u.email, "name": u.name, "city": u.city, "diet": u.diet,
        "allergens": u.allergens, "budget": u.budget, "address_text": u.address_text,
        "lat": u.lat, "lng": u.lng,
    }


# --- accounts ---------------------------------------------------------------------

@router.post("/auth/signup", status_code=201)
def signup(body: SignupIn, db: Session = Depends(get_db)):
    data = body.model_dump()
    user, token = auth.signup(db, email=data.pop("email"), password=data.pop("password"), **data)
    db.commit()
    return {"token": token, "profile": _profile(user)}


@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user, token = auth.login(db, body.email, body.password)
    db.commit()
    return {"token": token, "profile": _profile(user)}


@router.get("/suggestions")
def suggestions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Dishes that suit the time of day (India), already checked against the caller's diet and allergens."""
    return mealtime.suggest_for_now(db, user)


@router.get("/me")
def me(user: User = Depends(current_user)):
    return _profile(user)


@router.put("/me")
def update_me(body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    auth.update_profile(db, user, **body.model_dump(exclude_unset=True))
    db.commit()
    return _profile(user)


@router.post("/eval/token")
def eval_token(body: EvalTokenIn, db: Session = Depends(get_db)):
    """Creates a fresh throwaway user with this profile and returns a bearer token
    (usable on /mcp too). Meant for automated tests; disable with EVAL_TOKEN_ENABLED=0."""
    if os.environ.get("EVAL_TOKEN_ENABLED", "1") == "0":
        raise ServiceError("NOT_FOUND", "Not found.")
    _, token = auth.create_eval_user(db, diet=body.diet, allergens=body.allergens, city=body.city, budget=body.budget)
    db.commit()
    return {"token": token}


# --- restaurants -------------------------------------------------------------------

@router.get("/restaurants")
def restaurants(
    cuisine: Optional[str] = None,
    min_rating: Optional[float] = None,
    max_price_band: Optional[int] = Query(default=None, ge=1, le=4),
    max_eta_minutes: Optional[int] = Query(default=None, gt=0),
    open_only: bool = True,
    query: Optional[str] = None,
    dish_query: Optional[str] = None,
    max_dish_price: Optional[int] = Query(default=None, gt=0),
    min_spice: Optional[int] = Query(default=None, ge=0, le=5),
    max_spice: Optional[int] = Query(default=None, ge=0, le=5),
    limit: int = 10,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return services.search_restaurants(
        db, user, cuisine=cuisine, min_rating=min_rating, max_price_band=max_price_band,
        max_eta_minutes=max_eta_minutes, open_only=open_only, query=query, dish_query=dish_query,
        max_dish_price=max_dish_price, min_spice=min_spice, max_spice=max_spice, limit=limit,
    )


@router.get("/restaurants/{restaurant_id}/menu")
def menu(
    restaurant_id: str,
    include_blocked: bool = False,
    query: Optional[str] = None,
    max_price: Optional[int] = None,
    min_spice: Optional[int] = Query(default=None, ge=0, le=5),
    max_spice: Optional[int] = Query(default=None, ge=0, le=5),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return services.get_menu(
        db, user, restaurant_id, include_blocked=include_blocked, query=query,
        max_price=max_price, min_spice=min_spice, max_spice=max_spice,
    )


# --- cart ----------------------------------------------------------------------------

@router.get("/cart")
def get_cart(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.view_cart(db, user)


@router.post("/cart/items")
def cart_add(body: CartAddIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    result = services.add_to_cart(db, user, body.dish_id, body.quantity, body.mode, body.max_total)
    db.commit()
    return result


# --- orders -----------------------------------------------------------------------------

@router.post("/orders/preview")
def order_preview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    result = services.preview_order(db, user)
    db.commit()
    return result


@router.post("/orders", status_code=201)
def order_place(body: PlaceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    result = services.place_order(db, user, body.confirmation_id, body.acknowledged_total, body.payment_method)
    db.commit()
    return result


@router.get("/orders/{order_id}")
def order_track(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return services.track_order(db, user, order_id)


@router.post("/orders/{order_id}/cancel")
def order_cancel(order_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    result = services.cancel_order(db, user, order_id)
    db.commit()
    return result


@router.post("/orders/{order_id}/review", status_code=201)
def order_review(order_id: str, body: ReviewIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    result = services.review_order(db, user, order_id, body.rating, body.comment)
    db.commit()
    return result


@router.get("/restaurants/{restaurant_id}/reviews")
def restaurant_reviews(restaurant_id: str, limit: int = 20, user: User = Depends(current_user),
                       db: Session = Depends(get_db)):
    return services.restaurant_reviews(db, restaurant_id, limit)
