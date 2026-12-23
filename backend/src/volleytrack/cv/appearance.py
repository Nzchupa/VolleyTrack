"""What each tracked person looks like: a re-identification vector and the jersey number.

ByteTrack follows boxes by overlap only. When two players cross, it often goes on with the
wrong one, and nothing later can see that. This pass looks at every tracked box about four
times a second and does two things with it (SPEC §5.5a, D52):

1. ``split_tracks`` cuts a track where the person in it changes.
2. ``Looks`` is kept next to the tracks, so stitching (``cv/identity.py``) can recognise a
   player after an occlusion by looks and number, not only by place.

The network (Ultralytics YOLO26n-reid, AGPL-3.0) is general. What tells the players of one
match apart is learned from the match itself: pictures of one track within 1.6 s are the
same person, so directions that vary there (pose, blur) count little (``fit_basis``).
DE: Wie jede verfolgte Person aussieht: ein Wiedererkennungs-Vektor und die Rückennummer.
ByteTrack folgt nur der Box-Überlappung und läuft nach einer Kreuzung oft mit der falschen
Person weiter. ``split_tracks`` schneidet Tracks, wo die Person wechselt; ``Looks`` hilft dem
Stitching, Spieler nach einer Verdeckung wiederzuerkennen. Was die Spieler eines Spiels
unterscheidet, wird aus dem Spiel selbst gelernt: Bilder eines Tracks binnen 1,6 s zeigen
dieselbe Person, was dort schwankt (Pose, Unschärfe), zählt wenig (``fit_basis``).
"""

from __future__ import annotations

import hashlib
import logging
import threading
import urllib.request
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Full, Queue
from typing import Protocol

import cv2
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M, Court, CourtMap
from volleytrack.cv.jersey import best_number, contradict
from volleytrack.cv.keypoints import (
    L_HIP,
    L_SHOULDER,
    NUM_KEYPOINTS,
    R_HIP,
    R_SHOULDER,
    foot_points_px,
)
from volleytrack.cv.rows import Rows, write_parquet
from volleytrack.cv.smoothing import jumps

logger = logging.getLogger("volleytrack.cv")

REID_URL = "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n-reid.onnx"
REID_SHA256 = "8529c383197ae4c468eda535d1b165f8b4162cf17bf5fbcff49c7cb6455bc0bb"
REID_INPUT = 224

# Time between two looks at one person. 2.5 per second were as good for the near team on the
# test clips and worse for the far one; more than 5 only cost time.
# DE: Zeit zwischen zwei Blicken auf eine Person.
SAMPLE_GAP_S = 0.25
# Only people this close to the court are looked at (metres around it), when calibrated.
# DE: Nur Personen so nah am Feld werden angesehen (Meter darum), wenn kalibriert.
COURT_MARGIN_M = 5.0
PLAYERS_MARGIN_M = 1.5

# Pictures of one track within this time show the same person (for learning the basis).
# DE: Bilder eines Tracks in dieser Zeit zeigen dieselbe Person (zum Lernen der Basis).
SAME_PERSON_S = 1.6
MIN_SAME = 4
# Fewer stretches than this say nothing about the match: no looks then.
# DE: Weniger Abschnitte sagen nichts über das Spiel: dann kein Aussehen.
MIN_STRETCHES = 20
LOOK_DIMS = 32
SHRINK = 0.1
MAX_BASIS_SAMPLES = 20_000

