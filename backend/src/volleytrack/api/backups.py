"""Backup endpoints (SPEC §5.13): list, create, upload, download, restore, delete.

DE: Endpunkte für Sicherungen: auflisten, anlegen, hochladen, herunterladen, wiederherstellen.
"""

from __future__ import annotations

import errno
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import backup as backup_service


def require_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    """A backup holds the data of every user, so it is not for everyone.

    DE: Eine Sicherung enthält die Daten aller Benutzer, sie ist also nicht für jeden.
    """
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "only for the administrator")
    return user


router = APIRouter(tags=["backups"], dependencies=[Depends(require_admin)])

Db = Annotated[Session, Depends(get_db)]
StorageDep = Annotated[Storage, Depends(get_storage)]


class BackupOut(BaseModel):
    id: str
    created_at: str
    reason: str
    events: int
    videos: int
    teams: int
    size_bytes: int


class RestoreOut(BaseModel):
    # Backup of the state before the restore (DE: Sicherung des Stands davor).
    saved_as: str


NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "backup not found")


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except backup_service.BackupBusyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except backup_service.BackupError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except OSError as exc:
        if exc.errno != errno.ENOSPC:
            raise
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "disk is full") from exc


@router.get("/backups", response_model=list[BackupOut])
def list_backups(storage: StorageDep):
    return backup_service.list_backups(storage)


@router.post("/backups", response_model=BackupOut, status_code=status.HTTP_201_CREATED)
def create_backup(db: Db, storage: StorageDep):
    with _errors():
        return backup_service.create_backup(db, storage)


@router.post("/backups/upload", response_model=BackupOut, status_code=status.HTTP_201_CREATED)
def upload_backup(file: UploadFile, storage: StorageDep):
    with _errors():
        return backup_service.add_backup(storage, file.file)


@router.get("/backups/{backup_id}/download")
def download_backup(backup_id: UUID, storage: StorageDep):
    found = backup_service.backup_file(storage, str(backup_id))
    if found is None:
        raise NOT_FOUND
    path, filename = found
    return FileResponse(path, media_type="application/zip", filename=filename)


@router.post("/backups/{backup_id}/restore", response_model=RestoreOut)
def restore_backup(backup_id: UUID, db: Db, storage: StorageDep):
    with _errors():
        result = backup_service.restore_backup(db, storage, str(backup_id))
    if result is None:
        raise NOT_FOUND
    return result


@router.delete("/backups/{backup_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_backup(backup_id: UUID, storage: StorageDep) -> None:
    if not backup_service.delete_backup(storage, str(backup_id)):
        raise NOT_FOUND
