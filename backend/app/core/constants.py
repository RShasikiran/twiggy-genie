"""Domain constants for Twiggy Genie."""

from __future__ import annotations

SUPPORTED_CITIES = [
    "Bengaluru",
    "Mumbai",
    "Delhi",
    "Hyderabad",
    "Chennai",
    "Pune",
]

# Documented fallback coordinates (city centre) used ONLY when a user has no saved
# delivery address with lat/lng. Whenever used, responses explicitly mark
# eta_source="city_centre_fallback" and include an eta_warning.
CITY_CENTRE_COORDS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

# Average urban Indian food-delivery speed & handoff buffer for Haversine ETA calculation.
DELIVERY_SPEED_KMPH = 22.0
DELIVERY_PICKUP_BUFFER_MINUTES = 5
MIN_TRAVEL_MINUTES = 6

# Pricing rules (transparent, itemized so budget traps including fees are caught!)
DELIVERY_FEE_FLAT_INR = 29.0
FREE_DELIVERY_THRESHOLD_INR = 499.0
GST_RATE = 0.05  # 5% restaurant GST

# Order lifecycle
ORDER_STAGES = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
]
CANCELLABLE_STATES = {"PLACED", "ACCEPTED"}
TERMINAL_STATES = {"DELIVERED", "CANCELLED"}

# Diet hierarchy
VALID_DIETS = {"veg", "nonveg", "jain", "eggetarian"}

# Canonical allergens & aliases for strict server-side normalization
CANONICAL_ALLERGENS = {
    "peanut",
    "tree_nut",
    "dairy",
    "egg",
    "gluten",
    "shellfish",
    "soy",
}

ALLERGEN_ALIASES: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "pistachio": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "paneer": "dairy",
    "butter": "dairy",
    "ghee": "dairy",
    "cream": "dairy",
    "egg": "egg",
    "eggs": "egg",
    "gluten": "gluten",
    "wheat": "gluten",
    "maida": "gluten",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "seafood": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "tofu": "soy",
}

# Extra safety keywords checked against dish names in case a record omits an allergen tag
DISH_NAME_ALLERGEN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "peanut": ("peanut", "groundnut"),
    "shellfish": ("prawn", "shrimp", "crab", "lobster", "clam", "mussel", "oyster"),
    "egg": ("egg", "omelette", "omelet", "bhurji", "anda"),
    "dairy": ("paneer", "cheese", "butter", "ghee", "malai", "cream", "curd", "lassi", "milk", "raita", "kheer", "gulab jamun", "rasmalai"),
    "soy": ("soy", "soya", "tofu", "manchurian", "chilli paneer", "hakka"),
    "gluten": ("roti", "naan", "paratha", "kulcha", "bread", "pasta", "noodle", "rava", "samosa", "poori", "puri", "bhatura", "pizza", "burger", "wrap", "dosa", "roll"),
}


def normalize_allergen(raw: str) -> str:
    key = raw.strip().lower().replace("-", "_")
    return ALLERGEN_ALIASES.get(key, ALLERGEN_ALIASES.get(key.replace("_", " "), key))


def normalize_allergen_list(items: list[str] | None) -> list[str]:
    if not items:
        return []
    seen: list[str] = []
    for item in items:
        norm = normalize_allergen(str(item))
        if norm and norm not in seen:
            seen.append(norm)
    return seen
