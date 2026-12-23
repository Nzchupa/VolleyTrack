"""Drives the app in tests the way the browser and the worker process do.

DE: Bedient die App in Tests so, wie es Browser und Worker-Prozess tun.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from volleytrack.core.storage import LocalStorage
from volleytrack.cv import drawn_match as sm
from volleytrack.db import session as db_session_module
from volleytrack.db.models import Job
from volleytrack.main import create_app
from volleytrack.worker.cloud_processor import ModalProcessor
from volleytrack.worker.loop import run_worker


@dataclass(frozen=True)
class Footage:
    """The two files of the match and what really happened in them."""

    paths: tuple[Path, Path]
    truth: tuple[sm.Half, sm.Half]


class App:
    """What the owner has in front of them: the API and a worker on one data folder.

    DE: Was der Besitzer vor sich hat: die API und ein Worker auf einem Datenordner.
    """

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.client = TestClient(create_app())
        self.ids: dict[str, str] = {}

    def call(self, method: str, path: str, *, status: int | None = None, **kwargs):
        response = self.client.request(method, f"/api{path}", **kwargs)
        if status is None:
            assert response.is_success, f"{method} {path}: {response.status_code} {response.text}"
        else:
            assert response.status_code == status, f"{method} {path}: {response.text}"
        is_json = response.headers.get("content-type", "").startswith("application/json")
        return response.json() if is_json and response.content else response

    def get(self, path: str, **params):
        return self.call("GET", path, params=params)

    def post(self, path: str, **body):
        return self.call("POST", path, json=body)

    def put(self, path: str, **body):
        return self.call("PUT", path, json=body)

    def patch(self, path: str, **body):
        return self.call("PATCH", path, json=body)

    def work(self) -> None:
        """Let the worker empty the queue; every job must succeed.

        DE: Den Worker die Warteschlange abarbeiten lassen; jeder Job muss gelingen.
        """
        factory = db_session_module.get_session_factory()
        processor = ModalProcessor(LocalStorage(self.data_dir))
        while True:
            with factory() as db:
                if db.scalar(select(Job.id).where(Job.status == "queued").limit(1)) is None:
                    break
            run_worker(processor, once=True)
        with factory() as db:
            broken = [(j.kind, j.error) for j in db.scalars(select(Job)) if j.status != "done"]
        assert broken == [], broken

    def upload(self, event_id: str, path: Path) -> str:
        with path.open("rb") as file:
            files = {"file": (path.name, file, "video/mp4")}
            return self.call("POST", f"/events/{event_id}/videos", files=files)["id"]

    def calibrate(self, video_id: str, near_team: str | None, camera=sm.STAND) -> dict:
        return self.put(
            f"/videos/{video_id}/calibration",
            frame_idx=0,
            points=sm.calibration_points(camera),
            width=sm.WIDTH,
            height=sm.HEIGHT,
            near_side_team_id=near_team,
        )
