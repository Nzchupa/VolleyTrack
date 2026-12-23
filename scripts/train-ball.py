"""Train the ball network on videos of your own hall, without labelling by hand (D53).

Usage (from backend/; the teacher models come from a clone of
https://github.com/asigatchov/fast-volleyball-tracking-inference, MIT):
    uv run --extra gpu --with onnxruntime python ../scripts/train-ball.py \
        ~/fast-volleyball-tracking-inference/models ~/ball-work clip1.mp4 clip2.mp4 ...

Four published networks look at every clip. Where at least two of them see a ball at the same
spot and the spots form a flight, the frame becomes a training example; places where they
disagree are left out. Places where only the start weights see a ball (hands, shoes, a
scoreboard) become examples of "no ball", so breaks between rallies are worth filming, too.
The bundled network then learns from these examples. Clips of about a
minute with rallies are best; keep one clip out and compare the old and new weights on it.
The result is ``<work>/ball.npz``: put its path into ``BALL_MODEL`` in ``.env``.
Nothing leaves the computer.
DE: Das Ballnetz auf Videos der eigenen Halle trainieren, ohne Handlabels. Vier veröffentlichte
Netze sehen jeden Clip an. Wo mindestens zwei am selben Ort einen Ball sehen und die Orte einen
Flug bilden, entsteht ein Trainingsbeispiel; strittige Stellen bleiben außen vor. Wo nur die
Startgewichte einen Ball sehen (Hände, Schuhe, Anzeigetafel), entsteht ein Beispiel für „kein
Ball".
"""

from __future__ import annotations

import argparse
import json
import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from volleytrack.cv.ball import build_ball_track
from volleytrack.cv.ball_net import (
    CELL,
    CLIP,
    INPUT_H,
    INPUT_W,
    BallNet,
    load_ball_net,
    save_ball_net,
)

# name → (file, input size, colour); all give a grid of ball-in-cell, x, y per frame.
# DE: Name → (Datei, Eingabegröße, Farbe); alle liefern ein Raster je Frame.
TEACHERS = {
    "ravel11": ("RAVEL-VB-011-9f.onnx", (1024, 576), False),
    "ravel12": ("RAVEL-VB-012-9f.onnx", (640, 360), True),
    "grid2": ("VballNetGridV2b_seq9_grayscale_20260909_001145.onnx", (768, 432), False),
    "grid3": ("VballNetGridV3_seq9_grayscale_20260908_225156.onnx", (1024, 576), False),
}
WIDTH, HEIGHT = 1920, 1080  # the scale labels are compared in, whatever the video has
SAME_SPOT_PX = 20
CROP_W, CROP_H = 640, 384  # training on crops costs a third of whole pictures
MAX_FPS = 30  # the proxy never has more

Peak = tuple[float, float, float]  # x, y (0..1), confidence


@dataclass
class LabelledClip:
    grey: np.ndarray  # (N, 576, 1024) uint8
    ball: np.ndarray  # (N, 2) x, y in 0..1; NaN = no sure label
    unsure: list[list[tuple[float, float, int]]]  # per frame: x, y, radius in cells
    mistaken: list[tuple[int, float, float]]  # frame, x, y: only the start weights see a ball


def read_clip(path: Path) -> tuple[np.ndarray, np.ndarray, float]:
    """Grey network frames, small colour frames and the frame rate after thinning to ≤ 30."""
    video = cv2.VideoCapture(str(path))
    fps = video.get(cv2.CAP_PROP_FPS)
    if not video.isOpened() or fps <= 0:
        raise SystemExit(f"cannot open {path}")
    step = max(1, round(fps / MAX_FPS))
    grey, colour, index = [], [], 0
    while video.grab():
        if index % step == 0:
            _, frame = video.retrieve()
            picture = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            grey.append(cv2.resize(picture, (INPUT_W, INPUT_H), interpolation=cv2.INTER_AREA))
            small = cv2.resize(frame, TEACHERS["ravel12"][1], interpolation=cv2.INTER_AREA)
            colour.append(small[:, :, ::-1])
        index += 1
    if len(grey) < CLIP:
        raise SystemExit(f"{path} is too short")
    return np.stack(grey), np.stack(colour), fps / step


