"""Patient identity and demographic records."""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import Date, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.allergy import Allergy
    from app.models.consultation import Consultation
    from app.models.medical_condition import MedicalCondition
    from app.models.medication import Medication


class Patient(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "patients"

    reference_code: Mapped[str] = mapped_column(
        String(80),
        nullable=False,
        unique=True,
    )
    given_name: Mapped[str] = mapped_column(String(120), nullable=False)
    family_name: Mapped[str] = mapped_column(String(120), nullable=False)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)

    medical_conditions: Mapped[list[MedicalCondition]] = relationship(
        back_populates="patient",
    )
    medications: Mapped[list[Medication]] = relationship(back_populates="patient")
    allergies: Mapped[list[Allergy]] = relationship(back_populates="patient")
    consultations: Mapped[list[Consultation]] = relationship(
        back_populates="patient",
    )
