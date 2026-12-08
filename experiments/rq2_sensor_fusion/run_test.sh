#!/bin/bash
# One floor run: restart fusion at 0,0,0, then run move_test in a visible xterm.
# Usage (host): bash run_test.sh NAME move_test-args...
NAME=$1; shift
docker exec m8-gazebo bash /workspace/scripts/start_fusion.sh >/dev/null 2>&1
docker exec m8-gazebo bash -c "pkill xterm; rm -f /tmp/run_$NAME.log"
docker exec -d m8-gazebo bash -c "xterm -geometry 105x30+0+0 -fa Monospace -fs 11 -bg black -fg white -hold -e bash -c 'source /opt/ros/humble/setup.bash; cd /workspace/odometry; echo \"\\\$ python3 move_test.py $*\"; python3 move_test.py $* 2>&1 | tee /tmp/run_$NAME.log'"
for i in $(seq 1 90); do sleep 2; docker exec m8-gazebo grep -q "Robot stopped" /tmp/run_$NAME.log 2>/dev/null && break; done
sleep 1; docker exec m8-gazebo cat /tmp/run_$NAME.log
docker exec m8-gazebo python3 /workspace/scripts/grab.py /workspace/rq2_sensor_fusion/captures/floor_$NAME.png >/dev/null
