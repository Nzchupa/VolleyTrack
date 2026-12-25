"""Who touched the ball, what they did with it, and where it came down (SPEC §5.8b).

No network is trained for this: the flight of the ball in metres (``flight.py``) says when it
was touched, how high, how fast it left and whether it crossed the net; the skeletons say who
was there. The rules of the game do the rest: the first touch after a serve is the reception,
a touch above the net that sends the ball over is an attack, and so on.
DE: Wer den Ball berührte, was er tat und wo der Ball aufkam. Dafür wird kein Netz trainiert:
der Flug in Metern sagt, wann, wie hoch und wie schnell; die Skelette sagen, wer dort war;
den Rest erledigen die Spielregeln.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from volleytrack.cv.flight import (
    GRAVITY_MPS2,
    MID_COURT,
    Camera,
    FlightParams,
    camera_from_court,
    find_flights,
    sighting_rows,
)
from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M, NET_Y_M, Court, CourtMap
from volleytrack.cv.keypoints import KP_MIN_CONF, NUM_KEYPOINTS, foot_points_px
from volleytrack.cv.rules import Contact, Person, Reading, RuleParams, floor_reading, read_rally

BALL_RADIUS_M = 0.105
# Between the women's (2.24 m) and the men's net (2.43 m); the height is not asked for.
# DE: Zwischen Damen- (2,24 m) und Herrennetz (2,43 m); die Höhe wird nicht abgefragt.
NET_TOP_M = 2.35

# What a touch can be (DE: was eine Berührung sein kann).
SERVE, RECEPTION, SET, ATTACK, TIP, BLOCK, DIG, OVER = (
    "serve",
    "reception",
    "set",
    "attack",
    "tip",
    "block",
    "dig",
    "over",
)


@dataclass(frozen=True)
class TouchParams:
    edge_share: float = 0.01
    chain_gap_s: float = 1.6
    fastest_mps: float = 30.0  # in the picture, at mid court: a near ball looks faster
    reach: float = 0.30  # ball to hands or arms, in heights of the person
    person_sigma_m: float = 0.5
    speed_sigma_mps: float = 8.0
    noise_px: float = 5.0
    min_seen: int = 4  # sightings of a flight that is no piece of noise
    high_m: float = 2.15  # a touch above this can be an attack or a block
    attack_mps: float = 10.5  # slower than this over the net: a tip
    unseen_speed_s: float = 0.25
    in_margin_m: float = 0.2
    out_margin_m: float = 0.5
    net_margin_m: float = 1.2
    turn_cost: float = 40.0  # a turn that explains less than this is none
    unseen_cost: float = 8.0  # per sighting declared a false ball
    max_false: int = 14  # longer flights are not doubted
    # Where the ball is hit when somebody serves whom the camera does not see.
    # DE: Wo der Ball getroffen wird, wenn jemand aufschlägt, den die Kamera nicht sieht.
    served_behind_m: float = 0.8
    served_z_m: float = 2.6
    served_sigma_m: tuple[float, float, float] = (3.0, 1.5, 0.5)
    over_turn_s: float = 0.6
    toss_s: float = 1.6  # from the toss to the hit, at most
    tossed_z_m: float = 1.8
    tossed_sigma_m: tuple[float, float, float] = (3.0, 2.5, 1.0)
    fall_s: float = 0.7  # a flight is followed this long to the floor without being seen
    rules: RuleParams = field(default_factory=RuleParams)


@dataclass
class Touch:
    t_s: float
    place: np.ndarray  # metres
    pixel: np.ndarray
    person: Person | None = None
    kind: str | None = None
    role: str = "touch"
    side: int | None = None
    speed_mps: float = 0.0
    confidence: float = 1.0
    # False where the ball only came into view on its way, so it was hit earlier.
    # DE: False, wenn der Ball erst unterwegs ins Bild kam, also früher geschlagen wurde.
    time_sure: bool = True


@dataclass
class Ending:
    """How the rally ended (DE: wie der Ballwechsel endete).

    ``result``: in | out | block_out (off the block) | touch_out (off another player) | net.
    """

    result: str | None
    t_s: float
    x_m: float
    y_m: float
    winner_side: int | None
    sure: bool


PeopleAt = Callable[[float, np.ndarray], list[Person]]
# Time, picture point, half and time of the hit → who stands ready to serve there.
# DE: Zeit, Bildpunkt, Hälfte und Zeit des Schlags → wer dort zum Aufschlag bereitsteht.
ServerAt = Callable[[float, np.ndarray, int, float], Person | None]


class PeopleIndex:
    """The tracked people of a video, asked for by time and picture point.

    ``standing_m``: a jumping player's feet project metres too far back, so the place on the
    floor is the nearest to the camera within ``jump_s``: that of the feet when they stood.
    DE: Die verfolgten Personen, abgefragt nach Zeit und Bildpunkt. Die Füße eines springenden
    Spielers liegen projiziert Meter zu weit hinten; genommen wird der kameranächste Ort
    innerhalb von ``jump_s``, also der im Stand.
    """

    def __init__(
        self,
        frame_idx: np.ndarray,
        track_no: np.ndarray,
        boxes: np.ndarray,
        kp: np.ndarray | None,
        court: Court,
        *,
        fps: float,
        look_s: float = 0.08,
        jump_s: float = 0.5,
        side_s: float = 3.0,
        height_px: float | None = None,
    ) -> None:
        order = np.argsort(frame_idx, kind="stable")
        self._frames = np.asarray(frame_idx)[order]
        self._tracks = np.asarray(track_no)[order]
        self._boxes = np.asarray(boxes, dtype=np.float64)[order]
        self._kp = None if kp is None else np.asarray(kp)[order]
        self._feet = foot_points_px(self._boxes, self._kp)
        self._court = CourtMap.of(court)
        self._fps = fps
        self._look = max(1, round(look_s * fps))
        self._jump = max(1, round(jump_s * fps))
        self._side = max(1, round(side_s * fps))
        # Boxes that end here are cut off by the picture (DE: hier endende Boxen sind beschnitten).
        self._bottom_px = np.inf if height_px is None else 0.99 * height_px

    def _rows(self, frame: int, around: int) -> slice:
        lo = np.searchsorted(self._frames, frame - around, "left")
        return slice(int(lo), int(np.searchsorted(self._frames, frame + around, "right")))

    @classmethod
    def read(
        cls,
        path: Path,
        spans: Sequence[tuple[int, int]],
        court: Court,
        *,
        fps: float,
        renumber: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None,
        players: Collection[int] | None = None,
        height_px: float | None = None,
    ) -> PeopleIndex:
        """People of ``tracks_raw.parquet`` in some frame ranges only: skeletons are big.

        DE: Personen aus ``tracks_raw.parquet`` nur in einigen Frame-Bereichen: Skelette
        brauchen viel Speicher.
        """
        columns = ["frame_idx", "track_no", "x1", "y1", "x2", "y2", "kp"]
        wanted = np.zeros(max((hi for _, hi in spans), default=0) + 2, dtype=bool)
        for lo, hi in spans:
            wanted[max(lo, 0) : hi + 1] = True
        parts: list[tuple[np.ndarray, ...]] = []
        file = pq.ParquetFile(path)
        columns = [c for c in columns if c in file.schema_arrow.names]
        for batch in file.iter_batches(columns=columns, batch_size=20_000):
            frames = batch.column("frame_idx").to_numpy()
            mask = wanted[np.minimum(frames, len(wanted) - 1)]
            tracks = batch.column("track_no").to_numpy()
            if renumber is not None:
                tracks = renumber(tracks, frames)
            if players is not None:
                mask = mask & np.isin(tracks, list(players))
            if not mask.any():
                continue
            boxes = np.stack([batch.column(c).to_numpy() for c in ("x1", "y1", "x2", "y2")], axis=1)
            kp = np.zeros((int(mask.sum()), 3 * NUM_KEYPOINTS), dtype=np.float32)
            if "kp" in columns:
                picked = batch.column("kp").filter(pa.array(mask))
                has = np.asarray(picked.is_valid())
                kp[has] = picked.flatten().to_numpy().reshape(-1, 3 * NUM_KEYPOINTS)
            parts.append((frames[mask], tracks[mask], boxes[mask], kp))
        if not parts:
            none = np.zeros(0, dtype=np.int64)
            return cls(none, none, np.zeros((0, 4)), None, court, fps=fps, height_px=height_px)
        frames, tracks, boxes, kp = (np.concatenate(column) for column in zip(*parts, strict=True))
        kp_or_none = kp if kp.any() else None
        return cls(frames, tracks, boxes, kp_or_none, court, fps=fps, height_px=height_px)

    def on_sides(self, sides: dict[int, int]) -> PeopleAt:
        """Ask with the side of the net known for these tracks (from their team).

        DE: Abfrage mit bekannter Netzseite dieser Tracks (aus ihrem Team).
        """

        def people_at(t_s: float, pixel: np.ndarray) -> list[Person]:
            return [replace(p, side=sides.get(p.track, p.side)) for p in self(t_s, pixel)]

        return people_at

    def known(self, frame_start: int, frame_end: int, sides: dict[int, int]) -> list:
        """All that answers about these frames follow from (for ``cv/reuse.py``).

        DE: Alles, woraus Antworten zu diesen Frames folgen (für ``cv/reuse.py``).
        """
        reach = max(self._look, self._jump, self._side)
        lo = int(np.searchsorted(self._frames, frame_start - reach, "left"))
        rows = slice(lo, int(np.searchsorted(self._frames, frame_end + reach, "right")))
        nos = np.unique(self._tracks[rows])
        return [
            self._frames[rows],
            self._tracks[rows],
            self._boxes[rows],
            None if self._kp is None else self._kp[rows],
            [(no, sides[no]) for no in nos.tolist() if no in sides],
            self._court.key(),
            (self._fps, self._look, self._jump, self._side, self._bottom_px),
        ]

    def server_on(self, sides: dict[int, int]) -> ServerAt:
        """Ask who served when nobody was seen with a hand at the ball.

        Only the server may stand behind the end line when the ball is hit, so the player seen
        there is the one, even if the hands are hidden or cut off by the edge of the picture.
        DE: Fragt, wer aufschlug, wenn niemand mit der Hand am Ball zu sehen war. Hinter der
        Grundlinie darf beim Schlag nur der Aufschläger stehen; wer dort zu sehen ist, war es,
        auch wenn die Hände verdeckt oder vom Bildrand abgeschnitten sind.
        """

        def server_at(t_s: float, pixel: np.ndarray, side: int, hit_s: float) -> Person | None:
            frame = round(t_s * self._fps)
            rows = self._rows(frame, self._jump)
            if rows.start == rows.stop:
                return None
            kp = None if self._kp is None else self._kp[rows]
            gaps = ball_gap(np.asarray(pixel, dtype=np.float64), self._boxes[rows], kp)
            spots = self._court.to_court(self._feet[rows])
            tracks, frames = self._tracks[rows], self._frames[rows]
            found = []
            for track in np.unique(tracks):
                mine = np.flatnonzero(tracks == track)
                if sides.get(int(track), side) != side:
                    continue
                k = mine[np.argmin(np.abs(frames[mine] - frame))]
                x_m, y_m = spots[k]
                cut = bool(self._boxes[rows][k, 3] >= self._bottom_px)
                if cut and y_m < NET_Y_M:
                    y_m = min(y_m, -CUT_BEHIND_M) if y_m < CUT_INSIDE_M else y_m
                behind_m = y_m - COURT_LENGTH_M if side else -y_m
                if not (SERVER_BEHIND_M[0] <= behind_m <= SERVER_BEHIND_M[1]):
                    continue
                if not -SERVER_ASIDE_M <= x_m <= COURT_WIDTH_M + SERVER_ASIDE_M:
                    continue
                height = float(self._boxes[rows][k, 3] - self._boxes[rows][k, 1])
                gap = float(gaps[mine].min())
                if gap <= SERVER_GAP and not self._inside_at(track, round(hit_s * self._fps), side):
                    found.append(Person(int(track), float(x_m), float(y_m), gap, height, side, cut))
            return min(found, key=_gap, default=None)

        return server_at

    def __call__(self, t_s: float, pixel: np.ndarray) -> list[Person]:
        frame = round(t_s * self._fps)
        rows = self._rows(frame, self._look)
        if rows.start == rows.stop:
            return []
        kp = None if self._kp is None else self._kp[rows]
        gaps = ball_gap(np.asarray(pixel, dtype=np.float64), self._boxes[rows], kp)
        around, wide = self._rows(frame, self._jump), self._rows(frame, self._side)
        out = []
        for track in np.unique(self._tracks[rows][gaps < NEAR_GAP]):
            mine = np.flatnonzero(self._tracks[rows] == track)
            best = mine[np.argmin(gaps[mine])]
            feet = self._feet[around][self._tracks[around] == track]
            x_m, y_m = self._court.to_court(feet[np.argmax(feet[:, 1])])[0]
            if not (-3 <= x_m <= COURT_WIDTH_M + 3 and -5 <= y_m <= COURT_LENGTH_M + 5):
                continue
            box = self._boxes[rows][best]
            stood = self._feet[wide][self._tracks[wide] == track]
            # Jumps only ever shift the feet away from the camera, so the nearer half counts.
            # DE: Sprünge schieben die Füße nur von der Kamera weg; die nähere Hälfte zählt.
            stood = stood[stood[:, 1] >= np.median(stood[:, 1])]
            side = int(np.median(self._court.to_court(stood)[:, 1]) >= NET_Y_M)
            gap, height = float(gaps[best]), float(box[3] - box[1])
            cut = bool(box[3] >= self._bottom_px)
            came = self._came_from_y_m(track, frame)
            out.append(Person(int(track), float(x_m), float(y_m), gap, height, side, cut, came))
        return out

    def _inside_at(self, track: int, frame: int, side: int) -> bool:
        """Seen inside the court then: hidden feet had only put them behind the line.

        DE: Dann im Feld gesehen: nur verdeckte Füße hatten sie hinter die Linie gestellt.
        """
        rows = self._rows(frame, self._look)
        feet = self._feet[rows][self._tracks[rows] == track]
        if not len(feet):
            return False
        y_m = float(np.median(self._court.to_court(feet)[:, 1]))
        return (COURT_LENGTH_M - y_m if side else y_m) > SERVER_LANDS_M

    def _came_from_y_m(self, track: int, frame: int) -> float | None:
        """Where they stood before they could jump: a jump serve lands well inside the court.

        DE: Wo sie vor einem Sprung standen: ein Sprungaufschlag landet weit im Feld.
        """
        first, last = (round(s * self._fps) for s in RUN_UP_S)
        lo = np.searchsorted(self._frames, frame - first, "left")
        rows = slice(int(lo), int(np.searchsorted(self._frames, frame - last, "right")))
        feet = self._feet[rows][self._tracks[rows] == track]
        return float(np.median(self._court.to_court(feet)[:, 1])) if len(feet) else None


# People further from the ball than this many body heights are not looked at.
# DE: Personen weiter vom Ball weg als so viele Körperhöhen werden nicht betrachtet.
NEAR_GAP = 0.6
# Where a server stands: metres behind the end line and beside the court; and how far from the
# ball, in body heights. DE: Wo ein Aufschläger steht: Meter hinter der Grundlinie und neben dem
# Feld; und wie weit vom Ball, in Körperhöhen.
SERVER_BEHIND_M = (-0.5, 8.0)
SERVER_ASIDE_M = 1.0
SERVER_LANDS_M = 2.5  # a jump serve carries them this far into the court while the ball is hit
SERVER_GAP = 0.7
# The run-up of a jump serve begins this long before the hit (first, last).
# DE: So lange vor dem Schlag beginnt der Anlauf eines Sprungaufschlags (von, bis).
RUN_UP_S = (1.2, 0.6)
# Somebody seen no further than this inside the near end line whose feet the picture cuts off
# is taken to stand this far behind it. DE: Wer höchstens so weit innerhalb der nahen Grundlinie
# zu sehen ist und dessen Füße der Bildrand abschneidet, steht wohl so weit dahinter.
CUT_INSIDE_M = 4.0
CUT_BEHIND_M = 0.5


def touches_to_json(touches: Sequence[Touch], ending: Ending | None) -> dict:
    """The result of ``rally_touches`` for a file (floats survive JSON exactly).

    DE: Das Ergebnis von ``rally_touches`` für eine Datei (Floats bleiben exakt erhalten).
    """

    def plain(item) -> dict:
        return {name: _plain(value) for name, value in asdict(item).items()}

    return {
        "touches": [plain(touch) for touch in touches],
        "ending": plain(ending) if ending is not None else None,
    }


def _plain(value):
    if isinstance(value, dict):
        return {name: _plain(inner) for name, inner in value.items()}
    return value.tolist() if isinstance(value, np.ndarray | np.generic) else value


def touches_from_json(data: dict) -> tuple[list[Touch], Ending | None]:
    touches = [
        Touch(
            **{
                **touch,
                "place": np.array(touch["place"]),
                "pixel": np.array(touch["pixel"]),
                "person": Person(**touch["person"]) if touch["person"] else None,
            }
        )
        for touch in data["touches"]
    ]
    return touches, Ending(**data["ending"]) if data["ending"] else None


def rally_touches(
    times_s: np.ndarray,
    pixels: np.ndarray,
    court: Court,
    *,
    width_px: float,
    height_px: float,
    people_at: PeopleAt,
    server_at: ServerAt | None = None,
    params: TouchParams | None = None,
    camera: Camera | None = None,
) -> tuple[list[Touch], Ending | None]:
    """Touches and ending of one rally from the ball sightings around it.

    ``people_at(t, pixel)`` lists the people on the court near a picture point.
    DE: Berührungen und Ende eines Ballwechsels aus den Ballsichtungen um ihn herum.
    """
    params = params or TouchParams()
    camera = camera or camera_from_court(court, width_px, height_px)
    if camera is None or len(times_s) < 2 * params.min_seen:
        return [], None
    # A ball cut by the edge of the picture is seen in the wrong place.
    # DE: Ein vom Bildrand abgeschnittener Ball wird am falschen Ort gesehen.
    edge = params.edge_share * width_px
    whole = ((pixels > edge) & (pixels < [width_px - edge, height_px - edge])).all(axis=1)
    times_s, pixels = times_s[whole], pixels[whole]
    points = CourtMap.of(court).straighten(pixels)
    chains = _chains(times_s, points, camera, width_px, params)
    best: tuple[list[Touch], Ending | None] = ([], None)
    lone_serves = []
    for chain in chains:
        touches, ending, _cost = _read_chain(
            chain, times_s, points, pixels, camera, width_px, people_at, server_at, params
        )
        if len(touches) > len(best[0]):
            best = (touches, ending)
        if len(touches) == 1 and touches[0].kind == SERVE and touches[0].person is not None:
            lone_serves.append(touches[0])
    return _with_serve(*best, lone_serves, params)


def _with_serve(touches, ending, serves, params: TouchParams):
    """Put a serve in front whose flight was not seen (DE: Aufschlag ohne sichtbaren Flug)."""
    if touches and touches[0].kind != SERVE:
        soonest_s, latest_s = params.rules.serve_flight_s
        for serve in serves:
            flown_s = touches[0].t_s - serve.t_s
            if soonest_s <= flown_s <= latest_s and touches[0].side != serve.side:
                if touches[0].kind == DIG:
                    touches[0].kind = RECEPTION
                return [serve, *touches], ending
    return touches, ending


@dataclass
class _Chain:
    """Flights that follow each other, joined at ``nodes`` (times of the turns and ends).

    ``owner`` gives every sighting the index of its flight.
    DE: Aufeinander folgende Flüge, verbunden an ``nodes`` (Zeiten der Wenden und Enden).
    """

    seen: np.ndarray  # indices of the sightings
    owner: np.ndarray
    nodes: np.ndarray


def _chains(times_s, points, camera, width_px, params: TouchParams) -> list[_Chain]:
    flights = find_flights(
        times_s,
        points,
        camera,
        width_px=width_px,
        params=FlightParams(max_gap_s=params.chain_gap_s),
    )
    # Pieces too short for a flight are the ball in somebody's hands or noise at a turn.
    # DE: Zu kurze Stücke sind der Ball in den Händen oder Rauschen an einer Wende.
    good = [f for f in flights if f.last - f.first + 1 >= params.min_seen]
    groups = _believable(good, times_s, points, camera, params)
    out = []
    for group in groups:
        nodes = [times_s[group[0].first]]
        for one, two in zip(group[:-1], group[1:], strict=True):
            nodes.append((times_s[one.last] + times_s[two.first]) / 2)
        nodes.append(times_s[group[-1].last])
        seen = np.concatenate([np.arange(f.first, f.last + 1) for f in group])
        owner = np.concatenate([np.full(f.last - f.first + 1, k) for k, f in enumerate(group)])
        out.append(_Chain(seen, owner, np.asarray(nodes)))
    return out


def _believable(flights, times_s, points, camera, params: TouchParams) -> list[list]:
    """Rows of flights the ball can have made one after the other, longest first.

    A false ball between two flights is left out when the ball cannot have been there and
    back in time.
    DE: Reihen von Flügen, die der Ball nacheinander gemacht haben kann, längste zuerst. Ein
    falscher Ball zwischen zwei Flügen fällt weg, wenn die Zeit für den Weg nicht reicht.
    """
    shown = camera.project([MID_COURT, MID_COURT + [0, 0, 1.0]])
    fastest = params.fastest_mps * float(np.linalg.norm(shown[1] - shown[0]))
    out = []
    left = list(flights)
    while left:
        size = np.array([f.last - f.first - 3 for f in left], dtype=float)
        total, before = size.copy(), np.full(len(left), -1)
        for k, flight in enumerate(left):
            for j in range(k):
                gap_s = times_s[flight.first] - times_s[left[j].last]
                jump = np.linalg.norm(points[flight.first] - points[left[j].last])
                if gap_s > params.chain_gap_s or jump > fastest * (gap_s + 0.03) + 25:
                    continue
                # Time without the ball speaks against a join, but only a little.
                # DE: Zeit ohne Ball spricht nur wenig gegen eine Verbindung.
                gain = total[j] - 4.0 * gap_s
                if gain > 0 and gain + size[k] > total[k]:
                    total[k], before[k] = gain + size[k], j
        k = int(np.argmax(total))
        row = []
        while k >= 0:
            row.append(k)
            k = before[k]
        out.append([left[k] for k in reversed(row)])
        begin, end = left[row[-1]].first, left[row[0]].last
        left = [f for f in left if f.last < begin or f.first > end]
    return out


def _fit_chain(
    chain: _Chain,
    times_s,
    points,
    camera,
    width_px,
    params: TouchParams,
    at_floor: dict,
    grounded: Sequence[int] = (),
    served: tuple[int, int] | None = None,
) -> tuple[np.ndarray, float]:
    """Places of all nodes (n, 3): every flight starts where the one before ended.

    ``at_floor``: node → known floor position of the person who touched the ball there.
    ``served``: a node and the half behind whose end line the ball was served there.
    DE: Orte aller Knoten: jeder Flug beginnt, wo der vorige endete. ``at_floor``: Knoten →
    Bodenposition der Person, die den Ball dort berührte. ``served``: Knoten und die Hälfte,
    hinter deren Grundlinie dort aufgeschlagen wurde.
    """
    n = len(chain.nodes)
    noise = params.noise_px * width_px / 1920.0
    t = times_s[chain.seen]
    t0, t1 = chain.nodes[chain.owner], chain.nodes[chain.owner + 1]
    share = np.where(t1 > t0, (t - t0) / np.maximum(t1 - t0, 1e-6), 0.0)
    rise = -0.5 * GRAVITY_MPS2 * (t - t0) * (t - t1)

    prior = np.tile(1.0 / np.square([4.0, 7.0, 1.6]), (n, 1))
    mean = np.tile([MID_COURT[0], MID_COURT[1], 2.0], (n, 1))
    for node, (x_m, y_m) in at_floor.items():
        away = float(np.hypot(x_m - camera.centre[0], y_m - camera.centre[1]))
        prior[node, :2] = 1.0 / (params.person_sigma_m + 0.05 * away) ** 2
        mean[node, :2] = (x_m, y_m)
    for node in grounded:
        prior[node] = 1.0 / np.square([5.0, 9.0, 0.05])
        mean[node] = (MID_COURT[0], MID_COURT[1], BALL_RADIUS_M)
    if served is not None:
        node, side = served
        line_m = COURT_LENGTH_M + params.served_behind_m if side else -params.served_behind_m
        prior[node] = 1.0 / np.square(params.served_sigma_m)
        mean[node] = (MID_COURT[0], line_m, params.served_z_m)
        if node:
            # What came before was the toss, out of the same hands.
            # DE: Davor lag der Aufwurf, aus denselben Händen.
            prior[node - 1] = 1.0 / np.square(params.tossed_sigma_m)
            mean[node - 1] = (MID_COURT[0], line_m, params.tossed_z_m)

    # The picture says little about the depth of a short flight; a ball rarely flies faster
    # than this along the floor. DE: Das Bild sagt wenig über die Tiefe eines kurzen Flugs;
    # schneller als so fliegt ein Ball waagerecht selten.
    calm = np.zeros((3 * n, 3 * n))
    for k, dt in enumerate(np.maximum(np.diff(chain.nodes), 0.05)):
        w = 1.0 / (params.speed_sigma_mps * dt) ** 2
        for a_, b_ in ((3 * k, 3 * k + 3), (3 * k + 1, 3 * k + 4)):
            calm[a_, a_] += w
            calm[b_, b_] += w
            calm[a_, b_] -= w
            calm[b_, a_] -= w

    places = mean.copy()
    weight = np.ones(len(t))
    for _ in range(5):
        ball = (1 - share)[:, None] * places[chain.owner] + share[:, None] * places[chain.owner + 1]
        ball[:, 2] += rise
        depth = np.maximum(camera.depth(ball), 2.0)
        a, b = sighting_rows(camera, points[chain.seen], noise, depth)
        # A wrong sighting must not bend the flight. DE: Fehlsichtungen verbiegen nichts.
        error = np.linalg.norm(np.einsum("nij,nj->ni", a, ball) - b, axis=1)
        weight = 1.0 / np.maximum(1.0, error / 2.0)
        target = b - a[:, :, 2] * rise[:, None]
        # Each sighting speaks about the two nodes of its flight only.
        # DE: Jede Sichtung betrifft nur die zwei Knoten ihres Flugs.
        rows = np.concatenate([a * (1 - share)[:, None, None], a * share[:, None, None]], axis=2)
        heavy = rows * weight[:, None, None]
        square = np.einsum("nri,nrj->nij", heavy, rows)
        toward = np.einsum("nri,nr->ni", heavy, target)
        normal = np.diag(prior.ravel()) + calm
        right = (prior * mean).ravel()
        for k in range(n - 1):
            block, mine = slice(3 * k, 3 * k + 6), chain.owner == k
            normal[block, block] += square[mine].sum(axis=0)
            right[block] += toward[mine].sum(axis=0)
        places = np.linalg.solve(normal, right).reshape(n, 3)
    ends = np.concatenate([places[chain.owner], places[chain.owner + 1]], axis=1)
    left = np.linalg.norm(np.einsum("nri,ni->nr", rows, ends) - target, axis=1)
    cost = np.minimum(left**2, 16.0).sum() + (prior * (places - mean) ** 2).sum()
    cost += places.ravel() @ calm @ places.ravel()
    return places, float(cost)


def _gap(person: Person) -> float:
    return person.gap


def _speeds(chain: _Chain, places: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Velocity after and before every node (NaN at the open ends).

    DE: Geschwindigkeit nach und vor jedem Knoten (NaN an den offenen Enden).
    """
    dt = np.maximum(np.diff(chain.nodes), 1e-3)
    mean = np.diff(places, axis=0) / dt[:, None]
    after = np.full_like(places, np.nan)
    before = np.full_like(places, np.nan)
    after[:-1] = mean
    after[:-1, 2] += 0.5 * GRAVITY_MPS2 * dt
    before[1:] = mean
    before[1:, 2] -= 0.5 * GRAVITY_MPS2 * dt
    return after, before


