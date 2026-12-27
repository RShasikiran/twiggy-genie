"""Database initialization and idempotent dataset seeding script."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from sqlalchemy.orm import Session

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import DATA_DIR, get_settings
from app.core.security import hash_password
from app.db.session import Base, SessionLocal, engine
from app.models import Address, Cart, Dish, Restaurant, User


def create_tables() -> None:
    Base.metadata.create_all(bind=engine)


def seed_catalogue(db: Session) -> tuple[int, int]:
    """Idempotently load restaurants (R001-R120) and dishes (D0001-D3000)."""
    restaurants_path = DATA_DIR / "restaurants.json"
    dishes_path = DATA_DIR / "dishes.json"

    with restaurants_path.open("r", encoding="utf-8") as fh:
        restaurants_data = json.load(fh)
    with dishes_path.open("r", encoding="utf-8") as fh:
        dishes_data = json.load(fh)

    existing_r = {row[0] for row in db.query(Restaurant.id).all()}
    new_restaurants = 0
    for r in restaurants_data:
        if r["id"] in existing_r:
            continue
        db.add(
            Restaurant(
                id=r["id"],
                name=r["name"],
                city=r["city"],
                cuisine=r["cuisine"],
                description=r.get("description", ""),
                lat=float(r["lat"]),
                lng=float(r["lng"]),
                rating=float(r["rating"]),
                open_hours=r.get("open_hours", "10:00-23:00"),
                is_open=bool(r.get("is_open", True)),
                price_band=int(r.get("price_band", 2)),
            )
        )
        new_restaurants += 1

    db.flush()

    existing_d = {row[0] for row in db.query(Dish.id).all()}
    new_dishes = 0
    for d in dishes_data:
        if d["id"] in existing_d:
            continue
        db.add(
            Dish(
                id=d["id"],
                restaurant_id=d["restaurant_id"],
                name=d["name"],
                veg_type=d["veg_type"],
                jain_friendly=bool(d.get("jain_friendly", False)),
                spice_level=int(d.get("spice_level", 2)),
                allergens=list(d.get("allergens", [])),
                price=float(d["price"]),
                prep_minutes=int(d["prep_minutes"]),
                rating=float(d.get("rating", 4.0)),
            )
        )
        new_dishes += 1

    db.commit()
    return new_restaurants, new_dishes


def seed_demo_users(db: Session) -> int:
    """Create documented demo accounts for immediate testing (only if SEED_DEMO_USERS=true)."""
    settings = get_settings()
    if not settings.seed_demo_users:
        return 0

    demos = [
        {
            "email": "ananya@twiggy.demo",
            "name": "Ananya Rao",
            "diet": "veg",
            "allergens": ["peanut"],
            "default_budget": 450.0,
            "default_city": "Bengaluru",
            "address": {
                "label": "Home (Indiranagar)",
                "line1": "100 Feet Road, Indiranagar, Bengaluru",
                "city": "Bengaluru",
                "lat": 12.9784,
                "lng": 77.6408,
            },
        },
        {
            "email": "rohan@twiggy.demo",
            "name": "Rohan Kulkarni",
            "diet": "nonveg",
            "allergens": ["shellfish"],
            "default_budget": 600.0,
            "default_city": "Mumbai",
            "address": {
                "label": "Work (BKC)",
                "line1": "G Block, Bandra Kurla Complex, Mumbai",
                "city": "Mumbai",
                "lat": 19.0653,
                "lng": 72.8687,
            },
        },
        {
            "email": "meera@twiggy.demo",
            "name": "Meera Shah",
            "diet": "jain",
            "allergens": ["gluten"],
            "default_budget": 400.0,
            "default_city": "Pune",
            "address": {
                "label": "Home (Koregaon Park)",
                "line1": "Lane 6, Koregaon Park, Pune",
                "city": "Pune",
                "lat": 18.5362,
                "lng": 73.8939,
            },
        },
    ]

    created = 0
    for item in demos:
        if db.query(User).filter(User.email == item["email"]).first():
            continue
        user = User(
            email=item["email"],
            name=item["name"],
            password_hash=hash_password(settings.demo_user_password),
            diet=item["diet"],
            allergens=item["allergens"],
            default_budget=item["default_budget"],
            default_city=item["default_city"],
        )
        db.add(user)
        db.flush()
        addr = item["address"]
        db.add(
            Address(
                user_id=user.id,
                label=addr["label"],
                line1=addr["line1"],
                city=addr["city"],
                lat=addr["lat"],
                lng=addr["lng"],
                is_default=True,
            )
        )
        db.add(Cart(user_id=user.id))
        created += 1

    db.commit()
    return created


def init_and_seed() -> None:
    create_tables()
    db = SessionLocal()
    try:
        r_count, d_count = seed_catalogue(db)
        u_count = seed_demo_users(db)
        print(
            f"[init_db] Ready. Added {r_count} restaurants, {d_count} dishes, {u_count} demo users."
        )
    finally:
        db.close()


if __name__ == "__main__":
    init_and_seed()
