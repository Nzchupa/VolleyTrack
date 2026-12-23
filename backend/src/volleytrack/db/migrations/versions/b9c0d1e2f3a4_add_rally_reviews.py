"""add rally_reviews (the owner's answer on a rally next to what the program had seen)

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
Create Date: 2026-12-23 18:00:00

DE: Tabelle für die Antworten des Besitzers zu Ballwechseln samt Fassung des Programms.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b9c0d1e2f3a4"
down_revision: str | None = "a8b9c0d1e2f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rally_reviews",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=36), nullable=False),
        sa.Column("video_id", sa.String(length=36), nullable=False),
        sa.Column("rally_id", sa.String(length=36), nullable=False),
        sa.Column("verdict", sa.String(length=16), nullable=False),
        sa.Column("actions_checked", sa.Boolean(), nullable=False),
        sa.Column("found", sa.JSON(), nullable=False),
        sa.Column("tag_ids", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["video_id"], ["videos.id"]),
        sa.ForeignKeyConstraint(["rally_id"], ["rallies.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rally_id"),
    )
    op.create_index("ix_rally_reviews_owner_id", "rally_reviews", ["owner_id"])
    op.create_index("ix_rally_reviews_video_id", "rally_reviews", ["video_id"])


def downgrade() -> None:
    op.drop_index("ix_rally_reviews_video_id", table_name="rally_reviews")
    op.drop_index("ix_rally_reviews_owner_id", table_name="rally_reviews")
    op.drop_table("rally_reviews")
