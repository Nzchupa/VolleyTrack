"""PDF report of a match on at most two A4 pages (SPEC §5.11a) via reportlab.

Page 1 is about the own team, page 2 holds rotations, heatmaps, notes and the opponents.
Everything has a fixed place and a longest length, so it prints on one sheet of paper.
DE: PDF-Bericht eines Spiels auf höchstens zwei A4-Seiten. Seite 1 zeigt das eigene Team,
Seite 2 Rotationen, Heatmaps, Notizen und den Gegner. Alles hat einen festen Platz und eine
Höchstlänge; der Bericht passt auf ein Blatt Papier.
"""

from __future__ import annotations

import io
from datetime import date

import numpy as np
from PIL import Image
from reportlab.lib.colors import Color, HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Table, TableStyle
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.caption import BOLD as BOLD_FILE
from volleytrack.cv.caption import REGULAR as REGULAR_FILE
from volleytrack.cv.geometry import EXTENDED_COURT
from volleytrack.cv.stats import HEATMAP_CELL_M
from volleytrack.db.models import Team, User
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.services import actions as actions_service
from volleytrack.services import notes as notes_service
from volleytrack.services import stats as stats_service

PAGE_W, PAGE_H = A4
MARGIN = 40
WIDTH = PAGE_W - 2 * MARGIN
BOTTOM = 46  # above the page footer

# Print colours: DESIGN.md's green, darkened until it reads on white paper.
# DE: Druckfarben: das Grün aus DESIGN.md, dunkler, damit es auf Papier lesbar ist.
ACCENT = HexColor("#15803D")
INK, MUTED = HexColor("#111827"), HexColor("#6B7280")
LINE, STRIPE = HexColor("#D5DAE1"), HexColor("#F4F6F8")

REGULAR, BOLD = "Roboto", "Roboto-Bold"
DASH = "–"

MAX_PLAYERS = 18
MAX_OPPONENTS = 14
MAX_HEATMAPS = 6
MAX_SETS = 6
MAX_NOTE_LINES = 2
# Shown around the own half: beside the lines and behind the end line, in metres.
# DE: Rand um die eigene Hälfte: neben den Linien und hinter der Grundlinie, in Metern.
BESIDE_M, BEHIND_M = 1.5, 3.0

EVENT_KINDS = {"match": "Матч", "training": "Тренування"}
MOVEMENT_HEAD = ["№", "у кадрі,\nхв", "дистанція,\nм", "м за\nхв", "макс.,\nкм/год",
                 "сприн-\nти", "оцінено,\n%"]  # fmt: skip
ACTION_HEAD = ["подачі", "ейси", "при-\nйоми", "паси", "за-\nхист", "атаки", "скид-\nки",
               "з них\nочок", "блоки", "з них\nочок", "по-\nмилки", "очки\nразом"]  # fmt: skip


