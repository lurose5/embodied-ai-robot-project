"""Overlay a robot's path from a static-camera video.
Background = per-pixel median of the frames; the robot = pixels that differ from it.
Each frame's robot pixels are tinted by time (blue -> red) on top of the background.
Usage: python3 path_overlay.py VIDEO OUT.png "Sx,Sy;Ax,Ay;Bx,By;Cx,Cy" [fps]
The taped 1 m square (corner markers, measured in the 1920x1080 frame of the static
camera mount) is drawn on top in green, so the driven path can be compared with it."""
import subprocess, sys, tempfile, glob, os
import numpy as np
from PIL import Image, ImageDraw, ImageFont
video, out = sys.argv[1], sys.argv[2]
CORNERS = [tuple(map(float, c.split(","))) for c in sys.argv[3].split(";")]   # 1280x720 pixels
fps = sys.argv[4] if len(sys.argv) > 4 else "4"
tmp = tempfile.mkdtemp()
subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-vf", f"fps={fps},scale=720:-2", f"{tmp}/f_%04d.png"], check=True)
frames = [np.asarray(Image.open(f).convert("RGB")).astype(np.int16) for f in sorted(glob.glob(f"{tmp}/f_*.png"))]
stack = np.stack(frames)
bg = np.median(stack, axis=0)
img = bg.copy()
n = len(frames)
for i, fr in enumerate(frames):
    diff = np.abs(fr - bg).sum(axis=2)
    m = diff > 90
    t = i / max(1, n - 1)
    color = np.array([255 * t, 60, 255 * (1 - t)])
    img[m] = 0.45 * img[m] + 0.55 * color
first, last = frames[0], frames[-1]
for fr, c in ((first, (0, 200, 255)), (last, (255, 40, 40))):   # outline start and end robot
    m = np.abs(fr - bg).sum(axis=2) > 90
    img[m] = 0.3 * img[m] + 0.7 * np.array(c)
im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
d = ImageDraw.Draw(im)
# Taped square: start cross S, then corners A, B, C, picked from a frame of this video
k = im.width / 1280
pts = [(x * k, y * k) for x, y in CORNERS]
for a, b in zip(pts, pts[1:] + pts[:1]):
    d.line([a, b], fill=(40, 255, 90), width=3)
for i, (x, y) in enumerate(pts):
    d.ellipse([x - 7, y - 7, x + 7, y + 7], outline=(40, 255, 90), width=3)
fl = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 18)
d.text((pts[0][0] + 10, pts[0][1] - 26), "start", font=fl, fill=(40, 255, 90))
f = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 22)
d.rectangle([0, 0, im.width, 34], fill=(0, 0, 0))
d.text((10, 5), "Robot path: blue = start, red = end.  Green = taped 1 m square", font=f, fill=(255, 255, 255))
im.save(out); print(out, im.size, n, "frames")
