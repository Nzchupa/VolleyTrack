"""Stats per set and rally, side switches, reliability (SPEC §5.6d, §5.9).

DE: Statistik je Satz und Ballwechsel, Seitenwechsel, Verlässlichkeit.
"""

from __future__ import annotations

import io
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from openpyxl import load_workbook
from sqlalchemy import select

from volleytrack.db.models import Calibration, Job, Lineup, PlayerAnchor, Video

FPS = 25.0


@pytest.fixture
def match(api, sample_video):
    """Two teams, one video; player 7 walks 1 m/s near the net side y = 3, then y = 15.

    Set 1 = rallies at frames 0–99 and 200–299, set 2 = 500–599; the sides change at 400.
    """
    client = api.client
    teams = [client.post("/api/teams", json={"name": n}).json()["id"] for n in ("Ми", "Вони")]
    event_id = client.post(
        "/api/events", json={"title": "E", "team_a_id": teams[0], "team_b_id": teams[1]}
    ).json()["id"]
    video_id = client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("s.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]
    video = api.session.get(Video, video_id)
    video.fps, video.duration_s, video.status = FPS, 40.0, "processed"
    rows = [
        {
            "frame_idx": f,
            "t_s": f / FPS,
            "track_id": "4",
            "x_m": (1.0 if f < 400 else 5.0) + (f % 100) / FPS,
            "y_m": 3.0 if f < 400 else 15.0,
            "speed_mps": 1.0 if f % 100 < 99 else 100.0,
            "visible": True,
            "interpolated": False,
            "estimated": 20 <= f < 40,
        }
        for f in range(600)
    ]
    for name in ("positions", "tracks_raw"):
        buffer = io.BytesIO()
        pq.write_table(pa.Table.from_pylist(rows), buffer)
        api.storage.save(f"{video.storage_dir}/{name}.parquet", buffer.getvalue())
    key = f"player:{teams[0]}:7"
    player = {
        "key": key,
        "label": "№7",
        "team_id": teams[0],
        "number": 7,
        "track_ids": ["4"],
        "visible_s": 24.0,
        "distance_m": 24.0,
    }
    api.storage.save(
        f"{video.storage_dir}/stats.json", json.dumps({"players": {key: player}}).encode()
    )
    rallies = [
        client.post(
            f"/api/videos/{video_id}/rallies", json={"frame_start": f, "frame_end": f + 99}
        ).json()["id"]
        for f in (0, 200, 500)
    ]
    client.patch(f"/api/rallies/{rallies[2]}", json={"set_start": True})
    api.session.query(Job).delete()
    api.session.commit()
    return event_id, video_id, teams, key, rallies


def test_numbers_of_one_set_and_one_rally(api, match) -> None:
    event_id, _, _, key, rallies = match
    url = f"/api/events/{event_id}/stats"

    def player(**scope):
        return api.client.get(url, params=scope).json()["players"].get(key)

    # Older results have no estimated share yet.
    assert (player()["visible_s"], player()["estimated_s"]) == (24.0, None)
    first = player(rally_id=rallies[0])
    assert first["visible_s"] == pytest.approx(99 / FPS)
    assert first["distance_m"] == pytest.approx(98 / FPS, rel=0.01)
    assert first["estimated_s"] == pytest.approx(20 / FPS)
    # A set includes the pause between its rallies: frames 0–299.
    assert player(set_no=1)["visible_s"] == pytest.approx(297 / FPS)
    assert player(set_no=2)["zones_pct"]["6"] > 0.2

    # Moved borders count at once, without a new stats run.
    api.client.patch(f"/api/rallies/{rallies[0]}", json={"frame_end": 49})
    assert player(rally_id=rallies[0])["visible_s"] == pytest.approx(50 / FPS)

    assert api.client.get(url, params={"set_no": 9}).status_code == 404
    assert api.client.get(url, params={"rally_id": "nope"}).status_code == 404


def _half(grid: list[list[float]]) -> tuple[float, float]:
    middle = len(grid) // 2
    return max(map(max, grid[:middle])), max(map(max, grid[middle:]))


def test_side_switch_keeps_the_heatmap_on_one_half(api, match) -> None:
    client, session = api.client, api.session
    event_id, video_id, _, key, _ = match
    url = f"/api/events/{event_id}/heatmap"

    def halves(**scope):
        return _half(client.get(url, params={"key": key, **scope}).json()["heatmap"])

    assert min(halves()) > 0.3
    assert halves(set_no=2)[0] < 0.01
    saved = client.put(f"/api/videos/{video_id}/side-switches", json={"frames": [400, 400]})
    assert saved.json()["side_switches"] == [400]
    assert sorted(j.kind for j in session.scalars(select(Job))) == ["postprocess", "stats"]
    assert halves()[1] < 0.01
    assert halves(set_no=2)[1] < 0.01

    # Unchanged: nothing to compute. Past the end or negative: refused.
    session.query(Job).delete()
    client.put(f"/api/videos/{video_id}/side-switches", json={"frames": [400]})
    assert session.scalars(select(Job)).all() == []
    for frames in ([2000], [-1]):
        bad = client.put(f"/api/videos/{video_id}/side-switches", json={"frames": frames})
        assert bad.status_code == 422
    assert client.put("/api/videos/nope/side-switches", json={"frames": []}).status_code == 404
    cleared = client.put(f"/api/videos/{video_id}/side-switches", json={"frames": []})
    assert cleared.json()["side_switches"] is None


def test_side_switch_moves_clicked_players_to_the_right_team(api, match) -> None:
    client, session = api.client, api.session
    event_id, video_id, (ours, theirs), _, _ = match
    owner_id = session.get(Video, video_id).owner_id
    session.add(
        Calibration(
            video_id=video_id,
            frame_idx=0,
            points={},
            homography=[],
            reprojection_error_px=0.0,
            visible_polygon=[],
            near_side_team_id=ours,
        )
    )
    base = {"owner_id": owner_id, "video_id": video_id, "x_px": 1.0, "y_px": 1.0}
    session.add_all(
        [
            PlayerAnchor(**base, frame_idx=0, side="near", team_id=ours, number=1),
            PlayerAnchor(**base, frame_idx=500, side="near", team_id=ours, number=2),
            PlayerAnchor(**base, frame_idx=500, side="far", team_id=theirs, number=3),
        ]
    )
    lineup = {"owner_id": owner_id, "video_id": video_id}
    session.add_all(
        [
            Lineup(**lineup, team_id=ours, from_frame=0, zones={"1": 1}),
            Lineup(**lineup, team_id=ours, from_frame=500, zones={"1": 2}),
            Lineup(**lineup, team_id=theirs, from_frame=500, zones={"1": 3}),
        ]
    )
    session.commit()

    def state():
        session.expire_all()
        return (
            {a.number: a.team_id for a in session.scalars(select(PlayerAnchor))},
            {lu.zones["1"]: lu.team_id for lu in session.scalars(select(Lineup))},
        )

    before = state()
    client.put(f"/api/videos/{video_id}/side-switches", json={"frames": [400]})
    switched = {1: ours, 2: theirs, 3: ours}
    assert state() == (switched, switched)
    client.put(f"/api/videos/{video_id}/side-switches", json={"frames": []})
    assert state() == before


def test_rotations_and_sheets(api, match) -> None:
    client = api.client
    event_id, video_id, (ours, theirs), _, rallies = match
    client.patch(f"/api/rallies/{rallies[0]}", json={"serving_team_id": theirs})
    for rally_id in rallies:
        client.patch(f"/api/rallies/{rally_id}", json={"point_team_id": ours})
    zones = {str(z): 10 + z for z in range(1, 7)}
    client.post(
        f"/api/videos/{video_id}/lineups",
        json={"team_id": ours, "from_frame": 0, "zones": zones, "libero": None},
    )
    score = client.get(f"/api/events/{event_id}/score").json()
    table = next(t for t in score["rotations"] if t["team_id"] == ours)
    first = table["sets"][0]["rows"]
    assert [(r["won"], r["zones"]["1"]) for r in first[:3]] == [(1, 11), (1, 12), (0, 13)]
    # Nothing entered for set 2: its formation is unknown, so there is no total.
    assert table["sets"][1]["rows"][0]["zones"] is None
    assert table["sets"][1]["unknown_serve"] is True
    assert table["total"] is None

    book = load_workbook(io.BytesIO(client.get(f"/api/events/{event_id}/export.xlsx").content))
    sets = [[c.value for c in row] for row in book["Сети"].iter_rows(min_row=2)]
    assert [(row[0], row[1], row[2]) for row in sets] == [(1, "№7", "Ми"), (2, "№7", "Ми")]
    points = [[c.value for c in row] for row in book["Ефективність"].iter_rows(min_row=2)]
    assert ["Ми", 1, 0, 11, 1, 0, 0, 0, 1, 0] in points
