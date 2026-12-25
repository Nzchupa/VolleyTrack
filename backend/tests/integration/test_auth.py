"""The optional password of the app: what it closes, and that nobody is locked out by it.

DE: Das optionale Passwort der App: was es sperrt, und dass es niemanden aussperrt.
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from volleytrack import reset_password
from volleytrack.api import auth as auth_api
from volleytrack.core import password as pw
from volleytrack.core.auth import SESSION_COOKIE
from volleytrack.db.models import User

SECRET = "м'яч-2026"
OPEN = {f"/api{path}" for path in ("/health", "/auth/status", "/auth/login", "/auth/logout")}


@pytest.fixture(autouse=True)
def _fresh_brake():
    pw.brake.reset()
    yield
    pw.brake.reset()


def set_password(client, new, current=None):
    return client.put("/api/auth/password", json={"new": new, "current": current})


def login(client, password, remember=False):
    return client.post("/api/auth/login", json={"password": password, "remember": remember})


def status(client) -> tuple[bool, bool]:
    body = client.get("/api/auth/status").json()
    return body["password_set"], body["signed_in"]


def test_without_a_password_nothing_changes(api) -> None:
    assert status(api.client) == (False, True)
    assert api.client.get("/api/teams").status_code == 200
    assert login(api.client, "whatever").json() == {"password_set": False, "signed_in": True}


def test_lock_and_sign_in_keep_the_data(api) -> None:
    client = api.client
    team = client.post("/api/teams", json={"name": "Наша"}).json()
    assert set_password(client, SECRET).status_code == 200
    # Whoever sets it stays signed in (DE: Wer es setzt, bleibt angemeldet).
    assert status(client) == (True, True)

    assert client.post("/api/auth/logout").status_code == 204
    assert status(client) == (True, False)
    locked = client.get("/api/teams")
    assert (locked.status_code, locked.json()["detail"]) == (401, "password required")

    wrong = login(client, "не той")
    assert (wrong.status_code, wrong.json()["detail"]) == (403, "wrong password")
    assert status(client) == (True, False)
    assert login(client, SECRET).status_code == 200
    assert [t["id"] for t in client.get("/api/teams").json()] == [team["id"]]


def test_every_endpoint_is_closed(api, app) -> None:
    """Also endpoints added later must not forget the user.

    DE: Auch später hinzugefügte Endpunkte dürfen den Benutzer nicht vergessen.
    """
    set_password(api.client, SECRET)
    api.client.cookies.clear()
    checked = 0
    for route, operations in app.openapi()["paths"].items():
        if route in OPEN:
            continue
        path = re.sub(r"{[^}]*}", "00000000-0000-4000-8000-000000000000", route)
        for method in operations:
            answer = api.client.request(method.upper(), path)
            assert answer.status_code == 401, f"{method} {route}"
            checked += 1
    assert checked > 50
    # Not part of the schema (DE: nicht Teil des Schemas).
    with (
        pytest.raises((WebSocketDisconnect, WebSocketDenialResponse)),
        api.client.websocket_connect("/api/ws/jobs") as socket,
    ):
        socket.receive_json()


def test_cookie(api) -> None:
    set_password(api.client, SECRET)
    short = login(api.client, SECRET).headers["set-cookie"].lower()
    assert "httponly" in short and "samesite=strict" in short and "max-age" not in short
    remembered = login(api.client, SECRET, remember=True).headers["set-cookie"].lower()
    assert f"max-age={auth_api.REMEMBER_S}" in remembered


@pytest.mark.parametrize(
    "change",
    [
        lambda token: "",
        lambda token: "x",
        lambda token: ".",
        lambda token: token[:-1] + ("0" if token[-1] != "0" else "1"),
        lambda token: "9" + token,
        lambda token: "²." + token.partition(".")[2],
    ],
)
def test_a_changed_token_is_refused(change) -> None:
    token = pw.make_token("local", "hash", 60)
    assert pw.token_valid(token, "local", "hash")
    assert not pw.token_valid(change(token), "local", "hash")
    assert not pw.token_valid(token, "other", "hash")
    assert not pw.token_valid(pw.make_token("local", "hash", -1), "local", "hash")


def test_changing_the_password_ends_other_sessions(api) -> None:
    client = api.client
    set_password(client, SECRET)
    other_browser = client.cookies.get(SESSION_COOKIE)
    assert set_password(client, "новий-пароль").status_code == 403
    assert set_password(client, "новий-пароль", "не той").status_code == 403
    assert set_password(client, "корот", SECRET).status_code == 422
    assert set_password(client, "новий-пароль", SECRET).status_code == 200
    assert client.get("/api/teams").status_code == 200

    client.cookies.clear()
    header = {"cookie": f"{SESSION_COOKIE}={other_browser}"}
    assert client.get("/api/teams", headers=header).status_code == 401
    assert login(client, SECRET).status_code == 403
    assert login(client, "новий-пароль").status_code == 200

    assert set_password(client, None, "не той").status_code == 403
    assert set_password(client, None, "новий-пароль").status_code == 200
    client.cookies.clear()
    assert status(client) == (False, True)


def test_guessing_is_slowed_down(api, monkeypatch) -> None:
    now = 1000.0
    monkeypatch.setattr(pw.time, "monotonic", lambda: now)
    client = api.client
    set_password(client, SECRET)
    client.cookies.clear()
    for _ in range(pw.GuessBrake.FREE_TRIES):
        assert login(client, "не той").status_code == 403
    paused = login(client, SECRET)
    assert (paused.status_code, paused.json()["detail"]) == (429, "too many wrong passwords")
    now += pw.GuessBrake.PAUSE_S
    assert login(client, "не той").status_code == 403
    assert login(client, SECRET).status_code == 429
    now += pw.GuessBrake.PAUSE_S
    assert login(client, SECRET).status_code == 200


def test_the_same_letter_typed_in_two_ways() -> None:
    stored = pw.hash_password("Київ-2026")
    assert "Ки" not in stored
    assert pw.verify_password("Ки\u0456\u0308в-2026", stored)
    assert not pw.verify_password("Киів-2026", stored)
    assert stored != pw.hash_password("Київ-2026")
    assert not pw.verify_password("\ud800", stored)


def test_a_forgotten_password_can_be_removed(api, monkeypatch) -> None:
    set_password(api.client, SECRET)
    api.client.cookies.clear()
    factory = sessionmaker(bind=api.session.get_bind())
    monkeypatch.setattr(reset_password, "get_session_factory", lambda: factory)
    reset_password.main()
    api.session.expire_all()
    assert api.session.scalar(select(User).where(User.username == "local")).password_hash is None
    assert status(api.client) == (False, True)
