# Chữ lồng cảnh (added 2026-12-14, from a reel the user shared on Threads)

Reference: a cinematic 22 s vertical Ngũ Hành Sơn travel reel the user shared. We studied it
frame by frame and rebuilt the moves from our own code; no assets or words of the reference.
Works in 9:16 and 16:9: the app's "Tự động theo footage" picks the format, and every layout
(title lines, camera, cards, caption) is computed from the canvas.
Code: `tedit/longcanh.py`; planner: `planner._plan_long_canh`; look preset `dien-anh`.

## Structure
1. **masktitle**, 6 beats:
   - The user's big words (DIN Condensed Bold, or the font the user picks) are windows onto a
     wide view. The world outside the letters is that view, blurred and at 20% brightness.
   - Portrait: one word per line. Landscape: one line, or two if that is much bigger.
   - Letters light up one by one: white-hot first, then the footage shows through.
   - A small letter-spaced line (Avenir Next Medium) fades in under the words.
   - Last beat: the camera flies THROUGH a letter. Scaling is about a point deep inside a
     stroke near the centre, and the shot inside the letters becomes the full frame.
   - SFX: soft swoosh, riser into the fly-through, whoosh, sub tick.
2. **Cuts, 1–2 beats each**. Every change lifts something, in rotation:
   - `echo`: the person slides in with 4 ghost copies trailing behind them. Thin white line.
   - `carry`: the next shot's person or object drops in over the current shot, then the world
     behind it cuts. Views use the salient object (pagoda, lamp post…). A matte under 0.4% or
     over 50% of the frame falls back to a zoom.
   - `pop`: thin outline sticker.
   - `subject`: pop, then a 3-band reveal.
   - `subject_out`: only after a person shot.
   - Outlines are 4 px at 1080, not the fat sticker ring.
3. **Drop**: a person with `echo`, push 1.08→1.0.
4. **camera**, 8 beats, about a third into the body:
   - A compact camera (0.5 W) is held up over a LIVE background shot (`bg:`, not blurred).
   - Its screen flips every half beat, then zooms into the screen.
5. **cards**, 6 beats, about two-thirds in:
   - Arch "doorway" cards with a thin white border and a shadow slide up one per beat and
     stack over a playing background.
   - A person on a card steps out of the arch (cutout + thin outline).
6. **endcard**, 8 beats:
   - The last wide view, slow push 1.0→1.06.
   - A small letter-spaced caption at y 0.86 from beat 1.5.
   - Fade to black.
7. **Look `dien-anh`**: deep greens, teal shadows, warm highlights, contrast 1.14,
   saturation 0.88, vignette 0.3, light grain.

## Text: ALWAYS the user's exact words
- `big`: the masked title.
- `sub`: the small line under it.
- `end`: the ending caption.
- Leave any of them empty to skip it. With no big words, the title shot rises out of the dark.

## Not copied on purpose
- The reference shows 3 different shots in horizontal bands for about 2 s. The user rejected
  split screens (rule 8), so `subject` uses 3 bands of the SAME next shot. Ask the user before
  adding true multi-shot bands.
