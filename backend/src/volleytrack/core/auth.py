"""Authentication dependency.

DE: Authentifizierungs-Dependency.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.config import get_settings
from volleytrack.db.models import User
from volleytrack.db.session import get_db


def get_current_user(db: Annotated[Session, Depends(get_db)]) -> User:
    """Resolve the current user.

    In ``MODE=local`` the single seeded ``local`` user is returned. Server-mode
    login (sessions) arrives in v2.
    DE: In ``MODE=local`` wird der einzige geseedete Benutzer ``local`` zurückgegeben.
    """
    settings = get_settings()
    if settings.is_local_mode:
        user = db.scalar(select(User).where(User.username == "local"))
        if user is None:
            # Only reachable if migrations were not applied.
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="local user is missing; run `alembic upgrade head`",
            )
        return user

    # v2: cookie-session auth. Not implemented in v1.
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="server-mode authentication is not implemented yet",
    )
