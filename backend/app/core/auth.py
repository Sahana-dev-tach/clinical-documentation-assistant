"""Clinician sign-in: Argon2id passwords, server-side sessions, and CSRF protection.

- Passwords are stored only as Argon2id hashes (``users.password_hash``).
- Signing in creates a random session token. The browser gets it in an HttpOnly cookie
  (JavaScript cannot read it); the database stores only its SHA-256 hash.
- Every state-changing request (POST, PUT, PATCH, DELETE) must also send the session's
  CSRF token in the ``X-CSRF-Token`` header. A malicious site can make the browser send
  the cookie, but it cannot read the CSRF token, so its forged request is refused.
- The role is read from ``users.role`` on every request, never from the browser.
- Sessions end after ``SESSION_IDLE_MINUTES`` of inactivity, after ``SESSION_MAX_HOURS``
  at most, or on sign-out.
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config.settings import Settings
from app.core.dev_identity import ClinicianIdentity
from app.models import User, UserSession

logger = logging.getLogger(__name__)

SESSION_COOKIE = "clinical_session"
CSRF_HEADER = "X-CSRF-Token"
CLINICIAN_ROLE = "clinician"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

_hasher = PasswordHasher()  # Argon2id with the library's recommended parameters
_dummy_hash: str | None = None


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def _verify_password(password_hash: str | None, password: str) -> bool:
    """Check a password. Unknown users are checked against a dummy hash, so the
    response time does not reveal which emails have accounts."""
    global _dummy_hash
    if password_hash is None:
        _dummy_hash = _dummy_hash or _hasher.hash(secrets.token_urlsafe(16))
        password_hash = _dummy_hash
        password = password + "-never-matches"
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def authenticate(db: Session, email: str, password: str) -> User | None:
    """The active user with this email and password, or None (never says which was wrong)."""
    user = db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))
    if not _verify_password(user.password_hash if user else None, password):
        return None
    if not user.is_active:
        return None
    if _hasher.check_needs_rehash(user.password_hash):
        user.password_hash = _hasher.hash(password)
    return user


def create_session(db: Session, user: User, settings: Settings) -> tuple[str, str]:
    """Start a session; return (session token for the cookie, CSRF token)."""
    db.execute(delete(UserSession).where(UserSession.user_id == user.id,
                                         UserSession.expires_at < _now()))
    token, csrf_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    now = _now()
    db.add(UserSession(
        token_hash=_token_hash(token), user_id=user.id, csrf_token=csrf_token,
        last_seen_at=now, expires_at=now + timedelta(hours=settings.session_max_hours),
    ))
    return token, csrf_token


def find_session(db: Session, token: str, settings: Settings) -> tuple[UserSession, User] | None:
    """The live session and its user, refreshing the idle timer; None if signed out."""
    row = db.execute(
        select(UserSession, User).join(User, User.id == UserSession.user_id)
        .where(UserSession.token_hash == _token_hash(token))
    ).first()
    if row is None:
        return None
    user_session, user = row
    now = _now()
    idle_limit = user_session.last_seen_at + timedelta(minutes=settings.session_idle_minutes)
    if now >= user_session.expires_at or now >= idle_limit:
        db.delete(user_session)
        return None
    user_session.last_seen_at = now
    return user_session, user


def end_session(db: Session, token: str) -> None:
    db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))


def settings_for(request: Request) -> Settings:
    return getattr(request.app.state, "settings", None) or Settings()


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        SESSION_COOKIE, token,
        max_age=settings.session_max_hours * 3600,
        httponly=True,  # not readable by JavaScript
        secure=settings.app_env == "production" or settings.session_cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        SESSION_COOKIE, path="/", httponly=True, samesite="lax",
        secure=settings.app_env == "production" or settings.session_cookie_secure,
    )


def check_csrf(request: Request, user_session: UserSession) -> None:
    if request.method in _SAFE_METHODS:
        return
    sent = request.headers.get(CSRF_HEADER, "")
    if not secrets.compare_digest(sent, user_session.csrf_token):
        raise HTTPException(status_code=403, detail="Missing or invalid CSRF token. Please reload the page.")


def clinician_from_session(request: Request, token: str) -> ClinicianIdentity:
    """The clinician for a session cookie, with CSRF and role checks (401/403/503)."""
    from app.database.connection import get_session_factory

    settings = settings_for(request)
    try:
        with get_session_factory()() as db:
            found = find_session(db, token, settings)
            db.commit()  # saves the idle-timer refresh, or removes an expired session
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - never treat an unchecked session as signed in
        logger.error("Session lookup failed.")
        raise HTTPException(status_code=503, detail="Sign-in is unavailable: the database is not reachable.") from None
    if found is None:
        raise HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")
    user_session, user = found
    check_csrf(request, user_session)
    if not user.is_active or user.role != CLINICIAN_ROLE:
        raise HTTPException(status_code=403, detail="This account does not have clinician access.")
    return ClinicianIdentity(user_id=user.id, auth_mode="session")