def _without(chain: _Chain, node: int) -> _Chain:
    """The chain with the two flights around ``node`` made one (DE: Knoten entfernen)."""
    owner = np.where(chain.owner >= node, chain.owner - 1, chain.owner)
    return _Chain(chain.seen, owner, np.delete(chain.nodes, node))


def _without_flight(chain: _Chain, flight: int) -> _Chain:
    """The chain without one flight and its sightings (DE: ohne einen Flug)."""
    keep = chain.owner != flight
    owner = np.where(chain.owner > flight, chain.owner - 1, chain.owner)[keep]
    nodes = chain.nodes
    if flight == 0:
        nodes = nodes[1:]
    elif flight == len(nodes) - 2:
        nodes = nodes[:-1]
    else:
        middle = (nodes[flight] + nodes[flight + 1]) / 2
        nodes = np.concatenate([nodes[:flight], [middle], nodes[flight + 2 :]])
    return _Chain(chain.seen[keep], owner, nodes)


def _joined(chain: _Chain, flight: int) -> _Chain:
    """Without one flight, the flights around it being one and the same.

    A lamp seen while the ball was above the picture (DE: ohne einen Flug, dessen Nachbarn ein
    einziger Flug sind, etwa eine Lampe, während der Ball über dem Bild war).
    """
    return _without(_without_flight(chain, flight), flight)


