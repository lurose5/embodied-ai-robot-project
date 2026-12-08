// The live 3D room: the Gaussian splat (Spark, streamed LoD), the robot, its trail,
// and the inventory items.
//
// Frames
//   odom  : the robot's frame, meters. x forward of the start point (the start end of the
//           white paper), y to the robot's LEFT, z up. Pose, items and alerts use it.
//   world : three.js, +Y up. world = (x, z, -y) of odom, so the two match exactly.
//   splat : the file's own coordinates (COLMAP/Brush). scene.align stands it upright with
//           the floor at y = 0; scene.calibration (scale, heading, start point) then puts
//           it in meters around the robot's start point.

import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { CSS2DObject, CSS2DRenderer } from "three/examples/jsm/renderers/CSS2DRenderer.js";
import { SparkRenderer, SplatEdit, SplatEditRgbaBlendMode, SplatEditSdf, SplatEditSdfType, SplatMesh } from "@sparkjsdev/spark";

export const odomToWorld = (x, y, z = 0) => new THREE.Vector3(x, z, -y);
export const worldToOdom = (v) => ({ x: v.x, y: -v.z, z: v.y });

const COLORS = { robot: 0xf2c14e, item: 0x4cc2b5, new: 0xef5b5b, moved: 0xf2994a };

export function alignMatrix(scene) {
  const m = new THREE.Matrix4();
  const a = scene?.align?.matrix;
  if (a) m.set(...a.flat());
  return m;
}

// Upright splat (floor frame, splat units) -> odom-in-world (meters)
export function calibrationMatrix(cal) {
  const m = new THREE.Matrix4();
  if (!cal || !cal.scale) return m;
  const o = cal.origin;                    // start point, floor frame
  const rot = new THREE.Matrix4().makeRotationY(cal.rotation_y);
  const scale = new THREE.Matrix4().makeScale(cal.scale, cal.scale, cal.scale);
  const move = new THREE.Matrix4().makeTranslation(-o[0], 0, -o[2]);
  return m.multiply(rot).multiply(scale).multiply(move);
}

