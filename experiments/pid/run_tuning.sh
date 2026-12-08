#!/bin/bash
# Wheels-lifted step tests for the PID guide (Steps 5-7), run in phases.
# Usage (inside the container): bash /workspace/pid/run_tuning.sh A|B|C [args]
source /opt/ros/humble/setup.bash
cd /workspace/pid
run() { echo; echo "================ $* ================"; python3 step_test.py "$@" 2>&1 | grep -v "^Saved"; }
S="--speeds 0.10 --hold 3 --no-ramp"
case "$1" in
  A)  # Step 5 first test, Step 6 feed-forward + dead zone, Step 7 P only and the oscillation limit
    run --kp 1 --ki 5 --kd 0 --no-ramp --speeds 0.08 0.12 --name first_test
    run --kp 0 --ki 0 --kd 0 --no-ramp --speeds 0.08 0.12 --hold 3 --name ff_only
    run --kp 1 --ki 5 --speeds 0.03 --hold 3 --name slow
    for kp in 1 3 6 12 24; do run --kp $kp --ki 0 --kd 0 --no-ff $S --name kp${kp}_p_only; done
    ;;
  B)  # Step 7: add I at the chosen Kp ($2), then feed-forward
    for ki in 5 10 20; do run --kp $2 --ki $ki --kd 0 --no-ff $S --name kp$2_ki${ki}_pi; done
    for ki in 5 10 20; do run --kp $2 --ki $ki --kd 0 $S --name kp$2_ki${ki}_ff; done
    ;;
  C)  # Step 7: final gains with the ramp on ($2 = Kp, $3 = Ki, $4 = Kd)
    run --kp $2 --ki $3 --kd ${4:-0} --no-ramp --speeds 0.08 0.12 --hold 3 --name final_no_ramp
    run --kp $2 --ki $3 --kd ${4:-0} --speeds 0.08 0.12 --hold 3 --name final_ramp
    ;;
  D)  # After the duty cap (MAX_DUTY 0.75, FF 0.12 m/s): feed-forward check, then FF + PI
    run --kp 0 --ki 0 --kd 0 --no-ramp --speeds 0.06 0.10 --hold 3 --name ff_only_capped
    for g in "1 5" "2 10" "3 15" "3 30"; do set -- $g; run --kp $1 --ki $2 --kd 0 $S --name kp$1_ki$2_ff_capped; done
    ;;
esac
echo; echo "Phase $1 done."
