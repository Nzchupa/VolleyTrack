"""Meaning of the track edit log (split, merge, delete, restore, assign, identity).

Raw tracks are never rewritten; the log is replayed on read. A split gives the second part
its own track number and a merge gives all parts the first one's number, so everything
after the replay sees ordinary tracks and never needs to know about edits.
DE: Bedeutung des Track-Edit-Logs. Roh-Tracks bleiben unverändert, das Log wird beim Lesen
abgespielt. Ein Split gibt dem zweiten Teil eine eigene Tracknummer, ein Merge allen Teilen
die Nummer des ersten; danach gibt es nur noch gewöhnliche Tracks.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from volleytrack.cv.rows import Rows

# Numbers for the second part of a split; far above anything ByteTrack hands out.
# DE: Nummern für den zweiten Teil eines Splits, weit über denen von ByteTrack.
SPLIT_TRACK_BASE = 100_000

# A new track continues an old one when their boxes overlap this much in the shared
# frames, for at least this share of the new track.
# DE: Ein neuer Track setzt einen alten fort, wenn sich die Boxen in gemeinsamen Frames
# so stark überdecken, und zwar für mindestens diesen Anteil des neuen Tracks.
REMAP_MIN_IOU = 0.5
REMAP_MIN_SHARE = 0.5


@dataclass
class EditState:
    """The edit log, replayed: how to renumber raw rows and what the owner said per track.

    All keys are track numbers after the renumbering.
    DE: Das abgespielte Log: Umnummerierung der Rohzeilen und Angaben je Track. Alle
    Schlüssel sind Tracknummern nach der Umnummerierung.
    """

    # (track number, first frame or None for all frames, new number), in log order.
    # DE: (Tracknummer, erster Frame oder None für alle, neue Nummer), in Log-Reihenfolge.
    steps: list[tuple[int, int | None, int]] = field(default_factory=list)
    hidden: dict[int, bool] = field(default_factory=dict)
    assigned: dict[int, tuple[str, int]] = field(default_factory=dict)
    slots: dict[int, str] = field(default_factory=dict)
    # Restored, merged or numbered by the owner: automatic filters must not drop them.
    # DE: Vom Besitzer angefasst: automatische Filter dürfen sie nicht verwerfen.
    kept: set[int] = field(default_factory=set)
    merged_into: dict[int, int] = field(default_factory=dict)

    def current(self, track_no: int) -> int:
        """Today's number of a track that may have been merged into another one."""
        while track_no in self.merged_into:
            track_no = self.merged_into[track_no]
        return track_no

    def add(self, edit: dict) -> None:
        op = edit.get("op")
        if op == "merge":
            self._merge([self.current(int(n)) for n in edit["track_nos"]])
            return
        if op not in ("split", "delete", "restore", "assign", "identity"):
            return
        no = self.current(int(edit["track_no"]))
        if op == "split":
            # Splits logged before parts got their own number never had a usable effect.
            # DE: Splits ohne eigene Nummer (altes Format) hatten keine nutzbare Wirkung.
            if edit.get("new_track_no") is None:
                return
            part = int(edit["new_track_no"])
            self.steps.append((no, int(edit["frame_idx"]), part))
            if no in self.kept:
                self.kept.add(part)
        elif op == "assign":
            self.assigned[no] = (str(edit["team_id"]), int(edit["number"]))
            self.kept.add(no)
        elif op == "identity":
            self.slots[no] = str(edit["identity"])
        else:
            self.hidden[no] = op == "delete"
            if op == "restore":
                self.kept.add(no)

    def _merge(self, track_nos: list[int]) -> None:
        nos = list(dict.fromkeys(track_nos))
        if len(nos) < 2:
            return
        root = nos[0]
        # The first track's number and slot win; without one the other track's is kept.
        # DE: Nummer und Slot des ersten Tracks gewinnen, sonst die des anderen.
        for values in (self.assigned, self.slots):
            found = [values.pop(no) for no in nos if no in values]
            if found:
                values[root] = found[0]
        for no in nos[1:]:
            self.steps.append((no, None, root))
            self.merged_into[no] = root
            self.hidden.pop(no, None)
            self.kept.discard(no)
        self.hidden[root] = False
        self.kept.add(root)

    def track_nos(self, track_no: np.ndarray, frame_idx: np.ndarray) -> np.ndarray:
        """Renumber raw track numbers (vectorised, the input stays unchanged)."""
        out = np.asarray(track_no).copy()
        frames = np.asarray(frame_idx)
        for step in self.steps:
            _renumber(out, frames, step)
        return out

    def renumber(self, rows: list[dict]) -> list[dict]:
        """Renumber raw track rows in place; ``raw_no`` keeps the number in the file.

        DE: Rohzeilen umnummerieren; ``raw_no`` behält die Nummer aus der Datei.
        """
        if not rows:
            return rows
        raw = np.array([int(r["track_no"]) for r in rows])
        frames = np.array([int(r["frame_idx"]) for r in rows]) if self.steps else raw
        for row, raw_no, no in zip(
            rows, raw.tolist(), self.track_nos(raw, frames).tolist(), strict=True
        ):
            row["raw_no"] = raw_no
            row["track_no"] = no
        return rows

    def renumbered(self, rows: Rows) -> Rows:
        """``renumber`` for a whole table: a copy with new ``track_no`` and ``raw_no``.

        DE: ``renumber`` für eine ganze Tabelle: Kopie mit neuer ``track_no`` und ``raw_no``.
        """
        raw = rows.column("track_no")
        return rows.with_columns(track_no=self.track_nos(raw, rows.column("frame_idx")), raw_no=raw)

    def raw_sources(self, track_no: int) -> set[int]:
        """Raw track numbers whose rows may belong to ``track_no`` (to read only those).

        DE: Roh-Tracknummern, deren Zeilen zu ``track_no`` gehören können.
        """
        sources = {track_no}
        for old, _, new in reversed(self.steps):
            if new in sources:
                sources.add(old)
        return sources


