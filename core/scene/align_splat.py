"""Find the floor of the reconstructed room and write the transform that stands the
splat upright with the floor at height 0 (three.js frame: +Y up).

    python3 align_splat.py SPARSE_DIR SCENE_JSON [PREVIEW.png]

SPARSE_DIR is the COLMAP model (cameras.bin, images.bin, points3D.bin); Brush exports
the splat in the same coordinates, so the transform applies to the splat as is. The
splat file itself is not changed: the web app applies the transform when it draws, so
the view-dependent colors (spherical harmonics) stay correct.

How: the phone was held upright, so the cameras' average "up" is roughly the room's up.
The floor is the large plane, perpendicular to that, with nearly every point above it
(RANSAC). Metric scale and the robot's start point come later, from clicks in the web
app and the Measure-app lengths (scene_calibration.json "calibration").
"""
import json
import os
import struct
import sys

import numpy as np


# ===== COLMAP binary model =====
def read_points(path):
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        xyz, rgb = np.empty((n, 3)), np.empty((n, 3), np.uint8)
        for i in range(n):
            _, x, y, z, r, g, b, _, track = struct.unpack("<QdddBBBdQ", f.read(51))
            f.seek(8 * track, 1)
            xyz[i], rgb[i] = (x, y, z), (r, g, b)
    return xyz, rgb


def quat_to_matrix(qw, qx, qy, qz):
    return np.array([
        [1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
        [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
        [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)]])


def read_cameras(path):
    """Camera centers and camera-to-world rotations from images.bin."""
    centers, rotations, names = [], [], []
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        for _ in range(n):
            _, qw, qx, qy, qz, tx, ty, tz, _ = struct.unpack("<IdddddddI", f.read(64))
            name = b""
            while (c := f.read(1)) != b"\0":
                name += c
            n2d = struct.unpack("<Q", f.read(8))[0]
            f.seek(24 * n2d, 1)
            R = quat_to_matrix(qw, qx, qy, qz)          # world -> camera
            centers.append(-R.T @ np.array([tx, ty, tz]))
            rotations.append(R.T)                       # camera -> world
            names.append(name.decode())
    return np.array(centers), np.array(rotations), names


# ===== floor =====
def fit_floor(xyz, up_guess, iterations=4000, seed=0):
    """RANSAC plane whose normal is within 25 deg of up_guess, preferring planes with
    almost all points above them (a floor, not a table top)."""
    rng = np.random.default_rng(seed)
    spread = np.percentile(xyz @ up_guess, 95) - np.percentile(xyz @ up_guess, 5)
    tol = 0.01 * spread
    best, best_score = None, -1
    for _ in range(iterations):
        p = xyz[rng.choice(len(xyz), 3, replace=False)]
        n = np.cross(p[1] - p[0], p[2] - p[0])
        if np.linalg.norm(n) < 1e-12:
            continue
        n /= np.linalg.norm(n)
        if n @ up_guess < 0:
            n = -n
        if n @ up_guess < np.cos(np.radians(25)):
            continue
        h = (xyz - p[0]) @ n
        inliers = np.abs(h) < tol
        below = np.mean(h < -3 * tol)                 # points under the plane
        score = inliers.sum() * (1.0 if below < 0.03 else 0.1)
        if score > best_score:
            best, best_score = (n, p[0], inliers), score
    n, p0, inliers = best
    # Refine with least squares on the inliers
    pts = xyz[inliers]
    centroid = pts.mean(0)
    _, _, vt = np.linalg.svd(pts - centroid)
    n = vt[2] if vt[2] @ n > 0 else -vt[2]
    return n, centroid, inliers


def rotation_between(a, b):
    """Rotation matrix turning unit vector a onto unit vector b."""
    v, c = np.cross(a, b), float(a @ b)
    if np.linalg.norm(v) < 1e-9:
        return np.eye(3) if c > 0 else -np.eye(3)
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k * (1 / (1 + c))


def main():
    sparse, scene_json = sys.argv[1], sys.argv[2]
    preview = sys.argv[3] if len(sys.argv) > 3 else None
    xyz, rgb = read_points(os.path.join(sparse, "points3D.bin"))
    centers, cam_to_world, _ = read_cameras(os.path.join(sparse, "images.bin"))
    # Drop far outliers before fitting
    med = np.median(xyz, 0)
    dist = np.linalg.norm(xyz - med, axis=1)
    keep = dist < np.percentile(dist, 97)
    xyz_k, rgb_k = xyz[keep], rgb[keep]

    # COLMAP cameras look down +z with +y pointing DOWN in the photo: world up ~ -y
    up_guess = -cam_to_world[:, :, 1].mean(0)
    up_guess /= np.linalg.norm(up_guess)
    normal, point, inliers = fit_floor(xyz_k, up_guess)
    R = rotation_between(normal, np.array([0.0, 1.0, 0.0]))
    t = -R @ point                                     # floor point -> height 0
    align = np.eye(4)
    align[:3, :3], align[:3, 3] = R, t

    lifted = xyz_k @ R.T + t
    cams = centers @ R.T + t
    cam_height = np.median(cams[:, 1])
    report = {
        "points": int(len(xyz)), "cameras": int(len(centers)),
        "floor_inliers": int(inliers.sum()),
        "angle_between_floor_normal_and_camera_up_deg": round(float(np.degrees(np.arccos(np.clip(normal @ up_guess, -1, 1)))), 2),
        "points_below_floor_pct": round(float(np.mean(lifted[:, 1] < -0.02 * cam_height) * 100), 2),
        "median_camera_height_units": round(float(cam_height), 4),
    }
    try:
        with open(scene_json) as f:
            scene = json.load(f)
    except (OSError, ValueError):
        scene = {}
    scene["align"] = {"matrix": align.round(8).tolist(), "note": "COLMAP/Brush splat -> upright, floor at y = 0 (splat units)",
                      **report}
    with open(scene_json, "w") as f:
        json.dump(scene, f, indent=2)
    print(json.dumps(report, indent=1))

    if preview:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axes = plt.subplots(1, 2, figsize=(13, 6.2), gridspec_kw={"width_ratios": [1.15, 1]})
        order = np.argsort(lifted[:, 1])               # draw low points first (floor plan)
        ax = axes[0]
        ax.scatter(lifted[order, 0], lifted[order, 2], c=rgb_k[order] / 255, s=0.6, linewidths=0)
        ax.plot(cams[:, 0], cams[:, 2], "-", color="#f2c14e", lw=1, label="phone path")
        ax.set_aspect("equal"); ax.set_title("Top view (floor plan), splat units")
        ax.set_xlabel("x"); ax.set_ylabel("z"); ax.legend(loc="upper right", fontsize=8)
        ax = axes[1]
        ax.scatter(lifted[:, 0], lifted[:, 1], c=rgb_k / 255, s=0.6, linewidths=0)
        ax.axhline(0, color="#4cc2b5", lw=1, label="fitted floor")
        ax.set_aspect("equal"); ax.set_title("Side view, floor at height 0")
        ax.set_xlabel("x"); ax.set_ylabel("height"); ax.legend(loc="upper right", fontsize=8)
        fig.suptitle(f"COLMAP sparse model: {len(xyz):,} points, {len(centers)} camera poses")
        fig.tight_layout()
        fig.savefig(preview, dpi=130)
        print("preview:", preview)


if __name__ == "__main__":
    main()
