"""Outpatient consultation records linking patients and clinicians."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.approval import Approval
    from app.models.clinical_note import ClinicalNote
    from app.models.follow_up_request import FollowUpRequest
    from app.models.patient import Patient
    from app.models.user import User


class Consultation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "consultations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'in_progress', 'completed', 'cancelled')",
            name="ck_consultations_status",
        ),
        CheckConstraint(
            "follow_up_not_needed_reason IS NULL OR follow_up_not_needed_reason IN "
            "('arranged_elsewhere', 'plan_changed', 'patient_declined')",
            name="ck_consultations_follow_up_not_needed_reason",
        ),
        CheckConstraint(
            "(follow_up_not_needed_reason IS NULL) = (follow_up_not_needed_at IS NULL)",
            name="ck_consultations_follow_up_not_needed_complete",
        ),
        Index("ix_consultations_patient_id", "patient_id"),
        Index("ix_consultations_clinician_id", "clinician_id"),
    )

    patient_id: Mapped[UUID] = mapped_column(
        ForeignKey("patients.id", ondelete="RESTRICT"),
        nullable=False,
    )
    clinician_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="completed",
    )
    # Set together when the clinician records that the note's follow-up plan needs no
    # follow-up request (a fixed reason code, never free text).
    follow_up_not_needed_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    follow_up_not_needed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    patient: Mapped[Patient] = relationship(back_populates="consultations")
    clinician: Mapped[User] = relationship(back_populates="consultations")
    clinical_notes: Mapped[list[ClinicalNote]] = relationship(
        back_populates="consultation",
    )
    approvals: Mapped[list[Approval]] = relationship(back_populates="consultation")
    follow_up_requests: Mapped[list[FollowUpRequest]] = relationship(
        back_populates="consultation",
    )