def _renumber(track_no: np.ndarray, frames: np.ndarray, step: tuple[int, int | None, int]) -> None:
    old, first_frame, new = step
    hit = track_no == old
    if first_frame is not None:
        hit &= frames >= first_frame
    track_no[hit] = new


def replay(edits: list[dict]) -> EditState:
    """Replay a log of ``{"op", **payload}`` dicts (undone edits left out by the caller)."""
    state = EditState()
    for edit in edits:
        state.add(edit)
    return state


@dataclass(frozen=True)
class TrackTable:
    """Boxes of one tracking run as arrays (DE: Boxen eines Tracking-Laufs als Arrays)."""

    frame_idx: np.ndarray  # (n,)
    track_no: np.ndarray  # (n,)
    boxes: np.ndarray  # (n, 4) x1 y1 x2 y2

    def same_as(self, other: TrackTable) -> bool:
        return (
            np.array_equal(self.frame_idx, other.frame_idx)
            and np.array_equal(self.track_no, other.track_no)
            and np.array_equal(self.boxes, other.boxes)
        )


def _matched_boxes(old: TrackTable, new: TrackTable) -> tuple[np.ndarray, np.ndarray]:
    """Row index pairs (old, new) of the same person in the same frame (best IoU).

    DE: Zeilenpaare (alt, neu) derselben Person im selben Frame (beste IoU).
    """
    old_order = np.argsort(old.frame_idx, kind="stable")
    new_order = np.argsort(new.frame_idx, kind="stable")
    old_frames, new_frames = old.frame_idx[old_order], new.frame_idx[new_order]
    shared = np.intersect1d(old_frames, new_frames)
    o_lo, o_hi = (np.searchsorted(old_frames, shared, side) for side in ("left", "right"))
    n_lo, n_hi = (np.searchsorted(new_frames, shared, side) for side in ("left", "right"))
    pairs_old: list[np.ndarray] = []
    pairs_new: list[np.ndarray] = []
    for a0, a1, b0, b1 in zip(o_lo, o_hi, n_lo, n_hi, strict=True):
        oi, ni = old_order[a0:a1], new_order[b0:b1]
        a, b = old.boxes[oi][:, None, :], new.boxes[ni][None, :, :]
        w = np.minimum(a[..., 2], b[..., 2]) - np.maximum(a[..., 0], b[..., 0])
        h = np.minimum(a[..., 3], b[..., 3]) - np.maximum(a[..., 1], b[..., 1])
        inter = np.clip(w, 0, None) * np.clip(h, 0, None)
        area_a = (a[..., 2] - a[..., 0]) * (a[..., 3] - a[..., 1])
        area_b = (b[..., 2] - b[..., 0]) * (b[..., 3] - b[..., 1])
        iou = inter / np.maximum(area_a + area_b - inter, 1e-6)
        best = iou.argmax(axis=0)
        ok = iou[best, np.arange(len(ni))] >= REMAP_MIN_IOU
        pairs_old.append(oi[best[ok]])
        pairs_new.append(ni[ok])
    if not pairs_old:
        empty = np.empty(0, dtype=int)
        return empty, empty
    return np.concatenate(pairs_old), np.concatenate(pairs_new)


