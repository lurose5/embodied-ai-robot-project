#!/bin/bash
# Restart simulation + fusion. Usage (in container): bash /workspace/scripts/start_sim.sh [left_wheel_error]
source /opt/ros/humble/setup.bash
pkill -f xterm; pkill -INT -f "ros2 launch"; sleep 5
pkill -9 -f "ign gazebo|ruby|gz_ros2|sim_pico_bridge|robot_state_publisher|parameter_bridge|spawner|ekf_node|odometry_node|static_transform" 2>/dev/null; sleep 2
nohup ros2 launch /workspace/sim/launch/sim_odometry.launch.py left_wheel_error:=${1:-0.0} > /tmp/sim.log 2>&1 &
for i in $(seq 1 60); do grep -q "Simulated Pico ready" /tmp/sim.log && break; sleep 2; done
grep -q "Simulated Pico ready" /tmp/sim.log || { echo "SIM FAILED"; tail -20 /tmp/sim.log; exit 1; }
sleep 3
nohup ros2 launch /workspace/launch/sensor_fusion.launch.py sim:=true > /tmp/fusion.log 2>&1 &
sleep 8; grep -i "ready\|error" /tmp/fusion.log | head
