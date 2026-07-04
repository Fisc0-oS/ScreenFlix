from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth import (
    authenticate,
    create_session,
    delete_all_sessions_for_user,
    delete_session,
    get_current_user,
    hash_password,
    validate_password_strength,
    verify_password,
)
from ..config import settings
from ..models import User, get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginPayload(BaseModel):
    username: str
    password: str


class ChangePasswordPayload(BaseModel):
    current_password: str
    new_password: str


def _serialize_user(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "role": u.role,
        "must_change_password": u.must_change_password,
    }


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_lifetime_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.post("/login")
async def login(payload: LoginPayload, response: Response, db: Session = Depends(get_db)):
    user = authenticate(db, payload.username, payload.password)
    if not user:
        raise HTTPException(401, "Invalid username or password")
    token, _ = create_session(db, user.id)
    _set_session_cookie(response, token)
    return _serialize_user(user)


@router.post("/logout")
async def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        delete_session(db, token)
    response.delete_cookie(settings.session_cookie_name, path="/")
    return {"logged_out": True}


@router.get("/me")
async def me(user: User = Depends(get_current_user)):
    return _serialize_user(user)


@router.post("/change-password")
async def change_password(
    payload: ChangePasswordPayload,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(401, "Current password is incorrect")
    try:
        validate_password_strength(payload.new_password, user.username)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    db.commit()

    # A stolen or shared session shouldn't survive a password change - keep
    # only the session that made this request alive.
    current_token = request.cookies.get(settings.session_cookie_name)
    delete_all_sessions_for_user(db, user.id, except_token=current_token)

    return _serialize_user(user)
