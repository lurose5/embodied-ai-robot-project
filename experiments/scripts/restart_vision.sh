#!/bin/bash
# Restart only the camera/vision launch. Usage: bash restart_vision.sh URL
source /opt/ros/humble/setup.bash
for p in $(pgrep -f "vision.launch.py|camera_node.py|vision_node.py"); do kill -9 $p 2>/dev/null; done
sleep 1
nohup ros2 launch /workspace/launch/vision.launch.py "camera_url:=$1" > /tmp/vision.log 2>&1 &
for i in $(seq 1 20); do grep -q "First photo published" /tmp/vision.log && break; sleep 1; done
grep -E "First photo|No photo" /tmp/vision.log | tail -1
