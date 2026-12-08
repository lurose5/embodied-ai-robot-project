#!/bin/bash
# Start the misplaced-item detector inside the container:
#   robot (Gazebo or real) + sensor fusion + camera + the web bridge with the ROSA chat.
#
#   bash /workspace/scripts/start_misplaced.sh sim                    # Gazebo rehearsal
#   CAMERA_URL=http://<esp32-cam-ip>/capture \
#     bash /workspace/scripts/start_misplaced.sh real                 # the real robot
#
# Before a real run, put the robot on the start end of the white paper, facing along it:
# this script restarts fusion there, so that spot is (0, 0, 0) in the room.
# Then open http://localhost:8765 on the host computer.
MODE=${1:-sim}
source /opt/ros/humble/setup.bash
pkill -f "[m]isplaced/server.py" 2>/dev/null; sleep 1

if [ "$MODE" = "sim" ]; then
  bash /workspace/scripts/start_vision_sim.sh
  # Gazebo's camera is not the ESP32-CAM: do not apply the ESP32-CAM depth correction
  export USE_DEPTH_CALIBRATION=0
  # Camera mount of the Gazebo model (sim/urdf/course_robot.urdf.xacro)
  export CAMERA_PITCH_DEG=11.5 CAMERA_FORWARD_M=0.06 CAMERA_HEIGHT_M=0.10
else
  bash /workspace/scripts/start_vision_real.sh
fi

cd /workspace/misplaced   # data/ and the Chroma database live here
nohup python3 /workspace/misplaced/server.py > /tmp/misplaced.log 2>&1 &
for i in $(seq 1 30); do grep -q "Misplaced-item bridge on" /tmp/misplaced.log && break; sleep 1; done
grep -E "bridge on|rror" /tmp/misplaced.log | head -5
echo "Web app: http://localhost:8765   (log: /tmp/misplaced.log)"
