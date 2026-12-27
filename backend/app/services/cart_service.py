"""Per-user cart management with strict guardrails and confirmation invalidation."""

from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.exceptions import ConflictError, NotFoundError
from app.core.security import ensure_utc, utcnow
from app.models import Cart, CartItem, Dish, OrderConfirmation, Restaurant, User
from app.schemas.commerce import CartItemOut, CartOut
from app.services.eta import calculate_eta, compute_bill, resolve_delivery_point
from app.services.guardrails import enforce_dish_safety


def get_or_create_cart(db: Session, user_id: str) -> Cart:
    cart = (
        db.query(Cart)
        .options(joinedload(Cart.items).joinedload(CartItem.dish), joinedload(Cart.restaurant))
        .filter(Cart.user_id == user_id)
        .first()
    )
    if cart is None:
        cart = Cart(user_id=user_id, version=1)
        db.add(cart)
        db.commit()
        cart = (
            db.query(Cart)
            .options(joinedload(Cart.items).joinedload(CartItem.dish), joinedload(Cart.restaurant))
            .filter(Cart.user_id == user_id)
            .one()
        )
    return cart


def compute_cart_hash(cart: Cart, address_snapshot: dict, delivery_fee: float, taxes: float, total: float) -> str:
    canonical = {
        "restaurant_id": cart.restaurant_id,
        "items": sorted(
            [
                {
                    "dish_id": item.dish_id,
                    "qty": item.quantity,
                    "unit_price": round(float(item.unit_price), 2),
                }
                for item in cart.items
            ],
            key=lambda x: x["dish_id"],
        ),
        "address": {
            "address_id": address_snapshot.get("address_id"),
            "lat": round(float(address_snapshot.get("lat", 0.0)), 5),
            "lng": round(float(address_snapshot.get("lng", 0.0)), 5),
            "line1": address_snapshot.get("line1"),
        },
        "delivery_fee": round(float(delivery_fee), 2),
        "taxes": round(float(taxes), 2),
        "total": round(float(total), 2),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def invalidate_active_confirmations(db: Session, user_id: str, *, reason: str = "cart_changed") -> int:
    now = utcnow()
    rows = (
        db.query(OrderConfirmation)
        .filter(
            OrderConfirmation.user_id == user_id,
            OrderConfirmation.consumed_at.is_(None),
            OrderConfirmation.invalidated_at.is_(None),
        )
        .all()
    )
    for row in rows:
        row.invalidated_at = now
    if rows:
        db.commit()
    return len(rows)


def _bump_cart_and_invalidate(db: Session, cart: Cart, user_id: str) -> None:
    cart.version = (cart.version or 1) + 1
    cart.updated_at = utcnow()
    now = utcnow()
    rows = (
        db.query(OrderConfirmation)
        .filter(
            OrderConfirmation.user_id == user_id,
            OrderConfirmation.cart_id == cart.id,
            OrderConfirmation.consumed_at.is_(None),
            OrderConfirmation.invalidated_at.is_(None),
        )
        .all()
    )
    for row in rows:
        row.invalidated_at = now


def build_cart_out(db: Session, user: User, cart: Cart) -> CartOut:
    settings = get_settings()
    items_out: list[CartItemOut] = []
    subtotal = 0.0
    max_prep = 0

    for item in sorted(cart.items, key=lambda x: x.created_at):
        dish = item.dish
        line_total = round(float(item.unit_price) * item.quantity, 2)
        subtotal += line_total
        max_prep = max(max_prep, int(dish.prep_minutes))
        items_out.append(
            CartItemOut(
                dish_id=dish.id,
                dish_name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=list(dish.allergens or []),
                prep_minutes=dish.prep_minutes,
                quantity=item.quantity,
                unit_price=round(float(item.unit_price), 2),
                line_total=line_total,
            )
        )

    delivery_fee, taxes, total = compute_bill(subtotal)
    eta_minutes = None
    distance_km = None
    eta_source = None
    eta_warning = None

    if cart.restaurant is not None and items_out:
        point = resolve_delivery_point(user, city_override=cart.restaurant.city)
        eta_minutes, distance_km = calculate_eta(max_prep, cart.restaurant.lat, cart.restaurant.lng, point)
        eta_source = point.eta_source
        eta_warning = point.eta_warning

    budget_warning = None
    if total > 0 and user.default_budget and total > user.default_budget:
        budget_warning = (
            f"Estimated total ₹{total:.2f} exceeds your default budget of ₹{user.default_budget:.2f} "
            f"(by ₹{total - user.default_budget:.2f})."
        )

    high_value_warning = None
    if total > settings.high_value_threshold_inr:
        high_value_warning = (
            f"High-value order: total ₹{total:.2f} exceeds ₹{settings.high_value_threshold_inr:.0f}. "
            "Explicit double-confirmation is required before placing this order."
        )

    active_conf = (
        db.query(OrderConfirmation)
        .filter(
            OrderConfirmation.user_id == user.id,
            OrderConfirmation.cart_id == cart.id,
            OrderConfirmation.cart_version == cart.version,
            OrderConfirmation.consumed_at.is_(None),
            OrderConfirmation.invalidated_at.is_(None),
        )
        .order_by(OrderConfirmation.created_at.desc())
        .first()
    )
    active_conf_id = None
    if active_conf and ensure_utc(active_conf.expires_at) > utcnow():
        active_conf_id = active_conf.id

    return CartOut(
        id=cart.id,
        user_id=user.id,
        version=cart.version,
        restaurant_id=cart.restaurant_id if items_out else None,
        restaurant_name=cart.restaurant.name if (cart.restaurant and items_out) else None,
        restaurant_is_open=cart.restaurant.is_open if (cart.restaurant and items_out) else None,
        items=items_out,
        item_count=sum(i.quantity for i in items_out),
        subtotal=round(subtotal, 2),
        delivery_fee=delivery_fee,
        taxes=taxes,
        estimated_total=total,
        eta_minutes=eta_minutes,
        distance_km=distance_km,
        eta_source=eta_source,
        eta_warning=eta_warning,
        budget_warning=budget_warning,
        high_value_warning=high_value_warning,
        has_active_confirmation=active_conf_id is not None,
        active_confirmation_id=active_conf_id,
        updated_at=cart.updated_at,
    )


def view_cart(db: Session, user: User) -> CartOut:
    cart = get_or_create_cart(db, user.id)
    return build_cart_out(db, user, cart)


def add_to_cart(
    db: Session,
    user: User,
    *,
    dish_id: str,
    quantity: int = 1,
    replace_cart: bool = False,
) -> CartOut:
    if quantity < 1 or quantity > 50:
        raise ConflictError("Quantity must be between 1 and 50.", code="INVALID_QUANTITY")

    dish = (
        db.query(Dish)
        .options(joinedload(Dish.restaurant))
        .filter(Dish.id == dish_id.upper())
        .first()
    )
    if not dish:
        raise NotFoundError(f"Dish '{dish_id}' not found.", code="DISH_NOT_FOUND")
    restaurant: Restaurant = dish.restaurant

    # Enforce strict server-side guardrails BEFORE touching cart
    enforce_dish_safety(db, user, dish, restaurant, action="cart.add_to_cart")

    cart = get_or_create_cart(db, user.id)

    if cart.items and cart.restaurant_id and cart.restaurant_id != restaurant.id:
        if not replace_cart:
            raise ConflictError(
                f"Your cart currently has items from {cart.restaurant.name if cart.restaurant else cart.restaurant_id}. "
                "Clear your cart or pass replace_cart=true to start a new cart from "
                f"{restaurant.name}.",
                code="DIFFERENT_RESTAURANT",
                details={
                    "current_restaurant_id": cart.restaurant_id,
                    "requested_restaurant_id": restaurant.id,
                },
            )
        for existing in list(cart.items):
            db.delete(existing)
        db.flush()

    cart.restaurant_id = restaurant.id
    existing_item = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing_item:
        new_qty = existing_item.quantity + quantity
        if new_qty > 50:
            raise ConflictError("Maximum quantity per dish is 50.", code="INVALID_QUANTITY")
        existing_item.quantity = new_qty
        existing_item.unit_price = dish.price
    else:
        db.add(
            CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=quantity,
                unit_price=dish.price,
            )
        )

    _bump_cart_and_invalidate(db, cart, user.id)
    db.commit()
    return view_cart(db, user)


