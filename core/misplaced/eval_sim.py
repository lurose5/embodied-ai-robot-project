"""Score a scan in the Gazebo vision arena against the true object positions.

    python3 eval_sim.py [scan_id]        (inside the container, bridge running)

Prints, for every true object, the nearest recorded observation of that scan, its
position error, and which alerts were raised. The true positions are those of
sim/worlds/vision_arena.sdf, plus what sim/misplace_items.sh moves or adds.

Two errors are shown. "odometry" uses the positions as recorded: the robot's fused
odometry places them, so heading drift (turning in place slips) rotates them all.
"true pose" re-projects each detection from where Gazebo says the robot really was,
which leaves the perception error alone (detector box + floor ranging).
"""
import json
import math
import sys
import urllib.request

BRIDGE = "http://localhost:8765"
TRUTH = {
    "baseline": {"red_ball": (1.4, 1.1), "blue_box": (1.7, -0.6), "green_cylinder": (-0.8, -1.2),
                 "brown_box": (0.6, 0.0)},
    "check": {"red_ball": (-0.6, 1.3), "blue_box": (1.7, -0.6), "green_cylinder": (-0.8, -1.2),
              "brown_box": (0.6, 0.0), "yellow_cup": (1.0, -1.3)},
}


def get(path):
    with urllib.request.urlopen(BRIDGE + path) as r:
        return json.load(r)


def true_pose_position(o):
    """The detection re-projected from the robot's true pose (None without one)."""
    if not o.get("pose") or not o.get("truth"):
        return None
    (px, py, pyaw), (tx, ty, tyaw) = o["pose"], o["truth"]
    dx, dy = o["position"][0] - px, o["position"][1] - py
    c, s = math.cos(tyaw - pyaw), math.sin(tyaw - pyaw)
    return (tx + c * dx - s * dy, ty + s * dx + c * dy)


def score(truth, obs, where, title):
    """Pair true objects and observations one-to-one, closest pairs first; a pair
    within 0.5 m counts as found. Extra observations are listed as such."""
    print(f"  -- {title}")
    pairs = sorted((math.dist(where(o), t), name, i) for name, t in truth.items() for i, o in enumerate(obs))
    match, used = {}, set()
    for d, name, i in pairs:
        if name not in match and i not in used:
            match[name] = (d, i)
            used.add(i)
    errors = []
    for name, (tx, ty) in truth.items():
        if name not in match:
            print(f"  {name:<15} true ({tx:5.2f}, {ty:5.2f})  not observed")
            continue
        err, i = match[name]
        bx, by = where(obs[i])
        found = err < 0.5
        errors += [err] if found else []
        print(f"  {name:<15} true ({tx:5.2f}, {ty:5.2f})  '{obs[i]['label']}' at "
              f"({bx:5.2f}, {by:5.2f})  error {err:.2f} m{'' if found else '  (counted as MISSED)'}")
    for i, o in enumerate(obs):
        if i not in used:
            print(f"  {'(extra)':<15} '{o['label']}' at ({where(o)[0]:5.2f}, {where(o)[1]:5.2f})")
    mean = f"; mean position error {sum(errors) / len(errors):.2f} m" if errors else ""
    print(f"  found {len(errors)}/{len(truth)}{mean}")


def main():
    scans = get("/api/scans")
    scan = next((s for s in scans if s["scan_id"] == sys.argv[1]), None) if len(sys.argv) > 1 else scans[-1]
    obs = [o for o in get(f"/api/observations?scan_id={scan['scan_id']}") if o["position"]]
    truth = TRUTH[scan["mode"]]
    print(f"{scan['scan_id']} ({scan['mode']}): {scan['text']}")
    score(truth, obs, lambda o: o["position"][:2], "positions from odometry")
    if obs and all(true_pose_position(o) for o in obs):
        drift = [math.degrees(math.remainder(o["pose"][2] - o["truth"][2], math.tau)) for o in obs]
        score(truth, obs, true_pose_position,
              f"re-projected from the true pose (odometry heading off by "
              f"{min(drift):+.0f} to {max(drift):+.0f} deg during this scan)")
    for a in get("/api/alerts"):
        if a["scan_id"] == scan["scan_id"]:
            print(f"  alert {a['kind']:<5} '{a['label']}' at ({a['position'][0]:.2f}, {a['position'][1]:.2f})"
                  f" similarity {a['similarity']:.2f}" + (f", moved {a['moved_m']} m" if a["kind"] == "moved" else ""))


if __name__ == "__main__":
    main()
