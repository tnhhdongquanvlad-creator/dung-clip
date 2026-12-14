"""User-styled on-screen text: font, colour, decoration and entrance effect.

Every font here has the full Vietnamese set (checked against its cmap). Text is
drawn one glyph at a time (pen positions from the prefix length, so kerning is
kept) so effects can move letters separately. When a project has no text style
the scenes keep their original, approved look (film.BigTitleScene / TitleScene).
"""
import math
import unicodedata

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import fx

S = "/System/Library/Fonts/Supplemental/"
F = "/System/Library/Fonts/"
# id: (label, file, ttc index, PostScript name for the UI preview)
FONTS = {
    "din": ("Đứng cao (phim cũ)", S + "DIN Condensed Bold.ttf", 0, "DINCondensed-Bold"),
    "brush": ("Viết tay cọ (nhảy ảnh)", S + "Brush Script.ttf", 0, "BrushScriptMT"),
    "signpainter": ("Bảng hiệu viết tay", S + "SignPainter.ttc", 1, "SignPainter-HouseScriptSemibold"),
    "snell": ("Viết tay sang", S + "SnellRoundhand.ttc", 2, "SnellRoundhand-Black"),
    "savoye": ("Viết tay mảnh", S + "Savoye LET.ttc", 0, "SavoyeLetPlain"),
    "condensed": ("Đậm gọn", F + "HelveticaNeue.ttc", 9, "HelveticaNeue-CondensedBlack"),
    "avenir": ("Hiện đại", F + "Avenir.ttc", 4, "Avenir-Heavy"),
    "avenirnext": ("Tròn gọn", F + "Avenir Next.ttc", 0, "AvenirNext-Bold"),
    "gill": ("Béo cổ điển", S + "GillSans.ttc", 6, "GillSans-UltraBold"),
    "phosphate": ("Poster", S + "Phosphate.ttc", 1, "Phosphate-Solid"),
    "phosphate-inline": ("Poster rỗng", S + "Phosphate.ttc", 0, "Phosphate-Inline"),
    "marker": ("Bút dạ", F + "MarkerFelt.ttc", 1, "MarkerFelt-Wide"),
    "noteworthy": ("Sổ tay", F + "Noteworthy.ttc", 1, "Noteworthy-Bold"),
    "chalk": ("Phấn bảng", S + "ChalkboardSE.ttc", 2, "ChalkboardSE-Bold"),
    "typewriter": ("Máy chữ", S + "AmericanTypewriter.ttc", 2, "AmericanTypewriter-Bold"),
    "baskerville": ("Có chân nghiêng", S + "Baskerville.ttc", 3, "Baskerville-BoldItalic"),
    "caslon": ("Có chân sang", S + "BigCaslon.ttf", 0, "BigCaslon-Medium"),
    "luminari": ("Cổ tích", S + "Luminari.ttf", 0, "Luminari-Regular"),
}
# id: (label, [top colour, bottom colour])  — one colour = flat
COLORS = {
    "vang": ("Vàng", ["#FFE04D"]),
    "vang-cam": ("Vàng cam", ["#FFD64A", "#FF961C"]),
    "trang": ("Trắng", ["#FFFFFF"]),
    "kem": ("Kem", ["#FFF6E6", "#F0E0C8"]),
    "cam": ("Cam", ["#FF8A2B"]),
    "hong": ("Hồng", ["#FF8FB8"]),
    "do": ("Đỏ", ["#FF4444"]),
    "mint": ("Xanh mint", ["#7CF5C8"]),
    "xanh": ("Xanh trời", ["#6CC8FF"]),
    "hoang-hon": ("Hoàng hôn", ["#FFD36B", "#FF5E7E"]),
    "bien": ("Biển", ["#9CF3FF", "#3F8CFF"]),
    "den": ("Đen", ["#141414"]),
}
EFFECTS = {
    "nhay": "Nảy từng chữ",
    "bat": "Bật lên từng dòng",
    "go": "Gõ chữ",
    "phong": "Phóng to",
    "hien": "Hiện dần",
    "truot": "Trượt vào",
    "lac": "Lắc nảy",
    "song": "Sóng lượn",
}
POSITIONS = {"tren": 0.27, "giua": 0.5, "duoi": 0.76}

