"""Retro-film travel intro (style reference: a 'beat sync' travel-recap intro).

- film_look(): warm muted film finish: grain, dust, the odd scratch, rounded inset frame.
- BigTitleScene: big condensed yellow title; behind it one full-frame photo per beat, and each
  photo's subject is cut out and stands IN FRONT of the title (the cutout on every change).
- FilmRollScene: projector break in the music's pause bar: flicker + scratches, a film strip
  of the trip's frames scrolls past, then a double exposure into the drop.
"""
import math

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import fx
from .scenes import Scene, scale_frame

DIN = "/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf"
YELLOW = (0.30, 0.88, 1.0)  # BGR, ~#FFE04D


# ======================================================================= film finish
_GRAIN = {}


def _grain(W, H, k):
    key = (W, H, k % 16)
    if key not in _GRAIN:
        r = np.random.default_rng(1000 + k % 16)
        g = r.normal(0, 1, (H // 2, W // 2)).astype(np.float32)
        g = cv2.GaussianBlur(g, (0, 0), 0.6)
        _GRAIN[key] = cv2.resize(g, (W, H), interpolation=cv2.INTER_LINEAR)
    return _GRAIN[key]


def _rounded_mask(W, H, inset, radius):
    m = np.zeros((H, W), np.uint8)
    x0, y0, x1, y1 = inset, inset, W - 1 - inset, H - 1 - inset
    r = radius
    cv2.rectangle(m, (x0 + r, y0), (x1 - r, y1), 255, -1)
    cv2.rectangle(m, (x0, y0 + r), (x1, y1 - r), 255, -1)
    for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r), (x0 + r, y1 - r), (x1 - r, y1 - r)):
        cv2.circle(m, (cx, cy), r, 255, -1, cv2.LINE_AA)
    return cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 0.8)


_MASK = {}


def film_look(img, i, cfg):
    H, W = img.shape[:2]
    u = min(W, H) / 1080
    # warm, slightly faded: lift blacks, roll off whites, push red/yellow, pull blue
    img = img * np.array(cfg.get("tint", (0.93, 1.0, 1.05)), np.float32)
    lift = cfg.get("lift", 0.035)
    img = lift + img * (1 - lift - cfg.get("rolloff", 0.03))
    img = img + _grain(W, H, i)[..., None] * cfg.get("grain", 0.032)
    r = np.random.default_rng(i * 7919 + 17)
    for _ in range(r.poisson(cfg.get("dust", 1.2))):  # specks
        x, y = int(r.uniform(0, W)), int(r.uniform(0, H))
        rad = max(1, int(r.uniform(1, 3.5) * u))
        v = 0.85 if r.random() < 0.5 else 0.06
        cv2.circle(img, (x, y), rad, (v, v, v), -1, cv2.LINE_AA)
    if r.random() < cfg.get("scratch", 0.12):  # a thin vertical scratch
        x = int(r.uniform(0.1, 0.9) * W)
        v = 0.8 if r.random() < 0.6 else 0.1
        y0 = int(r.uniform(0, 0.4) * H)
        cv2.line(img, (x, y0), (x + int(r.uniform(-6, 6) * u), H), (v, v, v), 1, cv2.LINE_AA)
    fl = 1 + cfg.get("flicker", 0.015) * r.normal()
    img = img * fl
    if cfg.get("frame", True):
        key = (W, H)
        if key not in _MASK:
            _MASK[key] = _rounded_mask(W, H, int(cfg.get("inset", 14) * u), int(cfg.get("radius", 22) * u))
        m = _MASK[key][..., None]
        img = img * m + np.float32(0.03) * (1 - m)
    return img


# ======================================================================= text
def text_layer(s, size, color=YELLOW, font=DIN, tracking=0.0):
    """Straight-alpha BGRA float layer of a single line (pads for diacritics)."""
    f = ImageFont.truetype(font, size)
    l, t, r, b = f.getbbox(s)
    extra = int(abs(tracking) * size * max(0, len(s) - 1))
    w, h = r - l + extra + size // 4, int((b - t) + size * 0.5)
    im = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(im)
    x = size // 8 - l
    for ch in s:
        d.text((x, size * 0.25 - t), ch, font=f, fill=255)
        x += f.getlength(ch) + tracking * size
    a = np.asarray(im, np.float32) / 255
    L = np.zeros((h, w, 4), np.float32)
    L[..., :3] = color
    L[..., 3] = a
    return L


