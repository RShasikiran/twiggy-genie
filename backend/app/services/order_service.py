"""Order preview (confirmation ID), placement, tracking, cancellation, and lifecycle simulation."""

from __future__ import annotations

import secrets
from datetime import timedelta

from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.constants import CANCELLABLE_STATES, ORDER_STAGES, TERMINAL_STATES
from app.core.exceptions import ConflictError, GuardrailError, NotFoundError
from app.core.security import ensure_utc, utcnow
from app.models import Address, Order, OrderConfirmation, OrderEvent, OrderItem, Restaurant, User
from app.schemas.commerce import CartItemOut, OrderEventOut, OrderItemOut, OrderOut, OrderPreviewOut
from app.services.audit import record_audit
from app.services.cart_service import compute_cart_hash, get_or_create_cart, invalidate_active_confirmations
from app.services.eta import calculate_eta, compute_bill, resolve_delivery_point
from app.services.guardrails import enforce_dish_safety, enforce_restaurant_open


def _serialize_order(order: Order) -> OrderOut:
    return OrderOut(
        id=order.id,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name if order.restaurant else order.restaurant_id,
        status=order.status,
        subtotal=round(float(order.subtotal), 2),
        delivery_fee=round(float(order.delivery_fee), 2),
        taxes=round(float(order.taxes), 2),
        total_amount=round(float(order.total_amount), 2),
        eta_minutes=order.eta_minutes,
        distance_km=order.distance_km,
        eta_source=order.eta_source,
        address_snapshot=dict(order.address_snapshot or {}),
        is_cancellable=order.status in CANCELLABLE_STATES,
        items=[
            OrderItemOut(
                dish_id=i.dish_id,
                dish_name=i.dish_name,
                quantity=i.quantity,
                unit_price=round(float(i.unit_price), 2),
                line_total=round(float(i.line_total), 2),
            )
            for i in order.items
        ],
        events=[
            OrderEventOut(status=e.status, note=e.note, created_at=e.created_at)
            for e in sorted(order.events, key=lambda x: x.created_at)
        ],
        placed_at=order.placed_at,
        status_updated_at=order.status_updated_at,
        cancelled_at=order.cancelled_at,
        cancel_reason=order.cancel_reason,
    )


