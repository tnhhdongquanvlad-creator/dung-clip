# travel-edit

Beat-synced travel recap engine modelled on a Ninh Bình travel reel:
fast cuts on the beat, sticker cutouts, a compact camera that flips through shots and zooms
into its own screen, a cutout collage, and a lifted brush-script title. Techniques, timing
numbers and sound effects come from EditAtlas (https://edit.trysometh.ing, MCP endpoint
`/mcp`, queried with `tools/atlas.py`).

## Cài trên máy Mac khác (app "Dựng Clip")

```bash
git clone <link repo> ~/travel-edit
cd ~/travel-edit && ./install.sh
```

`install.sh` sets up everything: Homebrew check, ffmpeg + Python 3.12, `.venv`, the BiRefNet
model (~900 MB, first time only), then builds `Dựng Clip.app` into /Applications. The app runs the
code in this folder, so keep it in place. Update: `git pull && ./install.sh`.
Projects live in `~/Movies/Dựng Clip/` on each Mac and are not in the repo.

## Layout

| Path | What |
|---|---|
| `tedit/fx.py` | easing (spring, cubic-bezier), compositing, outlines, shadows, wipe masks |
| `tedit/media.py` | probe, SDR proxies (HDR tone-mapped with macOS `avconvert`), frame readers |
| `tedit/cutout.py` | BiRefNet segmentation (rembg, CPU), edge feathering, cache |
| `tedit/props.py` | drawn camera body, brush-script titles (SignPainter, Vietnamese OK) |
| `tedit/scenes.py` | scene types `clip`, `camera`, `collage`, `title` + transitions |
| `tedit/audio.py` | beat grid (kick-phase aware), SFX placement, mix |
| `tedit/render.py` | timeline on the beat grid, motion blur, ffmpeg encode, -14 LUFS |
| `assets/sfx/` | EditAtlas sound kit (`kit.json` holds ids, levels) |
| `tools/atlas.py` | EditAtlas MCP client: `atlas.py search_sfx '{"query":"pop"}'` |
| `tools/inspect_footage.py` | probe + contact sheets for a footage folder |

## Project folder

```
myproject/
  footage/      user clips (never modified)
  music/        background track
  edit.yaml     the edit
  work/         proxies, mattes, beats, mix (generated)
  out/          draft.mp4 / final.mp4
```

Render: `.venv/bin/python -m tedit.render myproject/edit.yaml --draft` (half size, 30 fps),
then without `--draft` for 60 fps with motion blur.

## edit.yaml

```yaml
format: auto            # auto = 9:16 if most footage is portrait, else 16:9; or 1080x1920
fps: 60
music: {file: music/track.mp3, start: 12.0, nudge: -0.02}   # start = the drop
grade: {saturation: 1.08, contrast: 1.05, vignette: 0.22}
scenes:                 # beats = length on the music grid; tr = incoming transition
  - {src: IMG_0001, in: 2.0, beats: 1}
  - {src: IMG_0002, in: 0.5, beats: 2, tr: {type: slash},
     sticker: {beat: 0.5, hold: 1, box: [0.3, 0.2, 0.7, 0.9]}}
  - {src: IMG_0003, in: 1.0, beats: 2, tr: {type: subject, beats_before: 1, box: [...]}}
  - type: camera        # screen flips every half beat, then zooms into its screen
    beats: 8
    every: 0.5
    zoom_beats: 1.5
    tr: {type: strips}
    shots: [{src: IMG_0004, in: 0}, {src: IMG_0005, in: 1.2}]
  - type: collage
    beats: 6
    bg: {src: IMG_0009, in: 0}
    pieces:
      - {src: IMG_0010, in: 1.0, box: [0.2, 0.1, 0.5, 0.6], beat: 0.5, from: bottom}
      - {src: IMG_0011, in: 0.3, beat: 1.5, from: pop, pos: [0.7, 0.6], scale: 0.8}
  - {type: title, src: IMG_0012, in: 0, beats: 4, beat: 0.5,
     mode: text, text: ["Ninh Bình", "Xin Chào!"], behind_subject: false}
  # or mode: popout with box: [...] to lift a real sign out of the shot
```

Transitions: `cut`, `slash`, `strips`, `whip` (`dir: left|right`), `zoom`, `flash`, `fade`,
`subject`. Boxes are normalized `[x0, y0, x1, y1]` on the output frame.
Every transition, sticker, camera flip, collage piece and title places its own sound.
