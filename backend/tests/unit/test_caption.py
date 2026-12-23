"""Text panel of exported videos (DE: Textfeld exportierter Videos)."""

from __future__ import annotations

import numpy as np
from PIL import ImageFont

from volleytrack.cv.caption import BOLD, REGULAR, caption_panel, stamp, wrap


def test_every_ukrainian_letter_is_in_the_fonts() -> None:
    for path in (REGULAR, BOLD):
        font = ImageFont.truetype(path, 40)
        missing = bytes(font.getmask("\uffff"))
        for char in "абвгґдеєжзиіїйклмнопрстуфхцчшщьюяАБВГҐДЕЄЖЗИІЇЙ'’№·–—…":
            assert bytes(font.getmask(char)) != missing, char


def test_lines_fit_and_no_word_is_lost() -> None:
    font = ImageFont.truetype(REGULAR, 20)
    text = "Блок на лінії спізнюється, дивимось на крок " + "ї" * 60 + "\nдругий рядок"
    lines = wrap(text, font, 200)
    assert all(font.getlength(line) <= 200 for line in lines)
    assert "".join(lines).replace(" ", "") == text.replace(" ", "").replace("\n", "")
    assert lines[-1].endswith("рядок")


def test_panel_stays_in_the_picture() -> None:
    for width, height in ((1280, 720), (360, 640), (320, 240)):
        frame = np.full((height, width, 3), 200, dtype=np.uint8)
        panel = caption_panel(["Розіграш 1 · Сет 1 · 0:0", "довга нотатка " * 40], width, height)
        stamp(frame, panel)
        dark = np.argwhere((frame < 190).all(axis=2))
        assert dark[:, 0].min() > height / 2 and dark[:, 1].max() < width
        assert (frame > 230).any()  # letters (DE: Buchstaben)
    assert caption_panel([], 1280, 720) is None
    assert caption_panel(["", ""], 1280, 720) is None
