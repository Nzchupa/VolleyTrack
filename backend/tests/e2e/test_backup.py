"""Backup and restore of a processed match, through the API and with real files.

DE: Sicherung und Wiederherstellung eines verarbeiteten Spiels, über die API, echte Dateien.
"""

from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from contextlib import closing

import pytest
from app_driver import App
from test_match import OtherOrder, enter_lineups, players

from volleytrack.cv import drawn_match as sm
from volleytrack.worker import processor as processor_module

pytestmark = pytest.mark.e2e


def state(app: App) -> dict:
    """Everything the owner sees of the match."""
    event = app.ids["event"]
    videos = (app.ids["video1"], app.ids["video2"])
    return {
        "teams": app.get("/teams"),
        "events": app.get("/events"),
        "players": players(app),
        "score": app.get(f"/events/{event}/score"),
        "tracks": [app.get(f"/videos/{v}/tracks") for v in videos],
        "edits": [app.get(f"/videos/{v}/track-edits") for v in videos],
        "actions": [app.get(f"/videos/{v}/actions") for v in videos],
        "notes": app.get(f"/events/{event}/notes"),
        "overlay": [app.get(f"/videos/{v}/overlay", from_s=3, to_s=4) for v in videos],
    }


def test_back_to_the_state_of_the_backup(match: App, monkeypatch) -> None:
    app = match
    enter_lineups(app)
    tag = {"kind": "ace", "team_id": app.ids["A"], "number": 7}
    app.post(f"/videos/{app.ids['video1']}/actions", frame_idx=100, **tag)
    app.post(f"/videos/{app.ids['video2']}/notes", frame_idx=50, text="Пам'ятати про блок")
    before = state(app)
    mine = [a for a in before["actions"][0] if a["source"] == "manual"]
    assert len(mine) == len(before["notes"]) == 1
    backup = app.post("/backups")
    assert (backup["events"], backup["videos"], backup["teams"]) == (1, 2, 2)
    with zipfile.ZipFile(app.data_dir / "backups" / f"{backup['id']}.zip") as archive:
        assert not [n for n in archive.namelist() if n.endswith(".mp4") or "detections" in n]

    # New track numbers, a changed team, a new event, one video gone.
    # DE: Neue Tracknummern, geändertes Team, neues Event, ein Video weg.
    monkeypatch.setattr(processor_module, "UltralyticsDetector", OtherOrder)
    app.post(f"/videos/{app.ids['video1']}/process", preset="accurate")
    app.work()
    app.patch(f"/teams/{app.ids['A']}", name="Інша назва")
    app.post("/events", title="Після копії")
    app.call("DELETE", f"/actions/{mine[0]['id']}")
    app.call("DELETE", f"/videos/{app.ids['video2']}")
    changed = [
        app.get("/teams"),
        app.get("/events"),
        app.get(f"/videos/{app.ids['video1']}/tracks"),
    ]

    saved = app.post(f"/backups/{backup['id']}/restore")["saved_as"]
    assert state(app) == before | {"events": app.get("/events")}
    assert [e["title"] for e in app.get("/events")] == [before["events"][0]["title"]]
    assert app.get(f"/videos/{app.ids['video1']}")["media_deleted"] is False
    assert app.get(f"/videos/{app.ids['video2']}")["media_deleted"] is True

    # Corrections still work, also for the video that is only numbers now.
    # DE: Korrekturen gehen weiter, auch beim Video, das nur noch aus Zahlen besteht.
    for video in (app.ids["video1"], app.ids["video2"]):
        track = app.get(f"/videos/{video}/tracks")[0]["track_no"]
        app.post(f"/videos/{video}/track-edits", op="delete", payload={"track_no": track})
    app.work()

    # And back again to the state before the restore.
    # DE: Und wieder zurück zum Stand vor der Wiederherstellung.
    app.post(f"/backups/{saved}/restore")
    assert [
        app.get("/teams"), app.get("/events"), app.get(f"/videos/{app.ids['video1']}/tracks")
    ] == changed  # fmt: skip


def test_backup_on_another_computer(match: App, environment, tmp_path) -> None:
    from conftest import migrate, new_app

    enter_lineups(match)
    before = state(match)
    backup = match.post("/backups")
    content = match.get(f"/backups/{backup['id']}/download").content

    other_dir = tmp_path / "інший комп'ютер" / "data"
    other_dir.mkdir(parents=True)
    other = new_app(environment, other_dir)
    migrate()
    other.ids = match.ids
    files = {"file": ("copy.zip", content, "application/zip")}
    added = other.call("POST", "/backups/upload", files=files)
    assert other.get("/events") == []  # nothing happens before "restore"
    other.post(f"/backups/{added['id']}/restore")
    after = state(other)
    assert after["players"] == before["players"]
    assert after["score"] == before["score"]
    assert other.get(f"/videos/{other.ids['video1']}")["media_deleted"] is True


