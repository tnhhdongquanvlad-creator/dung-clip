# Intro phim cũ (user-approved 2026-12-13: "Được đấy")

Retro-film travel-recap intro, inspired by a Canva "beat sync travel recap" intro the user
liked. Rebuilt from our own code, no Canva assets. **One full frame at a time** (the user
rejected split screens).
Example: `example-khe-sanh.yaml` → ~/ANDY/CLAUDE/EDIT/edit/out/vlog-khe-sanh-phim-cu.mp4.
Code: `tedit/film.py` (bigtitle, filmroll, film_look); ending uses `print` from `tedit/grid.py`.

## Structure (fit to the music: title = build, film break = pause/fill before the drop)
1. **bigtitle**, about 12 beats:
   - Small line + big line in DIN Condensed Bold yellow (#FFE04D), big line about 80% of the
     width, y 0.54.
   - Letters rise in 0.045 s apart and are already moving on frame 0.
   - Behind the title, one frozen photo per beat, pushing in 3.5%, dimmed 22%, with a 25%
     exposure kick on each cut.
   - **Each photo's subject is cut out and stands IN FRONT of the title**, with a small spring
     pop. This is the cutout on every change.
   - The title scales up and fades out over the last 0.22 s.
   - SFX: swoosh on the title, then pop and shutter2 alternating at −5 dB on each cut.
2. **filmroll**, 4 beats, ideally the music's pause bar before the drop:
   - 0–22%: projector break (dark flicker of a photo, tear lines, scratch).
   - 22–68%: a film strip with sprocket holes and frames of the trip whips past and slows.
   - Last part: double exposure (screen blend) of two shots, brightening into the drop.
   - SFX: soft boom, whoosh, swoosh, riser.
3. **Drop**: flash cut into the big-gesture shot + sticker. Then "nhảy ảnh" cutout cuts
   (pop / subject / subject_out), 1–2 beats each.
4. **Ending**: last frame becomes a print on a stack of photos already seen; fade to black.
5. **Film finish on everything** (`film:` key):
   - grain 0.032, dust ≈1.2 specks/frame, scratch 12%
   - warm tint (B×0.93, R×1.05), black lift 0.035
   - rounded inset frame (14 px inset, 22 px radius)
   - grade: saturation 0.95, contrast 1.08, vignette 0.26

## Text — ALWAYS ask the user for the exact words
- Small line, big line, and optionally a subtitle and per-scene location names.
- The Khe Sanh test used "VLOG / KHE SANH", the user's own words.

## Picking shots
- Title photos need a clear person, mid-frame, so they overlap the title.
- No backlit or silhouette shots: their cutouts come out black.
- Re-check cutout boxes with `tools/peek.py`.