# what each style looked like before the user touched anything
DEFAULTS = {
    "phim-cu": {"font": "din", "color": "vang", "effect": "nhay", "outline": False, "shadow": False,
                "glow": False, "size": 1.0, "pos": "giua"},
    "long-canh": {"font": "din", "color": "trang", "effect": "hien", "outline": False, "shadow": False,
                  "glow": False, "size": 1.0, "pos": "giua"},
    "nhay-anh": {"font": "brush", "color": "vang-cam", "effect": "bat", "outline": True, "shadow": True,
                 "glow": False, "size": 1.0, "pos": "tren"},
}


def catalog():
    return {"fonts": [{"id": k, "label": v[0], "css": v[3]} for k, v in FONTS.items()],
            "colors": [{"id": k, "label": v[0], "css": v[1]} for k, v in COLORS.items()],
            "effects": [{"id": k, "label": v} for k, v in EFFECTS.items()],
            "positions": [{"id": "tren", "label": "Trên"}, {"id": "giua", "label": "Giữa"},
                          {"id": "duoi", "label": "Dưới"}],
            "defaults": DEFAULTS}


def resolve(style, st):
    out = dict(DEFAULTS.get(style, DEFAULTS["phim-cu"]))
    out.update({k: v for k, v in (st or {}).items() if v is not None})
    return out


