"""Sign-in endpoints: log in, who am I, log out. There is no registration endpoint:
accounts are created by an administrator (app.scripts.set_password)."""

import logging
import time
from collections import defaultdict, deque
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError

from app.core.auth import (
    CLINICIAN_ROLE,
    SESSION_COOKIE,
    authenticate,
    check_csrf,
    clear_session_cookie,
    create_session,
    end_session,
    find_session,
    set_session_cookie,
    settings_for,
)
from app.database.connection import (
    DatabaseConfigurationError,
    DatabaseConnectionError,
    get_session_factory,
)
from app.models import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["sign-in"])

DATABASE_ERRORS = (DatabaseConfigurationError, DatabaseConnectionError, SQLAlchemyError)
INVALID_LOGIN = "Email or password is incorrect."

# Simple brute-force protection: at most 5 failed attempts per email in 15 minutes.
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60
_failures: dict[str, deque[float]] = defaultdict(deque)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


def _user_fields(user: User) -> dict[str, Any]:
    return {"id": str(user.id), "name": user.display_name, "email": user.email, "role": user.role}


def _too_many_failures(email: str) -> bool:
    attempts = _failures[email]
    while attempts and attempts[0] < time.monotonic() - FAILURE_WINDOW_SECONDS:
        attempts.popleft()
    return len(attempts) >= MAX_FAILURES


def _unavailable() -> HTTPException:
    logger.error("Sign-in database operation failed.")
    return HTTPException(status_code=503, detail="Sign-in is unavailable: the database is not reachable.")


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    """Check email and password, start a session, and set the HttpOnly session cookie."""
    email = body.email.strip().lower()
    if _too_many_failures(email):
        raise HTTPException(status_code=429, detail="Too many failed attempts. Please wait 15 minutes and try again.")
    settings = settings_for(request)
    try:
        with get_session_factory()() as db:
            user = authenticate(db, email, body.password)
            if user is None:
                _failures[email].append(time.monotonic())
                raise HTTPException(status_code=401, detail=INVALID_LOGIN)
            if user.role != CLINICIAN_ROLE:
                raise HTTPException(status_code=403, detail="This account does not have clinician access.")
            token, csrf_token = create_session(db, user, settings)
            fields = _user_fields(user)
            db.commit()
    except HTTPException:
        raise
    except DATABASE_ERRORS:
        raise _unavailable() from None
    _failures.pop(email, None)
    set_session_cookie(response, token, settings)
    logger.info("Clinician signed in (user %s).", fields["id"])  # no email, no patient data
    return {"user": fields, "csrf_token": csrf_token}


@router.get("/me")
def current_user(request: Request) -> dict[str, Any]:
    """The signed-in user and the session's CSRF token (used after a page reload)."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Please sign in.")
    try:
        with get_session_factory()() as db:
            found = find_session(db, token, settings_for(request))
            result = None
            if found is not None and found[1].is_active and found[1].role == CLINICIAN_ROLE:
                result = {"user": _user_fields(found[1]), "csrf_token": found[0].csrf_token}
            db.commit()
    except DATABASE_ERRORS:
        raise _unavailable() from None
    if result is None:
        raise HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")
    return result


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> None:
    """End the session and remove the cookie. Needs the CSRF token like any other change."""
    token = request.cookies.get(SESSION_COOKIE)
    settings = settings_for(request)
    if token:
        try:
            with get_session_factory()() as db:
                found = find_session(db, token, settings)
                if found is not None:
                    check_csrf(request, found[0])
                end_session(db, token)
                db.commit()
        except HTTPException:
            raise
        except DATABASE_ERRORS:
            raise _unavailable() from None
    clear_session_cookie(response, settings)
