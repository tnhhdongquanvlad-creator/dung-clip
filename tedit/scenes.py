"""Scene types and transitions. All times in seconds; a scene's local t=0 is its window start
(the start of its incoming transition). Beat offsets are converted with self.bt()."""
import math
import random

import cv2
import numpy as np

from . import fx
from .cutout import segment
from .props import draw_camera, render_title


class Ctx:
    def __init__(self, W, H, fps, lib, grid, cache_dir, model="birefnet-general", seed=7):
        self.W, self.H, self.fps = W, H, fps
        self.lib, self.grid, self.cache_dir, self.model = lib, grid, cache_dir, model
        self.rng = random.Random(seed)
        self.unit = min(W, H) / 1080.0  # px scale relative to 1080-wide


# ======================================================================= transitions
TR_DEFAULT = {  # (duration seconds, lead fraction = part of window before the beat)
    "cut": (0.0, 0.0), "slash": (0.32, 0.0), "strips": (0.42, 0.0), "whip": (0.34, 0.5),
    "zoom": (0.36, 0.5), "flash": (0.22, 0.0), "fade": (0.4, 0.5), "subject": (None, None),
    "subject_out": (0.55, 0.0), "gutters": (0.45, 0.0), "echo": (0.55, 0.0),
}


def tr_window(spec, ctx):
    kind = (spec or {}).get("type", "cut")
    d, lead = TR_DEFAULT.get(kind, (0.0, 0.0))
    if kind == "subject":
        period = ctx.grid.period
        d1 = spec.get("beats_before", 1) * period
        d2 = spec.get("reveal", 0.36)
        return kind, d1 + d2, d1
    if kind == "carry":
        lead = spec.get("beats_before", 0.5) * ctx.grid.period
        return kind, lead + 0.12, lead
    d = spec.get("dur", d) if spec else d
    return kind, d, d * lead


def zoom_blur(img, amt, n=6):
    if amt < 0.004:
        return img
    H, W = img.shape[:2]
    acc = np.zeros_like(img)
    for i in range(n):
        s = 1 + amt * i / (n - 1)
        M = cv2.getRotationMatrix2D((W / 2, H / 2), 0, s)
        acc += cv2.warpAffine(img, M, (W, H), borderMode=cv2.BORDER_REFLECT)
    return acc / n


def scale_frame(img, s, cx=None, cy=None, rot=0.0):
    if abs(s - 1) < 1e-4 and abs(rot) < 1e-3 and cx is None:
        return img
    H, W = img.shape[:2]
    cx = W / 2 if cx is None else cx
    cy = H / 2 if cy is None else cy
    M = cv2.getRotationMatrix2D((cx, cy), rot, s)
    return cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def shift_frame(img, dx, dy=0):
    H, W = img.shape[:2]
    M = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(img, M, (W, H), borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))


