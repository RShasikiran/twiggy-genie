from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_optional_user
from app.db.session import get_db
from app.models import User
from app.schemas.commerce import MenuResponse, RestaurantOut
from app.services import catalogue_service

router = APIRouter(prefix="/restaurants", tags=["restaurants"])


@router.get("", response_model=list[RestaurantOut])
def list_restaurants(
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    q: str | None = Query(default=None, description="Search term for restaurant, cuisine, or dish"),
    diet: str | None = Query(default=None, description="veg | jain | eggetarian | nonveg"),
    veg_only: bool | None = Query(default=None),
    max_price: float | None = Query(default=None, gt=0),
    max_price_band: int | None = Query(default=None, ge=1, le=4),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, gt=0),
    min_spice: int | None = Query(default=None, ge=1, le=5),
    max_spice: int | None = Query(default=None, ge=1, le=5),
    exclude_allergens: str | None = Query(default=None, description="Comma-separated allergens"),
    only_open: bool = Query(default=True),
    limit: int = Query(default=20, ge=1, le=50),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    allergen_list = [a.strip() for a in exclude_allergens.split(",") if a.strip()] if exclude_allergens else None
    return catalogue_service.search_restaurants(
        db,
        user,
        city=city,
        cuisine=cuisine,
        query=q,
        diet=diet,
        veg_only=veg_only,
        max_price=max_price,
        max_price_band=max_price_band,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=allergen_list,
        only_open=only_open,
        limit=limit,
    )


@router.get("/{restaurant_id}", response_model=RestaurantOut)
def get_restaurant_detail(
    restaurant_id: str,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    return catalogue_service.get_restaurant(db, user, restaurant_id)


@router.get("/{restaurant_id}/menu", response_model=MenuResponse)
def get_restaurant_menu(
    restaurant_id: str,
    q: str | None = Query(default=None),
    diet: str | None = Query(default=None),
    max_price: float | None = Query(default=None, gt=0),
    max_eta_minutes: int | None = Query(default=None, gt=0),
    min_spice: int | None = Query(default=None, ge=1, le=5),
    max_spice: int | None = Query(default=None, ge=1, le=5),
    exclude_allergens: str | None = Query(default=None),
    include_unsafe: bool = Query(default=False),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    allergen_list = [a.strip() for a in exclude_allergens.split(",") if a.strip()] if exclude_allergens else None
    return catalogue_service.get_menu(
        db,
        user,
        restaurant_id,
        query=q,
        diet=diet,
        max_price=max_price,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        max_spice=max_spice,
        exclude_allergens=allergen_list,
        include_unsafe=include_unsafe,
    )
