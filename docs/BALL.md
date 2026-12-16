# Ball detection — how to check it and how to make it better

VolleyTrack finds the ball in a separate stage (`ball`, after player detection). See SPEC §5.4b and
§5.8 for the exact rules, DECISIONS D34 for why it works this way.

## 1. Check the stock model on your own video

Out of the box the stage uses the normal YOLO weights and their COCO class "sports ball". Nothing
to download or train. Process a video as usual (or press **Знайти м'яч** on an already processed
video). The queue then shows something like:

```
ball in 21450/54000 frames (40%) @ 55.3 fps
```

- **Share of frames**: during rallies the ball should be visible most of the time. Breaks between
  rallies lower the number, so 40–60 % on a whole match can already be fine.
- Open the video in the player and keep **М'яч** ticked: a yellow dot with a short trail should
  follow the ball. A hollow circle means the position is interpolated between detections.
- In **Розіграші** the **Очко (підказка)** column shows who probably won the point. "?" means no floor
  bounce was seen.

CLI on a proxy file (from `backend/`):

```
uv run vt ball data/users/<user>/events/<event>/videos/<video>/proxy.mp4 /tmp/ball --preset balanced
```

## 2. If the stock model misses too much: fine-tune

1. Get a YOLO-format dataset with one class (the ball). Options:
   - Public volleyball datasets on Roboflow Universe (search "volleyball ball"), exported as
     "YOLOv11". **Check the licence**: CC BY 4.0 / MIT / public domain are fine; anything with
     NC or ND is not usable with this AGPL project.
   - Better for your hall: 300–1000 frames from your own GoPro videos, labelled in Roboflow or
     CVAT (one tight box per visible ball, also blurred ones). Mix with a public set.
     `scripts/ball-frames.py` exports frames of a processed video as a YOLO dataset, with the
     balls the stock model already found as pre-labels, so you mostly fix and add boxes:

     ```
     cd backend
     uv run python ../scripts/ball-frames.py data/users/<user>/events/<event>/videos/<video> \
         ~/ball-dataset --count 400 --prefix gx011869-
     ```

     Run it for 2–3 videos into the same folder (different `--prefix`). The frames stay on your
     computer unless you upload them (Roboflow is a web service; CVAT can also run locally).
2. Train on the laptop (RTX 4050, 6 GB; roughly 1–3 h for a few thousand images):

   ```
   cd backend
   uv run python ../scripts/train-ball.py /path/to/data.yaml --model yolo11s.pt --epochs 80
   ```

3. Copy `runs/ball/ball/weights/best.pt` to `data/models/ball.pt` and add to `.env`:

   ```
   BALL_MODEL=data/models/ball.pt
   BALL_CLASS_ID=0
   ```

4. Restart the worker and press **Знайти м'яч** again. Compare the share of frames with step 1.

## 3. Known limits

- The ball is tracked in image pixels only. Court metres are computed only at the landing point,
  where the ball touches the floor.
- A dig looks like a floor bounce in the image. The bounce closest to the rally end is used, so a
  dig in the last 1.5 s can be mistaken for the landing.
- Block touches are not detected, so an "out" can name the wrong team.
- A ball held still for more than about 4 s (before a serve, on the floor during a timeout) is
  treated as a static object and dropped.
