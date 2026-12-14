"""Four-panel journey (EditAtlas template four-panel-journey) + last-frame-becomes-a-print.

GridScene: a 2x2 grid of playing shots; one panel swaps per beat (diagonal wipe with a thin
edge), and on every swap the new shot's subject breaks out of its panel as an outlined
sticker (the cutout move the user wants on every change). Swaps marked photo: true are hard
cuts with a shutter flash, and the frame pops up as a white-bordered print instead.

PrintScene: the shot plays, freezes on a shutter flash, shrinks into a print and lands on a
stack of the photos seen earlier.
"""
import math

import cv2
import numpy as np

from . import fx
from .props import render_title
from .scenes import Scene, styled

ORDER = [(0, 0), (1, 0), (0, 1), (1, 1)]  # panel index -> (col, row): TL, TR, BL, BR


def print_layer(img, width_px, border=0.035, bottom=0.11, color=(0.93, 0.96, 0.98)):
    """A photo print: the image with a warm white border (BGR), straight-alpha BGRA."""
    h, w = img.shape[:2]
    pw = int(width_px)
    ph = int(round(pw * h / w))
    im = cv2.resize(img, (pw, ph), interpolation=cv2.INTER_AREA)
    b = int(round(border * pw))
    bb = int(round(bottom * pw))
    L = np.ones((ph + b + bb, pw + 2 * b, 4), np.float32)
    L[..., :3] = color
    L[b:b + ph, b:b + pw, :3] = np.clip(im, 0, 1)
    return L


