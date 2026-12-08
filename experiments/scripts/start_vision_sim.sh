#!/bin/bash
# Gazebo vision rehearsal: simulation (vision arena) + fusion + camera/vision nodes, all in the background.
source /opt/ros/humble/setup.bash
pkill xterm; pkill -INT -f "ros2 launch"; pkill -f vision_agent; sleep 5
pkill -9 -f "ign gazebo|ruby|gz_ros2|sim_pico_bridge|robot_state_publisher|parameter_bridge|spawner|ekf_node|odometry_node|static_transform|camera_node|vision_node" 2>/dev/null; sleep 2
nohup ros2 launch /workspace/sim/launch/sim_vision.launch.py > /tmp/sim.log 2>&1 &
for i in $(seq 1 60); do grep -q "Simulated Pico ready" /tmp/sim.log && break; sleep 2; done
grep -q "Simulated Pico ready" /tmp/sim.log || { echo "SIM FAILED"; tail -20 /tmp/sim.log; exit 1; }
sleep 3
nohup ros2 launch /workspace/launch/sensor_fusion.launch.py sim:=true > /tmp/fusion.log 2>&1 &
nohup ros2 launch /workspace/launch/vision.launch.py sim:=true > /tmp/vision.log 2>&1 &
for i in $(seq 1 30); do grep -q "First photo published" /tmp/vision.log && break; sleep 2; done
grep -E "Vision node ready|First photo|rror" /tmp/vision.log | head -5
