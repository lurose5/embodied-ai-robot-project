#!/bin/bash
# Real robot: (re)start the fusion launch with the calibrated values. Extra args are appended.
source /opt/ros/humble/setup.bash
pkill -INT -f "sensor_fusion.launch" ; sleep 3; pkill -9 -f "ekf_node|odometry_node.py|static_transform_publisher" 2>/dev/null; sleep 1
nohup ros2 launch /workspace/launch/sensor_fusion.launch.py wheel_diameter:=0.06597 wheel_separation:=0.1305 imu_x:=0.0 imu_y:=-0.019 imu_z:=0.025 "$@" > /tmp/fusion.log 2>&1 &
sleep 6; grep -E "ready|translation|Translation|rror" /tmp/fusion.log | head -6