def _hex(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def _colors(st):
    c = st.get("color", "vang")
    if isinstance(c, str) and c.startswith("#"):
        return [_hex(c)]
    return [_hex(x) for x in COLORS.get(c, COLORS["vang"])[1]]


def _font(st, size):
    _, path, idx, _ = FONTS.get(st.get("font"), FONTS["din"])
    return ImageFont.truetype(path, max(4, int(size)), index=idx)


def _lum(rgb):
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


class Glyph:
    __slots__ = ("L", "B", "x", "y", "line", "i", "gi", "size")


def build(lines, st, W, H, width_frac, base_size, cy):
    """lines: [(text, rel_size, tracking)]. Lay the block out centred at (W/2, cy), fitting
    the widest line into width_frac*W. Returns (glyphs, line_centres, block_size)."""
    lines = [(unicodedata.normalize("NFC", t), r, tr) for t, r, tr in lines if t and t.strip()]
    if not lines:
        return [], [], 0
    cols = _colors(st)
    size0 = base_size * float(st.get("size", 1.0))

    def width(t, sz, tr):
        f = _font(st, sz)
        return f.getlength(t) + tr * sz * max(0, len(t) - 1)
    widest = max(width(t, size0 * r, tr) for t, r, tr in lines)
    k = min(1.0, width_frac * W / max(1.0, widest))
    # fill / stroke / shadow / glow look
    light = _lum(cols[0]) > 110
    stroke_rgb = (46, 30, 20) if light else (255, 255, 255)
    glyphs, centres = [], []
    heights = []
    for t, r, tr in lines:
        sz = max(8, int(size0 * r * k))
        f = _font(st, sz)
        asc, desc = f.getmetrics()
        heights.append((sz, f, asc, desc))
    gap = 0.12
    total = sum((a + d) for _, _, a, d in heights) + gap * heights[0][0] * (len(lines) - 1)
    y = cy - total / 2
    gi = 0
    for li, ((t, r, tr), (sz, f, asc, desc)) in enumerate(zip(lines, heights)):
        base_y = y + asc
        lw = f.getlength(t) + tr * sz * max(0, len(t) - 1)
        x0 = W / 2 - lw / 2
        centres.append((W / 2, y + (asc + desc) / 2))
        sw = max(2, int(sz * 0.07)) if st.get("outline") else 0
        pad = int(sz * 0.35) + sw * 2
        # common vertical frame for every glyph of the line (keeps a gradient continuous)
        tops = [f.getbbox(c, anchor="ls")[1] for c in t if c.strip()] or [-asc]
        bots = [f.getbbox(c, anchor="ls")[3] for c in t if c.strip()] or [desc]
        top, bot = min(tops) - sw, max(bots) + sw
        Hd = int(bot - top) + 2 * pad
        by = pad - top  # baseline inside the glyph canvas
        grad = np.linspace(0, 1, Hd)[:, None, None]
        c0 = np.array(cols[0], np.float32)
        c1 = np.array(cols[-1], np.float32)
        for i, ch in enumerate(t):
            if not ch.strip():
                continue
            pen = f.getlength(t[:i]) + tr * sz * i
            l, _, rr, _ = f.getbbox(ch, anchor="ls")
            Wd = int(rr - l) + 2 * pad + 2 * sw
            ox = pad + sw - l
            m = Image.new("L", (Wd, Hd), 0)
            ImageDraw.Draw(m).text((ox, by), ch, font=f, fill=255, anchor="ls")
            rgb = (c0 * (1 - grad) + c1 * grad) * np.ones((1, Wd, 1), np.float32)
            face = Image.fromarray(np.dstack([rgb, np.asarray(m)]).astype(np.uint8), "RGBA")
            im = Image.new("RGBA", (Wd, Hd), (0, 0, 0, 0))
            ms = m
            if sw:
                ms = Image.new("L", (Wd, Hd), 0)
                ImageDraw.Draw(ms).text((ox, by), ch, font=f, fill=255, anchor="ls",
                                        stroke_width=sw, stroke_fill=255)
            if st.get("glow"):
                ga = ms.filter(ImageFilter.GaussianBlur(sz * 0.12)).point(lambda v: min(255, int(v * 1.6)))
                gl = Image.new("RGBA", (Wd, Hd), tuple(int(v) for v in cols[0]) + (0,))
                gl.putalpha(ga)
                im = Image.alpha_composite(im, gl)
            if st.get("shadow"):
                sa = ms.filter(ImageFilter.GaussianBlur(sz * 0.05)).point(lambda v: int(v * 0.6))
                sh = Image.new("RGBA", (Wd, Hd), (0, 0, 0, 0))
                sh.paste((0, 0, 0, 255), (int(sz * 0.03), int(sz * 0.06)), sa)
                im = Image.alpha_composite(im, sh)
            if sw:
                sk = Image.new("RGBA", (Wd, Hd), stroke_rgb + (0,))
                sk.putalpha(ms)
                im = Image.alpha_composite(im, sk)
            # two layers: everything behind the letters (glow, shadow, outline) is drawn for the
            # whole line first, so a neighbour's outline never cuts into a letter
            def layer(pil):
                a = np.asarray(pil).astype(np.float32) / 255.0
                return np.dstack([a[..., 2], a[..., 1], a[..., 0], a[..., 3]]).astype(np.float32)
            g = Glyph()
            g.B = layer(im) if (sw or st.get("glow") or st.get("shadow")) else None
            g.L = layer(face)
            # canvas centre lands where the glyph's own pen box puts it
            g.x = x0 + pen - ox + Wd / 2  # pen origin sits at ox inside the canvas
            g.y = base_y - by + Hd / 2
            g.line, g.i, g.gi, g.size = li, i, gi, sz
            gi += 1
            glyphs.append(g)
        y += asc + desc + gap * heights[0][0]
    return glyphs, centres, max(h[0] for h in heights)


_STILL = {}


def draw(img, glyphs, centres, t, effect, out=0.0, W=None):
    """Composite the text at time t (seconds since the text starts). out: 0..1 exit."""
    if not glyphs or t <= 0:
        return img
    # once the entrance has settled the text no longer changes: composite it once and reuse
    if out <= 0 and effect != "song" and t > duration(glyphs, effect) + 0.6:
        key = (id(glyphs), img.shape, effect)
        if key not in _STILL:
            if len(_STILL) > 6:
                _STILL.clear()
            blk = np.zeros(img.shape, np.float32)
            wht = np.ones(img.shape, np.float32)
            _draw(blk, glyphs, centres, 60.0, effect, 0.0, W)
            _draw(wht, glyphs, centres, 60.0, effect, 0.0, W)
            a = np.clip(1.0 - (wht[..., :1] - blk[..., :1]), 0, 1)
            ys, xs = np.nonzero(a[..., 0] > 0.002)
            if len(ys):
                y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
                _STILL[key] = (y0, y1, x0, x1, blk[y0:y1, x0:x1].copy(), a[y0:y1, x0:x1].copy())
            else:
                _STILL[key] = None
        c = _STILL[key]
        if c is not None:
            y0, y1, x0, x1, pre, a = c
            img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1 - a) + pre
        return img
    return _draw(img, glyphs, centres, t, effect, out, W)


