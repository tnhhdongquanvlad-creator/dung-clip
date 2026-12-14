"""Turn the user's hand-picked moments + a music track into an edit spec for a style.

moment = {"src": name, "t": seconds, "kind": "person" | "view", "box": [x0,y0,x1,y1] | None}
The user's order is the story order. Person moments get the cutout moves; view moments
(no people) fill the film strip, photo stacks and B-roll cuts.
"""
import math
from pathlib import Path

import numpy as np

from .audio import analyze

STYLES = {
    "nhay-anh": {"name": "Phong cách nhảy ảnh",
                 "desc": "Cắt dồn theo beat, mỗi lần chuyển cảnh đều có người tách nền bật ra, "
                         "máy ảnh lật ảnh, chữ cuối video.",
                 "text": [{"id": "title1", "label": "Chữ cuối – dòng 1", "ph": "VD: Vlog"},
                          {"id": "title2", "label": "Chữ cuối – dòng 2", "ph": "VD: Khe Sanh"}]},
    "phim-cu": {"name": "Intro phim cũ",
                "desc": "Chữ to vàng, người đứng trước chữ, nhảy ảnh mỗi beat, dải phim chạy, "
                        "hạt phim; kết bằng ảnh in.",
                "text": [{"id": "small", "label": "Dòng nhỏ phía trên", "ph": "VD: VLOG"},
                         {"id": "big", "label": "Tiêu đề lớn", "ph": "VD: KHE SANH"}]},
    "long-canh": {"name": "Chữ lồng cảnh",
                  "desc": "Chữ to lồng cảnh rồi bay xuyên qua chữ, vật/người bay vào trước cảnh, "
                          "người kéo vệt bóng, máy ảnh lật cảnh, thẻ vòm xếp chồng, màu điện ảnh; "
                          "kết bằng cảnh rộng với chữ nhỏ.",
                  "text": [{"id": "big", "label": "Chữ lồng cảnh (to, đầu video)", "ph": "VD: KHE SANH"},
                           {"id": "sub", "label": "Dòng nhỏ dưới chữ to", "ph": "VD: QUẢNG TRỊ"},
                           {"id": "end", "label": "Chữ nhỏ cảnh cuối", "ph": "VD: Quảng Trị, 2026"}]},
}


# ======================================================================= music
def music_info(path, cache_dir):
    """BPM, full beat grid, drop beat and whether a quiet pause bar precedes it."""
    import librosa
    path = Path(path)
    y, sr = librosa.load(str(path), sr=22050, mono=True)
    dur = len(y) / sr
    grid = analyze(path, 0.0, round(dur, 2), None, cache=Path(cache_dir) / f"beats_{path.stem}.json")
    beats = grid.times
    hop = 512
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop)[0]
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    low = S[freqs < 160].mean(axis=0)
    ft = librosa.frames_to_time(np.arange(len(rms)), sr=sr, hop_length=hop)
    e = np.zeros(len(beats))
    for i, t in enumerate(beats):
        a, b = np.searchsorted(ft, t), np.searchsorted(ft, t + grid.period)
        if b > a:
            e[i] = 0.6 * rms[a:b].mean() / (rms.mean() + 1e-9) + 0.4 * low[a:b].mean() / (low.mean() + 1e-9)
    n = len(beats)
    scores = {}
    for d in range(12, n - 20):
        if beats[d] < 7.0 or beats[d] > dur - 14:
            continue
        after = e[d:d + 8].mean()
        before = e[d - 4:d].mean()
        prev = e[d - 12:d - 4].mean()
        scores[d] = (after - before) + 0.35 * (after - prev) + 0.25 * after
    if scores:
        # a drop opens one of the loudest sections of the song...
        w16 = {d: e[d:d + 16].mean() for d in scores}
        loud_cut = np.quantile(list(w16.values()), 0.75)
        cand = {d: e[d:d + 8].mean() - e[d - 4:d].mean() for d in scores if w16[d] >= loud_cut}
        if not cand:
            cand = scores
        best = max(cand.values())
        # ...and songs drop more than once: take the FIRST one nearly as strong as the best
        drop = min(d for d, v in cand.items() if v >= 0.7 * best)
        # snap to the strongest neighbour within half a bar
        drop = max(range(max(12, drop - 2), drop + 3), key=lambda d: scores.get(d, -1e9))
    else:
        drop = min(n - 1, 16)
    pause = bool(e[drop - 4:drop].mean() < 0.8 * e[drop - 12:drop - 4].mean()) if drop >= 12 else False
    return {"bpm": round(grid.bpm, 2), "period": grid.period, "dur": round(dur, 2),
            "drop_beat": int(drop), "drop_t": round(float(beats[drop]), 2), "pause": pause,
            "beats": [round(float(b), 4) for b in beats]}