@dataclass
class _Solved:
    chain: _Chain
    around: dict[int, list[Person]]
    places: np.ndarray
    cost: float


def _read_chain(
    chain, times_s, points, pixels, camera, width_px, people_at, server_at, params
) -> tuple[list[Touch], Ending | None, float]:
    known: dict[tuple, list[Person]] = {}

    def picture(chain: _Chain, node: int) -> np.ndarray:
        """Where the ball was seen closest in time to a node."""
        k = np.argmin(np.abs(times_s[chain.seen] - chain.nodes[node]))
        return pixels[chain.seen[k]]

    def fit(chain: _Chain, floor: dict, grounded: Sequence[int] = (), served=None):
        return _fit_chain(chain, times_s, points, camera, width_px, params, floor, grounded, served)

    def solve(chain: _Chain) -> _Solved:
        around = {}
        for k, t in enumerate(chain.nodes):
            pixel = picture(chain, k)
            key = (float(t), float(pixel[0]), float(pixel[1]))
            if key not in known:
                known[key] = people_at(t, pixel)
            around[k] = known[key]
        places, cost = fit(chain, _nearest(around, params))
        return _Solved(chain, around, places, cost)

    # Turns that nobody and no floor can explain are no touches, unless the ball clearly
    # turned there: then somebody touched it whom the camera did not see.
    # DE: Wenden, die weder Person noch Boden erklären, sind keine Berührungen, außer der Ball
    # dreht dort deutlich: dann sah die Kamera die Person nicht.
    now = solve(chain)
    while True:
        chain = now.chain
        near = _nearest(now.around, params)
        n = len(chain.nodes)
        tries = [
            (_without(chain, k), params.turn_cost)
            for k in range(1, n - 1)
            if k not in near and now.places[k, 2] > 0.6
        ]
        # A false ball for a moment bends all flights around it: better without it.
        # DE: Ein kurzer falscher Ball verbiegt alle Flüge um ihn herum: besser ohne ihn.
        seen = np.bincount(chain.owner, minlength=n - 1)
        for k in range(n - 1 if n > 2 else 0):
            if seen[k] > params.max_false:
                continue
            false = -params.unseen_cost * seen[k]
            tries.append((_without_flight(chain, k), false))
            if 0 < k < n - 2:
                tries.append((_joined(chain, k), false + params.turn_cost))
        solved = [(solve(shorter), allowed) for shorter, allowed in tries]
        if not solved:
            break
        best, allowed = min(solved, key=lambda item: item[0].cost - item[1])
        if best.cost > now.cost + allowed:
            break
        now = best

    chain, around = now.chain, now.around
    n = len(chain.nodes)
    floor = _nearest(around, params)
    reading: Reading | None = None
    servers = [_servers(chain, k, picture, server_at, params) for k in range(n)]
    for _ in range(2):
        held, cost = fit(chain, floor)
        contacts = []
        for k in range(n):
            others = {node: spot for node, spot in floor.items() if node != k}
            free, free_cost = fit(chain, others)
            # Seen from behind the court the depth of a ball is nearly free: ask how well each
            # end line fits instead of trusting one number.
            # DE: Von hinten gesehen ist die Tiefe des Balls fast frei: fragen, wie gut jede
            # Grundlinie passt, statt einer Zahl zu trauen.
            served = []
            for side in (0, 1):
                # Somebody of the server's team near the ball right after must not hold it back.
                # DE: Mitspieler nahe am Ball gleich danach dürfen ihn nicht festhalten.
                rest = {
                    node: spot
                    for node, spot in others.items()
                    if not k < node <= k + 2 or int(spot[1] >= NET_Y_M) != side
                }
                fair_cost = free_cost if len(rest) == len(others) else fit(chain, rest)[1]
                spots, cost_there = fit(chain, rest, (), (k, side))
                served.append((spots, cost_there - fair_cost))
            # Over the first false turn after it, too (DE: auch über eine falsche Wende hinweg).
            far = int(np.searchsorted(chain.nodes, chain.nodes[k] + params.over_turn_s))
            far = min(far, n - 1)
            flown_s = chain.nodes[far] - chain.nodes[k] if far > k else np.nan
            away_mps = [(spots[far, 1] - spots[k, 1]) / flown_s for spots, _cost in served]
            turned = fit(_without(chain, k), {})[1] - cost if 0 < k < n - 1 else 0.0
            leaves = _speeds(chain, free)[0][k]
            # On the floor here; and maybe a second time at the next turn, as a dead ball does.
            # DE: Hier am Boden; vielleicht bei der nächsten Wende noch einmal, wie ein toter Ball.
            options = []
            for down in ([k], [k, k + 1])[: 2 if k < n - 1 else 1]:
                spots = {node: spot for node, spot in others.items() if node not in down}
                places, down_cost = fit(chain, spots, down)
                v_out, v_in = _speeds(chain, places)
                options.append(
                    Contact(
                        t_s=float(chain.nodes[k]),
                        place=free[k],
                        people=around[k],
                        floor_cost=down_cost - cost,
                        held_y_m=float(held[k, 1]),
                        speed_in=v_in[k],
                        speed_out=v_out[k],
                        leaves=leaves,
                        weight=_clearness(turned, params),
                        served_cost=(served[0][1], served[1][1]),
                        served_mps=(away_mps[0], -away_mps[1]),
                        servers=servers[k],
                    )
                )
            contacts.append(min(options, key=lambda c: floor_reading(c, params.rules)))
        reading = read_rally(contacts, params.rules)
        floor = {
            c.contact: (c.person.x_m, c.person.y_m) for c in reading.plays if c.person is not None
        }
    # The rally is over on the floor; what the ball does later must not bend the last flights.
    # DE: Am Boden ist der Ballwechsel vorbei; späteres darf die letzten Flüge nicht verbiegen.
    grounded = [] if reading.floor is None else [reading.floor]
    if grounded:
        keep = chain.owner < grounded[0]
        chain = _Chain(chain.seen[keep], chain.owner[keep], chain.nodes[: grounded[0] + 1])
    places, _cost = fit(chain, floor, grounded)
    after, before = _speeds(chain, places)
    if grounded:
        places[-1] = _landing(chain, places[-1], before[-1], times_s, points, camera)
    touches = []
    for play in reading.plays:
        k = play.contact
        out = after[k] if np.isfinite(after[k, 0]) else np.zeros(3)
        touches.append(
            Touch(
                t_s=float(chain.nodes[k]) + play.delay_s,
                place=places[k],
                pixel=picture(chain, k),
                person=play.person,
                side=play.side,
                role=play.role,
                speed_mps=float(np.linalg.norm(out)),
                confidence=play.confidence,
                time_sure=bool(play.delay_s >= 0),
            )
        )
    ending = _ending(chain, places, after, touches, bool(grounded), params)
    return _name_touches(touches, ending, params), ending, reading.cost