# A track is cut where the mean looks before and after a point differ: similarity below
# 1 − CUT_DISTANCE. Compared are windows of (samples, samples left out next to the point): the
# long one leaves out the crossing itself, where the box shows both people. Two different
# numbers read there lower that bar, the same number raises it.
# DE: Schnitt, wo sich das mittlere Aussehen vor und nach einer Stelle unterscheidet. Zwei
# verschiedene gelesene Nummern senken die Schwelle, dieselbe Nummer hebt sie.
CUT_WINDOWS = ((6, 0, 0.58), (12, 2, 0.75))
CUT_NUMBER_BONUS = 0.5
# A leap on the floor alone is mostly the same player with hidden feet (72 of 94 on the
# test clips), so it never cuts by itself; where the look changes too, it settles the case.
# DE: Ein Sprung am Boden ist meist derselbe Spieler mit verdeckten Füßen (72 von 94 in den
# Testclips) und schneidet nie allein; ändert sich auch das Aussehen, gibt er den Ausschlag.
CUT_JUMP_BONUS = 0.15
CUT_JUMP_NEAR_S = 0.5
# No piece shorter than this: postprocess drops tracks under 1 s.
# DE: Kein kürzeres Stück: das Postprocessing verwirft Tracks unter 1 s.
MIN_PIECE = 4
# A track lost for longer than this is not trusted to be the same person.
# DE: Nach einer längeren Lücke gilt ein Track nicht mehr sicher als dieselbe Person.
MAX_TRACK_GAP_S = 1.0

# A read number counts from this probability on; a sure one can cut a track.
# DE: Ab dieser Wahrscheinlichkeit zählt eine gelesene Nummer; eine sichere kann schneiden.
NUMBER_MIN = 0.6
NUMBER_SURE = 0.9
# Numbers are read on torsos at least this tall and this wide (share of the height): turned
# sideways, half a number is read as another one.
# DE: Nummern nur auf Rümpfen mit dieser Mindesthöhe und -breite: von der Seite wird aus
# einer halben Nummer eine andere.
TORSO_MIN_PX = 18.0
TORSO_MIN_WIDTH = 0.33
TORSO_KP_CONF = 0.4

_SCHEMA = pa.schema(
    [
        ("frame_idx", pa.int32()),
        ("track_no", pa.int32()),
        ("look", pa.list_(pa.float32(), LOOK_DIMS)),
        ("weight", pa.float32()),
        ("number", pa.int16()),  # 0 = none read (DE: 0 = keine gelesen)
        ("chance", pa.float32()),
    ]
)


class Encoder(Protocol):
    """Pictures of people → vectors that are close for the same person."""

    def encode(self, crops: list[np.ndarray]) -> np.ndarray: ...


class Reader(Protocol):
    """Torso pictures → (number, probability) or None."""

    def read(self, crops: list[np.ndarray]) -> list[tuple[int, float] | None]: ...


@dataclass
class Looks:
    """One entry per look at a tracked box, in frame order.

    ``look`` are unit vectors in the basis learned from this video; ``weight`` (0.05–1) is low
    for people covered by somebody in front of them.
    DE: Ein Eintrag je Blick auf eine verfolgte Box. ``look``: Einheitsvektoren in der aus dem
    Video gelernten Basis; ``weight`` ist klein bei Verdeckten.
    """

    frame_idx: np.ndarray  # (n,)
    track_no: np.ndarray  # (n,)
    look: np.ndarray  # (n, LOOK_DIMS)
    weight: np.ndarray  # (n,)
    number: np.ndarray  # (n,) 0 = none
    chance: np.ndarray  # (n,)

    def __len__(self) -> int:
        return len(self.frame_idx)

    def by_track(self) -> dict[int, np.ndarray]:
        """Track number → its entries in time order (DE: Einträge je Track, zeitlich)."""
        if not len(self):
            return {}
        order = np.lexsort((self.frame_idx, self.track_no))
        nos, first = np.unique(self.track_no[order], return_index=True)
        return dict(zip(nos.tolist(), np.split(order, first[1:]), strict=True))


