#!/usr/bin/env python3
"""Render single frames of an edit at given beat offsets (relative to start_beat).
usage: peek.py <edit.yaml> <out.jpg> b1 b2 ..."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2, numpy as np, yaml
from tedit.audio import analyze
from tedit.media import Library
from tedit.scenes import Ctx
from tedit.render import Timeline, grade, finish, make_ctx
edit = Path(sys.argv[1]).resolve(); spec = yaml.safe_load(open(edit)); proj = edit.parent
W, H = map(int, spec["format"].split("x"))
ctx, _, _ = make_ctx(spec, proj, W, H, 60, 60); g = ctx.grid
tl = Timeline(spec, ctx); sb = float(spec.get("start_beat", 0))
tiles = []
for b in map(float, sys.argv[3:]):
    f = finish(tl.frame(g.at(sb + b)), spec, g.at(sb + b))
    t = cv2.resize((np.clip(f, 0, 1) * 255).astype(np.uint8), (640, 360))
    cv2.putText(t, f"b{b}", (6, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2); tiles.append(t)
while len(tiles) % 3: tiles.append(np.zeros_like(tiles[0]))
cv2.imwrite(sys.argv[2], np.vstack([np.hstack(tiles[i:i+3]) for i in range(0, len(tiles), 3)]))
