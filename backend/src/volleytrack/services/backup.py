"""Backup of everything that cannot be made again, and restoring it.

A backup is one zip: a snapshot of the database plus the small data files of every video
(tracks, positions, statistics). The files belong in it because corrections refer to track
numbers: old corrections on newer tracks would number the wrong people. Videos and raw
detections are left out, they are large and stay on the disk.
DE: Sicherung von allem, was nicht neu entstehen kann, und Wiederherstellung. Eine Sicherung ist
ein Zip: Datenbank-Snapshot plus die kleinen Datendateien je Video. Die Dateien gehören dazu,
weil Korrekturen sich auf Tracknummern beziehen. Videos und Roh-Erkennungen bleiben draußen.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import threading
import zipfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

import alembic.command
import alembic.config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Job, User, Video, new_uuid
from volleytrack.services.jobs import ACTIVE_STATUSES, EXPORT_KIND
from volleytrack.services.video_export import output_key
from volleytrack.services.videos import original_key, proxy_key

FOLDER = "backups"
FORMAT = 1
MANIFEST = "manifest.json"
DATABASE = "app.db"
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "db" / "migrations"

MANUAL, BEFORE_RESTORE = "manual", "before_restore"
# The copies made by themselves before a restore; older ones are removed.
# DE: Die automatisch vor einer Wiederherstellung angelegten Kopien; ältere werden gelöscht.
KEEP_BEFORE_RESTORE = 3
# These jobs rewrite the database and the data files together.
# DE: Diese Jobs schreiben Datenbank und Datendateien gemeinsam um.
REWRITING_KINDS = ("track", "postprocess", "stats")

_lock = threading.Lock()


class BackupError(Exception):
    """The backup cannot be made or used now; the message is for the API."""


class BackupBusyError(BackupError):
    """Something else is working on the data (DE: etwas anderes arbeitet mit den Daten)."""


@contextmanager
def _exclusive() -> Iterator[None]:
    if not _lock.acquire(blocking=False):
        raise BackupBusyError("another backup is running")
    try:
        yield
    finally:
        _lock.release()


def _database_path(db: Session) -> Path:
    url = db.get_bind().engine.url
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise BackupError("backups need an SQLite database file")
    return Path(url.database)


def _is_data_file(name: str) -> bool:
    return not name.startswith("original") and (
        name.endswith((".parquet", ".json")) or name == "thumb.jpg"
    )


def _path(storage: Storage, backup_id: str) -> Path:
    return storage.path_for(f"{FOLDER}/{backup_id}.zip")


def _copy_database(src: Path, dst: Path) -> None:
    """Copy page by page through SQLite: safe while the API and the worker have it open.

    DE: Seitenweise über SQLite kopieren: sicher, auch wenn API und Worker sie offen haben.
    """
    with (
        closing(sqlite3.connect(src, timeout=30)) as source,
        closing(sqlite3.connect(dst, timeout=30)) as target,
    ):
        source.backup(target)


def _info(path: Path) -> dict | None:
    """What the list shows; None for a file that is not a readable backup."""
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read(MANIFEST))
        return {
            "id": path.stem,
            "created_at": str(manifest["created_at"]),
            "reason": str(manifest["reason"]),
            "events": int(manifest["events"]),
            "videos": int(manifest["videos"]),
            "teams": int(manifest["teams"]),
            "size_bytes": path.stat().st_size,
        }
    except (OSError, zipfile.BadZipFile, KeyError, ValueError, TypeError):
        return None


def list_backups(storage: Storage) -> list[dict]:
    """Newest first (DE: neueste zuerst)."""
    found = [_info(path) for path in storage.path_for(FOLDER).glob("*.zip")]
    return sorted((b for b in found if b), key=lambda b: b["created_at"], reverse=True)


def backup_file(storage: Storage, backup_id: str) -> tuple[Path, str] | None:
    """Path and download name (DE: Pfad und Dateiname für den Download)."""
    path = _path(storage, backup_id)
    info = _info(path) if path.exists() else None
    if info is None:
        return None
    stamp = info["created_at"][:16].replace("T", "-").replace(":", "")
    return path, f"volleytrack-{stamp}.zip"


def delete_backup(storage: Storage, backup_id: str) -> bool:
    path = _path(storage, backup_id)
    if not path.exists():
        return False
    path.unlink()
    return True


def _refuse_while(db: Session, *conditions) -> None:
    if db.scalar(select(Job.id).where(*conditions).limit(1)) is not None:
        raise BackupBusyError("videos are being processed")


def create_backup(db: Session, storage: Storage) -> dict:
    _refuse_while(db, Job.status == "running", Job.kind.in_(REWRITING_KINDS))
    with _exclusive():
        return _create(_database_path(db), storage, MANUAL)


def _create(database: Path, storage: Storage, reason: str) -> dict:
    folder = storage.path_for(FOLDER)
    folder.mkdir(parents=True, exist_ok=True)
    backup_id = new_uuid()
    part = folder / f"{backup_id}.part"
    try:
        with tempfile.TemporaryDirectory(prefix="tmp-", dir=folder) as tmp:
            snapshot = Path(tmp) / DATABASE
            _copy_database(database, snapshot)
            with closing(sqlite3.connect(snapshot)) as connection:
                # One plain file, without a write-ahead log beside it.
                # DE: Eine einzelne Datei ohne Write-Ahead-Log daneben.
                connection.execute("PRAGMA journal_mode=DELETE")
                # The password protects this app, not a file that may be passed on.
                # DE: Das Passwort schützt diese App, nicht eine Datei, die man weitergibt.
                connection.execute("PRAGMA secure_delete=ON")
                connection.execute("UPDATE users SET password_hash = NULL")
                connection.commit()
                counts = {
                    table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                    for table in ("events", "videos", "teams")
                }
                dirs = [row[0] for row in connection.execute("SELECT storage_dir FROM videos")]
            changed_ns: dict[str, int] = {}
            with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
                archive.write(snapshot, DATABASE)
                for storage_dir in dirs:
                    for path in sorted(storage.path_for(storage_dir).glob("*")):
                        if not path.is_file() or not _is_data_file(path.name):
                            continue
                        key = f"{storage_dir}/{path.name}"
                        # Parquet is compressed already (DE: Parquet ist schon komprimiert).
                        packed = path.suffix in (".parquet", ".jpg")
                        method = zipfile.ZIP_STORED if packed else zipfile.ZIP_DEFLATED
                        changed_ns[key] = path.stat().st_mtime_ns
                        archive.write(path, key, method)
                manifest = {
                    "format": FORMAT,
                    "created_at": datetime.now(UTC).isoformat(),
                    "reason": reason,
                    **counts,
                    "changed_ns": changed_ns,
                }
                archive.writestr(MANIFEST, json.dumps(manifest))
        part.replace(_path(storage, backup_id))
    finally:
        part.unlink(missing_ok=True)
    info = _info(_path(storage, backup_id))
    assert info is not None
    return info


def add_backup(storage: Storage, fileobj: BinaryIO) -> dict:
    """Take in a downloaded backup, e.g. from another disk. Nothing is restored yet.

    DE: Eine heruntergeladene Sicherung aufnehmen. Wiederhergestellt wird noch nichts.
    """
    folder = storage.path_for(FOLDER)
    folder.mkdir(parents=True, exist_ok=True)
    backup_id = new_uuid()
    part = folder / f"{backup_id}.part"
    try:
        with part.open("wb") as out:
            shutil.copyfileobj(fileobj, out, 1024 * 1024)
        if _info(part) is None:
            raise BackupError("not a VolleyTrack backup")
        with tempfile.TemporaryDirectory(prefix="tmp-", dir=folder) as tmp:
            _unpack(part, Path(tmp), storage)
        part.replace(_path(storage, backup_id))
    finally:
        part.unlink(missing_ok=True)
    info = _info(_path(storage, backup_id))
    assert info is not None
    return info


def restore_backup(db: Session, storage: Storage, backup_id: str) -> dict | None:
    """Go back to a backup; the present state is saved as a new backup first.

    Everything that can fail (reading, checking, updating the old database) happens on a
    copy, before anything of the present state is touched.
    DE: Zu einer Sicherung zurückkehren; der jetzige Stand wird vorher gesichert. Alles, was
    scheitern kann, geschieht an einer Kopie, bevor der jetzige Stand angefasst wird.
    """
    path = _path(storage, backup_id)
    if not path.exists():
        return None
    _refuse_while(db, Job.status.in_(ACTIVE_STATUSES))
    database = _database_path(db)
    passwords = dict(db.execute(select(User.username, User.password_hash)).tuples().all())
    # The request's own session must not hold the old state open.
    # DE: Die Session der Anfrage darf den alten Stand nicht offen halten.
    db.close()
    with _exclusive():
        with tempfile.TemporaryDirectory(prefix="tmp-", dir=storage.path_for(FOLDER)) as tmp:
            staged = Path(tmp)
            dirs = _unpack(path, staged, storage)
            _fit_to_disk(staged / DATABASE, staged, storage, passwords)
            saved = _create(database, storage, BEFORE_RESTORE)
            _copy_database(staged / DATABASE, database)
            for storage_dir in dirs:
                _replace_data_files(staged / storage_dir, storage.path_for(storage_dir))
        _forget_old_copies(storage, keep=(saved["id"], backup_id))
    return {"saved_as": saved["id"]}


def _unpack(path: Path, target: Path, storage: Storage) -> list[str]:
    """Unpack and check a backup, bring its database up to date → folders of its videos.

    DE: Sicherung entpacken und prüfen, ihre Datenbank aktualisieren → Ordner ihrer Videos.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read(MANIFEST))
            if manifest.get("format") != FORMAT:
                raise BackupError("backup is from a newer version")
            archive.extract(DATABASE, target)
            _update_database(target / DATABASE)
            with closing(sqlite3.connect(target / DATABASE)) as connection:
                dirs = [row[0] for row in connection.execute("SELECT storage_dir FROM videos")]
            # Only data files of the videos in this database, never a path of the zip's choice.
            # DE: Nur Datendateien der Videos dieser Datenbank, nie ein Pfad nach Wahl des Zips.
            for storage_dir in dirs:
                storage.path_for(storage_dir)  # raises when it leaves the data folder
            allowed = set(dirs)
            for name in archive.namelist():
                folder, _, file = name.rpartition("/")
                if folder not in allowed or not _is_data_file(file):
                    continue
                out = Path(archive.extract(name, target))
                # Cached results are tied to the time stamp of the tracks.
                # DE: Zwischenergebnisse hängen am Zeitstempel der Tracks.
                changed = int(manifest["changed_ns"].get(name, out.stat().st_mtime_ns))
                os.utime(out, ns=(changed, changed))
            return dirs
    except (
        zipfile.BadZipFile,
        sqlite3.DatabaseError,
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
    ) as exc:
        raise BackupError("backup is damaged") from exc


