"""Authentication dependency.

DE: Authentifizierungs-Dependency.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.requests import HTTPConnection
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.config import get_settings
from volleytrack.core.password import token_valid
from volleytrack.db.models import User
from volleytrack.db.session import get_db

SESSION_COOKIE = "volleytrack_session"
LOCAL_USERNAME = "local"


def get_account(db: Annotated[Session, Depends(get_db)]) -> User:
    """The account this app belongs to, whether signed in or not. Only for signing in;
    everything else depends on ``get_current_user``.

    In ``MODE=local`` it is the single seeded ``local`` user; accounts arrive in v2.
    DE: Das Konto dieser App, angemeldet oder nicht. Nur für die Anmeldung; alles andere
    hängt an ``get_current_user``. In ``MODE=local`` der einzige Benutzer ``local``.
    """
    if not get_settings().is_local_mode:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="server-mode authentication is not implemented yet",
        )
    user = db.scalar(select(User).where(User.username == LOCAL_USERNAME))
    if user is None:
        # Only reachable if migrations were not applied.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="local user is missing; run `alembic upgrade head`",
        )
    return user


def is_signed_in(connection: HTTPConnection, user: User) -> bool:
    """Without a password everybody at this computer is (DE: ohne Passwort ist es jeder)."""
    if user.password_hash is None:
        return True
    token = connection.cookies.get(SESSION_COOKIE, "")
    return token_valid(token, user.username, user.password_hash)


def get_current_user(
    connection: HTTPConnection, user: Annotated[User, Depends(get_account)]
) -> User:
    """Resolve the current user; 401 while the app is locked with a password (D69).

    DE: Den aktuellen Benutzer bestimmen; 401, solange die App mit Passwort gesperrt ist.
    """
    if not is_signed_in(connection, user):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "password required")
    return user
