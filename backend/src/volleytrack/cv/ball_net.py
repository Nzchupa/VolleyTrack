"""Ball detector that looks at nine frames at once instead of a single picture (D53).

A volleyball in flight is a grey smear of a few pixels; a head, a shoe or a lamp looks the
same in a still picture. Over nine frames only the ball moves like a ball. The network is
VballNetGridV3 by Alexander Sigatchov (MIT, see ``assets/ball/NOTICE.md``), rebuilt here in
PyTorch so it runs and trains with what the ``gpu`` extra already installs.
DE: Ballerkennung aus neun Frames statt aus einem Bild (D53). Ein fliegender Ball ist ein
grauer Fleck; Kopf, Schuh oder Lampe sehen im Standbild gleich aus. Über neun Frames bewegt
sich nur der Ball wie ein Ball. Netz: VballNetGridV3 (MIT), hier in PyTorch nachgebaut.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import torch
from torch import nn

from volleytrack.cv.detect import Detections

CLIP = 9  # frames per look
INPUT_W, INPUT_H = 1024, 576
CELL = 16  # pixels of the input per grid cell
WEIGHTS = Path(__file__).resolve().parents[1] / "assets" / "ball" / "ballnet.npz"

# Limits of the log radius, from the original network.
# DE: Grenzen des logarithmierten Radius, aus dem Originalnetz.
_LOG_RADIUS = (-7.664907932281494, -3.0597376823425293)
# (index in ``features``, channels in, channels out); a pool sits at 5, 8 and 11.
_BLOCKS = [
    (3, 24, 64), (4, 64, 64), (6, 64, 128), (7, 128, 128), (9, 128, 256), (10, 256, 256),
    (12, 256, 256), (13, 256, 256), (14, 256, 256), (15, 256, 512), (16, 512, 512),
    (17, 512, 512),
]  # fmt: skip


def _block(inside: int, outside: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv2d(inside, inside, 3, padding=1, groups=inside, bias=False),
        nn.Conv2d(inside, outside, 1),
        nn.ReLU(inplace=True),
    )


class BallNet(nn.Module):
    """Nine grey frames ``(B, 9, H, W)`` in 0..1 → raw grid ``(B, 9, 4, H/16, W/16)``.

    The four planes are ball-in-cell, x and y inside the cell (all before the sigmoid) and
    the log of the radius as a fraction of the picture width.
    DE: Neun graue Frames → Raster mit Ball-in-Zelle, x, y (vor dem Sigmoid) und log. Radius.
    """

    def __init__(self) -> None:
        super().__init__()
        layers: dict[int, nn.Module] = {0: nn.Conv2d(CLIP, 24, 3, stride=2, padding=1)}
        layers[2] = nn.ReLU(inplace=True)
        layers |= {k: _block(inside, outside) for k, inside, outside in _BLOCKS}
        layers |= {k: nn.MaxPool2d(2) for k in (5, 8, 11)}
        self.features = nn.Sequential(*(layers[k] for k in sorted(layers)))
        self.head = nn.Conv2d(512, 3 * CLIP, 3, padding=1)
        self.radius = nn.Conv2d(512, CLIP, 3, padding=1)

    def forward(self, clips: torch.Tensor) -> torch.Tensor:
        x = self.features(clips)
        grid = self.head(x).unflatten(1, (CLIP, 3))
        radius = self.radius(x).unflatten(1, (CLIP, 1)).clamp(*_LOG_RADIUS)
        return torch.cat([grid, radius], dim=2)


def load_ball_net(path: Path | None = None) -> BallNet:
    net = BallNet()
    with np.load(path or WEIGHTS) as stored:
        state = {name: torch.from_numpy(stored[name].astype(np.float32)) for name in stored.files}
    net.load_state_dict(state)
    return net.eval()


def save_ball_net(net: BallNet, path: Path) -> None:
    """Weights in half precision, 2.4 MB (DE: Gewichte in halber Genauigkeit)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    arrays = {k: v.detach().cpu().numpy().astype(np.float16) for k, v in net.state_dict().items()}
    np.savez_compressed(path, **arrays)


