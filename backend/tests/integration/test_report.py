"""The PDF report of a match: two pages, whatever is in the event (SPEC §5.11a).

DE: Der PDF-Bericht eines Spiels: höchstens zwei Seiten, egal was im Event steht.
"""

from __future__ import annotations

import json
import re

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from volleytrack.db.models import Event, User, Video
from volleytrack.services import report

FPS = 25


@pytest.fixture
def written(monkeypatch) -> list[str]:
    """Every piece of text that lands on the paper (DE: jeder Text auf dem Papier)."""
    texts: list[str] = []
    write, table = report._Page._write, report._Page.table

    def spy_write(self, x, y, text, *args, **kwargs):
        assert report.MARGIN - 20 < y < report.PAGE_H, text
        texts.append(text)
        write(self, x, y, text, *args, **kwargs)

    def spy_table(self, rows, *args, **kwargs):
        texts.extend("|".join(row) for row in rows[1:])
        table(self, rows, *args, **kwargs)
        assert self.y > report.BOTTOM - 15

    monkeypatch.setattr(report._Page, "_write", spy_write)
    monkeypatch.setattr(report._Page, "table", spy_table)
    return texts


def _pages(client, event_id: str) -> int:
    response = client.get(f"/api/events/{event_id}/report.pdf")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
    return int(re.search(rb"/Count (\d+)", response.content).group(1))


def _match(api, tmp_path, make_video, numbers: range, **event) -> tuple[str, str, list[str]]:
    """A match with statistics for ``numbers`` in both teams; the second team is the own one."""
    client = api.client
    teams = [
        client.post("/api/teams", json={"name": name, "is_mine": mine}).json()["id"]
        for name, mine in (("Гості", False), ("Ґедзі", True))
    ]
    body = {"title": "Фінал", "team_a_id": teams[0], "team_b_id": teams[1], **event}
    event_id = client.post("/api/events", json=body).json()["id"]
    path = make_video(tmp_path / "a.mp4", frames=FPS)
    files = {"file": ("a.mp4", path.read_bytes(), "video/mp4")}
    video_id = client.post(f"/api/events/{event_id}/videos", files=files).json()["id"]
    video = api.session.get(Video, video_id)
    video.fps, video.duration_s = float(FPS), 4000.0
    api.session.commit()

    players, rows = {}, []
    for t, team_id in enumerate(teams):
        for number in numbers:
            track = str(100 * t + number)
            players[f"player:{team_id}:{number}"] = {
                "label": f"№{number}", "team_id": team_id, "number": number,
                "track_ids": [track], "visible_s": 600.0, "estimated_s": 60.0,
                "distance_m": 400.0 + number, "distance_per_min": 40.0, "avg_speed_mps": 0.7,
                "max_speed_mps": 5.0, "sprints": 2, "zones_pct": {"1": 1.0},
            }  # fmt: skip
            rows += [
                {"frame_idx": f, "track_id": track, "x_m": 2.0, "y_m": 4.0 + 10 * t,
                 "visible": True}
                for f in range(5)
            ]  # fmt: skip
    folder = video.storage_dir
    api.storage.save(f"{folder}/stats.json", json.dumps({"players": players}).encode())
    pq.write_table(pa.Table.from_pylist(rows), api.storage.path_for(f"{folder}/positions.parquet"))
    return event_id, video_id, teams