def transition(kind, A, B, p, ctx, spec, d):
    W, H = ctx.W, ctx.H
    u = ctx.unit
    if kind == "slash":
        e = fx.ease_settle(p)
        m, line = fx.slash_mask(W, H, e, angle=spec.get("angle", -62), line=max(3, int(6 * u)))
        return fx.apply_line(fx.blend_mask(A, B, m), line)
    if kind == "strips":
        m, line = fx.strips_mask(W, H, p, n=spec.get("n", 4), line=max(2, int(4 * u)))
        return fx.apply_line(fx.blend_mask(A, B, m), line)
    if kind == "whip":
        sign = -1 if spec.get("dir", "left") == "left" else 1
        e = fx.ease_whip(p)
        de = (fx.ease_whip(min(1, p + 0.02)) - fx.ease_whip(max(0, p - 0.02))) / 0.04
        speed_px = de * W / max(1, d * ctx.fps)  # px per frame
        x = sign * e * W
        img = shift_frame(A, x) + shift_frame(B, x - sign * W)
        return fx.directional_blur(img, min(speed_px * 0.6, W * 0.25), 0)
    if kind == "zoom":
        if p < 0.5:
            q = fx.ease_in_cubic(p * 2)
            return zoom_blur(scale_frame(A, 1 + 0.6 * q), 0.25 * q)
        q = fx.ease_out_cubic((p - 0.5) * 2)
        img = zoom_blur(scale_frame(B, 1.3 - 0.3 * q), 0.25 * (1 - q))
        shake = (1 - q) * 14 * u
        return shift_frame(img, math.sin(p * 90) * shake, math.cos(p * 70) * shake)
    if kind == "flash":
        f = 0.8 * (1 - fx.ease_out_cubic(p))
        return B * (1 - f) + f
    if kind == "fade":
        e = fx.ease_in_out_cubic(p)
        return A * (1 - e) + B * e
    if kind == "gutters":  # 2x2 grid closes into one frame: old gutters shrink to nothing
        g = spec.get("gutter", 10) * u * (1 - fx.ease_in_out_cubic(p))
        img = B.copy()
        if g > 0.3:
            col = np.array(spec.get("gutter_color", (0.07, 0.075, 0.08)), np.float32)
            m = np.zeros((H, W), np.float32)
            gi = int(math.ceil(g))
            for x0 in (0, (W - gi) // 2, W - gi):
                m[:, x0:x0 + gi] = min(1.0, g)
            for y0 in (0, (H - gi) // 2, H - gi):
                m[y0:y0 + gi, :] = min(1.0, g)
            img = img * (1 - m[..., None]) + col * m[..., None]
        f = 0.25 * math.exp(-p * d / 0.05)
        return img + f * (1 - img)
    return B


def tr_events(kind, beat_t, t0, d):
    """SFX for a transition (absolute times)."""
    if kind == "slash":
        return [(beat_t - 0.03, "swipe", 0)]
    if kind == "strips":
        return [(beat_t - 0.06, "swoosh", 0)]
    if kind == "whip":
        return [(t0, "whoosh", 0)]
    if kind == "zoom":
        return [(t0, "whoosh", 0), (beat_t, "pop_tiny", -2)]
    if kind == "flash":
        return [(beat_t, "shutter", 0)]
    if kind == "fade":
        return []
    if kind == "gutters":
        return [(beat_t, "boom", 0), (beat_t - 0.05, "whoosh", -4)]
    return []


# ======================================================================= base scene
class Scene:
    motion_blur = False

    def __init__(self, spec, ctx):
        self.spec, self.ctx = spec, ctx
        self.beats = float(spec.get("beats", 2))
        self.tr = spec.get("tr") or {"type": "cut"}
        self.uid = id(self)

    # set by the timeline
    def place_in_time(self, b0, t0):
        self.b0, self.t0 = b0, t0
        self.beat_t = self.ctx.grid.at(b0)  # absolute time of the scene's first beat
        self.lead = self.beat_t - t0

    def bt(self, b):
        """Local time of beat offset b from this scene's first beat."""
        return self.ctx.grid.at(self.b0 + b) - self.t0

    @property
    def length(self):
        return self.bt(self.beats)

    def frame(self, t):
        raise NotImplementedError

    def events(self):
        return []

    def motion(self, t):
        return self.motion_blur

    def reader(self, src):
        return self.ctx.lib.reader(src, key=self.uid)

    def cut(self, src, src_t, box=None, keep="largest"):
        f = self.ctx.lib.frame(src, src_t)
        return segment(f, box=box, model=self.ctx.model, cache_dir=self.ctx.cache_dir, keep=keep)


def styled(cut_layer, ctx, outline_px=10, outline_strength=1.0, shadow=True):
    """Sticker look per EditAtlas: 6-12 px white ring at 1080, shadow 8-14 px at 30-45%."""
    L, p1 = fx.outline(cut_layer, int(outline_px * ctx.unit), strength=outline_strength) \
        if outline_strength > 0 else (cut_layer, 0)
    p2 = 0
    if shadow:
        L, p2 = fx.shadow(L, 0, int(11 * ctx.unit), int(12 * ctx.unit), 0.38)
    return L, p1 + p2


# ======================================================================= clip
class ClipScene(Scene):
    """A shot. Options: speed, zoom [from, to], sticker {beat, hold, box, freeze}."""

    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        self.src = spec["src"]
        self.t_in = float(spec.get("in", 0))
        self.speed = float(spec.get("speed", 1.0))
        self.zoom = spec.get("zoom", [1.0, 1.04])
        self.sticker = spec.get("sticker")
        self._st = None

    def src_time(self, t):
        rel = t - self.lead
        st = self.sticker
        if st and st.get("freeze", True):
            ts = self.bt(st.get("beat", 0.5)) - self.lead
            hold = self.bt(st.get("beat", 0.5) + st.get("hold", 1)) - self.lead - ts
            if rel > ts:
                rel = ts if rel < ts + hold else rel - hold
        return max(0.0, self.t_in + rel * self.speed)

    def base(self, t):
        img = self.reader(self.src).get(self.src_time(t))
        if self.spec.get("bright"):  # gamma lift for dark shots
            img = np.power(np.clip(img, 0, 1), 1.0 / (1.0 + float(self.spec["bright"])))
        z0, z1 = self.zoom
        z = fx.lerp(z0, z1, fx.clamp01(t / max(1e-3, self.length)))
        return scale_frame(img, z) if abs(z - 1) > 1e-4 else img.copy()

    def frame(self, t):
        img = self.base(t)
        st = self.sticker
        if not st:
            return img
        ts = self.bt(st.get("beat", 0.5))
        te = self.bt(st.get("beat", 0.5) + st.get("hold", 1))
        if not (ts <= t < te):
            return img
        if self._st is None:
            c = self.cut(self.src, self.src_time(ts), st.get("box"))
            # the cut is in raw frame coords; base() applies zoom around center -> map
            z0, z1 = self.zoom
            self._zs = fx.lerp(z0, z1, fx.clamp01(ts / max(1e-3, self.length)))
            L, pad = styled(c.layer, self.ctx, st.get("outline", 10))
            self._st = (L, c.cx, c.cy)
        L, cx, cy = self._st
        W, H = self.ctx.W, self.ctx.H
        z = self._zs
        cx, cy = W / 2 + (cx - W / 2) * z, H / 2 + (cy - H / 2) * z
        dt = t - ts
        fade = fx.clamp01((te - t) / 0.18)
        img *= 1 - 0.14 * fx.clamp01(dt / 0.15) * fade  # dim background
        s = z * (1 + 0.07 * fx.spring(dt, 3.0, 0.45)) * (0.94 + 0.06 * fade)
        fx.place(img, L, cx, cy, s, 0, fade)
        if dt < 0.2:  # small white flash on the pop
            img += (0.35 * (1 - dt / 0.2))
        return img

    def motion(self, t):
        st = self.sticker
        if st:
            ts = self.bt(st.get("beat", 0.5))
            return 0 <= t - ts < 0.35
        return False

    def events(self):
        st = self.sticker
        ev = []
        if st:
            ev.append((self.t0 + self.bt(st.get("beat", 0.5)), "pop", 0))
        return ev


# ======================================================================= camera montage
class CameraScene(Scene):
    """A compact camera swings around; its screen flips through shots on the beat,
    then it zooms into its own screen so the last shot fills the frame."""
    motion_blur = True

    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        self.shots = spec["shots"]
        self.every = float(spec.get("every", 0.5))
        self.zoom_beats = float(spec.get("zoom_beats", 1.5))
        W, H = ctx.W, ctx.H
        portrait = H > W
        cam_w = int(float(spec.get("size") or (0.56 if not portrait else 0.66)) * W)
        self.cam, self.scr = self._camera(cam_w, portrait, W / H)
        rng = random.Random(spec.get("seed", 11))
        n = int(math.ceil((self.beats - self.zoom_beats) / self.every)) + 1
        self.poses = []
        for i in range(n):
            sgn = -1 if i % 2 else 1
            self.poses.append((sgn * rng.uniform(9, 26), rng.uniform(-0.07, 0.07) * W,
                               rng.uniform(-0.05, 0.05) * H, rng.uniform(0.94, 1.06)))

    @staticmethod
    def _camera(w, portrait, aspect):
        layer, (x0, y0, x1, y1) = draw_camera(w, portrait)
        # force the screen to the canvas aspect so the final zoom lands frame-exact
        sw, sh = x1 - x0, y1 - y0
        if sw / sh > aspect:
            nw = int(sh * aspect)
            x0 += (sw - nw) // 2
            x1 = x0 + nw
        else:
            nh = int(sw / aspect)
            y0 += (sh - nh) // 2
            y1 = y0 + nh
        layer = layer.copy()
        layer[y0:y1, x0:x1] = (0.02, 0.02, 0.02, 1)
        return layer, (x0, y0, x1, y1)

    def seg(self, t):
        if t < self.lead:
            return 0
        k = 0
        while self.bt((k + 1) * self.every) <= t and (k + 1) * self.every < self.beats - self.zoom_beats:
            k += 1
        return k

    def shot_frame(self, k, t):
        s = self.shots[k % len(self.shots)]
        seg_start = self.bt(k * self.every) if k else 0.0
        return self.ctx.lib.reader(s["src"], key=(self.uid, k % len(self.shots))).get(
            float(s.get("in", 0)) + max(0.0, t - seg_start))

    def pose(self, t):
        W, H = self.ctx.W, self.ctx.H
        k = self.seg(t)
        a = self.poses[max(0, k - 1)] if k else (34, 0, H * 0.9, 0.9)
        b = self.poses[k]
        start = self.bt(k * self.every) if k else 0.0
        seg_len = (self.bt((k + 1) * self.every) - start) if k else max(0.4, self.lead + 0.25)
        q = fx.ease_settle((t - start) / max(1e-3, seg_len * 0.7)) if k else \
            fx.spring(t, 2.4, 0.75)
        rot = fx.lerp(a[0], b[0], q) + 2.5 * math.sin(t * 2.3)
        dx = fx.lerp(a[1], b[1], q)
        dy = fx.lerp(a[2], b[2], q) + 6 * self.ctx.unit * math.sin(t * 3.1)
        sc = fx.lerp(a[3], b[3], q)
        return rot, W / 2 + dx, H / 2 + dy, sc

    def frame(self, t):
        W, H = self.ctx.W, self.ctx.H
        zs = self.bt(self.beats - self.zoom_beats)
        ze = self.bt(self.beats)
        k = self.seg(t)
        shot = self.shot_frame(k, t)
        x0, y0, x1, y1 = self.scr
        full_scale = W / (x1 - x0)  # screen width -> canvas width (same aspect)
        if t >= ze:
            return shot.copy()
        rot, cx, cy, sc = self.pose(min(t, zs))
        if t > zs:  # zoom into the screen
            q = fx.ease_in_out_cubic((t - zs) / (ze - zs))
            qs = q ** 1.6  # scale accelerates late
            rot = fx.lerp(rot, 0, fx.ease_out_cubic(min(1, q * 1.4)))
            sc = math.exp(fx.lerp(math.log(sc), math.log(full_scale), qs))
            # keep screen center heading to canvas center
            scx = (x0 + x1) / 2 - self.cam.shape[1] / 2
            scy = (y0 + y1) / 2 - self.cam.shape[0] / 2
            a = math.radians(rot)
            off_x = (math.cos(a) * scx + math.sin(a) * scy) * sc
            off_y = (-math.sin(a) * scx + math.cos(a) * scy) * sc
            tx, ty = W / 2 - off_x, H / 2 - off_y
            cx, cy = fx.lerp(cx, tx, fx.ease_out_cubic(q)), fx.lerp(cy, ty, fx.ease_out_cubic(q))
        if self.spec.get("bg"):  # the camera is held up in a live scene
            b = self.spec["bg"]
            bg = self.ctx.lib.reader(b["src"], key=(self.uid, "bg")).get(
                float(b.get("in", 0)) + max(0.0, t - self.lead)).copy()
            if t > zs:
                bg = bg * (1 - 0.3 * fx.clamp01((t - zs) / (ze - zs)))
        else:
            bg = cv2.GaussianBlur(shot, (0, 0), 4 * self.ctx.unit) * 0.8
        cam = self.cam.copy()
        sw, sh = x1 - x0, y1 - y0
        cam[y0:y1, x0:x1, :3] = cv2.resize(shot, (sw, sh), interpolation=cv2.INTER_AREA)
        # glass glare
        gy, gx = np.mgrid[0:sh, 0:sw]
        glare = np.clip(1 - (gx / sw + gy / sh) * 1.4, 0, 1) * 0.10
        cam[y0:y1, x0:x1, :3] += glare[..., None]
        shadow_alpha = 0.45 * (1 - (fx.clamp01((t - zs) / (ze - zs)) if t > zs else 0))
        if shadow_alpha > 0.02:
            sh_l = np.zeros_like(self.cam)
            sh_l[..., 3] = cv2.GaussianBlur(self.cam[..., 3], (0, 0), 18 * self.ctx.unit) * shadow_alpha
            fx.place(bg, sh_l, cx + 10 * self.ctx.unit, cy + 26 * self.ctx.unit, sc, rot)
        fx.place(bg, cam, cx, cy, sc, rot)
        return bg

    def events(self):
        ev = [(self.t0, "swoosh", 0)]
        n_switch = int(round((self.beats - self.zoom_beats) / self.every))
        for k in range(1, n_switch):
            ev.append((self.t0 + self.bt(k * self.every), "shutter" if k % 2 else "shutter2", -1))
        ev.append((self.t0 + self.bt(self.beats - self.zoom_beats) + 0.05, "riser", 0))
        ev.append((self.t0 + self.bt(self.beats) - 0.02, "whoosh", 0))
        return ev


# ======================================================================= collage
class CollageScene(Scene):
    """Cutouts from several shots stack up one per beat over a background shot."""

    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        self.bg = spec.get("bg")
        self.pieces = spec["pieces"]
        self._cuts = {}

    def piece(self, i):
        if i not in self._cuts:
            p = self.pieces[i]
            c = self.cut(p["src"], float(p.get("in", 0)), p.get("box"), p.get("keep", "largest"))
            L, pad = styled(c.layer, self.ctx, p.get("outline", 0), 1.0 if p.get("outline") else 0)
            cx, cy = c.cx, c.cy
            if p.get("pos"):
                cx, cy = p["pos"][0] * self.ctx.W, p["pos"][1] * self.ctx.H
            self._cuts[i] = (L, cx, cy, float(p.get("scale", 1.0)))
        return self._cuts[i]

    def frame(self, t):
        W, H = self.ctx.W, self.ctx.H
        if self.bg:
            img = self.reader(self.bg["src"]).get(float(self.bg.get("in", 0)) + max(0, t - self.lead)) * 0.82
        else:
            img = np.zeros((H, W, 3), np.float32)
        for i, p in enumerate(self.pieces):
            ta = self.bt(p.get("beat", i)) - 0.04
            dt = t - ta
            if dt < 0:
                continue
            L, cx, cy, s = self.piece(i)
            mode = p.get("from", "bottom")
            e = fx.spring(dt, 2.4, 0.75)
            rot = p.get("rot", 0) + (1 - e) * (8 if i % 2 else -8)
            if mode == "pop":
                fx.place(img, L, cx, cy, s * max(0.0, e), rot)
            else:
                off = (1 - e)
                dx = {"left": -W * 0.7, "right": W * 0.7}.get(mode, 0) * off
                dy = {"bottom": H * 0.6, "top": -H * 0.6}.get(mode, 0) * off
                fx.place(img, L, cx + dx, cy + dy, s, rot)
        push = fx.lerp(1.0, 1.05, fx.clamp01(t / max(1e-3, self.length)))
        return scale_frame(img, push)

    def motion(self, t):
        return any(0 <= t - self.bt(p.get("beat", i)) < 0.45 for i, p in enumerate(self.pieces))

    def events(self):
        ev = []
        for i, p in enumerate(self.pieces):
            role = "pop" if p.get("from") == "pop" else ("whoosh" if i % 2 == 0 else "swipe")
            ev.append((self.t0 + self.bt(p.get("beat", i)) - 0.04, role, -2))
        return ev


# ======================================================================= title
class TitleScene(Scene):
    """Ending title. mode 'popout': lift a real sign out of the shot (box).
    mode 'text': brush-script lines, optionally behind the subject."""

    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        self.src = spec["src"]
        self.t_in = float(spec.get("in", 0))
        self.mode = spec.get("mode", "text")
        self.at = float(spec.get("beat", 1))
        self._lift = None
        self._lines = None

    def src_time(self, t):
        return max(0.0, self.t_in + (t - self.lead) * float(self.spec.get("speed", 1.0)))

    def frame(self, t):
        W, H = self.ctx.W, self.ctx.H
        img = self.reader(self.src).get(self.src_time(t)).copy()
        ts = self.bt(self.at)
        dt = t - ts
        if not self.spec.get("behind_subject"):
            img = scale_frame(img, fx.lerp(1.0, 1.06, fx.clamp01(t / max(1e-3, self.length))))
        if dt < 0:
            return img
        # background: blur 25-40px & dim 10-20% over 0.2s (EditAtlas pop-out freeze)
        k = fx.clamp01(dt / 0.2)
        blur = float(self.spec.get("bg_blur", 13))
        dim = float(self.spec.get("bg_dim", 0.18))
        if k > 0:
            if blur > 0:
                img = cv2.GaussianBlur(img, (0, 0), 0.5 + blur * k * self.ctx.unit)
            img = img * (1 - dim * k)
        if self.mode == "popout":
            if self._lift is None:
                c = self.cut(self.src, self.src_time(ts), self.spec["box"])
                L, _ = fx.shadow(c.layer, 0, int(16 * self.ctx.unit), int(20 * self.ctx.unit), 0.5)
                target_w = self.spec.get("width", 0.8) * W
                self._lift = (L, c.cx, c.cy, min(3.0, target_w / c.layer.shape[1]))
            L, cx, cy, s1 = self._lift
            e = fx.ease_out_back(dt / 0.45, 1.6)
            tx, ty = W / 2, H * self.spec.get("y", 0.42)
            fx.place(img, L, fx.lerp(cx, tx, e), fx.lerp(cy, ty, e), fx.lerp(1.0, s1, e),
                     fx.lerp(0, self.spec.get("rot", -3), e))
        elif self.spec.get("tstyle"):  # the user's own font / colour / effect
            from . import textfx
            st = self.spec["tstyle"]
            if self._lines is None:
                lines = [(x, 1.0, 0.0) for x in self.spec.get("text", [])]
                cy = H * textfx.POSITIONS.get(st.get("pos"), self.spec.get("y", 0.4))
                self._lines = textfx.build(lines, st, W, H, self.spec.get("width", 0.62) if st.get("font") == "brush" else 0.78,
                                           0.2 * min(W, H), cy)
            g, c, _ = self._lines
            textfx.draw(img, g, c, dt, st.get("effect", "bat"))
            if self.spec.get("behind_subject"):
                c = self.cut(self.src, self.src_time(t), self.spec.get("subject_box"), keep="all")
                fx.paste_at(img, c.layer, c.x, c.y)
        else:
            if self._lines is None:
                lines = self.spec.get("text", ["Xin chào!"])
                self._lines = render_title(lines, int(0.2 * min(W, H)), align="stagger")
                widest = max(L.shape[1] + 2 * abs(ox) for L, (ox, oy) in self._lines)
                self._tscale = self.spec.get("width", 0.86) * W / widest
            ts_ = self._tscale
            for i, (L, (ox, oy)) in enumerate(self._lines):
                ox, oy = ox * ts_, oy * ts_
                di = dt - i * 0.12
                if di < 0:
                    continue
                e = fx.spring(di, 1.6, 0.95) * 0.35 + fx.spring(di, 3.0, 0.5) * 0.65
                fx.place(img, L, W / 2 + ox, H * self.spec.get("y", 0.4) + oy, ts_ * (0.4 + 0.6 * e),
                         -5 + (1 - min(1, e)) * -10, fx.clamp01(di / 0.08))
            if self.spec.get("behind_subject"):
                c = self.cut(self.src, self.src_time(t), self.spec.get("subject_box"), keep="all")
                fx.paste_at(img, c.layer, c.x, c.y)  # NB: assumes the title push is small
        if dt < 0.22:  # white flash 75% falling over 0.2s
            img = img + 0.75 * (1 - dt / 0.22) * (1 - img)
        return img

    def motion(self, t):
        return 0 <= t - self.bt(self.at) < 0.6

    def events(self):
        ts = self.t0 + self.bt(self.at)
        return [(ts - 0.35, "riser", -2), (ts, "boom", 0), (ts, "shutter", -3), (ts + 0.08, "sparkle", 0)]


SCENES = {"clip": ClipScene, "camera": CameraScene, "collage": CollageScene, "title": TitleScene}