# ======================================================================= big title
class BigTitleScene(Scene):
    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        self.shots = spec["shots"]
        self.every = float(spec.get("every", 1))
        self._cut = {}
        self._txt = None

    def k_at(self, t):
        k = 0
        for i in range(len(self.shots)):
            if self.bt(i * self.every) <= t:
                k = i
        return k

    def subject(self, k):
        if k not in self._cut:
            s = self.shots[k]
            f = self.ctx.lib.frame(s["src"], float(s.get("in", 0)))
            if s.get("bright"):
                f = np.power(np.clip(f, 0, 1), 1.0 / (1.0 + float(s["bright"])))
            c = None
            if not s.get("no_cut"):
                c = self.cut(s["src"], float(s.get("in", 0)), s.get("box"))
            self._cut[k] = (f, c)
        return self._cut[k]

    def text(self):
        if self._txt is None:
            W, H = self.ctx.W, self.ctx.H
            big = self.spec.get("big") or " "
            small = self.spec.get("small")
            size = int(H * self.spec.get("big_size", 0.42))
            letters = []
            f = ImageFont.truetype(DIN, size)
            total = max(1.0, f.getlength(big))
            scale = min(1.0, self.spec.get("width", 0.8) * W / total)
            size = int(size * scale)
            f = ImageFont.truetype(DIN, size)
            total = max(1.0, f.getlength(big))
            x = (W - total) / 2
            cy = H * self.spec.get("y", 0.52)
            for ch in big:
                adv = f.getlength(ch)
                if ch.strip():
                    L = text_layer(ch, size)
                    letters.append((L, x + adv / 2, cy))
                x += adv
            sm = None
            if small:
                Ls = text_layer(small, int(size * 0.24), tracking=0.08)
                sm = (Ls, W / 2, cy - size * 0.52)
            self._txt = (letters, sm, size)
        return self._txt

    def frame(self, t):
        W, H = self.ctx.W, self.ctx.H
        k = self.k_at(t)
        tk = t - self.bt(k * self.every)
        f, c = self.subject(k)
        z = 1.0 + 0.035 * fx.clamp01(tk / max(1e-3, self.bt((k + 1) * self.every) - self.bt(k * self.every)))
        img = scale_frame(f, z) * (1 - self.spec.get("dim", 0.2))
        self.draw_text(img, t)
        # subject in front of the title, popping slightly on each change
        if c is not None:
            p = 0.94 + 0.06 * fx.spring(tk, 3.2, 0.6)
            cx, cy = W / 2 + (c.cx - W / 2) * z, H / 2 + (c.cy - H / 2) * z
            fx.place(img, c.layer, cx, cy + (1 - p) * H * 0.2, z * p, 0, fx.clamp01(tk / 0.06))
        if tk < 0.1:  # small exposure kick on each cut
            img = img + 0.25 * (1 - tk / 0.1) * (1 - img)
        return img

    def draw_text(self, img, t):
        if not (self.spec.get("big") or self.spec.get("small")):
            return img
        st = self.spec.get("tstyle")
        if st:  # the user's own font / colour / effect
            from . import textfx
            if self._txt is None:
                W, H = self.ctx.W, self.ctx.H
                pos = st.get("pos", "giua")
                cy = H * (self.spec.get("y", 0.52) if pos == "giua" else textfx.POSITIONS.get(pos, 0.5))
                big, small = self.spec.get("big") or "", self.spec.get("small") or ""
                # small line sits above the big one; big letters animate first
                g, c, _ = textfx.build([(small, 0.24, 0.08), (big, 1.0, 0.0)] if small else [(big, 1.0, 0.0)],
                                       st, W, H, self.spec.get("width", 0.8), H * self.spec.get("big_size", 0.42), cy)
                if small.strip() and big.strip() and len(c) == 2:  # play the big line first
                    bigs = [x for x in g if x.line == 1]
                    smalls = [x for x in g if x.line == 0]
                    for k, x in enumerate(bigs):
                        x.gi, x.line = k, 0
                    for k, x in enumerate(smalls):
                        x.gi, x.line = len(bigs) + 1 + k, 1
                    c = c[::-1]
                self._txt = (g, c)
            g, c = self._txt
            out = fx.clamp01((t - (self.length - 0.22)) / 0.22)
            return textfx.draw(img, g, c, t + 0.12, st.get("effect", "nhay"), out)
        # title: letters rise in one after another, the small line follows
        letters, sm, size = self.text()
        t_in = -0.12  # already moving on frame 0
        out = fx.clamp01((t - (self.length - 0.22)) / 0.22)
        for i, (L, x, y) in enumerate(letters):
            di = t - t_in - 0.045 * i
            if di <= 0:
                continue
            e = fx.ease_settle(di / 0.5)
            fx.place(img, L, x, y + (1 - e) * size * 0.45, 1.0 + 0.25 * out, 0, fx.clamp01(di / 0.12) * (1 - out))
        if sm:
            L, x, y = sm
            di = t - t_in - 0.045 * len(letters) - 0.05
            if di > 0:
                e = fx.ease_settle(di / 0.5)
                fx.place(img, L, x, y - (1 - e) * size * 0.12, 1.0, 0, fx.clamp01(di / 0.15) * (1 - out))
        return img

    def motion(self, t):
        return t < 0.7 or (t - self.bt(self.k_at(t) * self.every)) < 0.12

    def events(self):
        ev = [(self.t0 + 0.0, "swoosh", -4)]
        for i in range(1, len(self.shots)):
            ev.append((self.t0 + self.bt(i * self.every) - 0.01, "pop" if i % 2 else "shutter2", -5))
        return ev


