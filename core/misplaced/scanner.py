"""Scan the room: turn in place, photograph each heading, find the objects, place them
in the room, and compare them with the baseline.

    for each heading (SCAN_STEPS x SCAN_STEP_DEG, a full circle by default):
        photo -> qwen2.5vl boxes -> Depth Anything distance in each box
              -> position in the odom frame (geometry.locate)
              -> crop = the object's reference picture
    all crops -> EmbeddingGemma 2 picture vectors
    -> one entry per object (matching.merge_views)
    baseline mode: the entries BECOME the baseline
    check mode:    every entry goes into the observations collection, and
                   new / moved objects become alerts for a person to approve
"""
import math
import os
import sys
import threading
import time

import numpy as np

import config
import ollama_client
from geometry import box_depth, distance_xy, floor_depth, locate
from matching import compare, merge_views

sys.path.insert(0, os.path.join(config.CORE, "depth"))


class ScanBusy(RuntimeError):
    pass


class Scanner:
    """robot: pose() -> (x, y, yaw) and turn(radians)   (odometry/move_test.Mover)
    camera: fresh(after, timeout) -> Pillow image taken after `after`
    notify(event_dict): called with progress, for the web app"""

    def __init__(self, robot, camera, inventory, notify=lambda event: None):
        self.robot, self.camera, self.inventory, self.notify = robot, camera, inventory, notify
        self._depth = None
        self.lock = threading.Lock()
        self.status = {"state": "idle"}

    # ----- distance in a box -----
    def _distance(self, image):
        if self._depth is None:
            import depth_estimator
            self._depth = depth_estimator.DepthEstimator("small")
            self._calibration = (depth_estimator.load_calibration()
                                 if config.USE_DEPTH_CALIBRATION else (1.0, 1.0))
            self._calibrated = depth_estimator.calibrated
        depth = self._depth.estimate(image)
        return lambda box: self._calibrated(box_depth(depth, box), self._calibration)

    def _truth(self):
        """Gazebo's true pose, kept with each observation so eval_sim.py can tell
        perception error from odometry drift. None on the real robot."""
        try:
            return self.robot.pose("ground_truth")
        except (TypeError, KeyError):
            return None

    def _progress(self, **status):
        self.status = dict(self.status, **status)
        self.notify(dict(self.status, type="scan"))

    # ----- the scan -----
    def start(self, mode="check", steps=None, step_deg=None):
        """Run a scan in the background. Returns its id (raises ScanBusy if one is running)."""
        if mode not in ("baseline", "check"):
            raise ValueError("mode must be 'baseline' or 'check'")
        if not self.lock.acquire(blocking=False):
            raise ScanBusy(f"A scan is already running ({self.status.get('scan_id')})")
        scan_id = time.strftime("scan-%Y%m%d-%H%M%S")
        self.status = {"state": "running", "scan_id": scan_id, "mode": mode, "step": 0,
                       "steps": steps or config.SCAN_STEPS, "message": "starting", "started": time.time()}

        def work():
            try:
                summary = self.run(scan_id, mode, steps or config.SCAN_STEPS,
                                   step_deg or config.SCAN_STEP_DEG)
                self._progress(state="done", message=summary["text"], summary=summary)
            except Exception as error:   # report, never leave the robot turning
                self.robot.stop()
                self._progress(state="failed", message=f"{type(error).__name__}: {error}")
            finally:
                self.lock.release()
        threading.Thread(target=work, daemon=True).start()
        return scan_id

    def run(self, scan_id, mode, steps, step_deg):
        seen = []
        if self.robot.pose() is None and hasattr(self.robot, "ready"):
            self.robot.ready(10.0)       # just started: give ROS discovery a moment
        start_pose = self.robot.pose()
        if start_pose is None:
            raise RuntimeError("No /odometry/filtered: is sensor fusion running?")
        for k in range(steps):
            if k:
                self._progress(step=k, message=f"turning to heading {k + 1} of {steps}")
                self.robot.turn(math.radians(step_deg))
                time.sleep(config.SETTLE_S)
            image = self.camera.fresh(after=time.time(), timeout=8.0)
            pose, truth = self.robot.pose(), self._truth()
            frame = f"{scan_id}_{k}.jpg"
            image.save(os.path.join(self.inventory.frames, frame), quality=88)
            self._progress(step=k + 1, message=f"heading {k + 1}/{steps}: finding objects",
                           frame=f"/data/frames/{frame}")
            found = ollama_client.detect(image)
            depth_map = []                  # Depth Anything runs only if an object needs it

            def distance(box):
                if not depth_map:
                    depth_map.append(self._distance(image))
                return depth_map[0](box)
            kept = 0
            for o in found:
                # Objects on the floor: range from the floor geometry (accurate);
                # anything else: Depth Anything V2 (calibrated on the real camera)
                d, source = floor_depth(o["box"], image.size), "floor"
                if d is None:
                    d, source = distance(o["box"]), "depth model"
                if not math.isfinite(d) or d <= 0:
                    continue
                where = locate(o["box"], d, image.size, pose)
                if where["range_m"] > config.MAX_RANGE_M:
                    continue
                x0, y0, x1, y1 = o["box"]
                w, h = image.size
                if min(x1 - x0, y1 - y0) < config.MIN_CROP_PX:
                    continue
                area = (x1 - x0) * (y1 - y0) / (w * h)
                off_center = abs((x0 + x1) / 2 - w / 2) / (w / 2)
                cut = x0 <= 2 or y0 <= 2 or x1 >= w - 2 or y1 >= h - 2
                seen.append(dict(where, label=o["label"], box=o["box"], frame=frame, range_source=source,
                                 position=(where["x"], where["y"], where["z"]),
                                 quality=area * (1 - 0.6 * off_center) * (0.5 if cut else 1.0),
                                 crop=ollama_client.crop(image, o["box"]),
                                 pose=pose, truth=truth, scan_id=scan_id, time=time.time()))
                kept += 1
            self._progress(message=f"heading {k + 1}/{steps}: {kept} objects")
        if steps * step_deg >= 359:      # a full circle: finish facing the start heading
            self.robot.turn(math.radians(step_deg))

        self._progress(message=f"embedding {len(seen)} pictures (EmbeddingGemma 2)")
        vectors = ollama_client.embed_images([s["crop"] for s in seen])
        for s, v in zip(seen, vectors):
            s["vector"] = v
        objects = merge_views(seen)
        robot_xy = (start_pose[0], start_pose[1])
        summary = {"scan_id": scan_id, "mode": mode, "time": time.time(), "pose": list(start_pose),
                   "headings": steps, "detections": len(seen), "objects": len(objects)}

        if mode == "baseline":
            self.inventory.clear_baseline()
            for o in objects:
                o["source"] = "baseline scan"
                self.inventory.add(self.inventory.baseline, o, o["crop"])
                self.inventory.add(self.inventory.observations, o, o["crop"], prefix="obs")
            summary["text"] = (f"Baseline saved: {len(objects)} objects from {len(seen)} "
                               f"detections in {steps} headings.")
        else:
            baseline = self.inventory.items(with_vectors=True)
            results, not_seen = compare(objects, baseline, robot_xy)
            known = self.inventory.alerts("open") + self.inventory.alerts("dismissed")
            counts = {"present": 0, "moved": 0, "new": 0}
            alerts = []
            for o, r in zip(objects, results):
                o["source"] = "check scan"
                obs_id = self.inventory.add(self.inventory.observations, o, o["crop"], prefix="obs")
                counts[r["status"]] += 1
                if r["status"] == "present":
                    continue
                alert = self._alert(o, r, obs_id, known)
                if alert:
                    alerts.append(alert)
            labels = {b["id"]: b["label"] for b in baseline}
            summary.update(counts, alerts=[a["id"] for a in alerts],
                           not_seen=[{"id": i, "label": labels[i]} for i in not_seen])
            parts = [f"{counts['present']} baseline objects in place", f"{counts['moved']} moved",
                     f"{counts['new']} new"]
            summary["text"] = (f"Check scan: {len(objects)} objects ({', '.join(parts)}); "
                               f"{len(alerts)} alerts raised; {len(not_seen)} baseline objects "
                               "near the robot were not seen.")
            self.notify({"type": "alerts"})
        self.inventory.save_scan(summary)
        self.notify({"type": "inventory"})
        return summary

    def _same_as(self, a, o, r):
        """Does alert a describe this observation's object?"""
        here = (o["position"][0], o["position"][1])
        close = lambda p: p is None or distance_xy(here, p) <= 2 * config.MERGE_DISTANCE_M
        if r["status"] == "moved":
            # an open alert follows the object; a dismissed one covers only where it was then
            return a.get("baseline_id") == r["match_id"] and (a["status"] == "open" or close(a.get("position")))
        old = self.inventory.get(a["observation_id"], self.inventory.observations, with_vector=True)
        return (old is not None and close(old["position"])
                and float(old["vector"] @ o["vector"]) >= config.PRESENT_SIMILARITY)

    def _alert(self, o, r, obs_id, known):
        """Raise an alert, unless one already describes the same object. An open one is
        counted again; a dismissed one means the user said "not an item" (a wall corner,
        a shadow), so nothing is raised. known: open and dismissed alerts, open first."""
        for a in known:
            if a["kind"] != r["status"] or not self._same_as(a, o, r):
                continue
            if a["status"] == "dismissed":
                self.inventory.touch_alert(a["id"], times_ignored=a.get("times_ignored", 0) + 1,
                                           last_seen=time.time())
                return None
            changes = {"times_seen": a.get("times_seen", 1) + 1, "last_seen": time.time(),
                       "last_observation_id": obs_id}
            if r["status"] == "moved":
                changes["position"] = [round(v, 3) for v in o["position"]]
            return self.inventory.touch_alert(a["id"], **changes)
        alert = {"kind": r["status"], "label": o["label"], "observation_id": obs_id,
                 "position": [round(v, 3) for v in o["position"]],
                 "similarity": round(r["similarity"], 3),
                 "novelty": round(1.0 - r["similarity"], 3),
                 "ref": f"/data/refs/{obs_id}.jpg", "frame_url": f"/data/frames/{o['frame']}",
                 "box": [round(b, 1) for b in o["box"]], "scan_id": o["scan_id"], "times_seen": 1}
        if r["status"] == "moved":
            base = self.inventory.get(r["match_id"])
            alert.update(baseline_id=r["match_id"], moved_m=round(r["moved_m"], 2),
                         baseline_label=base["label"] if base else "",
                         previous_position=base["position"] if base else None,
                         baseline_ref=f"/data/refs/{r['match_id']}.jpg")
        return self.inventory.add_alert(alert)
