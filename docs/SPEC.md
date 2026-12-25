# VolleyTrack — Specification (v1)

Status: approved by owner, 2026-12-14. Scope per version: `docs/ROADMAP.md`. Visuals: `docs/DESIGN.md`.

## 1. Goal and users

Turn recorded volleyball videos (club recordings of own matches, opponents' matches, trainings) into
player and team statistics for a player/coach.

v1 user: the owner only, on his laptop. Goals in priority order:
1. Player statistics (heatmap, distance, speed, zones).
2. Team tactics (serve formation, zone coverage, rallies).
3. A tool a coach can use to review matches.

## 2. Input assumptions and constraints

| Topic | v1 behaviour |
|---|---|
| Video source | Club/hall recordings, phone recordings, varied angles, sometimes other teams' matches |
| Camera | **Static** camera supported. Camera movement is **detected and flagged**, not compensated (v2) |
| Court visibility | Whole court or only part. Stats computed only for the visible area (§6.4) |
| Length | 1 min … 2 h per file. Several files per event (e.g. one per set) |
| Formats | Anything ffmpeg reads (MP4/MOV, H.264/HEVC, VFR). Converted to a proxy (§5.1) |
| Players | Identified by team + jersey number, read off the jersey when possible, corrected or assigned by the owner (D52). No names |
| Ball | Detected in v1 as an extra stage (§5.4b, D34); used for rally bounds and point hints only |
| Trainings | Processed like matches: tracking, heatmaps, distances. No serve formation |

## 3. Domain model

- **Team** — name, primary jersey colour, libero jersey colour (optional), `is_mine` flag.
- **Player** — `(team, jersey number)`. No name.
- **Event** — a match or a training: kind, title, date, location, team A, team B (team B optional for trainings).
- **Video** — a file belonging to an event, ordered (`order_index`). Each video has its own calibration.
- **Track** — one tracked person in one video (from the tracker), later assigned to a Player.
- **Rally** — time span in a video when play is active.

Statistics of an Event = aggregate over all its videos. Statistics of a Player across Events = comparison.

## 4. Data storage

### 4.1 Database (SQLite, SQLAlchemy, Alembic)

All tables: `id TEXT PK (uuid4)`, `created_at`, `updated_at` unless stated. `owner_id` = FK users.id.

```
users          id, username UNIQUE, password_hash NULL, role ('admin'|'user'), created_at
               -- v1: one row, username 'local', role 'admin', created by migration;
               -- password_hash NULL = the app opens without a password (§5.16)
teams          id, owner_id, name, color_primary (#RRGGBB), color_libero NULL, is_mine BOOL
players        id, owner_id, team_id, number INT, UNIQUE(team_id, number)
events         id, owner_id, kind ('match'|'training'), title, date (DATE), location NULL,
               team_a_id NULL, team_b_id NULL, notes NULL
videos         id, owner_id, event_id, order_index INT, original_filename, storage_dir,
               duration_s REAL, fps REAL, width INT, height INT, codec, size_bytes INT,
               status ('imported'|'proxy_ready'|'calibrated'|'processing'|'processed'|'failed'),
               media_deleted BOOL default false
calibrations   id, video_id UNIQUE, frame_idx INT, points JSON, homography JSON (3x3),
               reprojection_error_px REAL, visible_polygon JSON (court metres),
               near_side_team_id NULL
jobs           id, owner_id, video_id, kind ('proxy'|'detect'|'track'|'postprocess'|'stats'),
               preset NULL, status ('queued'|'running'|'done'|'failed'|'cancelled'),
               progress REAL 0..1, stage TEXT, error TEXT NULL, checkpoint JSON NULL,
               started_at NULL, finished_at NULL
tracks         id, video_id, track_no INT, frame_from INT, frame_to INT,
               team_id NULL, team_confidence REAL NULL, player_id NULL,
               origin ('raw'|'split'|'merged'), hidden BOOL
track_edits    id, video_id, op ('assign'|'merge'|'split'|'delete'|'restore'|'identity'),
               payload JSON, undone BOOL default false, created_at
rallies        id, video_id, frame_start INT, frame_end INT, source ('auto'|'manual'),
               serving_team_id NULL, serving_source ('auto'|'manual') NULL,
               point_team_id NULL, point_source ('manual'|'auto') NULL,
               set_start BOOL NULL (NULL = by the rules), deleted BOOL   (§5.8a)
camera_motion  id, video_id, frame_start INT, frame_end INT, shift_px REAL
lineups        id, owner_id, video_id, team_id, from_frame INT (set start, 0 = video start),
               zones JSON {"1".."6": number}, libero INT NULL   (D32, §5.6b)
player_anchors id, owner_id, video_id, frame_idx INT, x_px REAL, y_px REAL (feet),
               side ('near'|'far'), team_id NULL, number INT NULL, libero BOOL   (D38, §5.6c)
action_tags    id, owner_id, video_id, frame_idx INT, team_id, number INT NULL,
               kind ('serve'|'reception'|'set'|'attack'|'tip'|'block'|'dig'|'over'|'ace'|'error'
               |'none')   (D48, D54, §5.9a)
rally_reviews  id, owner_id, video_id, rally_id UNIQUE, verdict ('point'|'no_point'|'not_rally'),
               actions_checked BOOL, found JSON, tag_ids JSON, created_at, updated_at   (D57, §5.9g)
settings       owner_id, key, value JSON, PK(owner_id, key)
notes          id, owner_id, video_id, frame_idx INT, text, created_at, updated_at
```

Every repository function receives `current_user` and filters by `owner_id` (for child tables via the
parent's owner). See CLAUDE.md §5.

### 4.2 Files

```
data/
├─ app.db
├─ backups/{backup_id}.zip                  backups (§5.13)
├─ models/                                    downloaded weights (gitignored)
├─ samples/                                   owner's test videos (gitignored)
└─ users/{user_id}/events/{event_id}/videos/{video_id}/
   ├─ original.<ext>                          copied on import (deleted by "delete media")
   ├─ proxy.mp4                               H.264, CFR, ≤1920 px wide (deleted by "delete media")
   ├─ thumb.jpg
   ├─ calib_frame.jpg
   ├─ detections/part-00000.parquet …         raw detections, immutable
   ├─ detections/checkpoint.json
   ├─ ball_detections/part-*.parquet …        raw ball candidates (≤ 5 per frame), immutable
   ├─ ball_track.parquet                      derived: one ball per frame, smoothed
   ├─ ball_hints.json                         derived: per rally id, ball hint (§5.8)
   ├─ touches.json                            derived: per rally id, touches, ending, winner (§5.8b)
   ├─ missed.json                             derived: possible missed rallies (§5.8d)
   ├─ jumps.json                              derived: jumps with height (§5.7b)
   ├─ serves.json                             derived: per rally id, speed of the serve (§5.8c)
   ├─ tracks_raw.parquet                      tracker output, immutable
   ├─ looks.parquet                           looks and numbers of the tracked people (§5.5a)
   ├─ team_colors.parquet                     per-track colour samples
   ├─ starters.json                           suggested players per frame (§5.6d), only shown
   ├─ identities.json                         derived: raw track_no → player slot (e.g. "A3")
   ├─ positions.parquet                       derived: metres, smoothed (recomputable)
   ├─ stats.json                              derived cache (recomputable)
   ├─ kept_jumps.json.gz, kept_stats.json.gz  results reused after corrections (§5.15), deletable
   └─ exports/{job_id}.mp4 + .json            rendered MP4 export + its options (§5.12)
```

All file access goes through `Storage` (`save`, `open`, `path_for`, `delete_tree`, `exists`).
v1 implementation: `LocalStorage(root=DATA_DIR)`.

"Delete media, keep stats" removes `original.*`, `proxy.mp4`, `calib_frame.jpg` and `exports/`
(with the export job rows) only; keeps Parquet,
JSON and DB rows; sets `videos.media_deleted = true`. Video playback is then disabled in the UI,
statistics remain.

### 4.3 Parquet schemas

- `detections/part-*.parquet`: `frame_idx i32, t_s f64, x1 f32, y1 f32, x2 f32, y2 f32, conf f32,
  kp fixed_list<f32, 51>?` (pixel coords of the proxy, class = person only; `kp` = 17 COCO body
  keypoints `[x, y, conf] × 17` from the pose model, null for box-only detectors/old videos).
- `tracks_raw.parquet`: `frame_idx i32, t_s f64, track_no i32, x1, y1, x2, y2 f32, conf f32, kp`.
- `ball_detections/part-*.parquet`: same schema as `detections/`, ball class only.
- `ball_track.parquet`: `frame_idx i32, t_s f64, x_px f32, y_px f32, conf f32, interpolated bool`
  (proxy pixels; the ball is in the air, so no court metres except at the landing point).
- `positions.parquet`: `frame_idx i32, t_s f64, track_id str, x_m f32, y_m f32, speed_mps f32,
  visible bool, interpolated bool, estimated bool, still bool` — after edits applied, filtering, interpolation,
  smoothing; `estimated` rows bridge longer gaps of one slot (§5.7a).
- `estimated_boxes.parquet` (derived): `frame_idx, t_s, track_no, x1, y1, x2, y2, kp` — last seen
  box + pose moved along the estimated path; overlay flag 2 (§5.7a).

## 5. Processing pipeline

A video goes through jobs in order: `proxy → (user calibrates) → detect → ball → track → postprocess → stats`.
`detect` needs the GPU; the others are CPU. One GPU job at a time (queue, FIFO).

### 5.0 Check before the start, whole match at once (D60)
- Every local start goes through a check (`GET /events/{id}/preflight`, `?video_id=` for one video). It
  reads 24 key frames per video, takes a few seconds and changes nothing.
- A video cannot start (`reason`): proxy not ready, file unreadable, media deleted, already processing, not
  calibrated and nothing to take over, camera stands elsewhere than in the calibrated files.
- `warnings` do not stop the start: camera moved (> 6 px on ≥ 2 samples in a row, with share and first
  time), court dark (mean brightness < 50 of 255), calibration error > 40 cm, no team on the near side.
- Disk: 5 MB per minute of video plus 1 GB reserve. Inside WSL the free space of `C:` counts too, because the
  WSL image grows there and reports its own maximum size. Before an upload the same reserve plus 1.5 × all
  files and once more the largest one is asked for.
- **Calibration is taken over** from the nearest calibrated file of the event whose view matches at least
  half of the samples (same picture shape; another size is scaled). Its frame in the new video is one that
  matched. Near team: that of the source, swapped for an odd number of marked side switches in an earlier
  file. The owner sees and can change it; nothing is saved before the start.
- `POST /events/{id}/process` queues all or none, in match order. A video is finished before the next one
  starts, a failure stops only its own video.
- UI: "Обробити весь матч" from two files on. Without findings and copied calibrations the run starts by
  itself; files that already have results are listed but not ticked. The cloud preset starts video by video
  (each has its price).

### 5.1 Ingest / proxy
- ffprobe → duration, fps (avg), size, codec, rotation.
- Transcode to `proxy.mp4`: H.264 (libx264 `-preset veryfast -crf 20`), constant fps = round(source
  avg fps) capped at 30, width ≤ 1920 (keep aspect), rotation applied, audio dropped, `+faststart`.
- Extract `thumb.jpg` (10 % into video) and frames on demand for calibration (`/frame?idx=`).
- If NVENC is available it may be used; must fall back to libx264.

### 5.2 Calibration (UI, §9.3)
- Court model: 9 × 18 m. Coordinate system: `x_m ∈ [0,9]` across, `y_m ∈ [0,18]` along, net at
  `y_m = 9`. Side A = `y < 9`, side B = `y > 9`.
- Named court points (catalog): 4 corners, 4 attack-line × sideline intersections (`y = 6`, `y = 12`),
  2 centre-line × sideline intersections (`y = 9`), and the 2 net-post floor points are **not** used
  (posts stand off-court). User places **≥ 4** points; **6 or more** are recommended.
- Homography with RANSAC when ≥ 5 points, plain DLT for 4. Fitted court → image, so the outlier
  threshold is in pixels: 1 % of the court's size in the picture, at least 3 px.
- **Lens (D43), from 6 points on:** one distortion strength (division model, centre of the picture)
  is fitted together with the homography, with a mild pull towards "no distortion"; a straight lens
  stays straight. It is fitted again from the stored points wherever the calibration is used, so
  older calibrations with 6+ points get it as well and the database is unchanged. With 4 or 5 points
  the plain homography is used, as before. `homography` is only valid together with `lens`.
- **Error in centimetres** (`error_cm`): typical position error on the visible court, from how well the
  points agree, carried through the fit. Not available with 4 points, which always fit exactly.
  `point_errors` gives the deviation of every point and names clicks left out as misplaced.
- Calibrating a processed video again keeps its results on screen and recomputes positions and stats.
  A copied calibration is scaled to the target's resolution (refused for another aspect ratio).
- Store `reprojection_error_px` (mean). The UI shows `error_cm`: good ≤ 20 cm, poor > 40 cm.
- Validation: draw all court lines projected onto the frame; user confirms visually.
- Visible polygon: project the image rectangle (shrunk by 2 % margin) to court metres via H⁻¹, clip to
  the extended court (−4 … 13 × −8 … 26 m). Stored in court metres.
- User sets which team is on the **near** side in the calibration frame (helps team assignment, §5.6).
- "Copy calibration from previous video of this event" button (then re-validate on this video's frame).

### 5.2a Finding the court by its lines (`cv/court_lines.py`, D65)
- Picture without players: median of 25 proxy frames within 60 s around the chosen frame.
- Thin painted lines → which of them could be sidelines and cross lines of a court seen by a real camera
  → the camera under which all court lines, their paint and the net above the centre line fit best.
  Lines that go on past the corners, and a net that goes on past its posts, count against a guess.
- Result: the named points that could be read from the paint (6 to 10), so `error_cm` stays meaningful.
  With fewer than 6 of them exactly four points are proposed, partly worked out from the rest: then the
  accuracy is shown as unknown and the page warns that points may be off by a metre or two. Below a
  minimum score nothing is proposed. The search is not tied to one hall and needs no training.
- With placed points (`points` in the request, at least the two ends of one cross line, e.g. both near
  corners) only courts through them are searched. This helps where the far lines are too faint.
- **Only a proposal:** nothing is stored until the owner confirms; the search never moves a point the
  owner has placed.

### 5.3 Camera motion check
- Sample the whole video, one frame every 2 s, also before the calibration frame. Match ORB features (masking out person boxes once
  detections exist; before that, mask the court interior) to the calibration frame; estimate a
  similarity transform; `shift_px` = median keypoint displacement.
- A sample that cannot be matched at all (camera turned away, lens covered) counts as moved.
- Segments where `shift_px > 6` for ≥ 2 consecutive samples are stored in `camera_motion`.
- v1: warn in UI, mark stats from those segments as unreliable (excluded from aggregates by default,
  toggle to include). Compensation is v2.

### 5.4 Detection (GPU, resumable)
- `Detector` protocol: `detect(frames: list[np.ndarray]) -> list[Detections]`, person class only.
- `UltralyticsDetector(model_name, imgsz, conf=0.1, device='cuda:0', half=True)`. Pose models
  (D30): one pass returns the person box and 17 keypoints. conf 0.1 feeds ByteTrack's low-score
  association. ByteTrack `track_activation_threshold` = 0.18 (new tracks need ≥ 0.28; was 0.35,
  the far back row behind the net never started a track), confirmation 0.3 s.
- Presets (model names must be verified against the installed ultralytics version; use the newest
  stable detection family available, e.g. YOLO11 or YOLO26):

| Preset | Model | imgsz | Frame stride | Use |
|---|---|---|---|---|
| `fast` | nano pose (`yolo11n-pose`) | 960 | every 2nd frame | quick look |
| `balanced` (default) | small pose (`yolo11s-pose`) | 1280 | every frame | normal use |
| `accurate` | medium pose (`yolo11m-pose`) | 1280 | every frame | important matches |
| `eco` («Економний», D41) | as `accurate` | 1280 | every 2nd in play, ~5 per second in breaks | long matches, less GPU load |
| `cloud` («Точний (хмара)», D39) | extra-large pose (`yolo11x-pose`) | 1920 | every frame | far side / hard footage; runs on Modal |

- **Far-half crop** (`balanced`, `accurate`; only if the video is calibrated before processing,
  D37): the far half (y 9 … 22 m, x −1 … 10 m) is projected into the image, raised by 2.6 m for
  standing/jumping players (horizontal metre scale used vertically), + 16 px. Skipped if it covers
  > 50 % of the frame. Each frame is detected twice: full frame at the preset `imgsz`, and the crop
  at 1.6 × its long side (multiple of 32, 640 … 1440). Crop boxes cut by an inner crop border are
  dropped; a full-frame box with IoU ≥ 0.5 to a crop box gives way to it. The crop and its `imgsz`
  are part of the checkpoint's model label (no resume across variants).

- **Eco preset** (D41, `cv/eco.py`): the `detect` job runs players and ball in one pass over the
  video (one decode; the `ball` job then only builds the trajectory). Models and sizes are those
  of `accurate`; the saving comes from looking at fewer frames. The ball network never runs on TensorRT:
  it is too small to be worth an engine.
  - *Play search* (`cv/play.py`): `yolo11n` at 1280 on ~5 frames per second looks for the ball above
    the floor's horizon line (= higher than the camera) inside the court volume. Play = from 4 s
    before to 3 s after such sightings, gaps ≤ 8 s joined; manual rallies and clicked players count
    as play. Stored in `play.json`. The whole video counts as play if it is not calibrated, is a
    training, the camera is higher than 4.5 m or sees too little above the horizon, or if less than
    10 % play is found.
  - Players: every 2nd frame in play, ~5 per second in breaks. Ball: every frame in play, none in breaks.
  - *TensorRT* (optional, `scripts/setup-tensorrt.sh`): FP16 engines with a fixed shape and batch 4 in
    `DATA_DIR/models/engines`, built once per model and shape and checked on a photo. Any problem →
    PyTorch. `ECO_TENSORRT=false` switches it off.
  - Video decoding on NVDEC if a test on the first frames gives the same pictures, else on the CPU.
  - *Cooling*: at `GPU_PAUSE_C` (80 °C) the pass waits until `GPU_RESUME_C` (70 °C), ≤ 3 min at a time.
  - `python -m volleytrack.worker.benchmark` compares presets on a clip of an own video.

- **Cloud preset** (D39): the `detect` and `ball` passes of `cloud` run on a Modal GPU (default
  L40S, `MODAL_GPU`), everything after them runs locally. The worker uploads the proxy to the
  owner's Modal volume (`<owner_id>/<video_id>/proxy.mp4`), starts `run_pass` with the same spec
  as the local pass (model, imgsz, stride, far crop — zoom 2.0, up to 1920), shows remote progress
  in the queue, then downloads the Parquet parts + checkpoint into the same local folders and
  removes the remote outputs; the proxy is removed after the last cloud pass. The remote pass uses
  the same resumable loop on the volume; a restarted worker re-attaches to the running call
  (`cloud_call_*.json`), a cancel stops it. Ball: `yolo11x` at 1920, or own `BALL_MODEL` weights
  uploaded once by content hash. Before starting, the UI shows the Modal status (SDK installed,
  token configured) and a rough time/cost estimate; measured speeds (`DATA_DIR/cloud_fps.json`)
  replace the assumed ones. Without internet only the local presets work.

- Batch frames (batch size 8, adjustable to VRAM 6 GB). Read frames with PyAV in a background thread.
- Write a Parquet part every 1000 processed frames + `checkpoint.json {last_frame_idx, part_no}`.
  On restart continue from the checkpoint. Progress = frames done / total.
- Log measured processing fps to job `stage` text and to the milestone report.

### 5.4b Ball (GPU, resumable, D34)
- Same loop as §5.4 with `SequenceBallDetector` (`cv/ball_net.py`, D53): a small network that sees
  nine consecutive frames at once, grey, 1024 × 576, and gives the ball for each of them. Stride 1,
  18 frames per batch, up to 10 candidates per frame, conf ≥ 0.2. Weights are bundled
  (`assets/ball/`), the same for all local presets; `cloud` still uses `yolo11x`.
  `.env`: `BALL_MODEL` (own weights: `.npz` for this network, `.pt` for a YOLO model; empty =
  bundled), `BALL_CLASS_ID` and `BALL_IMGSZ` (YOLO only), `BALL_ENABLED`.
- Trajectory (`build_ball_track`, CPU, seconds; rebuilt at the end of postprocess): drop boxes
  > 6 % of the frame width (a serve toss in front of the camera) or aspect > 3.5
  (motion blur); if the video is calibrated, drop candidates outside the **court volume** (court
  + 3 m on every side, raised by 7 m, convex hull in the image — cart, bench, lamps beside it);
  drop candidates inside the box (+ 15 %) of a person judged off the court (§5.6a: a ball they
  hold); linking gate `2.5 % × width × (1 + 0.5 × Δframes)`, gaps ≤ 0.15 s inside a tracklet;
  a bridge between tracklets must also fit the end velocity of the first one;
  drop spots that hold a candidate ≥ 4 s within an 8 s window (lamps, spare balls); link frame to
  frame with a constant-velocity gate (Hungarian), gaps ≤ 0.2 s; keep tracklets with ≥ 4 detections
  that move ≥ 1 % of the width, best total confidence first, one ball per frame (a tracklet that
  shares more than half of its span with better ones is dropped); with the nine-frame network also
  drop tracklets whose three surest detections average below 0.6 (D59); bridge gaps ≤ 0.4 s between
  tracklets if the jump is plausible; Savitzky–Golay (5, 2), but a point it would move by more
  than 0.3 % of the width stays as detected (a hit is a corner, not noise).
- No ball found is not an error (stats then have no ball hints). `POST /videos/{id}/ball` enqueues
  `ball → stats` for an already processed video.

### 5.5 Tracking (CPU)
- supervision `ByteTrack` fed with detections in frame order (`frame_rate` = proxy fps / stride).
- Output `tracks_raw.parquet`. Re-runnable without re-detection (different tracker params).
- `eco`: between two samples of a break the same people are paired by box distance and height, and
  ByteTrack gets the interpolated steps in between (never written); on the bare samples it loses
  everyone who walks.
- For stride > 1, positions between processed frames are interpolated later (§5.7).

### 5.5a Looks and jersey numbers (`cv/appearance.py`, `cv/jersey.py`, D52)
Runs in the `track` job right after ByteTrack, before the new tracks replace the old ones. ByteTrack
follows boxes by overlap only, so at a crossing it often goes on with the wrong person.
1. Every tracked person within 5 m of the court (everyone when not calibrated) is looked at about
   4 times a second, in one pass over the proxy: a vector from `yolo26n-reid` (OpenCV, CPU) and,
   when shoulders and hips are visible and the torso is not turned sideways, the number read by
   PARSeq (GPU when there is one) on two parts of the torso.
2. The vectors are turned into a basis learned from this video: pictures of one track within 1.6 s
   show one person, so what varies there counts little. Nothing is trained or stored beyond the video.
3. A track is cut where the mean look before and after differs (6 samples each side: similarity
   < 0.42; 12 samples without the 2 next to the point: < 0.25), and at gaps > 1 s. Within 0.5 s of a
   leap on the floor (> 3.5 m, §5.7) these limits rise by 0.15; a leap alone never cuts, because it
   is mostly the same player with hidden feet (D56). Two sure numbers
   that contradict each other lower the bar, the same number raises it. No piece is shorter than
   4 looks. The first piece keeps its number.
4. Result: `tracks_raw.parquet` with the pieces, and `looks.parquet` (look, clearness, number,
   probability per look). Both belong to one tracking run and are never changed afterwards.
A help, not a condition: with `PLAYER_LOOKS=false`, no network for the first download (105 MB into
`data/models`, checked by hash), no video, or too little to learn from, the job goes on without it and
§5.6a falls back to time and place. Videos tracked before this step need "Обробити" once.

### 5.6 Track filtering and team assignment
- Foot point = middle of the visible ankles (keypoint conf ≥ 0.3), else bottom-centre of the box
  → court metres via H.
- Keep a track if ≥ 70 % of its foot points lie inside the "play area": court extended by 1 m at
  the sides (benches and spectators sit along the side walls) and 4 m behind each end line
  (servers). Drop tracks shorter than 1.0 s. Drop tracks whose pose is seated (knees at about hip
  height: thigh height < 0.35 × torso height) in ≥ 60 % of the frames where it can be judged (D36).
  With looks (§5.5a) a track outside the play area stays, too, when it wears a player's look: mean
  similarity to the 3 most alike tracks of one half ≥ 0.6. Only people who were on the court, or
  who stand between the extended side lines: far behind the far end line a few pixels at the feet
  are metres, so waiting players land there, while benches stand beside the court (D56).
- Tracks whose median position is outside the sidelines within ±2 m of the net line are marked
  `hidden` (likely referees) — the user can restore them.
- Jersey colour: for up to 30 sampled frames per track, crop the torso (shoulder–hip rectangle
  from keypoints, shrunk 20 % / 15 %; fallback: box height 20–50 %, width
  25–75 %), take the median colour in CIELAB, store samples. Track colour = median of samples.
- Candidates are only the event's two teams (`team_a_id`, `team_b_id`); colours are sampled only
  for kept tracks.
- Assignment (D36): the side of the net first — a track is near if the median y of its foot
  points at least 1.5 m from the net is < 9 (at the net a few cm of error flip the side). A track
  seen only within 1.5 m of the net takes the side of the closest track that ends before it or
  starts after it (≤ 3 s, ≤ 2.5 m, the same player around a lost box), else the median of all. The near team is the calibration's `near_side_team_id`, else the way of putting the two
  teams on the halves with the smaller total colour distance (ΔE2000 to `color_primary` /
  `color_libero`). A track goes to the other team only when its colour clearly says so:
  `1 − d_best / d_second ≥ 0.4` **and** `d_side_team − d_other ≥ 10`, which follows a side
  switch inside a video when the kits differ. This holds only while the colours tell the halves apart: of the
  clearly coloured tracks within 60 s, ≥ 70 % agree with the side in each half, or ≥ 70 % disagree in both
  (D70). Otherwise (team colours that are not the real kits) the side decides. `team_confidence` = max(0.5, colour confidence)
  when colour and side agree, else 0.5. Without both event teams no team is assigned.

- With looks, tracks of both halves are first grouped into players; tracks near the net then take the
  side of their player, or of the team they look like when the kits differ enough (checked on the
  tracks well inside a half: ≥ 85 % right).

### 5.6a Player slots (stable identities)
ByteTrack starts a new `track_no` after every loss longer than its buffer, so one player becomes
many tracklets. After team assignment, postprocess stitches the kept, non-hidden tracklets of
each team into **slots** labelled `<team letter><n>` (A = "my team", then by name; `?` = team
unknown), numbered by first appearance.

With looks (§5.5a, `cv/recognise.py`): every pair of tracklets gets a score from similar looks, equal or
contradicting numbers (half of a number, 7 for 17, says nothing), and place when one follows the other
within 4 s. Tracklets seen at the same time (> 0.25 s, > 1 s with the same number) never join. Groups grow by the best mean score, then single
tracklets move to a better group. The capacity (6, or 7 with a libero colour) limits the slots, but every
further player with a sure number gets one. A tracklet left without a slot takes one from the tracklets seen
at the same time when these find another place and the total grows. A slot has a **read number**
with ≥ 3 sure readings' worth of evidence and ≥ 70 % of all its readings.

Without looks:
1. Min-cost matching (Hungarian) of tracklet ends to starts of the same team: allowed when the
   gap ≤ 8 s, overlap ≤ 0.2 s and the court distance ≤ 6 m/s × gap + 1.5 m; cost = distance
   between the ends extrapolated by their velocity to the middle of the gap + 0.5 × gap (s);
   starting a new slot costs 6. A team that ends above its capacity is also filled in order of
   appearance, and the result that gives more court time a slot is kept.
2. While a team has more slots than its capacity (6, or 7 with a libero colour), merge the two
   slots with the smallest mean jump at their junctions that never overlap in time.
3. If slots still overlap beyond capacity (more people of one team at once than can play), keep
   the ones with the most time on the court (± 0.5 m); the others get no slot (D36).
Result: `identities.json` (derived, rewritten every postprocess). Manual `identity` edits
(`{track_no, identity}`) move a track to another or a new slot and are applied on read.
Substitutions are not detected automatically, except that a substitute whose number is read gets an own
slot: the owner gives a slot a new number from a frame on (`assign_slot` with `from_frame`).
Display label everywhere (overlay, minimap, editor): jersey number if assigned, else the slot,
else `#<track_no>`. A track counts as a **player** if it is not hidden and has a slot or a number
(videos processed before slots existed: every visible track). Overlay, minimap and MP4 export
show players only; the player toggle "Усі люди" (`all_people=true`; export option `all_people`)
shows everyone. Stats group unassigned tracks of one slot into one per-video player `slot:A3`.

### 5.6b Starting lineup → slot numbers
The owner enters a lineup per team (and per set: `from_frame` = set start): jersey number for zones
1–6 and the libero. On save (and on "Застосувати" after re-processing):
1. Lineup frame = first non-deleted rally starting at/after `from_frame`, else `from_frame` + 1 s.
2. Slot position = median court position of its tracks within ±0.5 s; a slot belongs to the team
   most of its tracks got by jersey colour.
3. The team's half = median y of its slots (net y = 9). Zone centres: front row 2-3-4 at 1.5 m
   from the net, back row 1-6-5 at 6 m; right = +x on the near half, mirrored on the far half.
   Slots ↔ zones by minimum total distance (Hungarian); more than six slots → the six closest win.
4. Each matched slot gets its zone's number via `assign_slot`, limited to tracks starting in
   `[from_frame, next lineup's from_frame)`. Zones with no slot are reported back.
The libero number is stored; the libero slot is not detected automatically (assign it on the map).

### 5.6c Players clicked at the start (anchors)
Optional calibration step "Гравці на старті": on the calibration frame (and on the first frame of
each later set) the owner clicks each player's feet and may type the number and tick the libero.
Needs a saved calibration. On save: court position = click through the homography; side = y < 9 m
near; team = the owner's choice, else near side → calibration's near-side team, far side → the
other event team. A number may appear once per team per frame. For each team the numbered,
non-libero clicks are matched to zones 1–6 (as §5.6b step 3) and written as that team's lineup at
`from_frame` = the anchor frame (same row as the zone grid, which stays a manual override). A
processed video gets a postprocess + stats refresh.
In processing:
1. Tracking: for ±1 s around the anchor frame the box under each click (inside the box grown 15 %,
   closest foot point, one box per click) gets confidence ≥ 0.6, so ByteTrack starts a track even
   for a weak far player. Stored `conf` stays the detector's.
2. Postprocess: each click is matched one-to-one to the raw track at it (±0.5 s); that track's team
   becomes the clicked team. Stitching (§5.6a) never puts two clicks of one frame into one slot and
   never drops a clicked slot as overflow; capacity grows to the number of clicks.
3. Numbers: per track, the last non-undone manual `assign` wins; else the click's number for the
   slot, for tracks starting before the next anchor frame (first anchor frame covers the video
   start); else the number read off the jersey (§5.6a), unless the owner gave that slot another
   number or that number to another slot; else no player.

### 5.6d Suggested players and numbers (`cv/starters.py`, D62)
On "Гравці на старті" the owner can ask for the players of the current frame instead of clicking them.
1. Looked at: from 15 s before to 60 s after the frame, not across a marked side switch.
   - Processed video with looks (§5.5a): its tracks, at once.
   - Otherwise a job `starters` (its frame is in `jobs.checkpoint`): the stretch is copied out of the
     proxy without re-encoding, people are found at about 12.5 pictures/s with the model of `accurate`,
     then tracked and read as in §5.5a. It runs before waiting processing jobs, stops nothing when it
     fails, and leaves the video's status and files alone.
2. Tracks are filtered (§5.6), given a side and grouped into players (§5.6a), without the event's
   teams. Of the players seen within 0.5 s of the frame at most six per side are suggested, those on
   their half of the court first.
3. Number: all readings of that player in the stretch. `sure` from 3 readings and 70 % agreement on
   (the bar of §5.6a), if it was also read on the track standing on the frame: a number carried over from
   another track by looks was sometimes a neighbour's in the far half. From 1.2 and 50 % on it is still
   offered, marked "не певно". One number goes to one player per side.
4. For a player without a number the page offers the team's earlier numbers: latest lineup first
   (this event before others), then the other numbers of the team by how many videos they appear in.
Nothing counts before the owner confirms it: a confirmed suggestion becomes an ordinary click (§5.6c)
and has to be saved. Clicks and suggestions within 1 m on the court are one person; a click without a
number is offered the number read there. Entered numbers are never changed.

### 5.7a Bridging longer gaps (estimates)
After stitching, gaps of one slot (between its tracks, or inside one track) up to 4 s get positions
on a cubic Hermite curve between the last sample before and the first after (end velocities
from 0.4 s, capped at 6 m/s), clamped to the play area, flagged `interpolated` + `estimated`.
A player lost and never found again gets nothing. Estimated rows count for distance, time,
heatmap and zones, never for max speed or sprints. For display the last seen box and keypoints of
the track before the gap are moved to the estimated foot point and scaled by the perspective;
the browser draws them faint and dashed (flag 2), the MP4 export thin.
Ball (§5.4b): a gap up to 1 s is filled along one parabola x(t), y(t) fitted to ≤ 6 detections on
each side, when the fit error ≤ 0.4 % of the width and the end velocities fit a free flight (same
horizontal direction, vertical velocity not turned upwards); otherwise the linear rules apply.

### 5.7 Post-processing (positions in metres)
Applied on read of raw tracks + `track_edits`:
1. Replay the edit log to get final tracks (`cv/edits.py`): a split gives the second part its own
   track number (100001, …), a merge gives all parts the first track's number, a deleted track is
   dropped. Tracks the owner restored, merged or numbered skip the filters of §5.6. The log is
   replayed wherever raw tracks are read (overlay, export, editor), so all show the same tracks.
   A new tracking run numbers people differently: active edits then move to the new tracks by box
   overlap (IoU ≥ 0.5) as new log entries, the old entries become `undone`. Moves between slots
   are not carried over (slots are stitched anew); an edit whose person is not found is dropped.
   The queue shows "edits kept X/Y".
2. Project foot points to metres.
3. Split at gaps > 0.5 s and where the track jumped to another person (more than 3.5 m at once and it
   stays there). The last sample before such a jump gets a speed above the cap, so no stats use it.
4. Smooth every stretch (`cv/smoothing.py`, D44): least squares of the misfit plus the change of
   velocity. A sample counts by its uncertainty on the floor (2 % of the box height for ankles, 4 %
   for the box bottom, times the metres per pixel there), samples far off the path lose weight.
   Frames without a detection come out of the same fit (`interpolated = true`).
   `still` = within the second around the frame the path stays inside 0.15–0.4 m (more where
   positions are less certain).
5. Speed from smoothed positions; samples with speed > 9.0 m/s are marked invalid (excluded from
   distance and speed stats).
6. `visible` = position inside visible polygon and not in a `camera_motion` segment.
Result: `positions.parquet`.

### 5.7b Jump height (`cv/jumps.py`, D55), always an estimate
- In the air only gravity moves the hips. A jump is a stretch of 0.36–0.95 s in which their height
  above the floor follows a parabola with g = 9.81 m/s² (misfit ≤ 4.5 cm; the curvature found without
  assuming g lies within 0.65–1.45 g) and the ankles leave the floor too.
- **Height** = top of that parabola minus the height of the hips while the same person stands upright
  (80th percentile within ± 6 s). This is the rise of the body, not the reach above the net.
- Metres come from the camera of the calibration (`cv/flight.py`) and the place on the floor between
  takeoff and landing; in the air the feet project metres too far away. The samples of all tracks of one
  player slot are taken together. When only takeoff or only landing is seen, the other is taken to be at
  the same place, with a larger error.
- Kept: 0.28–1.15 m; lower ones are hops. Hips raised for more than 1.5 s are a wrong place or size, no jump. Not in `camera_motion` segments. No skeleton at hips and ankles
  = no jump.
- Error (one standard deviation) = upright height 4 cm, scale 4.5 % of the hip height, misfit, unseen end.
- Written at the end of post-processing to `jumps.json`, an empty list when there is none.

### 5.6d Side switches inside a video (D45)
- `videos.side_switches`: sorted frames from which the teams stand on swapped halves. Marked by the
  owner under the timeline; set breaks without a mark are suggested, never applied by themselves.
- Team by side, slots without teams and clicked players use the "team frame" (`cv/sides.py`): court
  positions turned by 180° while the teams are swapped. Raw tracks and `positions.parquet` stay in
  real court coordinates.
- Saving recomputes a processed video (postprocess + stats). Clicked players that had the team of
  their side, and the lineup made from them, move to the other team; an own choice stays.

### 5.8 Rally detection
- Activity signal: median speed of all on-court players per frame (visible positions inside the
  court ± 1 m), smoothed over 1 s.
- Hysteresis: start when activity > 1.2 m/s for ≥ 1.0 s; end when < 0.6 m/s for ≥ 2.0 s.
  Rally start is moved back to the last frame where a player stood behind an end line (serve), if
  within 3 s. Min rally 3 s; merge gaps < 1.5 s.
- **Ball (if `ball_track.parquet` exists):** for each rally, ball points from 3 s before start to 2 s
  after end; if they cover ≥ 30 % of the rally: auto start → first ball sighting, auto end →
  floor bounce + 0.5 s (each only if within 3 s). Bounce = first local maximum of image y with a
  sharp down→up turn from 1.5 s before the rally end on. Landing pixel → court metres via H →
  side (net at 9 m), in (≤ 0.2 m outside) / out (≥ 0.5 m outside). Winner hint: in → the other
  side's team, out → the landing side's team (team side = median `y_m` of its players in the rally).
  Stored per rally id in `ball_hints.json`, returned as `ball` in `GET /videos/{id}/rallies`.
  No bounce → `confidence: low`, no side, no winner. Hints never change manual rallies.
- **Second look (D70, `cv/rally_check.py`)**, only when the ball was seen in at least half of the rallies:
  - no rally: the court was nearly empty 1–3 s before it (less than 1/3 of the people usual at that moment:
    time-out, set break) and the ball is seen in less than 1/3 of its frames; or it starts less than 6 s after
    the rally before and the ball is seen for less than 4 s (joy, changing places);
  - a ball flight (sightings ≤ 1 s apart, ≥ 1 s long) that ends at most 1.5 s before the start is the serve: the
    rally begins there (at most 7 s earlier, not within 2 s of the rally before). In a rally without any ball the
    flight may end up to 6 s earlier: after an ace only the joy moves people;
  - a flight of ≥ 4 s in a pause of at most 60 s, ≥ 6 s away from both neighbours, becomes a rally, unless the
    court was empty in the 15 s before it (balls hit after a time-out).
- Thresholds live in settings (advanced). Auto rallies are editable (move boundaries, add, delete).
  Each of these queues the job `stats`, so that actions and winners follow (§5.15). Score entries do
  not: the score is derived on read.
- A new detection replaces only untouched auto rallies. Moved ones become `source = 'edited'` and
  stay, like manual ones; a deleted one leaves a marker so it is not found again; an auto rally
  with a winner, server or set start entered by hand only takes over the new bounds.
- `serving_team_id`: serve seen in the flight (§5.8b), else the winner of the rally before, else the team of the
  player behind an end line at rally start, if any (officials stand there too, so it comes last).
- Trainings: rally detection is skipped (can be enabled manually per video).

### 5.8a Score (point winner per rally)
- Every rally can carry the team that won it (`point_team_id`, team A or B of the event). In v1 it is
  entered by hand with one click (`point_source = 'manual'`). The stats step fills it from the
  ball flight and the next serve (§5.8b), else from a sure ball hint (bounce seen, `confidence =
  'high'`, §5.8), as `'auto'`; without either it stays empty. A
  manual value is never overwritten by an automatic one. The scoreboard shows the ball hint under the
  buttons.
- The score is **derived, never stored**: rallies of all the event's videos in video order
  (`order_index`, then `frame_start`). Rally-point scoring; a set ends after the rally that brings a team
  to 25 points (5th set: 15) with a 2-point lead; the next rally starts the next set. Rallies without a
  winner leave the score unchanged.
- Set boundary overrides per rally: `set_start = true` starts a new set at this rally, `false` keeps
  counting the current set (e.g. trainings to 30). A starting lineup saved from a frame > 0 (§5.6b)
  also starts a new set at the next rally unless that rally says `false`.
- Serving team per rally: manual (`serving_source = 'manual'`) > winner of the previous rally in the set
  > serve seen in the flight (§5.8b) > auto end-line heuristic (§5.8). A team that wins a rally served by the other team rotates once
  (side-out); rotation resets at every set start. With a lineup for the serving team, the server's
  jersey number = the lineup's zone (rotation mod 6) + 1 player.
- Re-processing recreates auto rallies; point winner, manual server and set override move to the new
  auto rally that overlaps the old one most.
- `GET /events/{id}/score` returns per rally: set_no, points/sets before and after, serving team and
  its source, server number, rotation; per set: points, winner, finished; and sets won. Without team A
  and B it lists the rallies with `needs_teams = true`.

### 5.8b Touches, landing and winner from the ball flight (D54)
Runs in the stats step when the video has a calibration, a ball track and people (`cv/flight.py`,
`cv/touches.py`, `cv/rules.py`, `services/plays.py`). Seconds of CPU per rally, no network.
- **Camera:** position and focal length follow from the calibrated floor. No plausible camera → step skipped.
- **Flight:** the ball flies freely between two touches, so its picture curve and gravity give the flight
  in metres. The sightings of a rally (interpolated ones left out) are cut into such flights; every turn
  between two flights is a touch or the floor. Consecutive flights are fitted together.
- **Who:** people close to the ball in the picture (forearms of the skeleton, else the box) and at a
  matching depth. The half of a player is the half of their team in this rally.
- **Rules** choose the cheapest reading of the whole rally: serve from behind the end line over the net;
  at most three touches per side, the block not counted; nobody twice in a row except after a block; a
  ball leaving the floor is slower than it came. Rules cost, they do not forbid: sightings are missing or
  false now and then.
- **Serve (D63):** seen from behind the court the depth of a far ball is nearly free, so every turn before
  the rally is live is asked how well it fits a hit behind each end line, with the toss before it out of the
  same hands and the flight after it leaving that line at ≥ 7 m/s. The other side touches a serve 0.8–1.9 s
  after the hit; a ball the server has in the hands again was only tossed; bounces before the serve cost
  little. The server stands in the service zone, or stood there up to 1.2 s before (jump serve), or their
  feet are cut off by the picture. If no hand was seen at the ball, the player behind that end line closest
  to the ball at the hit or the toss is named, unless seen inside the court at the hit (hidden feet).
- **Names:** `serve`; `reception` = first touch after the serve; `dig` = first touch after any other ball
  from the other side; `set` = later touch that stays on the own side; `attack` = ball sent over from
  above 2.15 m at ≥ 10.5 m/s, `tip` = the same but slower; `block`; `over` = any other ball sent over the net.
- **Ending:** `in`; `out`; `block_out` (last touch was a block); `touch_out` (last touch was a reception,
  dig or set); `net`. If the ball is lost before the floor, its last flight is followed down
  (`seen = false`). A landing within 1.2 m of the net names no winner: depth is too uncertain there.
- **Winner:** the side opposite to the landing, or opposite to the last touch for a ball out. Then the
  serve of the next rally is checked, since the winner serves: agreement → confidence 0.95; no landing →
  the next server's team (0.7); contradiction → the next server's team, marked unsure (0.4). After a pause of
  45–75 s (time-out, or a missed rally) or with a weak sign of the serve the values are 0.75 / 0.5 / 0.4. Not
  across a set start or a pause over 75 s. The landing alone gives at most 0.65, so it always goes to the
  review (§5.8, D57): in the measured set it was right in about 6 of 10 rallies.
- A serve seen flying over the net sets `serving_team_id` (before the end-line heuristic of §5.8). One that
  nobody touched afterwards (ace, net) counts if it was hit from ≥ 1.8 m at ≥ 9 m/s and either the server or
  the landing was seen. A first touch later than 8 s after the start is no serve.
- Weak signs of the serve, within 4 s of the start: the first ball comes over the net at ≥ 20 m/s, or somebody
  seen hit it as a serve from ≥ 2.5 m and nobody touched it again.
- `touches.json`: rally id → `touches` (frame, kind, team_id, track_no, number, identity, stand_m, side,
  x_m, y_m, z_m, speed_mps, confidence, time_sure = false if the ball came into view after the hit),
  `ending` (frame, result, x_m, y_m, side, seen) or null, `winner`
  (team_id, by = `landing`|`next_serve`|`both`, confidence), `server` (team_id, sure). `ball_hints.json` takes over landing, `result`
  and `winner_by`.
- Limits: `docs/BALL.md` §4.

### 5.8c Serve speed (`cv/serve_speed.py`, D55), always an estimate
- The serve, the player who hit it and the next touch (or the landing) come from `touches.json` (§5.8b).
- The sightings of the ball in between are fitted with a flight with gravity **and air drag**, held at the
  start by where the server stood and at the end by the receiver or the landing. Speed = at the hand.
- No speed when: no server was found (§5.8b), the ball came into view after the hit, it was hit below 1 m,
  fewer than 6 sightings or 0.35 s of flight, a poor fit, an error above 15 %, or a speed outside 7–38 m/s.
  A missing value is better than a wrong one.
- Written by the stats step to `serves.json`: rally id → frame, track, speed, error.

### 5.8d Check against the real score (D68)
- The owner enters how the sets really ended (up to 5, team A : team B). The counted score is never replaced by it:
  the difference per set and team says how many points are missing or too many, and the program lists places to look at.
  Stored in `settings` under `real_score:{event_id}` (`team_a_id`, `sets`), hidden from `GET /settings`, deleted with the
  event, turned round when teams A and B are swapped.
- **Set borders.** One lost point moves every set border the rules give, so the rallies are first shared out among the
  entered sets: points that fit, long breaks, a new file; `set_start` and lineup marks of the owner stay. Borders that
  differ from the counted score are offered as one button (writes `set_start`).
- **Places for a missing point:** a rally without a winner; a pause of at least 1.5 times the usual one (median of the
  pauses up to 60 s, 20 s while fewer than 5 are known); a point whose team does not serve next; the end of a set whose
  last point went to the loser; the start and end of a set, and where the match changes files; a very long rally
  (maybe two in one). **For a point too many:** unsure winners of that team; very short rallies, without touches or
  right beside another one.
- Every place has a chance (`high` ≥ 0.7, `medium` ≥ 0.4) from fixed weights: first guesses, not measured on a whole
  match. The screen shows about two places per missing point, likeliest first, the rest on request.
- **`missed.json`** (stats step, `cv/missed.py`): the long pauses, and up to 60 s before the first and after the last
  rally of a file, are searched again with a lower bar (0.9 m/s for 0.5 s, from 1 s length) and for a seen ball. What is
  found goes through §5.8b; a serve in the flight makes the place likely and gives its borders. It is only a hint and
  never becomes a rally by itself. Not for trainings. A video processed before has no such file until its next `stats` run.
- Answers use what exists: a missed rally is added by hand with its winner, others are answered as in §5.9g. Skipped
  places are forgotten when the screen is closed.

### 5.9 Statistics (definitions — use exactly these)
All per final Player (team + number) and also per unassigned track. One sample per player and frame,
also when several of their tracks overlap; max speed and sprints within unbroken stretches only.
- **Visible time** `visible_s`: time with valid, visible samples.
- **Distance** `distance_m`: sum of step lengths over valid visible samples; while the player stands on
  the spot (`still`) only from the first to the last sample, since the jitter between is no walk.
- **Distance per minute** `distance_per_min = distance_m / (visible_s / 60)` — used for comparisons.
- **Max speed** `max_speed_mps`: max of speed averaged over 0.5 s windows (valid samples only).
- **Avg speed** `avg_speed_mps = distance_m / visible_s`.
- **Sprints** `sprints`: episodes with speed > 4.0 m/s lasting ≥ 0.5 s.
- **Zones** 1–6 per half, relative to the team facing the net: front row = within 3 m of the net,
  back row = rest of the half; columns 3 m wide. Zone 1 = right-back, 2 = right-front, 3 = middle-front,
  4 = left-front, 5 = left-back, 6 = middle-back (right/left as seen by the team facing the net).
  `zone_pct[z]` = share of visible time in the own half's zone z. Time behind the end line counts
  to the nearest back-row zone.
- **Heatmap**: 2D histogram 0.25 m cells over the extended court, Gaussian blur σ = 0.5 m, normalised
  per player; invisible area masked.
- **Serve formation**: for every rally, positions of all players at `frame_start`. Per player: mean
  position + all points. Group by serving team; when a server of the team is identified, group by that
  server's jersey number ("rotation key").
  Drawn on the halves of the event's first video, also after a side switch or in a video that starts
  the other way round (near-side team of the calibration).
- **One set or rally** (`set_no` / `rally_id`): the same numbers from the frames of that part, read
  from the rallies as they are now. A set runs from the start of its first to the end of its last
  rally, pauses included.
- **Reliability**: `estimated_s` = part of `visible_s` bridged while the player was hidden. Seen share
  = 1 − estimated/visible: ≥ 90 % reliable, ≥ 70 % partly estimated, below mostly estimated. Longer
  gaps are not estimated and only lower the visible time.
- **Rotations**: points won and lost by each team in each of its 6 rotations, per set, split by own
  serve and reception; the rotation is the one the rally was played in (before its side-out). Sets are
  only added up, by the player in zone 1, when every set has its lineup. Rallies without a winner and
  an unknown first server are reported, since later rotations can then be off.
- **Rally stats**: duration, distance per player within the rally, serving team, set, point winner and
  score after the rally (§5.8a).
- **Event stats** = aggregate over the event's videos (time-weighted), excluding unreliable segments by
  default.

### 5.9a Actions: found by the program, corrected by hand (D48, D54)
- Two sources are merged on every read: the touches of §5.8b (`source = 'auto'`, with confidence, place and speed) and
  the owner's tags (`'manual'`). A tag replaces **one** found action, its own, and never one that another tag has
  replaced. In this order, each time the closest one: the same frame and team; the same kind and team within 0.7 s;
  the same kind or the same team within 0.7 s (the other was read wrongly); the same kind and team up to 2.5 s before
  (a key pressed late); any other within 0.7 s, but never a block for an attack or an attack for a block. So a
  confirmed attack keeps the block right after it. A tagged serve or ace replaces the found serve anywhere in the
  rally; if none was found, everything found within 0.7 s around the tag, since the other side needs longer to reach a
  serve. Actions are in the order of the touches: a tag set late stands where the action it replaced was. The kind
  `none` says that nothing happened, is not counted and replaces only an action of its team. A tag of the same team
  takes over place and speed of the action it replaces. Found actions are only written to the database when the owner
  confirms them.
- A tag = moment, kind, team and jersey number as entered (number empty = only the team is known). It is
  not tied to a track: processing, track edits and new numbers for a track never change a tag.
- Rally of a tag: the one on at that frame, else the closest within 3 s; else none (counts for the
  whole event only). Worked out on read, so moved borders count at once.
- Per player, for the event, a set or a rally: serves (aces included), aces, receptions, sets, digs,
  attacks (tips included), tips, blocks, errors, points won. An ace is always a point; an attack, tip or
  block is one when its team won the rally and the other side at most touched the ball once more in vain
  (reception, dig, block). A found serve that won the point the same way is an ace. `auto` = how many
  counted actions nobody has checked yet. Rallies that end with an attack or block but have no winner are
  reported. Tags never set the point winner.

### 5.9b Notes (D49)
- A note = moment and text (up to 500 characters) on a video. Rally of a note: as for tags (§5.9a), worked
  out on read. Notes hold no names: players are written by number (hint under the field).

### 5.9c Jumps and serves per player
- Worked out on read from `jumps.json` and `serves.json`: count, average and every moment, best first, for
  the event, a set or a rally. Jumps count from 1 s before to 1 s after a rally; an event without rallies
  counts all of them.
- A serve or ace tagged by hand names the server of its rally, before the player found by the program.
- `outdated` lists processed videos without these files: they need "Обробити" again.

### 5.9d Attack and serve map, reception quality
Worked out on read from the merged actions of §5.9a and the `ending` in `touches.json`
(`services/shots.py`), so corrections count at once. Places are turned so that the team plays upwards.
- **A tag keeps the place:** an owner's tag that replaces a found touch of the same team takes over its
  place, speed and half. A tag where nothing was found has no place; it counts but is not on the map.
- **Shot** = serve, ace, attack or tip. It starts at its touch (a serve behind the end line, an attack in
  the own half, whatever the uncertain depth says) and ends at the next touch, or at the landing when
  nobody touched the ball any more or a block did not keep it in play.
- **Result:** `point` as in §5.9a; `blocked` = next touch is a block of the other team; `error` = tagged as
  one, or the last touch of a lost rally with the ball out, in the net or on the own half; else `played`.
  A lost rally whose last ball came down in the other half blames nobody: a touch was missed there.
- **Zone** = zone of the other team where the ball was touched or came down in. Efficiency =
  (points − errors − blocked) / all.
- **Reception quality** = how far from the setter's place the next touch of the team found the ball. That
  place is x = 6 m from the left line, 1 m off the net (between zones 2 and 3). 3 perfect: ≤ 2 m;
  2 good: ≤ 3.5 m; 1 poor: further, or straight over the net; 0 lost: the rally ended with it. Not rated
  when the next touch was missed (sooner than 0.4 s, later than 4 s, or a team and a half that
  contradict each other). Average and "positive" (2 and 3) are of the rated ones.

### 5.9e Attack efficiency, pairs and runs of points
Worked out from the shots of §5.9d and the score of §5.8a on every read; nothing is stored.
- **Efficiency** of any group of attacks (tips included) = (points − errors − blocked) / all, so −100 to 100 %.
  Below 5 attacks it is shown muted.
- **How an attack came about** (`phase`): `reception` = the team's first attack after the other team's serve;
  `counter` = any later one (after a dig, a block or a ball that came back). When the reception was not seen,
  the serve right before the team's touches decides; when neither was seen it is unknown and in neither group.
  `pass_quality` is the grade of that reception: good = 2 or 3, bad = 0 or 1.
- **Pair** = a set and the attack right after it (0.4 to 4 s) by the same team. The same number twice in a row
  cannot be, so such a pair is left out. A pair with an unknown number is listed as "?".
- **Run** = 3 or more points in a row by one team in one set. A rally with an unknown winner ends it, a
  replayed one (nobody's point) does not. The server is the one of the run's second and later rallies.

### 5.9g Doubtful rallies and the owner's answers (D57)
- A rally is doubtful, worked out on every read, when its point winner was not entered by hand and
  - `no_winner`: there is none; `conflict`: the next serve contradicts the landing (§5.8b); `winner`: the
    winner's confidence is below 0.7 (videos processed before §5.8b always);
  - or `action`: the action that brought the point is a found one with confidence below 0.6 (also when the
    winner was entered by hand). Other unsure touches do not count: nearly every rally has one.
- One answer settles a rally. `point` names the winner (`point_source = 'manual'`), `no_point` says that
  nobody won it (`point_source = 'manual'` without a team: not filled by a later run, not reported as
  missing), `not_rally` removes it like deleting does. Rallies whose media was deleted are not asked.
- With `actions_checked` the listed found actions become tags, and that list is final: what a later run
  finds on top in this rally is not shown. Without it the found actions stay found ones.
- An answer can be taken back: point and rally return to the state before it, the tags it made go. After a second
  answer (§5.8d may ask about an answered rally) that is the first answer, kept in `found.earlier`; a second answer
  never opens a confirmed list of actions again. A point
  cleared later by hand opens the question again.
- `rally_reviews.found` keeps the program's own version from before the first answer: borders, winner,
  reasons and the entry of `touches.json` (touches, ending, winner). With the winner and the tags of the
  rally as they are now it is one example for training or for measuring; an answer without
  `actions_checked` says nothing about the actions. A review goes with its video.

### 5.9h How a team plays, over its events (D61)
- `/teams/{id}/scout` returns the team's shots, receptions and rallies won on serve and on reception, per event,
  newest first. The page adds up the chosen events; events without found or tagged actions are named, not counted.
- **Findings** in plain sentences: top attacker, side of the net, zone of attacks and serves, most used pair,
  efficiency after a good and a bad reception, weakest receiver and zone, rallies won on reception and serve.
  A share needs 10 cases, a player, pair or zone 5; a shared first place gives no sentence.
- Zones of attacks and serves are those of the other team, zones of receptions the team's own. Shown with how
  many of the touches nobody has checked.

### 5.9i Plus-minus and combinations (D67)
- `/events/{id}/on-court` returns every rally with its winner and the known players of both teams (`numbers`,
  `full`), worked out on read (`services/oncourt.py`). Two teams are needed.
- **On the court** in a rally: a player with a number seen between the sidelines (± 0.5 m) in at least 25 % of the
  rally's frames, or tagged by the owner in it. A player missing for at most 2 rallies inside a set, seen
  before and after, is added when there is room for everybody it could be.
- `full` = exactly six are known. More than six at once means a wrong number: the six seen longest count, not `full`.
- **Plus-minus** = rallies won − lost by the team with the player on the court; rallies without a winner do not
  count. **Without the player**: only rallies with a `full` lineup, as otherwise he may just not have been seen.
  Difference = share won with − without, in percentage points. Shares of fewer than 10 rallies are muted.
- **Combinations** of 2, 3 or all 6: at least 10 rallies together, largest share won first. For 2 and 3 the others
  must also have played at least 10 rallies without each member; otherwise a pair only repeats its partner.

### 5.9j Holes in the defence (D66)
Worked out on read (`services/defence.py`) from the merged actions, the `ending` of `touches.json` and
`positions.parquet`. Places are turned so that the team plays upwards. Every ball from the other team counts
at most once:
- **Fall:** the rally ended with the ball down in the court on the half of the team that lost it. `untouched` =
  the last touch was the other team's; `block` = the team's own block; `touched` = the team had it and could
  not keep it. Not a fall: its own failed attack, a ball that went out off a touch, a landing that contradicts
  the point winner, a replayed rally.
- **Held:** a reception or dig after which the team sent the ball back or won the point; at the place of that touch.
- **Closest player:** of the players of that team seen within 0.2 s of the landing, by the distance on the
  floor. Up to 2 m is "near", further is "far". Nobody seen → nobody is named. An untouched ball with the closest
  player "far" fell into an **empty place**.
- **Squares:** the half in 3 × 3 squares of 3 m, each with falls and all balls that came there. The weakest one is
  named from 3 falls on, unless two share the first rank.
- A landing that was not seen itself (`seen = false`) is drawn faint, marked as approximate and counted below the map.

### 5.10 Comparison
For players of the team with `is_mine = true`, across selected events: `distance_per_min`,
`max_speed_mps`, `sprints per rally`, zone distribution. Shown as charts (§9.6).

### 5.10a Player profile
One player (team + number) over all events of the team and all trainings, oldest first: time on court,
distance, distance/min, maximum speed and the tagged actions of each event. Seasons run from August to
July. Movement numbers computed before D44 (recognised by the missing estimated time) are left out of
charts and totals, with a hint to process those videos again; their actions still count.

### 5.11 Excel export (`/events/{id}/export.xlsx`, openpyxl)
Sheets (Ukrainian headers, bold, frozen first row, number formats, column widths):
1. `Подія` — title, date, kind, teams, videos, total duration, processed time, preset, score by sets
   ("3:1 (25:20, …)").
2. `Гравці` — team, number, visible min, distance m, distance/min, avg km/h, max km/h, sprints,
   zone 1–6 %.
3. `Розіграші` — no., video, start (mm:ss), end, duration s, serving team, set, point winner,
   score after, point source.
4. `Розстановка` — rally no., team, player, zone, x, y at rally start.
5. `Сети` — the players' numbers per set.
6. `Ефективність` — points per team, set and rotation.
7. `Дії` — tagged actions per player (§5.9a).
8. `Довідка` — definitions from §5.9 in Ukrainian.

### 5.12 Rendered MP4 export (D33)
A worker job (`jobs.kind = "export"`) renders one video with the overlay burned in.
- Options: overlay `boxes | skeletons | both | none`, labels on/off (number → slot → `#raw`, tag in
  the team's primary colour, accent green when the team is unknown), mini court map on/off
  (top-right, same orientation as the app minimap, dots in team colours), ball on/off (default
  on: yellow marker + 10-frame trail, ring when interpolated, as in the player; nothing without a
  ball pass), people off the court on/off (default off, §5.6a), resolution
  `source | 720 | 480` (never upscaled), range = whole video, one rally, or `from_s`–`to_s`.
- Data = what the browser player shows: raw tracks with gaps ≤ 1 s filled on read (interpolated boxes
  drawn thinner instead of dashed), boxes held for 2 frames like the player, positions for the map.
- Proxy frames are read sequentially (one seek to the range start), drawn with OpenCV, piped as raw
  BGR into ffmpeg. Encoder: `h264_nvenc` if a tiny test encode works on the machine, else `libx264`
  (`veryfast`, CRF 21); a failed NVENC render is retried once with libx264. Sound comes from the
  original file when it is still there (the proxy has none). `+faststart`.
- An export waits until processing jobs of the same video queued before it are done, never cancels
  or is cancelled by the processing chain, and a failure does not mark the video failed.
- "Clear finished" in the queue keeps finished exports (they are the download list); removing an
  export job deletes its file.

### 5.11a PDF report (`/events/{id}/report.pdf`, D50)
For the coach, at most two A4 pages, printable on one sheet.
- Page 1: title, day, place; sets and points; the longest rally, distance, speed and most points; the own
  team's players (movement and tagged actions). The own team stands first, else team A.
- Page 2: points per rotation (sets added up only with a lineup in each); half-court heatmaps of the six
  players with the most time, net on top; notes; the opponents.
- Players without a number are only counted. Numbers from before D44 are marked `*` and are never "the best".
- What does not fit is left out with a line that says how much (18 own players, 14 opponents, notes as far
  as there is room, two lines each).

### 5.12a One video of selected rallies and moments (D49)
- An `export` job on the video of the first clip; its JSON sidecar has `clips`: video, frames, caption.
  Queue, cancel, download and removal work as in §5.12; it is listed with the event, not with the video.
- Clips in the order of play over all files of the event: a rally from 1 s before to 2 s after it; a note
  between rallies from 7 s before to 3 s after it; a note in a rally brings the rally. No moment is shown
  twice.
- Caption (can be switched off): rally number, set, score before the rally, and the notes, at most 4 lines.
- Every clip is rendered like an export, all in the size and frame rate of the first one (others are
  fitted with black bars) and with sound or silence, then joined without encoding again. If the GPU
  encoder fails on one clip, all are made again with libx264.
- Not cut from videos whose media was deleted. A finished video stays until it, or the video of its first
  clip (or that one's media), is deleted.

### 5.12b What the program suggests for that video (D58)
- **Best rallies** (5, 10 or 20; of both teams or only the points of one). Points: length (1 per 5 s above
  5 s, up to 3), digs (0.6 each, up to 2.4), attacks after the first (0.4 each, up to 2), the hit that won
  (ace, block 2; attack, tip 1.5), end of a set 2, or at most one point apart with at most five to go 1. Found
  actions count by their confidence. Reasons are named: long (from 12 s), defence (from 2 digs), winning hit,
  end of the set, close score. Rallies without a video file are not suggested.
- **Actions of a player**, a whole team or without a number: attacks with tips, serves, receptions, sets,
  digs, blocks or all; optionally only those that won the point. A clip runs from 4 s before to 3 s after the
  touch; an action that the clip before shows, or that follows within 1 s, prolongs that clip. The caption adds
  action, number, team and "очко". An action of a rally chosen as a whole brings no clip of its own.
- Everything suggested is ticked and can be unticked. Nothing is stored; tags, points and numbers corrected
  later change the suggestion at once.

### 5.13 Backup and restore (D47)
- One zip per backup in `data/backups/`: a consistent snapshot of `app.db`, the derived per-video files
  (top-level Parquet and JSON, `thumb.jpg`) and `manifest.json`. No videos, no raw detections, no exports.
- Restore replaces the present data of the whole app. First the backup is unpacked, checked and, if it
  comes from an older version, migrated on a copy; one from a newer version is refused. Then the present
  state is saved as a backup of its own (`before_restore`, the last 3 are kept), then the data is swapped.
- Restore is refused while any job is queued or running; making a backup only while tracks or
  statistics are being written.
- A restored video whose files are gone is marked `media_deleted`: statistics without playback.
- Backups hold the data of all users, so only an admin may use them.

### 5.14 Demo event (D51)
`POST /demo` returns the user's demo event and makes it on the first call: two teams, a match and one
video of about 1.5 minutes that the worker draws itself (`cv/drawn_match.py`, marked by `demo.json` in
the video folder). Calibration, clicked players with numbers, tagged actions and two notes are stored as if
the owner had entered them; everything else is computed by the normal pipeline. The drawn people and the
ball are found by colour, whatever preset is chosen, so neither a GPU nor a model is needed. It is an
ordinary event otherwise and is deleted like one (its two teams stay until deleted).

### 5.15 After a correction (D64)
- A track edit, lineup, click, side switch or calibration queues `postprocess` + `stats`; a rally added,
  moved or deleted queues `stats` only. Waiting runs are shared.
- Jumps (per player), actions (per rally), serve speeds (per rally) and player statistics are kept with a
  hash of everything they follow from (`cv/reuse.py`): positions, skeletons, ball, sides, calibration and
  the code of `cv/`. Only results with another hash are worked out again; the rest of a run is redone.
- The result is the same as without the kept files. Kept results unused for 5 runs are dropped, so an undo
  finds the old ones. The files are not part of backups.
- A stats run reads the rallies again before it writes, so corrections made meanwhile stay.

### 5.16 Password of the app (D69)
- Optional, off by default: one password for the whole app, no user name, no second account. Set, changed and
  removed in "Налаштування"; while it is set, every endpoint except `/health` and `/auth/*` answers 401
  without a session, media, exports and `/ws/jobs` included.
- Stored as an scrypt hash in `users.password_hash`, at least 6 characters. The session is a signed cookie
  (HttpOnly, SameSite=Strict): until the browser closes, at most 12 hours, or 30 days with "Запам'ятати на цьому
  комп'ютері". It is signed with the hash, so a changed password ends every other session.
- After 5 wrong passwords in a row each further one costs a pause of 30 s, during which none is checked.
- "Заблокувати" forgets the session of this browser and everything the page had loaded. The worker goes on.
- Forgotten: `scripts/windows/reset-password.bat` or `python -m volleytrack.reset_password` removes it.
- It protects the app, not the files: videos and database in `data/` are not encrypted. The server stays on
  127.0.0.1.
- Backups are made without the password, and restoring one keeps the present password.

## 6. API (FastAPI, prefix `/api`, JSON, all owner-scoped)

```
GET    /health
GET    /me                                   -> current user (v1: local)
GET    /auth/status                          -> {password_set, signed_in}; open, like login and logout (§5.16)
POST   /auth/login                           {password, remember}; 403 wrong, 429 paused
POST   /auth/logout
PUT    /auth/password                        {current, new}; new null removes it

GET/POST          /teams
GET/PATCH/DELETE  /teams/{id}
GET/POST          /teams/{id}/players
DELETE            /players/{id}

GET/POST          /events                    ?kind=&q=&from=&to=
GET/PATCH/DELETE  /events/{id}
GET               /events/{id}/stats         ?include_unreliable=false
GET               /events/{id}/score         derived score per rally and set (§5.8a)
GET               /events/{id}/notes         notes of all videos with their rally (§5.9b)
GET/POST          /events/{id}/reels         {rally_ids, note_ids, action_ids, captions, overlay, …} (§5.12a)
GET               /events/{id}/highlights    rated rallies with reasons, all actions (§5.12b)
GET               /teams/{id}/numbers/{n}/profile   one player over all events (§5.10a)
GET               /teams/{id}/scout                shots, receptions and points of a team per event (§5.9h)
GET               /events/{id}/shots         ?set_no=&rally_id=  shots and rated receptions with their places (§5.9d)
GET               /events/{id}/on-court      every rally with its winner and the known players (§5.9i)
GET               /events/{id}/defence       ?set_no=&rally_id=  balls that fell, with the team around, and held ones (§5.9j)
GET               /events/{id}/actions       ?set_no=&rally_id=  actions per player (§5.9a), `auto` = found ones
GET               /events/{id}/review        doubtful rallies with reasons, number of reviewed ones (§5.9g)
GET/PUT           /events/{id}/score-check   real score {sets: [[a, b]]}, differences, places (§5.8d)
POST              /events/{id}/score-check/set-starts   move the set borders to the ones found
GET               /events/{id}/export.xlsx
GET               /events/{id}/report.pdf    (§5.11a)
POST              /demo                      the demo event, made on the first call (§5.14)

POST   /events/{id}/videos                   multipart streaming upload -> video + proxy job
GET    /videos/{id}
PATCH  /videos/{id}                          order_index
DELETE /videos/{id}                          everything
DELETE /videos/{id}/media                    delete media, keep stats
PUT    /videos/{id}/side-switches            {frames: [...]}, recomputes (§5.6d)
GET    /videos/{id}/stream                   proxy.mp4 with HTTP Range
GET    /videos/{id}/frame?idx=               JPEG
GET    /videos/{id}/thumb

GET/PUT /videos/{id}/calibration
POST    /videos/{id}/calibration/preview     points -> homography, error, projected lines (no save)
POST    /videos/{id}/calibration/suggest     {frame_idx, points?} -> {found, points} (no save, §5.2a)
POST    /videos/{id}/calibration/copy-from/{other_video_id}

GET    /events/{id}/preflight                ?video_id= check before the start (§5.0)
POST   /events/{id}/process                  {preset, videos: [{video_id, calibration?: {video_id,
                                             frame_idx, near_side_team_id}}]} -> {queued}
GET    /disk                                 {free_bytes, reserve_bytes, drive}
POST   /videos/{id}/process                  {preset} -> enqueues detect→ball→track→postprocess→stats
GET    /jobs                                 ?status=
GET    /jobs/{id}
POST   /jobs/{id}/cancel
POST   /jobs/{id}/retry
GET/POST /videos/{id}/actions                {frame_idx, kind, team_id, number?} (§5.9a); GET also lists
                                             found actions (`source: auto`, id `auto:…`)
DELETE /actions/{id}
POST /videos/{id}/notes                      {frame_idx, text} (§5.9b)
PATCH/DELETE /notes/{id}                     {text}
POST   /videos/{id}/exports                  {overlay, labels, minimap, resolution, rally_id?,
                                             from_s?, to_s?} -> queued export job (§5.12)
GET    /videos/{id}/exports                  export jobs with options, progress and size
GET    /exports/{job_id}/download            finished MP4 (owner-checked)
WS     /ws/jobs                              push {job_id, status, progress, stage}

GET    /events/{id}/measures                 ?set_no=&rally_id= jumps and serves per player (§5.9c)
GET    /videos/{id}/overlay?from_s=&to_s=    boxes (+ `ball`: [frame, x, y, interp]) for a time window (≤ 20 s)
POST   /videos/{id}/ball                     enqueue ball → stats for a processed video
GET    /videos/{id}/positions?from_s=&to_s=  metres for minimap
GET    /videos/{id}/tracks                   list with thumbnails, team, player, duration
GET    /tracks/{id}/thumb
POST   /videos/{id}/track-edits              {op, payload}
GET    /videos/{id}/track-edits              edits that can still be undone
POST   /videos/{id}/track-edits/undo-last    undoes the newest action (all edits of one `batch`)
POST   /track-edits/{id}/undo
GET/POST          /videos/{id}/rallies
PATCH/DELETE      /rallies/{id}             PATCH also: point_team_id, serving_team_id, set_start
                                             (explicit null clears; §5.8a)
PUT/DELETE        /rallies/{id}/review       {verdict, point_team_id?, actions_checked?} / take back (§5.9g)

GET    /players/{id}/stats                   ?event_ids=
GET    /compare                              ?team_id=&event_ids=

GET/PUT /settings

GET/POST /backups                            list / make one (§5.13, admin only)
POST   /backups/upload                       add a backup file to the list
GET    /backups/{id}/download                zip
POST   /backups/{id}/restore                 -> {saved_as}: backup of the state before
DELETE /backups/{id}
```

Bad input is answered with 4xx, never 500: 422 for values that cannot be right (jersey number outside
1–99, colour that is not `#RRGGBB`, unknown court point, court points on one line, rally that ends
before it starts, team of another owner), 409 for a conflict (jersey number already in the team), 404
for a frame past the end of the video. The UI shows a sentence, never the raw answer, and a failed
request is shown as an error with "Спробувати ще", not as an empty screen.

Overlay response format (`?kp=true` adds keypoints as a 7th element: 34 ints `[x0, y0, …]`,
-1 = not visible): `{fps, frames: [[frame_idx, [[track_id, x1, y1, x2, y2, interpolated], …]], …]}`
(`interpolated` = 1 for boxes filled on read inside track gaps ≤ 1 s, drawn dashed) with
track metadata sent once per response: `tracks: {track_id: {label, identity, number, team_id}}`.
`/positions` returns the same `tracks` map keyed by its track ids (plus `track_no`).
Suggested players (§5.6d): `POST /videos/{id}/anchors/{frame}/suggestions` looks for them, `GET` returns
`{status: none|queued|running|ready|failed, progress, stage, error, players: [{x_px, y_px, side, number,
sure}], known_numbers: {team_id: [number]}}`.
Lineups: `GET/POST /videos/{id}/lineups` (POST saves + applies, returns `applied: {frame, slots,
missing_zones}`), `POST /lineups/{id}/apply`, `DELETE /lineups/{id}`.
Track edits also accept `assign_slot {identity, team_id, number, from_frame?}` and
`identity {track_no, identity}`.

Errors: RFC 7807-style `{type, title, detail}`; 404 also for objects of other owners.

## 7. Worker

- Separate process: `python -m volleytrack.worker`. Polls `jobs` every 1 s, takes the oldest `queued`
  job atomically (`UPDATE … WHERE status='queued' … RETURNING`), runs it via `Processor`.
  Order: `proxy`, then `starters`, then `postprocess`/`stats` that are ready (a correction must not
  wait behind the other videos of a match), then the rest by age.
- `Processor` protocol with `LocalGPUProcessor`; the worker runs `ModalProcessor`, which is the
  local processor plus cloud detection for the `cloud` preset (D39, moved from v2).
- Cancellation: worker checks a cancel flag between batches; cleans partial files except completed
  Parquet parts.
- On worker start: jobs stuck in `running` → `queued` (resume from checkpoint).
- Progress updates at most every 1 s; API pushes them over `/ws/jobs`.

## 8. Settings (per owner)

`default_preset`, `theme` (`dark`|`light`|`system`), `language` (`uk`), `include_unreliable`,
advanced: rally thresholds, sprint threshold, speed cap. Defaults from §5.

## 9. Screens (UI language: Ukrainian)

Navigation (sidebar on desktop, bottom bar on mobile): **Події**, **Команди**, **Порівняння**,
**Обробка**, **Налаштування**. While a job runs, its progress stands beside "Обробка" on every page and in the
title of the tab; a message says when a video can be marked up, is processed or has stopped. Responsive from day one (DESIGN.md §6).

### 9.1 Події (list)
Cards/rows: date, title, kind badge (Матч/Тренування), teams with colour dots, number of videos,
processing status, button **Статистика** (opens "Огляд") once a video is processed. Filters: kind, team, date range, search. Button **Нова подія** → dialog (kind, title,
date, location, team A/B from team list or "створити нову"). The date starts at today, an empty title
becomes "Матч 24.12.2026". Without any event the page explains the program in three steps.

### 9.2 Подія (detail)
Header: title, date, teams, menu **Завантажити звіт** (PDF, Excel; after the first processing), menu with edit and
delete. Until everything is done, "Відео" begins with the **next step**: what to do, why, and one button.
Tabs:
- **Відео** — ordered list of videos (drag to reorder) with status and actions (Розмітити поле, Обробити
  [preset], Виправити гравців, Звільнити місце на диску). Upload zone (drag & drop, multiple files, progress).
  Below: **player view** for the selected video: video with canvas overlay (boxes, ID/number labels,
  toggles), synced minimap with a **scoreboard** above it (teams, sets, points, serving team, server
  number; during a rally the score before it, after it the score after it; one click on a team sets the
  rally's point winner; serving team and set boundary can be overridden), timeline with rallies (drag
  boundaries, add/delete; a stripe in the point winner's colour) and camera-motion segments
  highlighted, playback speed 0.5/1/2×, frame step. **Лише розіграші** skips the pauses (from 1 s before
  a rally to 2 s after it) and stops after the last one. What is drawn over the video is chosen in the menu **Що
  показувати**. **Дії гравців** (folded until opened or a key is pressed): keys 1–9 or buttons tag an
  action; the player is clicked before or after, meanwhile the video waits. Actions found by the program
  are listed as "авто" ("не певно" below 0.6) with a tick to confirm and a cross to remove. **Нотатки**: key N stops the
  video and opens a text field for this moment. Under the timeline: **Зберегти відео (MP4)** button (dialog
  with the §5.12 options, custom range starts at the playhead) and the video's exports with progress,
  cancel, download and delete.
- **Огляд** — the event or one set at a glance: score; best players (points, attacks, distance, top
  speed) of "Моя команда", or of both teams without one, players mostly guessed left out of the last two;
  both teams side by side (rallies won, won on own serve and on reception, aces, attack and block points,
  errors, distance, top speed); per set the lead after every rally, a click plays the rally; the longest runs of points (§5.9e). Says how many
  rallies have no winner yet.
- **Гравці** — players grouped by team, own team first; every column sorts (best first, reversed, by
  number). A player opens a card with movement, tagged actions, zone grid and heatmap: beside the table
  from 1024 px, under the row below that. Best jump (cm) and fastest serve (km/h) are columns when there is
  any; the card shows the best of each with its error, always marked "оцінка", and a click on one of the best three plays
  the moment.
  **Плюс-мінус** (second view, §5.9i): players with and without them on the court, below it the best combinations
  of two, three or six, for the event or a set. A row opens its rallies with the lineup of each; a click plays it.
- **Дії** — the same table with the tagged actions per player (§5.9a); a player opens their card. Two more
  views (§5.9d): **Карта атак і подач**, lines on the court by team, player and result with the share per
  zone, and **Якість прийому**, where the ball got to, with a table per player. **Ефективність атаки** and
  **Пас і атака** are tables (§5.9e); a pair opens its attacks. **Дірки в захисті** (§5.9j): map of the own
  half with the balls that fell, by team, player and serve or play; choosing one shows where the team stood, a
  second button plays it; below, a table per player. A button leads to the opponent (§9.5a). A line or a row in the list
  beside the map plays the moment. Dashed = found by the program and unsure.
- Set buttons above "Огляд", "Гравці", "Дії" and "Розіграші" keep their choice between the tabs; "Гравці"
  and "Дії" can also show one rally.
- **Розстановка** — court with serve-formation points per player; filter by serving team and rotation
  key; per-rally scrubber.
- **Розіграші** — list of all the event's rallies in video order, under a heading per set (no., start, duration, serving team,
  score, point winner buttons) with the set score above; click → mini-court replay. **Перевірити** shows the
  doubtful rallies only (§5.9g), one after the other: the rally plays, stops at its end, and one click on a
  team (keys Q, W) saves the point and starts the next. "Усе правильно" (Enter) also confirms the actions
  listed below, which can be corrected first as under the video. Also: nobody's point, not a rally, skip
  (S), replay (R), take back the last answer. **Звірити рахунок** takes the real score of the sets, shows the difference
  and plays the places where a point may be lost (§5.8d): add the missed rally there or correct its winner.
- **Нарізка** — "Найкращі розіграші" (opens first), "Дії гравця" or "Вибрати самому" (rallies and notes):
  a list with checkboxes, look of the video, "Зібрати відео", finished videos to download (§5.12a, 5.12b).
  The player's card in "Гравці" leads to the clips of that player.

### 9.3 Розмітка поля (calibration)
Left: video frame (choose the moment via slider), zoom/pan. The page names one point after the other, circled in the
diagram; a click on the frame places it and the next one is asked for, "Її не видно, далі" skips it. A point can also
be picked by its name, to move or remove it. After saving, buttons lead back to the match or on to the players. Right: court diagram
showing placed points, expected error in cm and the deviation of each point, "Показати лінії" overlay toggle, near-side team selector,
"Скопіювати з попереднього відео", **Зберегти**. Requires ≥ 4 points, asks for 6.
A video without calibration is searched for its court by itself (§5.2a). The proposal is drawn on the frame with the
question whether it is right: "Так, зберегти", "Ні, поставлю точки самостійно", or single points are corrected. When
nothing sure was found, the page asks for the two near corners and offers to find the rest. Points can be placed while
the search runs; a late answer is then dropped.

### 9.4 Виправити гравців (track editor)
List of tracks (thumbnail, duration, team guess + confidence, assigned number, hidden flag).
Actions: assign team + number (keyboard friendly), merge selected (must not overlap in time),
split at a chosen moment (player before/after shown), delete/restore, undo last action. A mini player shows the selected track
highlighted. Unassigned tracks are sorted first. Stats recompute after edits (§5.15).

### 9.5 Команди
List of teams; edit name, colours (colour picker + "взяти колір з кадру" eyedropper on a frame),
`моя команда` toggle, jersey numbers list.

A click on a number opens the **player profile** (§5.10a), also reachable from "Гравці" of an event:
season and match/training filter, key numbers, charts from event to event, table with links.

### 9.5a Розбір гри (`/teams/:id/scout`)
How one team plays (§5.9h), from its card in "Команди" or from "Дії" of a match. Matches to count as buttons,
all by default. Then: main findings, a table per player (attacks, efficiency, where to, serves, reception), the
map of §5.9d, reception per zone, attacks by situation, pairs. A moment opens in its match.

### 9.6 Порівняння
Pick my team's players and events. Charts: distance/min per event (line), max speed (bar), sprints
per rally (bar), zone distribution (stacked bar per event). Empty state if < 2 processed events.

### 9.7 Обробка (queue)
Jobs list: video, kind, preset, status, progress bar with stage text and ETA, cancel/retry.

### 9.8 Налаштування
Theme, text size (three steps, scales the whole page), default preset with a line on what it is good for, include unreliable segments, advanced thresholds (collapsed), storage usage per
event with "Звільнити місце на диску" shortcuts, data folder path (read-only), app version.
"Вхід за паролем" (§5.16): switch on, change, switch off.
"Резервні копії" (§5.13): make, restore, download, add from file, delete.

### 9.8a Вхід
Instead of every page while the app is locked: password, "Запам'ятати на цьому комп'ютері", "Увійти", and how to
remove a forgotten password. Afterwards the same page opens again. "Заблокувати" stands at the foot of the
sidebar and in the phone header while a password is set.

### 9.9 Довідка (`/help`)
- The guide: first match step by step, how to film, what there is after processing, how exact the numbers
  are, what to do when something is wrong, what the words mean, where the data is, keys. Text in `uk.json` under `help`.
- Linked at the foot of the sidebar and in the phone header. Opens the demo event, like the empty "Події".

## 10. Non-functional

- Laptop: RTX 4050 6 GB, WSL2. `balanced` preset target: ≥ 1× real time on 1080p input (measure
  and report; if lower, document).
- A 2-hour video must process without running out of RAM (stream frames, chunked Parquet).
- UI stays responsive during processing (worker is a separate process).
- Overlay playback smooth at 1× on a 2-hour video (windowed fetch + prefetch).
- All destructive actions confirm in a dialog.

## 11. Multi-user readiness (built in v1, used in v2)

owner_id everywhere, `get_current_user`, ownership-checked media endpoints, `Storage` abstraction,
`Processor` abstraction, settings per owner, UUIDs, `MODE=local|server` in config.
v2 adds: login, sessions, user admin, network exposure. See ROADMAP v2.
