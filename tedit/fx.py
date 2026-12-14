"""Low-level image ops: easing, alpha compositing, transforms, outlines, masks.

Convention: canvas = float32 BGR in [0,1], shape (H, W, 3).
Layers = float32 BGRA in [0,1] (straight alpha) — converted to premultiplied when placed.
"""
import math
import cv2
import numpy as np


# ---------------------------------------------------------------- easing
def clamp01(x):
    return max(0.0, min(1.0, float(x)))


def ease_out_cubic(x):
    x = clamp01(x)
    return 1 - (1 - x) ** 3


def ease_in_cubic(x):
    x = clamp01(x)
    return x ** 3


def ease_in_out_cubic(x):
    x = clamp01(x)
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def ease_out_back(x, s=1.9):
    x = clamp01(x)
    return 1 + (s + 1) * (x - 1) ** 3 + s * (x - 1) ** 2


def ease_out_expo(x):
    x = clamp01(x)
    return 1.0 if x >= 1 else 1 - 2 ** (-10 * x)


def lerp(a, b, t):
    return a + (b - a) * t


def spring(t, f=2.4, d=0.75):
    """Damped spring 0 -> 1 (EditAtlas timing guide).
    2.4 Hz/0.75 for cards & panels, 3.6/0.8 small pieces, 1.6/0.95 big type & logos."""
    if t <= 0:
        return 0.0
    w = 2 * math.pi * f
    v = w * math.sqrt(1 - d * d)
    return 1 - math.exp(-d * w * t) * (math.cos(v * t) + (d * w / v) * math.sin(v * t))


def bezier(x1, y1, x2, y2):
    """CSS-style cubic-bezier easing function."""
    def f(x):
        x = clamp01(x)
        lo, hi = 0.0, 1.0
        for _ in range(30):
            m = (lo + hi) / 2
            bx = 3 * (1 - m) ** 2 * m * x1 + 3 * (1 - m) * m ** 2 * x2 + m ** 3
            if bx < x:
                lo = m
            else:
                hi = m
        m = (lo + hi) / 2
        return 3 * (1 - m) ** 2 * m * y1 + 3 * (1 - m) * m ** 2 * y2 + m ** 3
    return f


ease_settle = bezier(0.16, 1, 0.3, 1)   # entrances: fast then settling
ease_slide = bezier(0.7, 0, 0.2, 1)     # slides
ease_whip = bezier(0.85, 0, 0.15, 1)    # whips


# ---------------------------------------------------------------- conversions
def to_float(img_u8):
    return img_u8.astype(np.float32) / 255.0


def to_u8(img_f):
    return (np.clip(img_f, 0, 1) * 255.0 + 0.5).astype(np.uint8)


def cover(img, W, H):
    """Resize + center-crop so img fully covers W x H."""
    h, w = img.shape[:2]
    s = max(W / w, H / h)
    nw, nh = max(W, round(w * s)), max(H, round(h * s))
    interp = cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC
    r = cv2.resize(img, (nw, nh), interpolation=interp)
    x0, y0 = (nw - W) // 2, (nh - H) // 2
    return r[y0:y0 + H, x0:x0 + W]


# ---------------------------------------------------------------- compositing
def place(canvas, layer, cx, cy, scale=1.0, rot=0.0, opacity=1.0, anchor=(0.5, 0.5)):
    """Composite a BGRA layer onto canvas in place.

    (cx, cy): canvas pixel where the layer's anchor point lands.
    rot: degrees, counter-clockwise.
    """
    if opacity <= 0.001 or scale <= 0.001:
        return canvas
    H, W = canvas.shape[:2]
    lh, lw = layer.shape[:2]
    ax, ay = anchor[0] * lw, anchor[1] * lh
    a = math.radians(rot)
    c, s = math.cos(a) * scale, math.sin(a) * scale
    # forward affine: p' = R*S*(p - anchor) + (cx, cy)
    M = np.array([[c, s, cx - c * ax - s * ay],
                  [-s, c, cy + s * ax - c * ay]], dtype=np.float32)
    corners = np.array([[0, 0, 1], [lw, 0, 1], [0, lh, 1], [lw, lh, 1]], np.float32) @ M.T
    x0 = max(0, int(math.floor(corners[:, 0].min())) - 1)
    y0 = max(0, int(math.floor(corners[:, 1].min())) - 1)
    x1 = min(W, int(math.ceil(corners[:, 0].max())) + 1)
    y1 = min(H, int(math.ceil(corners[:, 1].max())) + 1)
    if x1 <= x0 or y1 <= y0:
        return canvas
    M2 = M.copy()
    M2[0, 2] -= x0
    M2[1, 2] -= y0
    pm = layer.copy()
    pm[..., :3] *= pm[..., 3:4]  # premultiply
    interp = cv2.INTER_AREA if scale < 0.7 else cv2.INTER_LINEAR
    w = cv2.warpAffine(pm, M2, (x1 - x0, y1 - y0), flags=interp,
                       borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))
    if opacity < 1:
        w *= opacity
    roi = canvas[y0:y1, x0:x1]
    roi *= (1 - w[..., 3:4])
    roi += w[..., :3]
    return canvas


