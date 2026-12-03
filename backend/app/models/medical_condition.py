"""Patient medical condition records."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.patient import Patient


class MedicalCondition(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "medical_conditions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'resolved', 'unknown')",
            name="ck_medical_conditions_status",
        ),
        Index("ix_medical_conditions_patient_id", "patient_id"),
    )

    patient_id: Mapped[UUID] = mapped_column(
        ForeignKey("patients.id", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")

    patient: Mapped[Patient] = relationship(back_populates="medical_conditions")