class ReidEncoder:
    """YOLO26n-reid through OpenCV on the CPU: about 5 ms per person on four cores.

    OpenCV rather than ONNX Runtime: it is there already, and the GPU stays free.
    DE: YOLO26n-reid über OpenCV auf der CPU; OpenCV ist schon da, die GPU bleibt frei.
    """

    def __init__(self, weights: str, *, batch: int = 32) -> None:
        self._net = cv2.dnn.readNetFromONNX(weights)
        self._batch = batch

    def encode(self, crops: list[np.ndarray]) -> np.ndarray:
        size = (REID_INPUT, REID_INPUT)
        parts = []
        for k in range(0, len(crops), self._batch):
            blob = cv2.dnn.blobFromImages(crops[k : k + self._batch], 1 / 255.0, size, swapRB=True)
            self._net.setInput(blob)
            parts.append(self._net.forward().copy())
        out = np.concatenate(parts)
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


def fetch_weights(url: str, sha256: str, folder: Path) -> Path:
    """Weights from ``folder``, downloaded once; an incomplete or changed file is refused.

    DE: Gewichte aus ``folder``, einmal geladen; unvollständige oder veränderte Dateien werden
    abgelehnt.
    """
    path = folder / url.rsplit("/", 1)[1]
    if path.exists() and _sha256(path) == sha256:
        return path
    folder.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    logger.info("downloading %s", url)
    with urllib.request.urlopen(url, timeout=60) as response, part.open("wb") as out:  # noqa: S310
        while block := response.read(1 << 20):
            out.write(block)
    if _sha256(part) != sha256:
        part.unlink()
        raise ValueError(f"{path.name}: unexpected content, not used")
    part.replace(path)
    return path


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def load_networks(folder: Path) -> tuple[Encoder, Reader]:
    """Both networks; torch is imported here so this module loads without the ``gpu`` extra.

    DE: Beide Netze; torch wird erst hier importiert.
    """
    from volleytrack.cv.jersey import PARSEQ_SHA256, PARSEQ_URL, NumberReader

    encoder = ReidEncoder(str(fetch_weights(REID_URL, REID_SHA256, folder)))
    return encoder, NumberReader(str(fetch_weights(PARSEQ_URL, PARSEQ_SHA256, folder)))


def torso_crop(frame: np.ndarray, kp: np.ndarray) -> np.ndarray | None:
    """Back or chest of a player who faces the camera or away from it, else None.

    DE: Rücken oder Brust eines Spielers, der zur Kamera oder von ihr weg steht, sonst None.
    """
    points = np.asarray(kp, dtype=np.float32).reshape(NUM_KEYPOINTS, 3)
    corners = points[[L_SHOULDER, R_SHOULDER, L_HIP, R_HIP]]
    if not (corners[:, 2] >= TORSO_KP_CONF).all():
        return None
    height = float(corners[2:, 1].mean() - corners[:2, 1].mean())
    if height < TORSO_MIN_PX or abs(corners[0, 0] - corners[1, 0]) < TORSO_MIN_WIDTH * height:
        return None
    x1, x2 = float(corners[:, 0].min()), float(corners[:, 0].max())
    side = 0.12 * (x2 - x1)
    top = max(0, int(corners[:2, 1].min() - 0.05 * height))
    crop = frame[top : int(corners[2:, 1].max()), max(0, int(x1 - side)) : int(x2 + side)]
    return crop if min(crop.shape[:2]) >= 10 else None


def covered_share(boxes: np.ndarray) -> np.ndarray:
    """Share of each box (n, 4) hidden by one box in front (its bottom edge is lower).

    DE: Anteil jeder Box, den eine Box davor (Unterkante tiefer) verdeckt.
    """
    w = np.minimum(boxes[:, None, 2], boxes[None, :, 2]) - np.maximum(
        boxes[:, None, 0], boxes[None, :, 0]
    )
    h = np.minimum(boxes[:, None, 3], boxes[None, :, 3]) - np.maximum(
        boxes[:, None, 1], boxes[None, :, 1]
    )
    area = np.maximum((boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1]), 1.0)
    in_front = boxes[None, :, 3] > boxes[:, None, 3]
    hidden = np.clip(w, 0, None) * np.clip(h, 0, None) * in_front / area[:, None]
    return hidden.max(axis=1)


