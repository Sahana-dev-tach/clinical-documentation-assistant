"""add clinician-approved medication changes and their approval purpose

Adds nullable columns to ``medications`` so a clinician-approved change can record its
strength, duration, source consultation, prescriber, approval, the row it replaces, and
the consultation that ended it. Existing rows are untouched (every new column is NULL).

Extends the approval purpose with ``medication_changes``: a single-use, hash-bound
approval for one exact batch of medication changes. Like a follow-up approval it has no
note version; unlike notes and follow-ups it has no single target row, so consumption
is recorded by ``consumed_at`` alone (set in the same transaction as the writes).

Revision ID: c3a91f5e2b7d
Revises: 1228e47a905b
Create Date: 2026-11-26 15:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3a91f5e2b7d"
down_revision: Union[str, None] = "1228e47a905b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_FOREIGN_KEYS = (
    # (column, referenced table)
    ("consultation_id", "consultations"),
    ("prescribed_by_user_id", "users"),
    ("approval_id", "approvals"),
    ("replaces_medication_id", "medications"),
    ("ended_in_consultation_id", "consultations"),
)

_OLD = {
    "ck_approvals_purpose": "purpose IN ('clinical_note', 'follow_up_request')",
    "ck_approvals_version_matches_purpose": (
        "(purpose = 'clinical_note' AND approved_version > 0) OR "
        "(purpose = 'follow_up_request' AND approved_version IS NULL)"
    ),
    "ck_approvals_target_matches_purpose": (
        "(purpose = 'clinical_note' AND follow_up_request_id IS NULL) OR "
        "(purpose = 'follow_up_request' AND clinical_note_id IS NULL)"
    ),
    "ck_approvals_consumption_matches_target": (
        "(consumed_at IS NULL AND clinical_note_id IS NULL "
        "AND follow_up_request_id IS NULL) OR "
        "(consumed_at IS NOT NULL AND "
        "((purpose = 'clinical_note' AND clinical_note_id IS NOT NULL "
        "AND follow_up_request_id IS NULL) OR "
        "(purpose = 'follow_up_request' AND follow_up_request_id IS NOT NULL "
        "AND clinical_note_id IS NULL)))"
    ),
}
_NEW = {
    "ck_approvals_purpose": (
        "purpose IN ('clinical_note', 'follow_up_request', 'medication_changes')"
    ),
    "ck_approvals_version_matches_purpose": (
        "(purpose = 'clinical_note' AND approved_version > 0) OR "
        "(purpose IN ('follow_up_request', 'medication_changes') "
        "AND approved_version IS NULL)"
    ),
    "ck_approvals_target_matches_purpose": (
        "(purpose = 'clinical_note' AND follow_up_request_id IS NULL) OR "
        "(purpose = 'follow_up_request' AND clinical_note_id IS NULL) OR "
        "(purpose = 'medication_changes' AND clinical_note_id IS NULL "
        "AND follow_up_request_id IS NULL)"
    ),
    "ck_approvals_consumption_matches_target": (
        "(consumed_at IS NULL AND clinical_note_id IS NULL "
        "AND follow_up_request_id IS NULL) OR "
        "(consumed_at IS NOT NULL AND "
        "((purpose = 'clinical_note' AND clinical_note_id IS NOT NULL "
        "AND follow_up_request_id IS NULL) OR "
        "(purpose = 'follow_up_request' AND follow_up_request_id IS NOT NULL "
        "AND clinical_note_id IS NULL) OR "
        "(purpose = 'medication_changes' AND clinical_note_id IS NULL "
        "AND follow_up_request_id IS NULL)))"
    ),
}


def _replace_constraints(definitions: dict[str, str]) -> None:
    for name, condition in definitions.items():
        op.drop_constraint(name, "approvals", type_="check")
        op.create_check_constraint(name, "approvals", condition)


def upgrade() -> None:
    op.add_column("medications", sa.Column("strength", sa.String(length=120), nullable=True))
    op.add_column("medications", sa.Column("duration", sa.String(length=120), nullable=True))
    for column, table in _FOREIGN_KEYS:
        op.add_column("medications", sa.Column(column, sa.Uuid(), nullable=True))
        op.create_foreign_key(
            f"fk_medications_{column}_{table}", "medications", table, [column], ["id"],
            ondelete="RESTRICT",
        )
    op.create_index("ix_medications_consultation_id", "medications", ["consultation_id"])
    _replace_constraints(_NEW)


def downgrade() -> None:
    # Never delete clinical approval history to make a downgrade possible.
    used = op.get_bind().execute(
        sa.text("SELECT count(*) FROM approvals WHERE purpose = 'medication_changes'")
    ).scalar_one()
    if used:
        raise RuntimeError(
            "Cannot downgrade: medication change approvals exist and would violate the "
            "previous approval constraints."
        )
    _replace_constraints(_OLD)
    op.drop_index("ix_medications_consultation_id", table_name="medications")
    for column, table in reversed(_FOREIGN_KEYS):
        op.drop_constraint(f"fk_medications_{column}_{table}", "medications", type_="foreignkey")
        op.drop_column("medications", column)
    op.drop_column("medications", "duration")
    op.drop_column("medications", "strength")
