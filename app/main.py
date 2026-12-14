"""Dựng Clip — offline Mac app around the travel-edit engine.

A native window (pywebview / WKWebView) shows the UI in app/ui. A small local HTTP server
on 127.0.0.1 serves the UI, the user's videos and music (with Range support, so the
player can scrub 4K files) and generated thumbnails. Heavy work runs in background threads;
the UI polls status().
"""
import base64
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import yaml  # noqa: E402

from tedit import looks as looks_mod  # noqa: E402
from tedit.analyze import frame_people  # noqa: E402
from tedit.media import IMAGE_EXT, VIDEO_EXT, make_proxy, pick_format_files, probe  # noqa: E402
from tedit.planner import STYLES, apply_text, music_info, plan, strip_private  # noqa: E402

UI = Path(__file__).resolve().parent / "ui"
HOME = Path.home() / "Movies" / "Dựng Clip"
CACHE = HOME / ".cache"
PROXY = CACHE / "proxy"
MATTES = CACHE / "mattes"
THUMBS = CACHE / "thumbs"
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg"}
LUTDIR = HOME / "LUT"  # the user's .cube LUTs, shared by every project
for d in (HOME, PROXY, MATTES, THUMBS, LUTDIR):
    d.mkdir(parents=True, exist_ok=True)


def textfx_catalog():
    from tedit.textfx import catalog
    return catalog()

MEDIA = {}  # token -> path served at /m/<token>


def media_url(path):
    tok = uuid.uuid5(uuid.NAMESPACE_URL, str(path)).hex[:16]
    MEDIA[tok] = str(path)
    return f"/m/{tok}{Path(path).suffix.lower()}"


def thumb_url(path):
    return "/t/" + quote(Path(path).name) + f"?v={int(Path(path).stat().st_mtime * 1000)}"


# ======================================================================= http server
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = unquote(self.path.split("?")[0])
        if path in ("/", "/index.html"):
            path = "/ui/index.html"
        if path.startswith("/ui/"):
            f = UI / path[4:]
        elif path.startswith("/m/"):
            tok = path[3:].split(".")[0]
            f = Path(MEDIA.get(tok, "/nonexistent"))
        elif path.startswith("/t/"):
            f = THUMBS / Path(path[3:]).name
        elif path.startswith("/fr/"):
            f = frame_thumb(path[4:].split(".")[0], self.path)
            if f is None:
                self.send_error(404)
                return
        else:
            f = Path("/nonexistent")
        if not f.exists() or not f.is_file():
            self.send_error(404)
            return
        self.send_file(f)

    def send_file(self, f):
        size = f.stat().st_size
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if f.suffix.lower() in (".mp4", ".m4v"):
            ctype = "video/mp4"
        elif f.suffix.lower() == ".mov":
            ctype = "video/quicktime"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = size - int(m.group(2))
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            with open(f, "rb") as fh:
                fh.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = fh.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass


def start_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]


# ======================================================================= helpers
def grab_frame(path, t, width=1280):
    """One frame as BGR uint8 (from a proxy or the original)."""
    out = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(path),
                          "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2pipe",
                          "-vcodec", "png", "-"], capture_output=True)
    if not out.stdout:
        return None
    return cv2.imdecode(np.frombuffer(out.stdout, np.uint8), cv2.IMREAD_COLOR)


def frame_thumb(tok, raw_path):
    """A cached jpeg of one frame of a served video: /fr/<tok>?t=<sec>&w=<px>."""
    from urllib.parse import parse_qs, urlparse
    src = MEDIA.get(tok)
    if not src:
        return None
    q = parse_qs(urlparse(raw_path).query)
    t = round(float(q.get("t", ["0"])[0]), 2)
    w = max(80, min(1280, int(q.get("w", ["320"])[0])))
    out = THUMBS / f"fr_{tok}_{int(t * 100)}_{w}.jpg"
    if not out.exists():
        f = grab_frame(src, t, w)
        if f is None:
            return None
        to_jpg(f, out, None, 82)
    return out