@dataclass
class _Batch:
    rows: list[int]
    people: list[np.ndarray]
    torsos: list[np.ndarray | None]
    frame_idx: int


def _crops(
    video_path: Path, plan: dict[int, np.ndarray], boxes: np.ndarray, kp: np.ndarray
) -> Iterator[_Batch]:
    """Read the video once, front to back, and cut out the planned people.

    DE: Das Video einmal von vorn nach hinten lesen und die geplanten Personen ausschneiden.
    """
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise ValueError(f"could not open video {video_path}")
    batch = _Batch([], [], [], 0)
    try:
        frame_idx, last = 0, max(plan)
        while frame_idx <= last and capture.grab():
            rows = plan.get(frame_idx)
            ok, frame = capture.retrieve() if rows is not None else (False, None)
            if ok:
                for row in rows.tolist():
                    x1, y1, x2, y2 = (max(0, int(v)) for v in boxes[row])
                    person = frame[y1:y2, x1:x2]
                    if min(person.shape[:2]) < 8:
                        continue
                    torso = torso_crop(frame, kp[row])
                    batch.rows.append(row)
                    # Resized here, so whole frames are not kept in memory.
                    # DE: Hier verkleinert, damit keine ganzen Bilder im Speicher bleiben.
                    batch.people.append(cv2.resize(person, (REID_INPUT, REID_INPUT)))
                    batch.torsos.append(None if torso is None else torso.copy())
                batch.frame_idx = frame_idx
                if len(batch.rows) >= 64:
                    yield batch
                    batch = _Batch([], [], [], frame_idx)
            frame_idx += 1
        if batch.rows:
            yield batch
    finally:
        capture.release()


def _ahead(batches: Iterator[_Batch], size: int = 4) -> Iterator[_Batch]:
    """Read the video in a second thread while the networks work.

    DE: Das Video in einem zweiten Thread lesen, während die Netze rechnen.
    """
    queue: Queue = Queue(maxsize=size)
    stop = threading.Event()

    def put(item) -> None:
        while not stop.is_set():
            try:
                queue.put(item, timeout=0.2)
                return
            except Full:
                continue

    def work() -> None:
        try:
            for batch in batches:
                put(batch)
                if stop.is_set():
                    return
            put(None)
        except Exception as exc:  # noqa: BLE001 - raised again in the caller's thread
            put(exc)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    try:
        while True:
            try:
                item = queue.get(timeout=0.5)
            except Empty:
                continue
            if item is None:
                return
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        stop.set()
        thread.join()


def _plan(
    frame_idx: np.ndarray, boxes: np.ndarray, kp: np.ndarray, fps: float, court: Court | None
) -> dict[int, np.ndarray]:
    """Frame → rows to look at: every ``SAMPLE_GAP_S``, people near the court only.

    DE: Frame → anzusehende Zeilen: alle ``SAMPLE_GAP_S``, nur Personen nahe am Feld.
    """
    frames = np.unique(frame_idx)
    chosen, due = [], -np.inf
    for frame in frames.tolist():
        if frame >= due:
            chosen.append(frame)
            due = frame + SAMPLE_GAP_S * fps - 0.5
    wanted = np.isin(frame_idx, chosen)
    rows = np.flatnonzero(wanted)
    if court is not None:
        rows = rows[_near_court(boxes[rows], kp[rows], court, COURT_MARGIN_M)]
    rows = rows[np.argsort(frame_idx[rows], kind="stable")]
    nos, first = np.unique(frame_idx[rows], return_index=True)
    return dict(zip(nos.tolist(), np.split(rows, first[1:]), strict=True)) if len(rows) else {}


