from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models import AuditLog, User
from app.schemas.commerce import AddressCreate, AddressOut, ProfileUpdateRequest, UserOut
from app.services import auth_service

router = APIRouter(prefix="/profile", tags=["profile"])


@router.get("", response_model=UserOut)
def get_profile(user: User = Depends(get_current_user)):
    return UserOut.model_validate(user)


@router.put("", response_model=UserOut)
def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    updated = auth_service.update_profile(db, user, payload)
    return UserOut.model_validate(updated)


@router.get("/addresses", response_model=list[AddressOut])
def list_addresses(user: User = Depends(get_current_user)):
    return [AddressOut.model_validate(a) for a in user.addresses]


@router.post("/addresses", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
def create_address(
    payload: AddressCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    addr = auth_service.add_address(db, user, payload)
    return AddressOut.model_validate(addr)


@router.post("/addresses/{address_id}/default", response_model=AddressOut)
def make_default_address(
    address_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    addr = auth_service.set_default_address(db, user, address_id)
    return AddressOut.model_validate(addr)


@router.delete("/addresses/{address_id}", status_code=status.HTTP_200_OK)
def remove_address(
    address_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    auth_service.delete_address(db, user, address_id)
    return {"status": "deleted", "address_id": address_id}


@router.get("/audit-logs")
def get_my_audit_logs(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.user_id == user.id)
        .order_by(AuditLog.created_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": r.id,
            "action": r.action,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "status": r.status,
            "detail": r.detail,
            "created_at": r.created_at,
        }
        for r in rows
    ]
