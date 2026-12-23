"""Demo event endpoint (SPEC §5.14).

DE: Endpunkt für das Demo-Event (SPEC §5.14).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from volleytrack.api import schemas
from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import demo as demo_service
from volleytrack.services import events as events_service

router = APIRouter(tags=["demo"])


@router.post("/demo", response_model=schemas.EventOut, status_code=status.HTTP_201_CREATED)
def create_demo(
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
    storage: Annotated[Storage, Depends(get_storage)],
):
    """The demo event of the user; made and queued on the first call.

    DE: Das Demo-Event des Nutzers; beim ersten Aufruf angelegt und eingereiht.
    """
    event = demo_service.create_demo(db, user, storage)
    counts = events_service.video_counts(db, user).get(event.id, {})
    return schemas.EventOut.model_validate(event).model_copy(update={"video_counts": counts})
