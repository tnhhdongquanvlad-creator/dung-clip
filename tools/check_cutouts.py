#!/usr/bin/env python3
"""Segment every cutout the edit uses (stickers, subject transitions, collage pieces) at final
resolution, fill the matte cache, and save a review sheet on a checkerboard.
usage: check_cutouts.py <edit.yaml> <out.jpg> [only_src ...]"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2, numpy as np, yaml
from tedit.media import Library
from tedit.cutout import segment
edit = Path(sys.argv[1]).resolve(); spec = yaml.safe_load(open(edit))
W, H = map(int, spec.get("format", "1920x1080").split("x"))
lib = Library(edit.parent / spec.get("footage", "footage"), edit.parent / "work", W, H, 60 if spec.get("fps", 60) >= 50 else 30)
only = set(sys.argv[3:])
jobs = []
for s in spec["scenes"]:
    if s.get("sticker"):
        # approximate: sticker frame time = in + beat offset at 128 BPM-ish; exact time is set at render
        jobs.append(("sticker", s["src"], s["in"] + s["sticker"].get("beat", 0.5) * 60 / 128, s["sticker"].get("box")))
    tr = s.get("tr") or {}
    if tr.get("type") == "subject":
        jobs.append(("subject", s["src"], s["in"], tr.get("box")))
    for p in s.get("pieces", []):
        jobs.append(("piece", p["src"], p.get("in", 0), p.get("box")))
tiles = []
for kind, src, t, box in jobs:
    if only and src not in only: continue
    f = lib.frame(src, t)
    c = segment(f, box=box, cache_dir=edit.parent / "work" / "mattes")
    L = c.layer
    h, w = L.shape[:2]; s = 360 / max(h, w)
    L = cv2.resize(L, (max(1, int(w * s)), max(1, int(h * s))))
    board = np.indices((380, 380)).sum(0) // 20 % 2 * 0.25 + 0.5
    tile = np.dstack([board] * 3).astype(np.float32)
    y0, x0 = (380 - L.shape[0]) // 2, (380 - L.shape[1]) // 2
    a = L[..., 3:4]
    tile[y0:y0+L.shape[0], x0:x0+L.shape[1]] = L[..., :3] * a + tile[y0:y0+L.shape[0], x0:x0+L.shape[1]] * (1 - a)
    tile = (tile * 255).astype(np.uint8)
    cv2.putText(tile, f"{kind} {src}@{t:.2f}", (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 2)
    tiles.append(tile); print("ok", kind, src, t, flush=True)
while len(tiles) % 4: tiles.append(np.zeros_like(tiles[0]))
cv2.imwrite(sys.argv[2], np.vstack([np.hstack(tiles[i:i+4]) for i in range(0, len(tiles), 4)]))
