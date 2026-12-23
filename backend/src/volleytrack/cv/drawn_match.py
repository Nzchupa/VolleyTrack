"""A drawn volleyball match of which everything is known: who stood where, who scored.

A pinhole camera behind the near end line films two teams of coloured figures, a referee, a
coach, a spare ball and the ball in play. The rallies follow the rules (serve, three touches,
landing, side-out, rotation, side switch between sets). ``PixelDetector`` finds the figures by
their colour in the decoded picture, so the whole path from the uploaded file to the numbers
runs on real pixels, without a model or a GPU. Used by the end-to-end tests and the demo event.
DE: Ein gezeichnetes Volleyballspiel, von dem alles bekannt ist: wer wo stand, wer punktete.
Eine Lochkamera filmt zwei Teams farbiger Figuren, Schiedsrichter, Trainer, einen Ersatzball
und den Spielball. ``PixelDetector`` findet die Figuren über ihre Farbe im decodierten Bild; so
läuft der ganze Weg von der Datei bis zu den Zahlen auf echten Pixeln, ohne Modell und GPU.
Genutzt von den Ende-zu-Ende-Tests und dem Demo-Event.
"""

from __future__ import annotations

import math
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from volleytrack.cv.detect import Detections, fake_keypoints
from volleytrack.cv.geometry import COURT_LINES, COURT_POINTS

FPS = 25
WIDTH, HEIGHT = 1280, 720

COLORS = {  # RGB
    "A": (229, 49, 49),
    "B": (28, 126, 214),
    "staff": (134, 46, 156),
    "ball": (255, 230, 0),
}
HEX = {name: "#{:02X}{:02X}{:02X}".format(*rgb) for name, rgb in COLORS.items()}
FLOOR = (201, 160, 118)
WALL = (96, 100, 104)
OUTLINE = (20, 20, 20)

BODY_M = (0.5, 1.85)  # width, height
BALL_R_M = 0.105
GRAVITY = 9.8

# Zone → place on the near half, facing the net; the far half is turned by 180°.
# DE: Zone → Platz auf der nahen Hälfte; die ferne Hälfte ist um 180° gedreht.
PLACES = {
    1: (7.4, 2.6),
    2: (7.0, 7.4),
    3: (4.2, 7.6),
    4: (1.4, 7.2),
    5: (1.8, 2.4),
    6: (4.7, 1.8),
}
SERVE_PLACE = (7.0, -1.1)
SERVE_BEFORE_S = 1.0  # the server stands behind the line this long before the serve
WALK_S = 2.0
REACH_S = 1.2  # from the own way to the ball, and back again
BREAK_S = 10.0  # landing → next serve
STAFF = ((-2.6, 9.0), (12.2, 13.0))  # referee and coach, off the court
SPARE_BALL = (11.4, 4.0)


def on_half(x_m: float, y_m: float, near: bool) -> tuple[float, float]:
    return (x_m, y_m) if near else (9.0 - x_m, 18.0 - y_m)


class Camera:
    """10 m behind the near end line, looking down along the court.

    DE: 10 m hinter der nahen Grundlinie, Blick das Feld entlang nach unten.
    """

    def __init__(self, height_m: float, tilt_deg: float) -> None:
        tilt = math.radians(tilt_deg)
        right = np.array([1.0, 0.0, 0.0])
        forward = np.array([0.0, math.cos(tilt), -math.sin(tilt)])
        self._rotation = np.stack([right, np.cross(forward, right), forward])
        self._position = np.array([4.5, -10.0, height_m])
        self.focal = 0.75 * WIDTH

    def project(self, x_m: float, y_m: float, z_m: float = 0.0) -> tuple[float, float, float]:
        """Pixel x, y and the pixels per metre at that distance."""
        x, y, depth = self._rotation @ (np.array([x_m, y_m, z_m]) - self._position)
        scale = self.focal / depth
        return WIDTH / 2 + x * scale, HEIGHT / 2 + y * scale, scale


# From the stand nearly every player is seen whole. The low camera sees the horizon, which
# the play search of the preset "eco" needs, but near players hide far ones.
# DE: Von der Tribüne ist fast jeder Spieler ganz zu sehen. Die tiefe Kamera sieht den
# Horizont, den die Spielsuche von "eco" braucht, aber nahe Spieler verdecken ferne.
STAND = Camera(8.0, 24.0)
TRIPOD = Camera(4.2, 8.0)


