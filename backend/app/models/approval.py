"""Clinician approval decisions for a specific note version."""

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
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.clinical_note import ClinicalNote
    from app.models.consultation import Consultation
    from app.models.follow_up_request import FollowUpRequest
    from app.models.user import User


class Approval(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('approved', 'rejected')",
            name="ck_approvals_decision",
        ),
        CheckConstraint(
            "purpose IN ('clinical_note', 'follow_up_request', 'medication_changes')",
            name="ck_approvals_purpose",
        ),
        CheckConstraint(
            "(purpose = 'clinical_note' AND approved_version > 0) OR "
            "(purpose IN ('follow_up_request', 'medication_changes') "
            "AND approved_version IS NULL)",
            name="ck_approvals_version_matches_purpose",
        ),
        CheckConstraint(
            "length(approved_content_hash) = 64",
            name="ck_approvals_content_hash_length",
        ),
        CheckConstraint(
            "(purpose = 'clinical_note' AND follow_up_request_id IS NULL) OR "
            "(purpose = 'follow_up_request' AND clinical_note_id IS NULL) OR "
            "(purpose = 'medication_changes' AND clinical_note_id IS NULL "
            "AND follow_up_request_id IS NULL)",
            name="ck_approvals_target_matches_purpose",
        ),
        CheckConstraint(
            "(consumed_at IS NULL AND clinical_note_id IS NULL "
            "AND follow_up_request_id IS NULL) OR "
            "(consumed_at IS NOT NULL AND "
            "((purpose = 'clinical_note' AND clinical_note_id IS NOT NULL "
            "AND follow_up_request_id IS NULL) OR "
            "(purpose = 'follow_up_request' AND follow_up_request_id IS NOT NULL "
            "AND clinical_note_id IS NULL) OR "
            "(purpose = 'medication_changes' AND clinical_note_id IS NULL "
            "AND follow_up_request_id IS NULL)))",
            name="ck_approvals_consumption_matches_target",
        ),
        Index("ix_approvals_clinical_note_id", "clinical_note_id"),
        Index("ix_approvals_consultation_id", "consultation_id"),
        UniqueConstraint(
            "follow_up_request_id",
            name="uq_approvals_follow_up_request_id",
        ),
    )

    clinical_note_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("clinical_notes.id", ondelete="RESTRICT"),
        nullable=True,
    )
    consultation_id: Mapped[UUID] = mapped_column(
        ForeignKey("consultations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    approved_content_hash: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )
    approved_version: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )
    purpose: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="clinical_note",
        server_default="clinical_note",
    )
    follow_up_request_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("follow_up_requests.id", ondelete="RESTRICT"),
        nullable=True,
    )
    approving_user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    comments: Mapped[str | None] = mapped_column(Text, nullable=True)

    clinical_note: Mapped[ClinicalNote | None] = relationship(
        back_populates="approvals",
    )
    consultation: Mapped[Consultation] = relationship(back_populates="approvals")
    follow_up_request: Mapped[FollowUpRequest | None] = relationship(
        back_populates="approval",
    )
    approving_user: Mapped[User] = relationship(back_populates="approvals")
