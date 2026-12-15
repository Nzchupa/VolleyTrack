"""add lineups (starting lineup per video, team and set start)

Revision ID: b7c1d2e3f4a5
Revises: 00111fb2edb5
Create Date: 2026-12-15 15:30:00

DE: Tabelle für Startaufstellungen (je Video, Team und Satzbeginn).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7c1d2e3f4a5"
down_revision: str | None = "00111fb2edb5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "lineups",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("video_id", sa.String(length=36), nullable=False),
        sa.Column("team_id", sa.String(length=36), nullable=False),
        sa.Column("from_frame", sa.Integer(), nullable=False),
        sa.Column("zones", sa.JSON(), nullable=False),
        sa.Column("libero", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["video_id"], ["videos.id"]),
        sa.ForeignKeyConstraint(["team_id"], ["teams.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_lineups_owner_id", "lineups", ["owner_id"])
    op.create_index("ix_lineups_video_id", "lineups", ["video_id"])


def downgrade() -> None:
    op.drop_index("ix_lineups_video_id", table_name="lineups")
    op.drop_index("ix_lineups_owner_id", table_name="lineups")
    op.drop_table("lineups")
