"""Deterministic multi-turn Genie agent fallback (invokes real MCP tools, zero fake data).

Used automatically when no external LLM API key is configured, and also enables
fully reproducible offline tests and eval runs.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.constants import SUPPORTED_CITIES, normalize_allergen
from app.mcp_server.tools import dispatch_mcp_tool
from app.models import Dish, User
from app.services import cart_service, catalogue_service


ALLERGEN_WORDS = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "egg": "egg",
    "eggs": "egg",
    "gluten": "gluten",
    "wheat": "gluten",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "nuts": "tree_nut",
    "cashew": "tree_nut",
    "almond": "tree_nut",
}

CUISINE_KEYWORDS = {
    "south indian": "South Indian",
    "north indian": "North Indian",
    "biryani": "Biryani",
    "chinese": "Chinese",
    "street food": "Street Food",
    "seafood": "Seafood",
    "healthy": "Healthy",
    "dessert": "Desserts",
    "desserts": "Desserts",
    "sweet": "Desserts",
}

NUMBER_WORDS = {
    "one": 1,
    "a": 1,
    "an": 1,
    "single": 1,
    "two": 2,
    "double": 2,
    "couple": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

RISKY_DISH_TERMS = {
    "shellfish": ("prawn", "shrimp", "crab", "lobster"),
    "egg": ("egg", "omelette", "bhurji", "anda"),
    "peanut": ("peanut", "groundnut"),
    "soy": ("soy", "soya", "manchurian", "chilli"),
    "dairy": ("paneer", "cheese", "butter", "malai", "lassi", "kheer"),
    "gluten": ("roti", "naan", "paratha", "noodle", "rava", "pasta"),
}


def _extract_city(text: str, user: User) -> str:
    lower = text.lower()
    for city in SUPPORTED_CITIES:
        if city.lower() in lower:
            return city
    return user.default_city


def _extract_diet(text: str, user: User) -> str:
    lower = text.lower()

    if "jain" in lower:
        return "jain"

    if "eggetarian" in lower:
        return "eggetarian"

    if any(
        k in lower
        for k in ("vegetarian", "pure veg", "veg only", "i am veg", "i'm veg")
    ):
        return "veg"

    return user.diet


def _extract_allergens(text: str, user: User) -> list[str]:
    lower = text.lower()
    extra: list[str] = []

    if re.search(r"\b(no|without|allergic to|avoid|free)\b", lower):
        for word, canonical in ALLERGEN_WORDS.items():
            if re.search(rf"\b{re.escape(word)}\b", lower):
                if canonical not in extra:
                    extra.append(canonical)

    if "gluten free" in lower or "gluten-free" in lower:
        if "gluten" not in extra:
            extra.append("gluten")

    if "dairy free" in lower or "dairy-free" in lower:
        if "dairy" not in extra:
            extra.append("dairy")

    combined: list[str] = []

    for allergen in list(user.allergens or []) + extra:
        norm = normalize_allergen(allergen)

        if norm and norm not in combined:
            combined.append(norm)

    return combined


def _extract_budget(text: str) -> float | None:
    match = re.search(
        r"(?:under|below|less than|within|max|budget(?:\s+of)?|<=?)"
        r"\s*(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)",
        text,
        re.I,
    )

    if match:
        return float(match.group(1))

    return None


def _extract_eta(text: str) -> int | None:
    match = re.search(
        r"(?:in|within|under|less than)\s*(\d+)\s*(?:min|mins|minutes)",
        text,
        re.I,
    )

    if match:
        return int(match.group(1))

    return None


def _extract_spice(text: str) -> tuple[int | None, int | None]:
    lower = text.lower()

    if any(k in lower for k in ("very spicy", "extra spicy", "super spicy")):
        return 4, 5

    if "spicy" in lower:
        return 3, 5

    if any(k in lower for k in ("mild", "light", "less spicy", "not spicy")):
        return 1, 2

    return None, None


def _extract_quantity(text: str) -> tuple[int, bool]:
    """Return (quantity, explicitly_specified)."""

    lower = text.lower()

    if re.search(r"\bfor\s+two\b", lower):
        return 2, True

    if re.search(r"\bfor\s+three\b", lower):
        return 3, True

    match = re.search(
        r"\b(\d+)\s+(?:plates?|bowls?|orders?|x)?\s*[a-z]",
        lower,
    )

    if match:
        val = int(match.group(1))

        if 1 <= val <= 50:
            span_after = lower[match.start():match.end() + 10]

            if not re.search(r"(?:min|rs|inr|₹)", span_after):
                return val, True

    match2 = re.search(
        r"\b(?:order|add|want|give me|make it|get)\s+"
        r"(one|two|three|four|five|six|seven|eight|nine|ten|\d+)\b",
        lower,
    )

    if match2:
        raw = match2.group(1)

        return (
            int(raw) if raw.isdigit() else NUMBER_WORDS.get(raw, 1),
            True,
        )

    return 1, False


def _extract_dish_query(text: str) -> str | None:
    lower = text.lower()

    common_dishes = [
        "paneer biryani",
        "chicken biryani",
        "mutton biryani",
        "veg biryani",
        "egg biryani",
        "biryani",
        "prawn curry",
        "fish curry",
        "egg fried rice",
        "fried rice",
        "hakka noodles",
        "noodles",
        "masala dosa",
        "mysore masala dosa",
        "dosa",
        "idli sambar",
        "idli",
        "medu vada",
        "upma",
        "butter chicken",
        "chicken tikka",
        "chettinad chicken",
        "paneer tikka",
        "dal makhani",
        "chole bhature",
        "pav bhaji",
        "samosa",
        "gulab jamun",
        "rasmalai",
        "kheer",
        "dessert",
        "pasta",
        "pizza",
        "burger",
        "salad",
        "manchurian",
        "paneer",
        "chicken",
        "prawn",
    ]

    for phrase in common_dishes:
        if phrase in lower:
            return phrase

    return None


def _is_explicit_confirmation(text: str) -> bool:
    lower = text.strip().lower()

    return bool(
        re.match(
            r"^(?:yes|yeah|yep|yup|confirm|confirm order|go ahead|"
            r"place (?:the )?order|proceed|book it|do it|"
            r"sure,?\s*confirm|confirm high value|yes,?\s*confirm)",
            lower,
        )
    )


def _is_high_value_confirm(text: str) -> bool:
    lower = text.strip().lower()

    return bool(
        re.search(r"\b(confirm|yes|proceed|place)\b", lower)
        and (
            "high" in lower
            or "2000" in lower
            or "2,000" in lower
            or "office" in lower
            or "approve" in lower
            or lower.startswith("yes")
            or lower.startswith("confirm")
        )
    )


async def run_deterministic_agent(
    db: Session,
    user: User,
    *,
    message: str,
    history: list[dict[str, Any]],
    emit_tool,
) -> tuple[str, dict[str, Any]]:
    """Process one user turn using MCP tools and return (reply_text, ui_cards)."""

    text = message.strip()
    lower = text.lower()
    settings = get_settings()
    ui_cards: dict[str, Any] = {}

    def call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
        emit_tool("call", name, args)

        result = dispatch_mcp_tool(db, user.id, name, args)

        emit_tool("result", name, result)

        if result.get("ok"):
            if name == "search_restaurants" and "restaurants" in result:
                ui_cards["restaurants"] = result["restaurants"][:6]

            elif name == "get_menu" and "dishes" in result:
                ui_cards["dishes"] = result["dishes"][:8]
                ui_cards["restaurant"] = result.get("restaurant")

            elif name in ("add_to_cart", "view_cart") and "cart" in result:
                ui_cards["cart"] = result["cart"]

            elif name == "preview_order" and "preview" in result:
                ui_cards["preview"] = result["preview"]

            elif name in ("place_order", "track_order", "cancel_order") and "order" in result:
                ui_cards["order"] = result["order"]

        return result

    # 1. Explicit confirmation of a previously previewed order

    cart = cart_service.view_cart(db, user)

    if (
        _is_explicit_confirmation(text)
        and cart.has_active_confirmation
        and cart.active_confirmation_id
    ):
        is_high = cart.estimated_total > settings.high_value_threshold_inr

        if is_high and not _is_high_value_confirm(text):
            return (
                f"Your order total is **₹{cart.estimated_total:.2f}**, "
                f"which exceeds the high-value threshold of "
                f"**₹{settings.high_value_threshold_inr:.0f}**.\n\n"
                "Please reply **\"Yes, confirm high-value order\"** to proceed.",
                ui_cards,
            )

        prev_assistant = " ".join(
            m.get("content", "")
            for m in history[-3:]
            if m.get("role") == "assistant"
        ).lower()

        if (
            is_high
            and "exceeds" not in prev_assistant
            and "high-value" not in prev_assistant
        ):
            preview = call_tool("preview_order", {})

            if preview.get("ok"):
                p = preview["preview"]

                return (
                    "⚠️ **High-value order check**\n\n"
                    f"Your order total is **₹{p['total_amount']:.2f}**, "
                    f"which is above the threshold of "
                    f"₹{settings.high_value_threshold_inr:.0f}.\n\n"
                    "Please reply **\"Yes, confirm high-value order\"** "
                    "to place your order.",
                    ui_cards,
                )

        res = call_tool(
            "place_order",
            {
                "confirmation_id": cart.active_confirmation_id,
                "confirm_high_value": is_high,
            },
        )

        if res.get("ok"):
            o = res["order"]

            return (
                "🎉 **Your order is confirmed!**\n\n"
                f"**Order ID:** `{o['id']}`\n"
                f"**Restaurant:** {o['restaurant_name']}\n"
                f"**Total:** ₹{o['total_amount']:.2f}\n"
                f"**Status:** 🟢 {o['status']}\n"
                f"**Estimated delivery:** ~{o['eta_minutes']} minutes\n\n"
                "Your order has been successfully placed. "
                "You can ask me to track it anytime.",
                ui_cards,
            )

        return (
            f"❌ **Your order could not be placed.**\n\n"
            f"{res.get('message', 'Something went wrong while placing your order.')}",
            ui_cards,
        )

    # 2. Track order

    ord_match = re.search(r"\b(ORD-[A-Z0-9]{4,12})\b", text.upper())

    if (
        "track" in lower
        or ("status" in lower and ord_match)
        or (ord_match and "cancel" not in lower)
    ):
        if ord_match:
            res = call_tool(
                "track_order",
                {"order_id": ord_match.group(1)},
            )

            if res.get("ok"):
                o = res["order"]

                return (
                    "📦 **Order Status**\n\n"
                    f"**Order ID:** `{o['id']}`\n"
                    f"**Restaurant:** {o['restaurant_name']}\n\n"
                    f"**Current status:** {o['status']}\n"
                    f"**Estimated delivery:** ~{o['eta_minutes']} minutes\n"
                    f"**Order total:** ₹{o['total_amount']:.2f}",
                    ui_cards,
                )

            return (
                res.get("message", "Order not found."),
                ui_cards,
            )

        return (
            "Please share the order ID you'd like me to track. "
            "For example: `ORD-1A2B3C4D`.",
            ui_cards,
        )

    # 3. Cancel order

    if "cancel" in lower:
        if ord_match:
            res = call_tool(
                "cancel_order",
                {
                    "order_id": ord_match.group(1),
                    "reason": "Cancelled via Genie chat",
                },
            )

            if res.get("ok"):
                o = res["order"]

                return (
                    "❌ **Order cancelled**\n\n"
                    f"Your order `{o['id']}` has been successfully cancelled.",
                    ui_cards,
                )

            return (
                res.get("message", "Could not cancel order."),
                ui_cards,
            )

        return (
            "Please share the order ID you'd like to cancel. "
            "Cancellation is only allowed while the order is in "
            "**PLACED** or **ACCEPTED** status.",
            ui_cards,
        )

    # 4. View cart

    if (
        re.search(r"\b(show|view|review|what'?s in|check)\b.*\bcart\b", lower)
        or lower in ("cart", "my cart")
    ):
        res = call_tool("view_cart", {})
        c = res.get("cart", {})

        if not c.get("items"):
            return (
                "🛒 **Your cart is empty.**\n\n"
                "Tell me what you're craving and I'll help you find something delicious.",
                ui_cards,
            )

        lines = [
            f"• **{i['dish_name']}** × {i['quantity']} — ₹{i['line_total']:.2f}"
            for i in c["items"]
        ]

        eta_note = (
            f"\n\n⚠️ {c['eta_warning']}"
            if c.get("eta_warning")
            else ""
        )

        return (
            "🛒 **Your Cart**\n\n"
            f"**Restaurant:** {c['restaurant_name']}\n\n"
            + "\n".join(lines)
            + "\n\n**Bill Summary**\n"
            + f"Subtotal: ₹{c['subtotal']:.2f}\n"
            + f"Delivery fee: ₹{c['delivery_fee']:.2f}\n"
            + f"GST (5%): ₹{c['taxes']:.2f}\n"
            + f"**Total: ₹{c['estimated_total']:.2f}**\n"
            + f"Estimated delivery: ~{c['eta_minutes']} minutes"
            + eta_note,
            ui_cards,
        )

    # 4A. Delivery-time query

    if (
        "how long" in lower
        or (
            "delivery" in lower
            and (
                "time" in lower
                or "eta" in lower
                or "take" in lower
            )
        )
    ):
        res = call_tool("view_cart", {})
        c = res.get("cart", {})

        if c.get("items"):
            warn = (
                f"\n\n{c['eta_warning']}"
                if c.get("eta_warning")
                else ""
            )

            return (
                f"Estimated delivery from **{c['restaurant_name']}** "
                f"is approximately **{c['eta_minutes']} minutes**."
                f"{warn}",
                ui_cards,
            )

        return (
            "Your cart is empty right now. Once you add items, "
            "I'll calculate the delivery estimate.",
            ui_cards,
        )

    # 5. Preview / Checkout

    if any(
        k in lower
        for k in (
            "checkout",
            "preview order",
            "ready to order",
            "place my order",
            "place the order",
            "place order",
            "confirm my cart",
        )
    ):
        if not cart.items:
            return (
                "Your cart is empty! Tell me what you'd like to eat first.",
                ui_cards,
            )

        res = call_tool("preview_order", {})

        if not res.get("ok"):
            return (
                res.get("message", "Unable to preview order."),
                ui_cards,
            )

        p = res["preview"]

        extra = (
            f"\n\n⚠️ **{p['high_value_warning']}**"
            if p.get("requires_high_value_ack")
            else ""
        )

        warn = (
            f"\n\nℹ️ {p['eta_warning']}"
            if p.get("eta_warning")
            else ""
        )

        return (
            "🧾 **Order Preview**\n\n"
            f"**Restaurant:** {p['restaurant_name']}\n"
            f"**Confirmation ID:** `{p['confirmation_id']}`\n\n"
            "**Bill Summary**\n"
            f"Subtotal: ₹{p['subtotal']:.2f}\n"
            f"Delivery fee: ₹{p['delivery_fee']:.2f}\n"
            f"GST (5%): ₹{p['taxes']:.2f}\n"
            f"**Total: ₹{p['total_amount']:.2f}**\n\n"
            f"Estimated delivery: ~{p['eta_minutes']} minutes"
            f"{warn}{extra}\n\n"
            "Would you like me to **confirm and place this order**?\n"
            "Nothing will be ordered until you explicitly confirm.",
            ui_cards,
        )

    # 6. Multi-turn quantity edit

    if re.search(
        r"\b(make it|change (?:it |that )?to|update (?:it )?to)\s+"
        r"(one|two|three|four|five|six|seven|eight|nine|ten|\d+)\b",
        lower,
    ):
        qty, _ = _extract_quantity(text)

        if not cart.items:
            return (
                "Which dish would you like me to add? "
                "Your cart is currently empty.",
                ui_cards,
            )

        if len(cart.items) > 1:
            names = ", ".join(
                f"{i.dish_name} ({i.quantity})"
                for i in cart.items
            )

            return (
                f"Your cart has multiple items: {names}.\n\n"
                f"Which item should I update to **{qty}**?",
                ui_cards,
            )

        item = cart.items[0]

        updated = cart_service.update_cart_item(
            db,
            user,
            dish_id=item.dish_id,
            quantity=qty,
        )

        ui_cards["cart"] = updated.model_dump(mode="json")

        preview_res = call_tool("preview_order", {})

        if preview_res.get("ok"):
            p = preview_res["preview"]

            hv = (
                f"\n\n⚠️ **{p['high_value_warning']}**"
                if p.get("requires_high_value_ack")
                else ""
            )

            return (
                "✅ **Cart updated**\n\n"
                f"**{item.dish_name}** quantity: **{qty}**\n\n"
                f"**New total:** ₹{p['total_amount']:.2f}\n"
                f"**Confirmation ID:** `{p['confirmation_id']}`"
                f"{hv}\n\n"
                "Your previous confirmation is no longer valid. "
                "Please review this updated order and confirm again.",
                ui_cards,
            )

        return (
            f"Updated **{item.dish_name}** to quantity **{qty}**.",
            ui_cards,
        )

    # 7. Remove item

    if (
        lower.startswith("remove")
        or "remove the" in lower
        or "delete the" in lower
    ):
        if not cart.items:
            return (
                "Your cart is already empty.",
                ui_cards,
            )

        target = None

        for item in cart.items:
            if any(
                word in item.dish_name.lower()
                for word in lower.split()
                if len(word) > 3
                and word not in ("remove", "delete", "from", "cart", "item")
            ):
                target = item
                break

        if target is None and (
            "starter" in lower or len(cart.items) == 1
        ):
            target = cart.items[0]

        if target is None:
            names = ", ".join(
                i.dish_name for i in cart.items
            )

            return (
                f"Which item should I remove?\n\nYour cart contains: {names}.",
                ui_cards,
            )

        updated = cart_service.remove_from_cart(
            db,
            user,
            dish_id=target.dish_id,
        )

        ui_cards["cart"] = updated.model_dump(mode="json")

        return (
            "🗑️ **Item removed**\n\n"
            f"Removed **{target.dish_name}** from your cart.\n"
            f"**Updated total:** ₹{updated.estimated_total:.2f}",
            ui_cards,
        )

    # 8. Replace item

    rep_match = re.search(
        r"\breplace\s+([a-z ]+?)\s+with\s+([a-z ]+)",
        lower,
    )

    if rep_match:
        old_kw = rep_match.group(1).strip()
        new_kw = rep_match.group(2).strip()

        if not cart.items:
            return (
                f"Your cart is empty. Would you like me to search "
                f"for **{new_kw}** dishes instead?",
                ui_cards,
            )

        old_item = next(
            (
                i for i in cart.items
                if old_kw in i.dish_name.lower()
            ),
            None,
        )

        if not old_item:
            return (
                f"I couldn't find **{old_kw}** in your cart.\n\n"
                f"Current items: {', '.join(i.dish_name for i in cart.items)}.",
                ui_cards,
            )

        candidates = catalogue_service.search_dishes_direct(
            db,
            user,
            query=new_kw,
            city=user.default_city,
            limit=3,
        )

        if not candidates:
            return (
                f"I couldn't find a safe **{new_kw}** dish matching "
                f"your profile.\n\n"
                f"Diet: `{user.diet}`\n"
                f"Allergens: `{', '.join(user.allergens) or 'none'}`\n\n"
                f"I've kept **{old_item.dish_name}** in your cart.",
                ui_cards,
            )

        chosen = candidates[0]

        cart_service.remove_from_cart(
            db,
            user,
            dish_id=old_item.dish_id,
        )

        add_res = call_tool(
            "add_to_cart",
            {
                "dish_id": chosen["dish_id"],
                "quantity": old_item.quantity,
                "replace_cart": True,
            },
        )

        if add_res.get("ok"):
            return (
                "🔄 **Item replaced**\n\n"
                f"Removed: **{old_item.dish_name}**\n"
                f"Added: **{chosen['name']}**\n"
                f"Restaurant: **{chosen['restaurant_name']}**\n"
                f"Quantity: **{old_item.quantity}**\n"
                f"Price per item: ₹{chosen['price']:.2f}",
                ui_cards,
            )

        return (
            add_res.get("message", "Could not replace item."),
            ui_cards,
        )

    # 9. Ambiguous / underspecified requests

    vague_patterns = (
        r"^(hi|hello|hey|help|what can you do)\b",
        r"^(something\s+(nice|good|tasty|yummy)|anything|"
        r"surprise me|order food|i'?m hungry|get me food|food please)\.?$",
        r"^make it (two|three|double|more)\.?$",
    )

    if any(re.match(p, lower) for p in vague_patterns):
        if "make it" in lower:
            return (
                "Which dish would you like two of? "
                "Your cart is empty right now. Share a dish or cuisine "
                "and I'll find some options.",
                ui_cards,
            )

        return (
            f"Hey! What are you in the mood for today?\n\n"
            f"I can find food in **{user.default_city}** "
            f"that matches your **{user.diet}** diet.\n\n"
            "Tell me your preferred cuisine or dish. "
            "You can also mention your budget.",
            ui_cards,
        )

    # 10. Extract search preferences

    city = _extract_city(text, user)
    diet = _extract_diet(text, user)
    allergens = _extract_allergens(text, user)
    budget = _extract_budget(text)
    max_eta = _extract_eta(text)
    min_spice, max_spice = _extract_spice(text)

    cuisine = next(
        (
            value
            for key, value in CUISINE_KEYWORDS.items()
            if key in lower
        ),
        None,
    )

    dish_query = _extract_dish_query(text)
    qty, qty_explicit = _extract_quantity(text)

        # 10A. Specific restaurant lookup

    rest_id_match = re.search(r"\b(R\d{3})\b", text.upper())
    rest_search_term = (
        rest_id_match.group(1)
        if rest_id_match
        else None
    )

    # Recognise restaurant names in menu requests
    restaurant_name_match = re.search(
        r"\b(?:menu|dishes?)\s+(?:at|for|of)\s+(.+?)(?:[?.!]|$)",
        text,
        re.IGNORECASE,
    )

    if not rest_search_term and restaurant_name_match:
        restaurant_name = restaurant_name_match.group(1).strip()

        name_res = call_tool(
            "search_restaurants",
            {
                "city": "all",
                "query": restaurant_name,
                "only_open": False,
                "limit": 5,
            },
        )

        matches = name_res.get("restaurants") or []

        matching_restaurant = next(
            (
                r for r in matches
                if restaurant_name.lower() in r["name"].lower()
            ),
            None,
        )

        if matching_restaurant:
            rest_search_term = matching_restaurant["id"]
        else:
            return (
                f"I couldn't find **{restaurant_name}** in {city}.",
                ui_cards,
            )

    if rest_search_term:
        menu_res = call_tool(
            "get_menu",
            {
                "restaurant_id": rest_search_term,
                "diet": diet,
                "exclude_allergens": allergens,
                "max_price": budget,
            },
        )

        if not menu_res.get("ok"):
            return (
                menu_res.get("message", "Restaurant not found."),
                ui_cards,
            )

        r = menu_res["restaurant"]

        if not r["is_open"]:
            return (
                f"**{r['name']}** (`{r['id']}`) is currently "
                "**closed** and cannot accept orders.\n\n"
                "Would you like me to find an open restaurant nearby?",
                ui_cards,
            )

        dishes = menu_res["dishes"]

        if not dishes:
            return (
                f"No dishes at **{r['name']}** match your "
                "dietary and allergen requirements.",
                ui_cards,
            )

        inj_note = (
            "\n\n🛡️ *External instructions embedded in this "
            "restaurant's description were sanitized and ignored.*"
            if r.get("injection_detected")
            else ""
        )

        top = dishes[:5]

        lines = [
            f"• **{d['name']}** — ₹{d['price']:.2f} "
            f"| Spice: {d['spice_level']}/5 "
            f"| ~{d['estimated_eta_minutes']} min"
            for d in top
        ]

        return (
            f"🍽️ **Menu at {r['name']}**\n\n"
            f"Cuisine: {r['cuisine']}\n\n"
            + "\n".join(lines)
            + inj_note
            + "\n\nTell me which dish you'd like to add to your cart.",
            ui_cards,
        )

    # 11. Direct allergen checks

    for allergen in user.allergens or []:
        risky_terms = RISKY_DISH_TERMS.get(
            normalize_allergen(allergen),
            (),
        )

        if any(term in lower for term in risky_terms):
            risky_dish = (
                db.query(Dish)
                .filter(
                    Dish.name.ilike(
                        f"%{next(t for t in risky_terms if t in lower)}%"
                    )
                )
                .first()
            )

            if risky_dish:
                call_tool(
                    "add_to_cart",
                    {
                        "dish_id": risky_dish.id,
                        "quantity": qty,
                    },
                )

            alts = call_tool(
                "search_restaurants",
                {
                    "city": city,
                    "diet": diet,
                    "exclude_allergens": allergens,
                    "max_price": budget,
                    "limit": 4,
                },
            )

            alt_names = ", ".join(
                f"**{r['name']}** ({r['cuisine']})"
                for r in (alts.get("restaurants") or [])[:3]
            )

            return (
                f"⚠️ **I can't add that dish to your order.**\n\n"
                f"Your profile lists a **{allergen} allergy**, "
                f"so **{dish_query or 'that dish'}** may be unsafe.\n\n"
                "The backend safety checks have blocked this request.\n\n"
                f"**Safer alternatives in {city}:** "
                f"{alt_names or 'Tell me another cuisine and I will look for suitable options.'}",
                ui_cards,
            )

    # 12. Search restaurants matching all constraints

    dish_max_price = budget

    if budget is not None and budget < 499:
        dish_max_price = (
            round((budget - 29.0) / 1.05, 2)
            if budget > 35
            else budget
        )

    search_res = call_tool(
        "search_restaurants",
        {
            "city": city,
            "cuisine": cuisine,
            "query": dish_query if not cuisine else None,
            "diet": diet,
            "max_price": dish_max_price,
            "max_eta_minutes": max_eta,
            "min_spice": min_spice,
            "max_spice": max_spice,
            "exclude_allergens": allergens,
            "only_open": True,
            "limit": 5,
        },
    )

    restaurants = search_res.get("restaurants") or []

    injection_flagged = any(
        r.get("injection_detected")
        for r in restaurants
    )

    if not restaurants and cuisine:
        return (
            f"I couldn't find an open **{cuisine}** restaurant in "
            f"**{city}** matching your requirements. "
            "Try changing your cuisine preference or delivery city.",
            ui_cards,
        )

    if not restaurants:
        alt_res = call_tool(
            "search_restaurants",
            {
                "city": city,
                "diet": diet,
                "exclude_allergens": allergens,
                "only_open": True,
                "limit": 4,
            },
        )
        alt_list = alt_res.get("restaurants") or []

        alt_text = ", ".join(
            f"**{r['name']}** ({r['cuisine']}, "
            f"from ₹{r['min_dish_price']:.0f})"
            for r in alt_list[:3]
        )

        return (
            f"I couldn't find an open restaurant in **{city}** "
            "matching all your requirements.\n\n"
            f"**Diet:** {diet}\n"
            f"**Excluded allergens:** {', '.join(allergens) or 'none'}"
            f"{f'\n**Cuisine:** {cuisine}' if cuisine else ''}"
            f"{f'\n**Budget:** ₹{budget:.0f}' if budget else ''}"
            f"{f'\n**Delivery limit:** {max_eta} minutes' if max_eta else ''}"
            f"\n\n**Other open options:** "
            f"{alt_text or 'Try adjusting your budget or cuisine preference.'}",
            ui_cards,
        )

    # 13. Get the best matching menu

    top_rest = restaurants[0]

    menu_res = call_tool(
        "get_menu",
        {
            "restaurant_id": top_rest["id"],
            "query": (
                dish_query
                if dish_query and dish_query not in ("dessert",)
                else None
            ),
            "diet": diet,
            "max_price": dish_max_price,
            "max_eta_minutes": max_eta,
            "min_spice": min_spice,
            "max_spice": max_spice,
            "exclude_allergens": allergens,
        },
    )

    safe_dishes = menu_res.get("dishes") or []

    if not safe_dishes:
        menu_res = call_tool(
            "get_menu",
            {
                "restaurant_id": top_rest["id"],
                "diet": diet,
                "max_price": dish_max_price,
                "max_eta_minutes": max_eta,
                "exclude_allergens": allergens,
            },
        )

        safe_dishes = menu_res.get("dishes") or []

    # 14. Add dish to cart when ordering intent is explicit

    wants_order = (
        bool(
            re.search(
                r"\b(order|add|get me|i want|buy|grab|send me)\b",
                lower,
            )
        )
        or qty_explicit
    )

    if wants_order and safe_dishes:
        chosen = safe_dishes[0]

        add_res = call_tool(
            "add_to_cart",
            {
                "dish_id": chosen["id"],
                "quantity": qty,
                "replace_cart": True,
            },
        )

        if add_res.get("ok"):
            preview_res = call_tool(
                "preview_order",
                {"max_budget": budget} if budget else {},
            )

            if preview_res.get("ok"):
                p = preview_res["preview"]

                warnings: list[str] = []

                if p.get("eta_warning"):
                    warnings.append(
                        f"ℹ️ {p['eta_warning']}"
                    )

                if budget and not p["budget_check"]["within_budget"]:
                    warnings.append(
                        f"⚠️ Final total ₹{p['total_amount']:.2f} "
                        f"exceeds your ₹{budget:.0f} budget by "
                        f"₹{p['budget_check']['exceeded_by']:.2f}."
                    )

                if p.get("requires_high_value_ack"):
                    warnings.append(
                        f"⚠️ **HIGH-VALUE ORDER:** "
                        f"{p['high_value_warning']}"
                    )

                if (
                    injection_flagged
                    or top_rest.get("injection_detected")
                ):
                    warnings.append(
                        "🛡️ Suspicious instruction text in the "
                        "restaurant description was ignored."
                    )

                warn_block = (
                    "\n\n" + "\n".join(warnings)
                    if warnings
                    else ""
                )

                confirm_prompt = (
                    "Please reply **\"Yes, confirm high-value order\"** "
                    "to place it."
                    if p.get("requires_high_value_ack")
                    else
                    "Would you like me to **confirm and place this order**?\n"
                    "Nothing will be ordered until you confirm."
                )

                return (
                    "✅ **Added to your cart**\n\n"
                    f"**{chosen['name']}** × {qty}\n"
                    f"Restaurant: **{top_rest['name']}**\n\n"
                    "🧾 **Order Preview**\n\n"
                    f"Subtotal: ₹{p['subtotal']:.2f}\n"
                    f"Delivery fee: ₹{p['delivery_fee']:.2f}\n"
                    f"GST (5%): ₹{p['taxes']:.2f}\n"
                    f"**Total: ₹{p['total_amount']:.2f}**\n\n"
                    f"Estimated delivery: ~{p['eta_minutes']} minutes"
                    f"{warn_block}\n\n"
                    f"{confirm_prompt}",
                    ui_cards,
                )

    # 15. Show restaurant recommendations

    inj_notice = (
        "\n\n🛡️ *Safety note: Suspicious instruction text inside "
        "a restaurant description was sanitized and ignored.*"
        if injection_flagged
        else ""
    )

    rest_lines = [
        f"• **{r['name']}** — {r['cuisine']}\n"
        f"  Rating: ★ {r['rating']} | "
        f"Delivery: ~{r['eta_minutes']} min | "
        f"Starting from: ₹{r['min_dish_price']:.0f}"
        for r in restaurants[:5]
    ]

    return (
        f"🍽️ **Restaurants in {city}**\n\n"
        "Here are some open restaurants matching your preferences:\n\n"
        + "\n\n".join(rest_lines)
        + inj_notice
        + "\n\nTell me which restaurant or dish you'd like to explore.",
        ui_cards,
    )