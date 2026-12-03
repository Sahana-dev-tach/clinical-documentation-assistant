"""Clinician and other human actor records."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, String, Text, true
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.approval import Approval
    from app.models.audit_event import AuditEvent
    from app.models.clinical_note import ClinicalNote
    from app.models.consultation import Consultation
    from app.models.follow_up_request import FollowUpRequest


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('clinician', 'scheduler', 'admin')", name="ck_users_role"),
    )

    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # Argon2id hash; NULL means this user cannot sign in until a password is set
    # (app.scripts.set_password). There is no public registration.
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The role is read from here on every request, never from the browser.
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="clinician",
                                      server_default="clinician")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                            server_default=true())

    consultations: Mapped[list[Consultation]] = relationship(
        back_populates="clinician",
    )
    clinical_notes: Mapped[list[ClinicalNote]] = relationship(
        back_populates="author",
    )
    approvals: Mapped[list[Approval]] = relationship(
        back_populates="approving_user",
    )
    follow_up_requests: Mapped[list[FollowUpRequest]] = relationship(
        back_populates="requested_by",
    )
    audit_events: Mapped[list[AuditEvent]] = relationship(
        back_populates="actor",
    )
