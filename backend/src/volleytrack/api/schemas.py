"""Pydantic request/response schemas for the API.

DE: Pydantic-Request/Response-Schemata für die API.
"""

import datetime

from pydantic import BaseModel, ConfigDict


class TeamCreate(BaseModel):
    name: str
    color_primary: str = "#22C55E"
    color_libero: str | None = None
    is_mine: bool = False


class TeamUpdate(BaseModel):
    name: str | None = None
    color_primary: str | None = None
    color_libero: str | None = None
    is_mine: bool | None = None


class TeamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    color_primary: str
    color_libero: str | None
    is_mine: bool


class PlayerCreate(BaseModel):
    number: int


class PlayerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    team_id: str
    number: int


class EventCreate(BaseModel):
    kind: str = "match"
    title: str
    date: datetime.date | None = None
    location: str | None = None
    team_a_id: str | None = None
    team_b_id: str | None = None
    notes: str | None = None


class EventUpdate(BaseModel):
    kind: str | None = None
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


class VideoUpdate(BaseModel):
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


class CalibrationPreviewRequest(BaseModel):
    points: dict[str, tuple[float, float]]
    width: int
    height: int


class CalibrationPreviewResponse(BaseModel):
    homography: list[list[float]]
    reprojection_error_px: float
    visible_polygon: list[list[float]]
    lines: list[list[list[float]]]


class CalibrationSaveRequest(BaseModel):
    frame_idx: int
    points: dict[str, tuple[float, float]]
    width: int
    height: int
    near_side_team_id: str | None = None


class CalibrationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    video_id: str
    frame_idx: int
    points: dict
    homography: list
    reprojection_error_px: float
    visible_polygon: list
    near_side_team_id: str | None


class ProcessRequest(BaseModel):
    preset: str = "balanced"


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
