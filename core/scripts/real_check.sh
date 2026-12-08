#!/bin/bash
source /opt/ros/humble/setup.bash
echo '$ ros2 topic hz /odometry/filtered'; timeout 6 ros2 topic hz /odometry/filtered 2>&1 | grep -m2 "average rate" | tail -1
echo "\$ ros2 topic info /tf -v | awk '/Subscription count/{s=1} !s && /Node name:/'"
ros2 topic info /tf -v | awk '/Subscription count/{s=1} !s && /Node name:/'
echo '$ ros2 topic info /pico/imu/data -v | grep "Node name"'; ros2 topic info /pico/imu/data -v | awk "/Node name:/ && !n {print; n=1}"
echo; echo "Waiting for the hand test (python3 fusion_compare.py --seconds 60 --name hand_test) ..."
while [ ! -f /tmp/go_hand ]; do sleep 0.3; done
cd /workspace/odometry; echo '$ python3 /workspace/odometry/fusion_compare.py --seconds 60 --name hand_test'
python3 fusion_compare.py --seconds 60 --name hand_test 2>&1 | tee /tmp/hand.log
