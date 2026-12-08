#!/bin/bash
source /opt/ros/humble/setup.bash; cd /workspace/odometry
echo '$ python3 move_test.py square 1.0 --feedback /wheel/odom'
python3 move_test.py square 1.0 --feedback /wheel/odom 2>&1 | tee /tmp/wheels_square.log
