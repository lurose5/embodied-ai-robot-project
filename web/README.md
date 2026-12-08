# Web app: live room, robot, camera, inventory, alerts, ROSA chat

A single page that shows:

- **Live 3D room**: a Gaussian splat of the real room, drawn by [Spark](https://sparkjs.dev)
  on three.js, streamed as a level-of-detail (LoD) tree so it loads in seconds and keeps a
  steady frame rate (Spark picks about 2.5 M splats on desktop and 1 to 1.5 M on phones).
- **Robot**: its live pose from `/odometry/filtered` (10 Hz), its trail and its camera's
  field of view. In Gazebo, a faint second robot shows the true pose.
- **Robot camera**: MJPEG stream of `/camera/image/compressed`.
- **Inventory**: the baseline items with their reference pictures and positions, plus
  search by meaning (EmbeddingGemma 2 text-to-picture).
- **Alerts**: new and moved items, each with its picture (and the baseline picture for a
  moved item); approve to add to / update the baseline, or dismiss.
- **Chat with ROSA**: the robot's agent, with every tool call shown and Allow / Deny
  buttons for every move or scan.

## Run

```bash
npm install
npm run build      # the bridge (core/misplaced/server.py) serves dist/ on http://localhost:8765
npm run dev        # or: live-reload dev server on http://localhost:5173 (proxies to the bridge)
```

Without the bridge the page still shows the room (from `public/scene/`), marked offline.

## The room (Gaussian splat)

Made from two iPhone videos of the room and real lengths measured with the iPhone
Measure app. `core/scene/build_splat.sh` does it all:

1. ffmpeg: frames at 6 fps, HDR tone-mapped to SDR; keep the sharpest of every 3 frames.
2. COLMAP 4: camera poses (all 263 frames, 52 k points, 0.64 px reprojection error).
3. Brush: 30 k training steps on the Mac's GPU.
4. `align_splat.py`: finds the floor (RANSAC) so the room stands upright, floor at 0.
5. Spark `build-lod --quality --rad-chunked`: a `.rad` header plus about 3 MB `.radc`
   chunks, fetched coarse-to-fine as the camera needs them (any static server works;
   no HTTP Range requests needed). The 30 k-step splat (313 MB `.ply`) became 28
   chunks, 85 MB in all, in 29 s; they go to `public/scene/room/` (git-ignored, rebuilt
   by the script).

**Hide ceiling** (on by default) hides every splat above 1.3 m: the ceiling and the
floaters near it would otherwise block the view from above.

**Calibrate scene** (button in the 3D view) puts the splat in meters around the robot's
start point: click the start end of the white paper, a point straight ahead, the left
wall corner and the stair corner. The scale is the least-squares fit to the Measure
lengths (5' 8", 11' 5", 9' 5"), and the table shows each length's error; the sofa
(7' 7") is an optional independent check. The result is saved to
`core/scene/scene_calibration.json`.

## Frames

`odom` (robot): x forward of the start point, y to its left, z up, meters.
three.js world = (x, z, -y) of odom, so poses and items need no conversion beyond that.
