# Ball detection — how to check it and how to make it better

VolleyTrack finds the ball in a separate stage (`ball`, after player detection). See SPEC §5.4b and
§5.8 for the exact rules, DECISIONS D34 and D53 for why it works this way.

## 1. How it works

A small network looks at nine frames in a row and says where the ball is in each of them. In a
single picture a flying ball is a grey smear that looks like a head, a shoe or a lamp; over nine
frames only the ball moves like a ball. The network is bundled (2 MB), nothing to download.

It started as the published VballNetGridV3 (MIT, `backend/src/volleytrack/assets/ball/NOTICE.md`)
and was then trained further, first on two matches (the owner's hall and a league match), then on
five: three more halls, and also the breaks between rallies, where it used to see balls in heads,
shoes and lamps (D53, D59).

Two matches from two other halls were never used for training, only for checking. Finished
trajectory, right place / somewhere else:

| | Frames with a known ball | First version | Now |
|---|---|---|---|
| Two halls kept for checking, 16 cuts with rallies and breaks | 108 | 105 / 100 | 101 / 17 |
| Three new halls, rallies only (one of them trained on) | 92 | 83 / 5 | 84 / 2 |
| Owner's hall, corner camera | 108 | 98 / 5 | 95 / 5 |
| League match, end line | 81 | 72 / 4 | 68 / 2 |

So the ball is seen in breaks and in wrong places far less often, and the price is a few real balls:
3 of 108 in the owner's hall, 4 of 108 in the halls kept for checking. On the 92 frames
`yolo11m` found the ball in 28.

In the first row "somewhere else" also counts frames where no ball is in play, which is where most
of the mistakes were. Part of the gain comes from a rule and not from training: a flight whose three surest
sightings average below 0.6 is dropped. The rule alone turns the first version's 105 / 100 into 105 / 44.

Read these numbers with care: the frames were labelled by eye (by Claude) from the places the
networks proposed, so a ball that none of them saw is missing, which flatters them. The limit of 0.6
was picked on the same 16 cuts it is measured on. Speed on the laptop GPU and a whole match are not
measured; on a CPU one frame takes about 15 ms instead of about 2 s.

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

Take 5–10 clips of about a minute and keep one more clip out for comparing. Include breaks: places
where only the current network sees a ball, and none of the four, teach it what is not a ball. The result is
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
