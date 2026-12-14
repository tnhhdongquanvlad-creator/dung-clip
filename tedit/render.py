"""Timeline + renderer: edit.yaml -> mp4 (video piped to ffmpeg, audio mixed separately)."""
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import yaml

from . import fx
from .audio import analyze, mix
from .media import Library, pick_format
from .scenes import SCENES, Ctx, styled, tr_events, tr_window, transition
from .grid import GridScene, PrintScene

from .film import BigTitleScene, FilmRollScene, film_look

from .longcanh import CardsScene, EndCardScene, MaskTitleScene, carry_tr, echo_tr

SCENES.update(grid=GridScene, print=PrintScene, bigtitle=BigTitleScene, filmroll=FilmRollScene,
              masktitle=MaskTitleScene, cards=CardsScene, endcard=EndCardScene)

ROOT = Path(__file__).resolve().parent.parent


class Timeline:
    def __init__(self, spec, ctx):
        self.ctx = ctx
        self.scenes = []
        b = float(spec.get("start_beat", 0))
        for s in spec["scenes"]:
            sc = SCENES[s.get("type", "clip")](s, ctx)
            kind, d, lead = tr_window(sc.tr if self.scenes else None, ctx)
            if kind == "pop":  # hard cut on the beat + the new subject pops as a sticker
                if getattr(sc, "sticker", "n/a") is None:
                    sc.sticker = {"beat": 0, "hold": sc.tr.get("hold", 0.5),
                                  "box": sc.tr.get("box"), "outline": sc.tr.get("outline", 10)}
                kind, d, lead = "cut", 0.0, 0.0
            if kind == "subject_out" and not hasattr(self.scenes[-1], "src_time"):
                kind, d, lead = tr_window({"type": "slash"}, ctx)
            if kind in ("carry", "echo", "subject") and not hasattr(sc, "src_time"):
                kind, d, lead = tr_window({"type": "slash"}, ctx)
            sc.tr_kind, sc.tr_dur = kind, d
            sc.place_in_time(b, ctx.grid.at(b) - lead)
            self.scenes.append(sc)
            b += sc.beats
        self.b_end = b
        self.t_begin = self.scenes[0].t0
        self.t_end = ctx.grid.at(b) + float(spec.get("tail", 0.0))

    def find(self, T):
        i = 0
        for k, s in enumerate(self.scenes):
            if s.t0 <= T:
                i = k
        return i

    def frame(self, T):
        i = self.find(T)
        B = self.scenes[i]
        tb = T - B.t0
        if i > 0 and B.tr_dur > 0 and tb < B.tr_dur:
            A = self.scenes[i - 1]
            p = tb / B.tr_dur
            fa = A.frame(T - A.t0)
            if B.tr_kind == "subject":
                return self.subject_tr(A, B, fa, tb)
            if B.tr_kind == "subject_out":
                return self.subject_out_tr(A, B, fa, tb)
            if B.tr_kind == "carry":
                return carry_tr(self, A, B, fa, tb)
            if B.tr_kind == "echo":
                return echo_tr(self, A, B, fa, tb)
            fb = B.frame(tb)
            return transition(B.tr_kind, fa, fb, p, self.ctx, B.tr, B.tr_dur)
        return B.frame(tb)

    def subject_tr(self, A, B, fa, tb):
        """Next shot's subject pops onto the current shot first, then its world slides in behind."""
        ctx = self.ctx
        if not hasattr(B, "_subj"):
            c = B.cut(B.src, B.src_time(B.lead), B.tr.get("box"))
            L, _ = styled(c.layer, ctx, B.tr.get("outline", 10))
            B._subj = (L, c.cx, c.cy)
        L, cx, cy = B._subj
        lead = B.lead
        reveal = B.tr_dur - lead
        if tb < lead:  # subject pops over A
            e = fx.spring(tb, 3.0, 0.6)
            img = fa
            fx.place(img, L, cx, cy, max(0.0, e), (1 - min(1, e)) * 10)
            return img
        p = (tb - lead) / reveal
        m, line = fx.strips_mask(ctx.W, ctx.H, p, n=B.tr.get("n", 4), line=max(2, int(4 * ctx.unit)))
        fb = B.frame(B.lead)  # hold B's first frame under the subject during the reveal
        img = fx.apply_line(fx.blend_mask(fa, fb, m), line)
        fx.place(img, L, cx, cy, 1.0, 0, 1 - fx.ease_in_cubic(p))
        return img

    def subject_out_tr(self, A, B, fa, tb):
        """The outgoing subject is lifted out and stays while the next shot slashes in
        underneath, then it flies off frame."""
        ctx = self.ctx
        W, H = ctx.W, ctx.H
        if not hasattr(B, "_subj_out"):
            ta = B.t0 - A.t0  # A's local time when the transition starts
            c = A.cut(A.src, A.src_time(ta), B.tr.get("box"))
            L, _ = styled(c.layer, ctx, B.tr.get("outline", 10))
            z0, z1 = getattr(A, "zoom", [1.0, 1.0])
            z = fx.lerp(z0, z1, fx.clamp01(ta / max(1e-3, A.length)))
            cx, cy = W / 2 + (c.cx - W / 2) * z, H / 2 + (c.cy - H / 2) * z
            B._subj_out = (L, cx, cy, z)
        L, cx, cy, z = B._subj_out
        p = tb / B.tr_dur
        e = fx.ease_settle(min(1.0, p / 0.6))
        m, line = fx.slash_mask(W, H, e, angle=B.tr.get("angle", -62), line=max(3, int(6 * ctx.unit)))
        img = fx.apply_line(fx.blend_mask(fa, B.frame(tb), m), line)
        sgn = -1 if B.tr.get("dir", "left") == "left" else 1
        q = fx.ease_in_cubic((p - 0.45) / 0.55) if p > 0.45 else 0.0
        s = z * (1 + 0.07 * fx.spring(tb, 3.0, 0.5)) * (1 - 0.15 * q)
        fx.place(img, L, cx + sgn * q * W * 1.1, cy - q * H * 0.08, s, sgn * -14 * q)
        return img

    def motion(self, T):
        i = self.find(T)
        B = self.scenes[i]
        tb = T - B.t0
        if i > 0 and tb < B.tr_dur and B.tr_kind in ("whip", "zoom", "subject", "subject_out", "carry", "echo"):
            return True
        return B.motion(tb)

    def events(self):
        ev = []
        for i, s in enumerate(self.scenes):
            if i > 0:
                if s.tr_kind == "subject":
                    ev += [(s.t0, "pop", -2), (s.beat_t - 0.06, "swoosh", 0)]
                elif s.tr_kind == "carry":
                    ev += [(s.t0, "whoosh", -3), (s.beat_t, "pop_tiny", -3)]
                elif s.tr_kind == "echo":
                    ev += [(s.beat_t - 0.02, "swipe", 0), (s.beat_t + 0.28, "pop", -6)]
                elif s.tr_kind == "subject_out":
                    ev += [(s.beat_t - 0.02, "swipe", 0), (s.t0 + 0.26 * s.tr_dur + 0.12, "whoosh", -3)]
                else:
                    ev += tr_events(s.tr_kind, s.beat_t, s.t0, s.tr_dur)
            ev += s.events()
        # "Use few sound effects": drop an air sound within 0.25 s of another one.
        air = {"whoosh", "swoosh", "swipe", "whip"}
        out, last_air = [], -9.0
        for t, r, db in sorted(ev):
            if r in air:
                if t - last_air < 0.25:
                    continue
                last_air = t
            out.append((t, r, db))
        return out


