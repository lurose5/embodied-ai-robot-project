#!/bin/bash
# Record paths with fusion_compare.py while move_test.py drives a 1 m square.
# Usage: bash square_test.sh NAME [extra move_test args]
source /opt/ros/humble/setup.bash
cd /workspace/odometry
set -m   # job control: the background recorder keeps SIGINT (Ctrl+C) enabled
NAME=$1; shift
python3 fusion_compare.py --name $NAME > /tmp/compare_$NAME.log 2>&1 &
CP=$!; sleep 2
echo "\$ python3 move_test.py square 1.0 $*"
python3 move_test.py square 1.0 "$@"
sleep 1; kill -INT $CP; wait $CP
echo; echo "\$ python3 fusion_compare.py --name $NAME   (Ctrl+C after the square)"; cat /tmp/compare_$NAME.log