def event_report_pdf(db: Session, user: User, storage: Storage, event_id: str) -> bytes | None:
    """The report as PDF bytes, None for an unknown event."""
    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return None
    stats = stats_service.event_stats(db, user, storage, event_id) or {}
    tagged = (actions_service.event_actions(db, user, event_id, storage) or {}).get("players", [])
    notes = notes_service.event_notes(db, user, event_id) or []
    score, rallies = stats["score"], stats["rallies"]
    teams = [
        teams_repo.get_team(db, user.id, team_id) if team_id else None
        for team_id in (event.team_a_id, event.team_b_id)
    ]
    # The own team comes first, whichever side of the event it was entered on.
    # DE: Das eigene Team steht vorn, egal auf welcher Seite es eingetragen wurde.
    own = 1 if teams[1] and teams[1].is_mine and not (teams[0] and teams[0].is_mine) else 0
    first, second = teams[own], teams[1 - own]
    groups = _groups(stats["players"], tagged, first, second)

    page = _Page(event.title)
    where = [EVENT_KINDS.get(event.kind, event.kind), _day(event.date), event.location]
    page.title(event.title, " · ".join(part for part in where if part))
    if first or second:
        page.score(first, second, score, own)
    page.tiles(_highlights(groups[0], rallies))

    page.heading(first.name if first else "Гравці")
    _player_table(page, groups[0], bool(tagged), MAX_PLAYERS)
    unnumbered = sum(1 for p in stats["players"].values() if p.get("number") is None)
    page.hints(_hints(groups, tagged, unnumbered))

    page.next()
    table = next(
        (t for t in score["rotations"] if first is not None and t["team_id"] == first.id), None
    )
    if table is not None:
        _rotations(page, table)
    maps = _heatmaps(db, user, storage, event_id, groups[0])
    if maps:
        page.heading("Де грали", "сітка вгорі, темніше — довше; найбільше часу в кадрі")
        page.heatmaps(maps)
    opponents = groups[1] if len(groups) > 1 else []
    # Notes take what is left above the opponents' table, but always get a few lines.
    # DE: Notizen bekommen den Rest über der Gegnertabelle, mindestens ein paar Zeilen.
    table_h = 70 + 13 * min(len(opponents), MAX_OPPONENTS) if opponents else 0
    _notes(page, event.notes, notes, max(BOTTOM + table_h, BOTTOM + 60))
    if opponents:
        page.heading(second.name if second else "Інші гравці")
        _player_table(page, opponents, bool(tagged), MAX_OPPONENTS)
    return page.save()


def _groups(
    players: dict[str, dict], tagged: list[dict], first: Team | None, second: Team | None
) -> list[list[dict]]:
    """Rows of the own team and of the opponents: movement and tagged actions side by side.

    Without teams (a training) all numbered players are in the first group.
    DE: Zeilen des eigenen Teams und des Gegners: Bewegung und markierte Aktionen
    nebeneinander. Ohne Teams (Training) stehen alle nummerierten Spieler in Gruppe eins.
    """
    rows: dict[tuple, dict] = {}
    for player in players.values():
        if player.get("number") is not None:
            key = (player["team_id"], player["number"])
            rows[key] = {"team_id": key[0], "number": key[1], "stats": player, "actions": None}
    for actions in tagged:
        key = (actions["team_id"], actions["number"])
        row = rows.setdefault(key, {"team_id": key[0], "number": key[1], "stats": None})
        row["actions"] = actions
    ordered = sorted(rows.values(), key=lambda r: (r["number"] is None, r["number"] or 0))
    if first is None and second is None:
        return [ordered]
    return [
        [row for row in ordered if team is not None and row["team_id"] == team.id]
        for team in (first, second)
    ]


def _highlights(rows: list[dict], rallies: list[dict]) -> list[tuple[str, str, str]]:
    """Up to five (value, label, whose it is) for the top of the report."""
    lengths = [(r["frame_end"] - r["frame_start"]) / (r.get("fps") or 25.0) for r in rallies]
    tiles = []
    if lengths:
        tiles.append((str(len(lengths)), "розіграшів", f"гри {_minutes(sum(lengths))} хв"))
        no = lengths.index(max(lengths)) + 1
        tiles.append((f"{max(lengths):.0f} с", "найдовший розіграш", f"розіграш {no}"))
    # Old numbers are far too high (D44) and would win here (DE: alte Werte sind zu hoch).
    moved = [r for r in rows if r["stats"] and not _outdated(r)]
    if moved:
        far = max(moved, key=lambda r: r["stats"]["distance_m"])
        tiles.append((f"{far['stats']['distance_m']:.0f} м", "найбільша дистанція", _name(far)))
        fast = max(moved, key=lambda r: r["stats"]["max_speed_mps"])
        speed = _decimal(fast["stats"]["max_speed_mps"] * 3.6)
        tiles.append((f"{speed} км/год", "найбільша швидкість", _name(fast)))
    scorers = [r for r in rows if r["actions"] and r["actions"]["points"]]
    if scorers:
        best = max(scorers, key=lambda r: r["actions"]["points"])
        tiles.append((str(best["actions"]["points"]), "найбільше очок", _name(best)))
    return tiles


