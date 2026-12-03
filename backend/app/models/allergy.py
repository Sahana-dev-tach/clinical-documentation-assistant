"""Explicit allergy records; absence of a row is not a negative allergy assertion."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.patient import Patient


class Allergy(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "allergies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('unknown', 'not_documented', 'no_known_allergies', "
            "'known_allergy')",
            name="ck_allergies_status",
        ),
        CheckConstraint(
            "(status = 'known_allergy' AND substance IS NOT NULL "
            "AND length(trim(substance)) > 0) OR "
            "(status <> 'known_allergy' AND substance IS NULL)",
            name="ck_allergies_substance_matches_status",
        ),
        Index("ix_allergies_patient_id", "patient_id"),
        Index(
            "uq_allergies_one_summary_per_patient",
            "patient_id",
            unique=True,
            postgresql_where=text("status <> 'known_allergy'"),
        ),
    )

    patient_id: Mapped[UUID] = mapped_column(
        ForeignKey("patients.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    substance: Mapped[str | None] = mapped_column(String(240), nullable=True)
    reaction: Mapped[str | None] = mapped_column(Text, nullable=True)
    severity: Mapped[str | None] = mapped_column(String(80), nullable=True)

    patient: Mapped[Patient] = relationship(back_populates="allergies")
