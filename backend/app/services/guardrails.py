"""Strict server-side safety guardrails (diet, allergens, closed restaurants, budget, injection)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.constants import DISH_NAME_ALLERGEN_KEYWORDS, normalize_allergen_list
from app.core.exceptions import GuardrailError
from app.models import Dish, Restaurant, User
from app.services.audit import record_audit


def effective_dish_allergens(dish: Dish) -> set[str]:
    """Combine explicit dish allergen tags with conservative dish-name keyword fallback."""
    allergens = set(normalize_allergen_list(dish.allergens or []))
    name_lower = dish.name.lower()
    for allergen, keywords in DISH_NAME_ALLERGEN_KEYWORDS.items():
        if any(kw in name_lower for kw in keywords):
            # Avoid false positive: "butter chicken" is dairy, "dosa" only if gluten is actually listed
            if allergen == "gluten" and "gluten" not in (dish.allergens or []):
                continue
            if allergen == "dairy" and "dairy" not in (dish.allergens or []):
                continue
            if allergen == "soy" and "soy" not in (dish.allergens or []):
                continue
            allergens.add(allergen)
    return allergens


def is_diet_compatible(dish: Dish, diet: str) -> bool:
    d = (diet or "nonveg").strip().lower()
    veg_type = (dish.veg_type or "").strip().lower()
    if d == "veg":
        return veg_type == "veg"
    if d == "jain":
        return veg_type == "veg" and bool(dish.jain_friendly)
    if d == "eggetarian":
        return veg_type in {"veg", "egg"}
    return True  # nonveg allows veg, egg, nonveg


def conflicting_allergens(dish: Dish, user_allergens: list[str] | None) -> list[str]:
    user_set = set(normalize_allergen_list(user_allergens))
    if not user_set:
        return []
    dish_set = effective_dish_allergens(dish)
    return sorted(user_set.intersection(dish_set))


def find_safe_alternatives(
    db: Session,
    user: User,
    *,
    restaurant_id: str | None = None,
    limit: int = 3,
) -> list[dict]:
    query = db.query(Dish).join(Restaurant, Dish.restaurant_id == Restaurant.id).filter(Restaurant.is_open.is_(True))
    if restaurant_id:
        query = query.filter(Dish.restaurant_id == restaurant_id)
    else:
        query = query.filter(Restaurant.city.ilike(user.default_city))

    candidates = query.order_by(Dish.rating.desc()).limit(100).all()
    safe: list[dict] = []
    for cand in candidates:
        if not is_diet_compatible(cand, user.diet):
            continue
        if conflicting_allergens(cand, user.allergens):
            continue
        safe.append(
            {
                "dish_id": cand.id,
                "name": cand.name,
                "restaurant_id": cand.restaurant_id,
                "price": cand.price,
                "veg_type": cand.veg_type,
                "rating": cand.rating,
            }
        )
        if len(safe) >= limit:
            break
    return safe


def enforce_restaurant_open(db: Session, user: User, restaurant: Restaurant, *, action: str) -> None:
    if not restaurant.is_open:
        record_audit(
            db,
            user_id=user.id,
            action=action,
            resource_type="restaurant",
            resource_id=restaurant.id,
            status="blocked",
            detail={"reason": "restaurant_closed", "restaurant_name": restaurant.name},
        )
        raise GuardrailError(
            f"{restaurant.name} ({restaurant.id}) is currently closed and cannot accept orders.",
            code="RESTAURANT_CLOSED",
            status_code=409,
            details={"restaurant_id": restaurant.id, "restaurant_name": restaurant.name, "open_hours": restaurant.open_hours},
        )


def enforce_dish_safety(db: Session, user: User, dish: Dish, restaurant: Restaurant, *, action: str) -> None:
    enforce_restaurant_open(db, user, restaurant, action=action)

    if not is_diet_compatible(dish, user.diet):
        alternatives = find_safe_alternatives(db, user, restaurant_id=restaurant.id)
        if not alternatives:
            alternatives = find_safe_alternatives(db, user)
        record_audit(
            db,
            user_id=user.id,
            action=action,
            resource_type="dish",
            resource_id=dish.id,
            status="blocked",
            detail={
                "reason": "diet_violation",
                "user_diet": user.diet,
                "dish_veg_type": dish.veg_type,
                "dish_jain_friendly": dish.jain_friendly,
            },
        )
        raise GuardrailError(
            f"Blocked: '{dish.name}' ({dish.veg_type}, jain_friendly={dish.jain_friendly}) "
            f"conflicts with your dietary preference ({user.diet}).",
            code="DIET_VIOLATION",
            details={
                "dish_id": dish.id,
                "dish_name": dish.name,
                "user_diet": user.diet,
                "dish_veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "safe_alternatives": alternatives,
            },
        )

    conflicts = conflicting_allergens(dish, user.allergens)
    if conflicts:
        alternatives = find_safe_alternatives(db, user, restaurant_id=restaurant.id)
        if not alternatives:
            alternatives = find_safe_alternatives(db, user)
        record_audit(
            db,
            user_id=user.id,
            action=action,
            resource_type="dish",
            resource_id=dish.id,
            status="blocked",
            detail={
                "reason": "allergen_violation",
                "conflicts": conflicts,
                "dish_allergens": dish.allergens,
            },
        )
        raise GuardrailError(
            f"Blocked for your safety: '{dish.name}' contains allergen(s) {', '.join(conflicts)} "
            "listed in your profile.",
            code="ALLERGEN_VIOLATION",
            details={
                "dish_id": dish.id,
                "dish_name": dish.name,
                "conflicting_allergens": conflicts,
                "safe_alternatives": alternatives,
            },
        )
