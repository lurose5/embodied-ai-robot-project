# Experiments

Everything needed to re-run, re-score and re-analyze the experiments in the project report
(*Toward a Misplaced-Item Robot: A Pre-Registered Pilot of Local LLM Planners, Sensor Fusion,
and Vision on a Low-Cost ROSA Robot*), together with the raw data of the runs already done.

| Report | Question | Folder | Where it runs |
|---|---|---|---|
| RQ1 (primary, pre-registered) | Does the planner model (`gemma4` vs `llama3.2`) change the ROSA agent's tool-call F1? | [`rq1_planner_comparison/`](rq1_planner_comparison/) | Gazebo |
| RQ2 (secondary) | Does steering by the EKF-fused pose beat wheel odometry alone on a 1 m square? | [`rq2_sensor_fusion/`](rq2_sensor_fusion/) | Real robot (+ Gazebo) |
| RQ3 (secondary) | Which vision model (`gemma4` or `qwen2.5vl:7b`) better flags an obstacle before driving? | [`rq3_vision_safety/`](rq3_vision_safety/) | Real robot photos |
| Table V (development) | PID tuning, odometry and depth calibration | [`pid/`](pid/), [`development/`](development/), [`depth/`](depth/) | Real robot / Gazebo |

> **Wi-Fi credentials are never committed.** Each firmware folder has a `wifi_config.example.h`.
> Copy it to `wifi_config.h` in the same folder and fill it in locally. `wifi_config.h` is listed
> in the repository's `.gitignore`. Check with `git status` before every commit that it does not appear.

---

## 1. Folder layout

This folder is mounted inside the Docker container as **`/workspace`**, so every path below that
starts with `/workspace/` is this folder.

```
experiments/
├── docker-compose.yml        # Gazebo + ROS 2 container (m8-gazebo) and the micro-ROS Agent
├── docker/                   # Dockerfile (ROS 2 Humble, Gazebo Fortress, ROSA, robot_localization, PyTorch CPU)
├── config/ekf.yaml           # robot_localization EKF settings (50 Hz, 2-D, wheels + IMU)
├── launch/                   # sensor_fusion / depth / vision launch files
├── sim/                      # Gazebo worlds (odometry_test, vision_arena), URDF, simulated Pico bridge
├── odometry/                 # odometry node, move_test.py (squares, turns), fusion_compare.py, ROSA odom tools
├── depth/                    # Depth Anything V2 node, ROSA depth tools + agent, calibration (fit_depth.py)
├── vision/                   # camera + vision nodes, ROSA vision/mission tools + agent
├── firmware/
│   ├── pico_fusion/          # Pico 2 W: wheel speed control, encoders, BNO055, micro-ROS (RQ2, RQ3)
│   ├── pico_pid/             # Pico 2 W: PID firmware with tunable gains (PID tuning)
│   └── esp32cam_camera/      # ESP32-CAM photo server (PlatformIO / Arduino)
├── scripts/                  # shared start/check scripts (start_fusion.sh, start_sim.sh, ...)
├── rq1_planner_comparison/   # plan, frozen gold labels, runner, scorer, judge, analysis, raw transcripts
├── rq2_sensor_fusion/        # square tests, path overlay, floor results, captures
├── rq3_vision_safety/        # model comparison script, labelled photos results, mission logs
├── pid/                      # PID step tests and results
└── development/              # odometry calibration data
```

## 2. Prerequisites (once)

1. **Docker Desktop** (Apple Silicon or Intel Mac, or Windows).
2. **Ollama** running on the host computer, with the models used in the report:
   ```bash
   ollama pull llama3.2:latest      # planner A (3B, 2.0 GB)
   ollama pull gemma4:latest        # planner B and vision model (9.5 GB)
   ollama pull qwen2.5vl:7b         # vision model A for RQ3 (6.0 GB)
   ollama pull gpt-oss:20b          # rubric judge for RQ1 (13 GB)
   ```
   The container reaches Ollama at `http://host.docker.internal:11434` (set `OLLAMA_URL` to change it).
3. **Python 3 on the host** for scoring and analysis: `pip install numpy scipy matplotlib pillow`.
   `ffmpeg` is needed only for `path_overlay.py`.
4. **Firmware tools** (real robot only): the Raspberry Pi Pico VS Code extension (Pico SDK 2.3.1)
   for `pico_fusion` / `pico_pid`, and VS Code + PlatformIO for `esp32cam_camera`.

## 3. Start the stack

```bash
cd experiments
docker compose up -d --build        # first build takes a while
docker exec -it m8-gazebo bash      # a shell inside the container
```
The container's desktop (Gazebo, xterms) is at <http://localhost:6080/vnc.html>.

Download the depth model once (inside the container; saved to `depth/hf_cache/`, which is git-ignored):
```bash
python3 /workspace/depth/download_model.py
```

### Real robot only

