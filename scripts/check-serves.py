#!/usr/bin/env python3
"""Measure how well the program finds out who serves, on rallies with known answers.

Run from ``backend/``: ``uv run python ../scripts/check-serves.py CONTROL_FOLDER``. Needs no GPU
and no video: the folder holds what the networks saw (ball candidates and tracked skeletons)
and ``control.json`` with the right answers, so any change of the rules is measured in a minute.
It never lies in the repository, because it was made from other people's videos.
DE: Misst, wie gut das Programm den Aufschläger findet, an Ballwechseln mit bekannter Antwort.
Braucht weder GPU noch Video: im Ordner liegt, was die Netze sahen (Ballkandidaten und verfolgte
Skelette), und ``control.json`` mit den richtigen Antworten. Er liegt nie im Repository, da er
aus fremden Videos entstand.

``control.json``::

    {"halls": {"a": {"points_px": [[…]], "points_m": [[…]], "check_only": false}},
     "rallies": [{"hall": "a", "clip": "a_1", "fps": 30.0, "hit_s": 11.6, "side": 1,
                  "people": "a_1/people_11.6.parquet"}]}

``side``: 0 = the half with y < 9 m serves, 1 = the other one, null = no serve in the picture.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

from volleytrack.cv import ball as ball_cv
from volleytrack.cv.flight import camera_from_court
from volleytrack.cv.geometry import NET_Y_M, CourtMap, court_volume_polygon, fit_court
from volleytrack.cv.keypoints import foot_points_px
from volleytrack.cv.serve_speed import measure_serve
from volleytrack.cv.touches import SERVE, PeopleIndex
from volleytrack.services import plays

WIDTH, HEIGHT = 1920, 1080
TEAMS = {"near": 0, "far": 1}
# The hit may be found this far from where it was seen by eye.
# DE: So weit darf der gefundene Schlag vom gesehenen abweichen.
TIME_OFF_S = 0.4
SERVE_LINE_M = 1.5  # a server stands at most this far inside the court


@dataclass
class Found:
    """What the program says about one rally (DE: was das Programm zu einem Ballwechsel sagt)."""

    hall: str
    name: str
    side: int | None
    said: int | None
    in_time: bool
    server: bool  # somebody behind the right end line was named
    speed_mps: float | None
    line: str


def check(folder: Path, hall: dict, rally: dict, lead_s: float) -> Found:
    court = fit_court(hall["points_px"], hall["points_m"], width=WIDTH, height=HEIGHT).court
    fps = rally["fps"]
    candidates = folder / rally["clip"] / "ball_detections"
    ball = ball_cv.build_ball_track(
        ball_cv.read_candidates(candidates),
        fps=fps,
        width_px=float(WIDTH),
        roi=court_volume_polygon(court, WIDTH, HEIGHT),
        params=ball_cv.track_params(candidates),
    )
    table = pq.read_table(folder / rally["people"])
    frames, tracks = (table.column(c).to_numpy() for c in ("frame_idx", "track_no"))
    boxes = np.column_stack([table.column(c).to_numpy() for c in ("x1", "y1", "x2", "y2")])
    kp = np.array(table.column("kp").to_pylist(), dtype=np.float32)
    y_m = CourtMap.of(court).to_court(foot_points_px(boxes, kp))[:, 1]
    names = list(TEAMS)
    teams = {
        int(no): {"team_id": names[int(np.median(y_m[tracks == no]) >= NET_Y_M)]}
        for no in np.unique(tracks)
    }
    span = plays.RallySpan(
        id="rally",
        frame_start=max(round((rally["hit_s"] - lead_s) * fps), 0),
        frame_end=round((rally["hit_s"] + 4.0) * fps),
        sides=TEAMS,
    )
    people = PeopleIndex(frames, tracks, boxes, kp, court, fps=fps, height_px=HEIGHT)
    play = plays.find_plays(
        [span],
        ball,
        people,
        court,
        fps=fps,
        width_px=WIDTH,
        height_px=HEIGHT,
        tracks=teams,
    )["rally"]
    team = plays.serving_team(play)
    first = play["touches"][0] if play["touches"] else None
    stands = first["stand_m"] if first and first["kind"] == SERVE else None
    server = stands is not None and (
        stands[1] < SERVE_LINE_M if rally["side"] == 0 else stands[1] > 18.0 - SERVE_LINE_M
    )
    seen = [p for p in ball if not p.get("interpolated")]
    speed = measure_serve(
        play,
        np.array([p["frame_idx"] / fps for p in seen]),
        np.array([(p["x_px"], p["y_px"]) for p in seen], dtype=float).reshape(-1, 2),
        CourtMap.of(court),
        camera_from_court(court, WIDTH, HEIGHT),
        fps=fps,
        width_px=float(WIDTH),
    )
    touches = " ".join(
        f"{t['frame'] / fps:.2f}:{t['side']}:{t['kind']}{'' if t['stand_m'] else '?'}"
        for t in play["touches"][:4]
    )
    return Found(
        hall=rally["hall"],
        name=f"{rally['clip']} {rally['hit_s']:.1f}",
        side=rally["side"],
        said=None if team is None else TEAMS[team],
        in_time=first is not None and abs(first["frame"] / fps - rally["hit_s"]) <= TIME_OFF_S,
        server=server,
        speed_mps=speed[1].speed_mps if speed else None,
        line=f"{touches}  server {stands}",
    )


def _summary(rows: list[Found]) -> str:
    serves = [r for r in rows if r.side is not None]
    right = [r for r in serves if r.said == r.side]
    wrong = sum(r.said is not None and r.said != r.side for r in serves)
    timed = [r for r in right if r.in_time]
    named = sum(r.server for r in timed)
    speeds = sum(r.speed_mps is not None for r in timed)
    false = sum(r.said is not None for r in rows if r.side is None)
    return (
        f"serves {len(serves):3d} | team right {len(right):3d}, wrong {wrong:2d} | also on time "
        f"{len(timed):3d}, server named {named:3d}, speed {speeds:3d} | "
        f"no serve {len(rows) - len(serves)}, claimed {false}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--hall", action="append", help="only these halls")
    parser.add_argument(
        "--lead", type=float, default=1.0, help="seconds the rally begins before the hit"
    )
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    control = json.loads((args.folder / "control.json").read_text())
    rallies = [r for r in control["rallies"] if not args.hall or r["hall"] in args.hall]
    with ProcessPoolExecutor(args.jobs) as pool:
        waiting = [
            pool.submit(check, args.folder, control["halls"][r["hall"]], r, args.lead)
            for r in rallies
        ]
        rows = [w.result() for w in waiting]
    halls = defaultdict(list)
    for row in rows:
        halls[row.hall].append(row)
        verdict = "ok   " if row.said == row.side else "none " if row.said is None else "WRONG"
        speed = "" if row.speed_mps is None else f"  {row.speed_mps * 3.6:.0f} km/h"
        print(f"{verdict} {'-' if row.side is None else row.side} {row.name:15s} {row.line}{speed}")
    print()
    for name, mine in halls.items():
        only = "  (check only)" if control["halls"][name].get("check_only") else ""
        print(f"{name:8s} {_summary(mine)}{only}")
    for title, only in (("tuned on", False), ("unseen", True)):
        mine = [r for r in rows if bool(control["halls"][r.hall].get("check_only")) is only]
        if mine:
            print(f"{title:8s} {_summary(mine)}")


if __name__ == "__main__":
    main()
