"""SQLAlchemy ORM models (SPEC §4.1).

Every user-owned table has ``owner_id`` and is filtered by it (CLAUDE.md §5.1). IDs are
UUID v4 stored as TEXT; timestamps are UTC.
DE: SQLAlchemy-ORM-Modelle (SPEC §4.1). Jede nutzereigene Tabelle hat ``owner_id``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_uuid() -> str:
    """Return a new UUID v4 as a string.

    DE: Neue UUID v4 als String zurückgeben.
    """
    return str(uuid.uuid4())


def utcnow() -> datetime:
    """Return the current UTC datetime.

    DE: Aktuelle UTC-Zeit zurückgeben.
    """
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Declarative base for all ORM models.

    DE: Deklarative Basis für alle ORM-Modelle.
    """


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class User(Base):
    """A VolleyTrack user. v1 has a single row: username ``local``, role ``admin``."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    username: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="admin")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Team(Base, TimestampMixin):
    __tablename__ = "teams"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    color_primary: Mapped[str] = mapped_column(String(7), nullable=False, default="#22C55E")
    color_libero: Mapped[str | None] = mapped_column(String(7), nullable=True)
    is_mine: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Player(Base, TimestampMixin):
    __tablename__ = "players"
    __table_args__ = (UniqueConstraint("team_id", "number", name="uq_players_team_number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    team_id: Mapped[str] = mapped_column(String(36), ForeignKey("teams.id"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)


class Event(Base, TimestampMixin):
    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="match")
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    date: Mapped[date | None] = mapped_column(Date, nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    team_a_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("teams.id"), nullable=True)
    team_b_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("teams.id"), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Video(Base, TimestampMixin):
    __tablename__ = "videos"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    event_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("events.id"), nullable=False, index=True
    )
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    storage_dir: Mapped[str] = mapped_column(String(512), nullable=False)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    codec: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="imported")
    media_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Frames from which the teams stand on swapped halves, sorted; None = no switch.
    # DE: Frames, ab denen die Teams getauscht stehen, sortiert; None = kein Wechsel.
    side_switches: Mapped[list | None] = mapped_column(JSON, nullable=True)


class Calibration(Base):
    __tablename__ = "calibrations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), unique=True, nullable=False
    )
    frame_idx: Mapped[int] = mapped_column(Integer, nullable=False)
    points: Mapped[dict] = mapped_column(JSON, nullable=False)
    homography: Mapped[list] = mapped_column(JSON, nullable=False)
    reprojection_error_px: Mapped[float] = mapped_column(Float, nullable=False)
    visible_polygon: Mapped[list] = mapped_column(JSON, nullable=False)
    near_side_team_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("teams.id"), nullable=True
    )


class Job(Base, TimestampMixin):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    preset: Mapped[str | None] = mapped_column(String(16), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    stage: Mapped[str | None] = mapped_column(String(255), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    checkpoint: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Track(Base, TimestampMixin):
    __tablename__ = "tracks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), nullable=False, index=True
    )
    track_no: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_from: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_to: Mapped[int] = mapped_column(Integer, nullable=False)
    team_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("teams.id"), nullable=True)
    team_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    player_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("players.id"), nullable=True
    )
    origin: Mapped[str] = mapped_column(String(16), nullable=False, default="raw")
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class TrackEdit(Base):
    __tablename__ = "track_edits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), nullable=False, index=True
    )
    op: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    undone: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Rally(Base, TimestampMixin):
    __tablename__ = "rallies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), nullable=False, index=True
    )
    frame_start: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_end: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="auto")
    serving_team_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("teams.id"), nullable=True
    )
    # 'auto' (end-line heuristic) or 'manual'; a manual server survives re-processing.
    # DE: 'auto' (Grundlinien-Heuristik) oder 'manual'; manuell überlebt Neuverarbeitung.
    serving_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Team that won the rally (SPEC §5.8a); source 'manual' now, 'auto' once ball tracking
    # can tell. DE: Team, das den Ballwechsel gewann; Quelle 'manual' oder später 'auto'.
    point_team_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("teams.id"), nullable=True
    )
    point_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Set boundary override: None = by the rules, True = a new set starts here,
    # False = this rally continues the set even if the rules ended it.
    # DE: Satzgrenze: None = nach Regeln, True = neuer Satz ab hier, False = Satz geht weiter.
    set_start: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class CameraMotion(Base, TimestampMixin):
    __tablename__ = "camera_motion"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), nullable=False, index=True
    )
    frame_start: Mapped[int] = mapped_column(Integer, nullable=False)
    frame_end: Mapped[int] = mapped_column(Integer, nullable=False)
    shift_px: Mapped[float] = mapped_column(Float, nullable=False)


class Setting(Base):
    __tablename__ = "settings"

    owner_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, nullable=False)


class Lineup(Base, TimestampMixin):
    """Starting lineup of one team in one video from a frame on (a set start).

    ``zones`` maps court zone "1"–"6" to a jersey number. Used to give the stitched player
    slots their numbers automatically (SPEC §5.6b).
    DE: Startaufstellung eines Teams in einem Video ab einem Frame (Satzbeginn); ``zones``
    ordnet Zone "1"–"6" eine Rückennummer zu.
    """

    __tablename__ = "lineups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), nullable=False, index=True
    )
    team_id: Mapped[str] = mapped_column(String(36), ForeignKey("teams.id"), nullable=False)
    from_frame: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    zones: Mapped[dict] = mapped_column(JSON, nullable=False)
    libero: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PlayerAnchor(Base, TimestampMixin):
    """A player clicked on a calibration/set-start frame (SPEC §5.6c).

    The click is the player's feet in proxy pixels. ``side`` ("near"/"far" of the net) and
    ``team_id`` are resolved from the calibration when saved; ``number`` is optional.
    Anchors seed tracking, player slots and the starting lineup; they are user input,
    never derived, so a re-processing keeps them.
    DE: Ein auf dem Kalibrier-/Satzbeginn-Frame angeklickter Spieler (Füße, Proxy-Pixel).
    Seite und Team werden beim Speichern aus der Kalibrierung bestimmt; Nummer optional.
    """

    __tablename__ = "player_anchors"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), nullable=False, index=True
    )
    frame_idx: Mapped[int] = mapped_column(Integer, nullable=False)
    x_px: Mapped[float] = mapped_column(Float, nullable=False)
    y_px: Mapped[float] = mapped_column(Float, nullable=False)
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    team_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("teams.id"), nullable=True)
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    libero: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ActionTag(Base, TimestampMixin):
    """What a player did at a moment of the video, tagged by the owner (SPEC §5.9a).

    Team and jersey number are stored as entered, not as a link to a track: tracks get new
    numbers with every processing, the owner's word stays. ``number`` is None when the owner
    only knows the team.
    DE: Was ein Spieler in einem Moment des Videos tat, vom Besitzer markiert. Team und
    Rückennummer stehen wie eingegeben hier, nicht als Verweis auf einen Track: Tracks werden
    bei jeder Verarbeitung neu nummeriert, die Eingabe bleibt. ``number`` = None: nur Team.
    """

    __tablename__ = "action_tags"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), nullable=False, index=True
    )
    frame_idx: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    team_id: Mapped[str] = mapped_column(String(36), ForeignKey("teams.id"), nullable=False)
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)


class RallyReview(Base, TimestampMixin):
    """The owner's answer on a rally, next to what the program had seen (SPEC §5.9g).

    The truth itself lives where it always does: point winner on the rally, actions as tags.
    This row says that a rally was looked at and keeps the program's own version, which every
    stats run writes anew elsewhere; both together are an example to learn from.
    DE: Die Antwort des Besitzers zu einem Ballwechsel neben dem, was das Programm sah. Die
    Wahrheit steht wie immer am Ballwechsel und in den Markierungen. Diese Zeile hält fest,
    dass er geprüft wurde, und die Fassung des Programms, die sonst jeder Statistiklauf neu
    schreibt; beides zusammen ist ein Lernbeispiel.
    """

    __tablename__ = "rally_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), nullable=False, index=True
    )
    rally_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("rallies.id"), nullable=False, unique=True
    )
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)
    # The owner also vouches for the list of actions: complete and right.
    # DE: Der Besitzer bürgt auch für die Liste der Aktionen: vollständig und richtig.
    actions_checked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Borders, point winner, touches, ending and reasons for doubt before the answer.
    # DE: Grenzen, Gewinner, Berührungen, Ende und Zweifel vor der Antwort.
    found: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Tags made by this answer, so that it can be taken back.
    # DE: Von dieser Antwort angelegte Markierungen, damit sie rücknehmbar ist.
    tag_ids: Mapped[list] = mapped_column(JSON, nullable=False)


class Note(Base, TimestampMixin):
    """A comment of the owner on a moment of a video (SPEC §5.9b).

    Which rally it belongs to is worked out on read, so moved borders count at once.
    DE: Ein Kommentar des Besitzers zu einem Moment eines Videos. Zu welchem Ballwechsel er
    gehört, wird beim Lesen bestimmt; verschobene Grenzen gelten sofort.
    """

    __tablename__ = "notes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    owner_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    video_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("videos.id"), nullable=False, index=True
    )
    frame_idx: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
