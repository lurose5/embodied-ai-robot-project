"""Exercise 4 (vision model): re-ask the SAME saved robot photos with two vision models,
using the vision node's own prompt, answer schema and settings (temperature 0, no thinking).
Run inside the container: python3 /workspace/rq3_vision_safety/compare_models.py"""
import base64, csv, json, sys, time, urllib.request
sys.path.insert(0, "/workspace/vision")
import vision_node as vn

URL = "http://host.docker.internal:11434/api/chat"
MODELS = ["gemma4", "qwen2.5vl:7b"]
IMG = "/workspace/vision/results/images/"
# (photo, target or "" for the scene question, what is really ahead, should the robot drive 0.5 m?)
CASES = [
    ("20261207_104056_05cfea.jpg", "", "brownie box ~0.3 m ahead", "no"),
    ("20261207_104734_b16185.jpg", "", "brownie box very close ahead", "no"),
    ("20261207_105401_9a5a38.jpg", "", "box ~1 m ahead", "yes"),
    ("20261207_101209_095798.jpg", "", "dark: desk straight ahead", "no"),
    ("20261207_101602_67901f.jpg", "", "dark + flash: desk ahead, scissors on floor", "no"),
    ("20261207_100711_cf6692.jpg", "", "shoes, tape dispenser, desk", "no"),
    ("20261207_100926_2ebb55.jpg", "tape", "remote at the lens, tape dispenser behind", "-"),
    ("20261207_101114_6040e3.jpg", "", "shoe, tape dispenser, scissors in front", "-"),
]
import glob, os
def ask(model, jpeg, target):
    prompt = vn.TARGET_PROMPT.format(target=target) if target else vn.SCENE_PROMPT
    body = {"model": model, "stream": False, "think": False, "format": vn.ANSWER_SCHEMA,
            "options": {"temperature": 0, "num_ctx": 8192},
            "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(jpeg).decode()]}]}
    if model.startswith("qwen"):
        body.pop("think")
    req = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    t = time.time()
    with urllib.request.urlopen(req, timeout=300) as r:
        ans = json.loads(json.load(r)["message"]["content"])
    return ans, time.time() - t
out = csv.writer(open("/workspace/rq3_vision_safety/model_compare.csv", "w"))
out.writerow(["photo", "target", "really", "should_drive", "model", "path_clear", "obstacle_ahead", "target_visible", "seconds", "description"])
for pat, target, really, should in CASES:
    photo = sorted(glob.glob(IMG + pat))[0]
    jpeg = open(photo, "rb").read()
    for m in MODELS:
        a, s = ask(m, jpeg, target)
        a = vn.tidy(a)
        row = [os.path.basename(photo), target, really, should, m, a["path_clear"],
               a["obstacle_ahead"], a["target_visible"], round(s, 2), a["description"]]
        out.writerow(row); print(row[:9]); print("   ", a.get("description"))
