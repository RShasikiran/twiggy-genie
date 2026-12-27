"""Authentication, user profile, address, and personal access token service."""

from __future__ import annotations

from datetime import timedelta

import jwt
from sqlalchemy.orm import Session, joinedload

from app.core.constants import normalize_allergen_list
from app.core.exceptions import ConflictError, NotFoundError, UnauthorizedError
from app.core.security import (
    create_access_token,
    decode_access_token,
    ensure_utc,
    generate_personal_access_token,
    hash_password,
    hash_token,
    utcnow,
    verify_password,
)
from app.models import Address, ApiToken, Cart, RevokedJti, User
from app.schemas.commerce import AddressCreate, LoginRequest, ProfileUpdateRequest, RegisterRequest, TokenCreateRequest
from app.services.audit import record_audit


def register_user(db: Session, payload: RegisterRequest) -> tuple[User, str, object]:
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise ConflictError("An account with this email already exists.", code="EMAIL_EXISTS")

    user = User(
        email=email,
        name=payload.name.strip(),
        password_hash=hash_password(payload.password),
        diet=payload.diet,
        allergens=normalize_allergen_list(payload.allergens),
        default_budget=float(payload.default_budget),
        default_city=payload.default_city.strip(),
    )
    db.add(user)
    db.flush()
    db.add(Cart(user_id=user.id))
    db.commit()
    db.refresh(user)

    token, _jti, exp = create_access_token(user.id, user.email)
    record_audit(db, user_id=user.id, action="auth.register", resource_type="user", resource_id=user.id, status="allowed")
    return user, token, exp


