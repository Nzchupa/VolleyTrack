"""Tracking: ByteTrack pass over detection parts → tracks_raw.parquet.

Re-runnable without re-detection (different tracker params). For stride > 1 the
frame_rate passed to ByteTrack must be ``proxy_fps / stride`` (SPEC §5.5).
DE: Tracking: ByteTrack-Lauf über die Detektions-Parts → tracks_raw.parquet.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

_SCHEMA = pa.schema(
    [
        ("frame_idx", pa.int32()),
        ("t_s", pa.float64()),
        ("track_no", pa.int32()),
        ("x1", pa.float32()),
        ("y1", pa.float32()),
        ("x2", pa.float32()),
        ("y2", pa.float32()),
        ("conf", pa.float32()),
    ]
)


@dataclass
class TrackSummary:
    tracks: int
    frames: int
    boxes: int


def track_video(detections_dir: Path, tracks_path: Path, *, frame_rate: float) -> TrackSummary:
    """Run ByteTrack over detection parts and write ``tracks_raw.parquet``.

    Frames are fed to ByteTrack in the order they appear in the parts. A processed
    frame with zero detections is absent from the parquet and therefore not fed as an
    empty frame — a known minor accuracy limitation for heavily occluded clips.
    DE: ByteTrack über die Detektions-Parts laufen lassen und ``tracks_raw.parquet`` schreiben.
    """
    from supervision import ByteTrack
    from supervision import Detections as SVDetections

    tracker = ByteTrack(frame_rate=frame_rate)
    parts = sorted(detections_dir.glob("part-*.parquet"))
    if not parts:
        raise ValueError(f"no detection parts in {detections_dir}")

    rows: list[dict] = []
    track_ids_seen: set[int] = set()
    frames = 0

    for part in parts:
        table = pq.read_table(part)
        if table.num_rows == 0:
            continue
        fidx = table.column("frame_idx").to_numpy()
        t_s = table.column("t_s").to_numpy()
        x1 = table.column("x1").to_numpy()
        y1 = table.column("y1").to_numpy()
        x2 = table.column("x2").to_numpy()
        y2 = table.column("y2").to_numpy()
        conf = table.column("conf").to_numpy()

        n = len(fidx)
        i = 0
        while i < n:
            j = i + 1
            while j < n and fidx[j] == fidx[i]:
                j += 1
            xyxy = np.stack([x1[i:j], y1[i:j], x2[i:j], y2[i:j]], axis=1).astype(np.float32)
            tracked = tracker.update_with_detections(
                SVDetections(
                    xyxy=xyxy,
                    confidence=conf[i:j].astype(np.float32),
                    class_id=np.zeros(j - i, dtype=int),
                )
            )
            tracker_ids = tracked.tracker_id
            if tracker_ids is None:
                tracker_ids = np.full(j - i, -1, dtype=int)
            frame_ts = float(t_s[i])
            for k in range(j - i):
                track_no = int(tracker_ids[k])
                track_ids_seen.add(track_no)
                rows.append(
                    {
                        "frame_idx": int(fidx[i]),
                        "t_s": frame_ts,
                        "track_no": track_no,
                        "x1": float(x1[i + k]),
                        "y1": float(y1[i + k]),
                        "x2": float(x2[i + k]),
                        "y2": float(y2[i + k]),
                        "conf": float(conf[i + k]),
                    }
                )
            frames += 1
            i = j

    tracks_path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=_SCHEMA), tracks_path)

    return TrackSummary(tracks=len(track_ids_seen), frames=frames, boxes=len(rows))
