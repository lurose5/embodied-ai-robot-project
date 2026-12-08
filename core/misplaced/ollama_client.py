"""Small Ollama HTTP client: image/text embeddings (EmbeddingGemma 2) and object detection.

No ROS here, so it can be tested on the host:  python3 ollama_client.py photo.jpg
"""
import base64
import io
import json
import math
import re
import sys
import time
import urllib.request

import numpy as np

import config


def _post(path, body, timeout=300):
    req = urllib.request.Request(config.OLLAMA_URL + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def jpeg_b64(image, quality=90):
    buf = io.BytesIO()
    image.convert("RGB").save(buf, "JPEG", quality=quality)
    return base64.b64encode(buf.getvalue()).decode()


def _normalize(vectors):
    v = np.asarray(vectors, dtype=np.float32)
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


# ===== EmbeddingGemma 2 =====
def embed_images(images, batch=8):
    """Pillow images -> (n, 768) unit vectors. Ollama takes images as {"image": base64}."""
    out = []
    for i in range(0, len(images), batch):
        inputs = [{"image": jpeg_b64(im)} for im in images[i:i + batch]]
        out.extend(_post("/api/embed", {"model": config.EMBED_MODEL, "input": inputs})["embeddings"])
    return _normalize(out) if out else np.zeros((0, 768), np.float32)


def embed_texts(texts):
    """Strings -> (n, 768) unit vectors in the SAME space as the image vectors."""
    if not texts:
        return np.zeros((0, 768), np.float32)
    return _normalize(_post("/api/embed", {"model": config.EMBED_MODEL, "input": list(texts)})["embeddings"])


# ===== object detection with a vision model =====
# qwen2.5vl answers with PIXEL boxes of the image it was given. Measured on the room
# video: its boxes are accurate only when both sides of the photo are multiples of 28
# and the photo has about 0.94 megapixels (smaller photos come back in a rescaled
# frame), so every photo is resized to that first. gemma4's boxes were not usable.
DETECT_PIXELS = 940_000
# Wording matters: naming categories in the prompt ("furniture, small items") made the
# model copy them as labels, and "locate every object" found almost nothing. This
# wording gave specific names and the most objects on frames of the room video.
DETECT_PROMPT = (
    "List the objects you can see in this {w}x{h} photo, from large furniture to small items, "
    "except walls, floor and ceiling. At most 20, no duplicates. Output a JSON list where each "
    'entry is {{"bbox_2d": [x1, y1, x2, y2], "label": "specific name, e.g. gray sofa, red mug"}} '
    "with pixel coordinates.")
_ENTRY = re.compile(r'\{[^{}]*?"bbox_2d"\s*:\s*\[([^\]]*)\][^{}]*?"label"\s*:\s*"([^"]*)"[^{}]*\}')


def detection_size(width, height):
    scale = math.sqrt(DETECT_PIXELS / (width * height))
    return max(28, round(width * scale / 28) * 28), max(28, round(height * scale / 28) * 28)


def _iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def detect(image, model=None):
    """Pillow image -> list of {label, box: (x0, y0, x1, y1) in pixels of `image`}.

    The label is only for people to read: matching uses the picture's embedding,
    so two scans that name the same object differently still match."""
    w, h = image.size
    sw, sh = detection_size(w, h)
    sent = image.convert("RGB").resize((sw, sh))
    body = {"model": model or config.DETECT_MODEL, "stream": False, "think": False,
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 1500},
            "messages": [{"role": "user", "content": DETECT_PROMPT.format(w=sw, h=sh),
                          "images": [jpeg_b64(sent)]}]}
    text = _post("/api/chat", body)["message"]["content"]
    objects = []
    # Read entry by entry, so an answer cut off at the length limit still counts
    for numbers, label in _ENTRY.findall(text):
        try:
            x0, y0, x1, y1 = [float(v) for v in numbers.split(",")]
        except ValueError:
            continue
        box = (max(0.0, x0) * w / sw, max(0.0, y0) * h / sh,
               min(sw, x1) * w / sw, min(sh, y1) * h / sh)
        if box[2] - box[0] < 4 or box[3] - box[1] < 4:
            continue
        if (box[2] - box[0]) * (box[3] - box[1]) < config.MIN_BOX_FRACTION * w * h:
            continue
        # A box across the whole photo is a wall or the floor seen up close (in Gazebo,
        # qwen called the arena walls "gray sofa"), not an object
        if box[2] - box[0] > 0.9 * w or (box[2] - box[0]) * (box[3] - box[1]) > 0.5 * w * h:
            continue
        # The model sometimes repeats entries: keep the first of near-identical boxes
        if any(_iou(box, o["box"]) > 0.8 for o in objects):
            continue
        objects.append({"label": label.strip() or "object", "box": box})
    return objects


def crop(image, box, margin=0.12):
    """The object's picture with a small margin, for the embedding and the reference picture."""
    x0, y0, x1, y1 = box
    mx, my = (x1 - x0) * margin, (y1 - y0) * margin
    w, h = image.size
    return image.crop((max(0, x0 - mx), max(0, y0 - my), min(w, x1 + mx), min(h, y1 + my)))


if __name__ == "__main__":
    from PIL import Image
    photo = Image.open(sys.argv[1]).convert("RGB")
    t = time.time()
    found = detect(photo)
    print(f"{len(found)} objects in {time.time() - t:.1f} s")
    vectors = embed_images([crop(photo, o["box"]) for o in found])
    for o, v in zip(found, vectors):
        print(f"  {o['label']:<28} box={tuple(round(b) for b in o['box'])}  |v|={np.linalg.norm(v):.2f}")