def test_own_team_first_with_score_actions_and_notes(api, tmp_path, make_video, written) -> None:
    client = api.client
    event_id, video, (guests, own) = _match(
        api, tmp_path, make_video, range(1, 8), date="2026-12-20", location="Зал 1"
    )
    for i, winner in enumerate((own, own, guests)):
        body = {"frame_start": 100 + 500 * i, "frame_end": 350 + 500 * i}
        rally = client.post(f"/api/videos/{video}/rallies", json=body).json()["id"]
        client.patch(f"/api/rallies/{rally}", json={"point_team_id": winner})
    tag = {"frame_idx": 340, "kind": "attack", "team_id": own, "number": 7}
    assert client.post(f"/api/videos/{video}/actions", json=tag).status_code == 201
    note = {"frame_idx": 700, "text": "Блок спізнився"}
    client.post(f"/api/videos/{video}/notes", json=note)

    assert _pages(client, event_id) == 2
    assert "Матч · 20.12.2026 · Зал 1" in written
    # The own team is team B of the event, yet it stands on the left.
    # DE: Das eigene Team ist Team B des Events, steht aber links.
    assert written.index("Ґедзі") < written.index("Гості")
    assert "Сети: 2:1" in written
    assert "№7|10,0|407|41|18,0|2|10|0|0|0|0|0|1|0|1|0|0|0|1" in written
    assert "№1|10,0|401|40|18,0|2|10|0|0|0|0|0|0|0|0|0|0|0|0" in written
    assert "407 м" in written
    assert written.index("Розіграш 2") + 1 == written.index("Блок спізнився")


def test_a_full_event_still_has_two_pages(api, tmp_path, make_video, written) -> None:
    client = api.client
    event_id, video, _ = _match(
        api, tmp_path, make_video, range(1, 26), title="Дуже довга назва <b>&</b> " * 9,
        notes="Довга думка про гру. " * 60,
    )  # fmt: skip
    for i in range(60):
        body = {"frame_idx": 10 * i, "text": "Довга нотатка на цілий рядок і ще трохи " * 9}
        assert client.post(f"/api/videos/{video}/notes", json=body).status_code == 201
    assert _pages(client, event_id) == 2
    assert "Ще гравців: 7. Усі є в застосунку і в Excel." in written
    left_out = next(text for text in written if text.startswith("Ще нотаток"))
    assert 40 < int(re.search(r"\d+", left_out).group()) < 60


def test_nothing_processed_and_old_numbers(api, tmp_path, make_video, written) -> None:
    client = api.client
    empty = client.post("/api/events", json={"title": "Тренування", "kind": "training"}).json()
    assert _pages(client, empty["id"]) <= 2
    assert any("номерами ще немає" in text for text in written)

    event_id, video_id, _ = _match(api, tmp_path, make_video, range(1, 3))
    key = f"{api.session.get(Video, video_id).storage_dir}/stats.json"
    data = json.loads(api.storage.path_for(key).read_text())
    for player in data["players"].values():
        del player["estimated_s"]
    api.storage.save(key, json.dumps(data).encode())
    written.clear()
    _pages(client, event_id)
    # Too high numbers are marked and win no place among the best ones.
    # DE: Zu hohe Werte sind markiert und stehen nicht unter den besten.
    assert "№1|10,0|401*|40|18,0|2|–" in written
    assert "найбільша дистанція" not in written


def test_other_owner_and_unknown_event(api) -> None:
    client = api.client
    event_id = client.post("/api/events", json={"title": "Чужа"}).json()["id"]
    api.session.get(Event, event_id).owner_id = (
        api.session.query(User).filter_by(username="other").one().id
    )
    api.session.commit()
    assert client.get(f"/api/events/{event_id}/report.pdf").status_code == 404
    assert client.get("/api/events/nope/report.pdf").status_code == 404


def test_both_halves_fold_onto_one() -> None:
    """Zone 1 of the near and of the far team is the same corner, right behind the net."""
    full = np.zeros((136, 68))
    full[round((2.0 + 8) / 0.25), round((8.0 + 4) / 0.25)] = 1.0  # near half, zone 1
    full[round((16.0 + 8) / 0.25) - 1, round((1.0 + 4) / 0.25) - 1] = 1.0  # far half, zone 1
    half = report.own_half(full)
    assert half.shape == (48, 48)
    assert np.argwhere(half > 0).tolist() == [[27, 38]]
    assert half.max() == 1.0
