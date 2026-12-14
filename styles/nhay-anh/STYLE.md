# Phong cách nhảy ảnh

Beat-synced travel recap: dense jump cuts, and a background-removed cutout move at every
scene change. Approved by the user on 2026-12-12 (Vlog Khe Sanh v3:
`~/ANDY/CLAUDE/EDIT/edit/out/vlog-khe-sanh-v3.mp4`, edit `example-khe-sanh.yaml`).

## Rules
- **Ask the user for every word of on-screen text before rendering.** Never invent titles.
- Orientation follows the footage (`format: auto`), 60 fps, motion blur 4 sub-frames.
- Length 20–30 s. Music: upbeat, clear pulse, ~120–130 BPM. Start on the build so the drop
  lands at ~6–8 s; the pause bar before the drop holds a freeze-frame sticker.
- Pace "dồn vừa": ~25 scenes per 27 s, mostly 1–2 beat shots.

## Structure (beats on the music grid)
| Part | Beats | Content |
|---|---|---|
| Build | 12 | 1-beat jump cuts of arrival/early shots |
| Pause bar | 4 | best hero moment frozen as a white-outline sticker |
| Drop | 10 | crash zoom on the drop, 1-beat cuts of the most energetic shots |
| Camera montage | 8 | compact camera swings, screen flips every ½ beat, zooms into its screen |
| Middle | 6 | 1–2 beat shots, cutout transitions |
| Collage | 6 | 5 cutouts with white outline pop in on a clean landscape |
| Ending | 12 | dawn/scenery → group shot → title (user's text) |

## Every scene change carries a cutout — rotate
- `pop` — hard cut on the beat, new subject stickers in (white outline, 0.5 beat freeze)
- `subject` — next subject pops over the current shot ½–1 beat early, then strips reveal its shot
- `subject_out` — old subject stays, new shot slashes in under it, subject flies off
- `sticker` on a clip, `zoom`/`flash` + sticker on big moments
- Plain wipes only as an exception.

## Cutouts
BiRefNet (rembg, CPU). Give a `box` only to pick one subject; never let a box cut through a
body (it draws a straight white edge). Check with `tools/peek.py` before the final render.

## Sound (`sfx-kit.json`, EditAtlas)
Photo Tick (pops), Aperture Snap ×2 (camera flips), Light Glide (slashes), Rush 02 /
Whoosh Pass 24 / Air Wosh (moves), Fast Lift (riser), Pure Sub Fall 01/02 (drop & title).
No cartoon pops, no sparkles/dings — the user called those "phèn". Mix −14 LUFS.

## Look
grade: saturation 1.1, contrast 1.06, vignette 0.2. Title: Brush Script, yellow→orange line 1,
cream line 2, dark outline, spring pop; no background blur on the final group shot.
