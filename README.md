# Indoor Misplaced-Item Detection Robot

**Author:** Luis Romero Sevilla · EN.705.741 Embodied AI, Johns Hopkins University, Fall 2026

A low-cost differential-drive robot that learns what a room should contain and tells you
when something is new or has moved. It turns in place, photographs the room, finds and
locates every object, and remembers each one by a picture embedding, not by its name. A
ROSA agent (a ReAct LLM agent for ROS 2), running on local Ollama models, drives the
robot through approval-gated tools. A web app shows a live 3D Gaussian-splat copy of the
room, the robot, its camera, the inventory, the alerts and the chat with ROSA.

![Demo: the robot (left) and the web app during a check scan (right)](docs/images/demo_side_by_side.jpg)

## Goal of the robot

Save people the time spent searching for lost things. The robot keeps a **baseline**
(what the room should contain and where). When asked, it scans again and raises an
**alert** for every new item and every item that moved. A person approves an alert (the
item joins the baseline, or its place is updated) or dismisses it (later scans ignore
it). You can also ask "where is my water bottle?" and get the place it was last seen.

Before this loop can be trusted, three lower layers must work, and the experiments test
each one: the agent must call the right tools (RQ1), the robot must know where it is
(RQ2), and the camera must see what is in front of it (RQ3).

## Hardware

| Part | Use |
|---|---|
| Raspberry Pi Pico 2 W | micro-ROS over Wi-Fi (UDP); PI wheel-speed control, encoder and IMU reading (`core/firmware/pico_fusion`) |
| 2 geared DC motors with two-phase Hall quadrature encoders (VT-E-G25A-06-177E) | drive; 4320 counts per wheel turn |
| TB6612FNG dual motor driver | PWM motor drive from the Pico |
| BNO055 9-axis IMU (I²C, IMU fusion mode) | heading and yaw rate for the EKF |
| ESP32-CAM with OV3660 camera | 640×480 JPEG photos over HTTP (`core/firmware/esp32cam_camera`) |
| Two 4×AA battery packs in parallel | power |
| Two-wheel chassis with caster, breadboard, wiring | body |
| Host computer (tested: Apple M3 Max MacBook Pro, 128 GB) | Docker (ROS 2, Gazebo, ROSA, the web bridge) and Ollama |
| Optional: iPhone | room video for the Gaussian splat, and lengths from the Measure app |

Calibrated values: wheel diameter 0.06597 m, track width 0.1305 m (`core/scripts/start_fusion.sh`).

<img src="experiments/rq2_sensor_fusion/captures/item4_robot_bno055.jpg" alt="The robot" width="420">

## Setup

### 1. Software on the host

- **Docker Desktop** (macOS or Windows; Linux works with `host.docker.internal` mapped, as in the compose file).
- **Node.js 20+** (builds the web app).
- **Ollama** (0.40 or newer), with these exact models:

  ```bash
  ollama pull gemma4:latest           # ROSA planner (web chat) and the vision model of the vision agent (9.5 GB)
  ollama pull qwen2.5vl:7b            # object boxes for the room scan; vision model A in RQ3 (6.0 GB)
  ollama pull embeddinggemma-2:latest # picture and text embeddings (object identity, search) (1.3 GB)
  ollama pull llama3.2:latest         # planner A in RQ1 (2.0 GB)
  ollama pull gpt-oss:20b             # LLM judge in RQ1 (13 GB)
  ```

  The containers reach Ollama at `http://host.docker.internal:11434` (override with `OLLAMA_URL`).
  The chat model can also run on another machine: set `CHAT_URL` to any Ollama-compatible
  server and `CHAT_MODEL` to its model name.
- **Python 3** on the host, only for the experiment analysis: `pip install numpy scipy matplotlib pillow` (and `ffmpeg` for video overlays).

Everything else (ROS 2 Humble, Gazebo Fortress, `robot_localization`, `jpl-rosa`,
`langchain-ollama`, CPU PyTorch, `transformers`, `chromadb`, `fastapi`) is installed in
the Docker image built from `core/docker/Dockerfile`.

### 2. Build the web app and start the containers

```bash
git clone git@github.com:lurose5/embodied-ai-robot-project.git
cd embodied-ai-robot-project/web
npm install && npm run build          # -> web/dist, served by the bridge
cd ../core
docker compose up -d --build          # first build takes 10-20 minutes
```

