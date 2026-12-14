"""Subject segmentation (BiRefNet via rembg) with on-disk cache.

A Cutout is a BGRA float layer cropped to its alpha bbox plus its (x, y) offset in
canvas coordinates, so it can be put back exactly where it was in the frame.
"""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .fx import to_u8

_SESSIONS = {}


def _session(model):
    if model not in _SESSIONS:
        from rembg import new_session
        # CPU only: CoreML hangs for minutes compiling BiRefNet-size graphs.
        _SESSIONS[model] = new_session(model, providers=["CPUExecutionProvider"])
    return _SESSIONS[model]


@dataclass
class Cutout:
    layer: np.ndarray  # BGRA float32, cropped
    x: int
    y: int

    @property
    def cx(self):
        return self.x + self.layer.shape[1] / 2

    @property
    def cy(self):
        return self.y + self.layer.shape[0] / 2


def refine_alpha(a, erode=1, feather=2.0):
    """EditAtlas edge feathering: erode 1 px, feather 2 px, no halo."""
    if erode > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * erode + 1, 2 * erode + 1))
        a = cv2.erode(a, k)
    if feather > 0:
        a = cv2.GaussianBlur(a, (0, 0), feather / 2)
    return a


def segment(frame_f, box=None, model="birefnet-general", cache_dir=None, keep="largest"):
    """frame_f: canvas-sized float BGR. box: (x0,y0,x1,y1) normalized 0..1 to restrict
    the subject. keep: 'largest' keeps the main blob, 'all' keeps every blob."""
    H, W = frame_f.shape[:2]
    if max(W, H) > 1928:  # 2K/4K: the model works at ~1024 anyway, so segment a 1080-class copy
        k = 1920.0 / max(W, H)
        small = cv2.resize(frame_f, (int(round(W * k)), int(round(H * k))), interpolation=cv2.INTER_AREA)
        c = segment(small, box=box, model=model, cache_dir=cache_dir, keep=keep)
        a_small = np.zeros(small.shape[:2], np.float32)
        a_small[c.y:c.y + c.layer.shape[0], c.x:c.x + c.layer.shape[1]] = c.layer[..., 3]
        alpha = np.clip(cv2.resize(a_small, (W, H), interpolation=cv2.INTER_CUBIC), 0, 1)
        ys, xs = np.where(alpha > 0.02)
        x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
        layer = np.dstack([frame_f[y0:y1, x0:x1], alpha[y0:y1, x0:x1]]).astype(np.float32)
        return Cutout(layer, int(x0), int(y0))
    u8 = to_u8(frame_f)
    key = hashlib.sha1(u8[::7, ::7].tobytes() + json.dumps([box, model, keep]).encode()).hexdigest()[:16]
    cpath = Path(cache_dir) / f"{key}.png" if cache_dir else None
    if cpath and cpath.exists():
        alpha = cv2.imread(str(cpath), cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255
    else:
        if box:
            bx0, by0 = int(box[0] * W), int(box[1] * H)
            bx1, by1 = int(box[2] * W), int(box[3] * H)
            mx, my = int((bx1 - bx0) * 0.08), int((by1 - by0) * 0.08)
            cx0, cy0 = max(0, bx0 - mx), max(0, by0 - my)
            cx1, cy1 = min(W, bx1 + mx), min(H, by1 + my)
        else:
            cx0, cy0, cx1, cy1 = 0, 0, W, H
        crop = u8[cy0:cy1, cx0:cx1]
        from rembg import remove
        from PIL import Image
        pil = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
        m = remove(pil, session=_session(model), only_mask=True)
        m = np.asarray(m).astype(np.float32) / 255
        alpha = np.zeros((H, W), np.float32)
        alpha[cy0:cy1, cx0:cx1] = m
        if box:  # hard limit to the box (soft edge)
            lim = np.zeros((H, W), np.float32)
            lim[by0:by1, bx0:bx1] = 1
            lim = cv2.GaussianBlur(lim, (0, 0), 3)
            alpha *= lim
        if keep == "largest":
            alpha = _largest_blob(alpha)
        if cpath:
            cpath.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(cpath), to_u8(alpha))
    alpha = refine_alpha(alpha)
    ys, xs = np.where(alpha > 0.02)
    if len(xs) == 0:
        raise RuntimeError("segmentation found nothing — give a tighter box")
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    layer = np.dstack([frame_f[y0:y1, x0:x1], alpha[y0:y1, x0:x1]]).astype(np.float32)
    return Cutout(layer, int(x0), int(y0))


def _largest_blob(alpha, min_frac=0.15):
    """Keep the biggest connected region plus any region at least min_frac of it."""
    b = (alpha > 0.5).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(b, 8)
    if n <= 2:
        return alpha
    areas = stats[1:, cv2.CC_STAT_AREA]
    big = areas.max()
    keep = np.zeros(n, bool)
    keep[1:] = areas >= big * min_frac
    mask = keep[lab].astype(np.float32)
    mask = cv2.dilate(mask, np.ones((9, 9), np.uint8))
    mask = cv2.GaussianBlur(mask, (0, 0), 2)
    return alpha * np.clip(mask, 0, 1)
