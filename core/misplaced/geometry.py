"""Where is a detected object in the room? Pinhole camera + metric depth + robot pose.

Frames: the robot's odom frame (x forward of the start point, y to its LEFT, z up,
meters), the same frame as /odometry/filtered. The start point is the start end of
the white paper, where fusion is restarted before every run.
"""
import math

import numpy as np

import config


def focal_px(width, hfov_deg=None):
    """Focal length in pixels from the horizontal field of view."""
    return (width / 2) / math.tan(math.radians(hfov_deg or config.HFOV_DEG) / 2)


def box_depth(depth, box):
    """Distance to the object in a box: a low percentile of the inner half of the box,
    so the background around the object does not count."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    xi0, xi1 = int(x0 + 0.25 * w), int(math.ceil(x1 - 0.25 * w))
    yi0, yi1 = int(y0 + 0.25 * h), int(math.ceil(y1 - 0.25 * h))
    patch = depth[max(0, yi0):max(yi0 + 1, yi1), max(0, xi0):max(xi0 + 1, xi1)]
    return float(np.percentile(patch, 35)) if patch.size else float("nan")


def floor_depth(box, image_size):
    """Distance (along the camera axis) to an object standing on the floor, from the row of
    its bottom edge: the camera's height and tilt fix where each row meets the floor.

    Returns None when the bottom edge is above the horizon (the object is on furniture,
    higher than the camera) or touches the bottom of the photo (cut off): then the depth
    model is used instead. For the robot's 10 cm high camera, things on the floor are
    below the horizon and things on furniture are above it."""
    width, height = image_size
    x0, y0, x1, y1 = box
    if y1 >= height - 2:
        return None
    f = focal_px(width)
    pitch = math.radians(config.CAMERA_PITCH_DEG)
    # Ray through the bottom edge, camera frame (forward = 1, up = row offset / f), leveled
    cam_up = (height / 2 - y1) / f
    up = -math.sin(pitch) + cam_up * math.cos(pitch)
    if up >= -0.02:                      # at or above the horizon: never meets the floor
        return None
    depth = config.CAMERA_HEIGHT_M / -up   # along the camera axis, since forward = 1
    return depth if 0.1 <= depth <= config.MAX_RANGE_M else None


def locate(box, distance_m, image_size, pose):
    """Box (pixels) + distance along the camera axis (m) + robot pose (x, y, yaw) ->
    dict with the object's position in the odom frame, its bearing, and its size."""
    width, height = image_size
    f = focal_px(width)
    x0, y0, x1, y1 = box
    u, v = (x0 + x1) / 2, (y0 + y1) / 2
    depth = distance_m                       # along the camera's axis
    cam_left = depth * (width / 2 - u) / f
    cam_up = depth * (height / 2 - v) / f
    # A camera tilted down by `pitch`: turn its view back to level
    pitch = math.radians(config.CAMERA_PITCH_DEG)
    forward = depth * math.cos(pitch) + cam_up * math.sin(pitch)
    up = -depth * math.sin(pitch) + cam_up * math.cos(pitch)
    left = cam_left
    rx, ry, yaw = pose
    c, s = math.cos(yaw), math.sin(yaw)
    cx, cy = rx + config.CAMERA_FORWARD_M * c, ry + config.CAMERA_FORWARD_M * s
    return {
        "x": cx + forward * c - left * s,
        "y": cy + forward * s + left * c,
        "z": config.CAMERA_HEIGHT_M + up,
        "range_m": math.hypot(forward, left),
        "bearing_deg": math.degrees(math.atan2(left, forward)),
        "width_m": (x1 - x0) / f * depth,
        "height_m": (y1 - y0) / f * depth,
    }


def distance_xy(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])