def _near_court(boxes: np.ndarray, kp: np.ndarray, court: Court, margin_m: float) -> np.ndarray:
    feet = CourtMap.of(court).to_court(foot_points_px(boxes, kp))
    size = np.array([COURT_WIDTH_M, COURT_LENGTH_M])
    return ((feet >= -margin_m) & (feet <= size + margin_m)).all(axis=1)


def look_at_tracks(
    video_path: Path,
    tracks_path: Path,
    *,
    fps: float,
    encoder: Encoder,
    reader: Reader,
    court: Court | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> Looks | None:
    """Look at the tracked people of a video; None when there is too little to learn from.

    ``progress_callback(frame, last_frame)`` may raise to stop.
    DE: Die verfolgten Personen eines Videos ansehen; None, wenn zu wenig zum Lernen da ist.
    """
    tracks = Rows.read(tracks_path, columns=["frame_idx", "track_no", "x1", "y1", "x2", "y2", "kp"])
    if not len(tracks):
        return None
    frame_idx = tracks.column("frame_idx")
    boxes = np.column_stack([tracks.column(name) for name in ("x1", "y1", "x2", "y2")])
    kp = tracks.column("kp")
    plan = _plan(frame_idx, boxes, kp, fps, court)
    if not plan:
        return None
    # Everybody in the picture can stand in front of a player, also people off the court.
    # DE: Jeder im Bild kann vor einem Spieler stehen, auch Personen neben dem Feld.
    covered = np.zeros(len(frame_idx), dtype=np.float32)
    order = np.argsort(frame_idx, kind="stable")
    frames, first = np.unique(frame_idx[order], return_index=True)
    for frame, rows in zip(frames.tolist(), np.split(order, first[1:]), strict=True):
        if frame in plan:
            covered[rows] = covered_share(boxes[rows])

    seen: list[int] = []
    vectors: list[np.ndarray] = []
    numbers: list[tuple[int, float]] = []
    last = max(plan)
    for batch in _ahead(_crops(video_path, plan, boxes, kp)):
        seen += batch.rows
        vectors.append(encoder.encode(batch.people).astype(np.float16))
        readable = [i for i, torso in enumerate(batch.torsos) if torso is not None]
        found: list[tuple[int, float]] = [(0, 0.0)] * len(batch.rows)
        if readable:
            read = reader.read([batch.torsos[i] for i in readable])  # type: ignore[misc]
            for i, number in zip(readable, read, strict=True):
                found[i] = number or (0, 0.0)
        numbers += found
        if progress_callback is not None:
            progress_callback(batch.frame_idx, last)
    if not seen:
        return None
    rows = np.array(seen)
    weight = np.clip(1.0 - 1.5 * covered[rows], 0.05, 1.0).astype(np.float32)
    track_no = tracks.column("track_no")[rows]
    raw = np.concatenate(vectors)
    # Learned from the players only: bench and spectators differ in other ways.
    # DE: Nur an den Spielern gelernt: Bank und Zuschauer unterscheiden sich anders.
    players = (
        _near_court(boxes[rows], kp[rows], court, PLAYERS_MARGIN_M)
        if court is not None
        else np.ones(len(rows), dtype=bool)
    )
    basis = fit_basis(
        raw[players], track_no[players], frame_idx[rows][players] / fps, weight[players]
    )
    if basis is None:
        return None
    return Looks(
        frame_idx=frame_idx[rows],
        track_no=track_no,
        look=basis.apply(raw),
        weight=weight,
        number=np.array([number for number, _ in numbers], dtype=np.int16),
        chance=np.array([chance for _, chance in numbers], dtype=np.float32),
    )


@dataclass
class Basis:
    mean: np.ndarray
    matrix: np.ndarray

    def apply(self, raw: np.ndarray) -> np.ndarray:
        out = np.empty((len(raw), self.matrix.shape[1]), dtype=np.float32)
        for k in range(0, len(raw), 8192):
            out[k : k + 8192] = (raw[k : k + 8192].astype(np.float32) - self.mean) @ self.matrix
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


def fit_basis(
    raw: np.ndarray, track_no: np.ndarray, t_s: np.ndarray, weight: np.ndarray
) -> Basis | None:
    """Learn from the video itself which directions tell its people apart.

    Principal directions of all people, divided by how much they vary within one person
    (within-class covariance normalisation). On the owner's match this raised the share of
    correctly ranked pairs from 96 to 99 %, on a match in equal kits from 69 to 81 %.
    DE: Aus dem Video selbst lernen, welche Richtungen seine Personen unterscheiden:
    Hauptrichtungen aller, geteilt durch ihre Schwankung innerhalb einer Person.
    """
    clear = np.flatnonzero(weight >= 0.7)
    stretch = np.stack([track_no[clear], (t_s[clear] // SAME_PERSON_S).astype(np.int64)], axis=1)
    _, group, size = np.unique(stretch, axis=0, return_inverse=True, return_counts=True)
    group = group.reshape(-1)
    use = size[group] >= MIN_SAME
    clear, group = clear[use], group[use]
    if len(np.unique(group)) < MIN_STRETCHES:
        return None
    if len(clear) > MAX_BASIS_SAMPLES:
        # Whole stretches spread over the video (DE: ganze Abschnitte, über das Video verteilt).
        every = int(np.ceil(len(clear) / MAX_BASIS_SAMPLES))
        some = group % every == 0
        clear, group = clear[some], group[some]
    x = raw[clear].astype(np.float64)
    mean = x.mean(axis=0)
    x -= mean
    dims = min(LOOK_DIMS, x.shape[1], len(x) - 1)
    directions = np.linalg.eigh(x.T @ x)[1][:, ::-1][:, :dims]
    projected = x @ directions
    _, index, size = np.unique(group, return_inverse=True, return_counts=True)
    means = np.zeros((len(size), dims))
    np.add.at(means, index, projected)
    within = projected - (means / size[:, None])[index]
    spread = within.T @ within / len(within)
    spread += (SHRINK * np.trace(spread) / dims + 1e-12) * np.eye(dims)
    matrix = directions @ np.linalg.cholesky(np.linalg.inv(spread))
    if dims < LOOK_DIMS:
        matrix = np.pad(matrix, ((0, 0), (0, LOOK_DIMS - dims)))
    return Basis(mean.astype(np.float32), matrix.astype(np.float32))


def _unit(vectors: np.ndarray, weight: np.ndarray) -> np.ndarray:
    total = (vectors * weight[:, None]).sum(axis=0)
    return total / max(float(np.linalg.norm(total)), 1e-9)


def _best_cut(looks: Looks, entries: np.ndarray, leaps: np.ndarray) -> int | None:
    """Where the person changes inside ``entries`` (index of the first new one), or None.

    ``leaps``: looks taken next to a leap on the floor.
    DE: Wo in ``entries`` die Person wechselt (Index des ersten neuen Eintrags), oder None.
    ``leaps``: Blicke neben einem Sprung am Boden.
    """
    best, where = 0.0, None
    look, weight = looks.look[entries], looks.weight[entries]
    sure = np.where(looks.chance[entries] > NUMBER_SURE, looks.number[entries], 0)
    for c in range(MIN_PIECE, len(entries) - MIN_PIECE + 1):
        before, after = slice(max(0, c - CUT_WINDOWS[0][0]), c), slice(c, c + CUT_WINDOWS[0][0])
        numbers = {*sure[before].tolist()} - {0}, {*sure[after].tolist()} - {0}
        bonus = 0.0
        if numbers[0] & numbers[1]:
            bonus = -CUT_NUMBER_BONUS
        elif numbers[0] and numbers[1]:
            against = all(contradict(one, other) for one in numbers[0] for other in numbers[1])
            bonus = CUT_NUMBER_BONUS if against else 0.0
        if leaps[entries[c - 1]] or leaps[entries[c]]:
            bonus += CUT_JUMP_BONUS
        for window, skip, limit in CUT_WINDOWS:
            before = slice(max(0, c - skip - window), max(0, c - skip))
            after = slice(c + skip, c + skip + window)
            seen = min(float(weight[before].sum()), float(weight[after].sum()))
            if seen < 1.2:
                continue
            change = 1.0 - float(
                _unit(look[before], weight[before]) @ _unit(look[after], weight[after])
            )
            change *= min(1.0, seen / 3.0 + 0.4)  # little seen, little known
            change += bonus
            if change - limit > best:
                best, where = change - limit, c
    return where


def near_leaps(tracks: Rows, looks: Looks, court: Court, *, fps: float) -> np.ndarray:
    """Which looks were taken next to a place where their track leaps on the floor.

    DE: Welche Blicke neben einer Stelle liegen, an der ihr Track am Boden springt.
    """
    near = np.zeros(len(looks), dtype=bool)
    entries_of = looks.by_track()
    court = CourtMap.of(court)
    for no, track in tracks.groups("track_no").items():
        entries = entries_of.get(no)
        if entries is None or len(track) < 2:
            continue
        track = track.sorted_by("frame_idx")
        frames = track.column("frame_idx").astype(np.int64)
        boxes = np.column_stack([track.column(name) for name in ("x1", "y1", "x2", "y2")])
        kp = track.column("kp") if "kp" in track else None
        feet = court.to_court(foot_points_px(boxes.astype(np.float64), kp))
        # Tracks have a row every few frames (DE: Tracks haben nur alle paar Frames eine Zeile).
        stride = max(1.0, float(np.median(np.diff(frames))))
        for leap in jumps(feet, fps=fps / stride).tolist():
            near[entries] |= np.abs(looks.frame_idx[entries] - frames[leap]) < CUT_JUMP_NEAR_S * fps
    return near


def split_tracks(
    frame_idx: np.ndarray,
    track_no: np.ndarray,
    looks: Looks,
    *,
    fps: float,
    leaps: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """New track numbers for the rows of the tracks and of ``looks``.

    A track is cut where the person changes and at gaps over ``MAX_TRACK_GAP_S``. The first
    piece keeps its number, the others get new ones. Pieces of one player find each other
    again in stitching. ``leaps`` comes from ``near_leaps``.
    DE: Neue Tracknummern für die Zeilen der Tracks und von ``looks``. Geschnitten wird, wo
    die Person wechselt, und an langen Lücken. Das erste Stück behält seine Nummer; Stücke
    eines Spielers finden beim Stitching wieder zusammen.
    """
    new_rows, new_looks = track_no.copy(), looks.track_no.copy()
    next_no = int(track_no.max()) + 1 if len(track_no) else 1
    leaps = np.zeros(len(looks), dtype=bool) if leaps is None else leaps
    entries_of = looks.by_track()
    order = np.lexsort((frame_idx, track_no))
    nos, first = np.unique(track_no[order], return_index=True)
    for no, rows in zip(nos.tolist(), np.split(order, first[1:]), strict=True):
        frames = frame_idx[rows]
        gaps = np.flatnonzero(np.diff(frames) > MAX_TRACK_GAP_S * fps)
        cuts = {int(frames[g + 1]) for g in gaps.tolist()}
        entries = entries_of.get(no, np.empty(0, dtype=np.int64))
        limits = np.searchsorted(looks.frame_idx[entries], sorted(cuts))
        open_pieces = [piece for piece in np.split(entries, limits) if len(piece)]
        while open_pieces:
            piece = open_pieces.pop()
            c = _best_cut(looks, piece, leaps)
            if c is None:
                continue
            a, b = looks.frame_idx[piece[c - 1]], looks.frame_idx[piece[c]]
            cuts.add(int(a + b) // 2 + 1)
            open_pieces += [piece[:c], piece[c:]]
        if not cuts:
            continue
        starts = np.array(sorted(cuts))
        numbers = np.concatenate([[no], np.arange(next_no, next_no + len(starts))])
        next_no += len(starts)
        new_rows[rows] = numbers[np.searchsorted(starts, frames, side="right")]
        new_looks[entries] = numbers[
            np.searchsorted(starts, looks.frame_idx[entries], side="right")
        ]
    return new_rows, new_looks


def split_tracks_file(
    tracks_path: Path, looks: Looks, *, fps: float, court: Court | None = None
) -> int:
    """Apply ``split_tracks`` to a new tracks file and to ``looks``; returns the cuts made.

    Only for a file that the running tracking pass has just written.
    DE: ``split_tracks`` auf eine neue Track-Datei und ``looks`` anwenden. Nur für eine Datei,
    die der laufende Tracking-Lauf gerade geschrieben hat.
    """
    table = pq.read_table(tracks_path)
    track_no = table.column("track_no").to_numpy()
    new_rows, looks.track_no = split_tracks(
        table.column("frame_idx").to_numpy(),
        track_no,
        looks,
        fps=fps,
        leaps=None if court is None else near_leaps(Rows.read(tracks_path), looks, court, fps=fps),
    )
    where = table.schema.get_field_index("track_no")
    column = pa.array(new_rows, table.schema.field(where).type)
    write_parquet(table.set_column(where, table.schema.field(where), column), tracks_path)
    return len(np.unique(new_rows)) - len(np.unique(track_no))


def write_looks(looks: Looks, path: Path) -> None:
    flat = pa.array(looks.look.reshape(-1), pa.float32())
    columns = [
        pa.array(looks.frame_idx, pa.int32()),
        pa.array(looks.track_no, pa.int32()),
        pa.FixedSizeListArray.from_arrays(flat, LOOK_DIMS),
        pa.array(looks.weight, pa.float32()),
        pa.array(looks.number, pa.int16()),
        pa.array(looks.chance, pa.float32()),
    ]
    write_parquet(pa.Table.from_arrays(columns, schema=_SCHEMA), path)


def read_looks(path: Path) -> Looks | None:
    """Looks of the last tracking run; None for videos processed before they existed.

    DE: Aussehen des letzten Tracking-Laufs; None bei älteren Videos.
    """
    if not path.exists():
        return None
    table = pq.read_table(path)
    flat = table.column("look").combine_chunks().flatten().to_numpy()
    return Looks(
        frame_idx=table.column("frame_idx").to_numpy(),
        track_no=table.column("track_no").to_numpy(),
        look=flat.reshape(-1, LOOK_DIMS),
        weight=table.column("weight").to_numpy(),
        number=table.column("number").to_numpy(),
        chance=table.column("chance").to_numpy(),
    )


@dataclass
class TrackLook:
    """Summary of one track: mean look, how much was seen, and the numbers read.

    DE: Zusammenfassung eines Tracks: mittleres Aussehen, gesehene Menge, gelesene Nummern.
    """

    look: np.ndarray
    seen: float
    numbers: dict[int, float]  # number → summed probability

    def best_number(self) -> tuple[int, float, float]:
        """(number, evidence, share of all evidence); number 0 when none was read."""
        return best_number(self.numbers)


def summarise(looks: Looks) -> dict[int, TrackLook]:
    out: dict[int, TrackLook] = {}
    for no, entries in looks.by_track().items():
        numbers: dict[int, float] = defaultdict(float)
        for number, chance in zip(
            looks.number[entries].tolist(), looks.chance[entries].tolist(), strict=True
        ):
            if number and chance > NUMBER_MIN:
                numbers[number] += chance
        weight = looks.weight[entries]
        out[no] = TrackLook(_unit(looks.look[entries], weight), float(weight.sum()), dict(numbers))
    return out