class GridScene(Scene):
    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        W, H, u = ctx.W, ctx.H, ctx.unit
        self.g = g = max(4, int(round(spec.get("gutter", 10) * u)))
        self.pw = (W - 3 * g) // 2
        self.ph = (H - 3 * g) // 2
        self.wipe = float(spec.get("wipe", 0.3))
        self.hold = float(spec.get("hold", 0.55))  # breakout sticker hold (s)
        # per panel: list of shots {src, in, beat, box, photo}
        self.shots = [[dict(s, beat=0.0, first=True)] for s in spec["panels"]]
        for s in spec.get("swaps", []):
            self.shots[s["panel"]].append(dict(s))
        for lst in self.shots:
            lst.sort(key=lambda s: s["beat"])
        self._cut = {}
        self._title = None

    # ---- geometry
    def origin(self, k):
        c, r = ORDER[k]
        return self.g + c * (self.pw + self.g), self.g + r * (self.ph + self.g)

    def crop(self, z):
        """Source crop (x0, y0, w, h) in canvas-frame coords for panel push-in z."""
        W, H = self.ctx.W, self.ctx.H
        k = max(self.pw / W, self.ph / H) * z
        cw, ch = self.pw / k, self.ph / k
        return (W - cw) / 2, (H - ch) / 2, cw, ch

    def life(self, k, j):
        lst = self.shots[k]
        ts = self.bt(lst[j]["beat"])
        te = self.bt(lst[j + 1]["beat"]) + self.wipe if j + 1 < len(lst) else self.length
        return ts, te

    def zoom_at(self, k, j, t):
        ts, te = self.life(k, j)
        return 1.0 + 0.07 * fx.clamp01((t - ts) / max(1e-3, te - ts))

    def src_t(self, k, j, t):
        s = self.shots[k][j]
        ts, _ = self.life(k, j)
        rel = t - ts
        if not s.get("first"):  # frozen while the breakout sticker is up
            rel = max(0.0, rel - self.hold) if rel > 0 else rel
        return max(0.0, float(s.get("in", 0)) + max(0.0, rel))

    def panel_img(self, k, j, t):
        s = self.shots[k][j]
        f = self.ctx.lib.reader(s["src"], key=(self.uid, k, j)).get(self.src_t(k, j, t))
        if s.get("bright"):
            f = np.power(np.clip(f, 0, 1), 1.0 / (1.0 + float(s["bright"])))
        x0, y0, cw, ch = self.crop(self.zoom_at(k, j, t))
        M = np.float32([[self.pw / cw, 0, -x0 * self.pw / cw], [0, self.ph / ch, -y0 * self.ph / ch]])
        return cv2.warpAffine(f, M, (self.pw, self.ph), flags=cv2.INTER_AREA,
                              borderMode=cv2.BORDER_REFLECT)

    def current(self, k, t):
        j = 0
        for i, s in enumerate(self.shots[k]):
            if self.bt(s["beat"]) <= t:
                j = i
        return j

    # ---- breakout layers
    def breakout(self, k, j):
        key = (k, j)
        if key not in self._cut:
            s = self.shots[k][j]
            if s.get("photo"):
                ts, _ = self.life(k, j)
                img = self.panel_img(k, j, ts)
                L = print_layer(img, self.pw * 0.92)
                L, _ = fx.shadow(L, 0, int(10 * self.ctx.unit), int(14 * self.ctx.unit), 0.45)
                ox, oy = self.origin(k)
                self._cut[key] = (L, ox + self.pw / 2, oy + self.ph / 2, 1.0, True)
            else:
                c = self.cut(s["src"], float(s.get("in", 0)), s.get("box"))
                L, _ = styled(c.layer, self.ctx, s.get("outline", 9))
                x0, y0, cw, ch = self.crop(1.0)
                sc = self.pw / cw
                ox, oy = self.origin(k)
                self._cut[key] = (L, ox + (c.cx - x0) * sc, oy + (c.cy - y0) * sc, sc, False)
        return self._cut[key]

    # ---- frame
    def frame(self, t):
        W, H = self.ctx.W, self.ctx.H
        img = np.empty((H, W, 3), np.float32)
        img[:] = self.spec.get("gutter_color", (0.07, 0.075, 0.08))
        pops = []
        for k in range(4):
            j = self.current(k, t)
            ts, _ = self.life(k, j)
            dt = t - ts
            cur = self.panel_img(k, j, t)
            s = self.shots[k][j]
            if j > 0 and not s.get("photo") and dt < self.wipe:
                prev = self.panel_img(k, j - 1, t)
                e = fx.ease_settle(dt / self.wipe)
                ang = -55 if k in (0, 3) else -125
                m, line = fx.slash_mask(self.pw, self.ph, e, angle=ang, line=max(3, int(5 * self.ctx.unit)))
                cur = fx.apply_line(fx.blend_mask(prev, cur, m), line, color=(0.55, 0.8, 1.0))
            if j > 0 and s.get("photo") and dt < 0.3:  # shutter flash, ~75% decaying over 0.07 s
                f = 0.75 * math.exp(-dt / 0.07)
                cur = cur + f * (1 - cur)
            ox, oy = self.origin(k)
            img[oy:oy + self.ph, ox:ox + self.pw] = cur
            if j > 0 and 0 <= dt < self.hold + 0.16:
                pops.append((k, j, dt))
        for k, j, dt in pops:  # stickers above every panel so they break the gutters
            L, cx, cy, sc, is_print = self.breakout(k, j)
            out = fx.clamp01((dt - self.hold) / 0.16)
            e = fx.spring(dt, 3.0, 0.55)
            if is_print:
                s = (0.75 + 0.33 * e) * (1 - 0.12 * out)
                rot = (4 if k % 2 else -4) * min(1.0, e)
            else:
                s = sc * (0.85 + 0.27 * e) * (1 - 0.12 * out)
                rot = (1 - min(1.0, e)) * (8 if k % 2 else -8)
            fx.place(img, L, cx, cy, max(0.0, s), rot, 1 - out)
        self.draw_title(img, t)
        return img

    def draw_title(self, img, t):
        ti = self.spec.get("title")
        if not ti:
            return
        W, H = self.ctx.W, self.ctx.H
        if self._title is None:
            lines = render_title(ti["text"], int(0.2 * min(W, H)), align="stagger")
            widest = max(L.shape[1] + 2 * abs(ox) for L, (ox, oy) in lines)
            self._title = (lines, ti.get("width", 0.46) * W / widest)
        lines, ts_ = self._title
        t_in = self.bt(ti.get("beat", 0)) - 0.15  # already part-way in on frame 0
        t_out = self.bt(ti.get("until", 4))
        out = fx.clamp01((t - t_out) / 0.22)
        if out >= 1:
            return
        for i, (L, (ox, oy)) in enumerate(lines):
            di = t - t_in - i * 0.13
            if di < 0:
                continue
            e = fx.spring(di, 1.6, 0.95) * 0.35 + fx.spring(di, 3.0, 0.5) * 0.65
            fx.place(img, L, W / 2 + ox * ts_, H * ti.get("y", 0.5) + oy * ts_,
                     ts_ * (0.4 + 0.6 * e) * (1 + 0.15 * out), -5 + (1 - min(1, e)) * -10,
                     fx.clamp01(di / 0.08) * (1 - out))

    def motion(self, t):
        for k in range(4):
            for j, s in enumerate(self.shots[k]):
                if j and 0 <= t - self.bt(s["beat"]) < 0.4:
                    return True
        return False

    def events(self):
        ev = []
        ti = self.spec.get("title")
        if ti:
            ev.append((self.t0 + max(0.0, self.bt(ti.get("beat", 0)) - 0.15), "pop_tiny", -4))
        for k in range(4):
            for j, s in enumerate(self.shots[k]):
                if not j:
                    continue
                tb = self.t0 + self.bt(s["beat"])
                if s.get("photo"):
                    ev += [(tb - 0.03, "shutter", 0)]
                else:
                    ev += [(tb - 0.02, "swipe", -3), (tb, "pop", -2)]
        return ev