def to_input(frame: np.ndarray) -> np.ndarray:
    """One BGR frame as the network sees it: grey, 1024 x 576."""
    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.resize(grey, (INPUT_W, INPUT_H), interpolation=cv2.INTER_AREA)


def clip_starts(frames: int) -> list[int]:
    """First frames of the clips that cover ``frames`` frames, the last one moved back to fit.

    DE: Erste Frames der Clips, die ``frames`` Frames abdecken; der letzte rückt zurück.
    """
    last = frames - CLIP
    if last <= 0:
        return [0]
    return [*range(0, last, CLIP), last]


def decode_grid(
    grid: np.ndarray, width: int, height: int, *, conf: float, max_candidates: int
) -> np.ndarray:
    """One frame's grid ``(4, rows, cols)`` after the activations → boxes ``(N, 5)`` in pixels.

    A cell counts when no neighbour is surer, so a ball on a cell border is found once.
    DE: Raster eines Frames → Boxen in Pixeln. Eine Zelle zählt, wenn kein Nachbar sicherer ist.
    """
    sure = grid[0]
    peak = (sure >= conf) & (sure >= cv2.dilate(sure, np.ones((3, 3), np.uint8)))
    rows, cols = np.nonzero(peak)
    order = np.argsort(-sure[rows, cols])[:max_candidates]
    rows, cols = rows[order], cols[order]
    x = (cols + grid[1, rows, cols]) / sure.shape[1] * width
    y = (rows + grid[2, rows, cols]) / sure.shape[0] * height
    r = grid[3, rows, cols] * width
    boxes = np.stack([x - r, y - r, x + r, y + r, sure[rows, cols]], axis=1)
    return boxes.astype(np.float32)


class SequenceBallDetector:
    """The nine-frame network behind the ``Detector`` protocol.

    The frames of one call must follow each other in the video, best a multiple of nine.
    Overlapping clips were tried and found no more balls.
    DE: Das Neun-Frame-Netz hinter dem ``Detector``-Protokoll. Die Frames eines Aufrufs müssen
    aufeinander folgen, am besten ein Vielfaches von neun. Überlappende Clips brachten nichts.
    """

    def __init__(
        self,
        weights: Path | None = None,
        *,
        conf: float = 0.2,
        max_candidates: int = 10,
        device: str | None = None,
    ) -> None:
        self._device = torch.device(device or ("cuda:0" if torch.cuda.is_available() else "cpu"))
        self._half = self._device.type == "cuda"
        net = load_ball_net(weights).to(self._device)
        self._net = net.half() if self._half else net
        self._conf = conf
        self._max_candidates = max_candidates

    @torch.inference_mode()
    def detect(self, frames: list[np.ndarray]) -> list[Detections]:
        if not frames:
            return []
        height, width = frames[0].shape[:2]
        grey = [to_input(frame) for frame in frames]
        grey += [grey[-1]] * (CLIP - len(grey))
        starts = clip_starts(len(grey))
        stack = torch.from_numpy(np.stack(grey)).to(self._device)
        clips = torch.stack([stack[s : s + CLIP] for s in starts])
        raw = self._net((clips.half() if self._half else clips.float()) / 255).float()
        grids = torch.cat([raw[:, :, :3].sigmoid(), raw[:, :, 3:].exp()], dim=2)

        by_frame: dict[int, np.ndarray] = {}
        for start, grid in zip(starts, grids.cpu().numpy(), strict=True):
            by_frame |= {start + k: planes for k, planes in enumerate(grid)}
        return [
            Detections(
                boxes=decode_grid(
                    by_frame[k], width, height, conf=self._conf, max_candidates=self._max_candidates
                )
            )
            for k in range(len(frames))
        ]