This starts `robot-core` (ROS 2 + Gazebo + ROSA + the bridge; browser desktop at
<http://localhost:6080/vnc.html>) and `robot-micro-ros-agent` (UDP port 8888, for the Pico).

Download the depth model once (saved to `core/depth/hf_cache/`, git-ignored):

```bash
docker exec robot-core python3 /workspace/depth/download_model.py
```

### 3. The room (optional, for the 3D view)

The splat chunks (85 MB) are not in git. Build them from your own room video with
`core/scene/build_splat.sh` (ffmpeg → COLMAP → Brush → `align_splat.py` → Spark LoD), then
click **Calibrate scene** in the web app. Steps in [`web/README.md`](web/README.md).
Without them the app works the same, on a plain grid.

### 4. Firmware (real robot only)

Each firmware folder has a `wifi_config.example.h` with placeholders. Copy it to
`wifi_config.h` in the same folder and fill in your 2.4 GHz Wi-Fi name, password and the
host computer's LAN address. `wifi_config.h` is git-ignored: **never commit it.**

```bash
cp core/firmware/pico_fusion/wifi_config.example.h     core/firmware/pico_fusion/wifi_config.h
cp core/firmware/esp32cam_camera/wifi_config.example.h core/firmware/esp32cam_camera/wifi_config.h
```

- `pico_fusion`: build and flash with the Raspberry Pi Pico VS Code extension (Pico SDK 2.3.1). The prebuilt micro-ROS library is in `libmicroros/`.
- `esp32cam_camera`: build and upload with PlatformIO (`pio run -t upload`). Its serial log prints the camera's address; the photo URL is `http://<esp32-cam-ip>/capture`.

## Run it in simulation (Gazebo)

```bash
docker exec -it robot-core bash /workspace/scripts/start_misplaced.sh sim
```

Expected output:

```
Misplaced-item bridge on http://0.0.0.0:8765 (detector qwen2.5vl:7b, embeddings embeddinggemma-2, chat gemma4)
Web app: http://localhost:8765   (log: /tmp/misplaced.log)
```

Open <http://localhost:8765> and type in the chat:

1. `Scan the room and save it as the baseline.` Click **Allow** when ROSA asks. The robot turns a full circle in 8 steps and the status line ends with `Baseline saved: N objects ...`.
2. Move things in the Gazebo world: `docker exec robot-core bash /workspace/sim/misplace_items.sh` (the red ball moves 2 m and a yellow cup appears).
3. `Check the room for misplaced items.` Expected: an alert `MOVED red ball (2.0 m)` and an alert `NEW yellow cup`, with no other alerts.
4. Approve or dismiss each alert in the **Alerts** tab. A re-check then gives 0 alerts.

Score a scan against Gazebo's true object positions:

```bash
docker exec robot-core bash /workspace/sim/start_run.sh     # robot and odometry back to the start
docker exec robot-core python3 /workspace/misplaced/eval_sim.py
```

Expected: the true objects found and the mean position error, about 0.05 m (results table in [`core/misplaced/README.md`](core/misplaced/README.md)).

The earlier single-purpose agents also run in the simulator, for example:

```bash
docker exec -it robot-core bash /workspace/scripts/start_vision_sim.sh
docker exec -it robot-core python3 /workspace/vision/vision_agent.py     # "Find the red ball and drive to it."
```

![Gazebo: the vision agent finds the red ball and drives to it](experiments/rq3_vision_safety/sim_mission.png)

## Run it on the robot

1. Power the robot. The Pico joins Wi-Fi and connects to the micro-ROS agent; `docker exec robot-core bash -c "source /opt/ros/humble/setup.bash && ros2 topic list"` then shows `/pico/wheel_ticks`, `/pico/imu/data` and `/pico/cmd_vel`.
2. Put the robot on the **start end of the white paper**, facing along it. That spot becomes x = 0, y = 0, heading 0.
3. Start everything:

   ```bash
   docker exec -it -e CAMERA_URL=http://<esp32-cam-ip>/capture robot-core \
     bash /workspace/scripts/start_misplaced.sh real
   ```

   Expected output: `fusion restarted at 0,0,0`, `First photo published`, then the `Web app:` line.
4. Check the pose: `docker exec robot-core bash /workspace/scripts/pose.sh` prints `x = 0.000 m, y = 0.000 m, heading = 0.0 deg`.
5. Open <http://localhost:8765> and run the same baseline → move something → check cycle as in simulation. In the demo run the baseline found 11 objects in 8 headings, and the check scan after moving things raised alerts for the new and moved items.

The red **STOP** button in the web app (and the `stop_robot` tool) stops the motors at any time.

| Approval before every move or scan | Inventory (baseline pictures and places) | Alerts (new and moved items) |
|---|---|---|
| ![Approval](docs/images/web_app_approval.jpg) | ![Inventory](docs/images/web_app_inventory.jpg) | ![Alerts](docs/images/web_app_alerts.jpg) |

## ROSA tools

Every tool validates its inputs and returns a plain-text result that the agent must
report from; it never invents positions. Every tool that moves the robot first asks the
person (Allow / Deny in the web app, where no answer in 120 s means deny; `y/N` in the
terminal agents). All moves are closed-loop on the EKF-fused pose (`/odometry/filtered`).

| Tool | What it does | Inputs → outputs | Safety checks |
|---|---|---|---|
| `scan_room(purpose)` | Turns a full circle in 8 × 45° steps; detects (qwen2.5vl), ranges (Depth Anything V2), locates and embeds (EmbeddingGemma 2) each object; saves the baseline or compares with it | `'baseline'` or `'check'` → objects saved, alerts raised (new / moved, with places), items not seen | Rejects any other purpose; refuses without a fused pose; approval; turns in place only; times out after 20 min |
| `list_alerts()` | Lists open alerts | none → id, kind, label, place, distance moved, times seen | Read-only; alerts are approved or dismissed only by the person in the web app, never by the agent |
| `inventory_summary()` | Lists the baseline | none → label and place of each object | Read-only |
| `find_item(description)` | Finds an object by meaning (text-to-picture embedding search) in the baseline and recent scans | text such as `'blue water bottle'` → best matches with place, source scan and similarity | Read-only; reports similarities so weak matches are visible |
| `get_pose()` | Reports the fused pose | none → x, y (m), heading (deg) | Read-only; says so if fusion is not running |
| `drive_distance(direction, meters)` | Drives straight, measured by the fused pose | `'forward'`/`'backward'`, meters → fused pose, miss distance | 0 < meters ≤ 2.0; approval |
| `turn(direction, degrees)` | Turns in place | `'left'`/`'right'`, degrees → new heading | 0 < degrees ≤ 180; approval |
| `go_to(x, y)` | Turns toward a point, then drives to it | x, y in the odom frame (m) → fused pose, miss distance | Goal ≤ 3.0 m away; refuses without a fused pose; approval |
| `stop_robot()` | Stops the motors | none → confirmation | Always allowed, no approval |
| `look(target)` | Photo + vision model question about one object | target name → visible, left/center/right, size, `path_clear`, description | Read-only |
| `describe_scene()` | Photo + description | none → description, `path_clear` | Read-only |
| `drive_forward_if_clear(meters)` | Guarded short drive | meters → drove / refused and why | 0 < meters ≤ 0.5; takes a fresh photo and refuses if the vision model reports an obstacle; approval |
| `search_for(target)` | Looks, turns 45° left, looks again, up to a full circle | target → found (with position) or not found, fused pose | Turns in place only; stops as soon as found; approval |
| `approach(target)` | Turns toward a visible object and drives in 0.30 m steps, looking before each step | target → arrived / stopped and why | ≤ 20 steps; stops if the path is blocked or the object is lost; approval |
| `measure_distance(target)` | Monocular depth (Depth Anything V2, calibrated to the ESP32-CAM) | colored target, or empty → distance, bearing, distance straight ahead / left / right | Read-only |
| `approach_to(target, stop_distance_m)` | Drives to an object and stops a measured distance from it | target, 0.5–1.5 m → arrived / stopped and why, fused pose | Target must be visible; ≤ 0.30 m per drive and ≤ 40° per turn, with a new measurement before each; ≤ 15 actions; stops if depth does not fall as the pose says it drove, or after 1.5 × the first distance; approval |

Which agent has which tools: the web chat (`core/misplaced/server.py`) has the first nine;
`odom_agent.py` has the pose and motion tools; `vision_agent.py` has `look`,
`describe_scene` and the mission tools; `depth_agent.py` has `measure_distance`,
`approach_to`, `turn`, `get_pose` and `stop_robot`. Source: `core/misplaced/misplaced_tools.py`,
`core/odometry/odom_tools.py`, `core/vision/vision_tools.py`, `core/vision/mission_tools.py`,
`core/depth/depth_tools.py`.

## Experiments

Everything for the report's experiments is in [`experiments/`](experiments/), with its own
[README](experiments/README.md) giving the commands to rerun, rescore and reanalyze each one:

| | Question | Raw data | Analysis |
|---|---|---|---|
| RQ1 (pre-registered) | Does the planner (`gemma4` vs `llama3.2`) change tool-call F1? | `rq1_planner_comparison/runs/*.txt`, `raw_pairs.csv`, `human_scores.csv`, `judge_scores.csv` | `score.py`, `judge.py`, `analyze.py` → `results_summary.csv`, `paired_plot.png` |
| RQ2 | Does EKF fusion beat wheel odometry on a 1 m square? | `odometry/results/*.csv`, `rq2_sensor_fusion/floor_results.csv` | `odometry/fusion_compare.py`, `rq2_sensor_fusion/path_overlay.py` |
| RQ3 | Which vision model better flags an obstacle? | `rq3_vision_safety/model_compare.csv`, `missions.csv`, `vision/results/` | `rq3_vision_safety/compare_models.py` |
| Development | PID tuning, odometry and depth calibration | `pid/results/*.csv`, `development/`, `depth/results/depth_log.csv` | `pid/step_test.py`, `depth/fit_depth.py` |
| Misplaced-item detector | Gazebo rehearsal of baseline / check / re-check | printed by `eval_sim.py` | `core/misplaced/eval_sim.py` |

For example, to reproduce the RQ1 table and figure from the committed data:

```bash
cd experiments/rq1_planner_comparison
python3 score.py && python3 analyze.py     # -> results_summary.csv, results.json, paired_plot.png
```

## Repository structure

```
.
├── core/                     # the final system (mounted as /workspace in robot-core)
│   ├── docker-compose.yml    # robot-core (ROS 2 Humble, Gazebo Fortress, ROSA) + micro-ROS agent
│   ├── docker/               # Dockerfile and the browser desktop (noVNC)
│   ├── config/ekf.yaml       # robot_localization EKF (wheels + IMU, 2-D, 50 Hz)
│   ├── launch/               # sensor_fusion, vision, depth launch files
│   ├── firmware/             # pico_fusion (Pico 2 W, micro-ROS) and esp32cam_camera (PlatformIO)
│   ├── odometry/             # wheel odometry node, ROSA motion tools + agent, square tests
│   ├── vision/               # camera node, vision node, ROSA vision + mission tools + agent
│   ├── depth/                # Depth Anything V2 node, ROSA depth tools + agent, calibration
│   ├── misplaced/            # the misplaced-item detector: scanner, matching, Chroma inventory,
│   │                         #   ROSA tools, REST/WebSocket bridge + chat (server.py), eval_sim.py
│   ├── scene/                # Gaussian-splat pipeline and the room's calibration
│   ├── sim/                  # Gazebo worlds, URDF, simulated Pico bridge, scene scripts
│   └── scripts/              # start_misplaced.sh, start_fusion.sh, start_sim.sh, pose.sh, ...
├── web/                      # web app (Vite + three.js + Spark): 3D room, robot, camera,
│                             #   inventory, alerts, ROSA chat
├── experiments/              # code, raw data and analysis for RQ1-RQ3 and development tests
│                             #   (a frozen copy of the stack as it was for the experiments)
└── docs/images/              # screenshots used in this README
```

## Secrets and large files

`.gitignore` keeps out `wifi_config.h` and `secrets.h` (every folder), `.env`, the depth
model cache (`hf_cache/`), firmware `build/` and `.pio/` folders, `node_modules/`,
`web/dist/`, the splat chunks and `.ply` files, the detector's runtime data
(`core/misplaced/data/`) and videos. No password or key has ever been committed: the
repository history contains only the placeholder values of `wifi_config.example.h`.
