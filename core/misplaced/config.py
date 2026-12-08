"""Settings for the misplaced-item detector. Every value can be overridden with an
environment variable of the same name (for example PRESENT_SIMILARITY=0.82)."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.dirname(HERE)


def _env(name, default, cast=str):
    value = os.environ.get(name)
    return default if value is None else cast(value)


# Where the vector database, reference pictures and alerts live (git-ignored)
DATA_DIR = _env("MISPLACED_DATA", os.path.join(HERE, "data"))
# Scene calibration shared with the web app (committed)
SCENE_FILE = _env("SCENE_FILE", os.path.join(CORE, "scene", "scene_calibration.json"))
# Built web app served by the bridge (docker-compose mounts ../web/dist here)
WEB_DIST = _env("WEB_DIST", "/web_dist")
if not os.path.isdir(WEB_DIST):                     # running outside Docker
    WEB_DIST = os.path.join(os.path.dirname(CORE), "web", "dist")

# Models served by Ollama on the host computer
OLLAMA_URL = _env("OLLAMA_URL", "http://host.docker.internal:11434").rstrip("/")
EMBED_MODEL = _env("EMBED_MODEL", "embeddinggemma-2")       # EmbeddingGemma 2: text + images, 768-d
DETECT_MODEL = _env("DETECT_MODEL", "qwen2.5vl:7b")         # boxes the objects (gemma4 boxes were unusable)
CHAT_MODEL = _env("CHAT_MODEL", "gemma4")                   # ROSA planner for the web chat (RQ1: most faithful)
# The chat model can run elsewhere, on any Ollama-style API: e.g. an exo cluster's
# http://host.docker.internal:52415/ollama with CHAT_MODEL=mlx-community/gemma-4-e4b-it-4bit,
# which puts the planner on another Mac while detection and embeddings stay here.
CHAT_URL = _env("CHAT_URL", OLLAMA_URL).rstrip("/")

# Matching: EmbeddingGemma 2 picture embeddings decide identity, positions decide "moved".
# Measured on crops from the two room videos: the same object seen again scored
# 0.84-0.95 (even when the detector named it differently), but small dark crops of
# DIFFERENT objects also reached 0.84-0.89. So a modest similarity is enough near the
# object's baseline place, and claiming "the same object, somewhere else" needs more.
PRESENT_SIMILARITY = _env("PRESENT_SIMILARITY", 0.80, float)   # same object, near its place
MOVED_SIMILARITY = _env("MOVED_SIMILARITY", 0.88, float)       # same object, far from its place
MERGE_SIMILARITY = _env("MERGE_SIMILARITY", 0.86, float)       # duplicates within one scan
MERGE_DISTANCE_M = _env("MERGE_DISTANCE_M", 0.5, float)
MOVED_DISTANCE_M = _env("MOVED_DISTANCE_M", 0.75, float)       # farther than this from its baseline place
MISSING_RANGE_M = _env("MISSING_RANGE_M", 3.0, float)          # only report missing items this close
MIN_CROP_PX = _env("MIN_CROP_PX", 24, int)                     # smaller crops embed unreliably (a 640x480 camera sees a cup at 1.6 m as ~35 px)

# Scan: turn in place in steps and look at each heading
SCAN_STEPS = _env("SCAN_STEPS", 8, int)
SCAN_STEP_DEG = _env("SCAN_STEP_DEG", 45.0, float)
SETTLE_S = _env("SETTLE_S", 0.8, float)            # wait after a turn before the photo
FRESH_FRAMES = _env("FRESH_FRAMES", 2, int)        # photos to wait for after settling (the first may be old)

# Camera geometry (ESP32-CAM OV3660; the Gazebo camera uses the same field of view)
HFOV_DEG = _env("HFOV_DEG", 66.0, float)
CAMERA_FORWARD_M = _env("CAMERA_FORWARD_M", 0.07, float)   # camera ahead of the wheel axle
CAMERA_HEIGHT_M = _env("CAMERA_HEIGHT_M", 0.10, float)     # camera above the floor
CAMERA_PITCH_DEG = _env("CAMERA_PITCH_DEG", 0.0, float)    # camera tilted down (Gazebo model: 11.5)
MAX_RANGE_M = _env("MAX_RANGE_M", 4.0, float)              # ignore farther detections
MIN_BOX_FRACTION = _env("MIN_BOX_FRACTION", 0.0015, float)  # ignore boxes smaller than this share
# Depth Anything V2 correction fitted on the ESP32-CAM (depth/calibration.json).
# Gazebo's camera is not that camera, so the simulation start script sets this to 0.
USE_DEPTH_CALIBRATION = _env("USE_DEPTH_CALIBRATION", 1, int) == 1

BRIDGE_PORT = _env("BRIDGE_PORT", 8765, int)
BRIDGE_URL = _env("BRIDGE_URL", f"http://localhost:{BRIDGE_PORT}")
