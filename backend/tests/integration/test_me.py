"""Integration tests for GET /api/me.

DE: Integrationstests für GET /api/me.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from volleytrack.db.models import User
from volleytrack.db.session import get_db


def _override_get_db(session):
    def override() -> object:
        yield session

    return override


def test_me_returns_local_user(app, db_session) -> None:
    db_session.add(User(username="local", role="admin"))
    db_session.commit()

    app.dependency_overrides[get_db] = _override_get_db(db_session)
    with TestClient(app) as client:
        response = client.get("/api/me")

    assert response.status_code == 200
    body = response.json()
    assert body["username"] == "local"
    assert body["role"] == "admin"
    assert body["id"]


def test_me_500_when_local_user_missing(app, db_session) -> None:
    # No user seeded -> get_current_user must surface a clear server error.
    app.dependency_overrides[get_db] = _override_get_db(db_session)
    with TestClient(app) as client:
        response = client.get("/api/me")

    assert response.status_code == 500
