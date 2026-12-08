"""Keep the sharpest frame of every group of N consecutive frames (blur filter for SfM).

    python3 select_frames.py RAW_DIR OUT_DIR [N]

Frames are named VIDEO_0001.jpg, VIDEO_0002.jpg, ... (ffmpeg output). Sharpness is the
variance of the Laplacian on a half-size grayscale copy: motion blur lowers it.
"""
import collections
import glob
import os
import shutil
import sys

import cv2


def sharpness(path):
    gray = cv2.imread(path, cv2.IMREAD_GRAYSCALE)[::2, ::2]
    return cv2.Laplacian(gray, cv2.CV_64F).var()


def main(raw, out, n=3):
    groups = collections.defaultdict(list)
    for path in sorted(glob.glob(os.path.join(raw, "*.jpg"))):
        video, index = os.path.basename(path)[:-4].rsplit("_", 1)
        groups[(video, (int(index) - 1) // n)].append(path)
    os.makedirs(out, exist_ok=True)
    for key in sorted(groups):
        best = max(groups[key], key=sharpness)
        shutil.copy(best, os.path.join(out, os.path.basename(best)))
    print(f"kept {len(groups)} sharpest frames of {sum(map(len, groups.values()))}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 3)