def preview_order(
    db: Session,
    user: User,
    *,
    address_id: str | None = None,
    max_budget: float | None = None,
) -> OrderPreviewOut:
    settings = get_settings()
    cart = get_or_create_cart(db, user.id)
    if not cart.items or not cart.restaurant_id:
        raise ConflictError("Your cart is empty. Add items before previewing an order.", code="EMPTY_CART")

    restaurant: Restaurant = cart.restaurant
    enforce_restaurant_open(db, user, restaurant, action="order.preview")

    # Re-validate every single dish against user's current diet/allergens
    for item in cart.items:
        enforce_dish_safety(db, user, item.dish, restaurant, action="order.preview")

    selected_address: Address | None = None
    if address_id:
        selected_address = (
            db.query(Address)
            .filter(Address.id == address_id, Address.user_id == user.id)
            .first()
        )
        if not selected_address:
            raise NotFoundError("Delivery address not found.", code="ADDRESS_NOT_FOUND")

    point = resolve_delivery_point(user, address=selected_address, city_override=restaurant.city)

    subtotal = round(sum(float(i.unit_price) * i.quantity for i in cart.items), 2)
    max_prep = max(int(i.dish.prep_minutes) for i in cart.items)
    eta_minutes, distance_km = calculate_eta(max_prep, restaurant.lat, restaurant.lng, point)
    delivery_fee, taxes, total_amount = compute_bill(subtotal)

    cart_hash = compute_cart_hash(cart, point.address_snapshot, delivery_fee, taxes, total_amount)

    # Invalidate older pending previews for this user/cart so only the latest confirmation ID is valid
    invalidate_active_confirmations(db, user.id, reason="superseded_by_new_preview")

    requires_high_value = total_amount > settings.high_value_threshold_inr
    high_value_warning = None
    if requires_high_value:
        high_value_warning = (
            f"This order total (₹{total_amount:.2f}) exceeds ₹{settings.high_value_threshold_inr:.0f}. "
            "Please explicitly confirm you want to place a high-value order (confirm_high_value=true)."
        )

    budget_limit = max_budget if max_budget is not None else user.default_budget
    within_budget = True if not budget_limit else total_amount <= float(budget_limit)
    budget_check = {
        "limit": round(float(budget_limit), 2) if budget_limit else None,
        "total": total_amount,
        "within_budget": within_budget,
        "exceeded_by": round(total_amount - float(budget_limit), 2) if (budget_limit and not within_budget) else 0.0,
    }

    confirmation_id = f"cfm_{secrets.token_urlsafe(18)}"
    expires_at = utcnow() + timedelta(seconds=settings.confirmation_expire_seconds)

    conf = OrderConfirmation(
        id=confirmation_id,
        user_id=user.id,
        cart_id=cart.id,
        restaurant_id=restaurant.id,
        cart_version=cart.version,
        cart_hash=cart_hash,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        taxes=taxes,
        total_amount=total_amount,
        eta_minutes=eta_minutes,
        distance_km=distance_km,
        eta_source=point.eta_source,
        address_snapshot=point.address_snapshot,
        requires_high_value_ack=requires_high_value,
        expires_at=expires_at,
    )
    db.add(conf)
    db.commit()

    items_out = [
        CartItemOut(
            dish_id=i.dish.id,
            dish_name=i.dish.name,
            veg_type=i.dish.veg_type,
            jain_friendly=i.dish.jain_friendly,
            spice_level=i.dish.spice_level,
            allergens=list(i.dish.allergens or []),
            prep_minutes=i.dish.prep_minutes,
            quantity=i.quantity,
            unit_price=round(float(i.unit_price), 2),
            line_total=round(float(i.unit_price) * i.quantity, 2),
        )
        for i in sorted(cart.items, key=lambda x: x.created_at)
    ]

    msg = (
        f"Preview ready for {restaurant.name}. Total ₹{total_amount:.2f} "
        f"(subtotal ₹{subtotal:.2f} + delivery ₹{delivery_fee:.2f} + GST ₹{taxes:.2f}), ETA ~{eta_minutes} min. "
        "Please ask the user to explicitly confirm before calling place_order."
    )
    if high_value_warning:
        msg += f" WARNING: {high_value_warning}"

    return OrderPreviewOut(
        confirmation_id=confirmation_id,
        cart_version=cart.version,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        items=items_out,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        taxes=taxes,
        total_amount=total_amount,
        eta_minutes=eta_minutes,
        distance_km=distance_km,
        eta_source=point.eta_source,
        eta_warning=point.eta_warning,
        address_snapshot=point.address_snapshot,
        budget_check=budget_check,
        requires_high_value_ack=requires_high_value,
        high_value_warning=high_value_warning,
        expires_at=expires_at,
        message=msg,
    )