def _player_table(page: _Page, rows: list[dict], with_actions: bool, limit: int) -> None:
    if not rows:
        page.text("Гравців з номерами ще немає. Вкажіть номери на калібруванні або в редакторі.")
        return
    shown = rows[:limit]
    body = []
    for row in shown:
        stats, actions = row["stats"], row["actions"]
        cells = [_name(row)]
        if stats:
            seconds, estimated = stats["visible_s"], stats.get("estimated_s")
            share = estimated / seconds if estimated is not None and seconds else None
            cells += [
                _minutes(stats["visible_s"]),
                f"{stats['distance_m']:.0f}" + ("*" if _outdated(row) else ""),
                f"{stats['distance_per_min']:.0f}",
                _decimal(stats["max_speed_mps"] * 3.6),
                str(stats["sprints"]),
                f"{share * 100:.0f}" if share is not None else DASH,
            ]
        else:
            cells += [DASH] * 6
        if with_actions:
            cells += [str(actions[name]) if actions else "0" for name in actions_service.COUNTS]
        body.append(cells)
    head = MOVEMENT_HEAD + (ACTION_HEAD if with_actions else [])
    # Distance has the longest heading (DE: „дистанція“ ist die längste Überschrift).
    share = WIDTH / (len(head) + 0.8)
    widths = (
        [share] * 2 + [share * 1.5, share, share, share, share * 1.3] + [share] * (len(head) - 7)
    )
    page.table([head, *body], widths, divider=len(MOVEMENT_HEAD) if with_actions else None)
    if len(rows) > limit:
        page.text(f"Ще гравців: {len(rows) - limit}. Усі є в застосунку і в Excel.")


def _hints(groups: list[list[dict]], tagged: list[dict], unnumbered: int) -> list[str]:
    rows = [row for group in groups for row in group]
    hints = ["Дистанція і швидкість рахуються лише там, де гравця видно або його шлях оцінено."]
    if any(row["stats"] and _outdated(row) for row in rows):
        hints.append("* Пораховано старою версією, числа завищені. Натисніть «Обробити» ще раз.")
    if unnumbered:
        hints.append(f"Без номера і тому не в таблиці: {unnumbered}.")
    if tagged:
        hints.append("Дії гравців визначила програма; позначки, поставлені вручну, мають перевагу.")
    return hints


def _rotations(page: _Page, table: dict) -> None:
    played = [s for s in table["sets"] if any(r["won"] + r["lost"] for r in s["rows"])]
    if not played:
        return
    rows = table["total"] or (played[0]["rows"] if len(played) == 1 else None)
    page.heading("Очки за розстановками", "хто стоїть у зоні 1")
    if rows is None:
        page.text("Щоб скласти сети разом, вкажіть розстановку на початку кожного сету.")
        return
    head = ["у зоні 1", "виграно", "програно", "різниця", "на своїй подачі", "на прийомі"]
    body = []
    for row in rows:
        number = (row["zones"] or {}).get("1")
        difference = row["won"] - row["lost"]
        body.append(
            [
                f"№{number}" if number is not None else f"поворот {row['rotation']}",
                str(row["won"]),
                str(row["lost"]),
                f"{difference:+d}".replace("-", "−") if difference else "0",
                f"{row['serve_won']} : {row['serve_lost']}",
                f"{row['receive_won']} : {row['receive_lost']}",
            ]
        )
    page.table([head, *body], [WIDTH / len(head)] * len(head))
    if any(s["missing_points"] or s["unknown_serve"] for s in played):
        page.text("Не для всіх розіграшів відомо, хто подавав і виграв, тому можливі зсуви.")


