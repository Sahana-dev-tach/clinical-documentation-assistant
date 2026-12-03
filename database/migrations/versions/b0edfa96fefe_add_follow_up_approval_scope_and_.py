"""add follow-up approval scope and request details

Revision ID: b0edfa96fefe
Revises: 67134bd2e031
Create Date: 2026-11-23 12:59:10.968233
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b0edfa96fefe'
down_revision: Union[str, None] = '67134bd2e031'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "follow_up_requests",
        sa.Column("follow_up_type", sa.String(length=80), nullable=True),
    )
    op.add_column(
        "follow_up_requests",
        sa.Column("requested_interval_value", sa.Integer(), nullable=True),
    )
    op.add_column(
        "follow_up_requests",
        sa.Column("requested_interval_unit", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "follow_up_requests",
        sa.Column("patient_response", sa.String(length=16), nullable=True),
    )

    op.drop_constraint(
        "ck_approvals_approved_version_positive",
        "approvals",
        type_="check",
    )
    op.drop_constraint(
        "ck_approvals_consumption_matches_note",
        "approvals",
        type_="check",
    )
    op.alter_column("approvals", "approved_version", nullable=True)
    op.add_column(
        "approvals",
        sa.Column(
            "purpose",
            sa.String(length=32),
            server_default=sa.text("'clinical_note'"),
            nullable=False,
        ),
    )
    op.add_column(
        "approvals",
        sa.Column("follow_up_request_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_approvals_follow_up_request_id_follow_up_requests",
        "approvals",
        "follow_up_requests",
        ["follow_up_request_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_approvals_follow_up_request_id",
        "approvals",
        ["follow_up_request_id"],
    )
    op.create_check_constraint(
        "ck_approvals_purpose",
        "approvals",
        "purpose IN ('clinical_note', 'follow_up_request')",
    )
    op.create_check_constraint(
        "ck_approvals_version_matches_purpose",
        "approvals",
        "(purpose = 'clinical_note' AND approved_version > 0) OR "
        "(purpose = 'follow_up_request' AND approved_version IS NULL)",
    )
    op.create_check_constraint(
        "ck_approvals_target_matches_purpose",
        "approvals",
        "(purpose = 'clinical_note' AND follow_up_request_id IS NULL) OR "
        "(purpose = 'follow_up_request' AND clinical_note_id IS NULL)",
    )
    op.create_check_constraint(
        "ck_approvals_consumption_matches_target",
        "approvals",
        "(consumed_at IS NULL AND clinical_note_id IS NULL "
        "AND follow_up_request_id IS NULL) OR "
        "(consumed_at IS NOT NULL AND "
        "((purpose = 'clinical_note' AND clinical_note_id IS NOT NULL "
        "AND follow_up_request_id IS NULL) OR "
        "(purpose = 'follow_up_request' AND follow_up_request_id IS NOT NULL "
        "AND clinical_note_id IS NULL)))",
    )
    op.create_check_constraint(
        "ck_follow_up_requests_interval_positive",
        "follow_up_requests",
        "requested_interval_value IS NULL OR requested_interval_value > 0",
    )
    op.create_check_constraint(
        "ck_follow_up_requests_interval_matches_unit",
        "follow_up_requests",
        "(requested_interval_value IS NULL AND requested_interval_unit IS NULL) "
        "OR (requested_interval_value IS NOT NULL AND requested_interval_unit "
        "IN ('days', 'weeks', 'months', 'years'))",
    )
    op.create_check_constraint(
        "ck_follow_up_requests_patient_accepted",
        "follow_up_requests",
        "patient_response IS NULL OR patient_response = 'accepted'",
    )


def downgrade() -> None:
    connection = op.get_bind()
    approvals = sa.table(
        "approvals",
        sa.column("purpose", sa.String(length=32)),
    )
    follow_up_requests = sa.table(
        "follow_up_requests",
        sa.column("follow_up_type", sa.String(length=80)),
        sa.column("requested_interval_value", sa.Integer()),
        sa.column("requested_interval_unit", sa.String(length=16)),
        sa.column("patient_response", sa.String(length=16)),
    )
    follow_up_approvals = connection.execute(
        sa.select(sa.func.count())
        .select_from(approvals)
        .where(approvals.c.purpose == "follow_up_request")
    ).scalar_one()
    populated_requests = connection.execute(
        sa.select(sa.func.count())
        .select_from(follow_up_requests)
        .where(
            sa.or_(
                follow_up_requests.c.follow_up_type.is_not(None),
                follow_up_requests.c.requested_interval_value.is_not(None),
                follow_up_requests.c.requested_interval_unit.is_not(None),
                follow_up_requests.c.patient_response.is_not(None),
            )
        )
    ).scalar_one()
    if follow_up_approvals or populated_requests:
        raise RuntimeError(
            "Cannot downgrade while follow-up approvals or detailed follow-up "
            "requests exist; resolve them before retrying."
        )

    op.drop_constraint(
        "ck_follow_up_requests_patient_accepted",
        "follow_up_requests",
        type_="check",
    )
    op.drop_constraint(
        "ck_follow_up_requests_interval_matches_unit",
        "follow_up_requests",
        type_="check",
    )
    op.drop_constraint(
        "ck_follow_up_requests_interval_positive",
        "follow_up_requests",
        type_="check",
    )
    op.drop_constraint(
        "ck_approvals_consumption_matches_target",
        "approvals",
        type_="check",
    )
    op.drop_constraint(
        "ck_approvals_target_matches_purpose",
        "approvals",
        type_="check",
    )
    op.drop_constraint(
        "ck_approvals_version_matches_purpose",
        "approvals",
        type_="check",
    )
    op.drop_constraint("ck_approvals_purpose", "approvals", type_="check")
    op.drop_constraint(
        "uq_approvals_follow_up_request_id",
        "approvals",
        type_="unique",
    )
    op.drop_constraint(
        "fk_approvals_follow_up_request_id_follow_up_requests",
        "approvals",
        type_="foreignkey",
    )
    op.drop_column("approvals", "follow_up_request_id")
    op.drop_column("approvals", "purpose")
    op.alter_column("approvals", "approved_version", nullable=False)
    op.create_check_constraint(
        "ck_approvals_approved_version_positive",
        "approvals",
        "approved_version > 0",
    )
    op.create_check_constraint(
        "ck_approvals_consumption_matches_note",
        "approvals",
        "(clinical_note_id IS NULL AND consumed_at IS NULL) "
        "OR (clinical_note_id IS NOT NULL AND consumed_at IS NOT NULL)",
    )
    op.drop_column("follow_up_requests", "patient_response")
    op.drop_column("follow_up_requests", "requested_interval_unit")
    op.drop_column("follow_up_requests", "requested_interval_value")
    op.drop_column("follow_up_requests", "follow_up_type")
