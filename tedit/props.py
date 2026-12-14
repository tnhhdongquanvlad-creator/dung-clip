"""Procedural props: compact digital camera body, styled titles."""
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

SCRIPT_FONT = "/System/Library/Fonts/Supplemental/Brush Script.ttf"  # full Vietnamese set
FALLBACK_FONTS = ["/System/Library/Fonts/Noteworthy.ttc", "/System/Library/Fonts/Avenir Next.ttc"]


def has_glyphs(font_path, text):
    """True if every character renders as a real glyph (not the .notdef box)."""
    f = ImageFont.truetype(font_path, 48)
    tofu = f.getmask("\uffff").getbbox()
    return all(c.isspace() or f.getmask(c).getbbox() not in (tofu, None) for c in text)


def pick_font(font_path, text):
    for p in [font_path] + FALLBACK_FONTS:
        if has_glyphs(p, text):
            return p
    return font_path
SANS_FONT = "/System/Library/Fonts/Avenir Next.ttc"


def _pil_to_layer(img):
    a = np.asarray(img).astype(np.float32) / 255.0  # RGBA
    return np.dstack([a[..., 2], a[..., 1], a[..., 0], a[..., 3]]).astype(np.float32)


def draw_camera(width, portrait=False):
    """Back of a champagne-silver compact camera.

    Returns (layer BGRA float, screen_rect (x0, y0, x1, y1) in layer pixels).
    Drawn at 2x and downsampled for clean edges.
    """
    S = 2
    if portrait:
        w, h = width, int(width * 1.42)
    else:
        w, h = width, int(width * 0.66)
    W, H = w * S, h * S
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = int(min(W, H) * 0.07)

    # body with vertical gradient
    body = Image.new("RGBA", (W, H))
    grad = np.linspace(0, 1, H)[:, None]
    top, bot = np.array([236, 232, 224]), np.array([182, 176, 166])
    col = (top * (1 - grad) + bot * grad)
    arr = np.zeros((H, W, 4), np.uint8)
    arr[..., :3] = col[:, None, :].astype(np.uint8)
    arr[..., 3] = 255
    body = Image.fromarray(arr, "RGBA")
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, W - 1, H - 1], r, fill=255)
    img.paste(body, (0, 0), mask)
    d.rounded_rectangle([1, 1, W - 2, H - 2], r, outline=(120, 114, 104, 255), width=3 * S)
    d.rounded_rectangle([5 * S, 5 * S, W - 5 * S, H - 5 * S], r - 4 * S,
                        outline=(250, 248, 242, 160), width=2 * S)

    # screen
    if portrait:
        sx0, sy0 = int(W * 0.08), int(H * 0.06)
        sx1, sy1 = int(W * 0.92), int(H * 0.06 + (W * 0.84) * 4 / 3)
        ctrl_cx, ctrl_cy = W * 0.5, (sy1 + H) / 2
    else:
        sx0, sy0 = int(W * 0.05), int(H * 0.08)
        sy1 = int(H * 0.92)
        sx1 = int(sx0 + (sy1 - sy0) * 4 / 3)
        ctrl_cx, ctrl_cy = (sx1 + W) / 2, H * 0.55
    bz = int(min(W, H) * 0.025)
    d.rounded_rectangle([sx0 - bz, sy0 - bz, sx1 + bz, sy1 + bz], bz * 2, fill=(28, 28, 30, 255))
    d.rectangle([sx0, sy0, sx1, sy1], fill=(8, 8, 10, 255))

    # control dial
    rad = min(W - sx1 if not portrait else W, H - sy1 if portrait else H) * (0.28 if not portrait else 0.22)
    rad = min(rad, min(W, H) * 0.16)
    cx, cy = ctrl_cx, ctrl_cy
    d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=(210, 205, 196, 255),
              outline=(110, 104, 96, 255), width=2 * S)
    d.ellipse([cx - rad * 0.78, cy - rad * 0.78, cx + rad * 0.78, cy + rad * 0.78],
              outline=(150, 144, 134, 255), width=S)
    d.ellipse([cx - rad * 0.36, cy - rad * 0.36, cx + rad * 0.36, cy + rad * 0.36],
              fill=(226, 222, 214, 255), outline=(120, 114, 104, 255), width=2 * S)
    for ang in range(4):
        v = np.array([[0, -1], [1, 0], [0, 1], [-1, 0]][ang]) * rad * 0.58
        q = rad * 0.08
        d.ellipse([cx + v[0] - q, cy + v[1] - q, cx + v[0] + q, cy + v[1] + q], fill=(70, 70, 74, 255))
    # small buttons
    bw, bh = rad * 0.55, rad * 0.26
    spots = ([(cx - rad * 0.9, cy - rad * 1.55), (cx + rad * 0.35, cy - rad * 1.55),
              (cx - rad * 0.9, cy + rad * 1.3), (cx + rad * 0.35, cy + rad * 1.3)] if not portrait else
             [(cx - rad * 2.1, cy - rad * 0.5), (cx - rad * 2.1, cy + rad * 0.3),
              (cx + rad * 1.55, cy - rad * 0.5), (cx + rad * 1.55, cy + rad * 0.3)])
    for i, (bx, by) in enumerate(spots):
        d.rounded_rectangle([bx, by, bx + bw, by + bh], bh / 2, fill=(196, 190, 180, 255),
                            outline=(110, 104, 96, 255), width=S)
        if i == 0:
            d.ellipse([bx + bw * 0.38, by + bh * 0.25, bx + bw * 0.62, by + bh * 0.75],
                      fill=(214, 48, 49, 255))
    # tiny status LED
    d.ellipse([W * 0.93 - 4 * S, H * 0.05, W * 0.93 + 4 * S, H * 0.05 + 8 * S], fill=(80, 200, 90, 255))

    img = img.resize((w, h), Image.LANCZOS)
    rect = (sx0 // S, sy0 // S, sx1 // S, sy1 // S)
    return _pil_to_layer(img), rect


def render_title(lines, height_px, font=SCRIPT_FONT, fill=((255, 214, 74), (255, 150, 28)),
                 stroke=(46, 30, 20), stroke_w=0.07, shadow=True, line_gap=0.82, align="center",
                 second_fill=((255, 248, 236), (240, 226, 206))):
    """Big brush-script title, one layer per line so lines can animate separately.

    Returns list of (layer BGRA float, (x_center_offset, y_center_offset)) relative to block center.
    """
    out = []
    layers = []
    for i, text in enumerate(lines):
        size = int(height_px)
        f = ImageFont.truetype(pick_font(font, text), size)
        sw = max(2, int(size * stroke_w))
        bbox = f.getbbox(text, stroke_width=sw)
        tw, th = bbox[2] - bbox[0] + sw * 4, bbox[3] - bbox[1] + sw * 4
        pad = int(size * 0.25)
        Wd, Hd = tw + pad * 2, th + pad * 2
        ox, oy = pad - bbox[0] + sw * 2, pad - bbox[1] + sw * 2
        # text mask
        m = Image.new("L", (Wd, Hd), 0)
        ImageDraw.Draw(m).text((ox, oy), text, font=f, fill=255)
        ms = Image.new("L", (Wd, Hd), 0)
        ImageDraw.Draw(ms).text((ox, oy), text, font=f, fill=255, stroke_width=sw, stroke_fill=255)
        # gradient fill
        g0, g1 = fill if i == 0 else second_fill
        grad = np.linspace(0, 1, Hd)[:, None, None]
        rgb = (np.array(g0) * (1 - grad) + np.array(g1) * grad) * np.ones((1, Wd, 1))
        face = np.dstack([rgb, np.asarray(m)]).astype(np.uint8)
        strk = np.zeros((Hd, Wd, 4), np.uint8)
        strk[..., :3] = stroke
        strk[..., 3] = np.asarray(ms)
        im = Image.alpha_composite(Image.fromarray(strk, "RGBA"), Image.fromarray(face, "RGBA"))
        if shadow:
            sh = Image.new("RGBA", (Wd, Hd), (0, 0, 0, 0))
            sa = ms.filter(ImageFilter.GaussianBlur(size * 0.05))
            sh.putalpha(sa.point(lambda v: int(v * 0.55)))
            base = Image.new("RGBA", (Wd, Hd), (0, 0, 0, 0))
            base.paste(sh, (int(size * 0.03), int(size * 0.06)), sh)
            im = Image.alpha_composite(base, im)
        layers.append(_pil_to_layer(im))
    total = sum(l.shape[0] for l in layers) * line_gap
    y = -total / 2
    for i, l in enumerate(layers):
        h = l.shape[0] * line_gap
        dx = (-0.12 if i == 0 else 0.14) * l.shape[1] if len(layers) > 1 and align == "stagger" else 0
        out.append((l, (dx, y + h / 2)))
        y += h
    return out
