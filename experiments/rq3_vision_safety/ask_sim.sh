#!/bin/bash
source /opt/ros/humble/setup.bash; cd /workspace/vision
for t in "" "red ball" "brown box"; do echo "\$ python3 ask_camera.py $t"; python3 ask_camera.py $t; echo; done 2>&1 | tee /tmp/ask_sim.log
