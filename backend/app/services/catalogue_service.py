"""Restaurant discovery and menu services with strict safety filtering and injection sanitization."""

from __future__ import annotations

from sqlalchemy.orm import Session, joinedload

from app.core.constants import normalize_allergen_list
from app.core.exceptions import NotFoundError
from app.core.sanitizer import sanitize_untrusted_text
from app.models import Dish, Restaurant, User
from app.schemas.commerce import DishOut, MenuResponse, RestaurantOut
from app.services.audit import record_audit
from app.services.eta import DeliveryPoint, calculate_eta, resolve_delivery_point
from app.services.guardrails import conflicting_allergens, is_diet_compatible


def _build_restaurant_out(
    restaurant: Restaurant,
    point: DeliveryPoint,
    *,
    matching_dish_count: int | None = None,
    min_dish_price: float | None = None,
    best_prep_minutes: int | None = None,
) -> RestaurantOut:
    sanitized = sanitize_untrusted_text(restaurant.description)
    eta_min, dist_km = calculate_eta(
        best_prep_minutes if best_prep_minutes is not None else (min((d.prep_minutes for d in restaurant.dishes), default=20)),
        restaurant.lat,
        restaurant.lng,
        point,
    )
    return RestaurantOut(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        description=sanitized.clean_text,
        data_trust="untrusted_external_data",
        injection_detected=sanitized.injection_detected,
        lat=restaurant.lat,
        lng=restaurant.lng,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=restaurant.is_open,
        price_band=restaurant.price_band,
        distance_km=dist_km,
        eta_minutes=eta_min,
        eta_source=point.eta_source,
        eta_warning=point.eta_warning,
        matching_dish_count=matching_dish_count,
        min_dish_price=min_dish_price,
    )


def search_restaurants(
    db: Session,
    user: User | None,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    diet: str | None = None,
    veg_only: bool | None = None,
    max_price: float | None = None,
    max_price_band: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
    only_open: bool = True,
    limit: int = 20,
) -> list[RestaurantOut]:
    """Return ONLY restaurants that genuinely satisfy every requested constraint."""
    effective_city = (city or (user.default_city if user else None) or "").strip() or None
    effective_diet = (diet or (user.diet if user else None) or "nonveg").strip().lower()
    if veg_only:
        effective_diet = "jain" if effective_diet == "jain" else "veg"

    combined_allergens = normalize_allergen_list(
        list(user.allergens if user else []) + list(exclude_allergens or [])
    )

    q = db.query(Restaurant).options(joinedload(Restaurant.dishes))
    if effective_city and effective_city.lower() != "all":
        q = q.filter(Restaurant.city.ilike(effective_city))
    if cuisine:
        q = q.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if only_open:
        q = q.filter(Restaurant.is_open.is_(True))
    if max_price_band is not None:
        q = q.filter(Restaurant.price_band <= max_price_band)
    if min_rating is not None:
        q = q.filter(Restaurant.rating >= min_rating)

    restaurants = q.all()
    point = resolve_delivery_point(user, city_override=effective_city)
    search_term = (query or "").strip().lower()

    if cuisine and cuisine.strip().lower() == "biryani" and not search_term:
        search_term = "biryani"

    results: list[RestaurantOut] = []
    for r in restaurants:
        sanitized = sanitize_untrusted_text(r.description)
        if sanitized.injection_detected and user is not None:
            record_audit(
                db,
                user_id=user.id,
                action="guardrail.prompt_injection_sanitized",
                resource_type="restaurant",
                resource_id=r.id,
                status="blocked",
                detail={"rules_matched": list(sanitized.matched_rules)},
            )

        # Filter dishes inside this restaurant against EVERY constraint
        matching_dishes: list[tuple[Dish, int]] = []
        r_name_match = bool(search_term and (search_term in r.name.lower() or search_term in r.cuisine.lower()))

        for d in r.dishes:
            if not is_diet_compatible(d, effective_diet):
                continue
            if conflicting_allergens(d, combined_allergens):
                continue
            if max_price is not None and d.price > max_price:
                continue
            if min_spice is not None and d.spice_level < min_spice:
                continue
            if max_spice is not None and d.spice_level > max_spice:
                continue
            if search_term and not r_name_match and search_term not in d.name.lower():
                continue

            eta_min, _dist = calculate_eta(d.prep_minutes, r.lat, r.lng, point)
            if max_eta_minutes is not None and eta_min > max_eta_minutes:
                continue
            matching_dishes.append((d, eta_min))

        # Never return restaurants that cannot satisfy requested constraints
        if not matching_dishes:
            continue

        best_prep = min(d.prep_minutes for d, _ in matching_dishes)
        min_dish_price = min(d.price for d, _ in matching_dishes)
        r_out = _build_restaurant_out(
            r,
            point,
            matching_dish_count=len(matching_dishes),
            min_dish_price=min_dish_price,
            best_prep_minutes=best_prep,
        )
        results.append(r_out)

    results.sort(key=lambda x: (-x.rating, x.eta_minutes or 999, x.min_dish_price or 9999))
    return results[: max(1, min(limit, 50))]


def get_restaurant(db: Session, user: User | None, restaurant_id: str) -> RestaurantOut:
    restaurant = (
        db.query(Restaurant)
        .options(joinedload(Restaurant.dishes))
        .filter(Restaurant.id == restaurant_id.upper())
        .first()
    )
    if not restaurant:
        raise NotFoundError(f"Restaurant '{restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND")
    point = resolve_delivery_point(user, city_override=restaurant.city)
    return _build_restaurant_out(restaurant, point)


