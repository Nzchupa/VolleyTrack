"""add rally score fields (point winner, serving source, set start override)

Revision ID: c4d5e6f7a8b9
Revises: b7c1d2e3f4a5
Create Date: 2026-12-15 16:30:00

DE: Felder für den Spielstand an Ballwechseln (Punktgewinner, Aufschlagquelle, Satzbeginn).
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4d5e6f7a8b9"
down_revision: str | None = "b7c1d2e3f4a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Batch mode: SQLite cannot add a foreign key with plain ALTER TABLE.
    # DE: Batch-Modus, weil SQLite keinen Fremdschlüssel per ALTER TABLE hinzufügen kann.
    with op.batch_alter_table("rallies") as batch:
        batch.add_column(sa.Column("serving_source", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("point_team_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("point_source", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("set_start", sa.Boolean(), nullable=True))
        batch.create_foreign_key(
            "fk_rallies_point_team_id_teams", "teams", ["point_team_id"], ["id"]
        )
    # Existing servers came from the heuristic unless the rally itself was manual.
    # DE: Bisherige Aufschlagteams stammen aus der Heuristik, außer bei manuellen Ballwechseln.
    op.execute(
        "UPDATE rallies SET serving_source = CASE WHEN source = 'manual' THEN 'manual' "
        "ELSE 'auto' END WHERE serving_team_id IS NOT NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("rallies") as batch:
        batch.drop_constraint("fk_rallies_point_team_id_teams", type_="foreignkey")
        batch.drop_column("set_start")
        batch.drop_column("point_source")
        batch.drop_column("point_team_id")
        batch.drop_column("serving_source")
