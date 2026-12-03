"""DEVELOPMENT-ONLY clinician identity for the prototype.

This is not authentication. When enabled, every clinical request acts as one
configured user. Replace with real authentication and authorisation before any real
patient data is used.
"""

import logging
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from fastapi import HTTPException, Request

from app.config.settings import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ClinicianIdentity:
    user_id: UUID
    auth_mode: Literal["development", "session"] = "development"


def build_dev_clinician(settings: Settings) -> ClinicianIdentity | None:
    if not settings.dev_clinician_identity_enabled:
        return None
    if settings.app_env == "production":
        logger.error(
            "DEV_CLINICIAN_IDENTITY_ENABLED is ignored because APP_ENV is production; "
            "clinicians must sign in."
        )
        return None
    if settings.dev_clinician_user_id is None:
        logger.error(
            "DEV_CLINICIAN_IDENTITY_ENABLED is true but DEV_CLINICIAN_USER_ID is not set; "
            "clinical endpoints stay disabled."
        )
        return None
    logger.warning(
        "DEVELOPMENT-ONLY clinician identity is enabled. This is not authentication; "
        "do not use real patient data."
    )
    return ClinicianIdentity(user_id=settings.dev_clinician_user_id)


def get_current_clinician(request: Request) -> ClinicianIdentity:
    """The signed-in clinician (session cookie), or the development identity locally.

    A session cookie always wins. The development identity is only used when there is
    no cookie, it is enabled, and APP_ENV is not production (scripts and tests).
    """
    from app.core.auth import SESSION_COOKIE, clinician_from_session

    token = request.cookies.get(SESSION_COOKIE)
    if token:
        return clinician_from_session(request, token)
    identity = getattr(request.app.state, "clinician_identity", None)
    if identity is None:
        raise HTTPException(status_code=401, detail="Please sign in.")
    return identity