def _heatmaps(
    db: Session, user: User, storage: Storage, event_id: str, rows: list[dict]
) -> list[tuple[str, np.ndarray]]:
    longest = sorted(
        (r for r in rows if r["stats"]), key=lambda r: r["stats"]["visible_s"], reverse=True
    )
    maps = []
    for row in sorted(longest[:MAX_HEATMAPS], key=lambda r: r["number"]):
        full = stats_service.player_heatmap(db, user, storage, event_id, row["stats"]["key"])
        if full is not None:
            maps.append((_name(row), own_half(np.array(full))))
    return maps


def own_half(full: np.ndarray) -> np.ndarray:
    """Fold the heatmap of the whole court onto one half, net on top, peak 1.

    Nobody plays on the opponents' half, so time on both halves means the teams changed
    sides, marked or not.
    DE: Die Heatmap des ganzen Felds auf eine Hälfte falten, Netz oben, Maximum 1. Niemand
    spielt auf der Hälfte des Gegners; Zeit auf beiden Hälften heißt Seitenwechsel.
    """
    middle = full.shape[0] // 2
    # Row 0 is the near end line: turn that half by a flip, the far one by a mirror.
    # DE: Zeile 0 ist die nahe Grundlinie.
    near, far = full[:middle][::-1], full[full.shape[0] - middle :][:, ::-1]
    beside = round((-EXTENDED_COURT[0] - BESIDE_M) / HEATMAP_CELL_M)
    depth = round((9.0 + BEHIND_M) / HEATMAP_CELL_M)
    folded = (near + far)[:depth, beside:-beside]
    peak = folded.max()
    return folded / peak if peak > 0 else folded


def _notes(page: _Page, about_event: str | None, notes: list[dict], floor: float) -> None:
    entries = [("Загалом", about_event.strip())] if about_event and about_event.strip() else []
    entries += [
        (
            f"Розіграш {n['rally_no']}"
            if n["rally_no"]
            else _clock(n["frame_idx"] / (n["fps"] or 25.0)),
            n["text"],
        )
        for n in notes
    ]
    if not entries:
        return
    page.heading("Нотатки")
    for i, (label, text) in enumerate(entries):
        # Keep room for the line that says how many are left out.
        # DE: Platz lassen für die Zeile mit der Zahl der ausgelassenen.
        if not page.note(label, text, floor + (14 if i + 1 < len(entries) else 0)):
            page.text(f"Ще нотаток: {len(entries) - i}. Усі є в застосунку.")
            return


