"""Stitch the finished chat page of a screen recording into one tall still image.

Used for the META demo: the answer was already complete while it was scrolled by hand, and that 30 fps hand
scroll looked jerky. This measures how far the page moved between consecutive frames, then rebuilds the page
from the recording's own pixels (each row taken from the frame where it sat mid-screen), so the edit can scroll
it smoothly. Nothing is redrawn: every pixel comes from the recording.

    ffmpeg -ss 30.5 -t 17 -i public/take_meta.mp4 -vf fps=30 /tmp/frames/%04d.png
    python scripts/stitch_page.py /tmp/frames public/

Writes page_meta.png (the page), bar_top_meta.png and bar_bot_meta.png (the fixed window header and reply box).
Needs numpy and Pillow.
"""
import glob
import sys

import numpy as np
from PIL import Image

frames_dir, out_dir = sys.argv[1], sys.argv[2]
files = sorted(glob.glob(f"{frames_dir}/*.png"))
H_WIN = 1008  # visible window height in the recording (px)
HEADER, SAFE_TOP, SAFE_BOTTOM, REPLY_TOP = 80, 100, 740, 860  # fixed header; band clear of the floating arrow button

# 1) scroll offset per frame: content moved up by d px when frame[i][y] == frame[i-1][y + d]
gray = [np.asarray(Image.open(f).convert("L"), dtype=np.float32)[80:680, 300:1500] for f in files]
offsets = [0]
for a, b in zip(gray, gray[1:]):
    diffs = [np.abs(a[d + 50 : 550] - b[50 : 550 - d]).mean() if d else np.abs(a[50:550] - b[50:550]).mean() for d in range(80)]
    offsets.append(offsets[-1] + int(np.argmin(diffs)))
print("scrolled", offsets[-1], "px over", len(files), "frames")

# 2) each page row from the frame where it was closest to mid-screen, inside the safe band
height = max(offsets) + H_WIN
best = np.full(height, np.inf)
source = np.full(height, -1)
last = len(files) - 1
for i, off in enumerate(offsets):
    for s in range(42, H_WIN):
        ok = (s >= SAFE_TOP or off == 0) and (s <= SAFE_BOTTOM or (i == last and s < REPLY_TOP))
        penalty = abs(s - 400) + (0 if ok else 1000)
        if penalty < best[s + off]:
            best[s + off], source[s + off] = penalty, i
page = np.full((height, 1920, 3), 255, np.uint8)
for i in sorted(set(source[source >= 0])):
    img = np.asarray(Image.open(files[i]).convert("RGB"))
    for y in np.where(source == i)[0]:
        page[y] = img[y - offsets[i]]
page[:HEADER] = 255
page[78:124, 1550:1770] = 255  # a hover tooltip from the first frames
final = np.asarray(Image.open(files[-1]).convert("RGB"))
Image.fromarray(page).save(f"{out_dir}/page_meta.png")
Image.fromarray(final[:HEADER]).save(f"{out_dir}/bar_top_meta.png")
Image.fromarray(final[REPLY_TOP:H_WIN]).save(f"{out_dir}/bar_bot_meta.png")
