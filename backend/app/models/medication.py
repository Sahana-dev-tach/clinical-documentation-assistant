"""Medication records associated with a patient."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.patient import Patient


class Medication(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "medications"
    __table_args__ = (
        CheckConstraint(
            "status IN ('current', 'historical', 'unknown')",
            name="ck_medications_status",
        ),
        Index("ix_medications_patient_id", "patient_id"),
        Index("ix_medications_consultation_id", "consultation_id"),
    )

    patient_id: Mapped[UUID] = mapped_column(
        ForeignKey("patients.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    dose: Mapped[str | None] = mapped_column(String(120), nullable=True)
    route: Mapped[str | None] = mapped_column(String(120), nullable=True)
    frequency: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="current")
    started_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    ended_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Added for clinician-approved medication changes (Milestone 12). All nullable, so
    # seeded and historical rows are unchanged.
    strength: Mapped[str | None] = mapped_column(String(120), nullable=True)
    duration: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # The consultation in which this row was prescribed or changed.
    consultation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("consultations.id", ondelete="RESTRICT"), nullable=True
    )
    prescribed_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    # The single-use approval that authorised creating this row.
    approval_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("approvals.id", ondelete="RESTRICT"), nullable=True
    )
    # For a dose/frequency change: the earlier row this one replaces (kept as historical).
    replaces_medication_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("medications.id", ondelete="RESTRICT"), nullable=True
    )
    # The consultation in which this row was changed or discontinued.
    ended_in_consultation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("consultations.id", ondelete="RESTRICT"), nullable=True
    )

    patient: Mapped[Patient] = relationship(back_populates="medications")
