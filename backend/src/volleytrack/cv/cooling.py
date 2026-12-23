"""Pauses for a hot laptop GPU: stop between batches until the card has cooled down.

DE: Pausen für eine heiße Laptop-GPU: zwischen Batches warten, bis die Karte abkühlt.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

# Not on PATH in every WSL shell (DE: nicht in jeder WSL-Shell im PATH).
_WSL_NVIDIA_SMI = "/usr/lib/wsl/lib/nvidia-smi"


def query_gpu(*fields: str) -> list[float | None]:
    """Values of ``nvidia-smi`` fields for the first GPU; None for what it cannot tell.

    DE: Werte von ``nvidia-smi``-Feldern der ersten GPU; None, wenn nicht verfügbar.
    """
    tool = shutil.which("nvidia-smi") or _WSL_NVIDIA_SMI
    if not Path(tool).exists():
        return [None] * len(fields)
    try:
        output = subprocess.run(
            [tool, f"--query-gpu={','.join(fields)}", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return [None] * len(fields)
    cells = output.splitlines()[0].split(",") if output.strip() else []
    values: list[float | None] = []
    for k in range(len(fields)):
        try:
            values.append(float(cells[k]))
        except (IndexError, ValueError):
            values.append(None)  # "[N/A]"
    return values


def gpu_temperature_c() -> float | None:
    return query_gpu("temperature.gpu")[0]


class GpuCooler:
    """Waits when the GPU reaches ``pause_c`` until it is down to ``resume_c``.

    One wait lasts at most ``max_pause_s``: in a hot room, or with a game running, the card
    may never get cool enough and the job must still finish.
    DE: Wartet ab ``pause_c``, bis ``resume_c`` erreicht ist, höchstens ``max_pause_s``: in
    einem heißen Raum würde die Karte sonst nie kühl genug und der Job nie fertig.
    """

    def __init__(
        self,
        pause_c: float,
        resume_c: float,
        *,
        on_wait: Callable[[float], None] | None = None,
        read_temperature: Callable[[], float | None] = gpu_temperature_c,
        check_every_s: float = 10.0,
        poll_s: float = 5.0,
        max_pause_s: float = 180.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._pause_c = pause_c
        self._resume_c = min(resume_c, pause_c)
        self._on_wait = on_wait
        self._read = read_temperature
        self._check_every_s = check_every_s
        self._poll_s = poll_s
        self._max_pause_s = max_pause_s
        self._clock = clock
        self._sleep = sleep
        self._next_check = clock()
        self.paused_s = 0.0
        self.pauses = 0

    def __call__(self) -> None:
        """Call between batches; ``on_wait(temperature)`` may raise to stop the job."""
        if self._pause_c <= 0 or self._clock() < self._next_check:
            return
        temperature = self._read()
        started = self._clock()
        if temperature is not None and temperature >= self._pause_c:
            self.pauses += 1
            while (
                temperature is not None
                and temperature > self._resume_c
                and self._clock() - started < self._max_pause_s
            ):
                if self._on_wait is not None:
                    self._on_wait(temperature)
                self._sleep(self._poll_s)
                temperature = self._read()
            self.paused_s += self._clock() - started
        self._next_check = self._clock() + self._check_every_s