@dataclass(frozen=True)
class RallyPlan:
    server: str
    winner: str
    out: bool = False  # the loser hits the ball out instead of the winner scoring


@dataclass(frozen=True)
class RallyTruth:
    server: str
    winner: str
    serve_frame: int
    landing_frame: int
    landing_m: tuple[float, float]
    zones: dict[str, dict[int, int]]  # team → zone → number while it was played
    touches: list[tuple[int, str]] = field(default_factory=list)  # frame, team


@dataclass
class Half:
    """One video file: one set, teams on fixed halves (DE: eine Videodatei = ein Satz)."""

    near: str
    zones: dict[str, dict[int, int]]  # team → zone → number, when the set starts
    rallies: list[RallyTruth] = field(default_factory=list)
    # (team, number) → court position per frame, (frames, 2).
    paths: dict[tuple[str, int], np.ndarray] = field(default_factory=dict)
    ball: np.ndarray = field(default_factory=lambda: np.empty((0, 3)))  # NaN: not in play

    @property
    def frames(self) -> int:
        return len(self.ball)

    def distance_m(self, team: str, number: int, first: int = 0, last: int | None = None) -> float:
        path = self.paths[(team, number)][first : None if last is None else last + 1]
        return float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())


def _flight(a: tuple, b: tuple, t_s: float, share: np.ndarray) -> np.ndarray:
    """Free flight from ``a`` to ``b`` (x, y, z) in ``t_s`` seconds."""
    a3, b3 = np.array(a, dtype=float), np.array(b, dtype=float)
    points = a3 + share[:, None] * (b3 - a3)
    points[:, 2] += 0.5 * GRAVITY * t_s**2 * share * (1 - share)
    return points


def _touches(plan: RallyPlan, near: str) -> list[tuple[float, tuple[float, float, float]]]:
    """Contacts of the ball as (seconds after the serve, place); the last one is the floor."""

    def at(team: str, x: float, y: float, z: float) -> tuple[float, float, float]:
        return (*on_half(x, y, team == near), z)

    server, receiver = plan.server, "B" if plan.server == "A" else "A"
    touches = [(0.0, at(server, SERVE_PLACE[0], SERVE_PLACE[1] + 0.3, 2.6))]
    t, side, last = 1.2, receiver, plan.winner
    if plan.out:
        last = "B" if plan.winner == "A" else "A"
    while True:
        touches.append((t, at(side, 4.8, 3.0, 0.8)))
        touches.append((t + 1.1, at(side, 5.2, 7.9, 2.0)))
        touches.append((t + 2.6, at(side, 2.0, 8.0, 2.5)))
        t += 3.3
        # Both sides attack once before the point falls, so a rally has some length.
        # DE: Beide Seiten greifen einmal an, damit ein Ballwechsel Länge hat.
        if side == last and (side == server or t > 5.0):
            break
        side = "B" if side == "A" else "A"
    other = "B" if side == "A" else "A"
    target = (5.5, -1.6) if plan.out else (5.5, 4.4)
    touches.append((t, at(other, *target, BALL_R_M)))
    return touches


def _walk(path: np.ndarray, start: int, end: int, to: tuple[float, float]) -> None:
    """Move from where the player is to ``to`` between two frames, then stay there."""
    share = np.clip((np.arange(len(path)) - start) / max(1, end - start), 0.0, 1.0)[start:]
    path[start:] = path[start] + share[:, None] * (np.array(to) - path[start])


def _run(path: np.ndarray, start: int, end: int, front: bool, near: bool, k: int) -> None:
    """Run in circles during the rally and come back to the own place.

    DE: Während des Ballwechsels im Kreis laufen und zum eigenen Platz zurückkehren.
    """
    radius, seconds = 0.8 + 0.05 * k, (end - start) / FPS
    turns = max(1, round((2.1 + 0.1 * k) * seconds / (2 * math.pi * radius)))
    # Front players run away from the net, back players towards it.
    # DE: Vordere laufen vom Netz weg, hintere zum Netz hin.
    towards = (-1.0 if front else 1.0) * (1.0 if near else -1.0)
    angle = 2 * math.pi * turns * np.linspace(0, 1, end - start + 1) * (-1.0) ** k
    base = path[start].copy()
    path[start : end + 1, 0] = base[0] + radius * np.sin(angle)
    path[start : end + 1, 1] = base[1] + towards * radius * (1 - np.cos(angle))