# ======================================================================= helpers
def _shot(m, **kw):
    d = {"src": m["src"], "in": round(max(0.0, float(m["t"])), 3)}
    if m.get("box"):
        d["box"] = m["box"]
    if m.get("bright"):
        d["bright"] = m["bright"]
    d.update(kw)
    return d


def _cut_spec(m, beats, tr, period, sticker=None):
    s = {"src": m["src"], "in": round(max(0.0, float(m["t"])), 3), "beats": beats, "_m": m["id"]}
    sp = _speed_for(m, beats, period) if not sticker else None
    if sp:
        s["speed"] = sp
    if m.get("bright"):
        s["bright"] = m["bright"]
    if tr:
        s["tr"] = tr
    if sticker:
        s["sticker"] = sticker
        s["in"] = round(max(0.0, float(m["t"]) - sticker["beat"] * period), 3)  # freeze lands on t
    return s


def _tr_for(prev, m, k):
    """Transition into moment m (cycle the cutout moves on people)."""
    if m["kind"] != "person":
        return {"type": ["slash", "whip", "flash"][k % 3]} if k % 3 != 1 else {"type": "whip", "dir": "left" if k % 2 else "right"}
    cyc = k % 4
    if cyc in (0, 2):
        return {"type": "pop", "box": m.get("box")}
    if cyc == 1:
        return {"type": "subject", "beats_before": 0.5, "box": m.get("box")}
    if prev is not None and prev["kind"] == "person":
        return {"type": "subject_out", "dir": "left" if k % 8 == 3 else "right", "box": prev.get("box")}
    return {"type": "pop", "box": m.get("box")}


def _seg_lengths(ms, beats, P):
    """Scene lengths (beats) for moments ms, following the user's segment durations,
    summing exactly to `beats`."""
    n = len(ms)
    if n == 0:
        return []
    want = [min(4, max(1, int(round(((m.get("t_end") or (m["t"] + 1.5 * P)) - m["t"]) / P)))) for m in ms]
    L = list(want)
    while sum(L) > beats and max(L) > 1:
        i = max(range(n), key=lambda k: (L[k], -k))
        L[i] -= 1
    k = 0
    while sum(L) < beats:  # stretch the ones the user gave the most room first
        order = sorted(range(n), key=lambda j: (L[j] - want[j], -want[j]))
        L[order[k % n] if L[order[k % n]] < 6 else order[0]] += 1
        k += 1
    return L


def _speed_for(m, beats, P):
    """Slow a short segment down so it fills its scene instead of running past the out-point."""
    if not m.get("t_end"):
        return None
    dur = m["t_end"] - m["t"]
    need = beats * P
    if dur >= need * 0.95:
        return None
    return round(max(0.5, dur / need), 3)


def _lengths(n_scenes, beats):
    """Split `beats` into n scene lengths of 1-2 beats, 2s near the start of a phrase."""
    if n_scenes <= 0:
        return []
    base = [1] * n_scenes
    extra = beats - n_scenes
    i = 0
    order = list(range(0, n_scenes, 3)) + list(range(1, n_scenes, 3)) + list(range(2, n_scenes, 3))
    while extra > 0 and order:
        j = order[i % len(order)]
        base[j] += 1
        extra -= 1
        i += 1
    return base


