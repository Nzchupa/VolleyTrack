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
