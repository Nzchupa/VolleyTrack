"""create users table and seed local user

Revision ID: f2618479268f
Revises:
Create Date: 2026-12-14 21:42:49.052599

DE: Diese Migration wurde von Alembic generiert.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "f2618479268f"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    users = op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(255), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("role", sa.String(16), nullable=False, server_default="admin"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    # v1: single local user, no password. Created by migration so MODE=local always
    # has a user to resolve via get_current_user.
    op.bulk_insert(
        users,
        [
            {
                "id": str(uuid.uuid4()),
                "username": "local",
                "password_hash": None,
                "role": "admin",
                "created_at": datetime.now(UTC),
            }
        ],
    )


def downgrade() -> None:
    op.drop_table("users")