def _servers(chain, node: int, picture, server_at: ServerAt | None, params: TouchParams):
    """Who would have served from each half, seen at the hit or else at the toss before it.

    DE: Wer von jeder Hälfte aufgeschlagen hätte, beim Schlag oder sonst beim Aufwurf gesehen.
    """
    if server_at is None:
        return (None, None)
    hit_s = float(chain.nodes[node])
    looks = [j for j in (node, node - 1) if j >= 0 and hit_s - chain.nodes[j] <= params.toss_s]
    return tuple(
        next(
            (
                person
                for j in looks
                if (person := server_at(float(chain.nodes[j]), picture(chain, j), side, hit_s))
            ),
            None,
        )
        for side in (0, 1)
    )


def _clearness(turned: float, params: TouchParams) -> float:
    """0.4 for a turn hardly needed to explain the sightings, up to 1.6 for a sharp one.

    DE: 0,4 für eine kaum nötige Wende, bis 1,6 für eine deutliche.
    """
    return float(np.clip(0.4 + 0.2 * np.log2(max(turned, 1.0) / params.turn_cost), 0.4, 1.6))


def _nearest(around: dict[int, list[Person]], params: TouchParams) -> dict:
    """Node → place of the person closest to the ball there, if within reach.

    DE: Knoten → Ort der Person, die dem Ball dort am nächsten ist, wenn in Reichweite.
    """
    out = {}
    for node, people in around.items():
        near = [p for p in people if p.gap <= params.reach]
        if near:
            person = min(near, key=_gap)
            out[node] = (person.x_m, person.y_m)
    return out


