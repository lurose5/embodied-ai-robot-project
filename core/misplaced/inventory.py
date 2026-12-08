"""The item inventory: a Chroma vector database of EmbeddingGemma 2 picture embeddings,
plus the reference pictures and the alerts.

    data/chroma/        two collections:
        baseline        what the room SHOULD contain (one entry per object)
        observations    everything every scan saw (history)
    data/refs/ID.jpg    the reference picture (crop) of every entry
    data/frames/*.jpg   the full camera photos the crops came from
    data/alerts.json    new / moved items waiting for a person to approve or dismiss
    data/scans.json     one summary per scan
"""
import json
import os
import shutil
import threading
import time
import uuid

import chromadb
import numpy as np

import config

COSINE = {"hnsw": {"space": "cosine"}}


def _new_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class Inventory:
    def __init__(self, data_dir=None):
        self.dir = data_dir or config.DATA_DIR
        self.refs = os.path.join(self.dir, "refs")
        self.frames = os.path.join(self.dir, "frames")
        os.makedirs(self.refs, exist_ok=True)
        os.makedirs(self.frames, exist_ok=True)
        self.lock = threading.RLock()
        self.client = chromadb.PersistentClient(path=os.path.join(self.dir, "chroma"))
        self.baseline = self._collection("baseline")
        self.observations = self._collection("observations")
        self.alerts_file = os.path.join(self.dir, "alerts.json")
        self.scans_file = os.path.join(self.dir, "scans.json")

    def _collection(self, name):
        # We always pass our own embeddings, so Chroma needs no embedding model
        return self.client.get_or_create_collection(name, configuration=COSINE,
                                                    embedding_function=None)

    # ----- small JSON files -----
    def _read(self, path):
        try:
            with open(path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def _write(self, path, data):
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, path)

    # ----- entries -----
    @staticmethod
    def _metadata(o):
        """Chroma metadata holds only str / int / float / bool values."""
        p = o.get("position") or (float("nan"),) * 3
        # robot pose when the photo was taken (odometry) and, in the simulator, the true pose
        pose = o.get("pose") or (float("nan"),) * 3
        truth = o.get("truth") or (float("nan"),) * 3
        return {"label": o["label"], "x": float(p[0]), "y": float(p[1]), "z": float(p[2]),
                "pose_x": float(pose[0]), "pose_y": float(pose[1]), "pose_yaw": float(pose[2]),
                "truth_x": float(truth[0]), "truth_y": float(truth[1]), "truth_yaw": float(truth[2]),
                "width_m": float(o.get("width_m", 0.0)), "height_m": float(o.get("height_m", 0.0)),
                "range_m": float(o.get("range_m", 0.0)), "views": int(o.get("views", 1)),
                "scan_id": o.get("scan_id", ""), "time": float(o.get("time", time.time())),
                "frame": o.get("frame", ""), "box": json.dumps([round(b, 1) for b in o.get("box", [])]),
                "source": o.get("source", "scan")}

    @staticmethod
    def _entry(id_, meta, vector=None):
        e = dict(meta)
        e["id"] = id_
        e["box"] = json.loads(meta.get("box") or "[]")
        e["position"] = None if np.isnan(meta["x"]) else [meta["x"], meta["y"], meta["z"]]
        for k in ("x", "y", "z"):
            e[k] = None if np.isnan(meta[k]) else meta[k]      # JSON has no NaN
        for name in ("pose", "truth"):
            v = [e.pop(f"{name}_{k}", float("nan")) for k in ("x", "y", "yaw")]
            e[name] = None if any(np.isnan(v)) else v
        e["ref"] = f"/data/refs/{id_}.jpg"
        e["frame_url"] = f"/data/frames/{meta['frame']}" if meta.get("frame") else ""
        if vector is not None:
            e["vector"] = np.asarray(vector, dtype=np.float32)
        return e

    def add(self, collection, o, crop_image=None, prefix="item"):
        """Add one observation dict (label, vector, position, ...). Returns its id."""
        id_ = o.get("id") or _new_id(prefix)
        with self.lock:
            if crop_image is not None:
                crop_image.save(os.path.join(self.refs, f"{id_}.jpg"), quality=90)
            collection.add(ids=[id_], embeddings=[np.asarray(o["vector"]).tolist()],
                           metadatas=[self._metadata(o)], documents=[o["label"]])
        return id_

    def items(self, collection=None, with_vectors=False, where=None):
        col = collection or self.baseline
        include = ["metadatas", "embeddings"] if with_vectors else ["metadatas"]
        with self.lock:
            got = col.get(include=include, where=where)
        vectors = got.get("embeddings") if with_vectors else None
        out = [self._entry(i, m, None if vectors is None else vectors[k])
               for k, (i, m) in enumerate(zip(got["ids"], got["metadatas"]))]
        return sorted(out, key=lambda e: e["label"])

    def get(self, id_, collection=None, with_vector=False):
        col = collection or self.baseline
        include = ["metadatas", "embeddings"] if with_vector else ["metadatas"]
        with self.lock:
            got = col.get(ids=[id_], include=include)
        if not got["ids"]:
            return None
        return self._entry(id_, got["metadatas"][0],
                           got["embeddings"][0] if with_vector else None)

    def clear_baseline(self):
        """Start a new baseline. Open alerts were raised against the old one, so they
        close as "superseded"; dismissed ones stay (they mean "not an item, ignore")."""
        with self.lock:
            for a in self.alerts("open"):
                self.touch_alert(a["id"], status="superseded", resolved=time.time())
            ids = self.baseline.get(include=[])["ids"]
            # the alert history still shows old baseline pictures (a moved item's "before")
            shown = {a.get("baseline_id") for a in self.alerts()}
            if ids:
                self.baseline.delete(ids=ids)
                for id_ in ids:
                    if id_ in shown:
                        continue
                    try:
                        os.remove(os.path.join(self.refs, f"{id_}.jpg"))
                    except OSError:
                        pass

    def search(self, vector, n=5, collection=None):
        """Nearest entries to a vector (a picture's or a text's embedding)."""
        col = collection or self.baseline
        with self.lock:
            if col.count() == 0:
                return []
            got = col.query(query_embeddings=[np.asarray(vector).tolist()],
                            n_results=min(n, col.count()), include=["metadatas", "distances"])
        out = []
        for i, m, d in zip(got["ids"][0], got["metadatas"][0], got["distances"][0]):
            e = self._entry(i, m)
            e["similarity"] = round(1.0 - float(d), 3)   # cosine distance -> similarity
            out.append(e)
        return out

    # ----- alerts -----
    def alerts(self, status=None):
        with self.lock:
            data = self._read(self.alerts_file)
        return [a for a in data if status is None or a["status"] == status]

    def add_alert(self, alert):
        with self.lock:
            data = self._read(self.alerts_file)
            alert = dict(alert, id=_new_id("alert"), status="open", time=time.time())
            data.append(alert)
            self._write(self.alerts_file, data)
        return alert

    def touch_alert(self, alert_id, **changes):
        with self.lock:
            data = self._read(self.alerts_file)
            for a in data:
                if a["id"] == alert_id:
                    a.update(changes)
                    self._write(self.alerts_file, data)
                    return a
        return None

    def resolve_alert(self, alert_id, approve):
        """Approve: a new item joins the baseline; a moved item's baseline place (and
        reference picture) become where it is now. Dismiss: the baseline stays as it is,
        and later scans stay quiet about the same object in the same place (see
        Scanner._alert), so a wall corner the detector keeps boxing is dismissed once."""
        with self.lock:
            alert = next((a for a in self.alerts() if a["id"] == alert_id), None)
            if alert is None or alert["status"] != "open":
                return None
            if approve:
                obs = self.get(alert["observation_id"], self.observations, with_vector=True)
                if obs is None:
                    return None
                obs_ref = os.path.join(self.refs, f"{obs['id']}.jpg")
                o = dict(obs, source="approved alert")
                o.pop("id")
                if alert["kind"] == "moved" and self.get(alert["baseline_id"]):
                    target = alert["baseline_id"]
                    meta = self._metadata(dict(o, label=self.get(target)["label"]))
                    self.baseline.update(ids=[target], embeddings=[o["vector"].tolist()],
                                         metadatas=[meta])
                else:
                    target = self.add(self.baseline, o)
                if os.path.exists(obs_ref):
                    shutil.copyfile(obs_ref, os.path.join(self.refs, f"{target}.jpg"))
                return self.touch_alert(alert_id, status="approved", baseline_id=target,
                                        resolved=time.time())
            return self.touch_alert(alert_id, status="dismissed", resolved=time.time())

    # ----- scans -----
    def scans(self):
        with self.lock:
            return self._read(self.scans_file)

    def save_scan(self, summary):
        with self.lock:
            data = self._read(self.scans_file)
            data.append(summary)
            self._write(self.scans_file, data)
