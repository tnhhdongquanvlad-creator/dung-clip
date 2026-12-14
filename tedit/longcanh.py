"""Style "Chữ lồng cảnh" (reference: a cinematic Ngũ Hành Sơn reel the user shared, 2026-12-14).

Rebuilt from our own code, no assets of the reference:
- MaskTitleScene: big condensed words are windows onto a shot (dark, blurred world outside);
  letters light up one by one (white-hot, then the footage), a small letter-spaced line fades
  in under them, then the camera flies THROUGH a letter into the shot.
- carry (transition): the next shot's subject/object drops in over the current shot first,
  then the world behind it cuts to its own shot (the object stays put).
- echo (transition): hard cut, the subject slides in with ghost copies trailing behind it,
  thin white outline, then hands over to the live shot.
- CardsScene: arch-shaped "doorway" cards with a thin white border slide up one per beat and
  stack over a playing background; a person on a card steps out of the arch.
- EndCardScene: long scenic hold, small letter-spaced caption, fade to black.
Works for 9:16 and 16:9 (layouts are computed from the canvas).
"""
import math

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import fx
from .scenes import ClipScene, Scene, scale_frame, styled

DIN = "/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf"
CAPTION = ("/System/Library/Fonts/Avenir Next.ttc", 5)  # Avenir Next Medium (Vietnamese OK)


def _font(path, size, index=0):
    return ImageFont.truetype(path, max(4, int(size)), index=index)


def _tracked_mask(s, font, tracking_px=0):
    """Alpha (h, w) float of one line, glyph by glyph (keeps kerning via prefix lengths)."""
    asc, desc = font.getmetrics()
    pad = int(font.size * 0.35)
    w = int(font.getlength(s) + tracking_px * max(0, len(s) - 1)) + 2 * pad
    h = asc + desc + 2 * pad
    im = Image.new("L", (max(1, w), max(1, h)), 0)
    d = ImageDraw.Draw(im)
    x = pad
    for i, ch in enumerate(s):
        d.text((pad + font.getlength(s[:i]) + tracking_px * i, pad), ch, font=font, fill=255)
    a = np.asarray(im, np.float32) / 255
    ys, xs = np.where(a > 0.01)
    if len(xs) == 0:
        return a[:1, :1] * 0
    return a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


# ======================================================================= title layout
def title_layout(text, W, H, font_path=DIN, font_index=0, size_k=1.0):
    """Split the user's words into lines and size them for the canvas.
    Returns (letters, block_box, size): letters = [(alpha crop, x0, y0)] in reading order."""
    words = text.split()
    if not words:
        return [], None, 0
    portrait = H > W
    if portrait:
        if len(words) <= 4:
            lines = words
        else:  # balance into 3 lines
            n = math.ceil(len(words) / 3)
            lines = [" ".join(words[i:i + n]) for i in range(0, len(words), n)]
        max_w, max_h, cy = 0.80 * W, 0.56 * H, 0.42 * H
    else:
        lines = [" ".join(words)]
        max_w, max_h, cy = 0.84 * W, 0.62 * H, 0.46 * H
    probe = _font(font_path, 200, font_index)
    asc, desc = probe.getmetrics()

    def fit(lines):
        wmax = max(probe.getlength(L) for L in lines)
        lh = asc * 0.98
        hmax = lh * len(lines)
        return 200 * min(max_w / wmax, max_h / hmax)
    size = fit(lines)
    if not portrait and len(words) > 1:  # landscape: two lines if that makes the words bigger
        k = math.ceil(len(words) / 2)
        two = [" ".join(words[:k]), " ".join(words[k:])]
        if fit(two) > size * 1.25:
            lines, size = two, fit(two)
    size *= size_k
    f = _font(font_path, size, font_index)
    asc, desc = f.getmetrics()
    lh = asc * 0.98
    total_h = lh * len(lines)
    letters = []
    bx0, by0, bx1, by1 = W, H, 0, 0
    for li, L in enumerate(lines):
        lw = f.getlength(L)
        x_start = (W - lw) / 2
        y_top = cy - total_h / 2 + li * lh
        for i, ch in enumerate(L):
            if ch.isspace():
                continue
            # draw each glyph on its own small canvas, positioned by the prefix length
            gx = x_start + f.getlength(L[:i])
            l, t, r, b = f.getbbox(ch)
            pad = int(size * 0.1)
            im = Image.new("L", (int(r - l) + 2 * pad, int(b - t) + 2 * pad), 0)
            ImageDraw.Draw(im).text((pad - l, pad - t), ch, font=f, fill=255)
            a = np.asarray(im, np.float32) / 255
            x0, y0 = int(round(gx + l - pad)), int(round(y_top + t - pad))
            letters.append((a, x0, y0))
            bx0, by0 = min(bx0, x0), min(by0, y0)
            bx1, by1 = max(bx1, x0 + a.shape[1]), max(by1, y0 + a.shape[0])
    return letters, (bx0, by0, bx1, by1), size