# ======================================================================= film roll break
class FilmRollScene(Scene):
    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        self.shots = spec["shots"]
        self._thumbs = None

    def thumbs(self):
        if self._thumbs is None:
            H = self.ctx.H
            th = int(H * 0.46)
            tw = int(th * 16 / 9)
            out = []
            for s in self.shots:
                f = self.ctx.lib.frame(s["src"], float(s.get("in", 0)))
                out.append(cv2.resize(f, (tw, th), interpolation=cv2.INTER_AREA))
            self._thumbs = (out, tw, th)
        return self._thumbs

    def strip(self, t, x_off):
        W, H, u = self.ctx.W, self.ctx.H, self.ctx.unit
        img = np.full((H, W, 3), 0.025, np.float32)
        out, tw, th = self.thumbs()
        sh = int(H * 0.66)  # film strip height
        y0 = (H - sh) // 2
        img[y0:y0 + sh] = (0.05, 0.055, 0.06)
        gap = int(22 * u)
        step = tw + gap
        ty = y0 + (sh - th) // 2
        n = len(out)
        start = int(math.floor(-x_off / step)) - 1
        for j in range(start, start + W // step + 3):
            x = int(x_off + j * step)
            if x + tw < 0 or x > W:
                continue
            fr = out[j % n] * 0.85
            xa, xb = max(0, x), min(W, x + tw)
            img[ty:ty + th, xa:xb] = fr[:, xa - x:xb - x]
        # sprocket holes
        hw, hh = int(14 * u), int(20 * u)
        hs = int(34 * u)
        off = int(x_off) % hs
        for yy in (y0 + int(14 * u), y0 + sh - int(14 * u) - hh):
            for x in range(off - hs, W, hs):
                cv2.rectangle(img, (x, yy), (x + hw, yy + hh), (0.78, 0.8, 0.8), -1, cv2.LINE_AA)
        return img

    def frame(self, t):
        W, H = self.ctx.W, self.ctx.H
        L = self.length
        r = np.random.default_rng(int(t * 240) + 5)
        a, b = 0.22 * L, 0.68 * L
        if t < a:  # projector break: dark flicker, last photo ghosting, horizontal tear lines
            f = self.ctx.lib.frame(self.shots[0]["src"], float(self.shots[0].get("in", 0)))
            img = f * (0.08 + 0.18 * r.random())
            for _ in range(r.integers(4, 14)):
                y = int(r.uniform(0.25, 0.75) * H)
                x0 = int(r.uniform(0, 0.5) * W)
                cv2.line(img, (x0, y), (min(W, x0 + int(r.uniform(0.1, 0.6) * W)), y),
                         (0.8, 0.8, 0.8), 1, cv2.LINE_AA)
            x = int((0.3 + 0.05 * r.normal()) * W)
            cv2.line(img, (x, 0), (x, H), (0.7, 0.7, 0.7), 1, cv2.LINE_AA)
            return img
        if t < b:  # the strip whips past and slows
            q = (t - a) / (b - a)
            _, tw, _ = self.thumbs()
            x_off = -(fx.ease_out_cubic(q) * 5.2 + 0.2) * (tw + 22 * self.ctx.unit)
            img = self.strip(t, x_off)
            jit = r.normal() * 2.5 * self.ctx.unit
            img = scale_frame(img, 1.0 + 0.06 * (1 - q), W / 2, H / 2 + jit)
            if q < 0.12:
                img = img + 0.5 * (1 - q / 0.12) * (1 - img)
            return img
        # double exposure: two trip shots breathe over each other, brightening into the drop
        q = (t - b) / (L - b)
        s1, s2 = self.spec["double"][:2]
        f1 = self.reader(s1["src"]).get(float(s1.get("in", 0)) + (t - b))
        f2 = self.ctx.lib.frame(s2["src"], float(s2.get("in", 0)))
        w = 0.5 + 0.25 * math.sin(q * math.pi * 3)
        img = 1 - (1 - f1 * (1 - w)) * (1 - f2 * w)  # screen blend
        img = scale_frame(img, 1.04 - 0.04 * q)
        return img * (0.75 + 0.25 * q)

    def motion(self, t):
        L = self.length
        return 0.22 * L <= t < 0.68 * L

    def events(self):
        L = self.length
        return [(self.t0 + 0.0, "boom", -8), (self.t0 + 0.22 * L, "whoosh", -2),
                (self.t0 + 0.68 * L, "swoosh", -4), (self.t0 + L - 0.45, "riser", -3)]
