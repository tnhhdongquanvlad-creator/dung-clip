"""Extras after a render: a no-music version and a CapCut pack.

CapCut pack (folder next to the video):
  video_khong_nhac.mp4   same picture, SFX only (add a trending sound in CapCut/TikTok)
  sticker_XX.png         every cutout used, white outline, transparent background
  chu_tieu_de.mov        title layer with alpha (ProRes 4444), when the edit has a big title
  beat.csv / sfx.csv     beat + drop markers and every sound effect with its time
  sfx/                   the sound files used
"""
import csv
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np

from . import fx
from .audio import decode, loudness, mix
from .render import ROOT, Timeline, make_ctx


def _ctx(spec, proj):
    W, H = map(int, spec["format"].split("x"))
    ctx, mfile, mstart = make_ctx(spec, Path(proj), W, H, 60, 60)
    return ctx, mfile, mstart, Timeline(spec, ctx)


def no_music(spec, proj, video, out):
    proj = Path(proj)
    ctx, mfile, mstart, tl = _ctx(spec, proj)
    total = tl.t_end - tl.t_begin
    ev = [(t - tl.t_begin, r, db) for t, r, db in tl.events()]
    work = proj / "work"
    full = work / "mix_full.wav"
    only = work / "mix_sfx.wav"
    gain_db = float((spec.get("music") or {}).get("gain_db", 0))
    mix(mfile, mstart + tl.t_begin, total, ev, ROOT / "assets" / "sfx", full, gain_db)
    mix(mfile, mstart + tl.t_begin, total, ev, ROOT / "assets" / "sfx", only, gain_db, sfx_only=True)
    # same level the SFX have in the -14 LUFS full mix
    g = -14.0 - loudness(decode(full))
    import soundfile as sf
    x, sr = sf.read(str(only), dtype="float32")
    x *= 10 ** (g / 20)
    pk = np.abs(x).max()
    if pk > 0.89:
        x *= 0.89 / pk
    sf.write(str(only), x, sr, subtype="PCM_24")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-i", str(only), "-map", "0:v",
                    "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest",
                    "-movflags", "+faststart", str(out)], check=True)
    return out


def capcut_pack(spec, proj, video, out_dir, progress=None):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ctx, mfile, mstart, tl = _ctx(spec, proj)
    step = lambda p, m: progress and progress(p, m)

    step(0.05, "Bản không nhạc")
    no_music(spec, proj, video, out_dir / "video_khong_nhac.mp4")

    step(0.25, "Sticker tách nền")
    from .scenes import styled
    seen, k = set(), 0
    for sc in spec["scenes"]:
        items = []
        if sc.get("src"):
            box = (sc.get("sticker") or {}).get("box") or (sc.get("tr") or {}).get("box")
            items.append((sc["src"], float(sc.get("in", 0)), box))
        for sh in sc.get("shots", []) if sc.get("type") == "bigtitle" else []:
            items.append((sh["src"], float(sh.get("in", 0)), sh.get("box")))
        for src, t, box in items:
            key = (src, round(t, 2))
            if key in seen:
                continue
            seen.add(key)
            from .cutout import segment
            c = segment(ctx.lib.frame(src, t), box=box, model=ctx.model, cache_dir=ctx.cache_dir)
            L, _ = styled(c.layer, ctx, 10)
            pm = np.clip(L, 0, 1)
            png = np.dstack([pm[..., :3], pm[..., 3:4]])
            k += 1
            cv2.imwrite(str(out_dir / f"sticker_{k:02d}.png"), (png * 255).astype(np.uint8))

    step(0.55, "Lớp chữ tiêu đề")
    for sc in tl.scenes:
        if sc.spec.get("type") == "bigtitle" and (sc.spec.get("big") or sc.spec.get("small")):
            _title_mov(sc, ctx, out_dir / "chu_tieu_de.mov")
            break

    step(0.85, "Mốc beat và SFX")
    g = ctx.grid
    sb = float(spec.get("start_beat", 0))
    with open(out_dir / "beat.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["giay", "beat", "ghi_chu"])
        b = 0
        while True:
            t = g.at(sb + b) - tl.t_begin
            if t > tl.t_end - tl.t_begin:
                break
            note = "drop" if b == spec.get("drop_beat_rel") else ("dau nhip" if b % 4 == 0 else "")
            w.writerow([f"{t:.3f}", b, note])
            b += 1
    import json
    kit = json.load(open(ROOT / "assets" / "sfx" / "kit.json"))
    (out_dir / "sfx").mkdir(exist_ok=True)
    with open(out_dir / "sfx.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["giay", "am_thanh", "file", "db"])
        for t, r, db in tl.events():
            if r not in kit:
                continue
            src = ROOT / kit[r]["file"]
            shutil.copy2(src, out_dir / "sfx" / src.name)
            w.writerow([f"{t - tl.t_begin:.3f}", r, src.name, db])
    step(1.0, "Xong gói CapCut")
    return out_dir


def _title_mov(scene, ctx, out):
    """Title only, with alpha: draw on black and on white, solve for colour and alpha."""
    W, H, fps = ctx.W, ctx.H, 60
    n = int(scene.length * fps)
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}",
           "-r", str(fps), "-i", "-", "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt",
           "yuva444p10le", str(out)]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(n):
        t = i / fps
        a = np.zeros((H, W, 3), np.float32)
        b = np.ones((H, W, 3), np.float32)
        scene.draw_text(a, t)
        scene.draw_text(b, t)
        alpha = np.clip(1 - (b - a).mean(axis=2, keepdims=True), 0, 1)
        col = np.where(alpha > 1e-3, a / np.maximum(alpha, 1e-3), 0)
        fr = np.dstack([np.clip(col, 0, 1), alpha])
        ff.stdin.write((fr * 255 + 0.5).astype(np.uint8).tobytes())
    ff.stdin.close()
    ff.wait()