class PrintScene(Scene):
    """Shot plays, freezes with a shutter at `freeze` beats, becomes a print on a stack."""

    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        self.src = spec["src"]
        self.t_in = float(spec.get("in", 0))
        self.at = float(spec.get("freeze", 2))
        self._main = None
        self._stack = None

    def src_time(self, t):
        rel = min(t, self.bt(self.at)) - self.lead
        return max(0.0, self.t_in + rel)

    def base(self, t):
        img = self.reader(self.src).get(self.src_time(t))
        if self.spec.get("bright"):
            img = np.power(np.clip(img, 0, 1), 1.0 / (1.0 + float(self.spec["bright"])))
        z = fx.lerp(1.0, 1.05, fx.clamp01(t / max(1e-3, self.bt(self.at))))
        M = cv2.getRotationMatrix2D((self.ctx.W / 2, self.ctx.H / 2), 0, z)
        return cv2.warpAffine(img, M, (self.ctx.W, self.ctx.H), borderMode=cv2.BORDER_REFLECT)

    def frame(self, t):
        W, H, u = self.ctx.W, self.ctx.H, self.ctx.unit
        ts = self.bt(self.at)
        if t < ts:
            return self.base(t)
        dt = t - ts
        if self._main is None:
            frz = self.base(ts)
            pw = int(W * 0.5)
            L = print_layer(frz, pw)
            b = int(round(0.035 * pw))
            ph = int(round(pw * H / W))
            L, pad = fx.shadow(L, 0, int(16 * u), int(22 * u), 0.5)
            self._anchor = (0.5, (pad + b + ph / 2) / L.shape[0])
            self._full = W / pw
            bg = cv2.GaussianBlur(frz, (0, 0), 28 * u)
            self._main = (frz, L, bg)
            stack = []
            for i, p in enumerate(self.spec.get("stack", [])):
                f = self.ctx.lib.frame(p["src"], float(p.get("in", 0)))
                if p.get("bright"):
                    f = np.power(np.clip(f, 0, 1), 1.0 / (1.0 + float(p["bright"])))
                Lp = print_layer(f, W * p.get("w", 0.36))
                Lp, _ = fx.shadow(Lp, 0, int(10 * u), int(16 * u), 0.45)
                stack.append((Lp, p["pos"][0] * W, p["pos"][1] * H, p.get("rot", 7)))
            self._stack = stack
        frz, L, bg = self._main
        e = fx.ease_settle(dt / 0.65)
        k = fx.clamp01(dt / 0.4)
        img = frz * (1 - k) + bg * (1 - 0.66 * k) * k
        for i, (Lp, x, y, rot) in enumerate(self._stack):  # earlier photos fade in 0.06 s apart
            di = dt - 0.25 - 0.06 * i
            if di <= 0:
                continue
            ep = fx.spring(di, 2.4, 0.75)
            fx.place(img, Lp, x, y + (1 - ep) * 40 * u, 0.94 + 0.06 * ep, rot, fx.clamp01(di / 0.12))
        # main print: from full frame (frame width == W) down to half width, tilt -2.5
        s = fx.lerp(self._full, 1.0, e)  # the image part of the print starts exactly full frame
        fx.place(img, L, W / 2, H * fx.lerp(0.5, 0.47, e), s, -2.5 * e, anchor=self._anchor)
        if dt < 0.35:  # white flash ~80% decaying
            img = img + 0.8 * math.exp(-dt / 0.06) * (1 - img)
        fade = fx.clamp01((t - (self.length - 0.5)) / 0.5)
        return img * (1 - fade)

    def motion(self, t):
        return 0 <= t - self.bt(self.at) < 0.7

    def events(self):
        ts = self.t0 + self.bt(self.at)
        ev = [(ts - 0.02, "shutter", 0), (ts + 0.12, "swoosh", -6)]
        for i, _ in enumerate(self.spec.get("stack", [])):
            ev.append((ts + 0.25 + 0.06 * i, "pop_tiny", -8))
        return ev
