"""Excel export (SPEC §5.11) via openpyxl.

DE: Excel-Export (SPEC §5.11) über openpyxl.
"""

from __future__ import annotations

import io
from collections import defaultdict

import pyarrow.parquet as pq
from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.stats import zone
from volleytrack.db.models import Team, User
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import actions as actions_service
from volleytrack.services import identities as identities_service
from volleytrack.services import stats as stats_service
from volleytrack.services import track_edits as track_edits_service

EVENT_KINDS = {"match": "матч", "training": "тренування"}
SOURCES = {"manual": "вручну", "auto": "автоматично"}


def export_event_xlsx(db: Session, user: User, storage: Storage, event_id: str) -> bytes | None:
    """Build the workbook for an event and return its bytes."""
    from volleytrack.db.repositories import events as events_repo

    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return None
    data = stats_service.event_stats(db, user, storage, event_id) or {}
    players = data.get("players", {})
    rallies = data.get("rallies", [])

    team_names = {
        team.id: team.name for team in db.scalars(select(Team).where(Team.owner_id == user.id))
    }
    score = data.get("score") or {}

    workbook = Workbook()
    bold = Font(bold=True)

    # Sheet 1 — Подія
    sheet = workbook.active
    sheet.title = "Подія"
    sheet.append(["Назва", event.title])
    sheet.append(["Дата", str(event.date or "")])
    sheet.append(["Тип", EVENT_KINDS.get(event.kind, event.kind)])
    team_a = team_names.get(score.get("team_a_id") or "", "")
    team_b = team_names.get(score.get("team_b_id") or "", "")
    sheet.append(["Команди", f"{team_a} — {team_b}" if team_a or team_b else ""])
    sheet.append(["Відео", data.get("videos", 0)])
    if score.get("sets"):
        won = score.get("sets_won", [0, 0])
        sets_text = ", ".join(f"{s['points'][0]}:{s['points'][1]}" for s in score["sets"])
        sheet.append(["Рахунок", f"{won[0]}:{won[1]} ({sets_text})"])

    # Sheet 2 — Гравці
    ws = workbook.create_sheet("Гравці")
    headers = [
        "гравець",
        "команда",
        "номер",
        "у кадрі, хв",
        "з них оцінено, %",
        "дистанція, м",
        "м за хвилину",
        "середня, км/год",
        "макс., км/год",
        "спринти",
        "зона 1, %",
        "зона 2, %",
        "зона 3, %",
        "зона 4, %",
        "зона 5, %",
        "зона 6, %",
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
                _estimated_pct(pstats),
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
    ws.append(
        [
            "№",
            "відео",
            "початок",
            "кінець",
            "тривалість, с",
            "подає",
            "сет",
            "очко",
            "рахунок",
            "джерело",
        ]
    )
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
                rally.get("set_no"),
                team_names.get(rally.get("point_team_id") or "", ""),
                _score_text(rally),
                SOURCES.get(rally.get("point_source") or "", ""),
            ]
        )

    # Sheet 4 — Розстановка: who stood where when each rally started
    ws = workbook.create_sheet("Розстановка")
    ws.append(["№ розіграшу", "команда", "гравець", "зона", "x, м", "y, м"])
    for cell in ws[1]:
        cell.font = bold
    ws.freeze_panes = "A2"
    for row in _formation_rows(db, user, storage, rallies, team_names):
        ws.append(row)

    # Sheet 5 — Сети: the players' numbers set by set
    ws = workbook.create_sheet("Сети")
    ws.append(["сет", "гравець", "команда", "у кадрі, хв", "дистанція, м", "м за хвилину",
               "макс., км/год", "спринти"])  # fmt: skip
    for cell in ws[1]:
        cell.font = bold
    ws.freeze_panes = "A2"
    for set_no in sorted({r["set_no"] for r in rallies if r.get("set_no")}):
        in_set = stats_service.event_stats(db, user, storage, event_id, set_no=set_no) or {}
        for key, pstats in in_set.get("players", {}).items():
            ws.append(
                [
                    set_no,
                    pstats.get("label", key),
                    team_names.get(pstats.get("team_id") or "", ""),
                    round(pstats["visible_s"] / 60.0, 1),
                    round(pstats["distance_m"], 1),
                    round(pstats["distance_per_min"], 1),
                    round(pstats["max_speed_mps"] * 3.6, 2),
                    pstats["sprints"],
                ]
            )

    # Sheet 6 — Ефективність: points in each rotation
    ws = workbook.create_sheet("Ефективність")
    ws.append(["команда", "сет", "поворотів від початку сету", "№ у зоні 1", "виграно", "програно",
               "виграно на своїй подачі", "програно на своїй подачі", "виграно на прийомі",
               "програно на прийомі"])  # fmt: skip
    for cell in ws[1]:
        cell.font = bold
    ws.freeze_panes = "A2"
    for table in score.get("rotations", []):
        for in_set in table["sets"]:
            for row in in_set["rows"]:
                ws.append(
                    [
                        team_names.get(table["team_id"], ""),
                        in_set["set_no"],
                        row["rotation"],
                        (row["zones"] or {}).get("1"),
                        row["won"],
                        row["lost"],
                        row["serve_won"],
                        row["serve_lost"],
                        row["receive_won"],
                        row["receive_lost"],
                    ]
                )

    # Sheet 7 — Дії: what the players did
    ws = workbook.create_sheet("Дії")
    ws.append(["команда", "номер", "подачі", "з них ейси", "прийоми", "паси", "захист",
               "атаки", "з них скидки", "з них очок", "блоки", "з них очок",
               "помилки", "виграні очки"])  # fmt: skip
    for cell in ws[1]:
        cell.font = bold
    ws.freeze_panes = "A2"
    tagged = actions_service.event_actions(db, user, event_id, storage) or {}
    for row in tagged.get("players", []):
        ws.append(
            [
                team_names.get(row["team_id"], ""),
                row["number"],
                *[row[name] for name in actions_service.COUNTS],
            ]
        )

    # Sheet 8 — Довідка
    ws = workbook.create_sheet("Довідка")
    ws.append(["Показник", "Опис"])
    for cell in ws[1]:
        cell.font = bold
    ws.append(["Дистанція", "Сума кроків за валідні видимі семпли (м)"])
    ws.append(["З них оцінено", "Частка часу, коли гравця не було видно і шлях домальовано"])
    ws.append(["Сети", "Від початку першого до кінця останнього розіграшу сету, з паузами"])
    ws.append(
        [
            "Ефективність",
            "Очки в кожній розстановці. Поворот додається, коли команда виграла чужу подачу; "
            "розіграш без указаного переможця може зсунути наступні",
        ]
    )
    ws.append(
        [
            "Дії",
            "Позначки, поставлені вручну. Ейс рахується і як подача. Атака чи блок дали очко, "
            "якщо це остання позначка розіграшу, який виграла ця команда",
        ]
    )
    ws.append(["Макс. швидкість", "Максимум швидкості, усередненої вікном 0.5 с (м/с)"])
    ws.append(["Розстановка", "Позиції на початку розіграшу; x — ширина 0–9 м, y — довжина 0–18 м"])
    ws.append(
        [
            "Рахунок",
            "Після розіграшу; сет до 25 (5-й до 15) з перевагою 2 очки. "
            "Джерело очка: вручну або автоматично (за мʼячем)",
        ]
    )

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _estimated_pct(pstats: dict) -> float | None:
    """Share of the player's time that is a guess (None: not computed yet).

    DE: Geschätzter Anteil der Zeit des Spielers (None: noch nicht berechnet).
    """
    seconds, estimated_s = pstats.get("visible_s") or 0.0, pstats.get("estimated_s")
    return round(100 * estimated_s / seconds, 1) if estimated_s is not None and seconds else None


