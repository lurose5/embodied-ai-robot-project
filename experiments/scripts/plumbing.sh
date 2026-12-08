#!/bin/bash
# Step 9.1 plumbing checks, printed in one terminal for the screenshot.
source /opt/ros/humble/setup.bash
echo '$ ros2 topic hz /wheel/odom'; timeout 6 ros2 topic hz /wheel/odom 2>&1 | grep -m2 "average rate" | tail -1
echo '$ ros2 topic hz /odometry/filtered'; timeout 6 ros2 topic hz /odometry/filtered 2>&1 | grep -m2 "average rate" | tail -1
echo '$ ros2 run tf2_ros tf2_echo odom base_link'; timeout 4 ros2 run tf2_ros tf2_echo odom base_link 2>&1 | grep -v Invalid | head -6
echo "\$ ros2 topic info /tf -v | awk '/Subscription count/{s=1} !s && /Node name:/'"
ros2 topic info /tf -v | awk '/Subscription count/{s=1} !s && /Node name:/'
echo; echo '(wheel_odometry is NOT a /tf publisher: ekf_filter_node owns odom -> base_link)'
