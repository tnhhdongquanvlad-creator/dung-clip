"""Colour looks ("màu phim") the user picks after the scenes are locked.

A look = grade (contrast, saturation, black lift, white gain, tint, split toning, B&W,
vignette) + optional film finish (grain, dust/scratches, rounded inset frame).
All colours are BGR. Applied per output frame, after the timeline frame is built.
"""
import numpy as np

from . import fx

LOOKS = {
    "goc": {"name": "Gốc (không chỉnh)", "desc": "Giữ màu gốc — hợp khi dùng LUT của m"},
    "tu-nhien": {"name": "Tự nhiên", "desc": "Màu gốc, tươi nhẹ",
                 "sat": 1.08, "contrast": 1.05, "vignette": 0.18},
    "phim-am": {"name": "Phim ấm Portra", "desc": "Da đẹp, ấm, đen hơi bạc",
                "sat": 0.96, "contrast": 1.02, "lift": 0.035, "tint": [0.94, 1.0, 1.05],
                "shadows": [0.02, 0.0, -0.01], "highlights": [-0.03, 0.0, 0.03],
                "vignette": 0.2, "grain": 0.026},
    "kodak-gold": {"name": "Kodak Gold", "desc": "Vàng nắng, rực, hoài niệm",
                   "sat": 1.12, "contrast": 1.08, "lift": 0.025, "tint": [0.86, 1.0, 1.08],
                   "highlights": [-0.05, 0.01, 0.04], "vignette": 0.24, "grain": 0.03},
    "fuji-xanh": {"name": "Fuji xanh", "desc": "Mát, xanh lá – xanh ngọc",
                  "sat": 0.95, "contrast": 1.04, "lift": 0.03, "tint": [1.03, 1.02, 0.95],
                  "shadows": [0.03, 0.02, -0.02], "highlights": [0.0, 0.01, 0.01],
                  "vignette": 0.2, "grain": 0.026},
    "phim-cu": {"name": "Phim cũ", "desc": "Bạc màu, hạt, bụi xước, viền bo",
                "sat": 0.92, "contrast": 1.08, "lift": 0.045, "tint": [0.93, 1.0, 1.05],
                "vignette": 0.26, "grain": 0.034, "dust": 1.2, "scratch": 0.12, "frame": True},
    "cam-xanh": {"name": "Cam – xanh điện ảnh", "desc": "Da cam ấm, bóng tối xanh teal",
                 "sat": 1.05, "contrast": 1.12, "shadows": [0.05, 0.02, -0.03],
                 "highlights": [-0.05, 0.0, 0.04], "vignette": 0.28, "grain": 0.018},
    "dien-anh": {"name": "Điện ảnh trầm", "desc": "Xanh lá trầm, bóng tối xanh, nắng cam, tối sâu",
                 "sat": 0.88, "contrast": 1.14, "gain": 0.98, "tint": [1.0, 0.98, 1.02],
                 "shadows": [0.045, 0.02, -0.025], "highlights": [-0.045, 0.0, 0.04],
                 "vignette": 0.3, "grain": 0.012},
    "hoang-hon": {"name": "Hoàng hôn", "desc": "Vàng cam rực, ấm áp",
                  "sat": 1.15, "contrast": 1.06, "tint": [0.85, 0.98, 1.1],
                  "highlights": [-0.04, 0.02, 0.05], "vignette": 0.24},
    "blue-hour": {"name": "Blue hour", "desc": "Lạnh, ít màu, bóng xanh thép",
                  "sat": 0.72, "contrast": 1.06, "lift": 0.04, "tint": [1.06, 1.0, 0.94],
                  "shadows": [0.05, 0.02, -0.01], "vignette": 0.22, "grain": 0.02},
    "polaroid": {"name": "Polaroid", "desc": "Bạc, hồng nhẹ, sáng kem",
                 "sat": 0.85, "contrast": 0.96, "lift": 0.07, "gain": 0.97,
                 "shadows": [0.02, -0.01, 0.02], "highlights": [-0.03, 0.0, 0.02],
                 "vignette": 0.18, "grain": 0.03, "frame": True},
    "den-trang": {"name": "Đen trắng phim", "desc": "Trắng đen tương phản, hạt phim",
                  "bw": True, "contrast": 1.15, "lift": 0.03, "vignette": 0.3,
                  "grain": 0.04, "dust": 0.8, "scratch": 0.08},
}

