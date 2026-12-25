# M0–M8 review fixes — log

Branches: `fix/m0-m8-review` (items 1–11), `claude/project-thread-wigure` (items 12–17, A, B). One Conventional Commit per numbered item; checks stay green.

## Fixed (items 1–11)

1. **Job dependencies** — chain jobs are only claimed when their predecessor is done; proxy jobs are
   preferred over GPU jobs. Failing/cancelling a job cancels downstream ("upstream failed"); retry
   re-queues them; the worker re-checks status before writing done/failed.
2. **process guard** — `POST /videos/{id}/process` returns 409 without proxy/calibration; the EventPage
   disables Process until calibrated and adds a preset select (default from settings).
3. **/ws/jobs shape** — sends the JobOut shape (id/video_id/kind/preset/status/progress/stage/error);
   frontend test asserts `job.kind` renders.
4. **Edits affect stats** — postprocess loads non-undone track_edits into `apply_edits`; edits/undo
   enqueue postprocess+stats; undo reverts `Track.hidden`; `populate_tracks` preserves assignments.
5. **Player-keyed stats** — `compute_stats` keys assigned tracks by `player:<team>:<number>` and
   unassigned by `track:<id>`; event_stats/compare/player_stats/Excel never sum unassigned across
   videos.
6. **Team assignment + camera motion** — worker runs jersey-colour assignment (stores team_id/
   confidence) and camera-motion detection (stores rows, passes segments to compute_positions);
   referees are kept with `hidden=True`.
7. **Detection checkpoint** — stores preset/model/stride, starts fresh on mismatch/completion, and
   commits job.progress/stage via a progress callback.
8. **CI** — installs ffmpeg on the backend runner.
9. **Worker logging** — `logger.exception("job %s (%s) failed", id, kind)`.
10. **Install docs** — `uv sync --extra gpu` documented (CLAUDE.md §4, README already); dev.sh warns
    when ultralytics is missing.
11. **half deprecation** — `UltralyticsDetector` uses `quantize=16` instead of the removed `half=True`.

## Fixed (items 12–17 + real-video bugs A/B) — branch `claude/project-thread-wigure`

A. **Track job `IndexError: index 19 is out of bounds for axis 0 with size 19`** — supervision's
   `ByteTrack.update_with_detections` returns only the matched detections, in its own order.
   `track_video` indexed the input arrays with those positions, which crashed whenever a box
   stayed unmatched and could also attach the wrong box to an id. Boxes/conf are now read from the
   tracker output. Regression test: `test_track_video_handles_unmatched_detections`.
B. **Detect "done" with `0 frames @ 0.0 fps`** — the resume heuristic (`last_frame_idx <
   container frame count - 1`) resumed passes that had already finished when the container
   over-reports its frame count, so the "resumed" run decoded nothing. The checkpoint now stores
   `complete` and `frames_done`; only an explicitly incomplete pass with the same config is
   resumed (old checkpoints start fresh). The job stage shows total frames (resumed included) and
   boxes; progress is stride-aware. A detect job with 0 frames or 0 detections now fails instead
   of being marked done.
   Also found: `LocalGPUProcessor.process` called `db.refresh(job)` before committing, which
   (autoflush off) threw away the `done`/`failed` status and the final stage. It now reads the
   stored status with a query and keeps pending changes. Tests: `test_detect_job_status_reflects_result`.
12. **Reader thread** — sentinel is sent with bounded waits (no deadlock when the detector raises);
    decode errors are handed to the main thread and fail the job (last chunk stays resumable).
13. **filter_tracks duration** — from the `t_s` span + one frame, not the row count.
14. **SQLite** — `busy_timeout=5000`, `journal_mode=WAL`, `synchronous=NORMAL` per connection.
    **`foreign_keys` NOT enabled** (see Known issues).
15. **Rallies** — trainings skip auto detection; manual rallies are kept and appear in stats.json,
    event stats and Excel; `serving_team_id` = team (assigned player, else jersey colour) of the
    track behind an end line within ±1 s of the rally start. Excel rally sheet uses the video fps
    and shows video + serving team.
16. **Owner scoping** — `assign_track` returns 404 for a team of another owner.
17. **Small** — job/video status badges translated (`job.status.*`, `event.videoStatus.*`);
    `scipy` declared directly; `/frame` uses a per-request temp file; `video.status = "failed"`
    when any job of the chain fails.

## Known issues / not done

- **SQLite `foreign_keys=ON`** is still off, but the delete paths no longer leave dangling rows
  (see "Delete paths" below; tests pass with enforcement on). Switching it on is the next step.
- SPEC §5.8 "rally detection can be enabled manually per video" for trainings needs a new column;
  not added (schema change). Trainings get manual rallies only.
- `serving_team_id` is not resolved for merged tracks (`m<N>` ids) — no single raw track behind them.
- `job.stage` texts ("detecting 120/3000", "N frames @ X fps") are still English from the backend.
- ByteTrack still is not fed frames that had zero detections (documented limitation in `track.py`).

## Delete paths (owner report: "deleting does not work")

Checked end to end (button → API → DB → files). What was wrong:

- **Queue**: no way to remove a job at all; cancelling a *running* job only changed the row while
  detection kept the GPU busy to the end; deleting a video while its job ran crashed the worker.
- **Event delete**: removed only the event row. Videos, jobs, tracks, rallies and all files stayed;
  the jobs kept showing (and running) in the queue. On the event page the deleted event also stayed
  in the events list until reload (query not invalidated).
- **Video delete**: removed files, but jobs/tracks/edits/rallies/calibration/camera-motion rows stayed.
- **Team / player delete**: left `events.team_a/b_id`, `tracks.team_id/player_id`,
  `rallies.serving_team_id` pointing at nothing; team players stayed.
- **Track editor delete**: worked in the DB (track hidden), but the list showed the track unchanged.
- **Delete media**: left queued jobs that then failed without the proxy.
- No confirmation before deleting events, videos, teams, players.

### Cascade rules (implemented in services; proposed for `ON DELETE` when FKs are enabled)

| Deleted | Removed with it | Cleared (set NULL) |
|---|---|---|
| Event | its videos (and everything a video removes), files | — |
| Video | jobs, tracks, track_edits, rallies, calibration, camera_motion, files | — |
| Team | its players | events.team_a_id/team_b_id, tracks.team_id (+confidence), tracks.player_id of its players, rallies.serving_team_id |
| Player | — | tracks.player_id |
| Job (finished only) | — | — |
| Media only | original, proxy, thumb, calib frame; open jobs cancelled | — |

Teams/players are a library and survive event deletion. Stats JSON written before a team/player
delete keeps the old keys until the stats job runs again.

To enable FKs: add `PRAGMA foreign_keys=ON` in `configure_sqlite`, and (optionally) an Alembic
migration that adds the same rules as `ON DELETE CASCADE / SET NULL` plus a one-off cleanup of
orphans that older versions left behind — the cleanup deletes rows, so it needs the owner's OK.

## Postprocess "hangs" (owner's 124 s GoPro clip, 74k boxes)

Not a hang: the worker used ~10 cores for 15+ minutes. Team colour sampling read up to 30 frames
per raw track with a seek each (`cap.set(POS_FRAMES)` + `read`). On a 1080p H.264 proxy a seek
decodes from the previous keyframe: measured ~0.29 s per seek vs ~0.002 s per frame read in order.
With hundreds of raw tracks that is thousands of seeks (hours). Benchmark on a 20 s 1080p clip,
200 tracks: old 7.6 s per track (≈25 min), new 2.2 s for all 200.

- `sample_jersey_colors` and `detect_camera_motion` now plan the frames they need and read the
  video once, front to back (`grab`, decode to an image only for planned frames).
- Postprocess reports stages with progress: camera motion (0–40 %), filtering, positions,
  team colours (55–100 %); cancel works during the video passes.
- Worker crash from the log (`PendingRollbackError` after a deleted job row): the job id is read
  once up front and the session is rolled back before logging.
- Idle CPU of the `uvicorn` reloader (~67 % on WSL): the Windows launcher no longer uses
  `--reload`; `dev.sh` watches only `src/`. Not reproduced here (cloud Linux shows ~1 %), so this
  is the likely cause, not a proven one.

## Stats, back buttons, processing ring (after GoPro test 2)

- **Stats looked empty.** `cv/stats.compute_stats` keyed rows by player but overwrote earlier tracks
  of the same player instead of merging them, and assigned players had no `track_id`, so the heatmap
  stayed blank. Now positions are grouped per player first (`track_ids` lists all merged tracks),
  and `services/stats.event_stats` sums time/distance across videos correctly.
- Players tab: sorted by time on court, short unassigned fragments (< 10 s) hidden behind a toggle,
  and a hint with a link to the track editor while no numbers are assigned.
- Formation / Rallies tabs: explain why they are empty (no rallies detected; trainings skip auto
  detection) instead of showing nothing. Rallies table shows the serving team.
- "Назад" button (`components/BackButton.tsx`) on Event, Calibration, Track editor and Queue pages:
  goes back in history, falls back to the parent page when opened directly.