class _Page:
    """A canvas with a cursor that moves down (DE: Zeichenfläche mit Cursor nach unten)."""

    def __init__(self, title: str) -> None:
        for name, file in ((REGULAR, REGULAR_FILE), (BOLD, BOLD_FILE)):
            if name not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(name, str(file)))
        self._buffer = io.BytesIO()
        self._canvas = Canvas(self._buffer, pagesize=A4, lang="uk")
        self._canvas.setTitle(title)
        self._canvas.setAuthor("VolleyTrack")
        self._name = title
        self._number = 1
        self.y = PAGE_H - MARGIN

    def _write(
        self, x: float, y: float, text: str, size: float, font: str = REGULAR,
        color: Color = INK, align: str = "left",
    ) -> None:  # fmt: skip
        c = self._canvas
        c.setFont(font, size)
        c.setFillColor(color)
        draw = {"left": c.drawString, "right": c.drawRightString, "center": c.drawCentredString}
        draw[align](x, y, text)

    def title(self, title: str, below: str) -> None:
        lines = _lines(title, BOLD, 20, WIDTH, 2)
        for line in lines:
            self.y -= 20
            self._write(MARGIN, self.y, line, 20, BOLD)
            self.y -= 4
        self.y -= 11
        self._write(MARGIN, self.y, _fit(below, REGULAR, 10, WIDTH), 10, color=MUTED)
        self.y -= 14

    def score(self, first: Team | None, second: Team | None, score: dict, own: int) -> None:
        """Teams, sets won and the points of every set (DE: Teams, Sätze, Punkte je Satz)."""
        c, height, middle = self._canvas, 74, PAGE_W / 2
        top = self.y
        c.setFillColor(STRIPE)
        c.roundRect(MARGIN, top - height, WIDTH, height, 6, stroke=0, fill=1)
        side = WIDTH / 2 - 70
        for team, x, align in (
            (first, MARGIN + 16, "left"),
            (second, PAGE_W - MARGIN - 16, "right"),
        ):
            name = _fit(team.name if team else DASH, BOLD, 14, side)
            self._write(x, top - 34, name, 14, BOLD, align=align)
        sets = [s for s in score["sets"] if s["points"][0] + s["points"][1] > 0]
        if not sets:
            self._write(middle, top - 34, "рахунок не вказано", 10, color=MUTED, align="center")
        else:
            won = score["sets_won"]
            self._write(
                middle, top - 38, f"{won[own]} : {won[1 - own]}", 26, BOLD, ACCENT, "center"
            )
            shown = [f"{s['points'][own]}:{s['points'][1 - own]}" for s in sets[:MAX_SETS]]
            text = "Сети: " + "   ".join(shown)
            self._write(middle, top - 60, text, 10, color=MUTED, align="center")
        self.y = top - height - 12

    def tiles(self, tiles: list[tuple[str, str, str]]) -> None:
        if not tiles:
            return
        width = WIDTH / len(tiles)
        for i, (value, label, whose) in enumerate(tiles):
            x = MARGIN + i * width
            self._write(x, self.y - 16, value, 16, BOLD)
            self._write(x, self.y - 29, label, 8.5, color=MUTED)
            self._write(x, self.y - 40, whose, 8.5, BOLD)
        self.y -= 50

    def heading(self, text: str, detail: str = "") -> None:
        self.y -= 24
        text = _fit(text, BOLD, 13, WIDTH - (240 if detail else 0))
        self._write(MARGIN, self.y, text, 13, BOLD, ACCENT)
        if detail:
            x = MARGIN + pdfmetrics.stringWidth(text, BOLD, 13) + 10
            self._write(x, self.y, detail, 8.5, color=MUTED)
        self.y -= 8

    def text(self, text: str) -> None:
        for line in simpleSplit(text, REGULAR, 8.5, WIDTH):
            self.y -= 12
            self._write(MARGIN, self.y, line, 8.5, color=MUTED)

    def hints(self, hints: list[str]) -> None:
        self.y -= 4
        for hint in hints:
            self.text(hint)

    def note(self, label: str, text: str, floor: float) -> bool:
        """Write one note, or return False when it would go below ``floor``."""
        indent = 74
        lines = _lines(text, REGULAR, 9.5, WIDTH - indent, MAX_NOTE_LINES)
        if self.y - 13 * len(lines) < floor:
            return False
        self._write(MARGIN, self.y - 13, _fit(label, BOLD, 9.5, indent - 6), 9.5, BOLD)
        for line in lines:
            self.y -= 13
            self._write(MARGIN + indent, self.y, line, 9.5)
        self.y -= 2
        return True

    def table(self, rows: list[list], widths: list[float], divider: int | None = None) -> None:
        style = [
            ("FONT", (0, 0), (-1, 0), REGULAR, 7.5, 8.5),
            ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
            ("FONT", (0, 1), (-1, -1), REGULAR, 9.5, 10),
            ("FONT", (0, 1), (0, -1), BOLD, 9.5, 10),
            ("TEXTCOLOR", (0, 1), (-1, -1), INK),
            ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, 0), "BOTTOM"),
            ("VALIGN", (0, 1), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, LINE),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [white, STRIPE]),
        ]
        # Zeros step back, so the numbers that say something stand out.
        # DE: Nullen treten zurück, damit die aussagekräftigen Zahlen auffallen.
        style += [
            ("TEXTCOLOR", (x, y), (x, y), MUTED)
            for y, row in enumerate(rows)
            for x, cell in enumerate(row)
            if y and cell in ("0", DASH)
        ]
        if divider is not None:
            style.append(("LINEBEFORE", (divider, 0), (divider, -1), 0.8, LINE))
        head_h = 22 if any("\n" in cell for cell in rows[0]) else 13
        table = Table(rows, widths, [head_h] + [13] * (len(rows) - 1), style=TableStyle(style))
        _, height = table.wrapOn(self._canvas, WIDTH, PAGE_H)
        table.drawOn(self._canvas, MARGIN, self.y - height)
        self.y -= height

    def heatmaps(self, maps: list[tuple[str, np.ndarray]]) -> None:
        """Half courts in one row (DE: Feldhälften in einer Reihe)."""
        c, gap = self._canvas, 10
        width = (WIDTH - gap * (MAX_HEATMAPS - 1)) / MAX_HEATMAPS
        scale = width / (9.0 + 2 * BESIDE_M)  # points per metre
        height = (9.0 + BEHIND_M) * scale
        top = self.y - 14
        for i, (name, half) in enumerate(maps):
            x = MARGIN + i * (width + gap)
            self._write(x + width / 2, top + 2, name, 9, BOLD, align="center")
            c.drawImage(ImageReader(_heat_image(half)), x, top - height - 4, width, height)
            left, net = x + BESIDE_M * scale, top - 4
            c.setStrokeColor(MUTED)
            c.setLineWidth(0.6)
            c.rect(left, net - 9 * scale, 9 * scale, 9 * scale)
            c.line(left, net - 3 * scale, left + 9 * scale, net - 3 * scale)
            c.setStrokeColor(INK)
            c.setLineWidth(1.6)
            c.line(left - 0.5 * scale, net, left + 9.5 * scale, net)
        self.y = top - height - 4

    def next(self) -> None:
        self._footer()
        self._canvas.showPage()
        self._number += 1
        self.y = PAGE_H - MARGIN
        self._write(MARGIN, self.y - 8, _fit(self._name, REGULAR, 9, WIDTH), 9, color=MUTED)
        self.y -= 10

    def _footer(self) -> None:
        self._write(MARGIN, 26, "VolleyTrack", 8, color=MUTED)
        right = PAGE_W - MARGIN
        self._write(right, 26, f"Сторінка {self._number}", 8, color=MUTED, align="right")

    def save(self) -> bytes:
        self._footer()
        self._canvas.save()
        return self._buffer.getvalue()


