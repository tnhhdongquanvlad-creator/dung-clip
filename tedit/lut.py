"""User LUTs (.cube, 3D or 1D) for the colour step.

A 3D LUT is expanded once to a full 256^3 8-bit table (separable linear resampling, which is
exactly trilinear interpolation on a regular grid), so applying it to a frame is one gather.
Frames are BGR float 0..1; .cube tables are RGB with red varying fastest.
"""
import hashlib
from pathlib import Path

import numpy as np

_CACHE = {}


def parse_cube(path):
    size3 = size1 = None
    dmin, dmax = np.zeros(3, np.float32), np.ones(3, np.float32)
    rows = []
    for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        k = s.split()
        key = k[0].upper()
        if key == "LUT_3D_SIZE":
            size3 = int(k[1])
        elif key == "LUT_1D_SIZE":
            size1 = int(k[1])
        elif key == "DOMAIN_MIN":
            dmin = np.array(k[1:4], np.float32)
        elif key == "DOMAIN_MAX":
            dmax = np.array(k[1:4], np.float32)
        elif key in ("TITLE", "LUT_3D_INPUT_RANGE", "LUT_1D_INPUT_RANGE"):
            if key.endswith("INPUT_RANGE"):
                dmin[:] = float(k[1])
                dmax[:] = float(k[2])
        else:
            try:
                rows.append([float(x) for x in k[:3]])
            except ValueError:
                continue
    data = np.array(rows, np.float32)
    if size3:
        if len(data) < size3 ** 3:
            raise ValueError("File LUT bị thiếu dữ liệu.")
        return "3d", size3, data[:size3 ** 3], dmin, dmax
    if size1:
        if len(data) < size1:
            raise ValueError("File LUT bị thiếu dữ liệu.")
        return "1d", size1, data[:size1], dmin, dmax
    raise ValueError("Không phải file .cube hợp lệ (thiếu LUT_3D_SIZE / LUT_1D_SIZE).")


def _weights(n, dmin, dmax):
    """(256, n) linear-interpolation matrix from 8-bit input codes to grid nodes."""
    x = (np.arange(256, dtype=np.float32) / 255.0 - dmin) / max(1e-6, dmax - dmin) * (n - 1)
    x = np.clip(x, 0, n - 1)
    i0 = np.floor(x).astype(int)
    i1 = np.minimum(i0 + 1, n - 1)
    f = x - i0
    W = np.zeros((256, n), np.float32)
    W[np.arange(256), i0] += 1 - f
    W[np.arange(256), i1] += f
    return W


def _build(path):
    kind, n, data, dmin, dmax = parse_cube(path)
    if kind == "1d":
        out = np.empty((256, 3), np.uint8)
        for c in range(3):
            out[:, c] = np.clip(_weights(n, dmin[c], dmax[c]) @ data[:, c] * 255 + 0.5, 0, 255)
        return ("1d", out)
    G = data.reshape(n, n, n, 3)  # [b, g, r, rgb]
    Wr, Wg, Wb = (_weights(n, dmin[c], dmax[c]) for c in (0, 1, 2))
    A = np.einsum("bgrc,xr->bgxc", G, Wr)          # (n, n, 256, 3)
    A = np.einsum("bgxc,yg->byxc", A, Wg)          # (n, 256, 256, 3)
    table = np.empty((256, 256, 256, 3), np.uint8)  # [b, g, r] -> BGR out
    for b0 in range(0, 256, 32):
        T = np.einsum("byxc,zb->zyxc", A, Wb[b0:b0 + 32])
        table[b0:b0 + 32] = np.clip(T[..., ::-1] * 255 + 0.5, 0, 255).astype(np.uint8)
    return ("3d", table.reshape(-1, 3))


def load(path):
    path = str(path)
    st = Path(path).stat()
    key = (path, st.st_mtime, st.st_size)
    if key not in _CACHE:
        if len(_CACHE) >= 3:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = _build(path)
    return _CACHE[key]


def apply(img, path, mix=1.0):
    """img: BGR float. Returns BGR float with the LUT blended in at `mix`."""
    if mix <= 0.001 or not path or not Path(path).exists():
        return img
    kind, t = load(path)
    u8 = (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)
    if kind == "1d":
        out = np.stack([t[u8[..., 0], 2], t[u8[..., 1], 1], t[u8[..., 2], 0]], axis=-1)
    else:
        idx = (u8[..., 0].astype(np.int32) << 16) | (u8[..., 1].astype(np.int32) << 8) | u8[..., 2]
        out = t[idx]
    out = out.astype(np.float32) / 255.0
    if mix >= 0.999:
        return out
    return img * (1 - mix) + out * mix


def file_id(path):
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:10]