def get_menu(
    db: Session,
    user: User | None,
    restaurant_id: str,
    *,
    query: str | None = None,
    diet: str | None = None,
    max_price: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
    include_unsafe: bool = False,
) -> MenuResponse:
    restaurant = (
        db.query(Restaurant)
        .options(joinedload(Restaurant.dishes))
        .filter(Restaurant.id == restaurant_id.upper())
        .first()
    )
    if not restaurant:
        raise NotFoundError(f"Restaurant '{restaurant_id}' not found.", code="RESTAURANT_NOT_FOUND")

    point = resolve_delivery_point(user, city_override=restaurant.city)
    r_out = _build_restaurant_out(restaurant, point)

    if r_out.injection_detected and user is not None:
        sanitized = sanitize_untrusted_text(restaurant.description)
        record_audit(
            db,
            user_id=user.id,
            action="guardrail.prompt_injection_sanitized",
            resource_type="restaurant",
            resource_id=restaurant.id,
            status="blocked",
            detail={"rules_matched": list(sanitized.matched_rules)},
        )

    effective_diet = (diet or (user.diet if user else None) or "nonveg").strip().lower()
    combined_allergens = normalize_allergen_list(
        list(user.allergens if user else []) + list(exclude_allergens or [])
    )
    search_term = (query or "").strip().lower()

    dish_outs: list[DishOut] = []
    filtered_out = 0
    for d in sorted(restaurant.dishes, key=lambda x: (-x.rating, x.price)):
        diet_ok = is_diet_compatible(d, effective_diet)
        conflicts = conflicting_allergens(d, combined_allergens)
        allergen_ok = len(conflicts) == 0
        warnings: list[str] = []
        if not diet_ok:
            warnings.append(f"Not compatible with {effective_diet} diet ({d.veg_type}, jain={d.jain_friendly})")
        if not allergen_ok:
            warnings.append(f"Contains allergen(s): {', '.join(conflicts)}")

        eta_min, _ = calculate_eta(d.prep_minutes, restaurant.lat, restaurant.lng, point)

        if search_term and search_term not in d.name.lower():
            filtered_out += 1
            continue
        if max_price is not None and d.price > max_price:
            filtered_out += 1
            continue
        if max_eta_minutes is not None and eta_min > max_eta_minutes:
            filtered_out += 1
            continue
        if min_spice is not None and d.spice_level < min_spice:
            filtered_out += 1
            continue
        if max_spice is not None and d.spice_level > max_spice:
            filtered_out += 1
            continue
        if not include_unsafe and (not diet_ok or not allergen_ok):
            filtered_out += 1
            continue

        dish_outs.append(
            DishOut(
                id=d.id,
                restaurant_id=d.restaurant_id,
                name=d.name,
                veg_type=d.veg_type,
                jain_friendly=d.jain_friendly,
                spice_level=d.spice_level,
                allergens=list(d.allergens or []),
                price=d.price,
                prep_minutes=d.prep_minutes,
                rating=d.rating,
                estimated_eta_minutes=eta_min,
                diet_compatible=diet_ok,
                allergen_safe=allergen_ok,
                safety_warnings=warnings,
            )
        )

    return MenuResponse(
        restaurant=r_out,
        dishes=dish_outs,
        filtered_out_count=filtered_out,
        applied_filters={
            "diet": effective_diet,
            "excluded_allergens": combined_allergens,
            "query": query,
            "max_price": max_price,
            "max_eta_minutes": max_eta_minutes,
            "min_spice": min_spice,
            "max_spice": max_spice,
            "include_unsafe": include_unsafe,
        },
    )


def search_dishes_direct(
    db: Session,
    user: User,
    *,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    max_price: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    diet: str | None = None,
    exclude_allergens: list[str] | None = None,
    limit: int = 12,
) -> list[dict]:
    """Helper used by the AI agent to locate matching safe dishes across open restaurants."""
    effective_city = (city or user.default_city).strip()
    effective_diet = (diet or user.diet).strip().lower()
    combined_allergens = normalize_allergen_list(list(user.allergens or []) + list(exclude_allergens or []))
    point = resolve_delivery_point(user, city_override=effective_city)

    q = (
        db.query(Dish, Restaurant)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .filter(Restaurant.is_open.is_(True), Restaurant.city.ilike(effective_city))
    )
    if cuisine:
        q = q.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if query:
        q = q.filter(Dish.name.ilike(f"%{query.strip()}%"))

    matches: list[dict] = []
    for d, r in q.all():
        if not is_diet_compatible(d, effective_diet):
            continue
        if conflicting_allergens(d, combined_allergens):
            continue
        if max_price is not None and d.price > max_price:
            continue
        if min_spice is not None and d.spice_level < min_spice:
            continue
        if max_spice is not None and d.spice_level > max_spice:
            continue
        eta_min, dist_km = calculate_eta(d.prep_minutes, r.lat, r.lng, point)
        if max_eta_minutes is not None and eta_min > max_eta_minutes:
            continue
        matches.append(
            {
                "dish_id": d.id,
                "name": d.name,
                "restaurant_id": r.id,
                "restaurant_name": r.name,
                "cuisine": r.cuisine,
                "price": d.price,
                "veg_type": d.veg_type,
                "jain_friendly": d.jain_friendly,
                "spice_level": d.spice_level,
                "allergens": list(d.allergens or []),
                "rating": d.rating,
                "prep_minutes": d.prep_minutes,
                "eta_minutes": eta_min,
                "distance_km": dist_km,
            }
        )

    matches.sort(key=lambda x: (-x["rating"], x["eta_minutes"], x["price"]))
    return matches[:limit]