def _reach(path: np.ndarray, contact: int, spot: tuple[float, float]) -> None:
    """Leave the circle to stand at ``spot`` when the ball arrives, then go back to it.

    DE: Den Kreis verlassen, um beim Eintreffen des Balls an ``spot`` zu stehen, dann zurück.
    """
    ramp = round(REACH_S * FPS)
    share = 0.5 + 0.5 * np.cos(np.pi * np.linspace(-1, 1, 2 * ramp + 1))
    path[contact - ramp : contact + ramp + 1] += share[:, None] * (np.array(spot) - path[contact])


def play(plans: list[RallyPlan], near: str, zones: dict[str, dict[int, int]]) -> Half:
    """Turn the plan of one set into positions and a ball for every frame.

    DE: Den Plan eines Satzes in Positionen und Ball für jeden Frame umsetzen.
    """
    half = Half(near=near, zones={team: dict(z) for team, z in zones.items()})
    touches = [_touches(plan, near) for plan in plans]
    serve_s, serves = 5.0, []
    for contacts in touches:
        serves.append(serve_s)
        serve_s += contacts[-1][0] + BREAK_S
    total = round((serve_s - BREAK_S + 7.0) * FPS)
    half.ball = np.full((total, 3), np.nan)
    now = {team: dict(z) for team, z in zones.items()}
    for team, places in now.items():
        for zone, number in places.items():
            half.paths[(team, number)] = np.tile(
                np.array(on_half(*PLACES[zone], team == near), dtype=float), (total, 1)
            )

    for plan, contacts, start_s in zip(plans, touches, serves, strict=True):
        serve, landing = round(start_s * FPS), round((start_s + contacts[-1][0]) * FPS)
        half.rallies.append(
            RallyTruth(
                plan.server,
                plan.winner,
                serve,
                landing,
                contacts[-1][1][:2],
                zones={team: dict(places) for team, places in now.items()},
                touches=[(serve, plan.server)],
            )  # fmt: skip
        )
        for team, places in now.items():
            for zone, number in places.items():
                path = half.paths[(team, number)]
                begin = serve
                if team == plan.server and zone == 1:
                    ready = serve - round(SERVE_BEFORE_S * FPS)
                    line = on_half(*SERVE_PLACE, team == near)
                    _walk(path, ready - round(WALK_S * FPS), ready, line)
                    begin = serve + round(1.6 * FPS)
                    _walk(path, serve, begin, on_half(*PLACES[1], team == near))
                _run(path, begin, landing, zone in (2, 3, 4), team == near, zone)
        # Back row, setter and wing play the ball, over and over (DE: Annahme, Pass, Angriff).
        for k, (after_s, (x, y, _z)) in enumerate(contacts[1:-1]):
            team = near if y < 9.0 else ("B" if near == "A" else "A")
            frame = serve + round(after_s * FPS)
            _reach(half.paths[(team, now[team][(6, 3, 4)[k % 3]])], frame, (x, y))
            half.rallies[-1].touches.append((frame, team))
        _fly(half.ball, contacts, serve)
        if plan.winner != plan.server:  # side-out: the winner rotates
            old = now[plan.winner]
            now[plan.winner] = {zone: old[zone % 6 + 1] for zone in range(1, 7)}
            for zone, number in now[plan.winner].items():
                _walk(
                    half.paths[(plan.winner, number)],
                    landing + round(3.0 * FPS),
                    landing + round(6.0 * FPS),
                    on_half(*PLACES[zone], plan.winner == near),
                )
    return half


def _fly(ball: np.ndarray, contacts: list, serve: int) -> None:
    x, y, z = contacts[0][1]
    toss = [(-0.9, (x, y, 1.6)), *contacts]
    # Two bounces after the point, then somebody picks the ball up.
    # DE: Nach dem Punkt springt der Ball zweimal, dann hebt ihn jemand auf.
    t, (x, y, z) = contacts[-1]
    direction = np.array(contacts[-1][1][:2]) - np.array(contacts[-2][1][:2])
    direction /= np.linalg.norm(direction)
    for seconds, step_m in ((0.8, 1.2), (0.5, 0.6)):
        t, x, y = t + seconds, x + direction[0] * step_m, y + direction[1] * step_m
        toss.append((t, (x, y, BALL_R_M)))
    for (t0, a), (t1, b) in zip(toss, toss[1:], strict=False):
        first, last = serve + round(t0 * FPS), serve + round(t1 * FPS)
        share = np.linspace(0, 1, last - first + 1)
        ball[first : last + 1] = _flight(a, b, t1 - t0, share)


