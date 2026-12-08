#!/bin/bash
# Build the room's Gaussian splat from iPhone videos, then compress it for the web.
# Runs on the host computer (macOS with Apple silicon was used), not in Docker.
#
#   bash core/scene/build_splat.sh WORKDIR VIDEO1.MOV [VIDEO2.MOV ...]
#
# Steps (each is skipped if its output already exists, so a failed run can be resumed):
#   1. frames   ffmpeg: 6 fps, HDR (HLG) -> SDR tone-mapped, 1440 px tall
#   2. select   keep the sharpest frame of every 3 (Laplacian variance)
#   3. poses    COLMAP 4: SIFT (4096 per image), pair list (neighbors in each video +
#               loop closures), brute-force CPU matching, global mapper, undistortion.
#               (exhaustive_matcher crashed in COLMAP's faiss index on this Mac, so the
#               pairs are listed by make_pairs.py and matched by brute force.)
#   4. train    Brush (Metal/WebGPU): 30k steps -> splat.ply (a snapshot every 5k steps)
#   5. align    align_splat.py: floor -> y = 0, up = +y, written to scene_calibration.json
#               (the splat file is not changed; the web app applies the transform)
#   6. lod      Spark build-lod --quality --rad-chunked: a streamed level-of-detail tree,
#               copied to web/public/scene/
#
# Tools: ffmpeg, colmap (brew install colmap), brush-cli (cargo build --release -p brush-cli
# in the brush repo), build-lod (cargo build --release in spark/rust/build-lod).
# Set BRUSH and BUILD_LOD to their paths if they are not on your PATH.
set -euo pipefail
WORK=$(mkdir -p "$1" && cd "$1" && pwd); shift
HERE=$(cd "$(dirname "$0")" && pwd)
WEB_SCENE="$HERE/../../web/public/scene"
BRUSH=${BRUSH:-brush-cli}
BUILD_LOD=${BUILD_LOD:-build-lod}
STEPS=${BRUSH_STEPS:-30000}
cd "$WORK"

if [ ! -d raw_frames ]; then
  mkdir -p raw_frames
  for v in "$@"; do
    name=$(basename "${v%.*}")
    ffmpeg -v error -i "$v" -vf "fps=6,zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p,scale=-2:1440" \
      -q:v 2 "raw_frames/${name}_%04d.jpg"
  done
fi

[ -d images ] || python3 "$HERE/select_frames.py" raw_frames images 3

if [ ! -d dataset/sparse/0 ]; then
  if [ ! -f database.db ]; then
    colmap feature_extractor --database_path database.db --image_path images \
      --ImageReader.single_camera 1 --ImageReader.camera_model OPENCV \
      --FeatureExtraction.use_gpu 0 --SiftExtraction.max_num_features 4096
  fi
  python3 "$HERE/make_pairs.py" images pairs.txt
  colmap matches_importer --database_path database.db --match_list_path pairs.txt \
    --match_type pairs --FeatureMatching.use_gpu 0 --SiftMatching.cpu_brute_force_matcher 1
  rm -rf sparse_raw && mkdir -p sparse_raw
  colmap global_mapper --database_path database.db --image_path images --output_path sparse_raw
  colmap model_analyzer --path sparse_raw/0
  rm -rf dataset
  colmap image_undistorter --image_path images --input_path sparse_raw/0 --output_path dataset \
    --output_type COLMAP
  mkdir -p dataset/sparse/0 && mv dataset/sparse/*.bin dataset/sparse/0/
  rm -rf dataset/stereo dataset/run-colmap-*.sh
fi

if [ ! -f splat.ply ]; then
  "$BRUSH" dataset --total-train-iters "$STEPS" --eval-split-every 30 --eval-every 5000 \
    --export-every 5000 --export-path "$WORK/splat_exports" --export-name "room_{iter}.ply"
  cp "$(ls -t splat_exports/*.ply | head -1)" splat.ply
fi

python3 "$HERE/align_splat.py" dataset/sparse/0 "$HERE/scene_calibration.json" "$HERE/previews/sparse_preview.png"

rm -rf lod && mkdir -p lod && cp splat.ply lod/room.ply
"$BUILD_LOD" lod/room.ply --quality --rad-chunked
mkdir -p "$WEB_SCENE/room" && rm -f "$WEB_SCENE"/room/room-lod*
cp lod/room-lod.rad lod/room-lod-*.radc "$WEB_SCENE/room/"
python3 - "$HERE/scene_calibration.json" "$WEB_SCENE/scene_calibration.json" <<'PY'
import json, sys
scene = json.load(open(sys.argv[1]))
scene["splat_url"] = "/scene/room/room-lod.rad"
scene.pop("splat_note", None)
for path in sys.argv[1:]:
    json.dump(scene, open(path, "w"), indent=2)
PY
du -sh "$WEB_SCENE/room"
echo "Done. Rebuild the web app (cd web && npm run build), then calibrate the scene in the browser."