def hero_score(f):
    """How good a frame is as a "hero" wide view (title fill, ending): colourful, outdoors
    (greenery / blue), open sky or sunset in the top third. Gold elevators lose to hills."""
    hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1] / 255.0, hsv[..., 2] / 255.0
    vivid = (s * np.clip(v * 1.4, 0, 1)).mean()
    nature = (((h >= 33) & (h <= 85) & (s > 0.18)) | ((h >= 90) & (h <= 130) & (s > 0.15))).mean()
    top = hsv[: hsv.shape[0] // 3]
    th, ts, tv = top[..., 0], top[..., 1] / 255.0, top[..., 2] / 255.0
    sky = ((tv > 0.45) & (((th >= 90) & (th <= 130)) | (ts < 0.25) | (th <= 22))).mean()
    return round(float(0.35 * vivid + 0.35 * nature + 0.3 * sky), 3)


def to_jpg(img_u8, path, width=None, q=86):
    if width and img_u8.shape[1] != width:
        h = int(round(img_u8.shape[0] * width / img_u8.shape[1]))
        img_u8 = cv2.resize(img_u8, (width, h), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(path), img_u8, [cv2.IMWRITE_JPEG_QUALITY, q])
    return path


def safe_name(s):
    s = re.sub(r"[^\w\- ]+", "", s, flags=re.UNICODE).strip()
    return s or datetime.now().strftime("Du an %d-%m %H%M")


# ======================================================================= API
class Api:
    def __init__(self):
        self.window = None
        self.p = None  # current project dict
        self.lock = threading.Lock()
        self.task = {"name": None, "pct": 0, "msg": "", "eta": None, "error": None, "done": True, "result": None}
        self._cancel = False
        self.proxy_q = []
        self.proxy_state = {}  # name -> "chờ" | "đang làm" | "xong" | "lỗi"
        threading.Thread(target=self._proxy_worker, daemon=True).start()
        self.raw = {}  # storyboard raw frames: scene index -> float32 (pre-look)

    # ---------- projects
    def list_projects(self):
        out = []
        for d in sorted(HOME.iterdir(), key=lambda p: -p.stat().st_mtime):
            pj = d / "project.json"
            if d.name.startswith(".") or not pj.exists():
                continue
            try:
                j = json.load(open(pj, encoding="utf-8"))
                out.append({"dir": str(d), "name": j.get("name", d.name), "style": j.get("style"),
                            "moments": len(j.get("moments", [])),
                            "when": datetime.fromtimestamp(pj.stat().st_mtime).strftime("%d/%m %H:%M")})
            except Exception:
                pass
        return out

    def new_project(self, name=""):
        name = safe_name(name)
        d = HOME / name
        k = 2
        while d.exists():
            d = HOME / f"{name} {k}"
            k += 1
        d.mkdir(parents=True)
        self.p = {"name": d.name, "dir": str(d), "files": {}, "music": None, "style": "phim-cu",
                  "fmt": "auto", "target_s": 24, "music_info": None, "drop_beat": None,
                  "moments": [], "spec": None, "locked": False,
                  "look": {"preset": "phim-cu", "strength": 1.0}, "text": {}, "outputs": []}
        self.save()
        return self.state()

    def open_project(self, d):
        self.p = json.load(open(Path(d) / "project.json", encoding="utf-8"))
        self.p["dir"] = str(d)
        for name, path in self.p["files"].items():
            if Path(path).suffix.lower() in VIDEO_EXT:
                self._queue_proxy(name)
        return self.state()

    def save(self):
        if self.p:
            json.dump(self.p, open(Path(self.p["dir"]) / "project.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def state(self):
        p = self.p
        if not p:
            return None
        files = []
        for name, path in p["files"].items():
            fp = Path(path)
            info = p.setdefault("info", {}).get(name)
            # play the proxy once it exists: short GOP, SDR, 1080p -> instant seeking
            play = fp
            if self.proxy_state.get(name) == "xong":
                px = self._proxy_path(fp)
                if px.exists():
                    play = px
            files.append({"name": name, "file": fp.name, "url": media_url(play), "info": info,
                          "thumb": self._file_thumb(name, fp), "proxy": self.proxy_state.get(name, "chờ")})
        ms = [dict(m, thumb=thumb_url(THUMBS / m["thumb"]) if m.get("thumb") else None) for m in p["moments"]]
        return {"name": p["name"], "dir": p["dir"], "files": files,
                "music": {"path": p["music"], "file": Path(p["music"]).name, "url": media_url(p["music"])} if p["music"] else None,
                "style": p["style"], "fmt": p["fmt"], "fmt_real": self._fmt_quick(),
                "target_s": p["target_s"],
                "music_info": p.get("music_info"), "moments": ms, "locked": p.get("locked", False),
                "look": p["look"], "text": p["text"], "styles": STYLES, "looks": looks_mod.catalog(),
                "tstyle": p.get("tstyle"), "textfx": textfx_catalog(), "res": p.get("res", 1080),
                "src_long": max([max((p.get("info", {}).get(n) or {}).get("w", 0), (p.get("info", {}).get(n) or {}).get("h", 0)) for n in p["files"]] or [0]),
                "has_spec": bool(p.get("spec")), "outputs": p.get("outputs", []),
                "scenes": self._scene_list() if p.get("spec") else [],
                "storyboard": p.get("storyboard") or []}

    # ---------- files
    def pick_files(self):
        import webview
        r = self.window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                           file_types=("Video, nhạc, LUT (*.mp4;*.mov;*.m4v;*.mp3;*.m4a;*.wav;*.aac;*.cube)",
                                                       "Tất cả (*.*)"))
        return self.add_files(list(r or []))

    def add_files(self, paths):
        p = self.p
        added, skipped = 0, []
        for path in paths:
            fp = Path(path)
            ext = fp.suffix.lower()
            if fp.is_dir():
                skipped.append(fp.name)
                continue
            if ext == ".cube":
                try:
                    dst = self._import_lut(fp)
                    p["look"] = dict(p.get("look") or {}, lut=str(dst), lut_mix=p.get("look", {}).get("lut_mix", 1.0))
                    added += 1
                except Exception as e:
                    skipped.append(f"{fp.name} ({e})")
                continue
            if ext in AUDIO_EXT:
                p["music"] = str(fp)
                p["music_info"] = None
                p["drop_beat"] = None
                added += 1
            elif ext in VIDEO_EXT:
                if str(fp) in p["files"].values():
                    continue
                name = re.sub(r"\W+", "_", fp.stem)
                base, k = name, 2
                while name in p["files"]:
                    name = f"{base}_{k}"
                    k += 1
                p["files"][name] = str(fp)
                try:
                    i = probe(fp)
                    p.setdefault("info", {})[name] = {"w": i["w"], "h": i["h"], "dur": round(i["dur"], 2),
                                                      "fps": round(i["fps"], 2), "hdr": i["hdr"]}
                except Exception:
                    pass
                self._queue_proxy(name)
                added += 1
            else:
                skipped.append(fp.name)
        self.save()
        return {"state": self.state(), "added": added, "skipped": skipped}

    def remove_file(self, name):
        p = self.p
        if name == "__music__":
            p["music"] = None
            p["music_info"] = None
        else:
            p["files"].pop(name, None)
            p["moments"] = [m for m in p["moments"] if m["src"] != name]
        self.save()
        return self.state()

    def _file_thumb(self, name, fp):
        th = THUMBS / f"file_{uuid.uuid5(uuid.NAMESPACE_URL, str(fp)).hex[:12]}.jpg"
        if not th.exists():
            info = (self.p.get("info") or {}).get(name) or {}
            f = grab_frame(fp, min(1.0, (info.get("dur") or 2) / 3), 480)
            if f is None:
                return None
            to_jpg(f, th)
        return thumb_url(th)

    # ---------- proxies (background, one at a time)
    def _queue_proxy(self, name):
        if self.proxy_state.get(name) in ("đang làm", "xong"):
            return
        self.proxy_state[name] = "chờ"
        self.proxy_q.append((name, self.p["files"][name]))

    def _proxy_path(self, src):
        from tedit.media import Library
        return Library(".", ".", 1920, 1080, 60, proxy_dir=PROXY).proxy_path(Path(src))

    def _proxy_worker(self):
        while True:
            if not self.proxy_q:
                time.sleep(0.3)
                continue
            name, src = self.proxy_q.pop(0)
            self.proxy_state[name] = "đang làm"
            try:
                make_proxy(src, self._proxy_path(src), 1920, 60)
                self.proxy_state[name] = "xong"
            except Exception:
                traceback.print_exc()
                self.proxy_state[name] = "lỗi"

    def proxy_status(self):
        return self.proxy_state

    # ---------- style + music
    def set_style(self, style=None, fmt=None, target_s=None):
        p = self.p
        if style and style != p["style"]:
            p["style"] = style
            p["look"] = {"preset": {"phim-cu": "phim-cu", "long-canh": "dien-anh"}.get(style, "tu-nhien"),
                         "strength": 1.0}
            p["spec"] = None
            p["locked"] = False
            p["tstyle"] = None  # each style starts from its own title look
            p["storyboard"] = []  # old tiles belong to the old style
        if fmt:
            p["fmt"] = fmt
        if target_s:
            p["target_s"] = float(target_s)
        self.save()
        return self.state()

    def analyze_music(self):
        p = self.p
        if not p["music"]:
            return {"error": "Chưa có nhạc. Kéo file mp3 vào trước."}
        info = music_info(p["music"], CACHE)
        p["music_info"] = {k: v for k, v in info.items() if k != "beats"}
        p["_beats"] = info["beats"]
        if p.get("drop_beat") is None:
            p["drop_beat"] = info["drop_beat"]
        self.save()
        return self._music_view()

    def _music_view(self):
        p = self.p
        mi = p["music_info"]
        beats = p.get("_beats") or music_info(p["music"], CACHE)["beats"]
        p["_beats"] = beats
        d = int(p["drop_beat"])
        pre = min(16, d)
        per = mi["period"]
        total = max(pre + 16, int(round(p["target_s"] / per)))
        start = beats[d - pre]
        return dict(mi, drop_beat=d, drop_t=round(beats[d], 2), start_t=round(start, 2),
                    end_t=round(start + total * per, 2), total_beats=total, pre=pre,
                    need=self._need(total, pre))

    def _need(self, total, pre):
        if self.p["style"] == "phim-cu":
            title = pre - 4 if pre >= 8 else pre
            body = total - pre - 10
            return {"min": title + 4, "good": title + int(body / 1.5) + 1, "people": title + 2}
        if self.p["style"] == "long-canh":
            body = total - pre - 8
            return {"min": 10, "good": int(max(0, pre - 6) / 1.4) + int(body / 1.5) + 12, "people": 8}
        body = total - pre - 8
        return {"min": 10, "good": int((pre - 4) / 1.4) + int(body / 1.5) + 2, "people": 8}

    def music_view(self):
        if not self.p.get("music_info"):
            return self.analyze_music()
        return self._music_view()

    def move_drop(self, delta_beats):
        p = self.p
        n = len(p.get("_beats") or [])
        p["drop_beat"] = int(max(8, min(n - 20, int(p["drop_beat"]) + int(delta_beats))))
        p["spec"] = None
        self.save()
        return self._music_view()

    def set_drop_time(self, t):
        beats = np.array(self.p.get("_beats"))
        self.p["drop_beat"] = int(np.argmin(np.abs(beats - float(t))))
        self.p["spec"] = None
        self.save()
        return self._music_view()

    # ---------- moments
    def add_moment(self, name, t, t_end=None):
        p = self.p
        src = p["files"][name]
        prox = self._proxy_path(src)
        use = prox if prox.exists() and self.proxy_state.get(name) == "xong" else src
        f = grab_frame(use, float(t), 1280)
        if f is None:
            return {"error": "Không đọc được frame này."}
        kind, box = frame_people(f)
        mid = uuid.uuid4().hex[:8]
        th = THUMBS / f"m_{mid}.jpg"
        to_jpg(f, th, 360)
        to_jpg(f, THUMBS / f"mf_{mid}.jpg", 1280)
        m = {"id": mid, "src": name, "t": round(float(t), 3), "kind": kind, "box": box,
             "auto_box": box, "thumb": th.name}
        if t_end is not None and float(t_end) > float(t) + 0.1:
            m["t_end"] = round(float(t_end), 3)
        p["moments"].append(m)
        p["spec"] = None
        p["locked"] = False
        self.save()
        return self.state()

    def update_moment(self, mid, fields):
        for m in self.p["moments"]:
            if m["id"] == mid:
                for k in ("kind", "box", "t", "t_end"):
                    if k in fields:
                        m[k] = fields[k]
                if "t" in fields:  # re-grab
                    src = self.p["files"][m["src"]]
                    prox = self._proxy_path(src)
                    f = grab_frame(prox if prox.exists() else src, float(m["t"]), 1280)
                    if f is not None:
                        to_jpg(f, THUMBS / m["thumb"], 360)
                        to_jpg(f, THUMBS / f"mf_{mid}.jpg", 1280)
                        kind, box = frame_people(f)
                        m["auto_box"] = box
                        if "box" not in fields:
                            m["box"] = box
                            m["kind"] = kind
        self.p["spec"] = None
        self.p["locked"] = False
        self.save()
        return self.state()

    def moment_frame(self, mid):
        return thumb_url(THUMBS / f"mf_{mid}.jpg")

    def delete_moment(self, mid):
        self.p["moments"] = [m for m in self.p["moments"] if m["id"] != mid]
        self.p["spec"] = None
        self.p["locked"] = False
        self.save()
        return self.state()

    def reorder_moments(self, ids):
        by = {m["id"]: m for m in self.p["moments"]}
        self.p["moments"] = [by[i] for i in ids if i in by] + [m for m in self.p["moments"] if m["id"] not in ids]
        self.p["spec"] = None
        self.p["locked"] = False
        self.save()
        return self.state()

    # ---------- plan / storyboard
    def _fmt_quick(self):
        """Resolved frame size for the UI, from the probe info already stored (no ffprobe)."""
        p = self.p
        if p["fmt"] != "auto":
            return p["fmt"]
        por = lan = 0
        for n in p["files"]:
            i = (p.get("info") or {}).get(n) or {}
            if i.get("w") and i.get("h"):
                if i["h"] > i["w"]:
                    por += 1
                else:
                    lan += 1
        return "1080x1920" if por >= lan and por > 0 else "1920x1080"

    def _fmt(self):
        p = self.p
        if p["fmt"] != "auto":
            return p["fmt"]
        W, H = pick_format_files(list(p["files"].values()))
        return f"{W}x{H}"

    def _spec_for_render(self):
        p = self.p
        spec = json.loads(json.dumps(p["spec"]))
        apply_text(spec, p["style"], p.get("text") or {}, p.get("tstyle"))
        spec["look"] = p["look"]
        spec["files"] = p["files"]
        spec["proxy_dir"] = str(PROXY)
        spec["matte_dir"] = str(MATTES)
        spec["drop_beat_rel"] = int(p["drop_beat"]) - int(spec["start_beat"])
        return strip_private(spec)

    def make_plan(self):
        p = self.p
        if not p["music"]:
            return {"error": "Chưa có nhạc."}
        if len(p["moments"]) < 4:
            return {"error": "Chọn ít nhất 4 khoảnh khắc nhé."}
        if not any(m["kind"] == "person" for m in p["moments"]):
            return {"error": "Cần ít nhất 1 khoảnh khắc có người (để tách nền)."}
        mv = self.music_view()
        mi = dict(p["music_info"], drop_beat=int(p["drop_beat"]), file=p["music"])
        try:
            spec = plan(p["style"], p["moments"], mi, self._fmt(), p["target_s"], p.get("text"))
        except ValueError as e:
            return {"error": str(e)}
        p["spec"] = spec
        p["locked"] = False
        self.save()
        return {"scenes": self._scene_list(), "music": mv}

    # ---------- automatic template (no manual moment picking)
    def _auto_moments(self, prog):
        """Scan every clip (faces, sharpness, light, shake) and pick a balanced set of moments,
        spread over all clips, in story order (file order, then time)."""
        from tedit.analyze import scan_all
        p = self.p
        vids = {n: f for n, f in p["files"].items() if Path(f).suffix.lower() not in IMAGE_EXT}
        self._wait_proxies(list(vids))
        _, people, views = scan_all(vids, PROXY, CACHE / "scan", 60, progress=lambda f, m: prog(0.4 * f, m))
        mv = self._music_view()
        need = mv["need"]
        # the title / film-strip / camera scenes eat moments of their own: take plenty so the
        # body stays dense (the planner shortens scenes to 1 beat when there are many)
        n_total = max(need["good"] + 16, need["min"])
        n_people = max(need["people"], int(round(n_total * 0.62)))

        def spread(cands, n):
            # round-robin over clips by score so every clip gets used
            by = {}
            for m in sorted(cands, key=lambda m: -m["score"]):
                by.setdefault(m["src"], []).append(m)
            out, k = [], 0
            while len(out) < n and any(by.values()):
                for src in sorted(by):
                    if by[src] and len(out) < n:
                        out.append(by[src].pop(0))
                k += 1
            return out
        chosen = spread(people, n_people)
        chosen += spread(views, max(0, n_total - len(chosen)))
        if len(chosen) < n_total:  # short on views: top up with more people
            extra = [m for m in people if m not in chosen]
            chosen += spread(extra, n_total - len(chosen))
        order = list(p["files"])
        chosen.sort(key=lambda m: (order.index(m["src"]), m["t"]))
        ms = []
        for i, c in enumerate(chosen):
            prog(0.4 + 0.1 * i / max(1, len(chosen)), f"Chọn khoảnh khắc {i + 1}/{len(chosen)}…")
            mid = uuid.uuid4().hex[:8]
            src = p["files"][c["src"]]
            prox = self._proxy_path(src)
            f = grab_frame(prox if prox.exists() else src, float(c["t"]), 360)
            th = THUMBS / f"m_{mid}.jpg"
            if f is not None:
                to_jpg(f, th, 360)
            kind = "person" if c.get("box") else "view"
            vivid = None
            if f is not None:  # colourful + bright = a good "hero" view (titles, endings)
                vivid = hero_score(f)
            ms.append({"id": mid, "src": c["src"], "t": round(float(c["t"]), 3), "kind": kind, "vivid": vivid,
                       "box": c.get("box"), "auto_box": c.get("box"), "thumb": th.name, "auto": True})
        p["moments"] = ms
        self.save()
        return ms

    def auto_plan(self):
        """One button: pick moments automatically, build the template, render the storyboard."""
        def job():
            p = self.p
            if not p["music"]:
                raise RuntimeError("Chưa có nhạc.")
            ms = self._auto_moments(self._prog)
            if not any(m["kind"] == "person" for m in ms):
                raise RuntimeError("Không thấy mặt người trong footage — cần ít nhất 1 cảnh có người.")
            r = self.make_plan()
            if r.get("error"):
                raise RuntimeError(r["error"])
            frames = self._render_tiles(None, lambda f, m: self._prog(0.5 + 0.5 * f, m))
            return {"frames": frames, "scenes": self._scene_list(), "music": r["music"]}
        return self._run("storyboard", job)

    def _period(self):
        return float(self.p["music_info"]["period"])

    def _scene_boxes(self):
        """Person box of every scene (what transitions lift out)."""
        by_id = {m["id"]: m for m in self.p["moments"]}
        out = []
        for sc in self.p["spec"]["scenes"]:
            if "_box" in sc:
                out.append(sc["_box"])
            elif sc.get("_m") in by_id:
                out.append(by_id[sc["_m"]].get("box"))
            else:
                out.append(None)
        return out

    def _refresh_transitions(self):
        """After a scene changed: point every cutout move at the right person, and swap moves
        that need a person when there is none."""
        S = self.p["spec"]["scenes"]
        B = self._scene_boxes()
        for i, sc in enumerate(S):
            tr = sc.get("tr")
            if not tr:
                continue
            t = tr.get("type")
            edited = "_box" in sc
            if t in ("pop", "subject"):
                if B[i] is not None:
                    tr["box"] = B[i]
                elif edited:  # nobody to lift any more
                    sc["tr"] = {"type": "slash"} if i % 2 else {"type": "whip", "dir": "left"}
            elif t in ("carry", "echo"):
                tr["box"] = B[i]
                if t == "echo" and B[i] is None and edited:
                    sc["tr"] = {"type": "carry", "from": "top", "beats_before": 0.5}
            elif t == "subject_out":
                if i > 0 and S[i - 1].get("src") and B[i - 1] is not None:
                    tr["box"] = B[i - 1]
                elif i > 0 and "_box" in S[i - 1]:
                    sc["tr"] = {"type": "pop", "box": B[i]} if B[i] is not None else {"type": "flash"}
            if sc.get("sticker") and "_box" in sc:
                sc["sticker"]["box"] = B[i]

    def _detect(self, name, t):
        src = self.p["files"][name]
        prox = self._proxy_path(src)
        f = grab_frame(prox if prox.exists() else src, float(t), 1280)
        if f is None:
            return "view", None
        return frame_people(f)

    def _media_for(self, name):
        src = Path(self.p["files"][name])
        prox = self._proxy_path(src)
        return media_url(prox if prox.exists() and self.proxy_state.get(name) == "xong" else src)

    def scene_detail(self, i):
        """What a storyboard tile is made of, for the tile editor."""
        if not self.p or not self.p.get("spec") or int(i) >= len(self.p["spec"]["scenes"]):
            return {"error": "Phong cách vừa đổi — bấm “Dựng video mẫu” lại nhé."}
        p = self.p
        sc = p["spec"]["scenes"][int(i)]
        typ = sc.get("type", "clip")
        P = self._period()
        slots = []
        if typ in ("clip", "print", "title", "endcard", "masktitle") or (typ in ("camera", "cards") and sc.get("src")):
            if typ in ("camera", "cards"):
                slots.append({"key": "main", "idx": 0, "src": sc["src"], "in": float(sc.get("in", 0)),
                              "mode": "point", "label": "Cảnh nền"})
            elif typ == "print":
                dur = float(sc.get("freeze", 2)) * P
            else:
                dur = float(sc.get("beats", 1)) * P * float(sc.get("speed", 1.0))
            if typ not in ("camera", "cards"):
                slots.append({"key": "main", "idx": 0, "src": sc["src"], "in": float(sc.get("in", 0)),
                              "dur": round(dur, 3), "mode": "range",
                              "label": "Cảnh trong chữ" if typ == "masktitle" else "Đoạn video"})
            for k, sh in enumerate(sc.get("stack") or []):
                slots.append({"key": "stack", "idx": k, "src": sh["src"], "in": float(sh.get("in", 0)),
                              "mode": "point", "label": f"Ảnh in {k + 1}"})
        for key, name in (("shots", "Thẻ" if typ == "cards" else "Ảnh"), ("double", "Chồng hình")):
            for k, sh in enumerate(sc.get(key) or []):
                slots.append({"key": key, "idx": k, "src": sh["src"], "in": float(sh.get("in", 0)),
                              "mode": "point", "label": f"{name} {k + 1}"})
        files = []
        for n, f in p["files"].items():
            if Path(f).suffix.lower() in IMAGE_EXT:
                continue
            info = (p.get("info") or {}).get(n) or {}
            files.append({"name": n, "file": Path(f).name, "url": self._media_for(n), "dur": info.get("dur", 0),
                          "thumb": self._file_thumb(n, Path(f))})
        for sl in slots:
            sl["url"] = self._media_for(sl["src"])
        lab = self._scene_list()[int(i)]
        return {"i": int(i), "type": typ, "label": lab["label"], "beats": sc.get("beats"),
                "sec": round(float(sc.get("beats", 1)) * P, 2), "slots": slots, "files": files}

    def set_slots(self, i, edits):
        """edits: [{key, idx, src, in}] for scene i. Re-detects people, fixes the cutout moves
        and re-renders the tiles that changed."""
        p = self.p
        if not p or not p.get("spec"):
            return {"error": "Phong cách vừa đổi — bấm “Dựng video mẫu” lại nhé."}
        i = int(i)
        S = p["spec"]["scenes"]
        sc = S[i]
        P = self._period()
        for e in edits or []:
            name, t = e["src"], max(0.0, float(e["in"]))
            if name not in p["files"]:
                continue
            if e["key"] == "main":
                sc["src"], sc["in"] = name, round(t, 3)
                if sc.get("type") == "camera":
                    sc["bg"] = {"src": name, "in": round(t, 3)}
                at = t + (float(sc["sticker"]["beat"]) * P if sc.get("sticker") else 0.0)
                if sc.get("type") == "print":
                    at = t + float(sc.get("freeze", 2)) * P
                kind, box = self._detect(name, at)
                sc["_box"], sc["_kind"] = box, kind
                sc.pop("_m", None)
                sc.pop("bright", None)
            else:
                sh = sc[e["key"]][int(e["idx"])]
                sh["src"], sh["in"] = name, round(t, 3)
                kind, box = self._detect(name, t)
                if box:
                    sh["box"] = box
                else:
                    sh.pop("box", None)
                sh.pop("_m", None)
                sh.pop("bright", None)
        self._refresh_transitions()
        p["locked"] = False
        self.save()
        todo = [i] + ([i + 1] if i + 1 < len(S) else [])

        def job():
            frames = self._render_tiles(todo, lambda f, m: self._prog(f, m))
            return {"frames": frames, "scenes": self._scene_list()}
        return self._run("tile", job)

    def _render_tiles(self, which, prog):
        """Storyboard frames: all tiles (which=None) or only some of them."""
        from tedit.render import Timeline, make_ctx
        p = self.p
        spec = self._spec_for_render()
        used = sorted({s.get("src") for s in spec["scenes"] if s.get("src")} |
                      {sh["src"] for s in spec["scenes"] for k in ("shots", "double", "stack")
                       for sh in (s.get(k) or [])})
        self._wait_proxies([u for u in used if u in p["files"]])
        W, H = map(int, spec["format"].split("x"))
        ctx, _, _ = make_ctx(spec, Path(p["dir"]), W, H, 60, 60)
        tl = Timeline(spec, ctx)
        if which is None:
            self.raw = {}
        frames = list(p.get("storyboard") or [])
        n = len(tl.scenes)
        frames = (frames + [None] * n)[:n]
        idx = list(range(n)) if which is None else [k for k in which if k < n]
        for c, k in enumerate(idx):
            if self._cancel:
                raise RuntimeError("cancelled")
            prog(c / max(1, len(idx)), f"Tách nền & dựng khung hình {c + 1}/{len(idx)}…")
            s = tl.scenes[k]
            typ = s.spec.get("type", "clip")
            if typ in ("bigtitle", "filmroll", "camera", "collage", "print", "title", "masktitle", "cards", "endcard"):
                T = s.t0 + s.length * (0.62 if typ != "print" else 0.75)
            else:
                T = s.beat_t + min(0.18, 0.4 * s.length)
            img = tl.frame(T)
            small = cv2.resize(np.clip(img, 0, 1), (W // 2, H // 2), interpolation=cv2.INTER_AREA)
            self.raw[k] = (small, T)
            frames[k] = self._sb_jpg(k)
        p["storyboard"] = frames
        self.save()
        return frames

    def _scene_list(self):
        spec = self.p["spec"]
        label = {"bigtitle": "Tiêu đề + nhảy ảnh", "filmroll": "Dải phim", "camera": "Máy ảnh lật ảnh",
                 "print": "Ảnh in kết", "title": "Chữ kết", "collage": "Ghép ảnh",
                 "masktitle": "Chữ lồng cảnh", "cards": "Thẻ vòm xếp chồng", "endcard": "Cảnh kết + chữ nhỏ"}
        trn = {"pop": "người bật ra", "subject": "người vào trước", "subject_out": "người bay ra",
               "flash": "chớp sáng", "zoom": "zoom", "whip": "lia", "slash": "chém chéo", "strips": "dải ngang",
               "cut": "cắt", "carry": "vật bay vào", "echo": "người kéo vệt", None: ""}
        out = []
        for i, s in enumerate(spec["scenes"]):
            out.append({"i": i, "type": s.get("type", "clip"),
                        "label": label.get(s.get("type"), "Cảnh" + (" + sticker" if s.get("sticker") else "")),
                        "beats": s.get("beats"), "tr": trn.get((s.get("tr") or {}).get("type"), "")})
        return out

    # ---------- background tasks
    def status(self):
        t = dict(self.task)
        t["proxy"] = self.proxy_state
        return t

    def cancel(self):
        self._cancel = True
        return True

    def _run(self, name, fn):
        if not self.task["done"]:
            return {"error": "Đang bận việc khác, đợi xíu."}
        self.task = {"name": name, "pct": 0, "msg": "Bắt đầu…", "eta": None, "error": None, "done": False, "result": None}
        self._cancel = False

        def go():
            try:
                self.task["result"] = fn()
            except Exception as e:
                print(f"[task] {name} failed:", flush=True)
                traceback.print_exc()
                sys.stdout.flush()
                self.task["error"] = "Đã huỷ." if str(e) == "cancelled" else f"Lỗi: {e}"
            self.task["done"] = True
        threading.Thread(target=go, daemon=True).start()
        return {"ok": True}

    def _prog(self, pct, msg=None, eta=None):
        self.task["pct"] = float(pct)
        if msg:
            self.task["msg"] = msg
        self.task["eta"] = eta

    def _wait_proxies(self, names):
        while True:
            left = [n for n in names if self.proxy_state.get(n) != "xong"]
            if not left or self._cancel:
                return
            bad = [n for n in left if self.proxy_state.get(n) == "lỗi"]
            if bad:
                raise RuntimeError("Không đọc được video: " + ", ".join(bad))
            for n in left:
                if n not in [q[0] for q in self.proxy_q] and self.proxy_state.get(n) != "đang làm":
                    self._queue_proxy(n)
            self._prog(self.task["pct"], f"Đang chuẩn bị video ({len(names) - len(left)}/{len(names)})…")
            time.sleep(0.5)

    def build_storyboard(self):
        def job():
            frames = self._render_tiles(None, lambda f, m: self._prog(f, m))
            return {"frames": frames}
        return self._run("storyboard", job)

    def _sb_jpg(self, i, look=None, width=None, tag="sb"):
        from tedit.looks import apply
        small, T = self.raw[i]
        img = apply(small.copy(), int(round(T * 24)), look or self.p["look"])
        u8 = (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)
        name = f"{tag}_{Path(self.p['dir']).name}_{i}.jpg".replace(" ", "_")
        path = THUMBS / name
        to_jpg(u8, path, width)
        return thumb_url(path)

    def lock_scenes(self, locked=True):
        self.p["locked"] = bool(locked)
        self.save()
        return self.state()

    # ---------- LUTs
    def _import_lut(self, src):
        from tedit.lut import parse_cube
        src = Path(src)
        parse_cube(src)  # raises with a readable message if it is not a usable .cube
        dst = LUTDIR / src.name
        if dst.exists() and dst.read_bytes() != src.read_bytes():
            k = 2
            while (LUTDIR / f"{src.stem} {k}{src.suffix}").exists():
                k += 1
            dst = LUTDIR / f"{src.stem} {k}{src.suffix}"
        if not dst.exists():
            shutil.copy2(src, dst)
        return dst

    def pick_lut(self):
        import webview
        r = self.window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                           file_types=("LUT (*.cube)", "Tất cả (*.*)"))
        res = self.add_files(list(r or []))
        return res

    def list_luts(self):
        """The LUT library, each previewed on the same storyboard frame as the colour presets."""
        out = []
        keys = sorted(self.raw) if self.raw else []
        pick = keys[min(len(keys) - 1, max(0, len(keys) // 2))] if keys else None
        for f in sorted(LUTDIR.glob("*.cube"), key=lambda x: x.name.lower()):
            th = None
            if pick is not None:
                try:
                    th = self._sb_jpg(pick, {"preset": "goc", "lut": str(f), "lut_mix": 1.0}, 320,
                                      tag="lut_" + re.sub(r"\W+", "_", f.stem))
                except Exception:
                    th = None
            out.append({"path": str(f), "name": f.stem, "thumb": th})
        return {"luts": out, "current": (self.p.get("look") or {}).get("lut")}

    def remove_lut(self, path):
        f = Path(path)
        if f.parent == LUTDIR and f.exists():
            f.unlink()
        lk = self.p.get("look") or {}
        if lk.get("lut") == str(f):
            lk.pop("lut", None)
            self.save()
        return self.list_luts()

    def look_previews(self):
        """Every preset on one representative storyboard frame."""
        if not self.raw:
            return {"error": "Chưa có khung hình xem trước."}
        keys = sorted(self.raw)
        pick = keys[min(len(keys) - 1, max(0, len(keys) // 2))]
        out = {}
        for lk in looks_mod.LOOKS:
            out[lk] = self._sb_jpg(pick, {"preset": lk}, 320, tag=f"look_{lk}")
        return out

    def set_look(self, look):
        self.p["look"] = look
        self.save()
        frames = [self._sb_jpg(i) for i in sorted(self.raw)] if self.raw else []
        return {"frames": frames}

    def set_text(self, text):
        self.p["text"] = {k: (v or "").strip() for k, v in (text or {}).items()}
        self.save()
        return self.state()

    def set_tstyle(self, st=None):
        """The user's font / colour / effect for the title (None = the style's own look)."""
        if st:
            keep = ("font", "color", "effect", "outline", "shadow", "glow", "size", "pos")
            st = {k: st[k] for k in keep if k in st}
        self.p["tstyle"] = st or None
        self.save()
        return self.state()

    def preview_text(self):
        """A short moving clip of every scene that carries the title, so effects can be judged."""
        def job():
            from tedit.render import Timeline, make_ctx, finish
            from tedit import textfx
            p = self.p
            spec = self._spec_for_render()
            W, H = map(int, spec["format"].split("x"))
            w, h = W // 2, H // 2
            ctx, _, _ = make_ctx(spec, Path(p["dir"]), w, h, 30, 60)
            tl = Timeline(spec, ctx)
            vids = []
            todo = [s for s in tl.scenes if s.spec.get("type") in ("bigtitle", "title", "masktitle")
                    or (s.spec.get("type") == "endcard" and s.spec.get("caption"))]
            if not todo:
                return {"videos": []}
            stamp = int(time.time())
            for n, s in enumerate(todo):
                if s.spec.get("type") == "title":
                    t0 = s.t0 + s.bt(float(s.spec.get("beat", 1))) - 0.3
                    t1 = min(s.t0 + s.length, t0 + 3.2)
                elif s.spec.get("type") == "endcard":
                    t0 = s.t0 + s.bt(float(s.spec.get("cap_beat", 1))) - 0.3
                    t1 = min(s.t0 + s.length, t0 + 3.0)
                else:
                    t0, t1 = s.t0, s.t0 + min(s.length, 3.6)
                out = CACHE / f"txtprev_{stamp}_{n}.mp4"
                cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
                       "-r", "30", "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                       "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
                pr = subprocess.Popen(cmd, stdin=subprocess.PIPE)
                nf = int((t1 - t0) * 30)
                for k in range(nf):
                    if self._cancel:
                        pr.stdin.close(); pr.wait()
                        raise RuntimeError("cancelled")
                    T = t0 + k / 30
                    img = finish(tl.frame(T), spec, T)
                    pr.stdin.write((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8).tobytes())
                    self._prog((n + (k + 1) / nf) / len(todo), "Đang dựng bản xem thử chữ…", None)
                pr.stdin.close()
                pr.wait()
                vids.append(media_url(out))
            for old in CACHE.glob("txtprev_*.mp4"):  # keep the cache small
                if not old.name.startswith(f"txtprev_{stamp}_"):
                    old.unlink(missing_ok=True)
            return {"videos": vids}
        return self._run("text", job)

    def preview_text_frames(self):
        """Re-render the storyboard frames that carry the title."""
        def job():
            from tedit.render import Timeline, make_ctx
            p = self.p
            spec = self._spec_for_render()
            W, H = map(int, spec["format"].split("x"))
            ctx, _, _ = make_ctx(spec, Path(p["dir"]), W, H, 60, 60)
            tl = Timeline(spec, ctx)
            out = {}
            for i, s in enumerate(tl.scenes):
                typ = s.spec.get("type", "clip")
                if typ in ("bigtitle", "title", "print", "masktitle", "endcard"):
                    T = s.t0 + s.length * (0.62 if typ in ("bigtitle", "masktitle") else 0.8)
                    img = tl.frame(T)
                    small = cv2.resize(np.clip(img, 0, 1), (W // 2, H // 2), interpolation=cv2.INTER_AREA)
                    self.raw[i] = (small, T)
                    out[i] = self._sb_jpg(i, tag="txt")
            return {"frames": out}
        return self._run("text", job)

    def render(self, kind="final", extras=None):
        extras = extras or {}

        def job():
            from tedit.render import render as do_render
            p = self.p
            if not p.get("spec"):  # style changed (or never built): build the template first
                if not p["music"]:
                    raise RuntimeError("Chưa có nhạc.")
                ms = self._auto_moments(lambda f, m: self._prog(0.3 * f, m or "Dựng video mẫu…"))
                if not any(m["kind"] == "person" for m in ms):
                    raise RuntimeError("Không thấy mặt người trong footage — cần ít nhất 1 cảnh có người.")
                r = self.make_plan()
                if r.get("error"):
                    raise RuntimeError(r["error"])
            spec = self._spec_for_render()
            res = int(extras.get("res") or 1080) if kind == "final" else 1080
            if res not in (1080, 1440, 2160):
                res = 1080
            spec["res"] = res
            p["res"] = res
            used = sorted({m["src"] for m in p["moments"]})
            self._wait_proxies(used)
            if res > 1080:  # 2K/4K proxies, made up front so progress is visible
                from tedit.media import Library, make_proxy
                lib = Library(".", ".", 1, 1, 60, proxy_dir=PROXY, long_side=res * 16 // 9)
                for i, name in enumerate(used):
                    src = Path(p["files"][name])
                    if src.suffix.lower() in IMAGE_EXT:
                        continue
                    if self._cancel:
                        raise RuntimeError("cancelled")
                    self._prog(0.02 + 0.3 * i / max(1, len(used)),
                               f"Chuẩn bị video {'2K' if res == 1440 else '4K'} ({i + 1}/{len(used)})…", None)
                    make_proxy(src, lib.proxy_path(src), lib.long_side, 60)
            out_dir = Path(p["dir"]) / "out"
            out_dir.mkdir(exist_ok=True)
            # a new file every time: overwriting a video QuickTime still has open leaves it
            # showing one frozen frame while the new audio plays
            stamp = datetime.now().strftime("%H%M%S")
            nm = safe_name(p["name"]).replace(" ", "_")
            tag = {1080: "1080p", 1440: "2K", 2160: "4K"}[res]
            out = out_dir / (f"{nm}_nhap_{stamp}.mp4" if kind == "draft" else f"{nm}_{p['style']}_{tag}_{stamp}.mp4")
            final_out, out = out, out.with_name("." + out.stem + ".dang-render.mp4")
            yaml.safe_dump(spec, open(Path(p["dir"]) / "edit.yaml", "w", encoding="utf-8"), allow_unicode=True, sort_keys=False)

            base = 0.32 if res > 1080 else 0.05

            def prog(f, eta):
                self._prog(base + (0.95 - base) * f,
                           (f"Đang render {tag}…" if kind == "final" else "Đang dựng bản nháp…"), eta)
            self._prog(0.02, "Tách nền & trộn âm thanh…")
            try:
                do_render(Path(p["dir"]) / "edit.yaml", out, draft=(kind == "draft"), progress=prog,
                          cancel=lambda: self._cancel, spec=spec)
            except BaseException:
                out.unlink(missing_ok=True)
                raise
            os.replace(out, final_out)
            out = final_out
            res = {"video": str(out)}
            if kind == "final":
                p.setdefault("outputs", []).insert(0, str(out))
                if extras.get("no_music") or extras.get("capcut"):
                    from tedit.export import capcut_pack, no_music
                    if extras.get("capcut"):
                        pack = out_dir / f"{out.stem}_capcut"
                        capcut_pack(spec, p["dir"], out, pack,
                                    progress=lambda f, m: self._prog(0.95 + 0.05 * f, m))
                        res["capcut"] = str(pack)
                    elif extras.get("no_music"):
                        self._prog(0.96, "Bản không nhạc…")
                        nm_out = out.with_name(out.stem + "_khong_nhac.mp4")
                        no_music(spec, p["dir"], out, nm_out)
                        res["no_music"] = str(nm_out)
                self.save()
            self._prog(1.0, "Xong!")
            subprocess.run(["open", str(out)])  # the user wants finished videos opened
            return res
        return self._run(kind, job)

    def open_path(self, path):
        subprocess.run(["open", "-R", str(path)] if Path(path).is_file() else ["open", str(path)])
        return True

    def play(self, path):
        subprocess.run(["open", str(path)])
        return True


# ======================================================================= errors -> UI + log
def _guard(fn):
    import functools

    @functools.wraps(fn)
    def w(*a, **k):
        try:
            return fn(*a, **k)
        except Exception as e:
            print(f"[api] {fn.__name__} failed:", flush=True)
            traceback.print_exc()
            sys.stdout.flush()
            return {"error": f"Lỗi ({fn.__name__}): {e}"}
    return w


for _n, _f in list(vars(Api).items()):
    if callable(_f) and not _n.startswith("_"):
        setattr(Api, _n, _guard(_f))


# ======================================================================= main
def main():
    import webview
    from webview.dom import DOMEventHandler
    port = start_server()
    api = Api()
    win = webview.create_window("Dựng Clip", f"http://127.0.0.1:{port}/ui/index.html", js_api=api,
                                width=1360, height=880, min_size=(1100, 720), background_color="#121214")
    api.window = win

    def on_drop(e):
        files = (e.get("dataTransfer") or {}).get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if not paths or not api.p:
            return
        res = api.add_files(paths)
        win.evaluate_js(f"window.app && app.onDropped({json.dumps(res, ensure_ascii=False)})")

    def bind():
        win.dom.document.events.dragenter += DOMEventHandler(lambda e: None, True, True)
        win.dom.document.events.dragover += DOMEventHandler(lambda e: None, True, True, debounce=500)
        win.dom.document.events.drop += DOMEventHandler(on_drop, True, True)

    win.events.loaded += bind
    webview.start(debug=bool(os.environ.get("DUNGCLIP_DEBUG")))


if __name__ == "__main__":
    main()
