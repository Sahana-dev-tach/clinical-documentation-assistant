"""Audit records for actions on application resources."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.user import User


class AuditEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('doctor', 'administrator', 'system', 'service', 'unknown')",
            name="ck_audit_events_actor_type",
        ),
        CheckConstraint(
            "length(actor_identifier) > 0",
            name="ck_audit_events_actor_identifier_nonempty",
        ),
        CheckConstraint(
            "outcome IN ('success', 'failure', 'unknown')",
            name="ck_audit_events_outcome",
        ),
        Index("ix_audit_events_resource", "record_type", "record_id"),
        Index("ix_audit_events_occurred_at", "occurred_at"),
        Index("ix_audit_events_correlation_id", "correlation_id"),
        Index("ix_audit_events_patient_id", "patient_id"),
        Index("ix_audit_events_consultation_id", "consultation_id"),
    )

    actor_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default="unknown",
        server_default="unknown",
    )
    actor_identifier: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
        default="unknown",
        server_default="unknown",
    )
    action: Mapped[str] = mapped_column(String(120), nullable=False)
    record_type: Mapped[str] = mapped_column(String(120), nullable=False)
    record_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    patient_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("patients.id", ondelete="SET NULL"),
        nullable=True,
    )
    consultation_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("consultations.id", ondelete="SET NULL"),
        nullable=True,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    outcome: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="unknown",
        server_default="unknown",
    )
    correlation_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
    )
    details: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)

    actor: Mapped[User | None] = relationship(back_populates="audit_events")
