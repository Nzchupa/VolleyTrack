"""Forgotten password: ``python -m volleytrack.reset_password`` removes it (D69).

Whoever can run this can read the data folder anyway, so it asks for nothing.
DE: Vergessenes Passwort entfernen. Wer das ausführen kann, kann den Datenordner ohnehin
lesen, daher ohne Rückfrage.
"""

from __future__ import annotations

from sqlalchemy import update

from volleytrack.core.auth import LOCAL_USERNAME
from volleytrack.db.models import User
from volleytrack.db.session import get_session_factory


def main() -> None:
    with get_session_factory()() as db:
        db.execute(update(User).where(User.username == LOCAL_USERNAME).values(password_hash=None))
        db.commit()
    print("The password is removed. Reload the page; a new one can be set in the settings.")


if __name__ == "__main__":
    main()