def _update_database(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection:
        if connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise BackupError("backup is damaged")
        revision = connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    config = alembic.config.Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR).replace("%", "%%"))
    config.attributes["database_url"] = f"sqlite:///{path}"
    scripts = ScriptDirectory.from_config(config)
    if revision not in {script.revision for script in scripts.walk_revisions()}:
        raise BackupError("backup is from a newer version")
    if revision != scripts.get_current_head():
        alembic.command.upgrade(config, "head")


def _fit_to_disk(
    database: Path, staged: Path, storage: Storage, passwords: dict[str, str | None]
) -> None:
    """Make the old database agree with the media that is on the disk now.

    The password stays the present one: going back must neither unlock the app nor bring
    back a forgotten password.
    DE: Das Passwort bleibt das jetzige: Zurückgehen darf die App weder entsperren noch ein
    vergessenes Passwort zurückbringen.

    A video deleted since then comes back with its statistics, marked "media deleted".
    Interrupted work does not start by itself, except the preparation of a new video.
    DE: Die alte Datenbank an die jetzt vorhandenen Medien anpassen. Ein seitdem gelöschtes
    Video kommt mit Statistik und ohne Medien zurück. Unterbrochene Arbeit startet nicht von
    selbst, außer der Vorbereitung eines neuen Videos.
    """
    engine = create_engine(f"sqlite:///{database}")
    try:
        with Session(engine) as db:
            for user in db.scalars(select(User)):
                user.password_hash = passwords.get(user.username)
            videos = {video.id: video for video in db.scalars(select(Video))}
            for video in videos.values():
                has_original = storage.exists(original_key(video))
                if not has_original and not storage.exists(proxy_key(video)):
                    video.media_deleted = True
                if video.status == "processing":
                    has_stats = (staged / video.storage_dir / "stats.json").exists()
                    video.status = "processed" if has_stats else "calibrated"
            for job in db.scalars(select(Job)):
                video = videos.get(job.video_id)
                if job.kind == EXPORT_KIND:
                    if video is None or not storage.exists(output_key(video, job.id)):
                        db.delete(job)
                elif job.status in ACTIVE_STATUSES:
                    again = job.kind == "proxy" and video is not None and not video.media_deleted
                    job.status = "queued" if again else "cancelled"
                    job.error = None if again else "restored from a backup"
            db.commit()
    finally:
        engine.dispose()


def _replace_data_files(source: Path, target: Path) -> None:
    """Data files as in the backup; media and raw detections in the folder stay.

    DE: Datendateien wie in der Sicherung; Medien und Roh-Erkennungen im Ordner bleiben.
    """
    target.mkdir(parents=True, exist_ok=True)
    wanted = {path.name: path for path in source.glob("*")}
    for path in target.glob("*"):
        if path.is_file() and _is_data_file(path.name) and path.name not in wanted:
            path.unlink()
    for name, path in wanted.items():
        path.replace(target / name)


def _forget_old_copies(storage: Storage, keep: tuple[str, ...]) -> None:
    copies = [b["id"] for b in list_backups(storage) if b["reason"] == BEFORE_RESTORE]
    for backup_id in copies[KEEP_BEFORE_RESTORE:]:
        if backup_id not in keep:
            delete_backup(storage, backup_id)
