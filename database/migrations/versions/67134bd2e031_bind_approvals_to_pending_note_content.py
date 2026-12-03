"""bind approvals to pending note content

Revision ID: 67134bd2e031
Revises: 4487dc5c74e7
Create Date: 2026-11-23 12:25:49.655143
"""

from hashlib import sha256
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '67134bd2e031'
down_revision: Union[str, None] = '4487dc5c74e7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "approvals",
        sa.Column("consultation_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "approvals",
        sa.Column("approved_content_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "approvals",
        sa.Column("approved_version", sa.Integer(), nullable=True),
    )
    op.add_column(
        "approvals",
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )

    approvals = sa.table(
        "approvals",
        sa.column("id", sa.Uuid()),
        sa.column("clinical_note_id", sa.Uuid()),
        sa.column("consultation_id", sa.Uuid()),
        sa.column("approved_content_hash", sa.String(length=64)),
        sa.column("approved_version", sa.Integer()),
        sa.column("consumed_at", sa.DateTime(timezone=True)),
        sa.column("decided_at", sa.DateTime(timezone=True)),
    )
    notes = sa.table(
        "clinical_notes",
        sa.column("id", sa.Uuid()),
        sa.column("consultation_id", sa.Uuid()),
        sa.column("version", sa.Integer()),
        sa.column("content", sa.Text()),
    )
    connection = op.get_bind()
    legacy_rows = connection.execute(
        sa.select(
            approvals.c.id,
            notes.c.consultation_id,
            notes.c.version,
            notes.c.content,
            approvals.c.decided_at,
        ).select_from(
            approvals.join(
                notes,
                approvals.c.clinical_note_id == notes.c.id,
            )
        )
    )
    for row in legacy_rows:
        connection.execute(
            approvals.update()
            .where(approvals.c.id == row.id)
            .values(
                consultation_id=row.consultation_id,
                approved_content_hash=sha256(
                    row.content.encode("utf-8")
                ).hexdigest(),
                approved_version=row.version,
                consumed_at=row.decided_at,
            )
        )

    unbackfilled_approvals = connection.execute(
        sa.select(sa.func.count())
        .select_from(approvals)
        .where(approvals.c.consultation_id.is_(None))
    ).scalar_one()
    if unbackfilled_approvals:
        raise RuntimeError(
            "Cannot migrate approvals that are not linked to an existing clinical note."
        )

    op.alter_column("approvals", "clinical_note_id", nullable=True)
    op.alter_column("approvals", "consultation_id", nullable=False)
    op.alter_column("approvals", "approved_content_hash", nullable=False)
    op.alter_column("approvals", "approved_version", nullable=False)
    op.create_foreign_key(
        "fk_approvals_consultation_id_consultations",
        "approvals",
        "consultations",
        ["consultation_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_approvals_consultation_id",
        "approvals",
        ["consultation_id"],
    )
    op.create_check_constraint(
        "ck_approvals_approved_version_positive",
        "approvals",
        "approved_version > 0",
    )
    op.create_check_constraint(
        "ck_approvals_content_hash_length",
        "approvals",
        "length(approved_content_hash) = 64",
    )
    op.create_check_constraint(
        "ck_approvals_consumption_matches_note",
        "approvals",
        "(clinical_note_id IS NULL AND consumed_at IS NULL) "
        "OR (clinical_note_id IS NOT NULL AND consumed_at IS NOT NULL)",
    )


def downgrade() -> None:
    approvals = sa.table(
        "approvals",
        sa.column("clinical_note_id", sa.Uuid()),
    )
    pending_count = op.get_bind().execute(
        sa.select(sa.func.count())
        .select_from(approvals)
        .where(approvals.c.clinical_note_id.is_(None))
    ).scalar_one()
    if pending_count:
        raise RuntimeError(
            "Cannot downgrade while unconsumed approvals exist; "
            "resolve them before retrying."
        )

    op.drop_constraint(
        "ck_approvals_consumption_matches_note",
        "approvals",
        type_="check",
    )
    op.drop_constraint(
        "ck_approvals_content_hash_length",
        "approvals",
        type_="check",
    )
    op.drop_constraint(
        "ck_approvals_approved_version_positive",
        "approvals",
        type_="check",
    )
    op.drop_index("ix_approvals_consultation_id", table_name="approvals")
    op.drop_constraint(
        "fk_approvals_consultation_id_consultations",
        "approvals",
        type_="foreignkey",
    )
    op.drop_column("approvals", "consumed_at")
    op.drop_column("approvals", "approved_version")
    op.drop_column("approvals", "approved_content_hash")
    op.drop_column("approvals", "consultation_id")
    op.alter_column("approvals", "clinical_note_id", nullable=False)