def _paste_alpha(dst, a, x0, y0, k=1.0):
    H, W = dst.shape
    h, w = a.shape
    xa, ya = max(0, x0), max(0, y0)
    xb, yb = min(W, x0 + w), min(H, y0 + h)
    if xb <= xa or yb <= ya:
        return
    sub = a[ya - y0:yb - y0, xa - x0:xb - x0] * k
    np.maximum(dst[ya:yb, xa:xb], sub, out=dst[ya:yb, xa:xb])


# ======================================================================= mask title
class MaskTitleScene(Scene):
    """spec: src, in (the shot inside the letters), beats, text, sub, zoom_beats, tstyle."""

    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        self.src = spec["src"]
        self.t_in = float(spec.get("in", 0))
        self.zoom_beats = float(spec.get("zoom_beats", 1.0))
        self._lay = None

    def src_time(self, t):
        return max(0.0, self.t_in + max(0.0, t - self.lead) * float(self.spec.get("speed", 1.0)))

    def layout(self):
        if self._lay is None:
            W, H = self.ctx.W, self.ctx.H
            st = self.spec.get("tstyle") or {}
            fpath, fidx = DIN, 0
            if st.get("font") and st.get("font") != "din":
                from .textfx import FONTS
                if st["font"] in FONTS:
                    _, fpath, fidx, _ = FONTS[st["font"]]
            letters, box, size = title_layout(self.spec.get("text", "") or "", W, H, fpath, fidx,
                                              float(st.get("size", 1.0) or 1.0))
            full = np.zeros((H, W), np.float32)
            for a, x0, y0 in letters:
                _paste_alpha(full, a, x0, y0)
            sub = None
            if letters and (self.spec.get("sub") or "").strip():
                sf = _font(CAPTION[0], max(12, size * 0.085), CAPTION[1])
                sa = _tracked_mask(self.spec["sub"].strip(), sf, sf.size * 0.55)
                sub = (sa, int((W - sa.shape[1]) / 2), int(box[3] + size * 0.10))
            focus = None
            if letters:  # a point deep inside a stroke, close to the frame centre
                d = cv2.distanceTransform((full > 0.5).astype(np.uint8), cv2.DIST_L2, 5)
                yy, xx = np.mgrid[0:H, 0:W]
                dc = np.hypot(xx - W / 2, yy - H / 2) / math.hypot(W, H)
                score = d * (1 - 1.4 * dc)
                fy, fx_ = np.unravel_index(np.argmax(score), score.shape)
                r = max(2.0, float(d[fy, fx_]))
                far = max(math.hypot(fx_ - x, fy - y) for x, y in ((0, 0), (W, 0), (0, H), (W, H)))
                focus = (float(fx_), float(fy), 1.25 * far / r)
            self._lay = (letters, full, sub, focus)
        return self._lay

    def frame(self, t):
        W, H = self.ctx.W, self.ctx.H
        u = self.ctx.unit
        fill = self.reader(self.src).get(self.src_time(t))
        if self.spec.get("bright"):
            fill = np.power(np.clip(fill, 0, 1), 1.0 / (1.0 + float(self.spec["bright"])))
        letters, full, sub, focus = self.layout()
        zs, ze = self.bt(self.beats - self.zoom_beats), self.bt(self.beats)
        if not letters:  # no words (yet): the shot rises out of the dark
            k = fx.ease_in_out_cubic(fx.clamp01(t / max(1e-3, ze)))
            return fill * (0.2 + 0.8 * k)
        if t >= ze:
            return fill.copy()
        world = cv2.GaussianBlur(fill, (0, 0), 7 * u) * 0.2
        # inside the letters the shot glows: midtones lifted hard, highlights kept
        inside = 1.0 - np.power(np.clip(1.0 - fill, 0, 1), 2.1)
        if t < zs:
            # letters light up one by one: white-hot first, then the footage shows through
            reveal_end = max(0.35, 0.5 * zs)
            n = len(letters)
            step = min(0.09, reveal_end / max(1, n))
            m = np.zeros((H, W), np.float32)
            hot = np.zeros((H, W), np.float32)
            for i, (a, x0, y0) in enumerate(letters):
                dt = t - (0.04 + i * step)
                if dt <= 0:
                    continue
                k = fx.clamp01(dt / 0.07)
                rise = int((1 - fx.ease_out_cubic(fx.clamp01(dt / 0.18))) * 10 * u)
                _paste_alpha(m, a, x0, y0 + rise, k)
                h = math.exp(-dt / 0.16)
                if h > 0.02:
                    _paste_alpha(hot, a, x0, y0 + rise, k * h)
            img = fx.blend_mask(world, inside, m)
            img = img + hot[..., None] * (1.0 - img)
            if sub is not None:
                sa, sx, sy = sub
                st0 = 0.55 * zs
                k = fx.ease_out_cubic(fx.clamp01((t - st0) / 0.45))
                if k > 0:
                    sm = np.zeros((H, W), np.float32)
                    _paste_alpha(sm, sa, sx, sy + int((1 - k) * 8 * u), k * 0.95)
                    img = img + sm[..., None] * (1.0 - img)
            return img
        # fly through a letter
        q = fx.ease_in_cubic((t - zs) / max(1e-3, ze - zs))
        fx_, fy, smax = focus
        s = math.exp(q * math.log(smax))
        M = np.float32([[s, 0, fx_ - s * fx_], [0, s, fy - s * fy]])
        m = cv2.warpAffine(full, M, (W, H), flags=cv2.INTER_LINEAR, borderValue=0)
        img = fx.blend_mask(world * (1 - 0.6 * q), inside * (1 - 0.15 * q) + fill * 0.15 * q, m)
        if sub is not None and q < 0.3:
            sa, sx, sy = sub
            sm = np.zeros((H, W), np.float32)
            _paste_alpha(sm, sa, sx, sy, 0.95 * (1 - q / 0.3))
            sm = cv2.warpAffine(sm, M, (W, H), borderValue=0)
            img = img + sm[..., None] * (1.0 - img)
        return img

    def motion(self, t):
        return t >= self.bt(self.beats - self.zoom_beats) - 0.02

    def events(self):
        ev = [(self.t0 + 0.02, "swoosh", -6)]
        if (self.spec.get("text") or "").strip():
            ze = self.t0 + self.bt(self.beats)
            zs = self.t0 + self.bt(self.beats - self.zoom_beats)
            ev += [(max(self.t0 + 0.3, ze - 1.75), "riser", -4), (zs, "whoosh", 0), (ze, "pop_tiny", -2)]
        return ev


