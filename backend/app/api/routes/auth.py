from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import extract_bearer_token, get_current_user
from app.db.session import get_db
from app.models import User
from app.schemas.commerce import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    TokenCreateRequest,
    TokenCreatedResponse,
    TokenOut,
    UserOut,
)
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    user, token, exp = auth_service.register_user(db, payload)
    return AuthResponse(access_token=token, expires_at=exp, user=UserOut.model_validate(user))


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user, token, exp = auth_service.login_user(db, payload)
    return AuthResponse(access_token=token, expires_at=exp, user=UserOut.model_validate(user))


@router.post("/logout", status_code=status.HTTP_200_OK)
def logout(
    token: str = Depends(extract_bearer_token),
    db: Session = Depends(get_db),
):
    auth_service.logout_token(db, token)
    return {"status": "logged_out"}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return UserOut.model_validate(user)


@router.post("/tokens", response_model=TokenCreatedResponse, status_code=status.HTTP_201_CREATED)
def create_mcp_token(
    payload: TokenCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    pat, raw = auth_service.create_api_token(db, user, payload)
    return TokenCreatedResponse(
        id=pat.id,
        name=pat.name,
        token_prefix=pat.token_prefix,
        token=raw,
        expires_at=pat.expires_at,
        revoked_at=pat.revoked_at,
        last_used_at=pat.last_used_at,
        created_at=pat.created_at,
    )


@router.get("/tokens", response_model=list[TokenOut])
def list_mcp_tokens(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tokens = auth_service.list_api_tokens(db, user)
    return [
        TokenOut(
            id=t.id,
            name=t.name,
            token_prefix=t.token_prefix,
            expires_at=t.expires_at,
            revoked_at=t.revoked_at,
            last_used_at=t.last_used_at,
            created_at=t.created_at,
        )
        for t in tokens
    ]


@router.delete("/tokens/{token_id}", status_code=status.HTTP_200_OK)
def revoke_mcp_token(
    token_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    auth_service.revoke_api_token(db, user, token_id)
    return {"status": "revoked", "token_id": token_id}
