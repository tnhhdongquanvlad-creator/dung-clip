#!/usr/bin/env python3
"""Probe every clip in a footage folder and write one contact sheet per clip.
usage: inspect_footage.py <footage_dir> <out_dir>"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tedit.media import IMAGE_EXT, list_footage, pick_format, probe  # noqa: E402

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
report = []
for p in list_footage(src):
    if p.suffix.lower() in IMAGE_EXT:
        report.append({"file": p.name, "type": "image"})
        continue
    info = probe(p)
    if not info:
        continue
    info["file"] = p.name
    # 1 frame every 0.5 s, 6 columns, read left-to-right (no drawtext in this ffmpeg build)
    n = max(1, int(info["dur"] / 0.5))
    rows = (n + 5) // 6
    sheet = out / f"{p.stem}.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(p), "-vf",
                    f"fps=2,scale=320:-2,tile=6x{min(rows, 12)}", "-frames:v", "1", str(sheet)], check=False)
    # scene changes inside the clip
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(p), "-vf",
                        "select='gt(scene,0.3)',showinfo", "-f", "null", "-"],
                       capture_output=True, text=True)
    info["cuts"] = [round(float(l.split("pts_time:")[1].split()[0]), 2)
                    for l in r.stderr.splitlines() if "pts_time:" in l]
    report.append(info)
    print(f"{p.name}: {info['w']}x{info['h']} {info['fps']:.0f}fps {info['dur']:.1f}s "
          f"{'HDR ' if info['hdr'] else ''}{'audio ' if info['has_audio'] else ''}cuts={info['cuts']}")
fmt = pick_format(src)
print("output format:", f"{fmt[0]}x{fmt[1]}")
json.dump({"format": fmt, "clips": report}, open(out / "footage.json", "w"), indent=1)