def _court_status(x_m: float, y_m: float, params: TouchParams) -> str | None:
    outside = max(-x_m, x_m - COURT_WIDTH_M, -y_m, y_m - COURT_LENGTH_M)
    if outside <= params.in_margin_m:
        return "in"
    return "out" if outside >= params.out_margin_m else None


def _landing(chain, place, speed, times_s, points, camera) -> np.ndarray:
    """The place on the floor from the sighting closest to it.

    There the height is known, so one sighting says more than the flight as a whole.
    DE: Der Ort am Boden aus der nächstgelegenen Sichtung: dort ist die Höhe bekannt, also sagt
    sie mehr als der ganze Flug.
    """
    k = chain.seen[np.argmin(np.abs(times_s[chain.seen] - chain.nodes[-1]))]
    ahead_s = chain.nodes[-1] - times_s[k]
    if abs(ahead_s) > 0.06:
        return place
    height_m = max(BALL_RADIUS_M - speed[2] * ahead_s, BALL_RADIUS_M)
    exact = camera.at_height(points[k], height_m) + speed * ahead_s
    # A false sighting must not carry it away. DE: Eine Fehlsichtung darf ihn nicht verschieben.
    if np.linalg.norm(exact[:2] - place[:2]) > 2.0:
        return place
    return np.array([exact[0], exact[1], BALL_RADIUS_M])