LUMA = np.array([0.114, 0.587, 0.299], np.float32)


def resolve(look):
    """look: preset id, or dict {preset, grain, frame, dust, strength, ...overrides}."""
    if isinstance(look, str):
        look = {"preset": look}
    base = dict(LOOKS.get(look.get("preset", "tu-nhien"), LOOKS["tu-nhien"]))
    for k, v in look.items():
        if k != "preset" and v is not None:
            base[k] = v
    return base


def apply(img, i, look):
    L = resolve(look)
    if L.get("lut"):  # the user's own LUT goes first, then the preset on top
        from .lut import apply as lut_apply
        img = lut_apply(img, L["lut"], float(L.get("lut_mix", 1.0)))
    k = float(L.get("strength", 1.0))  # 0 = untouched, 1 = full look
    src = img
    if L.get("bw"):
        l = img @ LUMA
        img = np.repeat(l[..., None], 3, axis=2)
    lift, gain = L.get("lift", 0.0), L.get("gain", 1.0)
    if lift or gain != 1.0:
        img = lift + img * (gain - lift)
    if L.get("tint"):
        img = img * np.array(L["tint"], np.float32)
    if L.get("shadows") or L.get("highlights"):
        l = np.clip(img @ LUMA, 0, 1)[..., None]
        if L.get("shadows"):
            img = img + np.array(L["shadows"], np.float32) * (1 - l) ** 2
        if L.get("highlights"):
            img = img + np.array(L["highlights"], np.float32) * l ** 2
    c = L.get("contrast", 1.0)
    if c != 1.0:
        img = (img - 0.5) * c + 0.5
    sat = L.get("sat", 1.0)
    if sat != 1.0 and not L.get("bw"):
        l = (img @ LUMA)[..., None]
        img = l + (img - l) * sat
    if k < 1.0:
        img = src * (1 - k) + img * k
    adj = L.get("adj") or {}
    if any(abs(float(adj.get(x, 0) or 0)) > 1e-3 for x in ("exp", "con", "sat", "temp")):
        img = adjust(img, adj)
    if L.get("vignette"):
        img = fx.vignette(img, L["vignette"])
    if L.get("grain") or L.get("dust") or L.get("frame"):
        from .film import film_look
        img = film_look(img, i, {"grain": L.get("grain", 0.0), "dust": L.get("dust", 0.0),
                                 "scratch": L.get("scratch", 0.0), "tint": (1, 1, 1), "lift": 0.0, "rolloff": 0.0,
                                 "flicker": 0.012 if L.get("dust") else 0.0,
                                 "frame": bool(L.get("frame"))})
    return img


def adjust(img, adj):
    """The user's own sliders, each -1..1: exposure (±1 stop), contrast, saturation,
    temperature (warm = more red / less blue)."""
    e = float(adj.get("exp", 0) or 0)
    if e:
        img = img * (2.0 ** e)
    c = float(adj.get("con", 0) or 0)
    if c:
        img = (img - 0.45) * (1 + 0.5 * c) + 0.45
    s = float(adj.get("sat", 0) or 0)
    if s:
        l = (img @ LUMA)[..., None]
        img = l + (img - l) * (1 + s)
    t = float(adj.get("temp", 0) or 0)
    if t:
        img = img * np.array([1 - 0.12 * t, 1 + 0.01 * t, 1 + 0.10 * t], np.float32)
    return img


def catalog():
    return [{"id": k, "name": v["name"], "desc": v["desc"],
             "film": bool(v.get("grain")), "frame": bool(v.get("frame")), "dust": bool(v.get("dust"))}
            for k, v in LOOKS.items()]
