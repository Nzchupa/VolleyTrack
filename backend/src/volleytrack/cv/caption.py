"""Text panel for exported videos, in any language (OpenCV's own font has only Latin letters).

DE: Textfeld für exportierte Videos in jeder Sprache (OpenCVs Schrift kennt nur Latein).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONTS_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
REGULAR, BOLD = FONTS_DIR / "Roboto-Regular.ttf", FONTS_DIR / "Roboto-Bold.ttf"
MAX_TEXT_LINES = 4


def wrap(text: str, font: ImageFont.FreeTypeFont, width: float) -> list[str]:
    """Break ``text`` into lines not wider than ``width``; very long words are cut.

    DE: ``text`` in Zeilen bis ``width`` umbrechen; sehr lange Wörter werden getrennt.
    """
    lines: list[str] = []
    for paragraph in text.splitlines():
        line = ""
        for word in paragraph.split():
            if font.getlength(f"{line} {word}".strip()) <= width:
                line = f"{line} {word}".strip()
                continue
            if line:
                lines.append(line)
            while font.getlength(word) > width and len(word) > 1:
                cut = next(
                    i for i in range(len(word) - 1, 0, -1)
                    if i == 1 or font.getlength(word[:i]) <= width
                )  # fmt: skip
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        if line:
            lines.append(line)
    return lines


def caption_panel(caption: Sequence[str], frame_w: int, frame_h: int) -> np.ndarray | None:
    """BGRA panel: the first entry as a bold heading, the others as text below it.

    DE: BGRA-Feld: der erste Eintrag als fette Überschrift, die übrigen als Text darunter.
    """
    heading, texts = (caption[0], caption[1:]) if caption else ("", [])
    size = max(12, round(frame_h * 0.036))
    bold, regular = ImageFont.truetype(BOLD, size), ImageFont.truetype(REGULAR, size)
    pad = round(size * 0.6)
    width = frame_w * (0.6 if frame_w > frame_h else 0.92) - 2 * pad
    body = [line for text in texts for line in wrap(text, regular, width)]
    if len(body) > MAX_TEXT_LINES:
        body = body[:MAX_TEXT_LINES]
        body[-1] = body[-1].rstrip(" .,") + "…"
    lines = [(line, bold) for line in wrap(heading, bold, width)[:1]]
    lines += [(line, regular) for line in body]
    if not lines:
        return None
    step = round(size * 1.3)
    panel_w = min(frame_w, round(max(font.getlength(line) for line, font in lines)) + 2 * pad)
    panel_h = step * len(lines) + pad
    image = Image.new("RGBA", (panel_w, panel_h), (0, 0, 0, 170))
    draw = ImageDraw.Draw(image)
    for i, (line, font) in enumerate(lines):
        draw.text((pad, pad // 2 + i * step), line, font=font, fill=(255, 255, 255, 255))
    return np.asarray(image)[:, :, [2, 1, 0, 3]].copy()


def stamp(frame: np.ndarray, panel: np.ndarray) -> None:
    """Blend the panel into the lower left corner, in place.

    DE: Das Feld links unten einblenden, direkt im Bild.
    """
    margin = max(4, round(frame.shape[0] * 0.03))
    height, width = min(panel.shape[0], frame.shape[0]), min(panel.shape[1], frame.shape[1])
    y = max(0, frame.shape[0] - margin - height)
    x = max(0, min(margin, frame.shape[1] - width))
    part = panel[:height, :width]
    alpha = part[:, :, 3:].astype(np.uint16)
    area = frame[y : y + height, x : x + width]
    mixed = (part[:, :, :3] * alpha + area * (255 - alpha) + 127) // 255
    area[:] = mixed.astype(np.uint8)
