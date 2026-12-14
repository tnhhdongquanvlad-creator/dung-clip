"""Footage scan for the app: find usable moments without any manual logging.

For every video: build the shared 1080p proxy, sample it at 2 fps (small frames piped from
ffmpeg), and score each sample:
  faces    YuNet face boxes (people moments, and where to cut out)
  sharp    Laplacian variance (blur / shake)
  bright   mean luma (too dark -> bad cutouts)
  motion   change vs the previous sample (whip pans are useless)
Results are cached per source file (path + mtime) as JSON.
"""
import hashlib
import json
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .media import IMAGE_EXT, make_proxy, probe

ROOT = Path(__file__).resolve().parent.parent
YUNET = ROOT / "assets" / "models" / "face_yunet.onnx"
SW, SH = 480, 270  # sample size (landscape); portrait is SH x SW


def _key(p):
    p = Path(p)
    st = p.stat()
    return hashlib.sha1(f"{p.resolve()}|{st.st_mtime}|{st.st_size}".encode()).hexdigest()[:12]


def _detector(w, h):
    d = cv2.FaceDetectorYN.create(str(YUNET), "", (w, h), 0.72, 0.3, 50)
    return d


def scan_file(src, proxy, cache_dir, sample_fps=2.0):
    src = Path(src)
    cache = Path(cache_dir) / f"{src.stem}_{_key(src)}.json"
    if cache.exists():
        return json.load(open(cache))
    info = probe(src) if src.suffix.lower() not in IMAGE_EXT else None
    portrait = info and info["h"] > info["w"]
    w, h = (SH, SW) if portrait else (SW, SH)
    det = _detector(w, h)
    cmd = ["ffmpeg", "-v", "error", "-i", str(proxy), "-vf", f"fps={sample_fps},scale={w}:{h}",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    pr = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = w * h * 3
    samples, prev, i = [], None, 0
    while True:
        buf = pr.stdout.read(n)
        if len(buf) < n:
            break
        f = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        sharp = float(cv2.Laplacian(g, cv2.CV_32F).var())
        bright = float(g.mean() / 255)
        motion = float(np.abs(g.astype(np.int16) - prev).mean() / 255) if prev is not None else 0.0
        prev = g.astype(np.int16)
        _, faces = det.detect(f)
        fl = []
        if faces is not None:
            for x, y, fw, fh, *rest in faces:
                if fw * fh < (w * h) * 0.0012:  # ignore tiny background faces
                    continue
                fl.append([round(float(x) / w, 4), round(float(y) / h, 4),
                           round(float(fw) / w, 4), round(float(fh) / h, 4), round(float(rest[-1]), 3)])
        samples.append({"t": round(i / sample_fps, 2), "sharp": round(sharp, 1), "bright": round(bright, 3),
                        "motion": round(motion, 4), "faces": fl})
        i += 1
    pr.wait()
    out = {"src": str(src), "dur": info["dur"] if info else 0, "portrait": bool(portrait),
           "w": info["w"] if info else 0, "h": info["h"] if info else 0, "samples": samples}
    cache.parent.mkdir(parents=True, exist_ok=True)
    json.dump(out, open(cache, "w"))
    return out


def face_box(faces):
    """Cutout box (x0, y0, x1, y1 normalized) around the people: faces + bodies below."""
    x0 = min(f[0] for f in faces)
    x1 = max(f[0] + f[2] for f in faces)
    y0 = min(f[1] for f in faces)
    fw = max(f[2] for f in faces)
    fh = max(f[3] for f in faces)
    return [round(max(0.0, x0 - 1.3 * fw), 3), round(max(0.0, y0 - 0.9 * fh), 3),
            round(min(1.0, x1 + 1.3 * fw), 3), 1.0]


def moments(scan, name, min_gap=1.6):
    """Turn samples into candidate moments.

    people: a clear, sharp face (or a few) on a steady frame -> cutout-friendly.
    views:  no faces, sharp, steady, decently lit -> photos / film strip / B-roll.
    """
    S = scan["samples"]
    if not S:
        return [], []
    sharp_ref = np.percentile([s["sharp"] for s in S], 75) + 1e-6
    people, views = [], []
    for k, s in enumerate(S):
        if s["t"] < 0.4 or s["t"] > scan["dur"] - 0.8:
            continue
        nxt = S[k + 1] if k + 1 < len(S) else s
        steady = max(s["motion"], nxt["motion"])
        q_sharp = min(1.0, s["sharp"] / sharp_ref)
        q_light = 1.0 - min(1.0, abs(s["bright"] - 0.48) / 0.35)
        q_steady = 1.0 - min(1.0, steady / 0.12)
        base = 0.4 * q_sharp + 0.3 * q_light + 0.3 * q_steady
        if s["faces"]:
            big = max(f[2] * f[3] for f in s["faces"])
            if s["bright"] < 0.18:
                continue
            q_face = min(1.0, big / 0.02) * 0.7 + min(1.0, len(s["faces"]) / 3) * 0.3
            people.append({"src": name, "t": s["t"], "score": round(0.55 * q_face + 0.45 * base, 3),
                           "faces": len(s["faces"]), "face": round(big, 4),
                           "box": face_box(s["faces"]), "bright": s["bright"]})
        elif s["bright"] > 0.15:
            views.append({"src": name, "t": s["t"], "score": round(base, 3), "bright": s["bright"]})

    def thin(c):
        c = sorted(c, key=lambda m: -m["score"])
        keep = []
        for m in c:
            if all(abs(m["t"] - o["t"]) >= min_gap for o in keep):
                keep.append(m)
        return sorted(keep, key=lambda m: m["t"])
    return thin(people), thin(views)


def scan_all(files, proxy_dir, cache_dir, fps=60, progress=None):
    """files: {name: path}. Returns {name: scan}, plus candidate lists."""
    from .media import Library
    lib = Library(".", ".", 1920, 1080, fps, files=files, proxy_dir=proxy_dir)
    scans, people, views = {}, [], []
    names = list(files)
    for i, name in enumerate(names):
        src = Path(files[name])
        if progress:
            progress(i / len(names), f"Đang chuẩn bị {src.name} ({i + 1}/{len(names)})")
        if src.suffix.lower() in IMAGE_EXT:
            continue
        proxy = lib.path(name)  # builds the proxy if needed
        if progress:
            progress((i + 0.6) / len(names), f"Đang xem {src.name} ({i + 1}/{len(names)})")
        sc = scan_file(src, proxy, cache_dir)
        scans[name] = sc
        p, v = moments(sc, name)
        people += p
        views += v
    if progress:
        progress(1.0, "Xong phân tích footage")
    return scans, people, views


def frame_people(frame_bgr_u8):
    """Faces on one picked frame -> ("person", box) or ("view", None)."""
    h0, w0 = frame_bgr_u8.shape[:2]
    if w0 >= h0:
        w, h = 640, int(round(640 * h0 / w0))
    else:
        h, w = 640, int(round(640 * w0 / h0))
    f = cv2.resize(frame_bgr_u8, (w, h), interpolation=cv2.INTER_AREA)
    _, faces = _detector(w, h).detect(f)
    fl = []
    if faces is not None:
        for x, y, fw, fh, *rest in faces:
            if fw * fh < (w * h) * 0.0008:
                continue
            fl.append([float(x) / w, float(y) / h, float(fw) / w, float(fh) / h])
    if not fl:
        return "view", None
    return "person", face_box(fl)
