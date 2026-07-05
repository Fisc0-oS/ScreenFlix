import secrets
from datetime import datetime, timedelta

import bcrypt
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from .config import settings
from .models import LiveStream, User, UserSession, Video, get_db

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_BYTES = 72  # bcrypt silently truncates beyond this
_COMMON_WEAK_PASSWORDS = {
    "password", "password123", "password1234",
    "12345678", "123456789", "1234567890",
    "qwertyuiop", "qwerty123", "letmeinplease",
    "admin123456", "administrator",
}

SESSION_TOKEN_BYTES = 32

# Burned on every failed login for a username that doesn't exist, so
# "no such user" and "wrong password" take the same amount of time and can't
# be told apart by a timing side-channel.
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password-for-timing-only", bcrypt.gensalt())


def validate_password_strength(password: str, username: str | None = None) -> None:
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes long")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long")
    lowered = password.lower()
    if lowered in _COMMON_WEAK_PASSWORDS or lowered.startswith("changeme"):
        raise ValueError("That password is too common or is a placeholder - choose a stronger one")
    if username and lowered == username.strip().lower():
        raise ValueError("Password must not be the same as the username")


def hash_password(password: str) -> str:
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes long")
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:
        # Malformed/foreign hash - never let this raise past auth code.
        return False


def find_user_by_username(db: Session, username: str) -> User | None:
    """Case-insensitive on purpose - SQLite's default column collation is
    case-sensitive, so "Admin" and "admin" would otherwise silently become
    two different accounts."""
    return db.query(User).filter(func.lower(User.username) == username.strip().lower()).first()


def authenticate(db: Session, username: str, password: str) -> User | None:
    user = find_user_by_username(db, username)
    if not user:
        verify_password(password, _DUMMY_HASH.decode("ascii"))
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def create_session(db: Session, user_id: str) -> tuple[str, datetime]:
    token = secrets.token_urlsafe(SESSION_TOKEN_BYTES)
    expires_at = datetime.utcnow() + timedelta(days=settings.session_lifetime_days)
    db.add(UserSession(token=token, user_id=user_id, expires_at=expires_at))
    db.commit()
    return token, expires_at


def get_user_by_session_token(db: Session, token: str) -> User | None:
    if not token:
        return None
    sess = db.get(UserSession, token)
    if not sess:
        return None
    if sess.expires_at < datetime.utcnow():
        db.delete(sess)
        db.commit()
        return None
    return db.get(User, sess.user_id)


def delete_session(db: Session, token: str) -> None:
    sess = db.get(UserSession, token)
    if sess:
        db.delete(sess)
        db.commit()


def delete_all_sessions_for_user(db: Session, user_id: str, except_token: str | None = None) -> None:
    q = db.query(UserSession).filter(UserSession.user_id == user_id)
    if except_token:
        q = q.filter(UserSession.token != except_token)
    q.delete(synchronize_session=False)
    db.commit()


def seed_admin(db: Session) -> None:
    """Creates the first admin account from ADMIN_USERNAME/ADMIN_PASSWORD on
    first run. Only runs when no admin exists yet - once one does, env vars
    are ignored so a stale/leaked .env can't silently reset the password on
    every restart."""
    if db.query(User).filter(User.role == "admin").first():
        return

    if not settings.admin_username or not settings.admin_password:
        raise RuntimeError(
            "No admin account exists yet, and ADMIN_USERNAME/ADMIN_PASSWORD are not "
            "set in .env. Set both and restart to create the first admin account."
        )
    try:
        validate_password_strength(settings.admin_password, settings.admin_username)
    except ValueError as exc:
        raise RuntimeError(f"ADMIN_PASSWORD is not strong enough: {exc}") from exc

    user = User(
        username=settings.admin_username,
        password_hash=hash_password(settings.admin_password),
        role="admin",
        must_change_password=True,
    )
    db.add(user)
    db.commit()
    print(f"[auth] seeded initial admin account '{settings.admin_username}' - change its password on first login")


async def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(settings.session_cookie_name)
    user = get_user_by_session_token(db, token) if token else None
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin privileges required")
    if user.must_change_password:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must change your password (POST /api/auth/change-password) before performing admin actions",
        )
    return user


def get_visible_video(db: Session, video_id: str, user: User) -> Video:
    """Fetches a video by id, enforcing visibility: a viewer requesting a
    private video (or a nonexistent one) gets the same 404 either way, so a
    hand-crafted request can't use the status code to tell "doesn't exist"
    apart from "exists but private" - existence of private content is itself
    private information."""
    v = db.get(Video, video_id)
    if not v or (user.role != "admin" and v.visibility != "public"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video not found")
    return v


def get_live_visibility(db: Session, key: str) -> str:
    row = db.get(LiveStream, key)
    return row.visibility if row else "private"


def assert_live_stream_visible(db: Session, key: str, user: User) -> None:
    """Same reasoning as get_visible_video: a viewer requesting a private (or
    never-configured, which defaults private) stream key gets a 404, not a
    403 - the status code must not distinguish "private" from "doesn't
    exist"."""
    if user.role != "admin" and get_live_visibility(db, key) != "public":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stream not found")