def test_no_restore_while_videos_wait_for_processing(match: App) -> None:
    backup = match.post("/backups")
    match.post(f"/videos/{match.ids['video1']}/process", preset="fast")
    match.call("POST", f"/backups/{backup['id']}/restore", status=409)
    assert len(match.get("/backups")) == 1


def test_old_and_foreign_and_broken_files(empty_app: App, tmp_path) -> None:
    app = empty_app
    team = app.post("/teams", name="Стара", color_primary=sm.HEX["A"])
    backup = app.post("/backups")
    path = app.data_dir / "backups" / f"{backup['id']}.zip"
    with zipfile.ZipFile(path) as archive:
        database, manifest = archive.read("app.db"), json.loads(archive.read("manifest.json"))

    def upload(change: str | None, status: int, extra: dict | None = None):
        copy = tmp_path / "app.db"
        copy.write_bytes(database)
        if change:
            with closing(sqlite3.connect(copy)) as connection:
                connection.executescript(change)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("app.db", copy.read_bytes())
            archive.writestr("manifest.json", json.dumps(manifest))
            for name, content in (extra or {}).items():
                archive.writestr(name, content)
        files = {"file": ("b.zip", buffer.getvalue(), "application/zip")}
        return app.call("POST", "/backups/upload", files=files, status=status)

    # Made before the last migration: updated while restoring.
    # DE: Vor der letzten Migration entstanden: wird beim Wiederherstellen aktualisiert.
    old = upload(
        "DROP TABLE rally_reviews;"
        "DROP TABLE notes;"
        "DROP TABLE action_tags;"
        "ALTER TABLE videos DROP COLUMN side_switches;"
        "UPDATE alembic_version SET version_num = 'd5e6f7a8b9c0';",
        201,
        extra={"../../evil.json": "{}", "users/evil.json": "{}"},
    )
    app.call("DELETE", f"/teams/{team['id']}")
    app.post(f"/backups/{old['id']}/restore")
    assert app.get("/teams") == [team]
    app.post("/events", title="Після оновлення")
    assert list(tmp_path.rglob("evil.json")) == []

    newer = upload("UPDATE alembic_version SET version_num = 'ffffffffffff';", 422)
    assert newer["detail"] == "backup is from a newer version"
    upload("DROP TABLE alembic_version;", 422)
    files = {"file": ("b.zip", b"not a zip", "application/zip")}
    app.call("POST", "/backups/upload", files=files, status=422)
    escaping = (
        "INSERT INTO events (id, owner_id, kind, title, created_at, updated_at) "
        "SELECT 'e', id, 'match', 't', '2026-01-01 00:00:00', '2026-01-01 00:00:00' FROM users;"
        "INSERT INTO videos (id, owner_id, event_id, order_index, original_filename, storage_dir,"
        " status, media_deleted, created_at, updated_at) SELECT 'v', id, 'e', 0, 'x.mp4', "
        "'../../out', 'processed', 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00' FROM users;"
    )
    upload(escaping, 422, extra={"../../out/stats.json": "{}"})
    assert [p.name for p in (app.data_dir / "backups").iterdir() if p.suffix != ".zip"] == []


def test_only_the_last_copies_before_a_restore_are_kept(empty_app: App) -> None:
    app = empty_app
    backup = app.post("/backups")
    for _ in range(5):
        app.post(f"/backups/{backup['id']}/restore")
    reasons = [b["reason"] for b in app.get("/backups")]
    assert sorted(reasons) == ["before_restore"] * 3 + ["manual"]
    for item in app.get("/backups"):
        app.call("DELETE", f"/backups/{item['id']}")
    assert app.get("/backups") == []
    app.call("POST", f"/backups/{backup['id']}/restore", status=404)


def test_the_password_is_not_part_of_a_backup(empty_app: App) -> None:
    """Going back neither unlocks the app nor brings back an old, forgotten password.

    DE: Zurückgehen entsperrt die App nicht und bringt kein altes, vergessenes Passwort zurück.
    """
    app = empty_app
    first, second = "перший-пароль", "другий-пароль"
    without = app.post("/backups")
    app.put("/auth/password", new=first)
    with_first = app.post("/backups")
    path = app.data_dir / "backups" / f"{with_first['id']}.zip"
    with zipfile.ZipFile(path) as archive:
        assert b"scrypt$" not in archive.read("app.db")

    app.put("/auth/password", new=second, current=first)
    for backup in (without, with_first):
        app.post(f"/backups/{backup['id']}/restore")
        assert app.get("/auth/status") == {"password_set": True, "signed_in": True}
        app.call("POST", "/auth/login", json={"password": first}, status=403)
        app.post("/auth/login", password=second)
