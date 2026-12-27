import json
import shutil
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

# Project paths
BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent

sys.path.insert(0, str(BACKEND_DIR))

RESTAURANTS_FILE = PROJECT_DIR / "data" / "restaurants.json"
DISHES_FILE = PROJECT_DIR / "data" / "dishes.json"

# Cuisine-specific restaurant naming
NAME_PREFIXES = {
    "South Indian": "South Indian Kitchen",
    "North Indian": "North Indian Kitchen",
    "Biryani": "Biryani House",
    "Chinese": "Chinese Kitchen",
    "Street Food": "Street Food Corner",
    "Desserts": "Dessert House",
    "Seafood": "Coastal Kitchen",
    "Healthy": "Healthy Kitchen",
}

timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

print("\n=== TWIGGY GENIE DATA CORRECTION ===\n")

# 1. Load source data
with open(RESTAURANTS_FILE, encoding="utf-8") as f:
    restaurants = json.load(f)

with open(DISHES_FILE, encoding="utf-8") as f:
    dishes = json.load(f)

assert len(restaurants) == 120, "Unexpected restaurant count"
assert len(dishes) == 3000, "Unexpected dish count"

# 2. Verify every restaurant has 25 dishes
dish_counts = Counter(d["restaurant_id"] for d in dishes)

for restaurant in restaurants:
    assert dish_counts[restaurant["id"]] == 25, (
        f"Unexpected dish count for {restaurant['id']}"
    )

# 3. Verify cuisine classification against dish assignments
dish_groups = {
    "South Indian": {
        "Chettinad Chicken", "Idli Sambar", "Lemon Rice",
        "Masala Dosa", "Medu Vada", "Mysore Masala Dosa",
        "Rava Upma",
    },
    "North Indian": {
        "Aloo Paratha", "Butter Chicken", "Chole Bhature",
        "Dal Makhani", "Jeera Rice", "Kadai Paneer",
        "Paneer Butter Masala", "Rogan Josh",
    },
    "Biryani": {
        "Egg Biryani", "Hyderabadi Chicken Biryani",
        "Mutton Biryani", "Paneer Biryani", "Veg Dum Biryani",
    },
    "Chinese": {
        "Chilli Paneer", "Egg Fried Rice", "Kung Pao Chicken",
        "Schezwan Fried Rice", "Veg Hakka Noodles",
        "Veg Manchurian",
    },
    "Street Food": {
        "Bhel Puri", "Chicken Kathi Roll", "Dabeli",
        "Pani Puri", "Pav Bhaji", "Vada Pav",
    },
    "Desserts": {
        "Chocolate Brownie", "Fruit Custard", "Gulab Jamun",
        "Peanut Chikki", "Rasmalai",
    },
    "Seafood": {
        "Crab Masala", "Fish Fry", "Prawn Curry", "Veg Thali",
    },
    "Healthy": {
        "Grilled Chicken Bowl", "Millet Khichdi",
        "Paneer Tikka Salad", "Quinoa Salad", "Sprouts Chaat",
    },
}

dish_to_cuisine = {
    dish: cuisine
    for cuisine, dish_names in dish_groups.items()
    for dish in dish_names
}

assigned_dishes = defaultdict(list)

for dish in dishes:
    base_name = dish["name"].split(" (")[0]
    assigned_dishes[dish["restaurant_id"]].append(base_name)

# 4. Validate and prepare new names
changes = []

for restaurant in restaurants:
    rid = restaurant["id"]
    cuisine = restaurant["cuisine"]

    actual_cuisines = {
        dish_to_cuisine.get(name)
        for name in assigned_dishes[rid]
    }

    assert len(actual_cuisines) == 1, (
        f"Mixed or unknown cuisine detected for {rid}: {actual_cuisines}"
    )

    actual_cuisine = actual_cuisines.pop()

    assert actual_cuisine == cuisine, (
        f"Cuisine mismatch for {rid}: {cuisine} vs {actual_cuisine}"
    )

    prefix = NAME_PREFIXES[actual_cuisine]
    number = int(rid[1:])

    new_name = f"{prefix} {number}"

    changes.append({
        "id": rid,
        "old_name": restaurant["name"],
        "new_name": new_name,
        "cuisine": actual_cuisine,
        "city": restaurant["city"],
    })

# 5. Create backups before modifying anything
restaurant_backup = RESTAURANTS_FILE.with_name(
    f"restaurants_backup_{timestamp}.json"
)

dish_backup = DISHES_FILE.with_name(
    f"dishes_backup_{timestamp}.json"
)

shutil.copy2(RESTAURANTS_FILE, restaurant_backup)
shutil.copy2(DISHES_FILE, dish_backup)

print("JSON backups created.")

# 6. Identify SQLite database
from app.core.config import get_settings
from sqlalchemy.engine import make_url
from app.db.session import SessionLocal
from app.models.entities import Restaurant

database_url = make_url(get_settings().normalized_database_url)

assert database_url.get_backend_name() == "sqlite", (
    "This script expects SQLite."
)

database_path = Path(database_url.database)

assert database_path.exists(), (
    f"Database not found: {database_path}"
)

database_backup = database_path.with_name(
    f"{database_path.stem}_backup_{timestamp}{database_path.suffix}"
)

# Consistent SQLite backup
source_db = sqlite3.connect(str(database_path))
backup_db = sqlite3.connect(str(database_backup))

try:
    source_db.backup(backup_db)
finally:
    backup_db.close()
    source_db.close()

print("SQLite backup created.")

# 7. Update JSON restaurant records
changes_by_id = {item["id"]: item for item in changes}

for restaurant in restaurants:
    change = changes_by_id[restaurant["id"]]

    restaurant["name"] = change["new_name"]
    restaurant["description"] = (
        f"{change['cuisine']} favourites in "
        f"{change['city']}, cooked fresh."
    )

with open(RESTAURANTS_FILE, "w", encoding="utf-8") as f:
    json.dump(restaurants, f, indent=2, ensure_ascii=False)

# 8. Update existing database records
db = SessionLocal()

try:
    database_restaurants = db.query(Restaurant).all()

    assert len(database_restaurants) == 120, (
        f"Expected 120 database restaurants, found "
        f"{len(database_restaurants)}"
    )

    database_ids = {r.id for r in database_restaurants}
    json_ids = {r["id"] for r in restaurants}

    assert database_ids == json_ids, (
        "Database and JSON restaurant IDs do not match."
    )

    for restaurant in database_restaurants:
        change = changes_by_id[restaurant.id]

        restaurant.name = change["new_name"]
        restaurant.description = (
            f"{change['cuisine']} favourites in "
            f"{change['city']}, cooked fresh."
        )

    db.commit()

except Exception:
    db.rollback()

    # Restore original JSON if database update fails
    shutil.copy2(restaurant_backup, RESTAURANTS_FILE)
    raise

finally:
    db.close()

# 9. Final verification
with open(RESTAURANTS_FILE, encoding="utf-8") as f:
    verified_restaurants = json.load(f)

assert len(verified_restaurants) == 120
assert len(dishes) == 3000

print("\n=== CORRECTION COMPLETE ===")
print("Restaurants updated:", len(changes))
print("Dishes preserved:", len(dishes))
print("Restaurant IDs preserved: YES")
print("Cuisine classifications preserved: YES")
print("Database backup:", database_backup)
print("Restaurant JSON backup:", restaurant_backup)
print("Dish JSON backup:", dish_backup)

print("\nSample updated restaurants:")

for item in changes[:15]:
    print(
        item["id"],
        "|",
        item["old_name"],
        "->",
        item["new_name"],
        "|",
        item["cuisine"],
    )