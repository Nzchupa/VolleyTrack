"""Tests for cv/rows.py: columns that read like a list of dicts.

DE: Tests für cv/rows.py: Spalten, die sich wie eine Liste von Dicts lesen.
"""

from __future__ import annotations

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from volleytrack.cv.keypoints import KP_LEN
from volleytrack.cv.rows import Rows


def test_parquet_rows_read_like_dicts(tmp_path) -> None:
    kp = [float(i) for i in range(KP_LEN)]
    data = [
        {"frame_idx": 0, "track_id": "b", "kp": kp},
        {"frame_idx": 1, "track_id": "a", "kp": None},
        {"frame_idx": 2, "track_id": "b", "kp": None},
    ]
    schema = pa.schema(
        [
            ("frame_idx", pa.int32()),
            ("track_id", pa.string()),
            ("kp", pa.list_(pa.float32(), KP_LEN)),
        ]
    )
    path = tmp_path / "rows.parquet"
    pq.write_table(pa.Table.from_pylist(data, schema=schema), path)

    rows = Rows.read(path)
    assert [(r["frame_idx"], r["track_id"]) for r in rows] == [(0, "b"), (1, "a"), (2, "b")]
    assert rows[0]["kp"].tolist() == kp
    assert rows[1]["kp"] is None
    assert [r["frame_idx"] for r in rows[1:]] == [1, 2]
    assert rows[-1]["frame_idx"] == 2

    groups = rows.groups("track_id")
    assert list(groups) == ["b", "a"]  # in order of appearance
    assert groups["b"].column("frame_idx").tolist() == [0, 2]


def test_with_columns_leaves_the_original_alone() -> None:
    rows = Rows.of([{"track_no": n, "frame_idx": n} for n in range(5)])
    part = rows.take(np.array([1, 3]))
    renamed = part.with_columns(track_no=np.array([10, 30]))
    assert [r["track_no"] for r in renamed] == [10, 30]
    assert [r["track_no"] for r in part] == [1, 3]
    assert [r["track_no"] for r in renamed.take(np.array([False, True]))] == [30]
