"""Reads jersey numbers from crops of a player's torso (SPEC §5.5a, D52).

The network is PARSeq (``cv/parseq.py``), a general text reader, used as published without
training on the owner's videos. The weights are downloaded once and checked by their hash.
DE: Liest Rückennummern aus Torso-Ausschnitten. Netz: PARSeq (``cv/parseq.py``), unverändert
übernommen, ohne Training auf den Videos des Besitzers. Gewichte werden einmal geladen und
geprüft.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

PARSEQ_URL = "https://github.com/baudm/parseq/releases/download/v1.0.0/parseq-bb5792a6.pt"
PARSEQ_SHA256 = "bb5792a68e367476abca029cbf8699abc805f3d3dc7e57aae45c8ec4f7b7cd00"

# Input of the published weights (height, width).
# DE: Eingabe der veröffentlichten Gewichte (Höhe, Breite).
INPUT_HW = (32, 128)
# Token numbers: 0 ends the text, 1–10 are the digits 0–9, then letters and signs.
# DE: Token-Nummern: 0 beendet den Text, 1–10 sind die Ziffern 0–9, dann Buchstaben, Zeichen.
END = 0
FIRST_DIGIT, LAST_DIGIT = 1, 10
CHARACTERS = 94
BEGIN = CHARACTERS + 1
MAX_DIGITS = 2


def number_of(tokens: list[int], chances: list[float]) -> tuple[int, float] | None:
    """Jersey number 1–99 and its probability; None for letters, longer text or "0…".

    DE: Rückennummer 1–99 und ihre Wahrscheinlichkeit; None bei Buchstaben, längerem Text
    oder führender Null.
    """
    if END not in tokens:
        return None
    length = tokens.index(END)
    digits = tokens[:length]
    if not digits or digits[0] == FIRST_DIGIT:
        return None
    if any(not FIRST_DIGIT <= token <= LAST_DIGIT for token in digits):
        return None
    number = int("".join(str(token - FIRST_DIGIT) for token in digits))
    return number, float(np.prod(chances[: length + 1]))


# Parts of the torso picture that are read (top, bottom, left, right). PARSeq reads one line of
# text, and above and below a number there is often a name or a sponsor; kits have the number
# at different heights. On 400 labelled torsos of 4 clips two parts gave 217 sure readings
# with 2 wrong ones, the whole torso 64 (D52).
# DE: Gelesene Teile des Rumpfbilds (oben, unten, links, rechts). PARSeq liest eine Textzeile;
# über und unter der Nummer stehen oft Name oder Sponsor, und die Nummer sitzt je Trikot
# verschieden hoch. Auf 400 Rümpfen gaben zwei Teile 217 sichere Lesungen, der ganze Rumpf 64.
PARTS = ((0.05, 0.5, 0.05, 0.95), (0.2, 0.7, 0.1, 0.9))
PART_MIN = 0.3
# A two-digit number read this often, compared with one of its digits, is the real one.
# DE: So oft im Vergleich zu einer ihrer Ziffern gelesen, ist die zweistellige Nummer echt.
WHOLE_SHARE = 0.2


def combine(readings: list[tuple[int, float] | None]) -> tuple[int, float] | None:
    """One number from the parts of a torso; parts that disagree lower the probability.

    DE: Eine Nummer aus den Teilen eines Rumpfs; Widerspruch senkt die Wahrscheinlichkeit.
    """
    total: dict[int, float] = {}
    best: dict[int, float] = {}
    for number, chance in (r for r in readings if r is not None and r[1] > PART_MIN):
        total[number] = total.get(number, 0.0) + chance
        best[number] = max(best.get(number, 0.0), chance)
    if not total:
        return None
    number = max(total, key=lambda n: (total[n], -n))
    return number, best[number] * total[number] / sum(total.values())


def part_of(one: int, other: int) -> bool:
    """True when ``one`` is a single digit of the two-digit number ``other``.

    Half hidden or turned away, a 17 is read as 7. That says nothing against 17.
    DE: Wahr, wenn ``one`` eine Ziffer der zweistelligen Zahl ``other`` ist. Halb verdeckt
    wird aus der 17 eine 7; das spricht nicht gegen die 17.
    """
    return 0 < one < 10 <= other and one in divmod(other, 10)


def contradict(one: int, other: int) -> bool:
    return one != other and not part_of(one, other) and not part_of(other, one)


def best_number(votes: dict[int, float]) -> tuple[int, float, float]:
    """(number, evidence, share of all evidence); number 0 when none was read.

    A two-digit number also gets the votes for its digits, if it was read often enough
    itself: a real 7 is now and then read as 17, too.
    DE: (Nummer, Beleg, Anteil am ganzen Beleg). Eine zweistellige Nummer bekommt auch die
    Stimmen ihrer Ziffern, wenn sie selbst oft genug gelesen wurde.
    """
    if not votes:
        return 0, 0.0, 0.0
    support = {
        number: chance
        + sum(
            v for digit, v in votes.items() if part_of(digit, number) and chance >= WHOLE_SHARE * v
        )
        for number, chance in votes.items()
    }
    number = max(support, key=lambda n: (support[n], n))
    return number, votes[number], support[number] / sum(votes.values())


class NumberReader:
    """Reads the numbers on a batch of BGR torso crops, on the GPU when there is one.

    DE: Liest die Nummern auf einem Stapel von BGR-Torso-Ausschnitten, wenn möglich auf der GPU.
    """

    def __init__(self, weights: str, *, batch: int = 64) -> None:
        # Imported here: the module must load without the ``gpu`` extra (CI, web server).
        # DE: Erst hier importiert: das Modul muss ohne das Extra ``gpu`` laden.
        import torch

        from volleytrack.cv.parseq import NumberNet

        self._device = "cuda" if torch.cuda.is_available() else "cpu"
        net = NumberNet()
        net.load_state_dict(torch.load(weights, map_location="cpu", weights_only=True))
        self._net = net.eval().to(self._device)
        self._batch = batch

    def read(self, crops: list[np.ndarray]) -> list[tuple[int, float] | None]:
        images = []
        for crop in crops:
            height, width = crop.shape[:2]
            for top, bottom, left, right in PARTS:
                part = crop[
                    int(top * height) : math.ceil(bottom * height),
                    int(left * width) : math.ceil(right * width),
                ]
                images.append(
                    cv2.resize(part, (INPUT_HW[1], INPUT_HW[0]), interpolation=cv2.INTER_CUBIC)
                )
        found = self._read_lines(images)
        return [combine(found[k : k + len(PARTS)]) for k in range(0, len(found), len(PARTS))]

    def _read_lines(self, images: list[np.ndarray]) -> list[tuple[int, float] | None]:
        import torch

        out: list[tuple[int, float] | None] = []
        for k in range(0, len(images), self._batch):
            stack = np.stack(images[k : k + self._batch])[..., ::-1].transpose(0, 3, 1, 2)
            batch = torch.from_numpy(np.ascontiguousarray(stack)).to(self._device).float()
            half = torch.autocast(self._device, torch.float16, enabled=self._device == "cuda")
            with torch.inference_mode(), half:
                tokens, chances = self._net(batch / 127.5 - 1.0)
            out += [number_of(t, c) for t, c in zip(tokens.tolist(), chances.tolist(), strict=True)]
        return out
