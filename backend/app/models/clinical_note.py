"""Versioned clinical note records."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.approval import Approval
    from app.models.consultation import Consultation
    from app.models.user import User


class ClinicalNote(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "clinical_notes"
    __table_args__ = (
        CheckConstraint("version > 0", name="ck_clinical_notes_version_positive"),
        UniqueConstraint(
            "consultation_id",
            "version",
            name="uq_clinical_notes_consultation_version",
        ),
        Index("ix_clinical_notes_consultation_id", "consultation_id"),
    )

    consultation_id: Mapped[UUID] = mapped_column(
        ForeignKey("consultations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    author_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    consultation: Mapped[Consultation] = relationship(
        back_populates="clinical_notes",
    )
    author: Mapped[User] = relationship(back_populates="clinical_notes")
    approvals: Mapped[list[Approval]] = relationship(back_populates="clinical_note")
