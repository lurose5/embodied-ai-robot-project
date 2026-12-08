"""Image pairs for COLMAP's matches_importer (instead of exhaustive matching).

    python3 make_pairs.py IMAGES_DIR pairs.txt [WINDOW] [LOOP_STEP]

Pairs: every frame with its next WINDOW frames in the same video (sequential), plus
every LOOP_STEP-th frame with every other LOOP_STEP-th frame across ALL videos (loop
closure and links between videos). Far fewer pairs than exhaustive, so the brute-force
CPU matcher stays fast.
"""
import collections
import itertools
import os
import sys


def main(images, out, window=20, loop_step=4):
    names = sorted(n for n in os.listdir(images) if n.lower().endswith(".jpg"))
    videos = collections.defaultdict(list)
    for n in names:
        videos[n.rsplit("_", 1)[0]].append(n)
    pairs = set()
    for frames in videos.values():
        for i, a in enumerate(frames):
            for b in frames[i + 1:i + 1 + window]:
                pairs.add((a, b))
    sparse = [n for frames in videos.values() for n in frames[::loop_step]]
    for a, b in itertools.combinations(sparse, 2):
        pairs.add(tuple(sorted((a, b))))
    with open(out, "w") as f:
        for a, b in sorted(pairs):
            f.write(f"{a} {b}\n")
    print(f"{len(pairs)} pairs for {len(names)} images in {len(videos)} videos")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], *(int(a) for a in sys.argv[3:5]))
