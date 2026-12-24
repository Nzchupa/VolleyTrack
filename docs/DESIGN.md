# VolleyTrack — Design system

Owner's choice: **dark analytics tool, black + green, white text**. Light theme is the daytime variant
of the same idea. Theme toggle: `Темна / Світла / Як у системі` (default: Темна).
`docs/design/prototype.html` is a **layout reference only** (video + minimap + player panel + AI panel);
its blue/orange colours are obsolete — use the tokens below.

## 1. Colour tokens (`frontend/src/styles/tokens.css`)

| Token | Dark | Light | Use |
|---|---|---|---|
| `--bg` | `#0A0F0C` | `#FFFFFF` | page background |
| `--surface` | `#111814` | `#F4F7F5` | cards, panels |
| `--surface-2` | `#17211B` | `#E9F0EB` | inputs, hover, nested panels |
| `--border` | `#24332A` | `#D5E0D8` | dividers, outlines |
| `--control-border` | `#647D6D` | `#748679` | borders of inputs and outline buttons, at least 3:1 on every surface |
| `--text` | `#FFFFFF` | `#0A0F0C` | primary text |
| `--text-muted` | `#A3B3A8` | `#4B5B51` | secondary text |
| `--accent` | `#22C55E` | `#22C55E` | primary buttons, active nav, focus ring, highlights |
| `--accent-hover` | `#16A34A` | `#16A34A` | |
| `--accent-text` | `#22C55E` | `#15803D` | green **text** (light theme needs darker green for contrast) |
| `--on-accent` | `#04130A` | `#04130A` | text/icons **on** green buttons (white on #22C55E fails contrast) |
| `--danger` | `#EF4444` | `#DC2626` | destructive |
| `--warning` | `#F59E0B` | `#B45309` | unreliable segments, calibration error |
| `--info` | `#38BDF8` | `#0369A1` | info badges |
| `--ball` | `#FACC15` | `#FACC15` | ball marker + trail on the video (same in both themes, drawn over the picture) |
| `--box-unknown` | `#E5E7EB` | `#E5E7EB` | box of a player without a team, drawn over the picture |
| `--focus` | `#22C55E` | `#15803D` | 2 px focus outline, 2 px offset |

Court rendering (minimap, heatmaps, calibration diagram, formation):

| Token | Dark | Light |
|---|---|---|
| `--court-floor` | `#0F1A14` | `#E3EDE6` |
| `--court-free-zone` | `#0B130E` | `#F1F6F2` |
| `--court-line` | `#FFFFFF` | `#0A0F0C` |
| `--court-net` | `#FFFFFF` (4 px) | `#0A0F0C` (4 px) |
| `--court-invisible` | `rgba(255,255,255,.06)` hatched | `rgba(0,0,0,.06)` hatched |

Teams: use each team's `color_primary` from the database for dots, boxes and labels. Draw labels with
auto contrast (white or `#04130A`, whichever has higher contrast). If two teams' colours are closer than
ΔE 20, render team B with a white outline ring. Fallback colours: team A `#22C55E`, team B `#60A5FA`.

Heatmap scale (sequential, transparent at zero): `transparent → #14532D → #22C55E → #FDE047 → #F97316`
(tokens `--heat-1` … `--heat-4`).

Chart series (Порівняння): `--chart-1` … `--chart-8`, one set per theme. The order is fixed: neighbours
were checked for colour-blind readers, so do not sort or insert colours.

Canvas code must read colours from CSS variables (`getComputedStyle`) and redraw on theme change.

## 2. Typography

- Both fonts are bundled with the app (`@fontsource-variable/*`), nothing is loaded from Google (D42).
- UI: **Inter** (400/500/600), fallback `system-ui, sans-serif`. Body 15–16 px, labels 13–14 px.
- Numbers and headings: **Roboto Condensed** (600/700) — big stat values, page titles, scoreboard-like
  figures. Always `font-variant-numeric: tabular-nums` for tables and live values.
- Page title 28–32 px; section title 20–22 px; big stat value 32–44 px with unit in 14 px muted Inter.
- Units always shown: `м`, `м/хв`, `км/год`, `%`, `с`. Numbers via `Intl.NumberFormat('uk-UA')`.

## 3. Shape, spacing, elevation

- Radius: 10 px (cards), 8 px (inputs, buttons), 999 px (badges, chips).
- Spacing scale 4/8/12/16/24/32 px. Card padding 16 px (mobile 12 px).
- No drop shadows in dark theme; borders instead. Light theme: 1 px border + very soft shadow allowed.
- Minimum touch target 44 × 44 px.

## 4. Components (shadcn/ui, themed with tokens)

Button (primary = accent with `--on-accent` text; secondary = surface-2; ghost; destructive), Input,
Select, Dialog (all destructive actions), Tabs, Table, Badge (status colours), Progress, Tooltip,
Toast, Slider (frame picker), DropdownMenu, Sheet (mobile panels), Skeleton (loading).

Status badges: `imported` muted · `proxy_ready` info · `calibrated` info · `processing` accent with
spinner · `processed` accent · `failed` danger · media deleted: muted with icon.

Icons: **lucide-react**, 18–20 px, stroke 1.75.

## 5. Key visual patterns

- **Video player**: 16:9 container on `#000`, canvas overlay. Boxes 2 px in team colour, selected player
  3 px `--accent` + label with `--on-accent` text. Labels: `#ID · №N` (number once assigned).
- **Timeline** under the video: rallies as green bars (`--accent` 70 % opacity), camera-motion segments
  as `--warning` hatched bars, playhead white/ink line; drag handles 12 px.
- **Minimap**: court vertical on mobile, horizontal on desktop side panel when space allows; dots with
  jersey numbers; selected player trail (last 3 s) in `--accent`.
- **Zone grid**: 3 × 2 cells per half, net edge bold, cell fill = accent with opacity ∝ value, value
  centred in Roboto Condensed.
- **Lines on a court** (attack map, receptions): SVG instead of canvas, as every line can be clicked; the
  result is a shape as well as a colour, and a list beside the map serves the keyboard.
- **Player tables**: units in the headings, numbers right-aligned, thin bars under the main columns. On a
  phone they stay tables with the key columns; the rest is in the player's card under the row.
- **Two teams in a chart**: jersey colours when both show on the surface and differ, else `--chart-1` and
  `--chart-3`; the side (left/right, up/down) says the same.
- **Unreliable data** (camera moved, low visibility): `--warning` icon + tooltip; values in muted text.
- **Empty states**: one line of text + one primary action (e.g. "Ще немає подій" + "Нова подія").

## 6. Layout and breakpoints

| Width | Layout |
|---|---|
| < 640 px (mobile) | single column; bottom navigation (5 items); video full width; minimap and stats stacked below; tables become stacked cards |
| 640–1023 px (tablet) | single column with wider cards; top navigation bar |
| ≥ 1024 px (desktop) | left sidebar 240 px (collapsible to icons); event view: video 2/3 + side panel 1/3 (minimap, selected player) |

Max content width 1440 px. All screens must work at 375 px width without horizontal scroll (only
tables/timelines may scroll inside their own container).

## 7. Motion and accessibility

- Transitions 150–200 ms ease-out on hover/focus/tab changes; none on data canvases.
- Respect `prefers-reduced-motion`.
- Text contrast ≥ 4.5:1 for body, ≥ 3:1 for large numbers. Keyboard: all actions reachable; track
  editor has shortcuts (`A` assign, `M` merge, `S` split, `Del` delete, `Ctrl+Z` undo, `←/→` frame step,
  `Space` play/pause).
- Sizes are in `rem`: the setting "Розмір тексту" scales the root to 112.5 % or 125 %.

## 8. Words and guidance

The app is for coaches and players, not for IT people.

- One next step at a time: say what to do, why, and offer one main button. Rarely used controls go into a
  menu or a folded panel; keys are a shortcut, never the only way.
- Plain words, always "ви". In the interface write:

| Not | But |
|---|---|
| калібрування, калібрувати | розмітка поля, розмітити поле |
| черга, джоб | обробка |
| пресет | якість обробки |
| редактор треків, трек | виправити гравців, шматок (руху) |
| слот | гравець A3 |
| медіа | файл відео |
| експорт, рендер | зберегти відео |

- A hint must be readable without hovering: under the control, not only in `title`.
- Before something is deleted, say what is lost and what stays.
