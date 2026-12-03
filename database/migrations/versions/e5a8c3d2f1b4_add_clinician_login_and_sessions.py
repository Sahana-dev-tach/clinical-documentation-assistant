"""add clinician login: password hash, role and active flag on users, plus sessions

``users`` gains an Argon2id ``password_hash`` (NULL = cannot sign in until a password is
set with ``app.scripts.set_password``), a ``role`` checked by the backend, and an
``is_active`` flag. Existing users become active clinicians without a password.

``user_sessions`` holds server-side sign-in sessions. Only a SHA-256 hash of the session
token is stored, so a database leak does not reveal usable cookies. Each session has a
CSRF token, an absolute expiry, and a last-seen time for the idle timeout.

Revision ID: e5a8c3d2f1b4
Revises: d7e4b2a1c9f0
Create Date: 2026-12-01 15:00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5a8c3d2f1b4"
down_revision: Union[str, None] = "d7e4b2a1c9f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.Text(), nullable=True))
    op.add_column(
        "users",
        sa.Column("role", sa.String(length=32), nullable=False, server_default="clinician"),
    )
    op.add_column(
        "users",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_check_constraint(
        "ck_users_role", "users", "role IN ('clinician', 'scheduler', 'admin')"
    )

    op.create_table(
        "user_sessions",
        sa.Column("token_hash", sa.String(length=64), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("csrf_token", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_user_sessions_user_id", table_name="user_sessions")
    op.drop_table("user_sessions")
    op.drop_constraint("ck_users_role", "users")
    op.drop_column("users", "is_active")
    op.drop_column("users", "role")
    op.drop_column("users", "password_hash")
