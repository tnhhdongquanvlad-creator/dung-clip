"""Footage handling: probing, SDR proxies, frame readers."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np

from .fx import cover, to_float

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".mts", ".webm"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".webp"}


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True, check=True).stdout
    info = json.loads(out)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    if v is None:
        return None
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []):
        if "rotation" in sd:
            rot = int(sd["rotation"])
    rot = int(v.get("tags", {}).get("rotate", rot))
    if abs(rot) % 180 == 90:
        w, h = h, w
    fr = v.get("avg_frame_rate", "30/1")
    n, d = fr.split("/")
    fps = float(n) / float(d) if float(d) else 30.0
    return {
        "w": w, "h": h, "fps": fps,
        "dur": float(info["format"].get("duration", v.get("duration", 0)) or 0),
        "hdr": v.get("color_transfer") in ("arib-std-b67", "smpte2084"),
        "has_audio": any(s["codec_type"] == "audio" for s in info["streams"]),
    }


def make_proxy(src, dst, long_side=1920, fps=30):
    """Constant-fps SDR H.264 proxy, short GOP for fast seeking (2K/4K ones are read
    sequentially by the renderer, so they use a longer GOP to stay a sane size)."""
    src, dst = Path(src), Path(dst)
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    inp = src
    tmp = None
    if info and info["hdr"] and shutil.which("avconvert"):
        # macOS built-in converter tone-maps HDR (HLG/PQ) -> SDR properly.
        tmp = dst.with_suffix(".sdr.mov")
        subprocess.run(["avconvert", "--source", str(src), "--output", str(tmp),
                        "--preset", "Preset3840x2160", "--replace"], check=True,
                       capture_output=True)
        inp = tmp
    scale = (f"scale='if(gt(iw,ih),{long_side},-2)':'if(gt(iw,ih),-2,{long_side})'"
             ":flags=lanczos")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-hwaccel", "videotoolbox", "-i", str(inp), "-vf",
                    f"{scale},fps={fps},format=yuv420p", "-c:v", "libx264",
                    "-crf", "15" if long_side <= 1920 else "16",
                    "-preset", "fast", "-g", "8" if long_side <= 1920 else "30",
                    "-c:a", "aac", "-b:a", "192k", str(dst)],
                   check=True)
    if tmp and tmp.exists():
        tmp.unlink()
    return dst


class Reader:
    """Sequential-friendly frame reader returning canvas-sized float BGR frames."""

    def __init__(self, path, W, H):
        self.path, self.W, self.H = str(path), W, H
        self.is_image = Path(path).suffix.lower() in IMAGE_EXT
        self.cap = None
        self.cur_t = -1e9
        self.cur = None
        self.nxt_t = None
        self.nxt = None
        if self.is_image:
            img = cv2.imread(self.path, cv2.IMREAD_COLOR)
            self.still = to_float(cover(img, W, H))
            self.dur = 1e9
        else:
            self.cap = cv2.VideoCapture(self.path)
            self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30
            n = self.cap.get(cv2.CAP_PROP_FRAME_COUNT)
            self.dur = n / self.fps if n > 0 else 1e9

    def _read(self):
        ok, f = self.cap.read()
        if not ok:
            return None, None
        t = self.cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        return t, f

    def get(self, t):
        """Frame at source time t (seconds). Holds last frame past the end."""
        if self.is_image:
            return self.still
        t = max(0.0, min(t, self.dur - 1.0 / self.fps))
        if self.cur is None or t < self.cur_t - 1e-3 or t > self.cur_t + 2.0:
            self.cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            self.cur_t, self.cur = self._read()
            self.nxt_t, self.nxt = self._read()
            if self.cur is None:
                raise RuntimeError(f"cannot read {self.path} at {t:.2f}s")
            self.cur_f = to_float(cover(self.cur, self.W, self.H))
        while self.nxt is not None and self.nxt_t <= t + 1e-4:
            self.cur_t, self.cur = self.nxt_t, self.nxt
            self.nxt_t, self.nxt = self._read()
            self.cur_f = None
        if getattr(self, "cur_f", None) is None:
            self.cur_f = to_float(cover(self.cur, self.W, self.H))
        return self.cur_f

    def close(self):
        if self.cap is not None:
            self.cap.release()


class Library:
    """Resolves footage names to proxies and hands out readers."""

    def __init__(self, footage_dir, work_dir, W, H, fps=30, files=None, proxy_dir=None, long_side=1920):
        self.long_side = int(long_side)
        self.footage_dir = Path(footage_dir)
        self.work = Path(work_dir)
        self.W, self.H, self.fps = W, H, fps
        self.files = {k: Path(v) for k, v in (files or {}).items()}  # name -> source path
        self.proxy_dir = Path(proxy_dir) if proxy_dir else self.work / "proxy"
        self._readers = {}

    def proxy_path(self, p):
        if self.long_side > 1920:  # 2K / 4K output: its own, larger proxy
            import hashlib
            h = hashlib.sha1(str(p.resolve()).encode()).hexdigest()[:10]
            return self.proxy_dir / f"{p.stem}_{h}_{self.fps}p_{self.long_side}.mp4"
        legacy = self.proxy_dir / f"{p.stem}_{self.fps}p.mp4"
        if self.proxy_dir == self.work / "proxy" or legacy.exists():
            return legacy
        import hashlib  # shared cache across projects: key on the source path
        h = hashlib.sha1(str(p.resolve()).encode()).hexdigest()[:10]
        return self.proxy_dir / f"{p.stem}_{h}_{self.fps}p.mp4"

    def path(self, name):
        if name in self.files:
            p = self.files[name]
            if p.suffix.lower() in IMAGE_EXT:
                return p
            return make_proxy(p, self.proxy_path(p), self.long_side, self.fps)
        p = self.footage_dir / name
        if not p.exists():
            files = list_footage(self.footage_dir)
            matches = [q for q in files if q.stem == name] or \
                      [q for q in files if f"_{name}_" in q.stem or q.stem.endswith(name)]
            if len(matches) != 1:
                raise FileNotFoundError(f"footage not found or ambiguous: {name} -> {matches}")
            p = matches[0]
        if p.suffix.lower() in IMAGE_EXT:
            return p
        return make_proxy(p, self.proxy_path(p), self.long_side, self.fps)

    def reader(self, name, key=None):
        k = (name, key)
        if k not in self._readers:
            self._readers[k] = Reader(self.path(name), self.W, self.H)
        return self._readers[k]

    def frame(self, name, t):
        """Random-access single frame (separate reader so streams are not disturbed)."""
        return self.reader(name, key="still").get(t)


def list_footage(folder):
    return sorted(p for p in Path(folder).iterdir()
                  if p.suffix.lower() in VIDEO_EXT | IMAGE_EXT and not p.name.startswith("."))


def pick_format(folder):
    """Vertical 1080x1920 if most footage is portrait, else 1920x1080."""
    return pick_format_files(list_footage(folder))


def pick_format_files(files):
    portrait = landscape = 0
    for p in map(Path, files):
        if p.suffix.lower() in IMAGE_EXT:
            img = cv2.imread(str(p))
            if img is None:
                continue
            h, w = img.shape[:2]
        else:
            info = probe(p)
            if not info:
                continue
            w, h = info["w"], info["h"]
        if h > w:
            portrait += 1
        else:
            landscape += 1
    return (1080, 1920) if portrait >= landscape and portrait > 0 else (1920, 1080)
