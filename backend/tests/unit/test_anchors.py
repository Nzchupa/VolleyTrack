"""Player anchors: boost, matching to tracks, lineup zones (synthetic data).

DE: Spieler-Anker: Anhebung, Zuordnung zu Tracks, Aufstellungszonen (synthetisch).
"""

from __future__ import annotations

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from volleytrack.cv.anchors import (
    ANCHOR_CONF,
    Anchor,
    boost_confidences,
    lineup_zones,
    match_anchors_to_tracks,
)
from volleytrack.cv.detect import _SCHEMA as _DET_SCHEMA
from volleytrack.cv.lineup import zone_centres
from volleytrack.cv.track import track_video


def test_boost_raises_only_the_box_under_each_click() -> None:
    xyxy = np.array([[0, 0, 10, 40], [100, 0, 110, 40], [200, 0, 210, 40]], dtype=np.float32)
    conf = np.array([0.12, 0.12, 0.12], dtype=np.float32)
    out = boost_confidences(xyxy, conf, [(105.0, 39.0)])
    assert out[1] == ANCHOR_CONF
    assert out[0] == out[2] == np.float32(0.12)
    assert conf[1] == np.float32(0.12)  # input unchanged


def _box(f: int, x: float, conf: float) -> dict:
    return {
        "frame_idx": f,
        "t_s": f / 30.0,
        "x1": x,
        "y1": 100.0,
        "x2": x + 30.0,
        "y2": 180.0,
        "conf": conf,
    }


def test_click_starts_a_track_for_a_weak_player(tmp_path) -> None:
    # A far player only ever seen at conf 0.15 (below the start bar) gets no track,
    # unless the owner clicked him: then the track starts and holds on weak boxes.
    # DE: Ein ferner Spieler mit conf 0.15 bekommt keinen Track, außer er wurde
    # angeklickt: dann startet der Track und hält sich mit schwachen Boxen.
    rows = [_box(f, 400.0, 0.15) for f in range(90)]
    detections = tmp_path / "detections"
    detections.mkdir()
    pq.write_table(
        pa.Table.from_pylist(rows, schema=_DET_SCHEMA), detections / "part-00000.parquet"
    )

    without = track_video(detections, tmp_path / "a.parquet", frame_rate=30.0)
    assert without.tracks == 0

    with_click = track_video(
        detections,
        tmp_path / "b.parquet",
        frame_rate=30.0,
        anchors=[Anchor(key="k", frame_idx=0, x_px=415.0, y_px=178.0)],
    )
    assert with_click.tracks == 1
    out = pq.read_table(tmp_path / "b.parquet").to_pylist()
    assert max(r["frame_idx"] for r in out) == 89  # held well past the 1 s boost
    assert all(abs(r["conf"] - 0.15) < 1e-6 for r in out)  # stored conf is the detector's


def test_match_anchors_one_to_one() -> None:
    rows = []
    for no, x in ((1, 100.0), (2, 140.0), (3, 400.0)):
        rows += [
            {
                "frame_idx": f,
                "track_no": no,
                "x1": x,
                "y1": 100.0,
                "x2": x + 30.0,
                "y2": 180.0,
                "kp": None,
            }
            for f in range(10, 20)
        ]
    anchors = [
        Anchor("a", 12, 117.0, 178.0),  # feet of track 1
        Anchor("b", 12, 152.0, 175.0),  # feet of track 2 (inside box 1's margin too)
        Anchor("c", 12, 900.0, 178.0),  # nobody there
    ]
    assert match_anchors_to_tracks(rows, anchors, window_frames=5) == {"a": 1, "b": 2}


def test_lineup_zones_from_clicked_positions() -> None:
    centres = zone_centres(False)  # far half, mirrored
    positions = {f"k{z}": (x + 0.4, y - 0.3) for z, (x, y) in centres.items()}
    numbers = {f"k{z}": 20 + z for z in centres}
    assert lineup_zones(positions, numbers) == {str(z): 20 + z for z in centres}
