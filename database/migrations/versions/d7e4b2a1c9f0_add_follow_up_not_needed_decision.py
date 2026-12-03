"""record a clinician's "no follow-up request needed" decision on the consultation

When a signed note contains a follow-up plan, the clinician must either create a
follow-up request or record that none is needed. This adds the decision as a fixed
reason code plus the time it was recorded. Both are NULL until a decision is made, and
they are set together. Existing rows are untouched.

Revision ID: d7e4b2a1c9f0
Revises: c3a91f5e2b7d
Create Date: 2026-12-01 13:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d7e4b2a1c9f0"
down_revision: Union[str, None] = "c3a91f5e2b7d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "consultations",
        sa.Column("follow_up_not_needed_reason", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "consultations",
        sa.Column("follow_up_not_needed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_consultations_follow_up_not_needed_reason",
        "consultations",
        "follow_up_not_needed_reason IS NULL OR follow_up_not_needed_reason IN "
        "('arranged_elsewhere', 'plan_changed', 'patient_declined')",
    )
    op.create_check_constraint(
        "ck_consultations_follow_up_not_needed_complete",
        "consultations",
        "(follow_up_not_needed_reason IS NULL) = (follow_up_not_needed_at IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_consultations_follow_up_not_needed_complete", "consultations")
    op.drop_constraint("ck_consultations_follow_up_not_needed_reason", "consultations")
    op.drop_column("consultations", "follow_up_not_needed_at")
    op.drop_column("consultations", "follow_up_not_needed_reason")
