"""Decide what a scan found, using EmbeddingGemma 2 picture embeddings for identity
and positions for "has it moved". Pure NumPy, no ROS or database, so it is easy to test.

Names from the vision model never decide anything: "mug" in one scan and "white cup"
in the next are the same object if their pictures embed close together. An object
whose picture is far from every baseline picture is an outlier: a new item.
"""
import numpy as np

import config
from geometry import distance_xy


def _xy(item):
    p = item.get("position")
    return None if p is None else (p[0], p[1])


def merge_views(observations):
    """One scan sees an object from more than one heading (the photos overlap).
    Keep one observation per object: the best view (largest, nearest the photo center).

    observations: dicts with "vector" (unit np.array), "position" (x, y, z) or None,
    "quality" (higher = better view). Returns the kept ones, each with "views" = count."""
    order = sorted(range(len(observations)), key=lambda i: -observations[i]["quality"])
    kept = []
    for i in order:
        o = observations[i]
        for k in kept:
            same_look = float(o["vector"] @ k["vector"]) >= config.MERGE_SIMILARITY
            a, b = _xy(o), _xy(k)
            near = a is None or b is None or distance_xy(a, b) <= config.MERGE_DISTANCE_M
            if same_look and near:
                k["views"] += 1
                break
        else:
            kept.append(dict(o, views=1))
    return kept


def compare(observations, baseline, robot_xy=None):
    """Compare a scan with the baseline.

    observations: merged scan observations (see merge_views).
    baseline: dicts with "id", "vector", "position".
    Returns (results, not_seen):
      results: one per observation, with "status" in
        "present" (looks like a baseline object (>= PRESENT_SIMILARITY) and is near its place),
        "moved"   (looks very much like one (>= MOVED_SIMILARITY) but is more than
                   MOVED_DISTANCE_M from its baseline place),
        "new"     (neither: an outlier),
      plus "match_id", "similarity" (to the best baseline picture), "moved_m".
      not_seen: baseline ids near the robot that nothing in this scan matched.

    One baseline object is one physical object, so each can be claimed once. "Present"
    pairs are assigned first, then "moved" pairs, each in order of similarity: when a
    new yellow cup sits next to the baseline blue box, the blue box itself (0.98) takes
    the match, and the cup (0.86 to the box picture) is left over as new.
    """
    results = [{"status": "new", "match_id": None, "similarity": 0.0, "moved_m": None}
               for _ in observations]
    if baseline and observations:
        S = np.stack([o["vector"] for o in observations]) @ np.stack([b["vector"] for b in baseline]).T
        present, moved = [], []          # (similarity, distance or None, obs index, baseline index)
        for i, o in enumerate(observations):
            results[i]["similarity"] = float(S[i].max())
            here = _xy(o)
            for j, b in enumerate(baseline):
                there = _xy(b)
                d = None if here is None or there is None else distance_xy(here, there)
                s = float(S[i, j])
                if (d is None or d <= config.MOVED_DISTANCE_M) and s >= config.PRESENT_SIMILARITY:
                    present.append((s, d, i, j))
                elif d is not None and d > config.MOVED_DISTANCE_M and s >= config.MOVED_SIMILARITY:
                    moved.append((s, d, i, j))
        used_obs, used_base = set(), set()
        for status, pairs in (("present", present), ("moved", moved)):
            # Most alike first; between equal look-alikes (two identical mugs) the nearer one
            for s, d, i, j in sorted(pairs, key=lambda p: (-p[0], p[1] or 0.0)):
                if i in used_obs or j in used_base:
                    continue
                used_obs.add(i)
                used_base.add(j)
                results[i].update(status=status, match_id=baseline[j]["id"], similarity=s, moved_m=d)
    matched = {r["match_id"] for r in results if r["match_id"]}

    not_seen = []
    for b in baseline:
        if b["id"] in matched:
            continue
        there = _xy(b)
        if robot_xy is None or there is None or distance_xy(robot_xy, there) <= config.MISSING_RANGE_M:
            not_seen.append(b["id"])
    return results, not_seen