def _formation_rows(
    db: Session, user: User, storage: Storage, rallies: list[dict], team_names: dict[str, str]
) -> list[list]:
    """Rows ``[rally no, team, player, zone, x, y]`` for the start frame of every rally.

    DE: Zeilen für den Start-Frame jedes Ballwechsels.
    """
    starts: dict[str, dict[int, list[int]]] = defaultdict(lambda: defaultdict(list))
    for no, rally in enumerate(rallies, start=1):
        starts[rally["video_id"]][int(rally["frame_start"])].append(no)

    rows: list[list] = []
    for video_id, by_frame in starts.items():
        video = videos_repo.get_video(db, user.id, video_id)
        path = storage.path_for(f"{video.storage_dir}/positions.parquet") if video else None
        if video is None or path is None or not path.exists():
            continue
        info = identities_service.track_info(db, storage, video)
        edits = track_edits_service.non_undone_edits(db, video.id)
        for p in pq.read_table(path, filters=[("frame_idx", "in", list(by_frame))]).to_pylist():
            track_no = identities_service.resolve_track_no(str(p["track_id"]), edits)
            meta = info.get(track_no, {}) if track_no is not None else {}
            if not p["visible"] or meta.get("player") is False:
                continue
            number = meta.get("number")
            label = f"№{number}" if number is not None else meta.get("label", f"#{p['track_id']}")
            x_m, y_m = float(p["x_m"]), float(p["y_m"])
            rows += [
                [
                    no,
                    team_names.get(meta.get("team_id") or "", ""),
                    label,
                    zone(x_m, y_m),
                    round(x_m, 2),
                    round(y_m, 2),
                ]
                for no in by_frame[int(p["frame_idx"])]
            ]
    return sorted(rows, key=lambda r: (r[0], r[1], r[3]))


def _score_text(rally: dict) -> str:
    """Points after the rally as "A:B" (empty without a score).

    DE: Punkte nach dem Ballwechsel als "A:B" (leer ohne Spielstand).
    """
    after = rally.get("points_after")
    return f"{after[0]}:{after[1]}" if after else ""


def _mmss(frame: int, fps: float = 25.0) -> str:
    seconds = int(frame / fps)
    return f"{seconds // 60}:{seconds % 60:02d}"
