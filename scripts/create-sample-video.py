#!/usr/bin/env python3
"""Generate a synthetic volleyball sample video (moving rectangles on a court).

Draws a simple court (floor + boundary + net + attack lines) and a few moving
coloured "players" (rectangles), then encodes to H.264 MP4 via ffmpeg. Pure stdlib
+ ffmpeg — no GPU, no network, no third-party packages.

Used by pipeline tests (FakeDetector end-to-end); see CLAUDE.md §10.

DE: Erzeugt ein synthetisches Volleyball-Testvideo (bewegte Rechtecke auf einem
Spielfeld) und kodiert es mit ffmpeg zu H.264 MP4.
"""

from __future__ import annotations

import argparse
import math
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

BG = (20, 24, 20)  # dark green background
FLOOR = (46, 82, 56)  # court floor
LINE = (240, 240, 240)  # court lines
TEAM_A = (210, 84, 60)  # orange-red players
TEAM_B = (88, 156, 235)  # blue players


def fill_rect(
    buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, int, int]
) -> None:
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(w, x1), min(h, y1)
    for y in range(y0, y1):
        row = y * w * 3
        for x in range(x0, x1):
            i = row + x * 3
            buf[i], buf[i + 1], buf[i + 2] = rgb


def hline(buf: bytearray, w: int, h: int, x0: int, x1: int, y: int, thickness: int, rgb) -> None:
    fill_rect(buf, w, h, x0, y - thickness // 2, x1, y + thickness - thickness // 2, rgb)


def vline(buf: bytearray, w: int, h: int, x: int, y0: int, y1: int, thickness: int, rgb) -> None:
    fill_rect(buf, w, h, x - thickness // 2, y0, x + thickness - thickness // 2, y1, rgb)


def draw_court(buf: bytearray, w: int, h: int, cx0: int, cy0: int, cx1: int, cy1: int) -> None:
    fill_rect(buf, w, h, cx0, cy0, cx1, cy1, FLOOR)
    # boundary
    vline(buf, w, h, cx0, cy0, cy1, 4, LINE)
    vline(buf, w, h, cx1, cy0, cy1, 4, LINE)
    hline(buf, w, h, cx0, cx1, cy0, 4, LINE)
    hline(buf, w, h, cx0, cx1, cy1, 4, LINE)
    # net across the middle, attack lines 1/3 from each end
    mid = (cy0 + cy1) // 2
    hline(buf, w, h, cx0, cx1, mid, 4, LINE)
    hline(buf, w, h, cx0, cx1, cy0 + (cy1 - cy0) // 3, 2, LINE)
    hline(buf, w, h, cx0, cx1, cy1 - (cy1 - cy0) // 3, 2, LINE)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a synthetic volleyball sample video.")
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--fps", type=int, default=25)
    parser.add_argument("--duration", type=float, default=10.0)
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "data" / "samples" / "sample.mp4")
    args = parser.parse_args()

    w, h = args.width, args.height
    total_frames = int(args.duration * args.fps)

    # Court rect with 8% margin.
    cx0, cy0 = int(w * 0.08), int(h * 0.08)
    cx1, cy1 = int(w * 0.92), int(h * 0.92)

    # Six players (two teams of three), oscillating around a home position.
    player_w, player_h = 28, 60
    players = [
        {"x": cx0 + 60, "y": cy0 + 60, "color": TEAM_A, "phase": 0.0, "amp": 24},
        {"x": (cx0 + cx1) // 2, "y": cy0 + 50, "color": TEAM_A, "phase": 1.3, "amp": 28},
        {"x": cx1 - 90, "y": cy0 + 70, "color": TEAM_A, "phase": 2.1, "amp": 22},
        {"x": cx0 + 60, "y": cy1 - 120, "color": TEAM_B, "phase": 0.7, "amp": 26},
        {"x": (cx0 + cx1) // 2, "y": cy1 - 110, "color": TEAM_B, "phase": 1.9, "amp": 30},
        {"x": cx1 - 90, "y": cy1 - 130, "color": TEAM_B, "phase": 2.8, "amp": 24},
    ]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{w}x{h}",
        "-r",
        str(args.fps),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-movflags",
        "+faststart",
        str(args.out),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    try:
        for frame in range(total_frames):
            buf = bytearray(w * h * 3)
            fill_rect(buf, w, h, 0, 0, w, h, BG)
            draw_court(buf, w, h, cx0, cy0, cx1, cy1)
            t = frame / args.fps
            for p in players:
                x = p["x"] + int(p["amp"] * math.sin(2 * math.pi * 0.3 * t + p["phase"]))
                y = p["y"] + int(p["amp"] * 0.5 * math.cos(2 * math.pi * 0.4 * t + p["phase"]))
                fill_rect(buf, w, h, x, y, x + player_w, y + player_h, p["color"])
            assert proc.stdin is not None
            proc.stdin.write(bytes(buf))
    finally:
        assert proc.stdin is not None
        proc.stdin.close()
        proc.wait()

    if proc.returncode != 0:
        print(f"ffmpeg failed with exit code {proc.returncode}", file=sys.stderr)
        return 1

    print(f"wrote {args.out} ({total_frames} frames @ {args.fps} fps, {w}x{h})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
