"""Current-user endpoint.

DE: Endpunkt für den aktuellen Benutzer.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from volleytrack.core.auth import get_current_user
from volleytrack.db.models import User

router = APIRouter(tags=["users"])


class UserOut(BaseModel):
    id: str
    username: str
    role: str


@router.get("/me", response_model=UserOut)
def me(user: Annotated[User, Depends(get_current_user)]) -> UserOut:
    """Return the current user (v1: the single ``local`` user)."""
    return UserOut(id=user.id, username=user.username, role=user.role)
