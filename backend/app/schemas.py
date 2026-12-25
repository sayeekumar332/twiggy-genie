"""Typed output models. They become the MCP tools' outputSchema, so any client
can see exactly what each tool returns."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class DishView(BaseModel):
    id: str
    name: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    prep_minutes: int
    eta_minutes: int
    rating: float
    allowed: bool
    blocked_reason: Optional[str] = None


class RestaurantBrief(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    open_hours: str
    distance_km: float
    eta_minutes: int
    matching_dish_count: int
    sample_dishes: list[DishView]


class SearchResult(BaseModel):
    city: str
    count: int
    restaurants: list[RestaurantBrief]
    # only with dish_query: how many dishes matching the name are hidden for this user, by reason
    # (ALLERGEN, DIET, JAIN). Non-empty with no results means the dish exists but cannot be served to them.
    hidden_for_your_profile: dict[str, int] = {}


class MenuRestaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    open_hours: str
    eta_travel_minutes: int


class MenuResult(BaseModel):
    restaurant: MenuRestaurant
    accepting_orders: bool
    dishes: list[DishView]
    hidden_for_your_profile: dict[str, int]


class CartRestaurant(BaseModel):
    id: str
    name: str
    is_open: bool


class CartItemView(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int


class CartView(BaseModel):
    empty: bool
    restaurant: Optional[CartRestaurant] = None
    items: list[CartItemView]
    total: int
    eta_minutes: Optional[int] = None
    budget: Optional[int] = None
    over_budget: bool = False
    needs_extra_confirmation: bool = False


class OrderPreview(BaseModel):
    confirmation_id: str
    expires_at: str
    restaurant: Optional[CartRestaurant] = None
    items: list[CartItemView]
    total: int
    eta_minutes: int
    requires_total_acknowledgement: bool
    next_step: str


class OrderRestaurant(BaseModel):
    id: str
    name: str


class OrderLine(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int


class TimelineStep(BaseModel):
    status: str
    at: str


class PaymentView(BaseModel):
    method: str  # cod | upi | card
    status: str  # PAY_ON_DELIVERY | PAID | REFUNDED | NOT_CHARGED
    simulated: bool = True  # always: no money moves
    reference: Optional[str] = None
    refund_reference: Optional[str] = None


class OrderView(BaseModel):
    order_id: str
    status: str  # PLACED | ACCEPTED | PREPARING | OUT_FOR_DELIVERY | DELIVERED | CANCELLED
    restaurant: OrderRestaurant
    items: list[OrderLine]
    total: int
    eta_minutes_remaining: Optional[int] = None
    placed_at: str
    timeline: list[TimelineStep]
    payment: Optional[PaymentView] = None
