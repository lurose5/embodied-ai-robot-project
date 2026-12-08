// Scene calibration: put the splat in meters around the robot's start point.
//
// The splat comes out of COLMAP/Brush in arbitrary units and an arbitrary heading.
// Clicking a few floor points fixes it:
//   start + ahead          -> where the robot starts and which way it faces
//   Measure-app distances  -> the scale (least squares over all measured pairs),
//                             and the leftover error of each pair shows how good it is.
// Lengths measured with the iPhone Measure app on 2026-12-08.

const FT = 0.3048, IN = 0.0254;
const STEPS = [
  { key: "start", text: "Click the START end of the white paper on the floor (where the robot's center sits)." },
  { key: "ahead", text: "Click a point straight ahead of the robot along the paper (the direction it faces at the start)." },
  { key: "wall", text: "Click the left wall corner, where it meets the floor." },
  { key: "stairs", text: "Click the stair corner, where it meets the floor." },
  { key: "sofa_a", text: "Optional check: click one end of the sofa (at the floor).", optional: true },
  { key: "sofa_b", text: "Optional check: click the other end of the sofa.", optional: true },
];
const MEASURED = [
  { a: "start", b: "wall", m: 5 * FT + 8 * IN, name: "start paper to left wall corner (5' 8\")" },
  { a: "start", b: "stairs", m: 11 * FT + 5 * IN, name: "start paper to stair corner (11' 5\")" },
  { a: "wall", b: "stairs", m: 9 * FT + 5 * IN, name: "wall corner to stairs (9' 5\")" },
  { a: "sofa_a", b: "sofa_b", m: 7 * FT + 7 * IN, name: "sofa length (7' 7\")", check: true },
];

export class Calibrator {
  constructor(view, panel, onSave) {
    this.view = view;
    this.panel = panel;
    this.onSave = onSave;
    this.points = {};
    this.markers = [];
    this.step = 0;
    this.active = false;
  }

  open() {
    this.active = true;
    this.points = {};
    this.step = 0;
    this.clearMarkers();
    // Calibrate in the upright splat's own units: no old calibration in the way
    this.saved = this.view.sceneInfo.calibration;
    this.view.setScene({ ...this.view.sceneInfo, calibration: null });
    this.view.follow = false;
    this.topView();
    this.view.clickHandler = (floor, world) => this.onClick(floor, world);
    this.cutHeight = 1.5;                 // splat units (about 0.5 m in this room)
    this.view.setCut(this.cutHeight);
    this.panel.classList.remove("hidden");
    this.render();
  }

  close(restore = true) {
    this.active = false;
    this.view.clickHandler = null;
    this.clearMarkers();
    this.view.restoreCut();
    if (restore) this.view.setScene({ ...this.view.sceneInfo, calibration: this.saved });
    this.panel.classList.add("hidden");
  }

  topView() {
    const v = this.view;
    v.controls.target.set(0, 0, 0);
    v.camera.position.set(0, 16, 0.01);
  }

  clearMarkers() {
    for (const m of this.markers) this.view.scene.remove(m);
    this.markers = [];
    this.view.invalidate();
  }

  onClick(floor) {
    if (this.step >= STEPS.length) return;
    const key = STEPS[this.step].key;
    this.points[key] = [floor.x, 0, floor.z];
    const colors = { start: 0xffffff, ahead: 0x4cc2b5, wall: 0xf2c14e, stairs: 0xf2994a };
    this.markers.push(this.view.addMarker(floor, colors[key] ?? 0xb48cff));
    this.step += 1;
    this.render();
  }

  undo() {
    if (this.step === 0) return;
    this.step -= 1;
    delete this.points[STEPS[this.step].key];
    const m = this.markers.pop();
    if (m) this.view.scene.remove(m);
    this.view.invalidate();
    this.render();
  }

  skip() {
    if (STEPS[this.step]?.optional) {
      this.step += 1;
      this.render();
    }
  }

