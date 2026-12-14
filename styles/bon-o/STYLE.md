# Style "4 ô hành trình" — REJECTED by the user (2026-12-12): 4 panels too busy. Kept for the print ending only.

Source: EditAtlas template `four-panel-journey` v1.0.0, plus the user's standing rule that
every scene change carries a cutout move.

## Structure (128 BPM track, start on a section start, drop at b16)
1. **Grid b0–b16**: 2x2 panels, 10 px dark gutters (#141312), each shot pushes in 1.00→1.07.
   - Frame 0 already shows all four panels moving.
   - One panel swaps per beat, rotating TL > BR > TR > BL; never two on the same beat.
   - Swap = 0.3 s diagonal wipe with a thin warm edge. At the same moment the new shot's
     subject breaks out of its panel as a white-outlined sticker (spring 3 Hz/0.55,
     scale 0.85→1.12, hold 0.55 s; the panel freezes under it).
   - Pause bar (last 4 beats before the drop): after a selfie/camera-lift shot, 4 "photos"
     (wide views). Each is a hard cut, a 75% shutter flash decaying over 0.07 s, a click,
     and the frame pops up as a white-bordered print.
   - Optional title, only words the user gave.
2. **Drop**: grid closes into one frame. The gutters shrink to 0 over 0.45 s, 25% flash,
   zoom settle 1.06→1.0, boom + whoosh, and a sticker on the big gesture.
3. **Full frame**: 1–2 beats per shot, every change a cutout (pop / subject / subject_out).
4. **Last print** (10 beats):
   - Shot plays 2 beats, then freezes with an 80% flash and a shutter.
   - Over 0.65 s it shrinks to a half-width print (3.5% border, 11% bottom), tilted −2.5°.
   - The background blurs and darkens; 4 earlier photos fade in at ±6–9°, 0.06 s apart.
   - Fade to black over the last 0.5 s.

## Cutout lessons
- Backlit or dawn shots give black silhouettes: no cutouts on them.
- subject_out cuts the outgoing shot's *last* frame. Check where the person is by then,
  or use pop instead.

Scene types: `grid`, `print` (tedit/grid.py); transition `gutters` (tedit/scenes.py).