def peaks(grid: np.ndarray, conf: float = 0.1) -> list[Peak]:
    sure = grid[0]
    rows, cols = np.nonzero((sure > conf) & (sure == cv2.dilate(sure, np.ones((3, 3)))))
    height, width = sure.shape
    return [
        (float((c + grid[1, r, c]) / width), float((r + grid[2, r, c]) / height), float(sure[r, c]))
        for r, c in zip(rows, cols, strict=True)
    ]


def ask_teachers(models: Path, grey: np.ndarray, colour: np.ndarray) -> list[dict[str, list[Peak]]]:
    """Per frame: teacher → balls it sees (DE: je Frame: Netz → gesehene Bälle)."""
    import onnxruntime as ort

    seen: list[dict[str, list[Peak]]] = [{} for _ in grey]
    for name, (file, size, in_colour) in TEACHERS.items():
        session = ort.InferenceSession(str(models / file), providers=["CPUExecutionProvider"])
        ravel = name.startswith("ravel")
        for first in range(0, len(grey), CLIP):
            first = min(first, len(grey) - CLIP)
            frames = (colour if in_colour else grey)[first : first + CLIP]
            if frames.shape[2:0:-1] != size:
                frames = [cv2.resize(f, size, interpolation=cv2.INTER_AREA) for f in frames]
            clip = np.stack(frames).astype(np.float32) / 255
            if in_colour:
                clip = clip.transpose(0, 3, 1, 2)
            elif ravel:
                clip = clip[:, None]
            wanted = ["ball_grid"] if ravel else None
            out = session.run(wanted, {session.get_inputs()[0].name: clip[None]})[0][0]
            for k, grid in enumerate(out.reshape(CLIP, -1, *out.shape[-2:])):
                seen[first + k][name] = peaks(grid)
    return seen


def ask_student(net: BallNet, grey: np.ndarray) -> list[list[Peak]]:
    """Per frame: balls the start weights see (DE: je Frame: Bälle der Startgewichte)."""
    seen: list[list[Peak]] = [[] for _ in grey]
    with torch.no_grad():
        for first in range(0, len(grey), CLIP):
            first = min(first, len(grey) - CLIP)
            clip = torch.from_numpy(np.asarray(grey[first : first + CLIP], np.float32) / 255)
            grids = net(clip[None].to(next(net.parameters()).device))[0].sigmoid().cpu().numpy()
            for k, grid in enumerate(grids):
                seen[first + k] = peaks(grid, conf=0.15)
    return seen


def spots(seen: dict[str, list[Peak]], conf: float = 0.15) -> list[tuple[float, float, int, float]]:
    """Places several teachers may agree on: x, y (1920 px scale), votes, mean confidence."""
    groups: list[tuple[float, float, dict[str, float]]] = []
    for name, found in seen.items():
        for x, y, sure in found:
            if sure < conf:
                continue
            x_px, y_px = x * WIDTH, y * HEIGHT
            for gx, gy, votes in groups:
                if np.hypot(gx - x_px, gy - y_px) < SAME_SPOT_PX:
                    votes[name] = max(sure, votes.get(name, 0.0))
                    break
            else:
                groups.append((x_px, y_px, {name: sure}))
    return [(x, y, len(v), sum(v.values()) / len(TEACHERS)) for x, y, v in groups]


