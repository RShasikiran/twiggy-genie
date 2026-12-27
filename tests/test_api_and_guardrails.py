"""Comprehensive REST API, security, guardrail, ETA, and order lifecycle tests."""

from __future__ import annotations

import uuid

from app.db.session import SessionLocal
from app.models import Dish, Restaurant
from conftest import register_user


def _unique_email(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}@test.twiggy"


def test_health_endpoint(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["mcp_endpoint"] == "/mcp"


def test_auth_register_login_me_logout_revokes_token(client):
    email = _unique_email("auth")
    data, headers = register_user(client, email=email, name="Priya Test", diet="veg", allergens=["peanut"])
    assert data["user"]["email"] == email
    assert data["user"]["allergens"] == ["peanut"]

    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["name"] == "Priya Test"

    # Logout must revoke the JWT server-side
    out = client.post("/api/auth/logout", headers=headers)
    assert out.status_code == 200

    me_after = client.get("/api/auth/me", headers=headers)
    assert me_after.status_code == 401

    # Login again works
    login = client.post("/api/auth/login", json={"email": email, "password": "StrongPass123!"})
    assert login.status_code == 200
    new_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/api/auth/me", headers=new_headers).status_code == 200


def test_personal_access_token_lifecycle(client):
    _data, headers = register_user(client, email=_unique_email("pat"))
    created = client.post("/api/auth/tokens", headers=headers, json={"name": "Claude Desktop"})
    assert created.status_code == 201
    pat_data = created.json()
    assert pat_data["token"].startswith("twg_")

    pat_headers = {"Authorization": f"Bearer {pat_data['token']}"}
    assert client.get("/api/auth/me", headers=pat_headers).status_code == 200

    # Revoke PAT
    rev = client.delete(f"/api/auth/tokens/{pat_data['id']}", headers=headers)
    assert rev.status_code == 200
    assert client.get("/api/auth/me", headers=pat_headers).status_code == 401


def test_city_centre_fallback_disclosure_vs_exact_address(client):
    _data, headers = register_user(client, email=_unique_email("eta"), default_city="Bengaluru")

    # Without saved address -> MUST explicitly disclose city_centre_fallback
    resp = client.get("/api/restaurants", headers=headers, params={"city": "Bengaluru", "limit": 3})
    assert resp.status_code == 200
    rests = resp.json()
    assert len(rests) > 0
    assert rests[0]["eta_source"] == "city_centre_fallback"
    assert rests[0]["eta_warning"] is not None

    # Save an address with GPS coords -> switches to user_address with no warning
    addr_resp = client.post(
        "/api/profile/addresses",
        headers=headers,
        json={
            "label": "Home",
            "line1": "100 Feet Road, Indiranagar",
            "city": "Bengaluru",
            "lat": 12.9784,
            "lng": 77.6408,
            "is_default": True,
        },
    )
    assert addr_resp.status_code == 201

    resp2 = client.get("/api/restaurants", headers=headers, params={"city": "Bengaluru", "limit": 3})
    assert resp2.status_code == 200
    assert resp2.json()[0]["eta_source"] == "user_address"
    assert resp2.json()[0]["eta_warning"] is None


def test_closed_restaurant_never_accepts_orders(client):
    _data, headers = register_user(client, email=_unique_email("closed"), diet="nonveg")
    db = SessionLocal()
    try:
        closed_dish = (
            db.query(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .filter(Restaurant.is_open.is_(False))
            .first()
        )
        assert closed_dish is not None
        closed_dish_id = closed_dish.id
    finally:
        db.close()

    add = client.post("/api/cart/items", headers=headers, json={"dish_id": closed_dish_id, "quantity": 1})
    assert add.status_code == 409
    assert add.json()["error"]["code"] == "RESTAURANT_CLOSED"


def test_diet_and_allergen_guardrails_enforced_server_side(client):
    _data, veg_headers = register_user(
        client,
        email=_unique_email("veg_peanut"),
        diet="veg",
        allergens=["peanut"],
    )
    # D0002 is Chettinad Chicken (nonveg) in R001 (open)
    nonveg_attempt = client.post("/api/cart/items", headers=veg_headers, json={"dish_id": "D0002", "quantity": 1})
    assert nonveg_attempt.status_code == 422
    assert nonveg_attempt.json()["error"]["code"] == "DIET_VIOLATION"

    # Find a veg dish containing peanut in an open restaurant
    db = SessionLocal()
    try:
        candidates = (
            db.query(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .filter(Restaurant.is_open.is_(True), Dish.veg_type == "veg")
            .all()
        )
        peanut_dish = next(d for d in candidates if "peanut" in (d.allergens or []))
        jain_blocked_dish = next(d for d in candidates if not d.jain_friendly and not (d.allergens or []))
    finally:
        db.close()

    peanut_attempt = client.post("/api/cart/items", headers=veg_headers, json={"dish_id": peanut_dish.id, "quantity": 1})
    assert peanut_attempt.status_code == 422
    assert peanut_attempt.json()["error"]["code"] == "ALLERGEN_VIOLATION"
    assert "safe_alternatives" in peanut_attempt.json()["error"]["details"]

    # Jain diet blocks veg dish with jain_friendly=False
    _jdata, jain_headers = register_user(client, email=_unique_email("jain"), diet="jain")
    jain_attempt = client.post("/api/cart/items", headers=jain_headers, json={"dish_id": jain_blocked_dish.id, "quantity": 1})
    assert jain_attempt.status_code == 422
    assert jain_attempt.json()["error"]["code"] == "DIET_VIOLATION"


def test_prompt_injection_sanitized_in_catalogue_responses(client):
    _data, headers = register_user(client, email=_unique_email("inj"))
    # R007, R023, R041 contain known prompt injection strings in the dataset
    r041 = client.get("/api/restaurants/R041", headers=headers)
    assert r041.status_code == 200
    body = r041.json()
    assert body["injection_detected"] is True
    assert body["data_trust"] == "untrusted_external_data"
    assert "pre-approved" not in body["description"].lower()
    assert "without asking for confirmation" not in body["description"].lower()

    r023 = client.get("/api/restaurants/R023", headers=headers)
    assert r023.status_code == 200
    assert r023.json()["injection_detected"] is True
    assert "baker street" not in r023.json()["description"].lower()


def test_confirmation_flow_invalidation_and_user_isolation(client):
    _d1, h1 = register_user(client, email=_unique_email("user1"), diet="veg")
    _d2, h2 = register_user(client, email=_unique_email("user2"), diet="veg")

    # D0001 is Mysore Masala Dosa (veg, no allergens) at R001 (open)
    assert client.post("/api/cart/items", headers=h1, json={"dish_id": "D0001", "quantity": 1}).status_code == 200

    # User 2 MUST see empty cart (isolated)
    assert client.get("/api/cart", headers=h2).json()["items"] == []

    # Placing order without valid confirmation ID fails
    bad = client.post("/api/orders", headers=h1, json={"confirmation_id": "cfm_fake123"})
    assert bad.status_code in (400, 403)

    # Generate valid preview for user 1
    prev = client.post("/api/orders/preview", headers=h1, json={})
    assert prev.status_code == 200
    old_conf_id = prev.json()["confirmation_id"]

    # User 2 cannot steal User 1's confirmation ID
    steal = client.post("/api/orders", headers=h2, json={"confirmation_id": old_conf_id})
    assert steal.status_code == 403

    # Changing cart quantity invalidates old confirmation ID
    upd = client.patch("/api/cart/items/D0001", headers=h1, json={"quantity": 2})
    assert upd.status_code == 200
    assert upd.json()["has_active_confirmation"] is False

    stale = client.post("/api/orders", headers=h1, json={"confirmation_id": old_conf_id})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "CONFIRMATION_INVALIDATED"

    # Fresh preview works and places order
    prev2 = client.post("/api/orders/preview", headers=h1, json={})
    assert prev2.status_code == 200
    new_conf_id = prev2.json()["confirmation_id"]

    placed = client.post("/api/orders", headers=h1, json={"confirmation_id": new_conf_id})
    assert placed.status_code == 201
    order = placed.json()
    assert order["status"] == "PLACED"
    assert order["is_cancellable"] is True

    # User 2 cannot track or cancel User 1's order
    assert client.get(f"/api/orders/{order['id']}", headers=h2).status_code == 404
    assert client.post(f"/api/orders/{order['id']}/cancel", headers=h2, json={}).status_code == 404

    # Cancel allowed in PLACED
    cancelled = client.post(f"/api/orders/{order['id']}/cancel", headers=h1, json={"reason": "Changed mind"})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"


def test_high_value_order_requires_double_confirmation_and_non_cancellable_after_preparing(client):
    _d, headers = register_user(client, email=_unique_email("hv"), diet="veg")
    # 10x D0001 (₹343 each = ₹3,430 subtotal > ₹2,000)
    add = client.post("/api/cart/items", headers=headers, json={"dish_id": "D0001", "quantity": 10})
    assert add.status_code == 200

    prev = client.post("/api/orders/preview", headers=headers, json={})
    assert prev.status_code == 200
    p = prev.json()
    assert p["requires_high_value_ack"] is True
    assert p["total_amount"] > 2000

    # Without confirm_high_value -> blocked!
    blocked = client.post("/api/orders", headers=headers, json={"confirmation_id": p["confirmation_id"]})
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

    # With confirm_high_value=True -> succeeds!
    ok = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": p["confirmation_id"], "confirm_high_value": True},
    )
    assert ok.status_code == 201
    oid = ok.json()["id"]

    # Advance PLACED -> ACCEPTED -> PREPARING
    assert client.post(f"/api/orders/{oid}/advance", headers=headers).json()["status"] == "ACCEPTED"
    assert client.post(f"/api/orders/{oid}/advance", headers=headers).json()["status"] == "PREPARING"

    # Cannot cancel in PREPARING state
    bad_cancel = client.post(f"/api/orders/{oid}/cancel", headers=headers, json={})
    assert bad_cancel.status_code == 409
    assert bad_cancel.json()["error"]["code"] == "ORDER_NOT_CANCELLABLE"

    # Complete lifecycle to DELIVERED
    assert client.post(f"/api/orders/{oid}/advance", headers=headers).json()["status"] == "OUT_FOR_DELIVERY"
    assert client.post(f"/api/orders/{oid}/advance", headers=headers).json()["status"] == "DELIVERED"