- Processing ring (`features/jobs/ProcessingRing.tsx`) on each video row: five segments
  proxy → detect → track → postprocess → stats, current stage + percent; jobs poll every 2 s while
  something runs. Video row now wraps on narrow screens.
## Boxes lose players and flicker (owner's screen recording, 15.12)

Seen on stills from the recording only. Causes found and fixed:

- **Draw rate (main visible cause).** The player redrew boxes only on `timeupdate`, which fires
  ~4× per second, so boxes jumped and trailed the players. Now drawn on every presented frame
  (`requestVideoFrameCallback`, fallback `requestAnimationFrame`); frame = `floor(t·fps)`, not
  `round`; a missing frame holds the previous boxes for ≤ 2 frames; the next 20 s window is
  prefetched 5 s before the edge (boxes vanished while it loaded); boxes are mapped into the
  letterboxed picture (non-16:9 videos were shifted).
- **Detector conf 0.25 = ByteTrack threshold.** ByteTrack keeps tracks alive with boxes between
  0.1 and its activation threshold, but the detector dropped them all. Detector conf is now 0.1;
  new tracks still need conf ≥ 0.35.
- **ByteTrack settings in seconds:** lost-track buffer 2 s (was 1 s), a track is confirmed after
  0.1 s (no one-frame ghost boxes), frames with no boxes are fed as empty frames (lost tracks did
  not age, Kalman skipped time).
- **Overlay fills gaps on read:** per track, gaps ≤ 1 s are linearly interpolated and drawn dashed
  (`[track_id, x1, y1, x2, y2, interpolated]`). `tracks_raw.parquet` is not changed.

Needs **re-processing** ("Обробити") for the detector/tracker changes; the frontend and the gap
filling work on already processed videos.

Inherent / not fixed here: far-court players are small after the wide GoPro lens (ultralytics
misses some of them at imgsz 1280; `accurate` preset helps), players fully hidden behind others at
the net for > 2 s get a new id (merge in the track editor), the overlay shows raw ids and ignores
track edits (SPEC applies edits on read — follow-up), spectators beside the court get boxes too.

## Skeletons, stable player slots, numbers on the map (owner's requests, 15.12)

- **Pose detection (D30):** presets use `yolo11{n,s,m}-pose.pt`; keypoints are stored in the
  detection and track Parquet (`kp`, nullable, so old videos still load). Court position uses the
  ankles, jersey colour the shoulder–hip rectangle; both fall back to the box. Player toggle
  "Скелети"; keypoints are fetched only when it is on.
- **Slots (D31, SPEC §5.6a):** `cv/identity.py` stitches tracklets per team into ≤ 6 (+ libero)
  slots; `identities.json` is derived each postprocess; manual `identity` edits are applied on
  read. Measured on synthetic 60 s scenes (12 players, 5 random losses of 0.3–3 s each):
  12 slots, 95–100 % of tracklets in the right slot.
- **Labels:** overlay, minimap and track editor show the jersey number, else the slot (A3),
  never the raw tracker number. Click a circle on the minimap → team + number for the whole slot,
  "Заміна з цього моменту" = the new number only from the current frame on.

Assumptions: team letters A/B follow "my team" first, then name. The pose model's box quality for
far players is close to the plain detector but not identical (not measured on GPU here). The
anchor point the owner asked about ("точка на корпусі") is the torso centre
(`keypoints.torso_center`); ByteTrack still associates by box IoU, its own design.

Needs **re-processing** (new model is downloaded on first run, ~20 MB for `s`).
Known issues: long absences (timeouts, players leaving the frame) can land in a wrong slot — fix
with "Перенести в слот" in the editor; substitutions are not detected automatically.

## Starting lineup (owner's request, 15.12)

- New `lineups` table + migration `b7c1d2e3f4a5` (D32, SPEC §5.6b). Panel "Стартова розстановка"
  under the court map: team, numbers in a 4-3-2 / 5-6-1 grid, libero, "Новий сет з поточного
  моменту". Saving assigns numbers to the slots standing in those zones at the first rally.
- Limits: the libero slot is not found automatically; a slot whose track starts before a set
  start keeps the earlier set's number for that track; after re-processing press "Застосувати".

## People off the court, teams in the same colour (owner's GoPro test, 16.12)

Seen on the test clip (corner camera, both teams in black): the player and the MP4 export drew
all raw tracks (bench, spectators), every player landed in one team (A1…A13), no auto rallies.
- Play area tighter (sides 1 m, ends 4 m); tracks seated in ≥ 60 % of judgeable frames dropped.
- Teams by side of the net; near team from calibration ("Команда на ближньому боці"), else from
  colours; a clearly different colour still wins (side switch). Only the event's two teams.
  Colours are sampled for kept tracks only (shorter "team colours" stage).
- More overlapping slots than capacity → keep those with the most time on the court.
- Overlay, minimap and MP4 export show players only; toggle "Усі люди" / export option.
- Rally activity uses only positions on the court ± 1 m.
- Needs re-processing ("Обробити"; the whole pipeline runs again, detection included).
- Assumption: near side = y < 9 m (SPEC §5.2); if the calibration points were placed with the
  far end line as y = 0, set the near team to the other team.

## Far team behind the net (owner's GoPro test, 16.12)

- Balanced/accurate run a second pass on the far half, cropped from the calibration and enlarged
  ~1.6× (D37, SPEC §5.4). Queue shows `… boxes, far half WxH px` when it is used.
- Calibrate **before** "Обробити": without a calibration the crop is skipped.
- Cost not measured on the RTX 4050 (no GPU here); expected +50–80 % detection time.
- Not changed: ByteTrack still needs conf ≥ 0.35 to start a track; the enlarged crop should raise
  far players' confidence. If they still flicker, lowering the start threshold is the next step.

## Ball (owner's GoPro test, 16.12)