def label(
    grey: np.ndarray,
    seen: list[dict[str, list[Peak]]],
    student: list[list[Peak]],
    fps: float,
) -> LabelledClip:
    everything = [spots(frame) for frame in seen]
    agreed = [[s for s in found if s[2] >= 2] for found in everything]
    rows = [
        {"frame_idx": k, "t_s": k / fps, "conf": conf}
        | {"x1": x - 10, "y1": y - 10, "x2": x + 10, "y2": y + 10}
        for k, found in enumerate(agreed)
        for x, y, _, conf in found
    ]
    track = {r["frame_idx"]: r for r in build_ball_track(rows, fps=fps, width_px=WIDTH)}
    ball = np.full((len(grey), 2), np.nan)
    unsure: list[list[tuple[float, float, int]]] = [[] for _ in grey]
    for k, found in enumerate(agreed):
        point, best = track.get(k), None
        if point is not None:
            near = [
                s
                for s in found
                if np.hypot(s[0] - point["x_px"], s[1] - point["y_px"]) < 1.5 * SAME_SPOT_PX
                and ((s[2] >= 3 and s[3] >= 0.3) or s[3] >= 0.42)
            ]
            if near:
                best = max(near, key=lambda s: s[2:])
                ball[k] = best[0] / WIDTH, best[1] / HEIGHT
            else:
                unsure[k].append((point["x_px"] / WIDTH, point["y_px"] / HEIGHT, 3))
        unsure[k] += [(s[0] / WIDTH, s[1] / HEIGHT, 1) for s in found if s is not best]

    mistaken = []
    for k, found in enumerate(student):
        for x, y, _ in found:
            x_px, y_px = x * WIDTH, y * HEIGHT
            teachers = [s for s in everything[k] if np.hypot(s[0] - x_px, s[1] - y_px) < 30]
            if any(s[2] >= 2 for s in teachers):
                continue
            # One fairly sure teacher or a flight close by: may be the ball, say nothing.
            # DE: Ein recht sicheres Netz oder ein Flug in der Nähe: vielleicht doch der Ball.
            maybe = any(s[3] * len(TEACHERS) >= 0.3 for s in teachers) or any(
                np.hypot(track[j]["x_px"] - x_px, track[j]["y_px"] - y_px) < 60 + 25 * abs(j - k)
                for j in range(k - 10, k + 11)
                if j in track
            )
            if maybe:
                unsure[k].append((x, y, 1))
            else:
                mistaken.append((k, x, y))
    return LabelledClip(grey, ball, unsure, mistaken)