def _ending(chain, places, after, touches, seen: bool, params: TouchParams) -> Ending | None:
    """Where the ball came down after the last touch (DE: wo der Ball aufkam)."""
    if not touches:
        return None
    last = touches[-1]
    if seen:
        return _judge(chain.nodes[-1], places[-1], last, True, params)
    # Lost before the floor: follow the last flight down.
    # DE: Vor dem Boden verloren: dem letzten Flug nach unten folgen.
    if chain.nodes[-1] - last.t_s < 0.1:
        return None
    dt = chain.nodes[-1] - chain.nodes[-2]
    speed = after[-2] - [0, 0, GRAVITY_MPS2 * dt]
    height = max(places[-1, 2] - BALL_RADIUS_M, 0.0)
    fall_s = (speed[2] + np.sqrt(speed[2] ** 2 + 2 * GRAVITY_MPS2 * height)) / GRAVITY_MPS2
    if fall_s > params.fall_s:
        return None
    return _judge(chain.nodes[-1] + fall_s, places[-1] + speed * fall_s, last, False, params)


def _judge(t_s, place, last: Touch, seen: bool, params) -> Ending:
    status = _court_status(place[0], place[1], params)
    winner = None
    if status == "in" and abs(place[1] - NET_Y_M) < params.net_margin_m:
        # Under the net the depth does not say which side it was.
        # DE: Unter dem Netz sagt die Tiefe nicht, welche Seite es war.
        return Ending(status, float(t_s), float(place[0]), float(place[1]), None, False)
    if status == "in":
        winner = 1 - int(place[1] >= NET_Y_M)
    elif status == "out":
        winner = 1 - last.side
    return Ending(status, float(t_s), float(place[0]), float(place[1]), winner, seen)


