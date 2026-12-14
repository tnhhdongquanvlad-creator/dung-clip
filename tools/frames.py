#!/usr/bin/env python3
"""Labeled frame grid: frames.py <video> <out.jpg> t1 t2 ... | frames.py <video> <out.jpg> start:end:step"""
import subprocess, sys
import cv2, numpy as np
src, out = sys.argv[1], sys.argv[2]
ts = []
for a in sys.argv[3:]:
    if ":" in a:
        s, e, st = map(float, a.split(":")); x = s
        while x <= e + 1e-6: ts.append(round(x, 2)); x += st
    else: ts.append(float(a))
tiles = []
for t in ts:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-hwaccel", "videotoolbox", "-ss", str(t), "-i", src,
                          "-frames:v", "1", "-vf", "scale=384:216", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True).stdout
    img = np.frombuffer(raw, np.uint8)[:384*216*3]
    img = img.reshape(216, 384, 3).copy() if img.size == 384*216*3 else np.zeros((216, 384, 3), np.uint8)
    cv2.rectangle(img, (0, 0), (78, 24), (0, 0, 0), -1)
    cv2.putText(img, f"{t:.2f}", (3, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
    tiles.append(img)
cols = 5
while len(tiles) % cols: tiles.append(np.zeros_like(tiles[0]))
rows = [np.hstack(tiles[i:i+cols]) for i in range(0, len(tiles), cols)]
cv2.imwrite(out, np.vstack(rows))