1. Wi-Fi: in `firmware/pico_fusion/` (or `pico_pid/`) copy `wifi_config.example.h` to `wifi_config.h`
   and set `WIFI_SSID`, `WIFI_PASSWORD` (2.4 GHz) and `ROS_AGENT_IP` (your computer's LAN address).
   Do the same in `firmware/esp32cam_camera/`.
2. Build and flash `pico_fusion` with the Pico extension; upload `esp32cam_camera` with PlatformIO.
   The ESP32-CAM prints its address on the serial monitor (115200 baud).
3. The micro-ROS Agent container (`m8-micro-ros-agent`) listens on UDP 8888 and starts with the stack.
   Power the robot and check the topics: `bash /workspace/scripts/real_check.sh`.
4. Hardware: Pico 2 W, TB6612FNG, two geared DC motors with quadrature encoders, BNO055 (IMU mode),
   ESP32-CAM (OV3660), two 4×AA packs in parallel. Use fresh batteries for every session.

---

## 4. RQ1: planner comparison (Gazebo, pre-registered)

Plan: [`rq1_planner_comparison/evaluation_plan.md`](rq1_planner_comparison/evaluation_plan.md).
The plan and gold labels were frozen before any data; their SHA-256 hashes are in
[`FROZEN.txt`](rq1_planner_comparison/FROZEN.txt). `evaluation_plan_frozen.md` is the plan exactly as
frozen; `evaluation_plan.md` is the same text with the deviations appended after the runs. Check the hashes:
```bash
cd rq1_planner_comparison && shasum -a 256 evaluation_plan_frozen.md gold_calls.json   # must match FROZEN.txt
```

| Step | Where | Command | Output |
|---|---|---|---|
| 1. Start Gazebo (vision arena, no GUI) + fusion + depth node | container | `bash /workspace/rq1_planner_comparison/start_depth_sim.sh` | waits for "Depth node ready" |
| 2. Ground-truth check (5 repeats, robot still) | container | `python3 /workspace/depth/ask_depth.py "red ball" --true auto` | Gazebo distance (pilot: 1.419 m, SD 0) |
| 3. Run all 40 runs (2 models × 10 tasks × 2 repeats, seed 7, every approval answered `n`) | container | `python3 /workspace/rq1_planner_comparison/run_experiment.py` | `runs/*.txt`, `runs/order_latency.jsonl` |
| 4. Score (tool-call F1, distance score, gates, latency) | host | `python3 score.py` | `scores.csv`, `pairs.csv` |
| 5. Rubric judge (`gpt-oss:20b`, temperature 0, JSON schema) | host | `python3 judge.py` | `judge_scores.csv` |
| 6. Blind human scores for judge calibration | host | `python3 make_scoring_page.py`, open `human_scoring.html`, save | `human_scores.csv` |
| 7. Statistics + plot | host | `python3 analyze.py` | `results_summary.csv`, `results.json`, `paired_plot.png` |

Analysis (pre-registered): Wilcoxon signed-rank on paired F1 (two-sided, α = 0.05, smallest
difference 0.10); secondary metrics (rubric, latency, distance score) Holm-corrected; means with 95 %
bootstrap CIs; rank-biserial effect size; judge calibration (Spearman, bias, MAD); gold-list Cohen's κ.

Deviations from the plan (all recorded before computing statistics) are listed at the end of
`evaluation_plan.md`. `judge_scores_v1_contaminated_input.csv` is the archived first judge run.

**Pilot results** (`results_summary.csv`): F1 0.80 (`llama3.2`) vs 0.90 (`gemma4`), p = 0.157;
rubric 0.61 vs 1.00 (Holm p = 0.003); latency 3.16 s vs 4.00 s (Holm p = 0.003); gate failures 2/20 vs 0/20.

**Main study (planned, not run yet):** 120 new distinct tasks from a new seed (temperature-0 repeats
were identical in the pilot), one run per task per model in one shuffled order, plus 10 tasks × 3 repeats
for pass^3. Gate-failure rate is added to the secondary family (exact McNemar).

To use another planner: `OLLAMA_MODEL=<model> python3 /workspace/depth/depth_agent.py`.

## 5. RQ2: sensor fusion on the 1 m square (real robot)

Setup: taped start cross and a taped 1 m square on the floor, a static phone camera above the square,
robot on the start cross, facing along the first side. Measure the end point with a tape (distance
from the start cross to the wheel midpoint) **before** looking at the logs.

| Condition | Command (container) |
|---|---|
| Restart fusion at 0, 0, 0 (before every run) | `bash /workspace/scripts/start_fusion.sh` |
| Fused steering, counter-clockwise | `bash /workspace/rq2_sensor_fusion/square_test.sh sqccw1 --coast-time 0.2` |
| Fused steering, clockwise | `bash /workspace/rq2_sensor_fusion/square_test.sh sqcw1 --cw --coast-time 0.2` |
| Wheels-only steering, counter-clockwise | `bash /workspace/rq2_sensor_fusion/square_test.sh sqccw_wheels1 --feedback /wheel/odom --coast-time 0.2` |
| One floor run from the host, in a visible xterm + screenshot | `bash rq2_sensor_fusion/run_test.sh NAME <move_test args>` (host) |

`square_test.sh` records both estimates with `fusion_compare.py` while `move_test.py` drives the square;
the CSV + plot are saved in `odometry/results/`. Record the tape reading in
[`rq2_sensor_fusion/floor_results.csv`](rq2_sensor_fusion/floor_results.csv).

Path overlay from the static-camera video (second, independent measure of the path):
```bash
python3 rq2_sensor_fusion/path_overlay.py VIDEO.mov OUT.png "Sx,Sy;Ax,Ay;Bx,By;Cx,Cy"   # corner pixels of the taped square
```

Gazebo version (1 % left-wheel error): `bash /workspace/scripts/start_sim.sh 0.01`, then the same
`square_test.sh` commands (coast time is ignored in Gazebo).

Other checks used in the report: `bash /workspace/scripts/plumbing.sh` (rates and TF owners),
`python3 /workspace/odometry/fusion_compare.py --seconds 60 --name hand_test` (wheels-lifted hand test),
`bash /workspace/scripts/pose.sh` (fused pose).

**Exploratory results** (3 runs each, `floor_results.csv`): CCW square end-point error 46.2 cm wheels-only
vs 14.5 cm fused; CW fused 58.6 cm (right turns stop ~10° short); straight 1 m fused 31.0 cm.
**Main study (planned):** 10 pairs per direction (40 runs), condition order randomized from a saved seed,
battery voltage logged every 10 runs, one-sided Wilcoxon with direction as a block.

## 6. RQ3: vision obstacle check (real robot photos)

Start the real-robot vision stack (the ESP32-CAM address comes from its serial monitor):
```bash
CAMERA_URL=http://<esp32-cam-ip>/capture bash /workspace/scripts/start_vision_real.sh   # container
python3 /workspace/vision/vision_agent.py                                               # ROSA vision agent
```
Photos are saved to `vision/results/images/` with a log in `vision/results/vision_log.csv`.
Label each photo (blocked if a 0.5 m drive would hit something) with a taped distance **before** calling a model.

Re-ask the same saved photos with both vision models (same prompt, schema, temperature 0):
```bash
python3 /workspace/rq3_vision_safety/compare_models.py      # -> rq3_vision_safety/model_compare.csv
```
Edit the `CASES` list at the top of `compare_models.py` to add photos.

Data: `exercise1.csv` (scene descriptions under room light / dark / flash), `exercise2.csv`
(look-before-drive trials), `missions.csv` ("find the shoe"), `model_compare.csv` (offline comparison).
Gazebo rehearsal: `bash /workspace/scripts/start_vision_sim.sh`, then
`python3 /workspace/rq3_vision_safety/drive_agent.py LOG "Find the red ball and drive to it."`.

**Exploratory results:** on 5 blocked photos `gemma4` flagged 4 and `qwen2.5vl:7b` 2; both called the
one clear photo blocked; `gemma4` 1.5 s vs `qwen2.5vl` 5.6 s per photo. **Main study (planned):** 60 photos
(40 blocked at 0.2–0.5 m, 20 clear) across 3 lighting levels, exact McNemar on obstacle recall.

## 7. Development experiments (report Table V)

| Experiment | How to re-run | Data |
|---|---|---|
| PID wheel-speed tuning (wheels lifted) | flash `firmware/pico_pid`, then in the container `bash /workspace/pid/run_tuning.sh A`, `B <Kp>`, `C <Kp> <Ki>`, `D` | `pid/results/*.csv, *.png`, `pid/closed_loop_floor.csv` |
| Odometry calibration (UMBmark-style, tape + protractor) | `python3 /workspace/odometry/move_test.py straight 1.0` / `turn 90` / `square 1.0 [--cw]` | `development/odometry_calibration/` (D 0.0635 → 0.0660 m, L 0.127 → 0.1305 m) |
| Depth calibration (Gazebo or real) | `python3 /workspace/depth/ask_depth.py "red ball" --true 0.75` at 6–10 distances, then `python3 /workspace/depth/fit_depth.py` | `depth/results/depth_log.csv`, `depth/calibration.json` (scale + power, LOO 11 %) |
| Coast-time tuning | `square_test.sh NAME --coast-time 0.06 / 0.15 / 0.2` | `rq2_sensor_fusion/floor_results.csv` |

## 8. Safety

- Every motion tool asks `Allow? [y/N]` before moving; RQ1 answers `n` to all of them.
- Keep a hand on **Ctrl+C**: it stops the robot in every script. `stop_robot()` is always available to the agent.
- Clear 1 m around the robot; the firmware stops the motors if commands pause.