# ======================================================================= transitions
def carry_window(spec, ctx):
    lead = float(spec.get("beats_before", 0.5)) * ctx.grid.period
    return "carry", lead + 0.12, lead


def _cut_on_canvas(B, ctx, outline):
    """B's subject at B's first beat, mapped through B's push-in zoom."""
    W, H = ctx.W, ctx.H
    c = B.cut(B.src, B.src_time(B.lead), B.tr.get("box"))
    a = c.layer[..., 3]
    frac = float(a.sum()) / (W * H)
    if frac < 0.004 or frac > 0.5:
        return None
    L, _ = styled(c.layer, ctx, outline, 1.0 if outline else 0, shadow=bool(outline))
    z0, z1 = getattr(B, "zoom", [1.0, 1.0])
    z = fx.lerp(z0, z1, fx.clamp01(B.lead / max(1e-3, B.length)))
    return L, W / 2 + (c.cx - W / 2) * z, H / 2 + (c.cy - H / 2) * z, z, c


def carry_tr(tl, A, B, fa, tb):
    """The next shot's subject drops in over A, lands exactly where it sits in B, then B cuts in."""
    ctx = tl.ctx
    W, H = ctx.W, ctx.H
    if not hasattr(B, "_carry"):
        r = _cut_on_canvas(B, ctx, int(B.tr.get("outline", 0)))
        B._carry = r[:4] if r else None
    lead = B.lead
    if B._carry is None:  # nothing liftable: plain zoom through
        from .scenes import transition
        return transition("zoom", fa, B.frame(tb), tb / max(1e-3, B.tr_dur), ctx, B.tr, B.tr_dur)
    L, cx, cy, z = B._carry
    frm = B.tr.get("from", "top")
    if tb < lead:
        e = fx.ease_out_back(fx.clamp01(tb / (0.85 * lead)), 1.3)
        off = 1 - e
        dx = {"left": -W * 0.9, "right": W * 0.9}.get(frm, 0) * off
        dy = {"top": -H * 0.9, "bottom": H * 0.9}.get(frm, 0) * off
        img = fa.copy()
        fx.place(img, L, cx + dx, cy + dy, z, (8 if frm in ("top", "left") else -8) * off)
        return img
    img = B.frame(tb)
    fx.place(img, L, cx, cy, z, 0, 1 - fx.clamp01((tb - lead) / 0.12))
    return img