def _heat_image(half: np.ndarray) -> Image.Image:
    """White to the dark accent, one hue, so it also reads on a black-and-white printer.

    DE: Weiß bis dunkles Grün, ein Farbton; auch schwarz-weiß gedruckt lesbar.
    """
    dark = np.array([20, 83, 45], dtype=np.float32)
    share = np.sqrt(np.clip(half, 0.0, 1.0))[:, :, None]  # short stays stay visible
    pixels = (255 + (dark - 255) * share).round().astype(np.uint8)
    image = Image.fromarray(pixels)
    return image.resize((image.width * 4, image.height * 4), Image.Resampling.BICUBIC)


def _lines(text: str, font: str, size: float, width: float, limit: int) -> list[str]:
    """At most ``limit`` lines; what is cut off ends with "…"."""
    lines = simpleSplit(" ".join(text.split()), font, size, width)
    lines = [_fit(line, font, size, width) for line in lines]
    if len(lines) > limit:
        lines = lines[:limit]
        lines[-1] = _fit(lines[-1] + " …", font, size, width)
    return lines


def _fit(text: str, font: str, size: float, width: float) -> str:
    if pdfmetrics.stringWidth(text, font, size) <= width:
        return text
    while text and pdfmetrics.stringWidth(text + "…", font, size) > width:
        text = text[:-1]
    return text.rstrip(" …") + "…"


def _outdated(row: dict) -> bool:
    return row["stats"].get("estimated_s") is None


def _name(row: dict) -> str:
    return f"№{row['number']}" if row["number"] is not None else "без №"


def _decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _minutes(seconds: float) -> str:
    return _decimal(seconds / 60.0)


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def _day(day: date | None) -> str | None:
    return day.strftime("%d.%m.%Y") if day else None
