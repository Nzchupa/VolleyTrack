"""add videos.side_switches (frames where the teams change halves)

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-23 02:00:00

DE: Spalte für Seitenwechsel innerhalb eines Videos.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e6f7a8b9c0d1"
down_revision: str | None = "d5e6f7a8b9c0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("videos", sa.Column("side_switches", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("videos", "side_switches")
