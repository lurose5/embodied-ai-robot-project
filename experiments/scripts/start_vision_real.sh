#!/bin/bash
# Real robot: (re)start fusion with the calibrated values, and the vision launch if it is not running.
source /opt/ros/humble/setup.bash
bash /workspace/scripts/start_fusion.sh >/dev/null 2>&1
if ! pgrep -f "vision.launch.py" >/dev/null; then
  nohup ros2 launch /workspace/launch/vision.launch.py camera_url:=${CAMERA_URL:?set CAMERA_URL=http://<esp32-cam-ip>/capture} > /tmp/vision.log 2>&1 &
  for i in $(seq 1 20); do grep -q "First photo published" /tmp/vision.log && break; sleep 1; done
fi
grep -E "Vision node ready|First photo|No photo|rror" /tmp/vision.log | tail -3
echo "fusion restarted at 0,0,0"
