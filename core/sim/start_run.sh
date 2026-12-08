#!/bin/bash
# Simulator stand-in for "put the robot on the start end of the white paper": the robot
# goes back to the arena origin facing +x, and the wheel odometry and the EKF restart
# from (0, 0, 0), so the odometry frame is the world frame again. Turning in place
# drifts the fused heading several degrees per full turn, and every scan is a full turn,
# so the real robot also starts each run (baseline or check) from the paper.
# Run inside the container while the vision arena simulation is running:
#   bash /workspace/sim/start_run.sh
source /opt/ros/humble/setup.bash
ign service -s /world/vision_arena/set_pose --reqtype ignition.msgs.Pose \
  --reptype ignition.msgs.Boolean --timeout 3000 \
  --req 'name: "course_robot", position: {x: 0, y: 0, z: 0.04}, orientation: {w: 1}'
sleep 1
ros2 topic pub --once -w 1 /odom_reset std_msgs/msg/Empty '{}' > /dev/null
ros2 topic pub --once -w 1 /set_pose geometry_msgs/msg/PoseWithCovarianceStamped \
  '{header: {frame_id: odom}, pose: {pose: {orientation: {w: 1.0}}}}' > /dev/null
echo "Robot at the start: (0, 0), facing +x; odometry and EKF reset"
