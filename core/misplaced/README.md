# Misplaced-item detector (core)

The robot remembers what the room should contain (the **baseline**) and, when asked,
scans again and raises an **alert** for every new item and every item that moved.
A person approves or dismisses each alert in the web app (`web/`); approved items join
the baseline. ROSA, the robot's agent, is reached through the chat in the web app.

```
robot camera -> qwen2.5vl:7b (boxes) -> Depth Anything V2 (distance in each box)
             -> position in the room (fused pose + pinhole camera)
             -> crop = reference picture -> EmbeddingGemma 2 picture vector
             -> Chroma vector database -> compare with the baseline -> alerts
```

## Why embeddings, not names

The vision model names things inconsistently ("mug", then "white cup"). Names here are
labels for people only. **Identity comes from EmbeddingGemma 2 picture embeddings** of
each object's crop: the same object seen again lands close to its baseline picture, and
an object far from every baseline picture is an outlier, i.e. a new item. Text and
pictures share one embedding space, so `find_item("something to drink from")` also works.

Decision rule (`matching.py`, thresholds in `config.py`):

| status  | rule |
|---------|------|
| present | similarity >= 0.80 to a baseline item **and** within 0.75 m of its baseline place |
| moved   | similarity >= 0.88 to a baseline item but farther than 0.75 m from its place |
| new     | neither (an outlier) |

Why two thresholds: on crops from the room video, the same object seen from another
frame scored 0.84 to 0.95 (one box was named "green box" in one frame and "white box" in
the other, and still scored 0.84), but small dark crops of different objects also
reached 0.84 to 0.89 (`eval/embedding_pairs_room_video.jpg`). Near its own place, a
modest similarity is enough; claiming "the same object, somewhere else" needs more.

One baseline item is one physical object, so each can be claimed once: "present" pairs
are assigned first, then "moved" pairs, each most-similar first. Without that rule a
Gazebo check scan called a new yellow cup "present": it stood 0.57 m from the baseline
blue box and scored 0.86 against the box's picture (the arena's plain-colored shapes
score 0.80 to 0.87 against each other), while the box itself scored 0.98.

Alerts: approving one adds the item to the baseline (or moves its baseline place);
dismissing one means "not an item" (the detector sometimes boxes a wall corner), and
later scans stay quiet about the same object in the same place. A repeat of an open
alert counts up its `times_seen` instead of raising another. A new baseline closes the
open alerts as "superseded".

Detector choice: on frames of the room video, gemma4's boxes were unusable (it labelled
regions "furniture" and "small items"); qwen2.5vl:7b's pixel boxes were accurate when the
photo was resized to sides that are multiples of 28 and about 0.94 megapixels.

## Files

| file | what it does |
|------|--------------|
| `server.py` | the bridge: ROS 2 node (pose, camera, moves) + REST/WebSocket API + ROSA chat; serves `web/dist` |
| `scanner.py` | turn in place, photograph, detect, locate, embed, compare, raise alerts |
| `matching.py` | merge views of one object within a scan; present / moved / new (pure NumPy) |
| `geometry.py` | box + depth + robot pose -> position in the odom frame |
| `inventory.py` | Chroma collections `baseline` and `observations`, reference pictures, alerts |
| `ollama_client.py` | EmbeddingGemma 2 (pictures and text) and qwen2.5vl detection through Ollama |
| `misplaced_tools.py` | ROSA tools: `scan_room`, `list_alerts`, `inventory_summary`, `find_item` |
| `approvals.py` | every move or scan asks the person in the web chat (Allow / Deny; no answer = deny) |
| `config.py` | every setting, each can be overridden by an environment variable |

Runtime data goes to `data/` (git-ignored): `chroma/`, `refs/` (reference pictures),
`frames/` (scan photos), `alerts.json`, `scans.json`.

## Run

On the host: Ollama with `embeddinggemma-2`, `qwen2.5vl:7b` and `gemma4` pulled, and the
web app built (`cd web && npm install && npm run build`). Then:

```bash
cd core && docker compose up -d --build
docker exec -it robot-core bash /workspace/scripts/start_misplaced.sh sim     # Gazebo
```

For the real robot, place it on the **start end of the white paper**, facing along the
paper (this spot becomes x = 0, y = 0, heading 0), then:

```bash
docker exec -it -e CAMERA_URL=http://<esp32-cam-ip>/capture robot-core \
  bash /workspace/scripts/start_misplaced.sh real
```

Open http://localhost:8765 and ask ROSA in the chat:

1. "Scan the room and save it as the baseline." (Allow the scan when asked.)
2. Move or add something in the room.
3. "Check the room for misplaced items." New and moved items appear as alerts.
4. Approve (adds to the baseline) or dismiss each alert in the Alerts tab.

`POST /api/scan {"mode": "baseline" | "check"}` starts a scan without the chat (tests).

## Gazebo rehearsal

Inside the container, with the vision arena running and the bridge started:

```bash
bash /workspace/sim/start_run.sh          # robot to the start, odometry + EKF zeroed
curl -X POST localhost:8765/api/scan -H 'content-type: application/json' -d '{"mode":"baseline"}'
bash /workspace/sim/misplace_items.sh     # red ball moves 2 m; a yellow cup appears
bash /workspace/sim/start_run.sh
curl -X POST localhost:8765/api/scan -H 'content-type: application/json' -d '{"mode":"check"}'
python3 /workspace/misplaced/eval_sim.py  # score the latest scan against the true positions
```

`start_run.sh` is the simulator's version of putting the robot on the white paper. Each
scan is a full turn in place, and in Gazebo the fused heading drifts about 8 to 10
degrees per turn (four turns left it 32 degrees off), which rotates every position the
scan records. `eval_sim.py` therefore prints two scores: positions as recorded
(odometry), and positions re-projected from Gazebo's true robot pose, which isolates
the perception error (detector box + floor ranging).

Results (8 headings of 45 degrees, robot reset to the start before each scan):

| scan | true objects found | mean error, odometry / true pose | outcome |
|------|--------------------|----------------------------------|---------|
| baseline | 3 of 4 | 0.06 / 0.04 m | blue box missed (see below) |
| check: ball moved 2 m, cup added | 4 of 5 | 0.07 / 0.05 m | ball MOVED (0.98 alike, 2.0 m), cup NEW (0.87 at best), 2 in place; no false alerts |
| re-check, after accepting the ball's new place and dismissing the cup | 4 of 5 | 0.07 / 0.05 m | 3 in place, cup ignored; 0 alerts |

The blue box is half hidden behind the brown box from the start point and falls at the
edge of the 45-degree photo, so qwen2.5vl never sees it whole; 30-degree steps
(`SCAN_STEPS=12 SCAN_STEP_DEG=30`) would give more overlap at 1.5 times the scan time.
Before the robot was reset between scans, four full turns had left the odometry heading
32 degrees off, and one check scan placed everything about 21 degrees around from the
truth (1 of 5 within 0.5 m as recorded).
