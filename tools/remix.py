#!/usr/bin/env python3
"""Re-mix music + SFX for an edit and mux onto an already rendered video (no frame render).
usage: remix.py <edit.yaml> <video_in.mp4> <video_out.mp4>"""
import json, subprocess, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yaml
from tedit.audio import analyze, mix
from tedit.media import Library
from tedit.scenes import Ctx
from tedit.render import Timeline, ROOT
edit = Path(sys.argv[1]).resolve(); spec = yaml.safe_load(open(edit)); proj = edit.parent
W, H = map(int, spec["format"].split("x")); m = spec["music"]
g = analyze(proj / m["file"], m.get("start", 0), 90, m.get("bpm"), cache=proj / "work" / "beats.json")
g.times = g.times + float(m.get("nudge", -0.02))
ctx = Ctx(W, H, 60, Library(proj / spec.get("footage", "footage"), proj / "work", W, H, 60), g, proj / "work" / "mattes")
tl = Timeline(spec, ctx); total = tl.t_end - tl.t_begin
ev = [(t - tl.t_begin, r, db) for t, r, db in tl.events()]
wav = proj / "work" / "mix.wav"
mix(proj / m["file"], m.get("start", 0) + tl.t_begin, total, ev, ROOT / "assets" / "sfx", wav, float(m.get("gain_db", 0)))
subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", sys.argv[2], "-i", str(wav), "-map", "0:v", "-map", "1:a",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                "-shortest", "-movflags", "+faststart", sys.argv[3]], check=True)
from collections import Counter
print(len(ev), "sfx:", dict(Counter(r for _, r, _ in ev)))
