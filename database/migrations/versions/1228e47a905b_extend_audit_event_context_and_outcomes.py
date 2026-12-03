"""extend audit event context and outcomes

Revision ID: 1228e47a905b
Revises: b0edfa96fefe
Create Date: 2026-11-23 13:23:26.169647
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '1228e47a905b'
down_revision: Union[str, None] = 'b0edfa96fefe'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "audit_events",
        sa.Column(
            "actor_type",
            sa.String(length=24),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
    )
    op.add_column(
        "audit_events",
        sa.Column(
            "actor_identifier",
            sa.String(length=120),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
    )
    op.add_column(
        "audit_events",
        sa.Column("patient_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "audit_events",
        sa.Column("consultation_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "audit_events",
        sa.Column(
            "outcome",
            sa.String(length=16),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
    )
    op.add_column(
        "audit_events",
        sa.Column("correlation_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_audit_events_patient_id_patients",
        "audit_events",
        "patients",
        ["patient_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_audit_events_consultation_id_consultations",
        "audit_events",
        "consultations",
        ["consultation_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_audit_events_actor_type",
        "audit_events",
        "actor_type IN ('doctor', 'administrator', 'system', 'service', 'unknown')",
    )
    op.create_check_constraint(
        "ck_audit_events_actor_identifier_nonempty",
        "audit_events",
        "length(actor_identifier) > 0",
    )
    op.create_check_constraint(
        "ck_audit_events_outcome",
        "audit_events",
        "outcome IN ('success', 'failure', 'unknown')",
    )
    op.create_index(
        "ix_audit_events_correlation_id",
        "audit_events",
        ["correlation_id"],
    )
    op.create_index("ix_audit_events_patient_id", "audit_events", ["patient_id"])
    op.create_index(
        "ix_audit_events_consultation_id",
        "audit_events",
        ["consultation_id"],
    )


def downgrade() -> None:
    audit_events = sa.table(
        "audit_events",
        sa.column("actor_type", sa.String(length=24)),
        sa.column("actor_identifier", sa.String(length=120)),
        sa.column("patient_id", sa.Uuid()),
        sa.column("consultation_id", sa.Uuid()),
        sa.column("outcome", sa.String(length=16)),
        sa.column("correlation_id", sa.Uuid()),
    )
    populated_events = op.get_bind().execute(
        sa.select(sa.func.count())
        .select_from(audit_events)
        .where(
            sa.or_(
                audit_events.c.actor_type != "unknown",
                audit_events.c.actor_identifier != "unknown",
                audit_events.c.patient_id.is_not(None),
                audit_events.c.consultation_id.is_not(None),
                audit_events.c.outcome != "unknown",
                audit_events.c.correlation_id.is_not(None),
            )
        )
    ).scalar_one()
    if populated_events:
        raise RuntimeError(
            "Cannot downgrade while enriched audit events exist; "
            "export or resolve them before retrying."
        )

    op.drop_index("ix_audit_events_consultation_id", table_name="audit_events")
    op.drop_index("ix_audit_events_patient_id", table_name="audit_events")
    op.drop_index("ix_audit_events_correlation_id", table_name="audit_events")
    op.drop_constraint(
        "ck_audit_events_outcome",
        "audit_events",
        type_="check",
    )
    op.drop_constraint(
        "ck_audit_events_actor_identifier_nonempty",
        "audit_events",
        type_="check",
    )
    op.drop_constraint(
        "ck_audit_events_actor_type",
        "audit_events",
        type_="check",
    )
    op.drop_constraint(
        "fk_audit_events_consultation_id_consultations",
        "audit_events",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_audit_events_patient_id_patients",
        "audit_events",
        type_="foreignkey",
    )
    op.drop_column("audit_events", "correlation_id")
    op.drop_column("audit_events", "outcome")
    op.drop_column("audit_events", "consultation_id")
    op.drop_column("audit_events", "patient_id")
    op.drop_column("audit_events", "actor_identifier")
    op.drop_column("audit_events", "actor_type")