def paste_at(canvas, layer, x0, y0, opacity=1.0):
    """Composite an unscaled BGRA layer with its top-left at (x0, y0)."""
    return place(canvas, layer, x0, y0, 1.0, 0.0, opacity, anchor=(0, 0))


def blend_mask(a, b, mask):
    """mask (H,W) float: 1 -> b, 0 -> a."""
    m = mask[..., None]
    return a * (1 - m) + b * m


# ---------------------------------------------------------------- layer styling
def pad(layer, p):
    return cv2.copyMakeBorder(layer, p, p, p, p, cv2.BORDER_CONSTANT, value=(0, 0, 0, 0))


def outline(layer, px, color=(1, 1, 1), strength=1.0):
    """Sticker-style outline under the layer. Returns (new_layer, pad_px)."""
    if px <= 0 or strength <= 0:
        return layer, 0
    p = px + 3
    L = pad(layer, p)
    a = (L[..., 3] > 0.35).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
    d = cv2.dilate(a, k).astype(np.float32)
    d = cv2.GaussianBlur(d, (0, 0), 0.8) * strength
    out = np.zeros_like(L)
    out[..., :3] = np.array(color, np.float32)
    out[..., 3] = d
    # composite L over stroke (straight alpha)
    la = L[..., 3:4]
    oa = out[..., 3:4]
    na = la + oa * (1 - la)
    rgb = (L[..., :3] * la + out[..., :3] * oa * (1 - la)) / np.maximum(na, 1e-6)
    return np.dstack([rgb, na]).astype(np.float32), p


def shadow(layer, dx=0, dy=18, blur=22, opacity=0.45):
    """Return layer with a soft drop shadow baked in. Returns (new_layer, pad_px)."""
    p = blur * 2 + max(abs(dx), abs(dy))
    L = pad(layer, p)
    sa = np.roll(np.roll(L[..., 3], dy, 0), dx, 1)
    sa = cv2.GaussianBlur(sa, (0, 0), blur) * opacity
    la = L[..., 3:4]
    na = la + sa[..., None] * (1 - la)
    rgb = L[..., :3] * la / np.maximum(na, 1e-6)
    return np.dstack([rgb, na]).astype(np.float32), p


def directional_blur(img, dx, dy):
    """Linear motion blur along (dx, dy) pixels."""
    n = int(max(abs(dx), abs(dy)))
    if n < 2:
        return img
    if n > 151:  # cap kernel size; keep direction
        dx, dy = dx * 151 / n, dy * 151 / n
        n = 151
    k = np.zeros((n * 2 + 1, n * 2 + 1), np.float32)
    for i in range(n + 1):
        t = i / n - 0.5
        k[int(round(n + t * dy)), int(round(n + t * dx))] = 1
    k /= k.sum()
    return cv2.filter2D(img, -1, k, borderType=cv2.BORDER_REFLECT)


def vignette(canvas, strength=0.35):
    H, W = canvas.shape[:2]
    y, x = np.ogrid[:H, :W]
    d = ((x - W / 2) / (W / 2)) ** 2 + ((y - H / 2) / (H / 2)) ** 2
    v = 1 - strength * np.clip(d / 2, 0, 1) ** 1.5
    return canvas * v[..., None].astype(np.float32)


# ---------------------------------------------------------------- transition masks
def slash_mask(W, H, p, angle=-62, line=7):
    """Diagonal wipe. Returns (mask, line_alpha)."""
    a = math.radians(angle)
    nx, ny = math.cos(a), math.sin(a)
    y, x = np.mgrid[0:H, 0:W].astype(np.float32)
    proj = x * nx + y * ny
    lo, hi = proj.min(), proj.max()
    edge = lerp(hi + line * 2, lo - line * 2, p)
    m = np.clip((proj - edge) + 0.5, 0, 1)  # 1 where revealed
    la = np.clip(1 - np.abs(proj - edge) / (line / 2), 0, 1) * (0 < p < 1)
    return m.astype(np.float32), la.astype(np.float32)


def strips_mask(W, H, p, n=4, line=4, stagger=0.35):
    """Horizontal bands sliding in from alternating sides. Returns (mask, line_alpha)."""
    m = np.zeros((H, W), np.float32)
    la = np.zeros((H, W), np.float32)
    bh = H / n
    for i in range(n):
        y0, y1 = int(round(i * bh)), int(round((i + 1) * bh))
        start = (i * stagger) / n
        q = ease_in_out_cubic((p - start) / max(1e-6, 1 - stagger * (n - 1) / n))
        w = int(round(q * W))
        if i % 2 == 0:
            m[y0:y1, :w] = 1
            edge_x = w
        else:
            m[y0:y1, W - w:] = 1
            edge_x = W - w
        if 0 < q < 1:
            la[max(0, y0 - line // 2):y0 + line // 2 + 1, :] = 1
            la[y0:y1, max(0, edge_x - line // 2):edge_x + line // 2 + 1] = 1
    return m, la


def apply_line(canvas, line_alpha, color=(1, 1, 1)):
    if line_alpha is None or not line_alpha.any():
        return canvas
    l = line_alpha[..., None]
    return canvas * (1 - l) + np.array(color, np.float32) * l
