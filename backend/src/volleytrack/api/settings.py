"""Settings endpoints (SPEC §6, §8).

DE: Settings-Endpunkte (SPEC §6, §8).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import settings as settings_service
from volleytrack.services import videos as videos_service

router = APIRouter(tags=["settings"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


@router.get("/settings")
def get_settings(db: Db, user: CurrentUser):
    return settings_service.get_settings(db, user)


@router.put("/settings")
def put_settings(values: dict[str, dict], db: Db, user: CurrentUser):
    return settings_service.put_settings(db, user, values)


@router.get("/settings/storage")
def storage_usage(db: Db, user: CurrentUser, storage: StorageDep):
    return videos_service.storage_usage(db, user, storage)
