"""Excel export (SPEC §5.11) via openpyxl.

DE: Excel-Export (SPEC §5.11) über openpyxl.
"""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Team, User
from volleytrack.services import stats as stats_service


def export_event_xlsx(db: Session, user: User, storage: Storage, event_id: str) -> bytes | None:
    """Build the 5-sheet workbook for an event and return its bytes."""
    from volleytrack.db.repositories import events as events_repo

    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return None
    data = stats_service.event_stats(db, user, storage, event_id) or {}
    players = data.get("players", {})
    rallies = data.get("rallies", [])

    workbook = Workbook()
    bold = Font(bold=True)

    # Sheet 1 — Подія
    sheet = workbook.active
    sheet.title = "Подія"
    sheet.append(["Назва", event.title])
    sheet.append(["Дата", str(event.date or "")])
    sheet.append(["Тип", event.kind])
    sheet.append(["Відео", data.get("videos", 0)])

    # Sheet 2 — Гравці
    team_names = {
        team.id: team.name for team in db.scalars(select(Team).where(Team.owner_id == user.id))
    }
    ws = workbook.create_sheet("Гравці")
    headers = [
        "гравець",
        "команда",
        "номер",
        "visible_min",
        "distance_m",
        "distance_per_min",
        "avg_kmh",
        "max_kmh",
        "sprints",
        "z1",
        "z2",
        "z3",
        "z4",
        "z5",
        "z6",
    ]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = bold
    ws.freeze_panes = "A2"
    for key, pstats in players.items():
        ws.append(
            [
                pstats.get("label", key),
                team_names.get(pstats.get("team_id") or "", ""),
                pstats.get("number"),
                round(pstats.get("visible_s", 0.0) / 60.0, 1),
                round(pstats.get("distance_m", 0.0), 1),
                round(pstats.get("distance_per_min", 0.0), 1),
                round(pstats.get("avg_speed_mps", 0.0) * 3.6, 2),
                round(pstats.get("max_speed_mps", 0.0) * 3.6, 2),
                pstats.get("sprints", 0),
                *[
                    round(pstats.get("zones_pct", {}).get(str(z), 0.0) * 100, 1)
                    for z in range(1, 7)
                ],
            ]
        )

    # Sheet 3 — Розіграші
    ws = workbook.create_sheet("Розіграші")
    ws.append(["№", "відео", "start", "end", "duration_s", "подає"])
    for cell in ws[1]:
        cell.font = bold
    ws.freeze_panes = "A2"
    for i, rally in enumerate(rallies, start=1):
        start = rally["frame_start"]
        end = rally["frame_end"]
        fps = float(rally.get("fps") or 25.0)
        ws.append(
            [
                i,
                rally.get("video", ""),
                _mmss(start, fps),
                _mmss(end, fps),
                round((end - start) / fps, 2),
                team_names.get(rally.get("serving_team_id") or "", ""),
            ]
        )

    # Sheet 4 — Розстановка (empty in v1 until assignment)
    ws = workbook.create_sheet("Розстановка")
    ws.append(["rally_no", "team", "number", "x_m", "y_m"])

    # Sheet 5 — Довідка
    ws = workbook.create_sheet("Довідка")
    ws.append(["Показник", "Опис"])
    for cell in ws[1]:
        cell.font = bold
    ws.append(["Дистанція", "Сума кроків за валідні видимі семпли (м)"])
    ws.append(["Макс. швидкість", "Максимум швидкості, усередненої вікном 0.5 с (м/с)"])

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _mmss(frame: int, fps: float = 25.0) -> str:
    seconds = int(frame / fps)
    return f"{seconds // 60}:{seconds % 60:02d}"
