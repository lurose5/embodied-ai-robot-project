#!/bin/bash
# Print the fused pose (/odometry/filtered) as x, y, heading in degrees.
source /opt/ros/humble/setup.bash
timeout 5 ros2 topic echo --once ${1:-/odometry/filtered} --field pose.pose | python3 -c "
import sys, math, yaml
p = yaml.safe_load(sys.stdin.read().split('---')[0]); q = p['orientation']
print(f\"x = {p['position']['x']:.3f} m, y = {p['position']['y']:.3f} m, heading = {math.degrees(2*math.atan2(q['z'], q['w'])):.1f} deg\")"
