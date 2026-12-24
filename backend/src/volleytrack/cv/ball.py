"""Ball detection, trajectory building and rally hints (SPEC §5.4b, §5.8).

The ball pass reuses the resumable detection loop of ``detect.py`` with a ball detector
and keeps up to a few candidates per frame (raw, immutable). ``build_ball_track`` then
picks one ball per frame: it drops static false positives (lamps, spare balls), links
candidates into short tracklets with a constant-velocity gate, keeps the best tracklets,
fills short gaps and smooths the result. All coordinates are proxy pixels: the ball is
in the air most of the time, so the floor homography is only valid where it lands.
DE: Ballerkennung, Flugbahn und Hinweise für Ballwechsel. Alle Koordinaten in
Proxy-Pixeln; die Boden-Homografie gilt nur dort, wo der Ball aufkommt.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from scipy.optimize import linear_sum_assignment
from scipy.signal import savgol_filter

from volleytrack.cv.detect import Detections, Detector, pass_model
from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M, NET_Y_M, Court, CourtMap
from volleytrack.cv.rows import Rows, write_parquet

# The nine-frame volleyball network (cv/ball_net.py, D53), bundled with the package. Raise the
# number with new weights: an interrupted pass must not continue with other ones.
# DE: Das Neun-Frame-Volleyballnetz (D53), liegt dem Paket bei. Nummer mit neuen Gewichten
# erhöhen: ein unterbrochener Lauf darf nicht mit anderen weitergehen.
BALL_NET = "ballnet-2"
# File name ending of own weights of that network; anything else is a YOLO model.
# DE: Dateiendung eigener Gewichte dieses Netzes; alles andere ist ein YOLO-Modell.
BALL_NET_SUFFIX = ".npz"
# Two clips of nine frames (DE: zwei Clips zu neun Frames).
BALL_NET_BATCH = 18
BALL_NET_SURE_CONF = 0.6  # see BallTrackParams.min_sure_conf

# COCO class id of "sports ball" in the stock YOLO weights.
# DE: COCO-Klassen-ID von "sports ball" in den Standard-YOLO-Gewichten.
COCO_SPORTS_BALL = 32


@dataclass(frozen=True)
class BallPreset:
    model: str
    imgsz: int


# One small network for all local presets: it finds more than YOLO11m did and costs less than
# YOLO11n. Stride is always 1 because the network needs frames that follow each other.
# DE: Ein kleines Netz für alle lokalen Presets: findet mehr als YOLO11m und kostet weniger
# als YOLO11n. Stride immer 1, weil das Netz aufeinanderfolgende Frames braucht.
BALL_PRESETS: dict[str, BallPreset] = {
    "fast": BallPreset(model=BALL_NET, imgsz=1024),
    "balanced": BallPreset(model=BALL_NET, imgsz=1024),
    "accurate": BallPreset(model=BALL_NET, imgsz=1024),
    "eco": BallPreset(model=BALL_NET, imgsz=1024),
    # Cloud only (D39): the largest detector; the proxy is at most 1920 px wide.
    # DE: Nur Cloud (D39): der größte Detektor; der Proxy ist höchstens 1920 px breit.
    "cloud": BallPreset(model="yolo11x.pt", imgsz=1920),
}

BALL_TRACK_SCHEMA = pa.schema(
    [
        ("frame_idx", pa.int32()),
        ("t_s", pa.float64()),
        ("x_px", pa.float32()),
        ("y_px", pa.float32()),
        ("conf", pa.float32()),
        ("interpolated", pa.bool_()),
    ]
)


class UltralyticsBallDetector:
    """YOLO ball detector: stock COCO weights ("sports ball") or own fine-tuned weights.

    Keeps the ``max_candidates`` most confident boxes per frame; choosing the real ball
    is left to the trajectory step, which sees the motion over time.
    DE: YOLO-Balldetektor (COCO "sports ball" oder eigene Gewichte). Behält die besten
    Kandidaten pro Frame; die Auswahl trifft der Flugbahn-Schritt.
    """

    def __init__(
        self,
        model_name: str = "yolo11s.pt",
        imgsz: int | list[int] = 1920,
        class_id: int | None = COCO_SPORTS_BALL,
        conf: float = 0.05,
        # Spare balls in a cart or on the bench can fill the slots; keep room for the
        # ball in play (the trajectory step and the court volume pick it).
        # DE: Ersatzbälle können die Plätze füllen; Platz für den Spielball lassen.
        max_candidates: int = 10,
        device: str = "cuda:0",
        half: bool = True,
    ) -> None:
        try:
            from ultralytics import YOLO
        except ImportError as exc:  # pragma: no cover - needs the gpu extra
            raise RuntimeError(
                "ultralytics is required for ball detection; run `uv sync --extra gpu`"
            ) from exc
        self._model = YOLO(model_name, task="detect")
        self._imgsz = imgsz
        self._class_id = class_id
        self._conf = conf
        self._max_candidates = max_candidates
        self._device = device
        self._half = half

    def detect(self, frames: list[np.ndarray]) -> list[Detections]:  # pragma: no cover - GPU
        results = self._model.predict(
            frames,
            imgsz=self._imgsz,
            conf=self._conf,
            device=self._device,
            quantize=16 if self._half else None,
            classes=None if self._class_id is None else [self._class_id],
            max_det=self._max_candidates,
            verbose=False,
        )
        out: list[Detections] = []
        for result in results:
            boxes = result.boxes
            if boxes is None or len(boxes) == 0:
                out.append(Detections(boxes=np.empty((0, 5), dtype=np.float32)))
                continue
            xyxy = boxes.xyxy.detach().cpu().numpy().astype(np.float32)
            confs = boxes.conf.detach().cpu().numpy().astype(np.float32)[:, None]
            out.append(Detections(boxes=np.concatenate([xyxy, confs], axis=1)))
        return out


def is_ball_net(model: str) -> bool:
    """Whether ``model`` is the nine-frame network (bundled or own weights), not a YOLO."""
    return model.startswith("ballnet-") or model.endswith(BALL_NET_SUFFIX)


def ball_batch_size(model: str, default: int = 8) -> int:
    return BALL_NET_BATCH if is_ball_net(model) else default


def make_ball_detector(model: str, imgsz: int | list[int], class_id: int | None) -> Detector:
    """Detector for a model name or file (DE: Detektor zu Modellname oder Datei)."""
    if not is_ball_net(model):
        return UltralyticsBallDetector(model_name=model, imgsz=imgsz, class_id=class_id)
    try:
        from volleytrack.cv.ball_net import SequenceBallDetector
    except ImportError as exc:  # pragma: no cover - needs the gpu extra
        raise RuntimeError(
            "torch is required for ball detection; run `uv sync --extra gpu`"
        ) from exc
    return SequenceBallDetector(None if model == BALL_NET else Path(model))


class FakeBallDetector:
    """Test detector: one ball box per frame from a callable ``frame number → (x, y)``.

    DE: Test-Detektor: eine Ballbox pro Frame aus einer Funktion Frame → (x, y).
    """

    def __init__(self, path, size_px: float = 8.0) -> None:
        self._path = path
        self._size = size_px
        self._frame = 0

    def detect(self, frames: list[np.ndarray]) -> list[Detections]:
        out = []
        for _ in frames:
            point = self._path(self._frame)
            self._frame += 1
            if point is None:
                out.append(Detections(boxes=np.empty((0, 5), dtype=np.float32)))
                continue
            x, y = point
            half = self._size / 2
            box = np.array([[x - half, y - half, x + half, y + half, 0.8]], dtype=np.float32)
            out.append(Detections(boxes=box))
        return out


@dataclass(frozen=True)
class BallTrackParams:
    """Tuning of ``build_ball_track``; pixel values are fractions of the frame width.

    DE: Parameter von ``build_ball_track``; Pixelwerte als Anteil der Bildbreite.
    """

    # Larger boxes are heads, bags, posters. 6 % (not 4 %): a ball tossed for a serve right
    # in front of the camera is ~80 px wide on 1080p.
    # DE: Größere Boxen sind Köpfe, Taschen, Plakate. 6 %: ein Aufwurf direkt vor der
    # Kamera ist auf 1080p etwa 80 px breit.
    max_size_frac: float = 0.06
    # Motion blur stretches the ball: a 25 m/s spike at 1/60 s shutter is ~3 diameters.
    # DE: Bewegungsunschärfe streckt den Ball: Angriff mit 25 m/s bei 1/60 s ≈ 3 Durchmesser.
    max_aspect: float = 3.5
    static_cell_frac: float = 0.005
    static_min_s: float = 4.0  # same spot this long in total → not the ball in play
    gate_new_frac: float = 0.05  # max step per frame without a velocity estimate
    gate_pred_frac: float = 0.025  # max error against the constant-velocity prediction
    max_link_gap_s: float = 0.15  # frames a tracklet may miss and still continue
    min_detections: int = 4  # shorter tracklets are noise
    min_extent_frac: float = 0.01  # tracklets that do not move are static objects
    # A tracklet may share this part of its span with better ones and still fill in the rest.
    # At a hit the old and the new flight overlap by a few frames; at 20 % a short flight
    # before a long one was thrown away and a player's head took its place.
    # DE: Diesen Anteil darf ein Tracklet mit besseren teilen und trotzdem den Rest füllen.
    # Beim Schlag überlappen alter und neuer Flug um einige Frames; bei 20 % fiel ein kurzer
    # Flug vor einem langen weg, und ein Kopf nahm seinen Platz ein.
    max_overlap: float = 0.5
    # A tracklet whose three surest points stay below this on average is dropped: hands, shoes
    # and heads move like a ball for a moment, but the nine-frame network is never sure of
    # them. 0 = off, for detectors with another scale of confidence.
    # DE: Ein Tracklet, dessen drei sicherste Punkte im Mittel darunter bleiben, fällt weg:
    # Hände, Schuhe und Köpfe bewegen sich kurz wie ein Ball, aber das Netz ist sich dort nie
    # sicher. 0 = aus, für Detektoren mit anderer Konfidenzskala.
    min_sure_conf: float = 0.0
    max_interp_s: float = 0.4  # bridge gaps between tracklets up to this long
    # A flight (no hit in between) may be bridged longer when one parabola fits the
    # samples on both sides of the gap within ``parabola_tol_frac`` of the width.
    # DE: Ein Flug (ohne Schlag dazwischen) darf länger überbrückt werden, wenn eine
    # Parabel die Punkte beidseits der Lücke innerhalb der Toleranz trifft.
    max_parabola_s: float = 1.0
    parabola_samples: int = 6
    parabola_tol_frac: float = 0.004
    smooth_window: int = 5
    # Smoothing must not round off a hit: a point moved further than this stays as detected.
    # DE: Glätten darf keinen Schlag abrunden: ein weiter verschobener Punkt bleibt.
    max_smooth_shift_frac: float = 0.003


def track_params(detections_dir: Path) -> BallTrackParams:
    """The tuning that fits the model which made the candidates in this folder.

    DE: Die Parameter passend zum Modell, das die Kandidaten in diesem Ordner erzeugt hat.
    """
    # The shared pass of the eco preset adds its choice of frames after a "|".
    # DE: Der gemeinsame Lauf von „Eco" hängt seine Frame-Auswahl nach einem „|" an.
    model = (pass_model(detections_dir) or "").split("|")[0]
    return BallTrackParams(min_sure_conf=BALL_NET_SURE_CONF if is_ball_net(model) else 0.0)


def read_candidates(detections_dir: Path) -> Rows:
    """All raw ball candidates of a pass (rows of the detection Parquet schema)."""
    names = ["frame_idx", "t_s", "x1", "y1", "x2", "y2", "conf"]
    parts = [Rows.read(part, names) for part in sorted(detections_dir.glob("part-*.parquet"))]
    return Rows.concat(parts, names)


def _candidate_arrays(
    rows: Rows,
    width_px: float,
    params: BallTrackParams,
    roi: np.ndarray | None = None,
    blockers: dict[int, np.ndarray] | None = None,
) -> dict[int, np.ndarray]:
    """Group candidates by frame as ``[cx, cy, conf]`` after the size/shape/area filter.

    ``roi`` (image polygon, see ``court_volume_polygon``) drops candidates outside the
    space above the court: balls in a cart, by the bench, lamps beside the court.
    DE: Kandidaten nach Größe/Form/Bereich filtern; ``roi`` verwirft Kandidaten außerhalb
    des Raums über dem Feld (Ballwagen, Bank, Lampen daneben).
    ``blockers`` maps a frame to boxes (N, ≥4) of people off the court; a candidate inside
    one (box grown by 15 %) is a ball they hold, not the ball in play.
    DE: ``blockers``: Boxen von Personen außerhalb des Feldes je Frame; ein Kandidat darin
    (Box um 15 % vergrößert) ist ein gehaltener Ball, nicht der Spielball.
    """
    roi_contour = None if roi is None else np.asarray(roi, dtype=np.float32).reshape(-1, 1, 2)
    max_size = params.max_size_frac * width_px
    by_frame: dict[int, list[list[float]]] = defaultdict(list)
    if not len(rows):
        return {}
    w = rows.column("x2").astype(np.float64) - rows.column("x1")
    h = rows.column("y2").astype(np.float64) - rows.column("y1")
    long, short = np.maximum(w, h), np.minimum(w, h)
    for row in rows.take((short > 0) & (long <= max_size) & (long <= params.max_aspect * short)):
        cx = (float(row["x1"]) + float(row["x2"])) / 2
        cy = (float(row["y1"]) + float(row["y2"])) / 2
        if roi_contour is not None and cv2.pointPolygonTest(roi_contour, (cx, cy), False) < 0:
            continue
        if blockers and _inside_any(blockers.get(int(row["frame_idx"])), cx, cy):
            continue
        by_frame[int(row["frame_idx"])].append([cx, cy, float(row["conf"])])
    return {frame: np.asarray(cands, dtype=np.float64) for frame, cands in by_frame.items()}


def candidate_points(
    rows: Rows,
    *,
    fps: float,
    width_px: float,
    frame_step: int = 1,
    roi: np.ndarray | None = None,
    params: BallTrackParams | None = None,
) -> dict[int, np.ndarray]:
    """Frame → plausible ball candidates ``[cx, cy, conf]``, without spots that stay put.

    ``fps`` is the rate of looked-at frames, ``frame_step`` the distance between them.
    DE: Frame → plausible Ballkandidaten ohne ortsfeste Stellen. ``fps`` ist die Rate der
    angesehenen Frames, ``frame_step`` ihr Abstand.
    """
    params = params or BallTrackParams()
    cands = _candidate_arrays(rows, width_px, params, roi)
    by_sample = {frame // frame_step: found for frame, found in cands.items()}
    moving = _drop_static(by_sample, fps, width_px, params)
    return {sample * frame_step: found for sample, found in moving.items()}


def _inside_any(boxes: np.ndarray | None, x: float, y: float, grow: float = 0.15) -> bool:
    if boxes is None or not len(boxes):
        return False
    w = boxes[:, 2] - boxes[:, 0]
    h = boxes[:, 3] - boxes[:, 1]
    return bool(
        np.any(
            (x >= boxes[:, 0] - grow * w)
            & (x <= boxes[:, 2] + grow * w)
            & (y >= boxes[:, 1] - grow * h)
            & (y <= boxes[:, 3] + grow * h)
        )
    )


def _drop_static(
    cands: dict[int, np.ndarray], fps: float, width_px: float, params: BallTrackParams
) -> dict[int, np.ndarray]:
    """Remove candidates at spots that hold a "ball" for long (lamps, spare balls).

    Counts frames per grid cell (with its 8 neighbours, so a spot on a cell border is not
    split) inside time bins of ``2 × static_min_s``. Counting over the whole video would
    also hit spots the real ball passes again and again (serve zone, top of the net).
    DE: Kandidaten an Stellen entfernen, die lange einen "Ball" zeigen. Gezählt wird pro
    Zelle in Zeitfenstern, nicht über das ganze Video, sonst träfe es Stellen, die der
    echte Ball immer wieder passiert.
    """
    cell = max(2.0, params.static_cell_frac * width_px)
    bin_frames = max(1, int(round(2 * params.static_min_s * fps)))
    counts: dict[tuple[int, int, int], int] = defaultdict(int)
    for frame, frame_cands in cands.items():
        time_bin = frame // bin_frames
        cells = {(int(cx // cell), int(cy // cell)) for cx, cy, _ in frame_cands}
        for cx, cy in cells:
            counts[(time_bin, cx, cy)] += 1

    def neighbourhood(key: tuple[int, int, int]) -> int:
        b, x, y = key
        return sum(counts.get((b, x + dx, y + dy), 0) for dx in (-1, 0, 1) for dy in (-1, 0, 1))

    limit = params.static_min_s * fps
    static = {key for key in counts if neighbourhood(key) >= limit}
    if not static:
        return cands
    out: dict[int, np.ndarray] = {}
    for frame, frame_cands in cands.items():
        time_bin = frame // bin_frames
        keep = [
            (time_bin, int(cx // cell), int(cy // cell)) not in static for cx, cy, _ in frame_cands
        ]
        kept = frame_cands[np.asarray(keep, dtype=bool)]
        if len(kept):
            out[frame] = kept
    return out


@dataclass
class _Tracklet:
    frames: list[int]
    points: list[tuple[float, float]]
    confs: list[float]
    velocity: tuple[float, float] | None = None

    @property
    def last_frame(self) -> int:
        return self.frames[-1]

    def predict(self, frame: int) -> tuple[float, float]:
        x, y = self.points[-1]
        if self.velocity is None:
            return x, y
        dt = frame - self.last_frame
        return x + self.velocity[0] * dt, y + self.velocity[1] * dt

    def add(self, frame: int, x: float, y: float, conf: float) -> None:
        px, py = self.points[-1]
        dt = frame - self.last_frame
        self.velocity = ((x - px) / dt, (y - py) / dt)
        self.frames.append(frame)
        self.points.append((x, y))
        self.confs.append(conf)


def _link(
    cands: dict[int, np.ndarray], fps: float, width_px: float, params: BallTrackParams
) -> list[_Tracklet]:
    """Link candidates frame by frame into tracklets (Hungarian on the predicted position).

    DE: Kandidaten Frame für Frame zu Tracklets verbinden (Ungarische Methode).
    """
    max_gap = max(1, int(round(params.max_link_gap_s * fps)))
    gate_new = params.gate_new_frac * width_px
    gate_pred = params.gate_pred_frac * width_px
    finished: list[_Tracklet] = []
    active: list[_Tracklet] = []

    for frame in sorted(cands):
        still_active = []
        for tracklet in active:
            (still_active if frame - tracklet.last_frame <= max_gap else finished).append(tracklet)
        active = still_active
        frame_cands = cands[frame]
        matched_cands: set[int] = set()
        if active:
            cost = np.full((len(active), len(frame_cands)), 1e9)
            for i, tracklet in enumerate(active):
                px, py = tracklet.predict(frame)
                dt = frame - tracklet.last_frame
                # Tighter than (1 + dt): a long gap with a wide gate let a tracklet jump
                # from the ball to a head or a shoe.
                # DE: Enger als (1 + dt): eine lange Lücke mit weitem Tor ließ ein Tracklet
                # vom Ball auf einen Kopf oder Schuh springen.
                gate = gate_new * dt if tracklet.velocity is None else gate_pred * (1 + 0.5 * dt)
                dist = np.hypot(frame_cands[:, 0] - px, frame_cands[:, 1] - py)
                ok = dist <= gate
                cost[i, ok] = dist[ok]
            rows, cols = linear_sum_assignment(cost)
            for i, j in zip(rows, cols, strict=True):
                if cost[i, j] >= 1e9:
                    continue
                cx, cy, conf = frame_cands[j]
                active[i].add(frame, float(cx), float(cy), float(conf))
                matched_cands.add(int(j))
        for j, (cx, cy, conf) in enumerate(frame_cands):
            if j not in matched_cands:
                active.append(_Tracklet([frame], [(float(cx), float(cy))], [float(conf)]))
    finished.extend(active)
    return finished


def _select(
    tracklets: list[_Tracklet], width_px: float, params: BallTrackParams
) -> list[_Tracklet]:
    """Keep moving tracklets, best first, without two balls on the same frame.

    DE: Bewegte Tracklets behalten, die besten zuerst, nie zwei Bälle im selben Frame.
    """
    min_extent = params.min_extent_frac * width_px
    good = []
    for tracklet in tracklets:
        if len(tracklet.frames) < params.min_detections:
            continue
        points = np.asarray(tracklet.points)
        extent = float(np.max(points.max(axis=0) - points.min(axis=0)))
        if extent < min_extent:
            continue
        if np.mean(sorted(tracklet.confs)[-3:]) < params.min_sure_conf:
            continue
        good.append(tracklet)
    good.sort(key=lambda tr: sum(tr.confs), reverse=True)

    taken: set[int] = set()
    selected: list[_Tracklet] = []
    for tracklet in good:
        span = set(range(tracklet.frames[0], tracklet.frames[-1] + 1))
        if len(span & taken) > params.max_overlap * len(span):
            continue
        keep = [k for k, frame in enumerate(tracklet.frames) if frame not in taken]
        if len(keep) < params.min_detections:
            continue
        selected.append(
            _Tracklet(
                [tracklet.frames[k] for k in keep],
                [tracklet.points[k] for k in keep],
                [tracklet.confs[k] for k in keep],
            )
        )
        taken |= span
    selected.sort(key=lambda tr: tr.frames[0])
    return selected


def _continues(
    xs: np.ndarray, ys: np.ndarray, owner: np.ndarray, a: int, b: int, gate_pred: float
) -> bool:
    """True if the point at ``b`` fits the flight that ended at ``a`` (velocity at ``a``).

    Bridging two tracklets only by distance joined the ball to a false spot near the net
    or a player; the end velocity must also point there.
    DE: True, wenn der Punkt bei ``b`` zur Flugbahn passt, die bei ``a`` endete. Nur nach
    Abstand verbunden sprang die Spur sonst auf Fehlpunkte am Netz oder an Spielern.
    """
    prev = a - 1
    while prev >= 0 and not (owner[prev] == owner[a] and not np.isnan(xs[prev])):
        prev -= 1
    if prev < 0 or a - prev > 3:
        return True  # no velocity to check against
    vx = (xs[a] - xs[prev]) / (a - prev)
    vy = (ys[a] - ys[prev]) / (a - prev)
    gap = b - a
    error = float(np.hypot(xs[a] + vx * gap - xs[b], ys[a] + vy * gap - ys[b]))
    return error <= gate_pred * (1 + gap)


def build_ball_track(
    candidates: Rows | list[dict],
    *,
    fps: float,
    width_px: float,
    frame_times: dict[int, float] | None = None,
    params: BallTrackParams | None = None,
    roi: np.ndarray | None = None,
    blockers: dict[int, np.ndarray] | None = None,
) -> list[dict]:
    """One ball position per frame where the ball is known (detected or interpolated).

    ``frame_times`` maps frame → pts seconds (from the candidates when omitted; frames
    without a candidate get a linear estimate between their neighbours).
    DE: Eine Ballposition pro Frame, wo der Ball bekannt ist (erkannt oder interpoliert).
    """
    params = params or BallTrackParams()
    candidates = Rows.of(candidates)
    times = dict(frame_times or {})
    if len(candidates):
        frames, first = np.unique(candidates.column("frame_idx"), return_index=True)
        seen = zip(frames.tolist(), candidates.column("t_s")[first].tolist(), strict=True)
        times = {**dict(seen), **times}

    cands = _candidate_arrays(candidates, width_px, params, roi, blockers)
    cands = _drop_static(cands, fps, width_px, params)
    tracklets = _select(_link(cands, fps, width_px, params), width_px, params)
    if not tracklets:
        return []

    # Dense per-frame series; NaN = no ball. Detected frames keep their confidence.
    # DE: Dichte Reihe pro Frame; NaN = kein Ball.
    first = tracklets[0].frames[0]
    last = max(tr.frames[-1] for tr in tracklets)
    n = last - first + 1
    xs = np.full(n, np.nan)
    ys = np.full(n, np.nan)
    confs = np.zeros(n)
    detected = np.zeros(n, dtype=bool)
    owner = np.full(n, -1)
    for index, tracklet in enumerate(tracklets):
        for frame, (x, y), conf in zip(
            tracklet.frames, tracklet.points, tracklet.confs, strict=True
        ):
            k = frame - first
            xs[k], ys[k], confs[k] = x, y, conf
            detected[k] = True
            owner[k] = index

    # Fill gaps: always inside one tracklet, between tracklets only when short and the
    # jump is physically plausible.
    # DE: Lücken füllen: innerhalb eines Tracklets immer, zwischen Tracklets nur kurze
    # und physikalisch plausible.
    max_interp = max(1, int(round(params.max_interp_s * fps)))
    gate_new = params.gate_new_frac * width_px
    gate_pred = params.gate_pred_frac * width_px
    max_parabola = max(1, int(round(params.max_parabola_s * fps)))
    known = np.flatnonzero(detected)
    for a, b in zip(known[:-1], known[1:], strict=True):
        gap = b - a
        if gap <= 1:
            continue
        # A ball in free flight follows a parabola (in the image too, closely enough for
        # a second): fill along it when it fits both sides; a hit inside the gap breaks
        # the fit and the gap is left to the linear rules below.
        # DE: Ein Ball im freien Flug folgt einer Parabel: entlang dieser füllen, wenn sie
        # beide Seiten trifft; ein Schlag in der Lücke bricht die Passung.
        curve = (
            _parabola_fill(xs, ys, detected, a, b, params.parabola_samples)
            if gap - 1 <= max_parabola
            else None
        )
        if curve is not None and _fits(curve[2], params.parabola_tol_frac * width_px):
            xs[a + 1 : b], ys[a + 1 : b] = curve[0], curve[1]
            continue
        same = owner[a] == owner[b]
        jump = float(np.hypot(xs[b] - xs[a], ys[b] - ys[a]))
        if not same and (gap - 1 > max_interp or jump > gate_new * gap):
            continue
        if not same and not _continues(xs, ys, owner, a, b, gate_pred):
            continue
        steps = np.arange(1, gap) / gap
        xs[a + 1 : b] = xs[a] + (xs[b] - xs[a]) * steps
        ys[a + 1 : b] = ys[a] + (ys[b] - ys[a]) * steps

    # Smooth each continuous run; short runs stay as they are.
    # DE: Jeden zusammenhängenden Abschnitt glätten; kurze bleiben unverändert.
    present = ~np.isnan(xs)
    window = params.smooth_window if params.smooth_window % 2 == 1 else params.smooth_window + 1
    for start, end in _runs(present):
        if end - start >= window:
            smooth_x = savgol_filter(xs[start:end], window, 2)
            smooth_y = savgol_filter(ys[start:end], window, 2)
            shift = np.hypot(smooth_x - xs[start:end], smooth_y - ys[start:end])
            jitter = shift <= params.max_smooth_shift_frac * width_px
            xs[start:end] = np.where(jitter, smooth_x, xs[start:end])
            ys[start:end] = np.where(jitter, smooth_y, ys[start:end])

    known_frames = np.array(sorted(times), dtype=np.float64)
    known_t = np.array([times[int(f)] for f in known_frames], dtype=np.float64)
    rows = []
    for k in np.flatnonzero(present):
        frame = first + int(k)
        t_s = times.get(frame)
        if t_s is None:
            t_s = float(np.interp(frame, known_frames, known_t)) if len(times) else frame / fps
        rows.append(
            {
                "frame_idx": frame,
                "t_s": float(t_s),
                "x_px": float(xs[k]),
                "y_px": float(ys[k]),
                "conf": float(confs[k]),
                "interpolated": not bool(detected[k]),
            }
        )
    return rows


def _parabola_fill(
    xs: np.ndarray, ys: np.ndarray, detected: np.ndarray, a: int, b: int, samples: int
) -> tuple[np.ndarray, np.ndarray, float] | None:
    """Fit x(t), y(t) as quadratics to the detections around the gap ``(a, b)``.

    Uses up to ``samples`` detected frames on each side (at least 3 each, within
    ``2 × samples`` frames). Returns the curve on the missing frames and the largest
    residual in pixels, or None without enough samples.
    DE: x(t), y(t) als Quadratiken an die Erkennungen um die Lücke anpassen; liefert die
    Kurve auf den fehlenden Frames und das größte Residuum, oder None.
    """
    lo = max(0, a - 2 * samples + 1)
    hi = min(len(xs), b + 2 * samples)
    left = [k for k in range(a, lo - 1, -1) if detected[k]][:samples]
    right = [k for k in range(b, hi) if detected[k]][:samples]
    if len(left) < 3 or len(right) < 3:
        return None
    if not _free_flight(xs, ys, sorted(left), sorted(right)):
        return None
    ks = np.array(sorted(left + right), dtype=np.float64)
    cx = np.polyfit(ks, xs[ks.astype(int)], 2)
    cy = np.polyfit(ks, ys[ks.astype(int)], 2)
    residual = float(
        np.max(
            np.hypot(
                np.polyval(cx, ks) - xs[ks.astype(int)], np.polyval(cy, ks) - ys[ks.astype(int)]
            )
        )
    )
    missing = np.arange(a + 1, b, dtype=np.float64)
    return np.polyval(cx, missing), np.polyval(cy, missing), residual


def _free_flight(xs: np.ndarray, ys: np.ndarray, left: list[int], right: list[int]) -> bool:
    """True when the motion before and after a gap can be one flight without a touch.

    In free flight the ball keeps its horizontal direction, and gravity can only make the
    image velocity point further down (y grows downwards). A bounce, a dig or a block turns
    it upwards or sideways, which a smooth parabola could still fit over a gap, so this is
    checked on the end velocities first.
    DE: True, wenn die Bewegung vor und nach der Lücke ein Flug ohne Berührung sein kann:
    die horizontale Richtung bleibt, die Schwerkraft dreht die Bildgeschwindigkeit nur nach
    unten. Ein Aufprall oder Schlag dreht sie nach oben/zur Seite.
    """

    def velocity(ks: list[int]) -> tuple[float, float]:
        t = np.asarray(ks, dtype=np.float64)
        return float(np.polyfit(t, xs[ks], 1)[0]), float(np.polyfit(t, ys[ks], 1)[0])

    vx0, vy0 = velocity(left[-3:])
    vx1, vy1 = velocity(right[:3])
    speed = max(float(np.hypot(vx0, vy0)), float(np.hypot(vx1, vy1)), 1.0)
    slack = 0.15 * speed + 1.0  # px/frame of detection jitter
    if abs(vx0) > slack and abs(vx1) > slack and np.sign(vx0) != np.sign(vx1):
        return False
    return vy1 >= vy0 - slack


def _fits(residual: float, tolerance_px: float) -> bool:
    return residual <= tolerance_px


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """``[start, end)`` index ranges where ``mask`` is True."""
    padded = np.concatenate([[False], mask, [False]]).astype(np.int8)
    edges = np.flatnonzero(np.diff(padded))
    return [(int(s), int(e)) for s, e in zip(edges[::2], edges[1::2], strict=True)]


def write_ball_track(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_parquet(pa.Table.from_pylist(rows, schema=BALL_TRACK_SCHEMA), path)


def read_ball_track(path: Path) -> list[dict]:
    return pq.read_table(path).to_pylist() if path.exists() else []


# ----------------------------------------------------------------------------------------
# Rally hints
# DE: Hinweise für Ballwechsel
# ----------------------------------------------------------------------------------------


BALL_RADIUS_M = 0.105


@dataclass(frozen=True)
class RallyHintParams:
    lead_s: float = 3.0  # ball seen this long before the rally start counts (serve toss)
    tail_s: float = 2.0  # and this long after the rally end (landing)
    # The floor bounce is the first bounce from this long before the rally end on;
    # later ones are the ball bouncing on after the point.
    # DE: Der Bodenkontakt ist der erste Aufprall ab so lange vor dem Ende; spätere sind
    # Nachspringen nach dem Punkt.
    bounce_before_end_s: float = 1.5
    min_coverage: float = 0.3  # below this share of frames the ball says nothing
    in_margin_m: float = 0.2  # landing within this of a line counts as "in"
    out_margin_m: float = 0.5  # landing beyond this outside counts as "out"
    # A bounce "out" followed by one "in" within this time was a touch in the air.
    # DE: Ein Aufprall „aus“ mit einem „im Feld“ so kurz danach war ein Kontakt in der Luft.
    air_touch_s: float = 1.5


def find_bounces(points: list[dict], fps: float) -> list[dict]:
    """Floor-bounce candidates: the ball moves down in the image, then sharply up.

    Image y grows downwards, so a bounce is a local maximum of ``y_px`` with a clear
    downward speed before it and an upward speed after it. A dig looks the same in the
    image; callers decide by timing which candidate is the floor.
    DE: Aufprall-Kandidaten: lokales Maximum von ``y_px`` (Bild-y wächst nach unten) mit
    deutlicher Abwärts- davor und Aufwärtsgeschwindigkeit danach. Eine Abwehr sieht im
    Bild gleich aus; der Aufrufer entscheidet über den Zeitpunkt.
    """
    if len(points) < 5:
        return []
    ys = np.asarray([p["y_px"] for p in points])
    frames = np.asarray([p["frame_idx"] for p in points])
    step = max(1, int(round(0.1 * fps)))
    found = []
    for k in range(step, len(points) - step):
        if ys[k] < ys[k - 1] or ys[k] < ys[k + 1]:
            continue
        before = (ys[k] - ys[k - step]) / max(1, frames[k] - frames[k - step])
        after = (ys[k + step] - ys[k]) / max(1, frames[k + step] - frames[k])
        if before > 1.0 and after < -0.5:
            found.append(points[k])
    return found


def _court_status(x_m: float, y_m: float, params: RallyHintParams) -> str | None:
    """ "in", "out" or ``None`` (too close to a line to say)."""
    dx = max(-x_m, x_m - COURT_WIDTH_M, 0.0)
    dy = max(-y_m, y_m - COURT_LENGTH_M, 0.0)
    outside = max(dx, dy)
    if outside <= params.in_margin_m:
        return "in"
    if outside >= params.out_margin_m:
        return "out"
    return None


def team_sides(
    positions: Rows | list[dict], track_teams: dict[str, str], frame_start: int, frame_end: int
) -> dict[str, int]:
    """Court half of each team in a frame range: 0 = ``y_m < 9``, 1 = beyond the net.

    DE: Spielfeldhälfte jedes Teams im Frame-Bereich: 0 = ``y_m < 9``, 1 = jenseits des Netzes.
    """
    rows = Rows.of(positions)
    if not len(rows):
        return {}
    frames = rows.column("frame_idx")
    rows = rows.take((frames >= frame_start) & (frames <= frame_end))
    if "visible" in rows:
        rows = rows.take(rows.column("visible").astype(bool))
    ys: dict[str, list[np.ndarray]] = defaultdict(list)
    for track_id, track in rows.groups("track_id").items():
        team = track_teams.get(str(track_id))
        if team:
            ys[team].append(track.column("y_m").astype(np.float64))
    return {team: int(np.median(np.concatenate(v)) >= NET_Y_M) for team, v in ys.items()}


def _frame_of(point: dict) -> int:
    return int(point["frame_idx"])


def rally_hint(
    frame_start: int,
    frame_end: int,
    ball: list[dict],
    *,
    fps: float,
    homography: Court | None,
    sides: dict[str, int] | None = None,
    params: RallyHintParams | None = None,
    landing_frame: int | None = None,
) -> dict | None:
    """What the ball says about one rally: start/end frames, landing point, winner.

    The winner is a hint only: ball in on a side → the other side wins; ball out
    beyond a side → that side wins (the opponent hit it last, block touches aside).
    ``None`` when the ball is seen in too few frames of the rally. ``landing_frame`` is a
    floor bounce found before (the rally end was then moved to it): it is used as it is,
    since searching again from the moved end could find an earlier touch.
    DE: Was der Ball über einen Ballwechsel sagt. Der Sieger ist nur ein Hinweis:
    Ball im Feld einer Seite → die andere Seite gewinnt; Ball im Aus → diese Seite.
    """
    params = params or RallyHintParams()
    lead = int(round(params.lead_s * fps))
    tail = int(round(params.tail_s * fps))
    # ``ball`` is in frame order, and there are hundreds of rallies to a match of ball points.
    # DE: ``ball`` ist nach Frames geordnet; ein Spiel hat Hunderte Ballwechsel.
    first = bisect_left(ball, frame_start - lead, key=_frame_of)
    window = ball[first : bisect_right(ball, frame_end + tail, key=_frame_of)]
    inside = [p for p in window if frame_start <= int(p["frame_idx"]) <= frame_end]
    length = max(1, frame_end - frame_start + 1)
    coverage = len(inside) / length
    if coverage < params.min_coverage or not window:
        return None

    search_from = frame_end - int(round(params.bounce_before_end_s * fps))
    bounces = [b for b in find_bounces(window, fps) if int(b["frame_idx"]) >= search_from]
    if landing_frame is not None:
        bounces = [b for b in window if int(b["frame_idx"]) == landing_frame]
    bounce = _floor_bounce(bounces, homography, fps, params)
    landing = bounce or window[-1]
    hint: dict = {
        "start_frame": int(window[0]["frame_idx"]),
        "end_frame": int(landing["frame_idx"]),
        "coverage": round(coverage, 3),
        "confidence": "high" if bounce else "low",
        "landing_x_m": None,
        "landing_y_m": None,
        "landing": None,
        "landing_side": None,
        "winner_team_id": None,
    }
    if homography is None:
        return hint
    x_m, y_m = _floor_contact(homography, float(landing["x_px"]), float(landing["y_px"]))
    hint["landing_x_m"] = round(float(x_m), 2)
    hint["landing_y_m"] = round(float(y_m), 2)
    if not bounce:
        # Without a bounce the last point may be in the air: no side, no winner.
        # DE: Ohne Aufprall kann der letzte Punkt in der Luft sein: keine Seite, kein Sieger.
        return hint
    side = int(y_m >= NET_Y_M)
    status = _court_status(float(x_m), float(y_m), params)
    hint["landing_side"] = side
    hint["landing"] = status
    if sides and status is not None:
        winning_side = 1 - side if status == "in" else side
        winners = [team for team, team_side in sides.items() if team_side == winning_side]
        if len(winners) == 1:
            hint["winner_team_id"] = winners[0]
    return hint


def _floor_bounce(
    bounces: list[dict], homography: Court | None, fps: float, params: RallyHintParams
) -> dict | None:
    """The first bounce that can be on the floor.

    From a high camera an attack towards the far side turns the falling set upwards in the
    picture, exactly like a bounce. The ball is 3 m up then and projects metres behind its
    real place, usually off the court, while a ball that is out does not land in right after.
    DE: Der erste Aufprall, der am Boden sein kann. Von hoher Kamera dreht ein Angriff zur
    fernen Seite den fallenden Ball im Bild nach oben, genau wie ein Aufprall. Er ist dann 3 m
    hoch und liegt projiziert Meter zu weit hinten, meist im Aus; ein Ball im Aus kommt aber
    nicht gleich danach im Feld auf.
    """
    if homography is None or len(bounces) < 2:
        return bounces[0] if bounces else None
    status = [
        _court_status(*_floor_contact(homography, float(b["x_px"]), float(b["y_px"])), params)
        for b in bounces
    ]
    reach = round(params.air_touch_s * fps)
    for k, bounce in enumerate(bounces):
        soon_in = any(
            later == "in" and int(b["frame_idx"]) - int(bounce["frame_idx"]) <= reach
            for b, later in zip(bounces[k + 1 :], status[k + 1 :], strict=True)
        )
        if status[k] != "out" or not soon_in:
            return bounce
    return bounces[-1]


def _floor_contact(homography: Court, x_px: float, y_px: float) -> tuple[float, float]:
    """Court position where a ball lying at this picture point touches the floor.

    The tracked point is the ball's centre, a radius above the floor. Seen from a low
    camera that projects up to half a metre too far back, enough to turn "in" into "out".
    DE: Feldposition, an der ein Ball an diesem Bildpunkt den Boden berührt. Verfolgt wird
    der Mittelpunkt, einen Radius über dem Boden; bei flacher Kamera läge er zu weit hinten.
    """
    court = CourtMap.of(homography)
    x_m, y_m = court.to_court([[x_px, y_px]])[0]
    # Pixels per metre across and along the view: their ratio is the sine of the camera's
    # downward angle, 1 straight from above, where the centre hides the contact point.
    # DE: Pixel je Meter quer und längs zur Sicht: ihr Verhältnis ist der Sinus des Winkels.
    here = court.to_image([[x_m, y_m], [x_m + 0.1, y_m], [x_m, y_m + 0.1]])
    across, along = np.linalg.svd((here[1:] - here[0]) / 0.1, compute_uv=False)
    if not np.isfinite(across) or across <= 0:
        return float(x_m), float(y_m)
    drop_px = BALL_RADIUS_M * across * float(np.sqrt(max(0.0, 1.0 - (along / across) ** 2)))
    x_m, y_m = court.to_court([[x_px, y_px + drop_px]])[0]
    return float(x_m), float(y_m)


def separate_rallies(bounds: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Cut overlaps: a rally starts after the previous one (time-ordered bounds) has ended.

    DE: Überlappungen kürzen: ein Ballwechsel beginnt nach dem Ende des vorigen.
    """
    out: list[tuple[int, int]] = []
    for start, end in sorted(bounds):
        if out and start <= out[-1][1]:
            start = out[-1][1] + 1
        if start < end:
            out.append((start, end))
    return out


def refine_rally_bounds(
    frame_start: int, frame_end: int, hint: dict | None, *, fps: float, max_shift_s: float = 3.0
) -> tuple[int, int]:
    """Move auto rally bounds to the first ball sighting and to the landing, if close.

    DE: Grenzen eines Auto-Ballwechsels auf erste Ballsichtung und Aufprall verschieben,
    wenn diese nahe liegen.
    """
    if hint is None:
        return frame_start, frame_end
    max_shift = int(round(max_shift_s * fps))
    start, end = frame_start, frame_end
    if abs(hint["start_frame"] - frame_start) <= max_shift:
        start = hint["start_frame"]
    if hint["confidence"] == "high" and abs(hint["end_frame"] - frame_end) <= max_shift:
        # Keep half a second after the landing so the replay shows it.
        # DE: Eine halbe Sekunde nach dem Aufprall behalten, damit man ihn sieht.
        end = hint["end_frame"] + int(round(0.5 * fps))
    if end <= start:
        return frame_start, frame_end
    return start, end