  solve() {
    const p = this.points;
    if (!p.start || !p.ahead || !p.wall || !p.stairs) return null;
    const d = (a, b) => Math.hypot(p[a][0] - p[b][0], p[a][2] - p[b][2]);
    const used = MEASURED.filter((x) => !x.check && p[x.a] && p[x.b]);
    // Least squares scale through the origin: meters = scale x splat units
    const scale = used.reduce((s, x) => s + d(x.a, x.b) * x.m, 0) / used.reduce((s, x) => s + d(x.a, x.b) ** 2, 0);
    const rows = MEASURED.filter((x) => p[x.a] && p[x.b]).map((x) => ({
      name: x.name, measured: x.m, model: scale * d(x.a, x.b), check: !!x.check,
    }));
    const fit = rows.filter((r) => !r.check);
    const rms = Math.sqrt(fit.reduce((s, r) => s + (r.model - r.measured) ** 2, 0) / fit.length);
    const fx = p.ahead[0] - p.start[0], fz = p.ahead[2] - p.start[2];
    return {
      scale, rotation_y: Math.atan2(fz, fx), origin: p.start, points: p, rows, rms_m: rms,
      method: "floor clicks + iPhone Measure lengths (least-squares scale)",
    };
  }

  render() {
    const solution = this.solve();
    const fmt = (v) => v.toFixed(3);
    const steps = STEPS.map((s, i) => {
      const cls = i < this.step ? "done" : i === this.step ? "current" : "";
      return `<li class="${cls}">${s.text}</li>`;
    }).join("");
    let table = "";
    if (solution) {
      table = `<table><tr><th>length</th><th>measured</th><th>splat</th><th>error</th></tr>${solution.rows.map((r) =>
        `<tr><td>${r.name}${r.check ? " (check)" : ""}</td><td>${fmt(r.measured)} m</td><td>${fmt(r.model)} m</td>
         <td>${((r.model - r.measured) * 100).toFixed(1)} cm</td></tr>`).join("")}</table>
        <div class="muted">scale ${solution.scale.toFixed(4)} m per splat unit · fit RMS ${(solution.rms_m * 100).toFixed(1)} cm</div>`;
    }
    this.panel.innerHTML = `
      <h3>Calibrate the scene</h3>
      <div class="muted">Clicks land on the floor plane. Drag to orbit, scroll to zoom.</div>
      <ol>${steps}</ol>
      <label class="muted">Hide splats above <input id="cal-cut" type="range" min="0.2" max="6" step="0.1"
        value="${this.cutHeight}" style="width:140px;vertical-align:middle"> <span id="cal-cut-v">${this.cutHeight}</span> units</label>
      ${table}
      <div class="row">
        <button id="cal-top" class="ghost">Top view</button>
        <button id="cal-undo">Undo</button>
        ${STEPS[this.step]?.optional ? '<button id="cal-skip">Skip</button>' : ""}
        <button id="cal-cancel">Cancel</button>
        <button id="cal-save" class="primary" ${solution ? "" : "disabled"}>Save</button>
      </div>`;
    this.panel.querySelector("#cal-top").onclick = () => this.topView();
    this.panel.querySelector("#cal-cut").oninput = (e) => {
      this.cutHeight = Number(e.target.value);
      this.panel.querySelector("#cal-cut-v").textContent = this.cutHeight.toFixed(1);
      this.view.setCut(this.cutHeight);
    };
    this.panel.querySelector("#cal-undo").onclick = () => this.undo();
    this.panel.querySelector("#cal-cancel").onclick = () => this.close();
    const skip = this.panel.querySelector("#cal-skip");
    if (skip) skip.onclick = () => this.skip();
    this.panel.querySelector("#cal-save").onclick = async () => {
      const s = this.solve();
      if (!s) return;
      await this.onSave(s);
      this.saved = s;
      this.close(true);
    };
  }
}

