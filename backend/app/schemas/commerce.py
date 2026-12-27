"""Pydantic schemas for Twiggy Genie REST API and structured responses."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.constants import VALID_DIETS, normalize_allergen_list


DietType = Literal["veg", "nonveg", "jain", "eggetarian"]
class EvalTokenRequest(BaseModel):
    diet: DietType
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=2, max_length=60)
    budget: float = Field(gt=0, le=50000)

    @field_validator("allergens")
    @classmethod
    def _norm_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergen_list(v)


# ----------------- Auth & Profile -----------------

class RegisterRequest(BaseModel):
    email: EmailStr
    name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    default_budget: float = Field(default=500.0, gt=0, le=50000)
    default_city: str = Field(default="Bengaluru", min_length=2, max_length=60)

    @field_validator("allergens")
    @classmethod
    def _norm_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergen_list(v)

    @field_validator("diet")
    @classmethod
    def _valid_diet(cls, v: str) -> str:
        if v not in VALID_DIETS:
            raise ValueError(f"diet must be one of {sorted(VALID_DIETS)}")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class AddressCreate(BaseModel):
    label: str = Field(default="Home", min_length=1, max_length=60)
    line1: str = Field(min_length=4, max_length=255)
    city: str = Field(min_length=2, max_length=60)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    is_default: bool = True


class AddressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    label: str
    line1: str
    city: str
    lat: float | None = None
    lng: float | None = None
    is_default: bool
    created_at: datetime


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    name: str
    diet: str
    allergens: list[str]
    default_budget: float
    default_city: str
    created_at: datetime
    addresses: list[AddressOut] = Field(default_factory=list)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserOut


class ProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    diet: DietType | None = None
    allergens: list[str] | None = None
    default_budget: float | None = Field(default=None, gt=0, le=50000)
    default_city: str | None = Field(default=None, min_length=2, max_length=60)

    @field_validator("allergens")
    @classmethod
    def _norm_allergens(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        return normalize_allergen_list(v)


class TokenCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    expires_days: int | None = Field(default=90, ge=1, le=365)


class TokenOut(BaseModel):
    id: str
    name: str
    token_prefix: str
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime


class TokenCreatedResponse(TokenOut):
    token: str  # Shown ONCE on creation


# ----------------- Catalogue -----------------

class DishOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: float
    prep_minutes: int
    rating: float
    estimated_eta_minutes: int | None = None
    diet_compatible: bool = True
    allergen_safe: bool = True
    safety_warnings: list[str] = Field(default_factory=list)


class RestaurantOut(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    data_trust: str = "untrusted_external_data"
    injection_detected: bool = False
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    distance_km: float | None = None
    eta_minutes: int | None = None
    eta_source: str | None = None
    eta_warning: str | None = None
    matching_dish_count: int | None = None
    min_dish_price: float | None = None


class MenuResponse(BaseModel):
    restaurant: RestaurantOut
    dishes: list[DishOut]
    filtered_out_count: int = 0
    applied_filters: dict[str, Any] = Field(default_factory=dict)


# ----------------- Cart -----------------

class CartAddRequest(BaseModel):
    dish_id: str = Field(min_length=2, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)
    replace_cart: bool = False


class CartUpdateRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)


class CartItemOut(BaseModel):
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    prep_minutes: int
    quantity: int
    unit_price: float
    line_total: float


class CartOut(BaseModel):
    id: str
    user_id: str
    version: int
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None
    items: list[CartItemOut] = Field(default_factory=list)
    item_count: int = 0
    subtotal: float = 0.0
    delivery_fee: float = 0.0
    taxes: float = 0.0
    estimated_total: float = 0.0
    eta_minutes: int | None = None
    distance_km: float | None = None
    eta_source: str | None = None
    eta_warning: str | None = None
    budget_warning: str | None = None
    high_value_warning: str | None = None
    has_active_confirmation: bool = False
    active_confirmation_id: str | None = None
    updated_at: datetime


# ----------------- Orders -----------------

class PreviewOrderRequest(BaseModel):
    address_id: str | None = None
    max_budget: float | None = Field(default=None, gt=0)


class OrderPreviewOut(BaseModel):
    confirmation_id: str
    cart_version: int
    restaurant_id: str
    restaurant_name: str
    items: list[CartItemOut]
    subtotal: float
    delivery_fee: float
    taxes: float
    total_amount: float
    eta_minutes: int
    distance_km: float
    eta_source: str
    eta_warning: str | None = None
    address_snapshot: dict[str, Any]
    budget_check: dict[str, Any]
    requires_high_value_ack: bool
    high_value_warning: str | None = None
    expires_at: datetime
    message: str


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(min_length=4, max_length=64)
    confirm_high_value: bool = False


class OrderItemOut(BaseModel):
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: float
    line_total: float


class OrderEventOut(BaseModel):
    status: str
    note: str
    created_at: datetime


class OrderOut(BaseModel):
    id: str
    user_id: str
    restaurant_id: str
    restaurant_name: str
    status: str
    subtotal: float
    delivery_fee: float
    taxes: float
    total_amount: float
    eta_minutes: int
    distance_km: float
    eta_source: str
    address_snapshot: dict[str, Any]
    is_cancellable: bool
    items: list[OrderItemOut]
    events: list[OrderEventOut]
    placed_at: datetime
    status_updated_at: datetime
    cancelled_at: datetime | None = None
    cancel_reason: str | None = None


class CancelOrderRequest(BaseModel):
    reason: str = Field(default="Cancelled by customer", max_length=255)


# ----------------- Chat -----------------

class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None