def grade(img, sat=1.08, contrast=1.05, vig=0.22):
    if contrast != 1:
        img = (img - 0.5) * contrast + 0.5
    if sat != 1:
        l = img @ np.array([0.114, 0.587, 0.299], np.float32)
        img = l[..., None] + (img - l[..., None]) * sat
    if vig:
        img = fx.vignette(img, vig)
    return img


def finish(img, spec, T):
    """Colour + film finish for one output frame at absolute time T."""
    if spec.get("look"):
        from .looks import apply
        return apply(img, int(round(T * 24)), spec["look"])  # grain/dust change at 24 fps
    g = spec.get("grade", {})
    img = grade(img, g.get("saturation", 1.08), g.get("contrast", 1.05), g.get("vignette", 0.22))
    if spec.get("film"):
        img = film_look(img, int(round(T * 24)), spec["film"])
    return img


def load_grid(spec, proj, work):
    music = spec.get("music") or {}
    mfile = (proj / music["file"]) if music.get("file") else None
    mstart = float(music.get("start", 0))
    if mfile:
        grid = analyze(mfile, mstart, float(music.get("analyze_dur", 90)), music.get("bpm"),
                       cache=work / "beats.json")
        grid.times = grid.times + float(music.get("nudge", -0.02))  # onset detection lags ~1 hop
    else:
        from .audio import BeatGrid
        bpm = float(music.get("bpm", 120))
        grid = BeatGrid(np.arange(0, 400) * 60 / bpm, bpm)
    return grid, mfile, mstart