class _Side:
    """One tracking run while the log is replayed on it (DE: ein Lauf beim Abspielen)."""

    def __init__(self, table: TrackTable, matched: np.ndarray) -> None:
        self.frames = table.frame_idx
        self.nos = table.track_no.astype(np.int64)
        self.matched = matched
        self.state = EditState()

    def add(self, edit: dict) -> None:
        done = len(self.state.steps)
        self.state.add(edit)
        for step in self.state.steps[done:]:
            _renumber(self.nos, self.frames, step)


def remap_edits(old: TrackTable, new: TrackTable, edits: list[dict]) -> list[list[dict]]:
    """Translate an edit log to a new tracking run of the same video.

    A tracker numbers people differently on every run, so the log would otherwise hit other
    people. Returns, per edit, its replacements (none when the person was not found again).
    Moves between slots are dropped: slots are stitched anew and "A3" may be someone else.
    DE: Ein Edit-Log auf einen neuen Tracking-Lauf desselben Videos übertragen. Jeder Lauf
    nummeriert anders, sonst träfe das Log andere Personen. Je Edit die Ersatz-Edits;
    Slot-Verschiebungen entfallen, da Slots neu gebildet werden.
    """
    old_rows, new_rows = _matched_boxes(old, new)
    a, b = _Side(old, old_rows), _Side(new, new_rows)

    def successors(track_no: int) -> list[int]:
        """New tracks that are mostly the old track ``track_no``, longest first."""
        same = a.nos[a.matched] == a.state.current(track_no)
        nos, counts = np.unique(b.nos[b.matched[same]], return_counts=True)
        found = [
            (count, no)
            for no, count in zip(nos.tolist(), counts.tolist(), strict=True)
            if count >= REMAP_MIN_SHARE * int((b.nos == no).sum())
        ]
        return [no for _, no in sorted(found, reverse=True)]

    out: list[list[dict]] = []
    for edit in edits:
        op = edit.get("op")
        translated: list[dict] = []
        if op == "split" and edit.get("new_track_no") is not None:
            # Cut again only where the new run also has one track across the cut.
            # DE: Nur dort erneut schneiden, wo auch der neue Lauf über den Schnitt reicht.
            same = a.nos[a.matched] == a.state.current(int(edit["track_no"]))
            nos = b.nos[b.matched[same]]
            late = b.frames[b.matched[same]] >= int(edit["frame_idx"])
            across = np.intersect1d(nos[late], nos[~late]).tolist()
            if across:
                longest = max(across, key=lambda no: int((nos == no).sum()))
                translated = [{**edit, "track_no": longest}]
        elif op == "merge":
            nos = list(dict.fromkeys(n for o in edit["track_nos"] for n in successors(int(o))))
            if len(nos) > 1:
                translated = [{**edit, "track_nos": nos}]
        elif op in ("assign", "delete", "restore"):
            translated = [{**edit, "track_no": n} for n in successors(int(edit["track_no"]))]
        a.add(edit)
        for item in translated:
            b.add(item)
        out.append(translated)
    return out
