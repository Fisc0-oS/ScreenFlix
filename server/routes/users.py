from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth import (
    delete_all_sessions_for_user,
    find_user_by_username,
    hash_password,
    require_admin,
    validate_password_strength,
)
from ..models import User, get_db

router = APIRouter(prefix="/api/users", tags=["users"])


class CreateViewerPayload(BaseModel):
    username: str
    password: str


def _serialize(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "role": u.role,
        "must_change_password": u.must_change_password,
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }


@router.get("")
async def list_users(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    users = db.query(User).order_by(User.created_at.asc()).all()
    return {"items": [_serialize(u) for u in users]}


@router.post("")
async def create_viewer(
    payload: CreateViewerPayload,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    """Only ever creates viewer accounts - role is never taken from the
    request body, so there's no field a caller could set to mint another
    admin account."""
    username = payload.username.strip()
    if not username:
        raise HTTPException(422, "Username is required")
    if find_user_by_username(db, username):
        raise HTTPException(409, "That username is already taken")
    try:
        validate_password_strength(payload.password, username)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    user = User(username=username, password_hash=hash_password(payload.password), role="viewer")
    db.add(user)
    db.commit()
    db.refresh(user)
    return _serialize(user)


@router.delete("/{user_id}")
async def delete_user(user_id: str, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "User not found")
    if target.role == "admin":
        raise HTTPException(400, "Cannot delete an admin account")

    delete_all_sessions_for_user(db, target.id)
    db.delete(target)
    db.commit()
    return {"deleted": user_id}