def place_order(
    db: Session,
    user: User,
    *,
    confirmation_id: str,
    confirm_high_value: bool = False,
) -> OrderOut:
    if not confirmation_id or not confirmation_id.startswith("cfm_"):
        record_audit(
            db,
            user_id=user.id,
            action="order.place",
            resource_type="confirmation",
            resource_id=confirmation_id,
            status="blocked",
            detail={"reason": "missing_or_malformed_confirmation_id"},
        )
        raise GuardrailError(
            "A valid confirmation_id generated by preview_order is required before placing an order.",
            code="INVALID_CONFIRMATION_ID",
            status_code=400,
        )

    conf = (
        db.query(OrderConfirmation)
        .filter(OrderConfirmation.id == confirmation_id.strip())
        .first()
    )
    if not conf or conf.user_id != user.id:
        record_audit(
            db,
            user_id=user.id,
            action="order.place",
            resource_type="confirmation",
            resource_id=confirmation_id,
            status="blocked",
            detail={"reason": "confirmation_not_found_or_wrong_user"},
        )
        raise GuardrailError(
            "Confirmation ID is invalid or does not belong to your account. Please call preview_order again.",
            code="INVALID_CONFIRMATION_ID",
            status_code=403,
        )

    if conf.consumed_at is not None:
        raise ConflictError(
            "This confirmation ID has already been used to place an order.",
            code="CONFIRMATION_ALREADY_USED",
        )
    if conf.invalidated_at is not None:
        raise ConflictError(
            "This confirmation ID was invalidated because your cart or address changed. Call preview_order again.",
            code="CONFIRMATION_INVALIDATED",
        )
    if ensure_utc(conf.expires_at) < utcnow():
        raise ConflictError(
            "This confirmation ID has expired. Please call preview_order again for a fresh confirmation.",
            code="CONFIRMATION_EXPIRED",
        )

    cart = get_or_create_cart(db, user.id)
    if cart.id != conf.cart_id or not cart.items or not cart.restaurant_id:
        raise ConflictError(
            "Your cart is empty or has changed since previewing. Call preview_order again.",
            code="CONFIRMATION_INVALIDATED",
        )
    if cart.version != conf.cart_version:
        raise ConflictError(
            "Cart was modified after preview_order. Call preview_order again.",
            code="CONFIRMATION_INVALIDATED",
        )

    # Re-verify restaurant availability and every item's safety guardrails at order time
    restaurant: Restaurant = cart.restaurant
    enforce_restaurant_open(db, user, restaurant, action="order.place")
    for item in cart.items:
        enforce_dish_safety(db, user, item.dish, restaurant, action="order.place")

    subtotal = round(sum(float(i.unit_price) * i.quantity for i in cart.items), 2)
    delivery_fee, taxes, total_amount = compute_bill(subtotal)
    current_hash = compute_cart_hash(cart, conf.address_snapshot, delivery_fee, taxes, total_amount)
    if current_hash != conf.cart_hash or round(total_amount, 2) != round(float(conf.total_amount), 2):
        conf.invalidated_at = utcnow()
        db.commit()
        raise ConflictError(
            "Cart contents or total no longer match the previewed confirmation. Call preview_order again.",
            code="CONFIRMATION_HASH_MISMATCH",
        )

    if conf.requires_high_value_ack and not confirm_high_value:
        record_audit(
            db,
            user_id=user.id,
            action="order.place",
            resource_type="confirmation",
            resource_id=conf.id,
            status="blocked",
            detail={"reason": "missing_high_value_confirmation", "total_amount": total_amount},
        )
        raise GuardrailError(
            f"Order total ₹{total_amount:.2f} exceeds ₹{get_settings().high_value_threshold_inr:.0f}. "
            "Explicit high-value confirmation (confirm_high_value=true) is required.",
            code="HIGH_VALUE_CONFIRMATION_REQUIRED",
            details={"total_amount": total_amount, "threshold": get_settings().high_value_threshold_inr},
        )

    now = utcnow()
    order_id = f"ORD-{secrets.token_hex(4).upper()}"
    order = Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=restaurant.id,
        confirmation_id=conf.id,
        status="PLACED",
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        taxes=taxes,
        total_amount=total_amount,
        eta_minutes=conf.eta_minutes,
        distance_km=conf.distance_km,
        eta_source=conf.eta_source,
        address_snapshot=conf.address_snapshot,
        placed_at=now,
        status_updated_at=now,
    )
    db.add(order)
    db.flush()

    for item in cart.items:
        line_total = round(float(item.unit_price) * item.quantity, 2)
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=item.dish_id,
                dish_name=item.dish.name,
                quantity=item.quantity,
                unit_price=round(float(item.unit_price), 2),
                line_total=line_total,
            )
        )

    db.add(
        OrderEvent(
            order_id=order.id,
            status="PLACED",
            note=f"Order placed with {restaurant.name}. Confirmation verified.",
            created_at=now,
        )
    )

    # Consume confirmation & empty cart atomically
    conf.consumed_at = now
    for item in list(cart.items):
        db.delete(item)
    cart.restaurant_id = None
    cart.version = (cart.version or 1) + 1
    cart.updated_at = now

    db.commit()
    record_audit(
        db,
        user_id=user.id,
        action="order.place",
        resource_type="order",
        resource_id=order.id,
        status="allowed",
        detail={"total_amount": total_amount, "restaurant_id": restaurant.id},
    )
    return track_order(db, user, order.id)


