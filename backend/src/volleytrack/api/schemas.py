"""Pydantic request/response schemas for the API.

DE: Pydantic-Request/Response-Schemata für die API.
"""

import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from volleytrack.cv.geometry import COURT_POINTS

HexColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
JerseyNumber = Annotated[int, Field(ge=1, le=99)]


def _known_points(points: dict[str, tuple[float, float]]) -> dict[str, tuple[float, float]]:
    unknown = sorted(set(points) - set(COURT_POINTS))
    if unknown:
        raise ValueError(f"unknown court points: {', '.join(unknown)}")
    return points


CourtPoints = Annotated[dict[str, tuple[float, float]], AfterValidator(_known_points)]


class PatchModel(BaseModel):
    """Partial update: a field may be left out, but a required column cannot become null.

    DE: Teil-Update: Felder dürfen fehlen, Pflichtspalten aber nicht null werden.
    """

    @model_validator(mode="after")
    def _no_null_in_required_columns(self):
        nullable = {"color_libero", "date", "location", "team_a_id", "team_b_id", "notes"}
        for name in self.model_fields_set - nullable:
            if getattr(self, name) is None:
                raise ValueError(f"{name} must not be null")
        return self


class TeamCreate(BaseModel):
    name: str
    color_primary: HexColor = "#22C55E"
    color_libero: HexColor | None = None
    is_mine: bool = False


class TeamUpdate(PatchModel):
    name: str | None = None
    color_primary: HexColor | None = None
    color_libero: HexColor | None = None
    is_mine: bool | None = None


class TeamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    color_primary: str
    color_libero: str | None
    is_mine: bool


class PlayerCreate(BaseModel):
    number: JerseyNumber


class PlayerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    team_id: str
    number: int


class EventCreate(BaseModel):
    kind: Literal["match", "training"] = "match"
    title: str
    date: datetime.date | None = None
    location: str | None = None
    team_a_id: str | None = None
    team_b_id: str | None = None
    notes: str | None = None


class EventUpdate(PatchModel):
    kind: Literal["match", "training"] | None = None
    title: str | None = None
    date: datetime.date | None = None
    location: str | None = None
    team_a_id: str | None = None
    team_b_id: str | None = None
    notes: str | None = None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: str
    title: str
    date: datetime.date | None
    location: str | None
    team_a_id: str | None
    team_b_id: str | None
    notes: str | None
    # Only in the event list: number of videos per status.
    # DE: Nur in der Event-Liste: Anzahl der Videos je Status.
    video_counts: dict[str, int] | None = None


class VideoUpdate(PatchModel):
    order_index: int | None = None


class VideoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event_id: str
    order_index: int
    original_filename: str
    status: str
    duration_s: float | None
    fps: float | None
    width: int | None
    height: int | None
    codec: str | None
    size_bytes: int | None
    media_deleted: bool
    side_switches: list[int] | None = None


class SideSwitches(BaseModel):
    frames: list[Annotated[int, Field(ge=0)]] = Field(max_length=20)


class CalibrationPreviewRequest(BaseModel):
    points: CourtPoints
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class LensOut(BaseModel):
    strength: float
    width: float
    height: float


class PointErrorOut(BaseModel):
    error_cm: float
    # False: the click is far from where the other points put it and was left out.
    # DE: False: der Klick passt nicht zu den anderen Punkten und wurde weggelassen.
    used: bool


class CalibrationQuality(BaseModel):
    # Valid for straightened pixels: apply ``lens`` first.
    # DE: Gilt für entzerrte Pixel: zuerst ``lens`` anwenden.
    homography: list[list[float]]
    lens: LensOut | None
    reprojection_error_px: float
    # Expected position error on the floor; None with 4 points (nothing to check against).
    # DE: Erwarteter Positionsfehler am Boden; None bei 4 Punkten.
    error_cm: float | None
    point_errors: dict[str, PointErrorOut]


class CalibrationPreviewResponse(CalibrationQuality):
    visible_polygon: list[list[float]]
    lines: list[list[list[float]]]


class CalibrationSuggestRequest(BaseModel):
    frame_idx: int = Field(ge=0)
    # Points already placed: the court is searched through them.
    # DE: Schon gesetzte Punkte: das Feld wird durch sie hindurch gesucht.
    points: CourtPoints = {}


class CalibrationSuggestion(BaseModel):
    # False: no court fits well enough, the owner places the points.
    # DE: False: kein Feld passt gut genug, der Besitzer setzt die Punkte.
    found: bool
    points: dict[str, tuple[float, float]]


class CalibrationSaveRequest(BaseModel):
    frame_idx: int = Field(ge=0)
    points: CourtPoints
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    near_side_team_id: str | None = None


class CalibrationOut(CalibrationQuality):
    video_id: str
    frame_idx: int
    points: dict
    visible_polygon: list
    near_side_team_id: str | None


class ProcessRequest(BaseModel):
    preset: str = "balanced"


class CalibrationSource(BaseModel):
    """Calibration taken over from another video, as the check before the start proposed.

    DE: Von einem anderen Video übernommene Kalibrierung, wie von der Prüfung vorgeschlagen.
    """

    video_id: str
    frame_idx: int = Field(ge=0)
    near_side_team_id: str | None = None


class ProcessItem(BaseModel):
    video_id: str
    calibration: CalibrationSource | None = None


class ProcessEventRequest(BaseModel):
    preset: str = "balanced"
    videos: list[ProcessItem] = Field(min_length=1)


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    video_id: str
    kind: str
    preset: str | None
    status: str
    progress: float
    stage: str | None
    error: str | None
    # Where the job belongs, for the queue; only set in job lists.
    # DE: Wozu der Job gehört, für die Warteschlange; nur in Job-Listen gesetzt.
    event_id: str | None = None
    event_title: str | None = None
    video_name: str | None = None
