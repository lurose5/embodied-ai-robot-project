#!/bin/bash
# Gazebo rehearsal of a misplaced item: after the baseline scan, move the red ball to the
# other side of the arena and put a new object (a yellow cup) on the floor.
# Run inside the container while the vision arena simulation is running:
#   bash /workspace/sim/misplace_items.sh          # misplace
#   bash /workspace/sim/misplace_items.sh reset    # put everything back
# A check scan should then raise a "moved" alert for the ball and a "new" alert for the cup.
source /opt/ros/humble/setup.bash
W=/world/vision_arena
call() { ign service -s "$W/$1" --reqtype "$2" --reptype ignition.msgs.Boolean --timeout 3000 --req "$3"; }

if [ "${1:-}" = "reset" ]; then
  call set_pose ignition.msgs.Pose 'name: "red_ball", position: {x: 1.4, y: 1.1, z: 0.07}'
  call remove ignition.msgs.Entity 'name: "yellow_cup", type: MODEL'
  exit 0
fi

# Red ball: from (1.4, 1.1) to (-0.6, 1.3), about 2 m away
call set_pose ignition.msgs.Pose 'name: "red_ball", position: {x: -0.6, y: 1.3, z: 0.07}'

# New item: a yellow cup at (1.0, -1.3)
SDF='<?xml version=\"1.0\"?><sdf version=\"1.8\"><model name=\"yellow_cup\"><static>true</static><pose>1.0 -1.3 0.06 0 0 0</pose><link name=\"link\"><visual name=\"visual\"><geometry><cylinder><radius>0.05</radius><length>0.12</length></cylinder></geometry><material><ambient>0.95 0.8 0.1 1</ambient><diffuse>0.95 0.8 0.1 1</diffuse></material></visual><collision name=\"collision\"><geometry><cylinder><radius>0.05</radius><length>0.12</length></cylinder></geometry></collision></link></model></sdf>'
call create ignition.msgs.EntityFactory "sdf: \"$SDF\""
echo "Moved red_ball to (-0.6, 1.3); added yellow_cup at (1.0, -1.3)"
