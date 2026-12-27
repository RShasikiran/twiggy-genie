"""Haversine distance and delivery ETA calculator with explicit city-centre fallback."""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.core.constants import (
    CITY_CENTRE_COORDS,
    DELIVERY_FEE_FLAT_INR,
    DELIVERY_PICKUP_BUFFER_MINUTES,
    DELIVERY_SPEED_KMPH,
    FREE_DELIVERY_THRESHOLD_INR,
    GST_RATE,
    MIN_TRAVEL_MINUTES,
)
from app.models import Address, Restaurant, User


@dataclass(frozen=True)
class DeliveryPoint:
    lat: float
    lng: float
    eta_source: str  # "user_address" | "city_centre_fallback"
    eta_warning: str | None
    address_snapshot: dict


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    earth_radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)

    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return round(earth_radius_km * c, 2)


def travel_minutes_for_distance(distance_km: float) -> int:
    raw = (distance_km / DELIVERY_SPEED_KMPH) * 60.0 + DELIVERY_PICKUP_BUFFER_MINUTES
    return max(MIN_TRAVEL_MINUTES, int(math.ceil(raw)))


def calculate_eta(prep_minutes: int, restaurant_lat: float, restaurant_lng: float, point: DeliveryPoint) -> tuple[int, float]:
    distance_km = haversine_km(restaurant_lat, restaurant_lng, point.lat, point.lng)
    travel_min = travel_minutes_for_distance(distance_km)
    return int(prep_minutes) + travel_min, distance_km


def resolve_delivery_point(
    user: User | None,
    address: Address | None = None,
    city_override: str | None = None,
) -> DeliveryPoint:
    """Resolve user delivery coordinates; NEVER silently disguise city-centre fallback as an exact address."""
    chosen: Address | None = address
    if chosen is None and user is not None:
        # Prefer default address with coordinates, else any address with coordinates, else default
        if user.addresses:
            default_with_coords = [a for a in user.addresses if a.is_default and a.lat is not None and a.lng is not None]
            any_with_coords = [a for a in user.addresses if a.lat is not None and a.lng is not None]
            defaults = [a for a in user.addresses if a.is_default]
            if default_with_coords:
                chosen = default_with_coords[0]
            elif any_with_coords:
                chosen = any_with_coords[0]
            elif defaults:
                chosen = defaults[0]
            else:
                chosen = user.addresses[0]

    if chosen is not None and chosen.lat is not None and chosen.lng is not None:
        return DeliveryPoint(
            lat=float(chosen.lat),
            lng=float(chosen.lng),
            eta_source="user_address",
            eta_warning=None,
            address_snapshot={
                "address_id": chosen.id,
                "label": chosen.label,
                "line1": chosen.line1,
                "city": chosen.city,
                "lat": float(chosen.lat),
                "lng": float(chosen.lng),
                "coordinate_source": "saved_user_address",
            },
        )

    fallback_city = (
        (chosen.city if chosen else None)
        or city_override
        or (user.default_city if user else None)
        or "Bengaluru"
    )
    coords = CITY_CENTRE_COORDS.get(fallback_city.strip().lower(), CITY_CENTRE_COORDS["bengaluru"])
    label = chosen.label if chosen else f"{fallback_city} city centre (fallback)"
    line1 = chosen.line1 if chosen else f"{fallback_city} City Centre (approximate — no exact address saved)"

    return DeliveryPoint(
        lat=coords[0],
        lng=coords[1],
        eta_source="city_centre_fallback",
        eta_warning=(
            f"ETA estimated from {fallback_city} city centre because no delivery address "
            "with GPS coordinates is saved. Add a delivery address for an exact estimate."
        ),
        address_snapshot={
            "address_id": chosen.id if chosen else None,
            "label": label,
            "line1": line1,
            "city": fallback_city,
            "lat": coords[0],
            "lng": coords[1],
            "coordinate_source": "city_centre_fallback",
        },
    )


def compute_bill(subtotal: float) -> tuple[float, float, float]:
    """Return (delivery_fee, taxes, total_amount) rounded to 2 decimal places."""
    sub = round(float(subtotal), 2)
    if sub <= 0:
        return 0.0, 0.0, 0.0
    delivery_fee = 0.0 if sub >= FREE_DELIVERY_THRESHOLD_INR else DELIVERY_FEE_FLAT_INR
    taxes = round(sub * GST_RATE, 2)
    total = round(sub + delivery_fee + taxes, 2)
    return round(delivery_fee, 2), taxes, total


def restaurant_eta(restaurant: Restaurant, point: DeliveryPoint, prep_minutes: int | None = None) -> tuple[int, float]:
    base_prep = prep_minutes
    if base_prep is None:
        if restaurant.dishes:
            base_prep = min(d.prep_minutes for d in restaurant.dishes)
        else:
            base_prep = 20
    return calculate_eta(base_prep, restaurant.lat, restaurant.lng, point)