# Two sets, two files; the teams change sides in between. Team A wins set 1 by 2:1 and the
# second set stands at 1:1. Numbers do not equal zones, so a mix-up shows.
# DE: Zwei Sätze, zwei Dateien, dazwischen Seitenwechsel. A gewinnt Satz 1 mit 2:1, der zweite
# steht 1:1. Nummern sind nie gleich der Zone, damit Verwechslungen auffallen.
LINEUPS = {
    1: {"A": dict(zip(range(1, 7), (7, 11, 3, 14, 9, 5), strict=True)),
        "B": dict(zip(range(1, 7), (21, 8, 17, 4, 12, 10), strict=True))},
    2: {"A": dict(zip(range(1, 7), (11, 3, 14, 9, 5, 7), strict=True)),
        "B": dict(zip(range(1, 7), (10, 21, 8, 17, 4, 12), strict=True))},
}  # fmt: skip


def first_set() -> Half:
    plans = [RallyPlan("A", "A"), RallyPlan("A", "B"), RallyPlan("B", "A", out=True)]
    return play(plans, "A", LINEUPS[1])


def second_set() -> Half:
    return play([RallyPlan("B", "B"), RallyPlan("B", "A")], "B", LINEUPS[2])


# --- drawing ------------------------------------------------------------------------------