def make_ctx(spec, proj, W, H, fps, proxy_fps):
    work = proj / "work"
    work.mkdir(exist_ok=True)
    grid, mfile, mstart = load_grid(spec, proj, work)
    footage = proj / spec.get("footage", "footage")
    long_side = max(1920, max(W, H)) if max(W, H) > 1920 else 1920
    lib = Library(footage, work, W, H, proxy_fps, files=spec.get("files"), proxy_dir=spec.get("proxy_dir"),
                  long_side=long_side)
    mattes = Path(spec["matte_dir"]) if spec.get("matte_dir") else work / "mattes"
    return Ctx(W, H, fps, lib, grid, mattes, spec.get("matte_model", "birefnet-general")), mfile, mstart


def render(edit_path, out=None, draft=False, fast=False, progress=None, cancel=None, spec=None):
    edit_path = Path(edit_path).resolve()
    proj = edit_path.parent
    spec = spec or yaml.safe_load(open(edit_path))
    footage = proj / spec.get("footage", "footage")
    work = proj / "work"
    work.mkdir(exist_ok=True)

    fmt = spec.get("format", "auto")
    if fmt == "auto":
        from .media import pick_format_files
        W, H = pick_format_files(spec["files"].values()) if spec.get("files") else pick_format(footage)
    else:
        W, H = map(int, fmt.lower().split("x"))
    fps = int(spec.get("fps", 60))
    mb = int(spec.get("motion_blur", 4))
    proxy_fps = 60 if fps >= 50 else 30  # previews reuse the final proxies
    if fast:  # full size, 30 fps, no motion blur: quick check that reuses the matte cache
        fps, mb = 30, 1
    if draft:
        W, H, fps, mb = W // 2, H // 2, 30, 1
    elif int(spec.get("res", 1080)) != 1080:  # 2K (1440) / 4K (2160): scale the whole canvas
        k = int(spec["res"]) / 1080.0
        W, H = int(round(W * k)), int(round(H * k))
    W, H = W - W % 2, H - H % 2

    music = spec.get("music") or {}
    ctx, mfile, mstart = make_ctx(spec, proj, W, H, fps, proxy_fps)
    grid = ctx.grid
    print(f"format {W}x{H} @{fps}fps  tempo {grid.bpm:.1f} BPM", flush=True)
    tl = Timeline(spec, ctx)
    total = tl.t_end - tl.t_begin
    print(f"duration {total:.2f}s  scenes {len(tl.scenes)}", flush=True)

    out = Path(out or (proj / "out" / ("draft.mp4" if draft else "preview.mp4" if fast else "final.mp4")))
    out.parent.mkdir(exist_ok=True)

    # ---- audio first
    events = [(t - tl.t_begin, r, db) for t, r, db in tl.events()]
    json.dump(events, open(work / "sfx_events.json", "w"), indent=0)
    wav = work / "mix.wav"
    mix(mfile, mstart + tl.t_begin, total, events if spec.get("sfx", True) else [],
        ROOT / "assets" / "sfx", wav, float(music.get("gain_db", 0)))

    # ---- video
    n = int(round(total * fps))
    rng = range(n)
    enc = (["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"] if (draft or fast) else
           ["-c:v", "libx264", "-preset", "slow" if max(W, H) <= 1920 else "medium",
            "-crf", "16" if max(W, H) <= 1920 else "17", "-profile:v", "high",
            "-x264-params", "aq-mode=3"])
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
           "-r", str(fps), "-i", "-", "-i", str(wav), *enc, "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "256k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
           "-shortest", "-movflags", "+faststart", str(out)]
    ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t_start = time.time()
    for i in rng:
        if cancel is not None and cancel():
            ff.stdin.close()
            ff.kill()
            raise RuntimeError("cancelled")
        T = tl.t_begin + i / fps
        if mb > 1 and tl.motion(T):
            acc = None
            for k in range(mb):  # 180-degree shutter
                f = tl.frame(T + (k / mb - 0.5) * 0.5 / fps)
                acc = f if acc is None else acc + f
            img = acc / mb
        else:
            img = tl.frame(T)
        img = finish(img, spec, T)
        ff.stdin.write(fx.to_u8(img).tobytes())
        if progress is not None and i % 10 == 0:
            el = time.time() - t_start
            progress(i / n, el / max(1, i) * (n - i))
        if i % 30 == 0:
            el = time.time() - t_start
            print(f"\rframe {i}/{n}  {el:.0f}s", end="", flush=True)
    ff.stdin.close()
    ff.wait()
    print(f"\nwrote {out}  ({time.time() - t_start:.0f}s)")
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("edit")
    ap.add_argument("--draft", action="store_true")
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    render(a.edit, a.out, a.draft, a.fast)