def _draw(img, glyphs, centres, t, effect, out=0.0, W=None):
    W = W or img.shape[1]
    n = len(glyphs)
    bx = sum(c[0] for c in centres) / len(centres)
    by = sum(c[1] for c in centres) / len(centres)
    fade_out = 1 - out
    placed = []
    for g in glyphs:
        x, y, s, r, a = g.x, g.y, 1.0, 0.0, 1.0
        sz = g.size
        if effect == "nhay" or effect == "song":
            di = t - 0.045 * g.gi
            if di <= 0:
                continue
            e = fx.ease_settle(di / 0.5)
            y += (1 - e) * sz * 0.45
            a = fx.clamp01(di / 0.12)
            if effect == "song":
                y += math.sin(2 * math.pi * 1.1 * t - g.gi * 0.55) * sz * 0.045 * fx.clamp01(di / 0.4)
        elif effect == "bat":
            di = t - 0.12 * g.line
            if di <= 0:
                continue
            e = fx.spring(di, 1.6, 0.95) * 0.35 + fx.spring(di, 3.0, 0.5) * 0.65
            s = 0.4 + 0.6 * e
            r = -5 + (1 - min(1.0, e)) * -10
            cx, cy = centres[g.line]
            dx, dy = (x - cx) * s, (y - cy) * s
            rr = math.radians(r)
            x = cx + dx * math.cos(rr) + dy * math.sin(rr)
            y = cy - dx * math.sin(rr) + dy * math.cos(rr)
            a = fx.clamp01(di / 0.08)
        elif effect == "go":
            di = t - 0.07 * g.gi
            if di <= 0:
                continue
            s = 1 + 0.25 * (1 - fx.clamp01(di / 0.08))
        elif effect == "phong":
            e = fx.ease_out_back(fx.clamp01(t / 0.45), 1.6)
            s = 0.3 + 0.7 * e
            x, y = bx + (x - bx) * s, by + (y - by) * s
            a = fx.clamp01(t / 0.1)
        elif effect == "hien":
            di = t - 0.03 * g.gi
            if di <= 0:
                continue
            e = fx.ease_out_cubic(fx.clamp01(di / 0.6))
            s = 1.12 - 0.12 * e
            y += (1 - e) * sz * 0.08
            a = e
        elif effect == "truot":
            di = t - 0.1 * g.line
            if di <= 0:
                continue
            e = fx.ease_out_expo(fx.clamp01(di / 0.55))
            x += (1 - e) * W * 0.6 * (-1 if g.line % 2 == 0 else 1)
            a = fx.clamp01(di / 0.15)
        elif effect == "lac":
            di = t - 0.04 * g.gi
            if di <= 0:
                continue
            e = fx.spring(di, 3.0, 0.45)
            s = max(0.0, e)
            r = (1 - e) * 25 * (1 if g.gi % 2 else -1)
        if out > 0:
            s *= 1 + 0.25 * out
        placed.append((g, x, y, s, r, a * fade_out))
    for g, x, y, s, r, a in placed:
        if g.B is not None:
            fx.place(img, g.B, x, y, s, r, a)
    for g, x, y, s, r, a in placed:
        fx.place(img, g.L, x, y, s, r, a)
    return img


def duration(glyphs, effect):
    """Seconds until the entrance has settled (for previews)."""
    n = len(glyphs)
    lines = 1 + max((g.line for g in glyphs), default=0)
    return {"nhay": 0.045 * n + 0.5, "song": 0.045 * n + 0.5, "bat": 0.12 * lines + 0.8,
            "go": 0.07 * n + 0.1, "phong": 0.5, "hien": 0.03 * n + 0.6,
            "truot": 0.1 * lines + 0.6, "lac": 0.04 * n + 0.8}.get(effect, 1.0)
