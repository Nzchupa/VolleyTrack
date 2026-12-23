# VolleyTrack — Decisions log

Decided with the owner on 2026-12-14. Change only with the owner's approval; add a new line with the date.

| # | Decision | Why |
|---|---|---|
| D1 | v1 = local web app on the owner's laptop, single user, no login | Fastest path to a working tool; laptop has an RTX 4050 |
| D2 | Code is multi-user ready from day one (owner_id, get_current_user, Storage, Processor) | v2 adds testers; avoids a rewrite |
| D3 | Login is mandatory in v2 (accounts created by admin, no self-registration) | Testers must not see each other's videos |
| D4 | Everything backend in Python (FastAPI + worker + cv) | CV ecosystem is Python; one language |
| D5 | Frontend: Vite + React + TS (not Next.js) | No SSR needed; easy to wrap in Tauri later |
| D6 | SQLite + SQLAlchemy + Alembic | Zero setup; switch to PostgreSQL later by URL |
| D7 | WSL2 Ubuntu for dev and runtime | Linux tooling, CUDA via WSL, same as future servers |
| D8 | ultralytics for detection, public repo under AGPL-3.0 | Fastest start; detector behind an interface to swap later |
| D9 | supervision ByteTrack for tracking, separate from detection | Detection is resumable on GPU; tracking re-runnable on CPU |
| D10 | Static camera only in v1; motion detected and flagged | Club recordings are mostly static; compensation is v2/v3 |
| D11 | Calibration by any ≥ 4 visible named court points; stats only for visible area | Recordings vary in angle and coverage |
| D12 | Players identified by team + jersey number only, no names | Simplicity and data protection (DSGVO) |
| D13 | Structure: Event (match/training) → ordered videos; team library with jersey + libero colours, "my team" flag | Matches often split into several files; cross-match comparison |
| D14 | Originals copied into the app; "delete media, keep stats" | Reliability; frees disk space later |
| D15 | Trainings processed like matches (no rally detection by default) | Same pipeline, fewer special cases |
| D16 | Processing presets fast / balanced / accurate | Trade speed vs accuracy per video |
| D17 | Rallies: automatic detection + manual correction on a timeline | Needed for formation/tactics; heuristic is imperfect |
| D18 | Track editor in v1: assign number, merge, split, delete (append-only edit log) | Trackers make mistakes; raw data stays intact |
| D19 | Overlay drawn in the browser over the proxy video; MP4 export in v2 | No re-encoding needed in v1 |
| D20 | ~~Ball tracking not in v1 (v3)~~ — replaced by D34 on 2026-12-15 | Separate hard model; v1 works without it |
| D21 | AI analysis in v2, not v1 | Accurate stats first |
| D22 | Excel export (formatted .xlsx) in v1 | Coach-friendly |
| D23 | UI Ukrainian now, German in v2; i18n from day one | |
| D24 | Design: dark black/green with white text + light variant; accent #22C55E; court drawn in theme colours | Owner's preference |
| D25 | Responsive layout from v1; phone access to the server only in v2 (with login) | No auth in v1 → localhost only |
| D26 | v1 stats: player heatmap + numbers, serve formation, rallies, cross-match comparison | Owner's priorities |
| D27 | v2 priorities: login (base) → AI analysis → MP4 export + OneDrive → Modal cloud processing | Owner's priorities |
| D28 | Branch per milestone + PR, Conventional Commits; each milestone split into parts (M<N>a, b, …), one Claude Code session per part, PR after the last part | Owner works with a cheaper model (DeepSeek); short sessions with checks in between are more reliable |
| D29 | Code comments EN + DE, commits EN | Owner's preference |
| D30 | Pose detection (YOLO11-pose: box + 17 keypoints in one pass) replaces box-only detection; boxes or skeletons drawn in the player (2026-12-15, owner) | Steadier foot point (ankles) and jersey crop (shoulders–hips); skeletons wanted for later analysis. Was planned for v2 |
| D31 | Stable player slots: tracklets are stitched offline per team into ≤ 6 (+ libero) slots by time, court position and motion; number assigned once per slot, substitution = new number from a frame; no appearance re-ID in v1 (2026-12-15, owner) | Every lost box gave a new random ID; same-colour jerseys make re-ID weak. Raw tracks stay immutable, slots are derived and editable |
| D32 | Starting lineup per team and set (zones 1–6 → number, libero) gives player slots their numbers by where they stand at the first rally; new `lineups` table (2026-12-15, owner) | Assigning 12 players by hand per video is slow; rotation tracking then follows the lineup |
| D33 | Rendered MP4 export with the overlay moves from v2 (V2.3) into v1; OneDrive stays in v2. Worker job `export`, OpenCV draws the same overlay as the browser, ffmpeg encodes (NVENC if a test encode works, else libx264); options in a JSON sidecar, no schema change (2026-12-15, owner) | Owner wants to share clips with the team now; NVENC keeps a 2-hour render fast on the RTX 4050 |
| D34 | 2026-12-15: ball detection moves into v1 as its own pipeline stage (`ball`, after `detect`). YOLO behind the `Detector` protocol: stock COCO weights, class "sports ball", by default; own fine-tuned single-class weights via `BALL_MODEL`. Trajectory = static-spot filter + constant-velocity linking + gap interpolation + Savitzky–Golay. Ball gives rally start/end and a point-winner *hint* (landing side, in/out); never overrides manual data. TrackNet-style heatmap model stays later | Owner wants the ball now for rallies/score. YOLO is already installed (no new dependency, AGPL-compatible); VolleyVision weights are CC BY-NC-ND → not used; TrackNetV3 (MIT) has only beach-volleyball weights and needs own labelling |
| D35 | Score in v1: point winner per rally entered by hand (one click), score/sets/server/rotation derived from it by the rules; `point_source` ready for ball tracking (2026-12-15, owner) | Coaches want the score next to the court map; deriving keeps it consistent with rally edits |
| D37 | Far half detected a second time on an enlarged crop from the calibration (balanced/accurate), merged with the full frame (2026-12-16, owner) | Far players behind the net got almost no skeletons; a crop gives them ~1.6× more pixels for ~+50–80 % detection time, cheaper than a larger model everywhere |
| D36 | On-court people only: tighter play area (sides 1 m, ends 4 m), seated poses dropped, overflow slots dropped; overlay/minimap/export show players unless "Усі люди". Team = side of the net, colour only overrules when clearly different (2026-12-16, owner) | Real GoPro test: bench and spectators got boxes, both teams in black ended in one team (A1…A13) |
| D39 | Cloud processing on Modal moves from v2 (V2.4) into v1 as an opt-in preset `cloud` («Точний (хмара)»): only the `detect` and `ball` passes run remotely (yolo11x-pose at 1920 + far-half zoom 2.0, yolo11x ball), with the same `cv/` loop and output files; local presets stay the default and work offline. Proxy goes to the owner's own Modal account, removed after the last pass; token only in Modal's own config. Default GPU L40S; time/cost estimate before each run (2026-12-16, owner) | Players and ball still get lost with the models the 6 GB RTX 4050 can run; Modal's $30/month free credits cover test clips easily. L40S costs about the same per frame as L4 but is ~2.5× faster |
| D40 | The track edit log is replayed on every read; splits and merges only renumber tracks, and on a new tracking run the edits are moved to the new tracks by box overlap (2026-12-23, bug review package B) | Edits were keyed to tracker numbers, so "Обробити" put jersey numbers on other people; splits had no visible effect and merged players lost their number in the stats |
| D42 | Headings and big numbers use Roboto Condensed instead of Barlow Condensed; both fonts are bundled (`@fontsource-variable/inter`, `@fontsource-variable/roboto-condensed`, OFL-1.1) instead of loaded from Google (2026-12-23, design review Д3) | Barlow Condensed has no Cyrillic, so it never showed; Sofia Sans Condensed draws д, л the Bulgarian way. Local files work offline and tell no other server about the app |
| D38 | Players clicked at calibration / set start ("Гравці на старті", new `player_anchors` table): clicks boost the detection under them for tracking, pin slots, give numbers and the starting lineup; gaps of one slot up to 4 s and ball flight gaps up to 1 s are bridged with estimates (flagged, never in top speed/sprints, drawn faint). SAM 2 click-tracking stays out (too heavy for 6 GB VRAM) (2026-12-16, owner) | Owner's idea: 12 known anchors give numbers and teams from frame one and help far back-row players; bridged gaps keep players on the map while hidden |
| D41 | Preset `eco` («Економний») for long matches: one pass for players and ball with the models of `accurate`; ball only during play, players every 2nd frame in play and ~5 per second in breaks; optional TensorRT, NVDEC, pauses when the GPU is hot. Play is found by the ball above the horizon line, not by how much people move. TensorRT is an optional script, not a dependency (2026-12-23, owner) | A match of 2 × 45 min keeps the RTX 4050 busy for hours. On the owner's clip people moved as much between rallies as during them (no better than chance), while the ball in the air covered all 5 rallies. Breaks are thinned, not skipped: slots link tracks over ≤ 8 s only, and distance would lose the breaks |
