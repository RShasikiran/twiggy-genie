"""Evaluation token endpoint for automated challenge testing."""

from __future__ import annotations

import secrets
import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.commerce import EvalTokenRequest, RegisterRequest
from app.services import auth_service

router = APIRouter(prefix="/eval", tags=["evaluation"])


@router.post("/token")
def create_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
):
    unique_id = uuid.uuid4().hex

    registration = RegisterRequest(
        email=f"eval-{unique_id}@twiggygenie.com",
        name="Evaluation User",
        password=secrets.token_urlsafe(24),
        diet=payload.diet,
        allergens=payload.allergens,
        default_budget=payload.budget,
        default_city=payload.city,
    )

    user, token, _expires_at = auth_service.register_user(
        db, registration
    )

    return {"token": token}