def _name_touches(touches: list[Touch], ending: Ending | None, params) -> list[Touch]:
    """Give every touch its name by the rules of the game.

    DE: Jeder Berührung nach den Spielregeln ihren Namen geben.
    """
    count = 0
    for k, touch in enumerate(touches):
        prev = touches[k - 1] if k else None
        if touch.role in ("serve", "block"):
            touch.kind = SERVE if touch.role == "serve" else BLOCK
            count = 0
            continue
        came_over = prev is None or prev.side != touch.side
        count = 1 if came_over or prev.role == "block" else count + 1
        following = touches[k + 1] if k + 1 < len(touches) else None
        if following is not None:
            goes_over = following.side != touch.side
        else:
            goes_over = ending is not None and int(ending.y_m >= NET_Y_M) != touch.side
        blocked = goes_over and following is not None and following.role == "block"
        from_net = abs((touch.person.y_m if touch.person else touch.place[1]) - NET_Y_M)
        high = touch.place[2] >= params.high_m
        if blocked or (goes_over and high and (count > 1 or from_net <= 3.5)):
            # The speed of a ball blocked at once cannot be seen; nobody blocks a tip like that.
            # DE: Das Tempo eines sofort geblockten Balls sieht man nicht; er gilt als Angriff.
            hard = touch.speed_mps >= params.attack_mps
            at_once = blocked and following.t_s - touch.t_s < params.unseen_speed_s
            touch.kind = ATTACK if hard or at_once else TIP
        elif touch.speed_mps >= 1.5 * params.attack_mps and high and count > 1:
            touch.kind = ATTACK
        elif count == 1:
            touch.kind = RECEPTION if prev is not None and prev.kind == SERVE else DIG
        elif goes_over:
            touch.kind = OVER
        else:
            touch.kind = SET
    if ending is not None and touches:
        last = touches[-1]
        if ending.result == "out" and last.kind == BLOCK:
            ending.result = "block_out"
        elif ending.result == "out" and last.kind in (RECEPTION, DIG, SET):
            ending.result = "touch_out"
        elif (
            ending.result == "in"
            and last.kind in (SERVE, ATTACK, TIP, OVER)
            and int(ending.y_m >= NET_Y_M) == last.side
        ):
            ending.result = "net"
    return touches