export class RoomView {
  constructor(canvas, labelLayer) {
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: false });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x0a0c0f);
    this.camera = new THREE.PerspectiveCamera(60, 1, 0.02, 300);
    this.camera.position.set(-2.5, 3.0, 2.5);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.target.set(1, 0, 0);
    this.controls.enableDamping = true;
    // Mouse: left = rotate, right (or Shift/Ctrl + left) = pan, wheel = zoom toward the
    // cursor. Panning slides along the floor, like a map, instead of the screen plane.
    this.controls.screenSpacePanning = false;
    this.controls.zoomToCursor = true;
    this.controls.minDistance = 0.15;
    this.controls.maxDistance = 40;
    this.controls.maxPolarAngle = Math.PI * 0.495;     // stay above the floor
    this.restoreView();

    // Spark draws every SplatMesh in the scene; the LoD budget keeps the frame rate steady
    // (about 2.5M splats on desktop, 1-1.5M on phones, chosen by Spark per platform)
    this.spark = new SparkRenderer({ renderer: this.renderer });
    this.scene.add(this.spark);

    this.labels = new CSS2DRenderer({ element: labelLayer });

    // room = calibration x align; the splat sits inside it in its own coordinates
    this.room = new THREE.Group();
    this.room.matrixAutoUpdate = false;
    this.scene.add(this.room);
    this.splat = null;
    this.sceneInfo = {};

    this.grid = new THREE.GridHelper(12, 24, 0x2a313b, 0x1a1f26);
    this.grid.position.y = 0.001;
    this.scene.add(this.grid);
    this.scene.add(this.makeStartMarker());

    this.robot = this.makeRobot(COLORS.robot, 1);
    this.ghost = this.makeRobot(0xffffff, 0.25);   // Gazebo's true pose, when simulating
    this.ghost.visible = false;
    this.scene.add(this.robot, this.ghost);

    this.trailPoints = [];
    this.trail = new THREE.Line(new THREE.BufferGeometry(),
      new THREE.LineBasicMaterial({ color: COLORS.robot, transparent: true, opacity: 0.6 }));
    this.scene.add(this.trail);

    this.itemGroup = new THREE.Group();
    this.scene.add(this.itemGroup);
    this.onItemClick = () => {};
    this.follow = false;
    this.pose = null;
    this.clickHandler = null;
    // Dollhouse view: hide the ceiling and the floaters near it so the floor shows from above
    this.hideCeiling = true;
    this.ceilingCutM = 1.3;

    this.raycaster = new THREE.Raycaster();
    canvas.addEventListener("pointerdown", (e) => (this.down = [e.clientX, e.clientY]));
    canvas.addEventListener("pointerup", (e) => this.onPointerUp(e));
    // Render on demand: an idle dashboard drawing 2.5 M splats every frame kept the GPU
    // at 99%. Full rate while something changes (and a short tail, so Spark can finish
    // sorting and paging in detail), otherwise 2 frames a second as a safety net.
    this.dirtyUntil = 0;
    this.lastFrame = 0;
    this.controls.addEventListener("change", () => { this.invalidate(); this.saveViewSoon(); });
    // Double-click a spot on the floor: orbit around it from now on
    canvas.addEventListener("dblclick", (e) => {
      if (!this.clickHandler) this.centerAt(this.floorPointAt(e.clientX, e.clientY));
    });
    for (const type of ["pointerdown", "pointermove", "wheel"]) {
      canvas.addEventListener(type, () => this.invalidate(), { passive: true });
    }
    new ResizeObserver(() => this.resize()).observe(canvas.parentElement);
    this.resize();
    this.renderer.setAnimationLoop((t) => this.frame(t));
  }

  // Something in the view changed: draw at full rate for the next ms milliseconds
  invalidate(ms = 1500) {
    this.dirtyUntil = Math.max(this.dirtyUntil, performance.now() + ms);
  }

  resize() {
    const el = this.canvas.parentElement;
    const w = el.clientWidth, h = el.clientHeight;
    this.renderer.setSize(w, h, false);
    this.labels.setSize(w, h);
    this.camera.aspect = w / Math.max(h, 1);
    this.camera.updateProjectionMatrix();
    this.invalidate();
  }

  frame(t = performance.now()) {
    if (this.follow && this.pose) {
      const p = odomToWorld(this.pose[0], this.pose[1], 0);
      const delta = p.clone().sub(this.controls.target);
      if (delta.lengthSq() > 1e-8) {
        this.controls.target.add(delta);
        this.camera.position.add(delta);
        this.invalidate();
      }
    }
    if (this.controls.update()) this.invalidate();     // damping still moving the camera
    if (t > this.dirtyUntil && t - this.lastFrame < 500) return;
    this.lastFrame = t;
    this.renderer.render(this.scene, this.camera);
    this.labels.render(this.scene, this.camera);
  }

  // ----- the splat -----
  loadSplat(url, onStatus) {
    this.invalidate(5000);              // first chunks stream in
    if (this.splat) {
      this.room.remove(this.splat);
      this.splat.dispose?.();
    }
    const paged = url.endsWith(".rad");
    onStatus(`loading ${url}${paged ? " (streamed LoD)" : ""}…`);
    this.splat = new SplatMesh({
      url,
      paged,
      lod: paged ? undefined : true,       // .ply previews: Spark builds the LoD tree itself
      onLoad: () => { onStatus(`room: ${url.split("/").pop()}`); this.invalidate(5000); },
    });
    this.room.add(this.splat);
  }

  setScene(info) {
    this.invalidate();
    this.sceneInfo = info || {};
    const m = calibrationMatrix(this.sceneInfo.calibration).multiply(alignMatrix(this.sceneInfo));
    this.room.matrix.copy(m);
    this.room.matrixWorldNeedsUpdate = true;
  }

  // Splat-floor coordinates (upright, splat units) of a world point
  worldToFloor(v) {
    const inv = calibrationMatrix(this.sceneInfo.calibration).invert();
    return v.clone().applyMatrix4(inv);
  }

  floorToWorld(v) {
    return v.clone().applyMatrix4(calibrationMatrix(this.sceneInfo.calibration));
  }

  // Hide every splat above a height (world units), e.g. the ceiling, to see the floor
  // from above. null shows everything again.
  setCut(height) {
    this.invalidate();
    if (!this.cut) {
      this.cutPlane = new SplatEditSdf({ type: SplatEditSdfType.PLANE, opacity: 0 });
      this.cut = new SplatEdit({ rgbaBlendMode: SplatEditRgbaBlendMode.MULTIPLY, sdfs: [this.cutPlane] });
      this.cutPlane.rotation.x = Math.PI / 2;     // plane normal pointing down: inside = above
    }
    if (height == null) {
      this.scene.remove(this.cut);
      return;
    }
    this.cutPlane.position.set(0, height, 0);
    this.cutPlane.updateMatrixWorld();
    if (!this.cut.parent) this.scene.add(this.cut);
  }

  // The normal view's cut (world meters), after calibration is done with its own
  restoreCut() {
    this.setCut(this.hideCeiling ? this.ceilingCutM : null);
  }

  // ----- robot -----
  makeRobot(color, opacity) {
    const g = new THREE.Group();
    const mat = new THREE.MeshBasicMaterial({ color, transparent: opacity < 1, opacity });
    const body = new THREE.Mesh(new THREE.BoxGeometry(0.2, 0.07, 0.15), mat);
    body.position.y = 0.06;
    const nose = new THREE.Mesh(new THREE.ConeGeometry(0.035, 0.09, 12), mat);
    nose.rotation.z = -Math.PI / 2;
    nose.position.set(0.15, 0.06, 0);
    const wheelMat = new THREE.MeshBasicMaterial({ color: 0x222222, transparent: opacity < 1, opacity });
    for (const side of [-1, 1]) {
      const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.033, 0.033, 0.02, 16), wheelMat);
      wheel.rotation.x = Math.PI / 2;
      wheel.position.set(0, 0.033, side * 0.085);
      g.add(wheel);
    }
    // A cone on the floor showing the camera's field of view (66 deg)
    const fov = new THREE.Mesh(new THREE.CircleGeometry(0.6, 24, -0.576, 1.152),
      new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.12 * opacity * 2, side: THREE.DoubleSide }));
    fov.rotation.x = -Math.PI / 2;
    fov.position.set(0.07, 0.005, 0);
    g.add(body, nose, fov);
    return g;
  }

  setPose(pose, truth) {
    if (!pose) return;
    const old = this.pose;
    if (!old || Math.hypot(pose[0] - old[0], pose[1] - old[1]) > 0.001 || Math.abs(pose[2] - old[2]) > 0.002
        || !!truth !== this.ghost.visible) this.invalidate();
    this.pose = pose;
    const [x, y, yaw] = pose;
    this.robot.position.copy(odomToWorld(x, y, 0));
    this.robot.rotation.y = yaw;
    const last = this.trailPoints[this.trailPoints.length - 1];
    const here = this.robot.position.clone().setY(0.01);
    if (!last || last.distanceTo(here) > 0.02) {
      this.trailPoints.push(here);
      if (this.trailPoints.length > 5000) this.trailPoints.shift();
      this.trail.geometry.dispose();
      this.trail.geometry = new THREE.BufferGeometry().setFromPoints(this.trailPoints);
    }
    this.ghost.visible = !!truth;
    if (truth) {
      this.ghost.position.copy(odomToWorld(truth[0], truth[1], 0));
      this.ghost.rotation.y = truth[2];
    }
  }

  clearTrail() {
    this.invalidate();
    this.trailPoints = [];
    this.trail.geometry.dispose();
    this.trail.geometry = new THREE.BufferGeometry();
  }

  makeStartMarker() {
    // The white paper: the robot starts here, facing +x
    const g = new THREE.Group();
    const paper = new THREE.Mesh(new THREE.PlaneGeometry(0.28, 0.22),
      new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.35 }));
    paper.rotation.x = -Math.PI / 2;
    paper.position.set(0.1, 0.003, 0);
    const axes = new THREE.AxesHelper(0.4);
    axes.position.y = 0.004;
    g.add(paper, axes);
    return g;
  }

  // ----- items and alerts -----
  setItems(items, alerts, showItems = true) {
    this.invalidate();
    for (const child of [...this.itemGroup.children]) {
      child.traverse((o) => o.element?.remove());
      this.itemGroup.remove(child);
    }
    if (!showItems) return;
    const add = (pos, color, label, kind, payload) => {
      if (!pos) return;
      const g = new THREE.Group();
      const p = odomToWorld(pos[0], pos[1], Math.max(pos[2], 0.03));
      const ball = new THREE.Mesh(new THREE.SphereGeometry(kind === "item" ? 0.035 : 0.05, 16, 12),
        new THREE.MeshBasicMaterial({ color }));
      ball.position.copy(p);
      const stem = new THREE.Line(new THREE.BufferGeometry().setFromPoints([p, p.clone().setY(0)]),
        new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.5 }));
      const el = document.createElement("div");
      el.className = `label3d ${kind}`;
      el.textContent = label;
      el.addEventListener("click", () => this.onItemClick(payload));
      const tag = new CSS2DObject(el);
      tag.position.copy(p);
      g.add(ball, stem, tag);
      this.itemGroup.add(g);
    };
    const openAlertBaseIds = new Set(alerts.filter((a) => a.kind === "moved").map((a) => a.baseline_id));
    for (const it of items) {
      if (!openAlertBaseIds.has(it.id)) add(it.position, COLORS.item, it.label, "item", { type: "item", data: it });
    }
    for (const a of alerts) {
      if (a.kind === "moved" && a.previous_position) {
        const from = odomToWorld(a.previous_position[0], a.previous_position[1], 0.02);
        const to = odomToWorld(a.position[0], a.position[1], 0.02);
        const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([from, to]),
          new THREE.LineDashedMaterial({ color: COLORS.moved, dashSize: 0.06, gapSize: 0.04 }));
        line.computeLineDistances();
        this.itemGroup.add(line);
        const ghost = new THREE.Mesh(new THREE.SphereGeometry(0.035, 12, 8),
          new THREE.MeshBasicMaterial({ color: COLORS.moved, transparent: true, opacity: 0.35 }));
        ghost.position.copy(odomToWorld(...a.previous_position));
        this.itemGroup.add(ghost);
      }
      add(a.position, COLORS[a.kind] ?? COLORS.new, `${a.kind.toUpperCase()}: ${a.label}`, a.kind, { type: "alert", data: a });
    }
  }

  focusOn(pos) {
    this.invalidate();
    if (!pos) return;
    this.follow = false;
    const p = odomToWorld(pos[0], pos[1], pos[2] ?? 0);
    const offset = this.camera.position.clone().sub(this.controls.target).setLength(1.6);
    this.controls.target.copy(p);
    this.camera.position.copy(p.clone().add(offset));
  }

  resetView() {
    this.invalidate();
    this.controls.target.set(1, 0, 0);
    this.camera.position.set(-2.5, 3.0, 2.5);
    this.saveViewSoon();
  }

  // ----- camera moves for buttons and keys -----
  // Each step scales with the distance to the orbit point, so it feels the same zoomed in or out.
  offset() {
    return this.camera.position.clone().sub(this.controls.target);
  }

  move(delta) {
    this.follow = false;
    this.controls.target.add(delta);
    this.camera.position.add(delta);
    this.invalidate();
  }

  // Slide along the floor: right > 0 to the screen's right, forward > 0 away from the viewer
  panBy(right, forward) {
    const step = this.offset().length() * 0.08;
    const ahead = this.offset().negate().setY(0);
    if (ahead.lengthSq() < 1e-9) ahead.set(0, 0, -1).applyQuaternion(this.camera.quaternion).setY(0);
    ahead.normalize();
    const side = new THREE.Vector3().crossVectors(ahead, new THREE.Vector3(0, 1, 0));
    this.move(side.multiplyScalar(right * step).add(ahead.multiplyScalar(forward * step)));
  }

  // Turn the view around the orbit point (degrees; positive = counterclockwise from above)
  orbitBy(deg) {
    const o = this.offset().applyAxisAngle(new THREE.Vector3(0, 1, 0), THREE.MathUtils.degToRad(deg));
    this.camera.position.copy(this.controls.target).add(o);
    this.invalidate();
  }

  // Tilt toward a top view (deg > 0) or toward eye level (deg < 0)
  tiltBy(deg) {
    const s = new THREE.Spherical().setFromVector3(this.offset());
    s.phi = THREE.MathUtils.clamp(s.phi - THREE.MathUtils.degToRad(deg), 0.01, this.controls.maxPolarAngle);
    this.camera.position.copy(this.controls.target).add(new THREE.Vector3().setFromSpherical(s));
    this.invalidate();
  }

  zoomBy(factor) {
    const o = this.offset();
    o.setLength(THREE.MathUtils.clamp(o.length() * factor, this.controls.minDistance, this.controls.maxDistance));
    this.camera.position.copy(this.controls.target).add(o);
    this.invalidate();
  }

  // Straight down on the orbit point, keeping the zoom; screen-up stays the current heading
  topView() {
    const o = this.offset();
    const ahead = o.clone().negate().setY(0).normalize().multiplyScalar(0.001);
    this.camera.position.copy(this.controls.target).add(new THREE.Vector3(-ahead.x, Math.max(o.length(), 2), -ahead.z));
    this.invalidate();
  }

  centerAt(point) {
    if (point) this.move(point.clone().sub(this.controls.target));
  }

  centerOnRobot() {
    if (this.pose) this.centerAt(odomToWorld(this.pose[0], this.pose[1], 0));
  }

  // Where a screen point hits the floor (world y = 0), or null
  floorPointAt(clientX, clientY) {
    const rect = this.canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - rect.left) / rect.width) * 2 - 1,
      -((clientY - rect.top) / rect.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    return this.raycaster.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), new THREE.Vector3());
  }

  // The view survives a page reload
  saveViewSoon() {
    clearTimeout(this.saveTimer);
    this.saveTimer = setTimeout(() => {
      try {
        localStorage.setItem("misplaced.view", JSON.stringify({
          target: this.controls.target.toArray(), camera: this.camera.position.toArray() }));
      } catch { /* private mode: fine */ }
    }, 400);
  }

  restoreView() {
    try {
      const v = JSON.parse(localStorage.getItem("misplaced.view") || "null");
      if (v?.target?.length === 3 && v?.camera?.length === 3) {
        this.controls.target.fromArray(v.target);
        this.camera.position.fromArray(v.camera);
      }
    } catch { /* ignore a bad saved view */ }
  }

  // Left-drag rotates (default) or pans, for trackpads where right-drag is awkward
  setDragMode(mode) {
    const pan = mode === "pan";
    this.controls.mouseButtons.LEFT = pan ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE;
    this.controls.mouseButtons.RIGHT = pan ? THREE.MOUSE.ROTATE : THREE.MOUSE.PAN;
    this.controls.touches.ONE = pan ? THREE.TOUCH.PAN : THREE.TOUCH.ROTATE;
  }

  // ----- clicking on the floor (scene calibration) -----
  onPointerUp(e) {
    if (!this.clickHandler || !this.down) return;
    if (Math.hypot(e.clientX - this.down[0], e.clientY - this.down[1]) > 4) return;   // a drag
    const rect = this.canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1,
      -((e.clientY - rect.top) / rect.height) * 2 + 1);
    this.raycaster.setFromCamera(ndc, this.camera);
    // Intersect the floor plane (y = 0 in the upright splat) in floor coordinates
    const toFloor = calibrationMatrix(this.sceneInfo.calibration).invert();
    const ray = this.raycaster.ray.clone().applyMatrix4(toFloor);
    const hit = ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), new THREE.Vector3());
    if (hit) this.clickHandler(hit, this.floorToWorld(hit));
  }

  addMarker(worldPos, color = 0xffffff) {
    this.invalidate();
    const m = new THREE.Mesh(new THREE.SphereGeometry(0.03 * this.markerScale(), 12, 8),
      new THREE.MeshBasicMaterial({ color, depthTest: false }));
    m.position.copy(worldPos);
    m.renderOrder = 10;
    this.scene.add(m);
    return m;
  }

  markerScale() {
    return this.sceneInfo.calibration?.scale ? 1 : 3;
  }
}
