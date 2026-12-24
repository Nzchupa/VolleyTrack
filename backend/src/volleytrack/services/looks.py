"""What tracked people look like: made after tracking, used when tracks become players (D52).

Everything here is a help, never a condition: without a network connection for the first
download, without the ``gpu`` extra or without the video, processing goes on as before and
stitches by time and place only.
DE: Aussehen der verfolgten Personen: nach dem Tracking erzeugt, beim Bilden der Spieler
benutzt. Alles hier ist Hilfe, nie Bedingung: ohne Netz beim ersten Download, ohne das Extra
``gpu`` oder ohne Video läuft die Verarbeitung wie bisher weiter.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path

from volleytrack.core.config import get_settings
from volleytrack.core.storage import Storage
from volleytrack.cv.appearance import (
    Looks,
    TrackLook,
    load_networks,
    look_at_tracks,
    read_looks,
    split_tracks_file,
    summarise,
    write_looks,
)
from volleytrack.cv.edits import EditState
from volleytrack.cv.geometry import Court
from volleytrack.cv.identity import make_tracklets
from volleytrack.cv.postprocess import FilterResult, filter_tracks, foot_points
from volleytrack.cv.recognise import known_players, people_of
from volleytrack.cv.rows import Rows
from volleytrack.db.models import Video
from volleytrack.services import demo as demo_service

logger = logging.getLogger("volleytrack.worker")

LOOKS_FILE = "looks.parquet"
# Shorter pieces are not brought back (DE: kürzere Stücke werden nicht zurückgeholt).
MIN_BACK_S = 1.0


def look_at_people(
    storage: Storage,
    video: Video,
    tracks_path: Path,
    court: Court | None,
    *,
    stop: type[Exception],
    progress: Callable[[int, int], None],
    source: Path | None = None,
) -> tuple[Looks | None, int]:
    """Cut the new tracks in ``tracks_path`` where the person changes.

    Returns the looks (for ``save_looks`` once the tracks are in place; None when the step
    was skipped) and the number of cuts. ``stop`` (job cancelled) is the only exception
    passed on. ``source``: the video the tracks belong to, by default the proxy.
    DE: Die neuen Tracks schneiden, wo die Person wechselt. Liefert das Aussehen (für
    ``save_looks``, sobald die Tracks an ihrem Platz sind) und die Zahl der Schnitte.
    """
    proxy = source or storage.path_for(f"{video.storage_dir}/proxy.mp4")
    if (
        not get_settings().PLAYER_LOOKS
        or demo_service.is_demo(storage, video)
        or not proxy.exists()
    ):
        return None, 0
    fps = video.fps or 25.0
    started = time.monotonic()
    try:
        encoder, reader = load_networks(storage.path_for("models"))
        looks = look_at_tracks(
            proxy,
            tracks_path,
            fps=fps,
            encoder=encoder,
            reader=reader,
            court=court,
            progress_callback=progress,
        )
        if looks is None:
            return None, 0
        cuts = split_tracks_file(tracks_path, looks, fps=fps, court=court)
        logger.info(
            "%d looks at people in %.0f s, %d cuts", len(looks), time.monotonic() - started, cuts
        )
        return looks, cuts
    except stop:
        raise
    except Exception:  # noqa: BLE001 - a help, not a condition
        logger.exception("players are not recognised by looks; stitching by place only")
        return None, 0


def save_looks(storage: Storage, video: Video, looks: Looks | None) -> None:
    """Looks belong to the track numbers of one run: new tracks replace or remove them.

    DE: Das Aussehen gehört zu den Tracknummern eines Laufs: neue Tracks ersetzen es.
    """
    path = storage.path_for(f"{video.storage_dir}/{LOOKS_FILE}")
    if looks is None:
        path.unlink(missing_ok=True)
    else:
        write_looks(looks, path)


def track_looks(storage: Storage, video: Video, state: EditState) -> dict[int, TrackLook]:
    """Track number after the owner's edits → looks (empty for older videos).

    DE: Tracknummer nach den Edits des Besitzers → Aussehen (leer bei älteren Videos).
    """
    looks = read_looks(storage.path_for(f"{video.storage_dir}/{LOOKS_FILE}"))
    if looks is None:
        return {}
    looks.track_no = state.track_nos(looks.track_no, looks.frame_idx)
    return summarise(looks)


def filter_with_looks(
    rows: Rows, court: Court, fps: float, keep: set[int], looks: dict[int, TrackLook]
) -> FilterResult:
    """``filter_tracks``, plus tracks outside the play area that look like a known player.

    DE: ``filter_tracks``, dazu Tracks außerhalb des Spielbereichs, die wie ein bekannter
    Spieler aussehen.
    """
    found = filter_tracks(rows, homography=court, fps=fps, force_keep=keep)
    if not looks:
        return found
    inside = set(found.kept_rows.column("track_no").tolist())
    never = inside | set(found.hidden_track_nos) | set(found.seated_track_nos)
    by_track = {
        no: track.sorted_by("frame_idx")
        for no, track in rows.groups("track_no").items()
        if no in inside or (no in looks and no not in never)
    }
    xy = {no: foot_points(track, court) for no, track in by_track.items()}
    people = people_of(make_tracklets(by_track, xy, dict.fromkeys(by_track)), looks)
    edge = [p for p in people if p.track_no not in inside and p.t_end - p.t_start >= MIN_BACK_S]
    back = known_players([p for p in people if p.track_no in inside], edge)
    if not back:
        return found
    return filter_tracks(rows, homography=court, fps=fps, force_keep=keep | back)
