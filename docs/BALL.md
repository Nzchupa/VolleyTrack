# Ball detection — how to check it and how to make it better

VolleyTrack finds the ball in a separate stage (`ball`, after player detection). See SPEC §5.4b and
§5.8 for the exact rules, DECISIONS D34 and D53 for why it works this way.

## 1. How it works

A small network looks at nine frames in a row and says where the ball is in each of them. In a
single picture a flying ball is a grey smear that looks like a head, a shoe or a lamp; over nine
frames only the ball moves like a ball. The network is bundled (2 MB), nothing to download.

It started as the published VballNetGridV3 (MIT, `backend/src/volleytrack/assets/ball/NOTICE.md`)
and was then trained further on minutes from a corner camera in the owner's hall and on a league
match filmed from behind the end line.

Measured on 189 frames from 8 cuts of about 6 s that were not used for training (every fifth frame
where the ball is visible), ball found in the right place / somewhere else, confidence ≥ 0.2:

| | Owner's hall, corner camera (108) | League match, end line (81) | All (189) |
|---|---|---|---|
| Before: `yolo11m`, 1920 px | 17 / 53 | 25 / 1 | 42 / 54 |
| Published nine-frame network | 93 / 6 | 68 / 6 | 161 / 12 |
| Trained further (bundled) | 98 / 8 | 69 / 5 | 167 / 13 |

The finished trajectory is right in 170 frames and wrong in 9 (160 and 15 before training further).

Read these numbers with care: the frames were labelled by eye from the places the nine-frame networks
proposed, so a ball that none of them saw is missing from the count, which flatters them. The cuts come
from the same two matches as the training clips, so another hall can be worse. Speed on the laptop GPU
is not measured yet; on a CPU one frame takes about 15 ms instead of about 2 s.

Other halls, checked afterwards (same thresholds, trajectory right / wrong):

- A 33 s demo clip of the network's author, a third hall: 50 of 50, the ball itself found in 47 (published
  network 49, YOLO 13). The author may have trained on this hall.
- Trained on one of our two halls only and tested on the other: owner's hall 92 / 7 → 94 / 11 of 108, league
  match 68 / 8 → 73 / 3 of 81. Training on one hall hardly changes another, for better or worse; footage
  of more halls is needed to say more.

## 2. Check it on your own video

Press **Знайти м'яч** on an already processed video. The queue then shows something like
`ball in 1450/1800 frames (81%) @ … fps`. Breaks between rallies lower the share.

- Keep **М'яч** ticked in the player: a yellow dot with a short trail should follow the ball. A
  hollow circle means the position is interpolated between detections.
- In **Розіграші** the **Очко (підказка)** column shows who probably won the point. "?" means no floor
  bounce was seen.

CLI on a proxy file (from `backend/`):

```
uv run vt ball data/users/<user>/events/<event>/videos/<video>/proxy.mp4 /tmp/ball
```

## 3. Train it on another hall

Needed only when the ball gets lost a lot in a hall that looks very different. No labelling by hand:
four published networks look at your clips, and where they agree on a flying ball the frame becomes a
training example.

```
git clone --depth 1 https://github.com/asigatchov/fast-volleyball-tracking-inference ~/ball-teachers
cd backend
uv run --extra gpu --with onnxruntime python ../scripts/train-ball.py \
    ~/ball-teachers/models ~/ball-work clip1.mp4 clip2.mp4 …
```

Take 5–10 clips of about a minute with rallies and keep one more clip out for comparing. The result is
`~/ball-work/ball.npz`; put it into `.env`:

```
BALL_MODEL=/home/<you>/ball-work/ball.npz
```

Restart the worker, press **Знайти м'яч** on the clip you kept out and compare. Remove the line to go
back to the bundled weights.

A YOLO model still works: `BALL_MODEL=….pt` with `BALL_CLASS_ID` (the old behaviour is
`BALL_MODEL=yolo11m.pt`, `BALL_CLASS_ID=32`, `BALL_IMGSZ=1920`).

## 4. Known limits

- Metres in the air come from the fitted flight (SPEC §5.8b). Along the court they are rough, above all
  for short flights and a low camera: about half a metre at best at the landing. A ball close to a line needs
  the owner's eye.
- A ball fully hidden behind a player is not seen; gaps in one flight up to 1 s are filled along its
  parabola and marked as estimated.
- Actions break off when the ball is out of sight for more than about 1.5 s, or in long rallies with many
  people around the ball. Which of two blockers touched the ball is a guess.
- Not recognised: net faults, foot faults, four touches, double contact. Such rallies get their winner
  only from the next serve.
- A ball held still for more than about 4 s (before a serve, on the floor during a timeout) is
  treated as a static object and dropped.
