#!/bin/bash
# Gazebo (vision arena, no GUI) + sensor fusion + camera/depth nodes, all in the background.
source /opt/ros/humble/setup.bash
pkill -INT -f "ros2 launch"; pkill -f depth_agent; sleep 5
pkill -9 -f "ign gazebo|ruby|gz_ros2|sim_pico_bridge|robot_state_publisher|parameter_bridge|spawner|ekf_node|odometry_node|static_transform|camera_node|vision_node|depth_node" 2>/dev/null; sleep 2
nohup ros2 launch /workspace/sim/launch/sim_vision.launch.py gui:=false > /tmp/sim.log 2>&1 &
for i in $(seq 1 60); do grep -q "Simulated Pico ready" /tmp/sim.log && break; sleep 2; done
grep -q "Simulated Pico ready" /tmp/sim.log || { echo "SIM FAILED"; tail -20 /tmp/sim.log; exit 1; }
sleep 3
nohup ros2 launch /workspace/launch/sensor_fusion.launch.py sim:=true > /tmp/fusion.log 2>&1 &
nohup ros2 launch /workspace/launch/depth.launch.py sim:=true object_diameter_m:=0.14 > /tmp/depth.log 2>&1 &
for i in $(seq 1 40); do grep -q "Depth node ready" /tmp/depth.log && break; sleep 2; done
grep -E "Depth node ready|rror" /tmp/depth.log | head -3