def _bgr(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    return rgb[2], rgb[1], rgb[0]


def _background(camera: Camera) -> np.ndarray:
    picture = np.full((HEIGHT, WIDTH, 3), _bgr(WALL), dtype=np.uint8)
    corners = [(-8, -4), (17, -4), (17, 26), (-8, 26)]
    floor = np.array([camera.project(*c)[:2] for c in corners], dtype=np.int32)
    cv2.fillConvexPoly(picture, floor, _bgr(FLOOR))
    for start, end in COURT_LINES:
        a, b = (tuple(round(v) for v in camera.project(*p)[:2]) for p in (start, end))
        cv2.line(picture, a, b, (245, 245, 245), 2, cv2.LINE_AA)
    # Something on the wall, so the camera-motion check has edges to hold on to.
    # DE: Etwas an der Wand, damit die Kamerabewegungs-Prüfung Kanten findet.
    rng = np.random.default_rng(1)
    for _ in range(40):
        x, y = int(rng.integers(0, WIDTH - 60)), int(rng.integers(0, 200))
        grey = int(rng.integers(50, 150))
        size = rng.integers(12, 60, 2)
        cv2.rectangle(picture, (x, y), (x + int(size[0]), y + int(size[1])), (grey,) * 3, -1)
    return picture


def _figure(
    picture: np.ndarray, camera: Camera, x_m: float, y_m: float, color: str, number: int | None
) -> None:
    x, y, scale = camera.project(x_m, y_m)
    top = camera.project(x_m, y_m, BODY_M[1])[1]
    half = BODY_M[0] * scale / 2
    corners = (round(x - half), round(top)), (round(x + half), round(y))
    cv2.rectangle(picture, *corners, _bgr(COLORS[color]), -1)
    cv2.rectangle(picture, *corners, OUTLINE, 2)
    if number is not None:
        # Smaller than the body, so the colour around it stays one patch for the detector.
        # DE: Kleiner als der Körper, damit die Farbe darum ein Fleck für den Detektor bleibt.
        size = half * 2 / 32
        (w, h), _ = cv2.getTextSize(str(number), cv2.FONT_HERSHEY_SIMPLEX, size, 1)
        at = round(x - w / 2), round(top + (y - top) * 0.35 + h / 2)
        cv2.putText(
            picture, str(number), at, cv2.FONT_HERSHEY_SIMPLEX, size, (255, 255, 255), 1,
            cv2.LINE_AA,
        )  # fmt: skip


def _draw_ball(picture: np.ndarray, camera: Camera, place: np.ndarray) -> None:
    x, y, scale = camera.project(*place)
    # Sub-pixel centre: whole pixels would shake the slow part of the flight.
    # DE: Subpixel-Mittelpunkt: ganze Pixel würden den langsamen Teil verwackeln.
    centre = round(x * 16), round(y * 16)
    radius = round(max(4.0, BALL_R_M * scale) * 16)
    cv2.circle(picture, centre, radius, _bgr(COLORS["ball"]), -1, cv2.LINE_AA, 4)


def draw_frame(
    half: Half, frame: int, camera: Camera, background: np.ndarray, *, numbers: bool = False
) -> np.ndarray:
    picture = background.copy()
    figures = [
        (*path[frame], team, number if numbers else None)
        for (team, number), path in half.paths.items()
    ]
    figures += [(*place, "staff", None) for place in STAFF]
    ball = half.ball[frame]
    drawn = False
    for x_m, y_m, color, number in sorted(figures, key=lambda f: -f[1]):  # far to near
        if not drawn and not np.isnan(ball[0]) and ball[1] > y_m:
            _draw_ball(picture, camera, ball)
            drawn = True
        _figure(picture, camera, x_m, y_m, color, number)
    if not drawn and not np.isnan(ball[0]):
        _draw_ball(picture, camera, ball)
    _draw_ball(picture, camera, np.array([*SPARE_BALL, BALL_R_M]))
    return picture


def write_video(
    half: Half,
    path: Path,
    camera: Camera = STAND,
    *,
    numbers: bool = False,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Draw the match as an MP4; ``numbers`` writes the jersey numbers on the figures.

    DE: Das Spiel als MP4 zeichnen; ``numbers`` schreibt die Rückennummern auf die Figuren.
    """
    background = _background(camera)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24",
           "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-", "-c:v", "libx264",
           "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p", str(path)]  # fmt: skip
    process = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert process.stdin is not None
    try:
        for frame in range(half.frames):
            picture = draw_frame(half, frame, camera, background, numbers=numbers)
            process.stdin.write(picture.tobytes())
            if progress is not None:
                progress(frame + 1, half.frames)
        process.stdin.close()
    except BaseException:
        process.kill()
        process.wait()
        raise
    if process.wait() != 0:
        raise RuntimeError("ffmpeg could not write the drawn match")
    return path


def calibration_points(camera: Camera = STAND) -> dict[str, list[float]]:
    """What the owner would click: court points seen by the camera, in pixels."""
    return {
        name: [round(v, 1) for v in camera.project(*place)[:2]]
        for name, place in COURT_POINTS.items()
    }


# --- detection ----------------------------------------------------------------------------


class PixelDetector:
    """Stands in for YOLO: finds the drawn figures (or the ball) by colour.

    Takes the same arguments as the real detectors, so it can replace both.
    DE: Ersetzt YOLO: findet die gezeichneten Figuren (oder den Ball) über die Farbe.
    """

    kinds: tuple[str, ...] = ("A", "B", "staff")
    min_area_px = 60
    border_px = 1
    height_per_width = BODY_M[1] / BODY_M[0]

    def __init__(self, *_args, **_kwargs) -> None:
        pass

    def detect(self, frames: list[np.ndarray]) -> list[Detections]:
        return [self._detect(frame) for frame in frames]

    def _detect(self, frame: np.ndarray) -> Detections:
        boxes = []
        for kind in self.kinds:
            color = np.array(_bgr(COLORS[kind]), dtype=np.int16)
            low, high = np.clip(color - 45, 0, 255), np.clip(color + 45, 0, 255)
            mask = cv2.inRange(frame, low.astype(np.uint8), high.astype(np.uint8))
            _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
            for x, y, w, h, area in stats[1:]:
                if area >= self.min_area_px:
                    b = self.border_px
                    # A pose model guesses hidden legs from the visible body; so does this.
                    # DE: Ein Pose-Modell schätzt verdeckte Beine aus dem Körper; dies auch.
                    x, y, w, h = x - b, y - b, w + 2 * b, h + 2 * b
                    boxes.append((x, y, x + w, y + max(h, w * self.height_per_width), 0.9))
        if not boxes:
            return Detections(boxes=np.empty((0, 5), dtype=np.float32))
        found = np.array(boxes, dtype=np.float32)
        return Detections(boxes=found, keypoints=np.stack([fake_keypoints(b) for b in found]))


class PixelBallDetector(PixelDetector):
    kinds = ("ball",)
    min_area_px = 12
    border_px = 0
    height_per_width = 0.0