def example(clips: list[LabelledClip]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A random zoomed, mirrored, brighter or darker crop: frames, targets, weights.

    DE: Zufälliger Ausschnitt (Zoom, Spiegelung, Helligkeit): Frames, Ziele, Gewichte.
    """
    clip, kind = random.choice(clips), random.random()
    mistake = random.choice(clip.mistaken) if kind < 0.25 and clip.mistaken else None
    for _ in range(30):
        first = random.randrange(len(clip.grey) - CLIP + 1)
        if mistake is not None:
            first = min(max(0, mistake[0] - random.randrange(CLIP)), len(clip.grey) - CLIP)
        known = ~np.isnan(clip.ball[first : first + CLIP, 0])
        if mistake or known.sum() >= 4 or random.random() < (0.15 if kind < 0.8 else 1):
            break
    zoom, mirror = random.uniform(0.68, 1.45), random.random() < 0.5
    width, height = INPUT_W * zoom, INPUT_H * zoom
    balls = clip.ball[first : first + CLIP][known]
    if mistake or (len(balls) and random.random() < 0.85):
        x, y = mistake[1:] if mistake else random.choice(list(balls))
        left = x * width - random.uniform(0.1, 0.9) * CROP_W
        top = y * height - random.uniform(0.1, 0.9) * CROP_H
    else:
        left, top = random.uniform(0, width - CROP_W), random.uniform(0, height - CROP_H)
    left = min(max(left, 0), width - CROP_W)
    top = min(max(top, 0), height - CROP_H)
    move = np.array([[zoom, 0, -left], [0, zoom, -top]], np.float32)
    gain, offset = random.uniform(0.7, 1.35), random.uniform(-20, 20)
    frames = np.stack(
        [
            cv2.warpAffine(np.asarray(f), move, (CROP_W, CROP_H))
            for f in clip.grey[first : first + CLIP]
        ]
    )
    frames = np.clip(frames.astype(np.float32) * gain + offset, 0, 255) / 255
    if mirror:
        frames = frames[:, :, ::-1]

    cols, rows = CROP_W // CELL, CROP_H // CELL
    target = np.zeros((CLIP, 3, rows, cols), np.float32)
    weight = np.ones((CLIP, rows, cols), np.float32)

    def to_cells(x: float, y: float) -> tuple[float, float]:
        cx = (x * width - left) / CELL
        return (cols - cx if mirror else cx), (y * height - top) / CELL

    for k in range(CLIP):
        for x, y, radius in clip.unsure[first + k]:
            cx, cy = (int(np.floor(v)) for v in to_cells(x, y))
            weight[
                k,
                max(0, cy - radius) : max(0, cy + radius + 1),
                max(0, cx - radius) : max(0, cx + radius + 1),
            ] = 0
        if not np.isnan(clip.ball[first + k, 0]):
            cx, cy = to_cells(*clip.ball[first + k])
            if 0 <= cx < cols and 0 <= cy < rows:
                target[k, :, int(cy), int(cx)] = 1, cx % 1, cy % 1
                weight[k, int(cy), int(cx)] = 1
    return frames.copy(), target, weight


def train(
    clips: list[LabelledClip], out: Path, *, start: Path | None, steps: int, batch: int, lr: float
) -> None:
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    net = load_ball_net(start).to(device).train()
    net.radius.requires_grad_(False)  # the teachers' labels say nothing about the size
    optimizer = torch.optim.AdamW(
        [p for p in net.parameters() if p.requires_grad], lr=lr, weight_decay=1e-4
    )
    # The running mean of the weights is steadier than the last step.
    # DE: Der laufende Mittelwert der Gewichte ist ruhiger als der letzte Schritt.
    mean = {name: value.clone() for name, value in net.state_dict().items()}

    def make_batch() -> list[torch.Tensor]:
        parts = zip(*(example(clips) for _ in range(batch)), strict=True)
        return [torch.from_numpy(np.stack(part)) for part in parts]

    with ThreadPoolExecutor(1) as pool:
        upcoming = pool.submit(make_batch)
        for step in range(steps):
            frames, target, weight = (t.to(device) for t in upcoming.result())
            upcoming = pool.submit(make_batch)
            for group in optimizer.param_groups:
                warmup = min(1.0, (step + 1) / 50)
                group["lr"] = lr * warmup * (0.5 + 0.5 * np.cos(np.pi * step / steps))
            grid = net(frames)
            is_ball, sure = target[:, :, 0], grid[:, :, 0].sigmoid()
            balls = is_ball.sum().clamp(min=1)
            entropy = F.binary_cross_entropy_with_logits(grid[:, :, 0], is_ball, reduction="none")
            focus = torch.where(is_ball > 0, (1 - sure) ** 2, sure**2)
            found = (entropy * focus * weight).sum() / balls
            offset = (grid[:, :, 1:3].sigmoid() - target[:, :, 1:]).abs().sum(2)
            loss = found + (offset * is_ball).sum() / balls
            optimizer.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            optimizer.step()
            keep = min(0.995, (step + 1) / (step + 10))
            for name, value in net.state_dict().items():
                mean[name].mul_(keep).add_(value, alpha=1 - keep)
            if (step + 1) % 50 == 0:
                print(f"step {step + 1}/{steps}, loss {loss.item():.3f}", flush=True)
    result = BallNet()
    result.load_state_dict(mean)
    save_ball_net(result, out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("teachers", type=Path, help="folder with the four .onnx files")
    parser.add_argument("work", type=Path, help="folder for labels and the result")
    parser.add_argument("clips", type=Path, nargs="+", help="videos with rallies")
    parser.add_argument("--start", type=Path, help="start weights (default: the bundled ones)")
    parser.add_argument("--steps", type=int, default=1500)
    parser.add_argument("--batch", type=int, default=6)
    parser.add_argument("--lr", type=float, default=3e-4)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    random.seed(0)
    torch.manual_seed(0)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    student = load_ball_net(args.start).to(device).eval()
    labelled = []
    for path in args.clips:
        grey_file = args.work / f"{path.stem}.npy"
        seen_file = args.work / f"{path.stem}.json"
        if not seen_file.exists():
            grey, colour, fps = read_clip(path)
            np.save(grey_file, grey)
            seen_file.write_text(
                json.dumps({"fps": fps, "seen": ask_teachers(args.teachers, grey, colour)})
            )
        stored = json.loads(seen_file.read_text())
        # Read from disk while training: a minute of video is 1 GB.
        # DE: Beim Training von der Platte gelesen: eine Minute Video ist 1 GB.
        grey = np.load(grey_file, mmap_mode="r")
        clip = label(grey, stored["seen"], ask_student(student, grey), stored["fps"])
        labelled.append(clip)
        print(f"{path.name}: {int((~np.isnan(clip.ball[:, 0])).sum())} of {len(clip.grey)} frames")
    out = args.work / "ball.npz"
    train(labelled, out, start=args.start, steps=args.steps, batch=args.batch, lr=args.lr)
    print(f"saved {out}")


if __name__ == "__main__":
    main()