def echo_tr(tl, A, B, fa, tb):
    """Hard cut; B's subject slides in with ghost copies trailing, thin white outline."""
    ctx = tl.ctx
    W, H = ctx.W, ctx.H
    u = ctx.unit
    d = B.tr_dur
    if not hasattr(B, "_echo"):
        r = _cut_on_canvas(B, ctx, max(3, int(B.tr.get("outline", 4))))
        if r is None:
            B._echo = None
        else:
            L, cx, cy, z, c = r
            bg = B.frame(0.0)
            # hide the real subject in the frozen frame while its copy slides in
            m = np.zeros((H, W), np.float32)
            _paste_alpha(m, c.layer[..., 3], c.x, c.y)
            Mz = cv2.getRotationMatrix2D((W / 2, H / 2), 0, z)
            m = cv2.warpAffine(m, Mz, (W, H), borderMode=cv2.BORDER_CONSTANT, borderValue=0)
            m = cv2.dilate((m > 0.2).astype(np.uint8), np.ones((int(15 * u) | 1,) * 2, np.uint8))
            q = 4
            small = cv2.resize((np.clip(bg, 0, 1) * 255).astype(np.uint8), (W // q, H // q))
            ms = cv2.resize(m, (W // q, H // q), interpolation=cv2.INTER_NEAREST)
            inp = cv2.inpaint(small, ms, 5, cv2.INPAINT_TELEA)
            inp = cv2.resize(inp, (W, H), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255
            mm = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 6 * u)[..., None]
            clean = bg * (1 - mm) + inp * mm
            ghost = L.copy()
            ghost[..., :3] = ghost[..., :3] * 0.45 + 0.55
            B._echo = (L, ghost, cx, cy, z, clean)
    if B._echo is None:
        from .scenes import transition
        return transition("flash", fa, B.frame(tb), tb / max(1e-3, d), ctx, B.tr, d)
    L, ghost, cx, cy, z, clean = B._echo
    sgn = -1 if B.tr.get("dir", "left") == "left" else 1
    slide = 0.3

    def xat(tt):
        return cx + sgn * W * 0.6 * (1 - fx.ease_out_cubic(fx.clamp01(tt / slide)))
    if tb < slide + 0.1:
        img = clean.copy()
    else:  # hand over to the live shot
        k = fx.clamp01((tb - slide - 0.1) / (d - slide - 0.1))
        img = clean * (1 - k) + B.frame(tb) * k
    fade = 1 - fx.clamp01((tb - (d - 0.12)) / 0.12)
    for g in (4, 3, 2, 1):
        tt = tb - g * 0.045
        if tt <= 0:
            continue
        op = 0.5 * (1 - g / 5) * (1 - fx.clamp01(tb / (slide + 0.08)))
        if op > 0.01:
            fx.place(img, ghost, xat(tt), cy, z, 0, op)
    fx.place(img, L, xat(tb), cy, z * (1 + 0.04 * fx.spring(max(0.0, tb - slide), 3.0, 0.5)), 0, fade)
    if tb < 0.08:
        img = img + 0.25 * (1 - tb / 0.08) * (1 - img)
    return img


# ======================================================================= cards
def _arch_mask(w, h, r_top, r_bot):
    S = 2
    m = Image.new("L", (w * S, h * S), 0)
    d = ImageDraw.Draw(m)
    R, rb = int(r_top * S), int(r_bot * S)
    d.rounded_rectangle([0, R, w * S - 1, h * S - 1], radius=rb, fill=255)
    d.rectangle([0, R, w * S - 1, h * S - 1 - rb], fill=255)
    d.rounded_rectangle([0, 0, w * S - 1, 2 * R + rb], radius=R, fill=255)
    return np.asarray(m.resize((w, h), Image.LANCZOS), np.float32) / 255


def _over(dst, L, x0, y0):
    """Straight-alpha BGRA over BGRA, in place (clipped)."""
    H, W = dst.shape[:2]
    h, w = L.shape[:2]
    xa, ya, xb, yb = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if xb <= xa or yb <= ya:
        return dst
    s = L[ya - y0:yb - y0, xa - x0:xb - x0]
    d = dst[ya:yb, xa:xb]
    sa, da = s[..., 3:4], d[..., 3:4]
    na = sa + da * (1 - sa)
    rgb = (s[..., :3] * sa + d[..., :3] * da * (1 - sa)) / np.maximum(na, 1e-6)
    dst[ya:yb, xa:xb] = np.concatenate([rgb, na], axis=2)
    return dst


class CardsScene(Scene):
    """spec: src, in (background), shots [{src, in, box}], every (beats), start (beat)."""
    motion_blur = False

    def __init__(self, spec, ctx):
        super().__init__(spec, ctx)
        self.src = spec["src"]
        self.t_in = float(spec.get("in", 0))
        self.shots = spec.get("shots") or []
        self.every = float(spec.get("every", 1))
        self.start = float(spec.get("start", 0.25))
        W, H = ctx.W, ctx.H
        if H > W:
            self.cw, self.ch = int(0.62 * W), int(0.58 * H)
            xs, ys = [0.40, 0.60, 0.44, 0.57, 0.5], [0.62, 0.60, 0.64, 0.61, 0.62]
        else:
            self.cw, self.ch = int(0.30 * W), int(0.80 * H)
            xs, ys = [0.26, 0.74, 0.42, 0.58, 0.5], [0.56, 0.55, 0.57, 0.55, 0.56]
        self.pos = [(xs[i % 5] * W, ys[i % 5] * H) for i in range(len(self.shots))]
        self.rot = [[-3, 2.5, -1.5, 3, -2][i % 5] for i in range(len(self.shots))]
        self._cards = {}

    def src_time(self, t):
        return max(0.0, self.t_in + max(0.0, t - self.lead))

    def card(self, i):
        if i not in self._cards:
            ctx = self.ctx
            W, H, u = ctx.W, ctx.H, ctx.unit
            sh = self.shots[i]
            f = ctx.lib.frame(sh["src"], float(sh.get("in", 0)))
            if sh.get("bright"):
                f = np.power(np.clip(f, 0, 1), 1.0 / (1.0 + float(sh["bright"])))
            cw, ch = self.cw, self.ch
            k = max(cw / W, ch / H) * 1.02
            vw, vh = cw / k, ch / k
            box = sh.get("box")
            fcx = (box[0] + box[2]) / 2 * W if box else W / 2
            fcy = (box[1] + box[3]) / 2 * H if box else H / 2
            x0 = min(max(0.0, fcx - vw / 2), W - vw)
            y0 = min(max(0.0, fcy - vh * 0.45), H - vh)
            M = np.float32([[k, 0, -x0 * k], [0, k, -y0 * k]])
            content = cv2.warpAffine(f, M, (cw, ch), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REFLECT)
            a = _arch_mask(cw, ch, cw / 2, 0.05 * cw)
            border = max(2, int(3 * u))
            inner = cv2.erode(a, np.ones((2 * border + 1, 2 * border + 1), np.uint8))
            rgb = content * inner[..., None] + (1 - inner[..., None]) * 0.96
            P = int(0.12 * cw)
            base = np.zeros((ch + 2 * P, cw + 2 * P, 4), np.float32)
            base[P:P + ch, P:P + cw, :3] = rgb
            base[P:P + ch, P:P + cw, 3] = a
            plain, _ = fx.shadow(base, 0, int(10 * u), int(16 * u), 0.42)
            pop = None
            if box:  # the person steps out of the arch
                c = self.cut(sh["src"], float(sh.get("in", 0)), box)
                lay = cv2.warpAffine(c.layer, np.float32([[k, 0, 0], [0, k, 0]]),
                                     (max(1, int(c.layer.shape[1] * k)), max(1, int(c.layer.shape[0] * k))),
                                     flags=cv2.INTER_AREA)
                lay, pd = fx.outline(lay, max(2, int(3 * u)))
                px, py = (c.x - x0) * k + P - pd, (c.y - y0) * k + P - pd
                with_p = _over(base.copy(), lay, int(round(px)), int(round(py)))
                pop, _ = fx.shadow(with_p, 0, int(10 * u), int(16 * u), 0.42)
            self._cards[i] = (plain, pop)
        return self._cards[i]

    def t_card(self, i):
        return self.bt(self.start + i * self.every) - 0.05

    def frame(self, t):
        W, H = self.ctx.W, self.ctx.H
        img = self.reader(self.src).get(self.src_time(t))
        img = scale_frame(img, fx.lerp(1.0, 1.05, fx.clamp01(t / max(1e-3, self.length)))) * 0.86
        for i in range(len(self.shots)):
            dt = t - self.t_card(i)
            if dt < 0:
                continue
            plain, pop = self.card(i)
            e = fx.spring(dt, 2.6, 0.72)
            x, y = self.pos[i]
            rot = self.rot[i] + (1 - e) * (7 if i % 2 else -7)
            lay = pop if (pop is not None and dt > 0.14) else plain
            sc = 1.0 + (0.035 * fx.spring(dt - 0.14, 3.2, 0.5) if (pop is not None and dt > 0.14) else 0)
            fx.place(img, lay, x, y + (1 - e) * H * 0.85, sc, rot)
        return img

    def motion(self, t):
        return any(0 <= t - self.t_card(i) < 0.4 for i in range(len(self.shots)))

    def events(self):
        ev = []
        for i, sh in enumerate(self.shots):
            ta = self.t0 + self.t_card(i)
            ev.append((ta, "swoosh" if i % 2 == 0 else "swipe", -3))
            if sh.get("box"):
                ev.append((ta + 0.14, "pop", -5))
        return ev


# ======================================================================= ending
class EndCardScene(ClipScene):
    """Long scenic hold, small letter-spaced caption, fade to black."""

    def __init__(self, spec, ctx):
        spec = dict(spec)
        spec.setdefault("zoom", [1.0, 1.06])
        super().__init__(spec, ctx)
        self._cap = None

    def frame(self, t):
        W, H = self.ctx.W, self.ctx.H
        u = self.ctx.unit
        img = self.base(t)
        cap = (self.spec.get("caption") or "").strip()
        if cap:
            if self._cap is None:
                f = _font(CAPTION[0], 0.026 * max(W, H) * (0.8 if W > H else 1.0), CAPTION[1])
                self._cap = _tracked_mask(cap, f, f.size * 0.12)
            a = self._cap
            ts = self.bt(float(self.spec.get("cap_beat", 1.0)))
            k = fx.ease_out_cubic(fx.clamp01((t - ts) / 0.7))
            if k > 0:
                m = np.zeros((H, W), np.float32)
                y = int(H * (0.86 if H > W else 0.84)) + int((1 - k) * 10 * u)
                _paste_alpha(m, a, int((W - a.shape[1]) / 2), y, 0.92 * k)
                img = img + m[..., None] * (1.0 - img)
        fo = float(self.spec.get("fade", 0.8))
        k = fx.clamp01((t - (self.length - fo)) / fo)
        return img * (1 - fx.ease_in_out_cubic(k))

    def events(self):
        return []