- MP4 export now draws the ball (option "М'яч", on by default); before it never did.
- Up to 10 candidates per frame (was 5): spare balls could crowd out the ball in play.
- Blurred balls kept up to aspect 3.5 (was 2.5).
- Calibrated videos: candidates outside the court volume are dropped. For a camera close to the
  court (owner's corner GoPro) that volume covers almost the whole frame, so this helps little
  there; it matters for cameras in the stands.
- `scripts/ball-frames.py`: frames + pre-labels for fine-tuning (docs/BALL.md §2). Fine-tuning on
  own frames is still the main lever; not done here (needs labelling by the owner).
- Re-run "Знайти м'яч" to use the new candidate count; the trajectory filters apply then too.

## Re-test after PR 24 (16.12)

Seen on the re-test overlay: bench/spectators gone, teams split A/B; but the far back row still
had no skeletons, players at the net switched teams (e.g. #7 B2 → A3), the ball was followed in a
bench person's hands, trails jumped from the flight down to the net/a player, and the serve toss
right in front of the camera was not marked.
- Side of the net from foot points ≥ 1.5 m from the net; net-only tracks inherit from a neighbour.
- ByteTrack start bar 0.35 → 0.28 (activation 0.18), confirmation 0.1 → 0.3 s. Not verified on
  the video: if the back row is still missing, check "Усі люди" (filtered vs not detected).
- Ball: size limit 6 %, tighter linking gate and gap, bridges must fit the flight direction,
  balls held by people off the court dropped; trajectory rebuilt after postprocess.
- Needs "Обробити" again (tracking changed).

## Assumptions

- Item 5 keys players by `player:<team_id>:<number>` internally; the frontend renders the `label`
  (`№<number>` / `#<track_id>`).
- Item 1 uses `created_at` ordering within a video (set explicitly in `enqueue_process` to avoid ties).

## How to verify

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run pytest -q   # 108 passed
cd ../frontend && pnpm lint && pnpm typecheck && pnpm test && pnpm build               # all pass
```

## Fixes from the browser test 2026-12-16 (report: test-report-2026-12-16)

- Visible polygon is clipped to the floor side of the homography horizon. Corner cameras see
  the far wall, so the horizon is inside the frame; before, every position was "not visible"
  and stats, rallies, lineup and Excel were all zero. Postprocess now recomputes the polygon
  from H, so old calibrations are fixed by any re-run of postprocess.
- Calibration screen loads the saved points, frame and near-side team; hint when only 4 points.
- Track edits: a still-queued postprocess is reused (no duplicate refresh jobs); camera motion
  and jersey colours are cached in `postprocess_cache.json`, so an edit no longer rescans video.
- Track thumbnails: per-track parquet read, disk cache (`thumbs/`), max 2 decodes at once,
  `loading="lazy"` in the editor.
- Track editor: action panel beside the list and sticky (above the list on phones); slots first;
  fragments < 1 s without a slot hidden behind a toggle; "Без номера" for slots without a number.
- Events without teams: slots split by side of the net (A near, B far, 6 each); stale automatic
  team guesses are cleared on postprocess. Compare page explains when no numbers are assigned.

### How to verify
- Pull, restart (stop.bat → start.bat). On "тест 1" press "Обробити" again (or any track edit
  then undo): "Гравці" shows minutes/metres, "Розіграші" lists rallies.
- Open "Калібрувати": the 4 saved points and the near-side team are shown.
- Open the editor: page and API stay responsive while thumbnails load; panel is on the right.

## Code review 2026-12-22, package A: cloud and queue

- Cloud: "not finished yet" (builtin `TimeoutError`) was read as a failure, so every cloud run
  failed after ~3 s while the GPU kept billing. Connection loss now waits up to 30 min and keeps
  the call; the 24 h limit starts a new call from the checkpoint; remote errors come back as values.
- The deployed function name contains a hash of the cloud code: not deployed / outdated is noticed
  before the upload (also in the estimate dialog). **A new `modal deploy` is needed once.**
- The worker removes the video from Modal as soon as no cloud job needs it, also after failure,
  cancel, crash or deleting the video (markers in `data/cloud/`).
- Queue: a job waits only for earlier work that will still run (a cancelled run no longer blocks
  later edits/exports); a failure stops only its own chain; retry restarts the failed step first;
  a second run of the same video is refused (409) and the button is disabled.
- A failed or cancelled re-process keeps the video "processed" with its old results.
- One worker per data folder (`data/worker.lock`); `start.bat` restarts a half-running app.
- `checkpoint.json` is written atomically; an unreadable one starts the pass fresh.
- Queue page shows error texts, reconnects, and polls while the socket is down; the event page
  refreshes after "Обробити" and when processing ends.
- Not tested against real Modal, nor `start.bat` on Windows.

## Code review 2026-12-22, package B: lost manual work

- Processing a video again keeps numbers, merges, splits and deletions on the same people
  (D40): each new tracking run numbers people differently, and edits used to hit whoever got the
  old number. Slot moves (A3 → B4) are not carried over. Queue shows "edits kept X/Y".
- Split gives two real tracks that can be numbered; merged tracks keep number, slot, team and
  boxes; restoring a filtered or referee track works; undoing a number removes it.
- Undo last works after a page reload, step by step, and takes back a whole slot or lineup at once.
- Rallies: any track edit used to bring back deleted auto rallies and reset moved bounds.
- Editor: choose what to merge with and where to split; keys no longer fire inside fields and
  buttons (Enter on "Видалити" also assigned a number).
- Lineup: editing keeps its start and never leaves a copy; "Додати" opens an empty form.
- Calibration: a copied calibration is shown at once (saving used to overwrite it with the old
  points); clicked players stay when the frame slider moves.
- A merge reads no video again, a split only its own piece (jersey colours cached per piece).
- Tested on synthetic tracks, not on a real re-processed match.

### How to verify
- Give a player a number, press "Обробити": the number is on the same person, the "Трекінг" line in
  the queue ends with "edits kept 1/1".
- Delete an auto rally, make any track edit, wait for the queue: the rally stays deleted.

## Code review 2026-12-22, package C: wrong numbers

- Events with several videos: zones are weighted by time over all videos, "Порівняння" uses all
  videos of an event (it kept the last one), the heatmap covers all tracks and videos of a player.
- Two tracks on one player no longer count time and distance twice; two short runs with a gap
  between are not one sprint.
- Calibration: one misplaced point of five or more no longer bends the court (threshold was 3 m
  instead of pixels). A new calibration recomputes a processed video by itself; a copied one is
  scaled to the video's resolution.
- Camera motion is also checked before the calibration frame; a covered or turned camera counts.
- Rallies: none runs through seconds without visible players, none overlap; clips shorter than 1 s
  no longer crash the stats. Landing point is where the ball touches the floor, not its centre.
- Videos keep upload order and can be moved (all had index 0); track edits work after "Видалити медіа".
- Excel: "Розстановка" is filled, all headers are Ukrainian. Compare chart: no point for a match the
  player missed (was 0 m).

### How to verify
- After any track edit or a new "Обробити": compare a player's distance and zones before and after.
- Event with two videos: the player's minutes in "Гравці" are the sum of both.

## Code review 2026-12-22, package D: matches of 1–2 hours

- Memory: tracks, positions and ball candidates are read as columns (`cv/rows.py`) instead of one
  Python dict per row. Synthetic 2-hour match (2.4 M boxes, 14 people), all CPU steps after
  detection: 2.3 GB peak and about 32 s. The old code took 1.1 GB for a 10-minute one, growing with
  length. Same statistics as before on that 10-minute match.
- MP4 export keeps about a minute of overlay in memory instead of the whole match.
- Slots A1–B6: joining the closest tracks first could end with no slot free for a real player; such
  teams are now also filled in order of appearance, and the better result counts.
- Minimap reads only the seconds it shows and loads the next piece ahead; `positions.parquet` is
  sorted by frame. The overlay no longer asks for the next piece on every time update.
- Postprocess commits before each slow step, so saving in the app no longer waits for it.
- Transcoding and tracking show progress and can be cancelled; files appear only when complete.
- Upload: progress stays when leaving the page, "Скасувати", warning before closing the tab; a
  failed upload leaves no file behind.

### How to verify
- "Обробити" a long video, meanwhile save something in "Команди": it saves at once.
- "Черга" → cancel a running "Проксі": it stops within seconds, "Повторити" works.
- Start an upload, open "Події" and come back: the progress is still there.

## Code review 2026-12-22, package E: export, screens, API

- MP4 export: the picture is no longer cut where the sound track ends (missing sound is silence),
  and an export with missing frames fails with a reason instead of ending as "Готово".
- Bad input gives a readable refusal instead of a crash (500): duplicate jersey number, number
  outside 1–99, bad colour, rally that ends before it starts, unknown or collinear court points,
  frame past the end, team of another owner, required field set to null.
- Every screen tells "could not be loaded" from "nothing here yet" and offers "Спробувати ще".
  Error messages are Ukrainian sentences; raw JSON is never shown.
- Calibration: a click counts only for the frame that is really on screen, the slider loads only the
  frame it rests on and ends at the last frame, the zoom stays when the frame changes. A frame is now
  exactly the asked one (29.97 fps videos could show the next one).
- Another video of the event opens with a fresh player: time, picked player and lineup draft are reset.
- Deleting a team also clears the near side in calibrations and the point winner of rallies.
- Not done, needs the owner's OK: `foreign_keys=ON` with a one-time cleanup of orphan rows.

### How to verify
- "Команди": add number 7 twice, the second time says that the number is taken.
- Stop the app window with the API, open "Події": an error with "Спробувати ще", not "Ще немає подій".
- Calibration: drag the slider quickly; "Кадр завантажується…" until the picture matches the number.

## Design review 2026-12-22, package 1: interface bugs

Numbers are those of the design report. Б1, Б2, Б3, Б7 and Б8 were already fixed by PRs 29–32.

- Б4 "Події" on a phone: the title has its own line and no longer runs under the badge and buttons.
- Б5 Heatmap: colours of `docs/DESIGN.md`, transparent where the player hardly was, no grid of squares.
- Б6 Minimap: 2–3 m around the court are visible, so servers and players on the lines are not cut;
  the net is thicker than the lines.
- Б9 Lineup panel: a long team name wraps instead of pushing "Видалити" out of the card.
- Б10 "Порівняння": readable tooltip in both themes, "Зона 1…6" and "Макс. швидкість, км/год" instead
  of `z1` and `speed`; series colours are tokens per theme.
- Б11 Maps, heatmap and calibration frame redraw at once when the theme changes.
- Б12 Timeline: the rally under the playhead has "Видалити розіграш" with a confirmation (it was a
  10 px button shown only on mouse hover, deleting at once).
- Б13 The play button returns to "play" when the video ends or is stopped by a media key.
- Б14 No sideways scrolling at 375 px; "Налаштування" fits in the bottom menu.
- Б15 The mouse wheel over the calibration frame only zooms, the page stays.
- Д1 The open tab and the current page in the bottom menu are green.

### How to verify
- "Гравці" → click a player: heatmap only where the player was. Switch the theme: it follows at once.
- Player: seek into a rally, "Видалити розіграш" appears under the timeline and asks first.
- Calibration in a low window: turn the wheel over the frame, the page must not move.

## Design review 2026-12-22, package 2: what to do next

- З1 The event shows "Що потрібно для статистики" until all is done: videos, teams, calibration,
  processing, numbers (n of 12), rallies. The next step has the green button that leads there.
- З2 "Черга": one card per video with its event (link) and file name, Ukrainian step and preset names,
  percent, time left. Finished steps are folded under "Попередні кроки". The time left is measured
  while the page is open, so it appears after about 8 seconds.
- З14 Empty screens say what is missing and have a button for it. A search without results is no
  longer "Ще немає подій".
- З15 A failed step says what failed in words, the raw message is under "Технічні подробиці"
  (unreadable file, video card out of memory, disk full have their own texts).
- З10 (part) "Редагувати" also in the event header.
- API: job lists (`/jobs`, `/ws/jobs`) also carry `event_id`, `event_title` and `video_name`. No schema
  change.

### How to verify
- Open a match with an uncalibrated video: "Калібрувати" is green; after saving, "Обробити" is.
- Start "Обробити", open "Черга": event name, step with percent, soon "ще приблизно …".

## Design review 2026-12-22, package 3: player and track editor

- З3 The track editor has the video. Choosing a track (list, ↑ ↓ or a click on the player) jumps to it;
  "Розділити" cuts at the frame on screen; a join button marks the tracks that can be merged with the
  chosen one; "Журнал змін" lists every manual change and takes back any single one.
- Shortcuts of `docs/DESIGN.md` §7 (A, M, S, Del, Ctrl+Z, ← →, space), independent of the keyboard layout.
  Shift + ← → jumps 5 seconds.
- З4 Player: time and length, previous/next rally, space and arrows.
- З5 "Розіграші" → "Дивитися" opens the rally in its video.
- З6 The address keeps the tab, the open video and its time: reload and "Назад" return there.
- З8 A click on a player in the video opens the number form right under the player.
- Д2 Boxes and numbers in the team's colour, the chosen player in green, players without a team in gray.
- Editor: "Видалити" turns into "Відновити" for a deleted track (one button instead of two).

### How to verify
- Player: click a player, type a number, Enter. The label on the video changes.
- Editor: choose a track, stop where it jumps to another person, press S. Then undo it in "Журнал змін".

## Design review 2026-12-22, package 4: look, accessibility, comfort

- З7 Calibration: every placed point has ×; unsaved changes are named and asked about before leaving
  (Назад, links, closing the tab); the court diagram shows in green what the camera sees.
- З9 "Розстановка" covers the rallies of all videos, can show one serving team only, steps with ‹ ›
  and opens the rally in the player.
- З10 Teams in the event header; the event list shows the number of videos and how many are processed.
- З11 Several files at once or by drag and drop, sent one after another in the order of their names.
- З12 "Нова подія" in three steps: event, teams (a new one can be added right there), videos.
- З13 "Порівняння": choose the team and up to 8 players; a player keeps the colour.
- Д3 Fonts bundled, Roboto Condensed for headings (D42). Д4 Dates, decimals, times and sizes through
  `lib/format.ts`. Д5 Input borders 3:1. Д6 Green checkboxes and sliders. Д7 Targets of 44 px below
  1024 px. Д8 Dialogs: Esc, focus kept inside and given back; own confirmation instead of the
  browser's. Д9 Tables and track list by keyboard, names for all fields. Д10 Theme menu.
  Д11 One main button per video, the rest in a ⋮ menu; tables become cards on a phone. Д12 1440 px.
- API: `GET /events` also carries `video_counts` (videos per status). No schema change.

### Assumptions and known issues
- The browser's own back button does not ask about unsaved calibration points: the router in use
  cannot hold it back.
- The date field shows the format of the browser's language, not always dd.mm.yyyy.
- Checked with synthetic videos only, not with a real match.

### How to verify
- "Нова подія" → fill in, add a team, choose two files: both upload in turn on the event page.
- Calibration: remove a point with ×, press "Назад": the app asks first.
- Turn the internet off and reload: the headings keep their font.

## Accuracy 2026-12-23: calibration, positions, distance

- Lens correction from 6 calibration points on (D43, `cv/lens.py`, `fit_court` in `cv/geometry.py`).
  `CourtMap` (homography + lens) replaces the bare matrix wherever pixels become metres.
- Calibration page: expected error in cm, deviation of each point, misplaced points by name, hint
  to use 6 points; court lines are drawn bent when the lens bends them.
- New smoothing (`cv/smoothing.py`, D44), new column `still` in `positions.parquet`.

### Measured (yolo11s-pose with far-half crop on the 2-minute clip GX011869, 100 kept tracks)
The clip was the exported one with overlays drawn in, calibrated by Claude, so the numbers show
the effect of the change, not the accuracy of a real match.
- Tracks with a jump above 9 m/s: 65 → 16; samples above 9 m/s: 1116 → 51. Most of what is left
  is the tracker going over to another person.
- Distance per minute over all tracks: 90.6 → 57.6 m. There is no ground truth for the clip.
- The clip's foot jitter put on simulated walks of known length: distance 1.6× (near) and 2.1× (far)
  too long before, 0.96× and 0.97× now.
- Straight floor lines in this clip bend by 1.7 px over 840 px: almost no lens distortion, so the
  lens correction changes little for it. Tested on simulated wide lenses only.
- 4 points on the near half put the centre-line mark 20 cm off.

### Assumptions and known issues
- `positions.parquet` keeps the old numbers until a video is recomputed: save its calibration with a
  changed point, or press "Обробити".
- Speeds and distances are lower than before; do not compare old and new results.
- Auto rallies use the players' speed, so their borders can move after recomputing.
- A track that goes over to another person is still one track; only its path is split. The slot can
  still be wrong; split the track in the editor.
- With 4 or 5 points a wide lens is not corrected.

### How to verify
- Calibration: place 6+ points. The error appears in cm and the yellow lines lie on the painted ones
  up to the picture edges. Move one point far away: it is named and left out.
- Then "Обробити" and compare "Гравці": a player who mostly stands has far fewer metres than before.

## Statistics 2026-12-23: sets, rallies, rotations, reliability, side switches

- "Гравці": choose the whole event, a set or a rally; table and heatmap follow. Column "Надійність".
- "Розстановка": points won and lost in each rotation. "Розіграші": button to the players of a rally.
- Under the video: drag the borders of a rally (or arrow keys, "Почати тут", "Закінчити тут"); mark
  where the teams change sides.
- Excel: sheets "Сети" and "Ефективність", share of estimated time in "Гравці".
- Migration `e6f7a8b9c0d1`: nullable column `videos.side_switches`; no existing data changes.
- Score: "Новий сет" set by hand now also starts a set when no points are entered. The server number
  follows a lineup entered in the middle of a set (second file).

### Assumptions and known issues
- Checked on a synthetic match only, not on a real one.
- "Надійність" shows "—" until a video has been recomputed.
- Serving team and ball hints of a rally are not recomputed when its borders move; the next stats run
  does that.
- A lineup of a later set only numbers tracks that start after it; a player tracked without a break
  since before keeps the old number.
- The switch at 8 points in the fifth set is not suggested; mark it by hand.

### How to verify
- Open a match with two sets in one file, press "Так, позначити" at the suggested side switch, wait for
  the queue: the numbers and teams of set 2 are right, and each heatmap stays on one half.
- Drag the end of a rally, then "Гравці" → that rally: time and distance change at once.

## End-to-end tests 2026-12-23

- `backend/tests/e2e`: a match with two sets in two files is drawn, uploaded, calibrated and processed
  over the API and the worker loop. 14 tests compare the result with the drawing: rallies, servers,
  points, positions, distances, sets, rotations, heatmap, Excel, comparison, corrections and undo,
  processing again, power cut, clicked players, MP4 of a rally, deleting media and events, the
  preset «Економний», a training.
- Run: `uv run pytest -m e2e` (about 2–3 minutes, no GPU). `uv run pytest` stays fast; CI runs both.

### Bug found and fixed
- Seen from a high camera (stand), an attack to the far side turns the ball upwards in the picture
  like a bounce. The app took it for the landing, 3 m behind the court, and gave the point to the
  wrong team as "auto". Now a landing "out" followed by one "in" within 1.5 s counts as a touch in
  the air (`_floor_bounce` in `cv/ball.py`). Existing videos: "Обробити", or any correction that
  recomputes the statistics.

### Limits
- The figures are rectangles and the detector never misses a visible one: the tests check the
  logic between the steps, not how well YOLO sees real players.
- The frontend is not part of these tests.

## Backup and restore 2026-12-23

- "Налаштування" → "Резервні копії": make a copy, restore, download, add from a file, delete (D47,
  SPEC §5.13). A restore saves the present state first, so it can be undone.
- 5 end-to-end tests (`tests/e2e/test_backup.py`) and a frontend test; checked in the browser at 375,
  768 and 1280 px in both themes.

### Limits
- A backup lies on the same disk: download important ones and keep them elsewhere.
- Videos and raw detections are not included. On another computer the statistics are there, the
  videos are not.
- Files of videos added after the backup stay on disk after a restore, but the app no longer lists them.
- Backups are made by hand; there is no automatic daily one.

### How to verify
- Make a copy, rename a team, press "Відновити": the old name is back and a second copy
  "Автоматична, перед відновленням" is in the list.

## Rallies only, tagged actions 2026-12-23

- Player: "Лише розіграші" jumps over the pauses and stops after the last rally; the choice is
  remembered in the browser. It shows how long the play itself lasts.
- "Дії гравців" under the video: 1 serve, 2 reception, 3 attack, 4 block, 5 ace, 6 error, then a click
  on the player (or the other way round). A running video waits for the click and goes on after it.
- New tab "Дії" and Excel sheet "Дії": numbers per player (SPEC §5.9a).
- Migration `f7a8b9c0d1e2`: new table `action_tags`; no existing data changes. Backups contain the tags.
- Clicking a player who already has a number no longer puts the cursor into the number field, so the
  keys work at once.

### Assumptions and known issues
- A tag keeps the number it was given. If a player had a wrong number and it is corrected later, tags
  already made keep the wrong one: remove them and tag again.
- A key pressed more than 3 s after the rally, or closer to the next one, counts for another rally.
- Deleting a team deletes its tags, like its lineups.
- Playback stops at the end of a file; the next file of the match has to be opened by hand.
- Not in "Порівняння" yet.

### How to verify
- Open a processed video, tick "Лише розіграші", press play: after a rally the picture jumps to the
  next one.
- Press 3 during play and click a player: "Записано: Атака …" appears and the video goes on. The tab
  "Дії" shows the attack; it becomes a point when the rally is won by that team.

## Notes, video of selected moments, player profile 2026-12-23

- "Нотатки" under the video: key N stops the video, Enter saves and plays on. Notes are part of a backup.
- New tab "Нарізка": tick rallies and notes, press "Зібрати відео": one MP4 in the order of play over all
  files of the match, with score and notes as captions.
- Player profile: "Команди" → a number, or "Гравці" → a player → "Профіль за сезон".
- Migration `a8b9c0d1e2f3`: new table `notes`; no existing data changes.
- `pillow` is now a direct dependency (it was installed already).

### Assumptions and known issues
- A video of moments needs the media of the matches. It shows the notes as they were when it was made.
- The profile leaves out distance and speed computed before the smoothing of PR 38: process those videos
  again to see them. Seasons start in August.
- Checked on a drawn match only.

### How to verify
- Open a match, press N, write a note, press Enter. Open "Нарізка", press "З нотатками", then "Зібрати
  відео" and download it: the rally of the note plays with the note in the lower left corner.

## PDF report 2026-12-23

- Button "Звіт PDF" next to "Excel" on the event page: two pages for the coach (SPEC §5.11a). Both files are
  now named after the event. New dependency `reportlab` (`uv sync` installs it).
- Limits: rotations need lineups and point winners; actions only what was tagged. Seen on a drawn match only.

### How to verify
- Open a processed match, press "Звіт PDF", print it on both sides of one sheet.

## Guide and demo event 2026-12-23

- New page "Довідка" and the button "Відкрити демо-матч" (there and on the empty "Події"): a drawn match of
  1.5 minutes, processed in about a minute without a GPU, with score, actions and notes (SPEC §5.14, §9.9).
- The drawing moved from the end-to-end tests to `cv/drawn_match.py`; the tests use the same code.
- Known: the two demo teams stay after the event is deleted. The demo shows how the app works, not how well
  it recognises real players.

### How to verify
- Open "Довідка", press "Відкрити демо-матч", wait until "Оброблено", look at every tab.

## Re-check of the night's work (PRs 29–42) 2026-12-23

- Corrections after "Видалити медіа, залишити статистику" work again. Any correction (number, split, slot,
  side switch, calibration) needed the deleted video when the results kept from it were missing or stored by
  an older version: the job failed and the statistics stayed old. Now camera movement and jersey colours known
  from before are used, and players keep their teams.
- A ball search that was cancelled or stopped half way no longer replaces the full ball path at the next
  correction (rallies after that point lost their automatic winner).
- "Економний" searches rallies whose borders were corrected by hand in full (before: only added ones).
- "Видалити медіа" also deletes the cached pictures of players cut out of the video.

### Checked without finding a problem
- A database and a processed match made with the version before PR 29: all rows kept, same numbers shown,
  corrections, backup and restore work.
- Smoothing with fewer looks per second ("Економний", "Швидкий"): distances at most about 5 % shorter in a
  simulation, so the presets stay comparable.

### How to verify
- `uv run pytest -m e2e -k "without_the_video or cancelled_ball"`

## Players keep their slot and number after an occlusion 2026-12-23

- Cause: when two players cross, ByteTrack often goes on with the wrong one inside the same track. Slots were
  joined by time and place only and could not see that.
- After tracking, the people are now looked at about 4 times a second (SPEC §5.5a, D52): a track is cut where the
  person changes, slots are joined by looks and jersey number, and a number read surely enough is filled in by
  itself. A number the owner types or clicks always wins.
- Measured on 5 clips of 45 to 60 s from two matches (the owner's gym and a public match), labelled by hand by
  Claude: share of looks at a player that end up in the right slot. The first four clips were used while choosing
  the settings, the last one only at the end.

| Clip | near team before → after | far team before → after | near team: shown number right / wrong |
|---|---|---|---|
| public match 1 | 62 → 92 % | 34 → 56 % | 92 / 2 % |
| public match 2 | 47 → 97 % | not labelled | 98 / 1 % |
| gym 1 | 81 → 96 % | 66 → 57 % | 96 / 1 % |
| gym 2 | 65 → 86 % | 47 → 73 % | 81 / 8 % |
| gym 3 (check) | 86 → 92 % | 36 → 59 % | 94 / 1 % |

- Limits: the far team stays weak (small, behind the net, chest numbers hard to read; worse than before on one
  clip). Long videos were only simulated. The extra time on the owner's laptop is not measured.
- First run downloads 105 MB into `data/models`. `PLAYER_LOOKS=false` in `.env` switches the step off.

### How to verify
- Open a processed match, press "Обробити" again, then look at the overlay: numbers appear by themselves and stay
  with the player after two players cross. The queue shows "recognising players" and then "… mix-ups cut".
- `uv run pytest tests/unit/test_recognise.py`

## Ball found over nine frames 2026-12-23

- "Знайти м'яч" uses a small volleyball network that looks at nine frames at once instead of stock YOLO
  (D53, SPEC §5.4b). On frames it was not trained on it found the ball in 167 of 189, YOLO in 42
  (docs/BALL.md §1, with the limits of this check).
- Trained further on the owner's hall without labelling by hand; `scripts/train-ball.py` does the same for
  another hall. `scripts/ball-frames.py` (frames for labelling by hand) is gone.
- Trajectory: a short flight that overlaps the next one at a hit is no longer dropped, and sharp turns at a
  hit are no longer rounded off.
- "Точний (хмара)" still uses YOLO for the ball.
- Not measured: speed on the RTX 4050, a whole match, a third hall.

### How to verify
- Restart the app, open an already processed video, press "Знайти м'яч", watch a rally with "М'яч" ticked.

## Easier to read statistics 2026-12-23

- New tab "Огляд" and buttons "Статистика" in the event list and above the videos lead to it (SPEC §9.1, 9.2).
- "Гравці" and "Дії" share one table: grouped by team, own team first, sortable, with bars. The player's card
  now holds movement, tagged actions, zones and heatmap together; on a phone it opens under the row instead of
  below the whole table.
- Sets are buttons instead of a list, and the choice stays when the tab changes.
- "Розіграші": headings per set; with long team names the button of the second team was cut off on a desktop,
  and on a phone one rally took a third of the screen. Both fixed.
- Only the screens changed: no new data, no migration, no new package.
- Checked with the demo match and with an invented match of three sets, not with a real one.

### How to verify
- Open an event, press "Статистика", then a set, a best player and a column heading in "Гравці".

## Actions, landing and winner from the ball flight 2026-12-23

- The program names serves, receptions, sets, attacks, tips, blocks and digs by itself, says where the ball
  came down (in, out, out off the block; about 0.5 m off in the drawn match) and who won the rally (D54, SPEC §5.8b, §5.9a). The owner's tags and
  points always win; "Дії" and the panel under the video show both.
- Keys 1–9 instead of 1–6: set, tip and dig came on top, the old six stay where they were.
- No migration, no new package, no GPU time; about 2–3 s of CPU per rally in the cloud container.
- The figures of the drawn match now run to the ball they play, else nobody could be found at a touch.

Measured on rallies labelled by hand from the pictures (by Claude, some moments are hard to tell even for a
person), with the nine-frame ball network and the skeletons of `yolo11s-pose`:

| Clips | Actions | Found | Right team and name | Not there |
|---|---|---|---|---|
| Owner's hall, 11 rallies (rules were tuned on some, the rest looked at while fixing) | 63 | 55 | 48 (76 %) | 5 |
| VCO, 3 rallies, never used before | 19 | 18 | 12 (63 %) | 2 |

- Winner by the landing alone: known in 7 rallies, right in 4, wrong in 1, left open in 2. The check with the
  next serve could not be measured, the clips are too short.
- On the drawn match with random noise and gaps (56 rallies) landing time and winner are right in 55.
- Weak spots: a clear serve and the first three touches are mostly right; long rallies and a ball out of
  sight for more than 1.5 s are not.
- Not measured: a whole match, the owner's laptop.

### How to verify
- Open a processed video, press "Обробити" (or "Знайти м'яч" if the ball was found before PR 45), then play
  a rally: the panel "Дії гравців" lists the actions marked "авто"; tab "Розіграші" shows who won and why.
- `uv run pytest tests/unit/test_touches.py tests/unit/test_plays.py`

## Attack map and reception quality 2026-12-23

- Tab "Дії" has two more views: "Карта атак і подач" and "Якість прийому" (SPEC §5.9d). Built on the touches of
  the entry above; no migration, no new package, no new processing step.
- A confirmed or corrected action now keeps the place the program found for it.
- Chosen by Claude: the setter's place (6 m from the left line, 1 m off the net) and the limits 2 m and 3.5 m.

Measured:

- Drawn match: the four winning attacks land within 0.5 m of the drawn place. Attacks start within 0.2 m
  across the court and up to 0.8 m along it.
- Real clips (owner's hall and VCO), compared by eye with the picture: 15 receptions, 11 rated. In 9 of the 11
  the setter could be judged by eye, 8 had the right grade. The limit of 3.5 m was set while looking at these
  clips, so this is a first impression, not a proof.
- Not measured: a whole match, the targets of attacks in real clips.

### How to verify
- Open a match processed after PR 48, tab "Дії", the buttons under the sets. Click a line: the video starts 2 s
  before the touch.
- `uv run pytest tests/unit/test_shots.py`, `uv run pytest -m e2e -k attack_map`

## Far team kept, mix-ups at leaps 2026-12-23

- On some clips a fifth to a third of the looks at far players had no slot: far behind the end line a few pixels
  at the feet are metres, and the play-area filter dropped them. Such a track now stays when it looks like the
  players of one half (SPEC §5.6, D56). People beside the court who never step on it are still left out.
- A track that found no slot may now move others when everybody fits better that way (SPEC §5.6a).
- A track is cut more readily where its position leaps and the look changes too. Cutting at every leap would be
  wrong: of 94 leaps on the labelled clips 72 were the same player with hidden feet. Looks at the wrong person
  inside a track, five clips: 8.2 % without cutting, 1.4 % with PR 44, 1.0 % now.
- Share of looks that end up in the right slot, PR 44 → now. The first five clips were used while choosing, the two
  check clips were labelled afterwards.

| Clip | far team | far looks without a slot | near team |
|---|---|---|---|
| public match 1 | 56 → 58 % | 22 → 5 % | 92 → 92 % |
| public match 2 | not labelled | | 97 → 97 % |
| gym 1 | 57 → 77 % | 33 → 0 % | 96 → 94 % |
| gym 2 | 73 → 92 % | 22 → 2 % | 86 → 84 % |
| gym 3 | 59 → 63 % | 8 → 1 % | 92 → 94 % |
| public match 3 (check) | 83 → 79 % | 5 → 5 % | 93 → 93 % |
| gym 4 (check) | 80 → 83 % | 2 → 7 % | 86 → 86 % |

- So it helps where far players were dropped; on the check clips almost none were, and there the result is
  the same within the noise of such short clips. Far team mates who look alike are still mixed up.
- Tried and left out, because the right-slot share did not grow: bigger re-ID networks, learning the differences
  between team mates from the match, a preference for the same part of the court over longer gaps.

### How to verify
- "Обробити" again on a match, then watch far players waiting behind the end line: they keep slot and number.
- `uv run pytest tests/unit/test_recognise.py`

## Jump height and serve speed 2026-12-23

- "Гравці" shows the best jump (cm) and the fastest serve (km/h) of every player; the player's card lists each
  one with its error, and a click plays that moment. Both are marked "оцінка" (SPEC §5.7b, §5.8c, §5.9c, D55).
- Built on action recognition (serve and server come from `touches.json`). No migration, no new package.
- Checked on 10 clips of two matches (the owner's gym and a public match), skeletons at 15 pictures per second:
  - 35 jumps found and looked at one by one: 33 were jumps (blocks, attacks, jump sets), 2 were small hops of
    26 and 27 cm. The lower limit was then raised to 28 cm, which leaves one of them out. Heights 29–90 cm.
    How many jumps were missed was not counted.
  - Serve speed in 4 of 13 rallies: 45, 51, 64 and 65 km/h. In the others nobody was found hitting the ball, or
    the rally was cut off before the serve.
- Cost: about half a second per minute of video on two CPU cores.
- **There is no reference measurement.** On simulated players and balls the height was within 9 cm and the speed
  within 10 %. The error shown comes from the fit, not from a comparison with reality.
- Limits: the far team is found less often, most of all with the light model; the height is the rise of the body,
  not the reach; a poor calibration shifts every value of a video in the same direction.

### How to verify
- Open a processed match, "Обробити" again (older videos have no jumps), then "Гравці" and a player.
- For a real check: measure one jump at a wall or one serve with a radar app and compare.
- `uv run pytest tests/unit/test_jumps.py tests/unit/test_serve_speed.py tests/integration/test_measures.py`

## Highlights and clips of a player 2026-12-23

- Tab "Нарізка" now suggests the 5, 10 or 20 best rallies and says why, or cuts all attacks (serves,
  receptions, …) of a player or team into short clips (D58, SPEC §5.12b). What was there before is under
  "Вибрати самому".
- Built on the found actions (D54): where those are wrong or miss a number, the clips are too. Unsure ones say so.
- `actions.played_actions` / `winning_hits` are now shared by the statistics and the highlights.
- No migration, no new package.
- Checked with the drawn match only. Whether the best rallies are the ones a person would pick is not measured.

### How to verify
- Open a processed match, tab "Нарізка": untick what you do not want, press "Зібрати відео", download it.
- "Дії гравця" → player → "Атаки"; or in "Гравці" press a player, then "Нарізати дії у відео".
- `uv run pytest tests/integration/test_highlights.py`

## Doubtful rallies, one click each 2026-12-23

- "Розіграші" says how many rallies the program is not sure about; "Перевірити" plays only those, one after
  the other. A click on a team (or Q, W) saves the point, "Усе правильно" (Enter) also the actions (D57, SPEC §5.9g).
- New table `rally_reviews` (migration `b9c0d1e2f3a4`): the program's own version next to each answer, so that
  the answers can be used for training and measuring later. No training step exists yet.
- A tag that replaces a found action of the same team now takes over its place and speed.
- A rally marked "Нічиє, переграли" is no longer counted as a missing point.
- `ActionPanel`: the owner's confirmed list is final, later runs add nothing to it.

Measured on the 11 hand-labelled rallies of the owner's hall:

| Confidence of an action | Actions | Right |
|---|---|---|
| below 0.6 | 21 | 16 |
| 0.6 to 0.9 | 18 | 13 |
| 0.9 and more | 21 | 20 |

- So a weak touch alone says little, and 10 of 11 rallies have one: only the action that brought the point counts.
- The one wrong winner (of 5 named by the landing alone) had confidence 0.6, hence the limit of 0.7. Few
  rallies, so the limits are a first guess.
- Not measured: how many rallies of a whole match are asked, and how many wrong ones slip through.

### How to verify
- `uv run alembic upgrade head`, open a processed match, "Розіграші" → "Перевірити".
- `uv run pytest tests/integration/test_review.py`

## Ball in other halls (D59)

- New weights `ballnet-2`, trained on five halls; breaks between rallies now teach the network what is not a ball.
- Flights the network is unsure about are dropped (`BallTrackParams.min_sure_conf`), only for the nine-frame
  network. The rule follows the model that made the pass, so older YOLO passes give the same trajectory as before.
- `scripts/train-ball.py`: hard negatives, stricter labels, wider range of ball sizes, 1500 steps.
- Two halls kept for checking: right / wrong 105 / 100 → 101 / 17. Owner's hall 98 / 5 → 95 / 5 (slightly fewer found).
- Not measured: a whole match, speed on the laptop GPU. Labels by eye, details in `docs/BALL.md`.

### How to verify
- Press "Знайти м'яч" on a processed video, watch the yellow dot in a rally and in the break after it.
- `uv run pytest tests/unit/test_ball.py tests/unit/test_ball_net.py`

## Whole match with one start, check before it (D60) 2026-12-24

- "Обробити весь матч" on the event page queues all files in match order. One marked-up court is enough when the
  camera did not move: the others take it over, the near team can be corrected before the start.
- Before every local start the program checks court points, light, camera and disk and names the problem with its
  time. Without findings it starts by itself. Before an upload it asks when the disk is too small.
- The queue lists files in the order they are processed (the newest was on top before).
- No migration, no new package.

Measured in the cloud on real clips (1080p, 4 CPU cores):
- About 1.3 s per clip for reading and comparing. A whole match file was not measured.
- Two recordings, 6 pictures per clip against another clip: same camera position 72 of 72 matched, other position
  or hall 0 of 84. In one recording the check found a small camera shift (7.5 px).
- Light limit: ten pictures darkened by computer lost about a fifth of the players at brightness 45; normal
  halls had 102–179. A really dark hall was not available.
- Results take about 1.5 MB per minute on one clip; 5 MB are assumed.

Known limits: a camera pushed for less than two samples (up to about 8 minutes in a 90-minute file) is only found
by the full check during processing. If the WSL image was moved off `C:`, the disk warning names the wrong disk.

### How to verify
- Event with two or more files of one camera: mark the court in the first, press "Обробити весь матч".
- `uv run pytest tests/integration/test_preflight.py`, `uv run pytest -m e2e -k one_calibration`

## Simpler interface for newcomers 2026-12-24

- Match page: a large "Крок N із 6" with the reason and one button; reports, edit and delete moved into two menus.
- Court markup asks for one point after the other instead of waiting for a click on a name; after saving it says
  what comes next.
- Player: overlay switches in "Що показувати", "Дії гравців" folded until needed (remembered in the browser).
- Progress of the running video beside "Обробка" and in the tab title on every page; a message when it is ready.
- New event without required fields; first visit explains the program; text size in "Налаштування"; words in "Довідка".
- Plain wording everywhere (DESIGN §8), "ти" and "ви" were mixed.
- Fixed on the way: hints of disabled menu items were never visible; the ring said "17 %, Обробку завершено" for a
  video that was only prepared; "Довідка" listed keys 1–6 instead of 1–9; the scoreboard asked to add a rally although
  there were some.
- Not touched: upload and processing toolbar, "Гравці на старті".
- UI only: no migration, no new package, no API change.

### How to verify
- `./scripts/dev.sh`, make a new event with a short video and follow the steps on its page.
- "Довідка", "Відкрити демо-матч": go to another page and wait for the message.
- "Налаштування", "Розмір тексту": "Найбільший", also on a phone-wide window.

## Players and numbers suggested at the start of a set (D62)

- "Гравці на старті" has the button "Знайти гравців і номери". It suggests who stands on the frame and which number
  they wear. The owner confirms, corrects or dismisses; nothing is saved without that.
- Not processed yet: a job `starters` looks at 75 s around the frame. Processed: the answer comes from the tracks at once.
- Numbers that were not read: the team's earlier numbers are offered as buttons, also for the owner's own clicks.
- Checked by eye on four clips from three matches (about 47 players on the frames): 29 numbers were marked as read
  surely, 28 of them right (a far 15 was read as 5). Numbers marked "не певно" are often wrong, mostly in the far half.
- Not measured: how long the search takes on the laptop GPU, and a whole match. Detection ran on a CPU here, with
  the same model exported to OpenVINO.
- The whole job on a fifth clip of only 14 s: 10 players, 9 numbers marked sure, all right. One blue player right at
  the net was put on the other team's side, so the yellow player with the same number got none.
- Known limits: with little to go by, a player at the net can get the wrong team (it can be changed in the list);
  now and then somebody standing right beside the court is suggested, the ✕ removes them.

### How to verify
- Calibrate a new video, open "Гравці на старті", press "Знайти гравців і номери" at the first serve, then
  "Підтвердити прочитані" and "Зберегти гравців".
- `uv run pytest tests/unit/test_starters.py`

## Attack efficiency, pairs, runs of points and scouting 2026-12-24

- Tab "Дії": "Ефективність атаки" (per player, after reception and in counter-attack) and "Пас і атака".
  "Огляд": the longest runs of points. New page "Розбір гри" of a team over all its matches (D61, SPEC §5.9e, §5.9h).
- `/events/{id}/shots` now says per attack how it came about and who set it. No migration, no new package.
- Checked with the drawn match and with invented matches only. Built on the found actions (D54), which were
  right in 63 to 76 % on short clips, so all of it is an estimate until the actions are checked. Limits of 5
  and 10 cases are a first guess.
- Not in Excel, the PDF report or the player profile.

### How to verify
- Open a processed match, "Дії" → "Ефективність атаки", "Пас і атака"; "Огляд" → "Серії очок".
- "Дії" → "Розбір гри: …" or "Команди" → "Розбір гри".
- `uv run pytest tests/unit/test_shots.py tests/integration/test_scout.py`

## Quick recompute after corrections (D64)

- `cv/reuse.py` keeps jumps, actions, serve speeds and player statistics by a hash of their inputs.
- Faster in every run, also the first one: the jump search (camera part worked out once per person), the ball
  trajectory (a lookup that grew with the square of the length), boxes of bridged gaps, ball hints.
- A rally added, moved or deleted by hand queues `stats`. Before, its actions were missing or old until the
  next track edit. Auto rallies found again keep their id, so an open rally stays open.
- A stats run no longer overwrites a point or border the owner entered while it was running.

Measured on a drawn match of 88 minutes (2.2 M boxes, 3031 tracks, 270 rallies), cloud CPU, video already read once,
wall time of the jobs:

| Correction | Before | Now |
|---|---|---|
| Jersey number for a player | 418 s | 35 s |
| Track to another slot | not timed, about the same | 47 s |
| Split / delete / merge a track | not timed, about the same | 52 / 45 / 49 s |
| Rally moved | not recomputed | 6 s |

- "Before" was timed once for the jersey number and once for a run without any correction (425 s): the old code
  redid everything each time. Other work ran on the same computer, so read the times as rough.
- The first run after an update has nothing kept: 180 to 260 s there, instead of 425 s.
- Old and new code gave identical files for that match (it has no jumps and no measured serves). Jumps were
  compared on 120 simulated people and one real clip: the same ones, differences below 1e-14 m.
- Not measured: a real match, the owner's laptop. New calibration points still redo everything.

### How to verify
- On a processed match give a player a number, then look at "Черга": the first run fills the kept files, the
  second correction is quick.
- Add a rally on the timeline: its actions appear after a few seconds.
- `uv run pytest tests/unit/test_reuse.py`, `uv run pytest -m e2e -k full_run`

## Who serves (D63) 2026-12-24

Asked for by the owner: accuracy first. The server feeds the score, the rotations and the serve speed,
and serve speed had been found for only 4 of 13 rallies.

**Control set.** 54 real serves from seven matches in seven halls, plus four starts in the middle of a rally,
with the right answer for each (which half, at what second). `scripts/check-serves.py` measures any change
of the rules on them in under a minute, without GPU or videos. The set is not in the repo, because it comes
from other people's videos. Two halls (7 serves) are for checking only.

**Causes.** From behind the court the depth of a far ball is nearly free, so tosses were read as serves of
the other team; far servers hide behind their own team, or their feet are cut off by the picture; jump
servers had already left the service zone when they were looked for; aces had no second touch and were
dropped.

| 1 s of video before the hit | before | after |
|---|---|---|
| Five halls used while writing the rules, 47 serves: right team | 33 | 46 |
| … wrong team | 4 | 0 |
| … right team and right moment | 25 | 44 |
| … server named (track found) | 15 | 36 |
| … serve speed | 15 | 31 |
| Two halls never used for it, 7 serves: right team | 5 | 7 |
| … server named / serve speed | 2 / 2 | 2 / 2 |
| Older labels of all actions (63): right team and name | 48 | 48 |

With 2 and 3 s before the hit: right team 45 and 43 of 47, wrong 1 and 2 (before: 32 and 33, wrong 3 and 3).
Working out one rally takes 0.34 s instead of 0.25 s on the cloud machine.

**Limits.**
- The labels were made by Claude from single frames, and the rules were written on the five halls, so those
  numbers flatter them. Seven serves in new halls say little.
- "Server named" means that a track was given. They were looked at by eye; two wrong ones (a front player
  whose hidden feet put them behind the line) were removed afterwards, one more is doubtful.
- Not measured: a whole match, the score at its end, the laptop. The points lost in the owner's match were
  not looked at, because it is not known which ones they are.
- A serve into the net that nobody touches (1 of 47) still gets no team.

**How to verify:** press "Обробити" again on a video, then compare score, server and serve speed in the tab
"Дії" with the picture. With the control set: `cd backend && uv run python ../scripts/check-serves.py FOLDER`.

## Court found by its lines (D65) 2026-12-24

- "Розмітка поля" of a video without calibration searches for the court by itself and asks whether it is right.
  Nothing is stored before "Так, зберегти"; every point can be corrected. SPEC §5.2a.
- `cv/court_lines.py`, `POST /videos/{id}/calibration/suggest`. No migration, no new package.
- Checked by eye on 72 one-minute clips from seven halls (not in the repo). The minimum score was set on the same
  clips, so other halls may do worse:

| | clips | proposed | right court | not proposed |
|---|---|---|---|---|
| six halls, camera behind the court or in a corner | 62 | 57 | 57 | 5 (4 of them would have been right) |
| owner's hall, corner camera, far lines faded | 10 | 0 | – | 10 |

- In one hall (9 of the 57) the near attack line usually lands on a badminton line 20–30 cm beside the real one.
- 8 of the 57 have too few readable lines: four points, accuracy "unknown", with a warning.
- Owner's hall: after two clicks on the near corners the court was found in all 7 clips tried. The sidelines fit,
  but the length is a rough guess: with the same fixed camera the far end differed by up to about 2 m from clip to
  clip. So the far corners have to be corrected by hand there.
- Wrong clicks usually give no proposal, but not always (1 of the tried clips gave a wrong court).
- Takes 16 to 26 s per search on the cloud processor; not measured on the laptop. One search at a time.

### How to verify
- `./scripts/dev.sh`, upload a video, open "Розмітити поле" and wait: the drawn lines must lie on the volleyball lines.
- Owner's hall: click the two near corners, then "Знайти решту точок автоматично", then check the far corners.
- `uv run pytest tests/unit/test_court_lines.py`

## Check of the joined night branches 2026-12-24

PRs 54–60 were joined on one branch and the joined code was read and tested. Found and fixed:

- **Texts lost by the merge.** PRs 56 and 60 both added `calibration.suggest` to `uk.json`; the second group silently
  replaced the first, so the page would have shown raw keys. PR 60's texts are now `calibration.findCourt`. A new test
  (`i18n/texts.test.ts`) fails on a doubled key and on a key that has no text.
- **A correction waited behind a whole match.** With all files of a match queued at once, the statistics after a correction
  came last. Ready `postprocess`/`stats` jobs now run before the next video (SPEC §7).
- **"Це не розіграш" in the review of doubtful rallies**, and taking it back, left the statistics as they were. Both now
  queue the same recomputation as deleting a rally does.
- **Unsure numbers were taken in bulk.** "Підтвердити прочитані" also filled in numbers read without certainty on players
  already marked. They now need a click each, like all other unsure ones.
- **A second attack in a row** (touches in between missed) counted as an attack after the reception; it is a counter-attack.
- The search for players showed the progress of the whole processing in the menu and tab title; now its own.
- Check before the start: choosing "—" as the near team stopped the start with "team not found".
- Folding away "Дії гравців" left an action waiting unseen, and the next key did not open the panel.
- A damaged file of kept results stopped the recomputation instead of only making it slower.
- The queue shows the running video first, also when it is a correction. Leftover words ("Клікніть", "черга",
  "експорт") follow DESIGN §8.

**Limits.** Drawn matches, short clips and the control set of serves only: no whole real match, no laptop, no GPU.

## Plus-minus of players and combinations (D67) 2026-12-25

- "Гравці" → "Плюс-мінус": rallies won and lost with and without every player, best pairs, trios and sixes, for the
  match or a set. Every number opens its rallies with their lineups. SPEC §5.9i. No migration, no new package.
- It rests on jersey numbers and point winners. The page says in how many rallies all six are known and how many have
  no winner; both improve by correcting numbers and points, without processing again.

**Limits.** Checked on invented matches and the drawn demo only, not on a real match: how often all six are known there is
not measured. The limits (25 % of a rally, gaps of 2 rallies, 10 rallies) were chosen, not tuned. One match says little about
a player: teammates and opponents are in the number too. Not in Excel, PDF or the player's profile.

**How to verify:** `./scripts/dev.sh`, open a processed match with numbers, "Гравці" → "Плюс-мінус". Open a player and
compare a few lineups with the video. `cd backend && uv run pytest tests/unit/test_known_lineups.py tests/integration/test_oncourt.py`

## Password of the app (D69) 2026-12-25

- Optional, set in "Налаштування" → "Вхід за паролем"; without it nothing changes. SPEC §5.16, §9.8a.
- No migration and no new package: `users.password_hash` existed since the first migration.
- `tests/integration/test_auth.py` asks every endpoint of the API without a session and expects 401, so a new
  endpoint that forgets `get_current_user` fails the test.
- The unsaved-points question of "Розмітка поля" is also asked by "Заблокувати".

**Limits.** Files on the disk are not encrypted. "Заблокувати" clears the cookie of this browser; a copy of the
cookie taken before would work until it runs out or the password changes. `reset-password.bat` was not run on Windows,
only the command behind it.

**How to verify:** set a password, reload in a private window, sign in, lock. Then run `reset-password.bat`.

## Holes in the defence 2026-12-25

- Tab "Дії" has a new view "Дірки в захисті" (SPEC §5.9j, D66): where the ball came down on a team's half, who stood
  closest, and of how many balls that came there. No migration, no new package, no new processing step.
- Chosen by Claude: 2 m as the limit of "near", squares of 3 m, balls that go out off a touch are not counted.

Measured:

- Drawn match: places within 1 m, distance of the closest player within 1 m of the drawing, at least 80 % of
  the falls found (`tests/e2e`, `test_holes_in_the_defence`).
- Owner's hall, 12 labelled rallies: 5 gave a landing inside the court, and only 1 of these was seen on the floor,
  the other 4 were estimated from the last flight. Whether those places are right was not established.
- Not measured: a whole real match.

### How to verify
- Open a processed match, tab "Дії", "Дірки в захисті". Choose a row: the players appear on the map; compare them
  with the video (triangle button).
- `uv run pytest tests/unit/test_defence.py tests/integration/test_defence_api.py`, `uv run pytest -m e2e -k holes`

## Lost points found by the real score (D68) 2026-12-25

- "Розіграші" → "Звірити рахунок": enter how the sets ended, the program shows what is missing and where to look first.
  SPEC §5.8d. No migration, no new package.
- `services/score_check.py`, `cv/missed.py`, `GET/PUT /events/{id}/score-check`, `POST …/set-starts`.
- **Checked:** made-up sets with 4 rallies removed from 46 (20 sets): every removed rally lies in one of the first 8 places.
  Their pauses are regular (14–22 s), so this shows that the logic works, not how good it is on a real match. Drawn
  match through the whole pipeline: a rally hidden from the search is found by its serve, added, and the score agrees.
- **Not measured:** a real match (which places are shown, how often a warm-up ball looks like a serve), the time the extra
  search takes on the laptop.

### How to verify
- `./scripts/dev.sh`, open a processed match, "Розіграші" → "Звірити рахунок", enter the real score.
- An older video shows the pauses at once; serves seen in pauses appear after its next recomputation (any added rally).
- `uv run pytest tests/unit/test_score_check.py tests/unit/test_missed.py tests/integration/test_lost_points.py`

## Check of the joined functions 2026-12-25

PRs 62–65 were joined on one branch and the joined code was read and tested. Found and fixed:

- **A confirmed attack deleted the block after it, and a late key counted the attack twice.** A tag removed every action
  found within 0.7 s. It now replaces only its own one (`same_touches` in `services/actions.py`, SPEC §5.9a), and a tag
  set late keeps the place of the touch in the order, so the block still answers the attack. Old tags count anew at once.
- **Taking back an answer in "Звірити рахунок" also dropped the answer given before** in the review of doubtful rallies,
  with its actions. Now only the last answer goes. A second answer no longer opens a confirmed list of actions.
- **A set entered as 0 : 0** (not filmed) made "Звірити рахунок" fail.
- **A pause between two sets** was listed twice under one id when both sets lacked points; skipping one skipped both.
- **Results of a recomputation showed up only in the tab "Відео".** They now reload on every page. In "Звірити рахунок" the
  place on the screen stays meanwhile, with the marks set in it.
- Changing the teams of an event reloads the new views too.

**Checked.** Unit, API, frontend and e2e tests; demo match in the browser: every found action confirmed one by one without
losing another, score check, password (the new endpoints answer 401 while locked), 375, 768 and 1280 px in the dark theme.

**Limits.** Drawn match only: no whole real match, no laptop, no GPU. `reset-password.bat` not run on Windows. The control
set of serves was not measured again, since nothing in the search for serves changed.

## Rallies, winners and sides on a whole set (D70) 2026-12-25

- `cv/rally_check.py` (new), `services/plays.py`, `cv/teams.py`, SPEC §5.6, §5.8, §5.8b. No migration, no new package,
  no change in the interface.
- **Measured** on set 1 of one match (27 min, 46 rallies, eco preset), processed twice on the laptop (A, B). The true
  servers and winners were read from the scoreboard in the picture. Manual input was taken out before measuring.

| | A before | A after | B before | B after |
|---|---|---|---|---|
| rallies found (of 46) | 44 | 46 | 45 | 46 |
| false rallies | 4 | 0 | 6 | 0 |
| winner right / wrong / open | 34 / 7 / 3 | 43 / 1 / 2 | 31 / 5 / 9 | 43 / 0 / 3 |
| server right / wrong | 33 / 7 | 44 / 2 | 36 / 5 | 44 / 1 |
| far team: time on the wrong half | 8.3 % | 1.1 % | 8.8 % | 1.4 % |
| near team: time on the wrong half | 3.5 % | 5.2 % | 3.1 % | 4.7 % |
| more than 6 of the far team on court | 13.5 % | 1.3 % | 13.6 % | 1.2 % |

- The near team's share grew because its blockers now belong to it: a jumping player's feet project behind the net.
- Control set of serves (`scripts/check-serves.py`): unchanged, 46 of 47 and 7 of 7 right, none wrong.
- An ace whose ball was not searched for (eco preset) is found only by the joy after it, so it starts a few seconds late.
- **Limits.** The rules were written on this one set, so the numbers are optimistic; another whole match with known points
  is needed. A rally whose ball was never seen can still be missed, and the landing alone is right in about 6 of 10 cases.

### How to verify
- Update, press "Обробити" on a video again, compare "Розіграші" with the real score. Points entered by hand stay.
- `uv run pytest tests/unit/test_rally_check.py tests/unit/test_plays.py tests/unit/test_teams.py`
