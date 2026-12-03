"""Follow-up requests and their workflow status, not appointment records."""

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
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.approval import Approval
    from app.models.consultation import Consultation
    from app.models.user import User


class FollowUpRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "follow_up_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_approval', 'approved', 'pending_scheduling', "
            "'scheduled', 'rejected', 'cancelled')",
            name="ck_follow_up_requests_status",
        ),
        CheckConstraint(
            "(status = 'scheduled' AND scheduled_for IS NOT NULL) OR "
            "(status <> 'scheduled' AND scheduled_for IS NULL)",
            name="ck_follow_up_requests_scheduled_time_matches_status",
        ),
        CheckConstraint(
            "requested_interval_value IS NULL OR requested_interval_value > 0",
            name="ck_follow_up_requests_interval_positive",
        ),
        CheckConstraint(
            "(requested_interval_value IS NULL AND requested_interval_unit IS NULL) "
            "OR (requested_interval_value IS NOT NULL AND requested_interval_unit "
            "IN ('days', 'weeks', 'months', 'years'))",
            name="ck_follow_up_requests_interval_matches_unit",
        ),
        CheckConstraint(
            "patient_response IS NULL OR patient_response = 'accepted'",
            name="ck_follow_up_requests_patient_accepted",
        ),
        Index("ix_follow_up_requests_consultation_id", "consultation_id"),
    )

    consultation_id: Mapped[UUID] = mapped_column(
        ForeignKey("consultations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    requested_by_user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    follow_up_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    requested_interval_value: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    requested_interval_unit: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
    )
    patient_response: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="pending_approval",
    )
    scheduled_for: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    consultation: Mapped[Consultation] = relationship(
        back_populates="follow_up_requests",
    )
    requested_by: Mapped[User] = relationship(
        back_populates="follow_up_requests",
    )
    approval: Mapped[Approval | None] = relationship(
        back_populates="follow_up_request",
        uselist=False,
    )