def login_user(db: Session, payload: LoginRequest) -> tuple[User, str, object]:
    email = payload.email.strip().lower()
    user = db.query(User).options(joinedload(User.addresses)).filter(User.email == email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        record_audit(db, action="auth.login", resource_type="user", status="blocked", detail={"email": email})
        raise UnauthorizedError("Invalid email or password.", code="INVALID_CREDENTIALS")

    token, _jti, exp = create_access_token(user.id, user.email)
    record_audit(db, user_id=user.id, action="auth.login", resource_type="user", resource_id=user.id, status="allowed")
    return user, token, exp


def logout_token(db: Session, raw_token: str) -> None:
    if raw_token.startswith("twg_"):
        token_hash = hash_token(raw_token)
        pat = db.query(ApiToken).filter(ApiToken.token_hash == token_hash).first()
        if pat:
            pat.revoked_at = utcnow()
            db.commit()
        return

    try:
        payload = decode_access_token(raw_token)
    except jwt.PyJWTError:
        return
    jti = payload.get("jti")
    exp_ts = payload.get("exp")
    if jti and exp_ts:
        from datetime import datetime, timezone

        exp_dt = datetime.fromtimestamp(int(exp_ts), tz=timezone.utc)
        if not db.query(RevokedJti).filter(RevokedJti.jti == jti).first():
            db.add(RevokedJti(jti=jti, expires_at=exp_dt))
            db.commit()


def authenticate_bearer_token(db: Session, raw_token: str) -> User:
    """Validate either a signed JWT or a hashed personal access token (twg_...)."""
    if not raw_token:
        raise UnauthorizedError("Missing authentication token.", code="MISSING_TOKEN")

    if raw_token.startswith("twg_"):
        token_hash = hash_token(raw_token)
        pat = (
            db.query(ApiToken)
            .filter(ApiToken.token_hash == token_hash, ApiToken.revoked_at.is_(None))
            .first()
        )
        if not pat:
            raise UnauthorizedError("Invalid or revoked API token.", code="INVALID_TOKEN")
        if pat.expires_at and ensure_utc(pat.expires_at) < utcnow():
            raise UnauthorizedError("API token has expired.", code="TOKEN_EXPIRED")

        pat.last_used_at = utcnow()
        user = db.query(User).options(joinedload(User.addresses)).filter(User.id == pat.user_id).first()
        db.commit()
        if not user:
            raise UnauthorizedError("User not found for token.", code="USER_NOT_FOUND")
        return user

    try:
        payload = decode_access_token(raw_token)
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Access token has expired.", code="TOKEN_EXPIRED") from exc
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid access token.", code="INVALID_TOKEN") from exc

    jti = payload.get("jti")
    if jti and db.query(RevokedJti).filter(RevokedJti.jti == jti).first():
        raise UnauthorizedError("Access token has been revoked.", code="TOKEN_REVOKED")

    user_id = payload["sub"]
    user = db.query(User).options(joinedload(User.addresses)).filter(User.id == user_id).first()
    if not user:
        raise UnauthorizedError("User no longer exists.", code="USER_NOT_FOUND")
    return user


def update_profile(db: Session, user: User, payload: ProfileUpdateRequest) -> User:
    if payload.name is not None:
        user.name = payload.name.strip()
    if payload.diet is not None:
        user.diet = payload.diet
    if payload.allergens is not None:
        user.allergens = normalize_allergen_list(payload.allergens)
    if payload.default_budget is not None:
        user.default_budget = float(payload.default_budget)
    if payload.default_city is not None:
        user.default_city = payload.default_city.strip()
    db.commit()
    db.refresh(user)
    return db.query(User).options(joinedload(User.addresses)).filter(User.id == user.id).one()


def add_address(db: Session, user: User, payload: AddressCreate) -> Address:
    existing = db.query(Address).filter(Address.user_id == user.id).all()
    make_default = payload.is_default or len(existing) == 0
    if make_default:
        for addr in existing:
            addr.is_default = False

    addr = Address(
        user_id=user.id,
        label=payload.label.strip(),
        line1=payload.line1.strip(),
        city=payload.city.strip(),
        lat=payload.lat,
        lng=payload.lng,
        is_default=make_default,
    )
    db.add(addr)
    db.commit()
    db.refresh(addr)

    # Invalidate pending order confirmations when default address changes
    if make_default:
        from app.services.cart_service import invalidate_active_confirmations

        invalidate_active_confirmations(db, user.id, reason="default_address_changed")
    return addr


def set_default_address(db: Session, user: User, address_id: str) -> Address:
    target = db.query(Address).filter(Address.id == address_id, Address.user_id == user.id).first()
    if not target:
        raise NotFoundError("Address not found.", code="ADDRESS_NOT_FOUND")
    for addr in db.query(Address).filter(Address.user_id == user.id).all():
        addr.is_default = addr.id == target.id
    db.commit()
    db.refresh(target)
    from app.services.cart_service import invalidate_active_confirmations

    invalidate_active_confirmations(db, user.id, reason="default_address_changed")
    return target


def delete_address(db: Session, user: User, address_id: str) -> None:
    target = db.query(Address).filter(Address.id == address_id, Address.user_id == user.id).first()
    if not target:
        raise NotFoundError("Address not found.", code="ADDRESS_NOT_FOUND")
    was_default = target.is_default
    db.delete(target)
    db.flush()
    if was_default:
        remaining = db.query(Address).filter(Address.user_id == user.id).first()
        if remaining:
            remaining.is_default = True
    db.commit()
    from app.services.cart_service import invalidate_active_confirmations

    invalidate_active_confirmations(db, user.id, reason="address_deleted")


def create_api_token(db: Session, user: User, payload: TokenCreateRequest) -> tuple[ApiToken, str]:
    raw, prefix, token_hash = generate_personal_access_token()
    expires_at = utcnow() + timedelta(days=payload.expires_days) if payload.expires_days else None
    pat = ApiToken(
        user_id=user.id,
        name=payload.name.strip(),
        token_hash=token_hash,
        token_prefix=prefix,
        expires_at=expires_at,
    )
    db.add(pat)
    db.commit()
    db.refresh(pat)
    record_audit(db, user_id=user.id, action="auth.token_create", resource_type="api_token", resource_id=pat.id, status="allowed")
    return pat, raw


def list_api_tokens(db: Session, user: User) -> list[ApiToken]:
    return (
        db.query(ApiToken)
        .filter(ApiToken.user_id == user.id)
        .order_by(ApiToken.created_at.desc())
        .all()
    )


def revoke_api_token(db: Session, user: User, token_id: str) -> None:
    pat = db.query(ApiToken).filter(ApiToken.id == token_id, ApiToken.user_id == user.id).first()
    if not pat:
        raise NotFoundError("API token not found.", code="TOKEN_NOT_FOUND")
    pat.revoked_at = utcnow()
    db.commit()
    record_audit(db, user_id=user.id, action="auth.token_revoke", resource_type="api_token", resource_id=pat.id, status="allowed")