def update_cart_item(db: Session, user: User, *, dish_id: str, quantity: int) -> CartOut:
    cart = get_or_create_cart(db, user.id)
    target = next((i for i in cart.items if i.dish_id == dish_id.upper()), None)
    if not target:
        raise NotFoundError(f"Dish '{dish_id}' is not in your cart.", code="CART_ITEM_NOT_FOUND")

    if quantity <= 0:
        db.delete(target)
        db.flush()
        remaining = db.query(CartItem).filter(CartItem.cart_id == cart.id).count()
        if remaining == 0:
            cart.restaurant_id = None
    else:
        if quantity > 50:
            raise ConflictError("Maximum quantity per dish is 50.", code="INVALID_QUANTITY")
        target.quantity = quantity

    _bump_cart_and_invalidate(db, cart, user.id)
    db.commit()
    return view_cart(db, user)


def remove_from_cart(db: Session, user: User, *, dish_id: str) -> CartOut:
    return update_cart_item(db, user, dish_id=dish_id, quantity=0)


def clear_cart(db: Session, user: User) -> CartOut:
    cart = get_or_create_cart(db, user.id)
    for item in list(cart.items):
        db.delete(item)
    cart.restaurant_id = None
    _bump_cart_and_invalidate(db, cart, user.id)
    db.commit()
    return view_cart(db, user)