# COCO: elbows and wrists, then shoulders for a ball on the chest or the head.
# DE: COCO: Ellbogen und Handgelenke, dann Schultern und Nase.
ARMS = (7, 8, 9, 10)
HEAD = (0, 5, 6)


def ball_gap(pixel: np.ndarray, boxes: np.ndarray, kp: np.ndarray | None) -> np.ndarray:
    """Distance from the ball to the arms (or head) of every person, in body heights.

    The hands reach beyond the wrists, so the forearm is drawn out by half its length.
    DE: Abstand vom Ball zu Armen (oder Kopf) jeder Person, in Körperhöhen. Die Hände reichen
    über die Handgelenke hinaus, daher wird der Unterarm um die Hälfte verlängert.
    """
    boxes = np.asarray(boxes, dtype=np.float64)
    height = np.maximum(boxes[:, 3] - boxes[:, 1], 1.0)
    # Without a skeleton: the upper half of the box. DE: Ohne Skelett: obere Boxhälfte.
    low = boxes[:, 1] + 0.5 * height
    dx = np.maximum(np.maximum(boxes[:, 0] - pixel[0], pixel[0] - boxes[:, 2]), 0)
    dy = np.maximum(np.maximum(boxes[:, 1] - pixel[1], pixel[1] - low), 0)
    boxed = np.hypot(dx, dy) + 0.2 * height
    if kp is None:
        return boxed / height
    out = np.full(len(boxes), np.inf)
    points = np.asarray(kp, dtype=np.float64).reshape(-1, NUM_KEYPOINTS, 3)
    for elbow, wrist in ((7, 9), (8, 10)):
        ok = (points[:, elbow, 2] >= KP_MIN_CONF) & (points[:, wrist, 2] >= KP_MIN_CONF)
        a = points[:, elbow, :2]
        b = a + 1.5 * (points[:, wrist, :2] - a)
        along = b - a
        share = ((pixel - a) * along).sum(axis=1) / np.maximum((along**2).sum(axis=1), 1e-6)
        nearest = a + np.clip(share, 0, 1)[:, None] * along
        out = np.where(ok, np.minimum(out, np.linalg.norm(nearest - pixel, axis=1)), out)
    for joint in (*ARMS, *HEAD):
        ok = points[:, joint, 2] >= KP_MIN_CONF
        out = np.where(
            ok, np.minimum(out, np.linalg.norm(points[:, joint, :2] - pixel, axis=1)), out
        )
    arms = (points[:, ARMS, 2] >= KP_MIN_CONF).any(axis=1)
    return np.where(arms, out, np.minimum(out, boxed)) / height