# ======================================================================= styles
def plan(style, moments, music, fmt, target_s=24.0, text=None):
    """moments: list (story order) with ids. music: music_info() + {"file": path}."""
    text = text or {}
    P = music["period"]
    drop = music["drop_beat"]
    pre = min(16, drop)  # beats before the drop shown
    start_beat = drop - pre
    total = max(pre + 16, int(round(target_s / P)))
    persons = [m for m in moments if m["kind"] == "person"]
    if not persons:
        raise ValueError("Cần ít nhất 1 khoảnh khắc có người để tách nền.")
    spec = {"format": fmt, "fps": 60, "motion_blur": 4, "tail": 0.2, "start_beat": start_beat,
            "music": {"file": music["file"], "start": 0, "nudge": -0.02, "analyze_dur": music["dur"]},
            "scenes": []}
    S = spec["scenes"]
    queue = list(moments)

    def take(kind=None):
        for i, m in enumerate(queue):
            if kind is None or m["kind"] == kind:
                return queue.pop(i)
        return None

    if style == "phim-cu":
        spec["look"] = {"preset": "phim-cu"}
        tb = pre - 4 if pre >= 8 else pre
        title_people = [m for m in moments if m["kind"] == "person"][:tb]
        every = 1 if len(title_people) >= tb else max(1, math.ceil(tb / max(1, len(title_people))))
        n_t = math.ceil(tb / every)
        title_people = (title_people * n_t)[:n_t]
        for m in title_people:
            if m in queue:
                queue.remove(m)
        S.append({"type": "bigtitle", "beats": tb, "every": every, "small": text.get("small", ""),
                  "big": text.get("big", ""), "width": 0.8, "y": 0.54, "dim": 0.22,
                  "shots": [_shot(m, _m=m["id"]) for m in title_people]})
        if pre >= 8:
            pool = [m for m in moments if m["kind"] == "view"] or moments
            strip = (pool * 7)[:7]
            dbl = (pool[-2:] if len(pool) >= 2 else (pool * 2))[:2]
            S.append({"type": "filmroll", "beats": 4,
                      "shots": [_shot(m, _m=m["id"]) for m in strip],
                      "double": [_shot(m, _m=m["id"]) for m in dbl]})
            for m in strip + dbl:  # views shown in the strip are used up
                if m in queue and m["kind"] == "view":
                    queue.remove(m)
        ending_beats = 10
        body = total - pre - ending_beats
        last = None
        for m in reversed(queue):
            if m["kind"] == "person":
                last = m
                break
        if last:
            queue.remove(last)
        _body(S, queue, body, P, first_tr={"type": "flash"})
        end_m = last or persons[-1]
        stack = (title_people or persons)[:4]
        S.append({"type": "print", "src": end_m["src"], "in": round(float(end_m["t"]), 3),
                  "beats": ending_beats, "freeze": 2, "_m": end_m["id"],
                  "tr": {"type": "subject_out", "dir": "left", "box": S[-1].get("tr", {}).get("box")}
                  if S and S[-1].get("src") else {"type": "flash"},
                  "stack": [_shot(m, pos=pos, rot=rot, _m=m["id"]) for m, (pos, rot) in
                            zip(stack, [([0.2, 0.3], -8), ([0.8, 0.28], 7), ([0.19, 0.73], 6), ([0.81, 0.74], -9)])]})
    elif style == "long-canh":
        _plan_long_canh(spec, queue, moments, persons, pre, total, P, text)
    else:  # nhay-anh
        spec["look"] = {"preset": "tu-nhien"}
        build = pre - 4 if pre >= 8 else pre
        n_build = max(1, min(len(queue) // 3, build))
        build_ms = queue[:n_build]
        lens = _seg_lengths(build_ms, build, P)
        prev = None
        for k, L in enumerate(lens):
            m = take()
            if m is None:
                break
            S.append(_cut_spec(m, L, _tr_for(prev, m, k) if S else None, P))
            prev = m
        if pre >= 8:  # pause bar: freeze the subject as a sticker
            m = take("person") or persons[0]
            S.append(_cut_spec(m, 4, {"type": "pop", "box": m.get("box")} if S else None, P,
                               sticker={"beat": 0.3, "hold": 3.45, "box": m.get("box")}))
        ending_beats = 8
        body = total - pre - ending_beats
        end_m = None
        for m in reversed(queue):
            if m["kind"] == "person":
                end_m = m
                break
        if end_m:
            queue.remove(end_m)
        end_m = end_m or persons[-1]
        # camera montage in the middle if there is footage to spare
        cam = None
        if len(queue) >= 14:
            cam_moments = queue[len(queue) // 2 - 4: len(queue) // 2 + 4]
            for m in cam_moments:
                queue.remove(m)
            cam = {"type": "camera", "beats": 8, "every": 0.5, "zoom_beats": 1.5, "tr": {"type": "strips"},
                   "shots": [_shot(m, _m=m["id"]) for m in cam_moments]}
            body -= 8
        _body(S, queue, body, P, first_tr={"type": "zoom"}, insert_mid=cam)
        spec["_stack"] = [_shot(m, pos=pos, rot=rot, _m=m["id"]) for m, (pos, rot) in
                          zip(persons[:4], [([0.2, 0.3], -8), ([0.8, 0.28], 7), ([0.19, 0.73], 6), ([0.81, 0.74], -9)])]
        if text.get("title1") or text.get("title2"):
            lines = [x for x in (text.get("title1"), text.get("title2")) if x]
            S.append({"type": "title", "src": end_m["src"], "in": round(float(end_m["t"]), 3),
                      "beats": ending_beats, "beat": 1.25, "mode": "text", "text": lines, "y": 0.26,
                      "width": 0.62, "bg_blur": 0, "bg_dim": 0.06, "_m": end_m["id"],
                      "tr": {"type": "subject_out", "dir": "left", "box": None}})
        else:
            S.append({"type": "print", "src": end_m["src"], "in": round(float(end_m["t"]), 3),
                      "beats": ending_beats, "freeze": 2, "_m": end_m["id"],
                      "tr": {"type": "subject_out", "dir": "left"},
                      "stack": [_shot(m, pos=pos, rot=rot, _m=m["id"]) for m, (pos, rot) in
                                zip(persons[:4], [([0.2, 0.3], -8), ([0.8, 0.28], 7), ([0.19, 0.73], 6), ([0.81, 0.74], -9)])]})
    fix_boxes(spec, moments)
    if style == "long-canh":
        _lc_fix(spec, moments)
    return spec


def _lc_fix(spec, moments):
    """subject_out only after a person shot; elsewhere the incoming shot's object drops in."""
    by_id = {m["id"]: m for m in moments}
    S = spec["scenes"]
    for i in range(1, len(S)):
        tr = S[i].get("tr") or {}
        if tr.get("type") != "subject_out":
            continue
        prev = S[i - 1]
        pm = by_id.get(prev.get("_m"))
        ok = prev.get("type", "clip") == "clip" and pm is not None and pm["kind"] == "person"
        if not ok:
            if S[i].get("type", "clip") in ("clip", "endcard"):
                m = by_id.get(S[i].get("_m"))
                S[i]["tr"] = {"type": "carry", "from": "top", "beats_before": 0.5,
                              "box": m.get("box") if m else None,
                              "outline": THIN if m and m["kind"] == "person" else 0}
            else:
                S[i]["tr"] = {"type": "slash"}


# ======================================================================= chữ lồng cảnh
THIN = 4  # px outline at 1080: the reference uses a fine white line, not a fat sticker ring


def _tr_lc(prev, m, k):
    """Every change lifts something: carry / echo / pop / subject (+ bands) / subject_out."""
    if m["kind"] == "person":
        cyc = k % 5
        if cyc == 0:
            return {"type": "echo", "dir": "left" if k % 2 else "right", "box": m.get("box"), "outline": THIN}
        if cyc == 1:
            return {"type": "carry", "from": "bottom", "beats_before": 0.5, "box": m.get("box"), "outline": THIN}
        if cyc == 2:
            return {"type": "pop", "box": m.get("box"), "outline": THIN, "hold": 0.5}
        if cyc == 3:
            return {"type": "subject", "beats_before": 0.5, "n": 3, "box": m.get("box"), "outline": THIN}
        if prev is not None and prev["kind"] == "person":
            return {"type": "subject_out", "dir": "left" if k % 2 else "right", "outline": THIN}
        return {"type": "echo", "dir": "right", "box": m.get("box"), "outline": THIN}
    # a view: its main object drops in first (no box = the salient object), or the last person leaves
    if prev is not None and prev["kind"] == "person" and k % 2 == 0:
        return {"type": "subject_out", "dir": "left" if k % 4 == 0 else "right", "outline": THIN}
    return {"type": "carry", "from": ["top", "left", "right"][k % 3], "beats_before": 0.5}


def _plan_long_canh(spec, queue, moments, persons, pre, total, P, text):
    spec["look"] = {"preset": "dien-anh"}
    S = spec["scenes"]
    views = [m for m in queue if m["kind"] == "view"]
    viv = lambda m: m.get("vivid") or 0.0  # noqa: E731
    # ending: the most colourful wide view from the second half of the trip (sunsets come late)
    late = views[len(views) // 2:] or views
    end_m = max(late, key=viv) if late else persons[-1]
    queue.remove(end_m)
    # title: the words are windows onto the most colourful remaining wide view
    rest_v = [m for m in queue if m["kind"] == "view"]
    title_m = max(rest_v, key=viv) if rest_v else queue[0]
    queue.remove(title_m)
    tb = min(6, pre) if pre >= 4 else pre
    S.append({"type": "masktitle", "src": title_m["src"], "in": round(float(title_m["t"]), 3),
              "beats": tb, "zoom_beats": 1.0 if tb >= 4 else 0.75, "text": text.get("big", ""),
              "sub": text.get("sub", ""), "_m": title_m["id"]})
    k = 0
    prev = title_m
    rest = pre - tb
    if rest > 0:
        n = max(1, min(len(queue) // 3, rest))
        for L in _seg_lengths(queue[:n], rest, P):
            m = queue.pop(0)
            S.append(_cut_spec(m, L, _tr_lc(prev, m, k), P))
            prev, k = m, k + 1
    ending_beats = 8
    body = total - pre - ending_beats
    # blocks: camera montage (8 beats) and arch cards (6 beats) if there is footage to spare
    cam = cards = None
    if len(queue) >= 14 and body >= 18:
        mid = len(queue) // 3
        cam_ms = queue[mid:mid + 7]
        for m in cam_ms:
            queue.remove(m)
        bg = next((m for m in cam_ms if m["kind"] == "view"), cam_ms[0])
        shots = [m for m in cam_ms if m is not bg]
        cam = {"type": "camera", "beats": 8, "every": 0.5, "zoom_beats": 1.5,
               "size": 0.5, "bg": _shot(bg), "src": bg["src"], "in": round(float(bg["t"]), 3), "_m": bg["id"],
               "tr": {"type": "subject_out", "dir": "left", "outline": THIN},
               "shots": [_shot(m, _m=m["id"]) for m in shots]}
        body -= 8
    if len(queue) >= 9 and body >= 14:
        tail = queue[-(len(queue) // 2):]
        ppl = [m for m in tail if m["kind"] == "person"][:4]
        others = [m for m in tail if m not in ppl]
        if len(ppl) < 4:
            ppl += others[:4 - len(ppl)]
            others = others[4 - len(ppl):] if len(others) > 4 - len(ppl) else others
        bg = next((m for m in tail if m not in ppl), None) or next((m for m in queue if m not in ppl), None)
        if bg is not None and len(ppl) >= 3:
            for m in ppl + [bg]:
                if m in queue:
                    queue.remove(m)
            cards = {"type": "cards", "beats": 6, "every": 1, "start": 0.25, "src": bg["src"],
                     "in": round(float(bg["t"]), 3), "_m": bg["id"],
                     "tr": {"type": "subject_out", "dir": "right", "outline": THIN},
                     "shots": [_shot(m, _m=m["id"]) for m in ppl]}
            body -= 6
    # the ending should follow a person, so the last move can lift them out
    last_p = next((m for m in reversed(queue) if m["kind"] == "person"), None)
    if last_p:
        queue.remove(last_p)
    n_sc = min(len(queue), max(1, body - (2 if last_p else 0)))
    body_cuts = body - (2 if last_p else 0)
    # drop: bring a person forward (big moment, echo slide)
    j = next((i for i, m in enumerate(queue) if m["kind"] == "person"), None)
    if j:
        queue.insert(0, queue.pop(j))
    lens = _seg_lengths(queue[:n_sc], body_cuts, P) if n_sc else []
    third = len(lens) // 3
    for i, L in enumerate(lens):
        if cam and i == third and i > 0:
            S.append(cam)
            prev = None
        if cards and i == 2 * third and i > 0:
            S.append(cards)
            prev = None
        m = queue.pop(0)
        if i == 0 and m["kind"] == "person":
            sc = _cut_spec(m, max(2, L), {"type": "echo", "dir": "left", "box": m.get("box"), "outline": THIN}, P)
            sc["zoom"] = [1.08, 1.0]
        else:
            sc = _cut_spec(m, L, _tr_lc(prev, m, k) if prev is not None else
                           {"type": "carry", "from": "bottom", "beats_before": 0.5, "box": m.get("box"),
                            "outline": THIN if m["kind"] == "person" else 0}, P)
        S.append(sc)
        prev, k = m, k + 1
    if cam and cam not in S:
        S.append(cam)
    if cards and cards not in S:
        S.append(cards)
    if last_p:
        S.append(_cut_spec(last_p, 2, {"type": "carry", "from": "right", "beats_before": 0.5,
                                       "box": last_p.get("box"), "outline": THIN}, P))
    S.append({"type": "endcard", "src": end_m["src"], "in": round(float(end_m["t"]), 3), "beats": ending_beats,
              "caption": text.get("end", ""), "cap_beat": 1.5, "fade": 0.9, "speed": 0.5, "_m": end_m["id"],
              "tr": {"type": "subject_out", "dir": "left", "outline": THIN} if last_p else
              {"type": "carry", "from": "top", "beats_before": 0.5}})
    spec["tail"] = 0.1


def _body(S, queue, body_beats, P, first_tr, insert_mid=None):
    """Post-drop cuts: first scene is the drop (sticker on a person), then 1-2 beat cuts."""
    if body_beats <= 0:
        return
    n = len(queue)
    if n == 0:
        return
    # the drop needs a person (big gesture + sticker): bring the first one forward
    k = next((i for i, m in enumerate(queue) if m["kind"] == "person"), None)
    if k:
        queue.insert(0, queue.pop(k))
    # never two views in a row right after the drop
    n_sc = min(n, body_beats)
    lens = _seg_lengths(queue[:n_sc], body_beats, P)
    prev = None
    mid = n_sc // 2 if insert_mid else None
    for k, L in enumerate(lens):
        if mid is not None and k == mid:
            S.append(insert_mid)
            prev = None
        m = queue.pop(0)
        if k == 0:
            st = {"beat": 0.4, "hold": 0.6, "box": m.get("box")} if m["kind"] == "person" else None
            sc = _cut_spec(m, max(2, L), dict(first_tr), P, sticker=st)
            sc["zoom"] = [1.08, 1.0]
        else:
            sc = _cut_spec(m, L, _tr_for(prev, m, k), P)
        S.append(sc)
        prev = m


def strip_private(spec):
    """Remove planner bookkeeping keys before rendering."""
    import copy
    s = copy.deepcopy(spec)

    def walk(o):
        if isinstance(o, dict):
            for k in [k for k in o if k.startswith("_")]:
                del o[k]
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(s)
    return s


def fix_boxes(spec, moments):
    """subject_out lifts the OUTGOING subject: give it that scene's moment box."""
    by_id = {m["id"]: m for m in moments}
    S = spec["scenes"]
    for i in range(1, len(S)):
        tr = S[i].get("tr") or {}
        if tr.get("type") == "subject_out":
            m = by_id.get(S[i - 1].get("_m"))
            tr["box"] = m.get("box") if m else None
            if not S[i - 1].get("src"):
                S[i]["tr"] = {"type": "flash"}
    return spec


def apply_text(spec, style, text, tstyle=None):
    """Put the user's exact words in (empty = no text). tstyle: the user's font/colour/effect
    (None keeps the style's original look)."""
    S = spec["scenes"]
    if tstyle:
        from .textfx import resolve
        st = resolve(style, tstyle)
        for s in S:
            if s.get("type") in ("bigtitle", "title", "masktitle"):
                s["tstyle"] = st
    apply_text_words(spec, style, text)
    if tstyle:
        for s in S:
            if s.get("type") in ("bigtitle", "title", "masktitle"):
                s["tstyle"] = st
    return spec


def apply_text_words(spec, style, text):
    S = spec["scenes"]
    if style == "long-canh":
        for s in S:
            if s.get("type") == "masktitle":
                s["text"] = (text.get("big") or "").strip()
                s["sub"] = (text.get("sub") or "").strip()
            elif s.get("type") == "endcard":
                s["caption"] = (text.get("end") or "").strip()
        return spec
    if style == "phim-cu":
        for s in S:
            if s.get("type") == "bigtitle":
                s["small"] = (text.get("small") or "").strip()
                s["big"] = (text.get("big") or "").strip()
        return spec
    lines = [x.strip() for x in (text.get("title1"), text.get("title2")) if x and x.strip()]
    last = S[-1]
    if lines:
        new = {k: last[k] for k in ("src", "in", "beats", "_m", "tr") if k in last}
        new.update({"type": "title", "beat": 1.25, "mode": "text", "text": lines, "y": 0.26,
                    "width": 0.62, "bg_blur": 0, "bg_dim": 0.06})
        S[-1] = new
    elif last.get("type") == "title":
        new = {k: last[k] for k in ("src", "in", "beats", "_m", "tr") if k in last}
        new.update({"type": "print", "freeze": 2, "stack": spec.get("_stack", [])})
        S[-1] = new
    return spec