def _sync_order_status(db: Session, order: Order) -> None:
    """Lazy elapsed-time advancement so status stays accurate even without a background worker."""
    if order.status in TERMINAL_STATES:
        return
    settings = get_settings()
    stage_seconds = max(5, settings.order_stage_seconds)
    now = utcnow()
    elapsed = (now - ensure_utc(order.placed_at)).total_seconds()
    target_idx = min(int(elapsed // stage_seconds), len(ORDER_STAGES) - 1)
    current_idx = ORDER_STAGES.index(order.status) if order.status in ORDER_STAGES else 0
    if target_idx <= current_idx:
        return

    notes = {
        "ACCEPTED": "Restaurant accepted your order and sent it to the kitchen.",
        "PREPARING": "Chefs are freshly preparing your dishes.",
        "OUT_FOR_DELIVERY": "Delivery partner picked up your order and is on the way.",
        "DELIVERED": "Order delivered! Enjoy your meal.",
    }
    for idx in range(current_idx + 1, target_idx + 1):
        new_status = ORDER_STAGES[idx]
        event_time = ensure_utc(order.placed_at) + timedelta(seconds=idx * stage_seconds)
        order.status = new_status
        order.status_updated_at = event_time
        db.add(
            OrderEvent(
                order_id=order.id,
                status=new_status,
                note=notes.get(new_status, f"Order moved to {new_status}."),
                created_at=event_time,
            )
        )
    db.commit()


def advance_order_stage(db: Session, user: User, order_id: str) -> OrderOut:
    """Manually advance an order by one lifecycle step (for interactive demos and testing)."""
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.events), joinedload(Order.restaurant))
        .filter(Order.id == order_id.upper(), Order.user_id == user.id)
        .first()
    )
    if not order:
        raise NotFoundError(f"Order '{order_id}' not found.", code="ORDER_NOT_FOUND")
    if order.status in TERMINAL_STATES:
        raise ConflictError(f"Order is already in terminal state '{order.status}'.", code="ORDER_TERMINAL")
    current_idx = ORDER_STAGES.index(order.status)
    next_status = ORDER_STAGES[current_idx + 1]
    now = utcnow()
    order.status = next_status
    order.status_updated_at = now
    db.add(OrderEvent(order_id=order.id, status=next_status, note=f"Order moved to {next_status}.", created_at=now))
    db.commit()
    return track_order(db, user, order.id)


def list_orders(db: Session, user: User) -> list[OrderOut]:
    orders = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.events), joinedload(Order.restaurant))
        .filter(Order.user_id == user.id)
        .order_by(Order.placed_at.desc())
        .all()
    )
    for o in orders:
        _sync_order_status(db, o)
    return [_serialize_order(o) for o in orders]


def track_order(db: Session, user: User, order_id: str) -> OrderOut:
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.events), joinedload(Order.restaurant))
        .filter(Order.id == order_id.upper())
        .first()
    )
    if not order or order.user_id != user.id:
        raise NotFoundError(f"Order '{order_id}' not found.", code="ORDER_NOT_FOUND")
    _sync_order_status(db, order)
    db.refresh(order)
    return _serialize_order(order)


def cancel_order(db: Session, user: User, order_id: str, *, reason: str = "Cancelled by customer") -> OrderOut:
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.events), joinedload(Order.restaurant))
        .filter(Order.id == order_id.upper())
        .first()
    )
    if not order or order.user_id != user.id:
        raise NotFoundError(f"Order '{order_id}' not found.", code="ORDER_NOT_FOUND")

    _sync_order_status(db, order)
    db.refresh(order)

    if order.status not in CANCELLABLE_STATES:
        record_audit(
            db,
            user_id=user.id,
            action="order.cancel",
            resource_type="order",
            resource_id=order.id,
            status="blocked",
            detail={"status": order.status},
        )
        raise ConflictError(
            f"Order '{order.id}' cannot be cancelled because it is already '{order.status}'. "
            f"Cancellation is only allowed in: {', '.join(sorted(CANCELLABLE_STATES))}.",
            code="ORDER_NOT_CANCELLABLE",
            details={"status": order.status, "cancellable_states": sorted(CANCELLABLE_STATES)},
        )

    now = utcnow()
    order.status = "CANCELLED"
    order.cancelled_at = now
    order.status_updated_at = now
    order.cancel_reason = (reason or "Cancelled by customer")[:255]
    db.add(
        OrderEvent(
            order_id=order.id,
            status="CANCELLED",
            note=f"Order cancelled: {order.cancel_reason}",
            created_at=now,
        )
    )
    db.commit()
    record_audit(
        db,
        user_id=user.id,
        action="order.cancel",
        resource_type="order",
        resource_id=order.id,
        status="allowed",
        detail={"reason": order.cancel_reason},
    )
    return track_order(db, user, order.id)


def advance_all_active_orders(db: Session) -> int:
    """Tick active orders forward according to elapsed time (called by background simulator)."""
    active = (
        db.query(Order)
        .filter(Order.status.notin_(list(TERMINAL_STATES)))
        .all()
    )
    updated = 0
    for order in active:
        before = order.status
        _sync_order_status(db, order)
        if order.status != before:
            updated += 1
    return updated
