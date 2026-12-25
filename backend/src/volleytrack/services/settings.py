"""Per-owner settings services.

DE: Settings-Services pro Owner.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.db.models import Setting, User

# Prefix of the real score of an event, followed by the event id (services/score_check.py).
# DE: Präfix des echten Spielstands eines Events, danach die Event-ID.
REAL_SCORE = "real_score:"


def get_settings(db: Session, user: User) -> dict[str, dict]:
    rows = db.scalars(select(Setting).where(Setting.owner_id == user.id))
    # Scores of single events live here too, but they are no settings of the app.
    # DE: Auch Spielstände einzelner Events liegen hier, sind aber keine Einstellungen.
    return {row.key: row.value for row in rows if not row.key.startswith(REAL_SCORE)}


def put_settings(db: Session, user: User, values: dict[str, dict]) -> dict[str, dict]:
    for key, value in values.items():
        setting = db.get(Setting, (user.id, key))
        if setting is None:
            db.add(Setting(owner_id=user.id, key=key, value=value))
        else:
            setting.value = value
    db.commit()
    return get_settings(db, user)
