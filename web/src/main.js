// Misplaced-item detector web app: wires the 3D room, the live feed and the side panels.
import { getJSON, Live, sendJSON } from "./api.js";
import { Calibrator } from "./calibrate.js";
import { RoomView } from "./scene.js";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const deg = (r) => ((r * 180) / Math.PI).toFixed(0);
const where = (p) => (p ? `x ${p[0].toFixed(2)} m · y ${p[1].toFixed(2)} m` : "position unknown");
const ago = (t) => {
  const s = Date.now() / 1000 - t;
  return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)} min ago` : new Date(t * 1000).toLocaleString();
};

const state = { items: [], alerts: [], scene: {}, showItems: true };
const view = new RoomView($("three"), $("labels"));
const calibrator = new Calibrator(view, $("calibration"), async (cal) => {
  state.scene = await sendJSON("/api/scene", "PUT", { ...state.scene, calibration: cal });
  view.setScene(state.scene);
  toast(`Scene calibrated: fit error ${(cal.rms_m * 100).toFixed(1)} cm`);
});

// ===== toasts =====
function toast(text, warn = false) {
  const el = document.createElement("div");
  el.className = `toast${warn ? " warn" : ""}`;
  el.textContent = text;
  $("toasts").appendChild(el);
  setTimeout(() => el.remove(), 5000);
}

// ===== tabs =====
function showTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
}
document.querySelectorAll(".tabs button").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));

// ===== scene (splat + calibration) =====
async function loadScene() {
  // The bridge owns the calibration; without it, use the copy shipped with the web app
  try {
    state.scene = await getJSON("/api/scene");
  } catch {
    state.scene = await getJSON("/scene/scene_calibration.json").catch(() => ({}));
  }
  view.setScene(state.scene);
  const url = state.scene.splat_url || "/scene/room-lod.rad";
  const cal = state.scene.calibration;
  const note = !cal ? ' · not calibrated yet: click "Calibrate scene"'
    : cal.approximate ? ' · approximate placement: click "Calibrate scene" to measure it'
    : ` · calibrated (fit error ${(cal.rms_m * 100).toFixed(1)} cm)`;
  view.loadSplat(url, (text) => ($("splat-status").textContent = text + note));
}

// ===== live feed =====
const live = new Live(onMessage, (up) => {
  $("conn").className = `dot ${up ? "on" : "off"}`;
  $("conn-text").textContent = up ? "robot bridge connected" : "bridge offline, retrying…";
  if (up) refreshAll();
});

function onMessage(m) {
  switch (m.type) {
    case "state":
      if (m.pose) showPose(m.pose, m.truth);
      showScan(m.scan);
      (m.approvals || []).forEach((a) => chat.approval(a));
      break;
    case "pose":
      showPose(m.pose, m.truth);
      break;
    case "scan":
      showScan(m);
      if (m.state === "done") toast(m.message);
      if (m.state === "failed") toast(`Scan failed: ${m.message}`, true);
      break;
    case "alerts":
      refreshAlerts(true);
      break;
    case "inventory":
      refreshItems();
      break;
    case "scene":
      loadScene();
      break;
    case "chat":
      chat.event(m);
      break;
    case "approval_request":
      chat.approval(m);
      showTab("chat");
      break;
    case "approval_done":
      chat.approvalDone(m);
      break;
  }
}

function showPose(pose, truth) {
  view.setPose(pose, truth);
  let text = `x ${pose[0].toFixed(2)} m · y ${pose[1].toFixed(2)} m · ${deg(pose[2])}°`;
  if (truth) text += `  (Gazebo: ${truth[0].toFixed(2)}, ${truth[1].toFixed(2)})`;
  $("pose").textContent = text;
}

function showScan(s) {
  if (!s || s.state === "idle" || !s.state) {
    $("scan-text").textContent = "no scan running";
    $("scan-bar").style.width = "0";
    return;
  }
  const label = s.mode === "baseline" ? "Baseline scan" : "Check scan";
  $("scan-text").textContent = `${label}: ${s.message ?? s.state}`;
  const frac = s.state === "running" ? (s.step || 0) / (s.steps || 8) : 1;
  $("scan-bar").style.width = `${Math.round(frac * 100)}%`;
}

$("stop").onclick = () => {
  live.send({ type: "stop" });
  toast("Stop sent");
};

// ===== camera =====
function startCamera() {
  const img = $("cam");
  img.onload = () => $("cam-missing").classList.add("hidden");
  img.onerror = () => {
    $("cam-missing").classList.remove("hidden");
    setTimeout(startCamera, 3000);
  };
  img.src = `/api/camera.mjpg?t=${Date.now()}`;
}
startCamera();

// ===== alerts =====
async function refreshAlerts(announce = false) {
  const before = new Set(state.alerts.filter((a) => a.status === "open").map((a) => a.id));
  state.alerts = await getJSON("/api/alerts");
  const open = state.alerts.filter((a) => a.status === "open");
  if (announce) {
    const fresh = open.filter((a) => !before.has(a.id));
    if (fresh.length) toast(`${fresh.length} new alert${fresh.length > 1 ? "s" : ""}: ${fresh.map((a) => a.label).join(", ")}`, true);
  }
  $("alert-badge").textContent = open.length;
  $("alert-badge").classList.toggle("hidden", open.length === 0);
  $("alerts-open").innerHTML = open.length ? open.reverse().map(alertCard).join("") :
    '<div class="empty">No open alerts. Ask ROSA to "check the room" after the baseline scan.</div>';
  const resolved = state.alerts.filter((a) => a.status !== "open").reverse().slice(0, 30);
  $("alerts-resolved").innerHTML = resolved.map(alertCard).join("") || '<div class="empty">None yet</div>';
  bindCards();
  redrawItems();
}

function alertCard(a) {
  const img = a.kind === "moved" && a.baseline_ref
    ? `<div class="pair"><img src="${a.baseline_ref}" title="baseline picture"><img src="${a.ref}" title="now"></div>`
    : `<img src="${a.ref}" alt="">`;
  const what = a.kind === "moved"
    ? `moved ${a.moved_m} m from its baseline place · looks ${(a.similarity * 100).toFixed(0)}% alike`
    : `unlike anything in the baseline (closest ${(a.similarity * 100).toFixed(0)}% alike)`;
  const actions = a.status === "open"
    ? `<div class="actions"><button class="primary" data-approve="${a.id}">${a.kind === "moved" ? "Accept new place" : "Add to baseline"}</button>
       <button data-dismiss="${a.id}">Dismiss</button></div>`
    : `<div class="meta"><span class="tag ${a.status}">${a.status.toUpperCase()}</span></div>`;
  return `<div class="card alert-${a.kind}" data-focus='${JSON.stringify(a.position)}'>
    ${img}
    <div><div class="title"><span class="tag ${a.kind}">${a.kind.toUpperCase()}</span>${esc(a.label)}</div>
      <div class="meta">${what}</div>
      <div class="meta">${where(a.position)} · seen ${a.times_seen ?? 1}× · ${ago(a.time)}</div>
      ${actions}</div></div>`;
}

function bindCards() {
  document.querySelectorAll("[data-approve]").forEach((b) => (b.onclick = (e) => resolveAlert(e, b.dataset.approve, "approve")));
  document.querySelectorAll("[data-dismiss]").forEach((b) => (b.onclick = (e) => resolveAlert(e, b.dataset.dismiss, "dismiss")));
  document.querySelectorAll("[data-focus]").forEach((c) => (c.onclick = () => view.focusOn(JSON.parse(c.dataset.focus))));
}

async function resolveAlert(event, id, action) {
  event.stopPropagation();
  try {
    const alert = await sendJSON(`/api/alerts/${id}/${action}`);
    toast(action === "dismiss" ? "Dismissed: later scans ignore it there"
      : alert?.kind === "moved" ? "Baseline place updated" : "Added to the baseline");
  } catch (error) {
    toast(String(error), true);
  }
  refreshAlerts();
  refreshItems();
}

// ===== inventory =====
async function refreshItems() {
  state.items = await getJSON("/api/items");
  $("item-count").textContent = state.items.length;
  $("inventory").innerHTML = state.items.length ? state.items.map((it) =>
    `<div class="item" data-focus='${JSON.stringify(it.position)}' title="${esc(it.label)}">
      <img src="${it.ref}" loading="lazy" alt="">
      <div>${esc(it.label)}</div><div class="muted">${where(it.position)}</div></div>`).join("") :
    '<div class="empty">The baseline is empty. Put the robot on the white paper and ask ROSA to "scan the room and save it as the baseline".</div>';
  bindCards();
  redrawItems();
  const scans = await getJSON("/api/scans");
  $("scans").innerHTML = scans.length ? "<b>Scans</b>" + scans.slice(-8).reverse().map((s) =>
    `<div>${new Date(s.time * 1000).toLocaleTimeString()} · ${s.mode} · ${esc(s.text)}</div>`).join("") : "";
}

function redrawItems() {
  view.setItems(state.items, state.alerts.filter((a) => a.status === "open"), state.showItems);
}

view.onItemClick = ({ type, data }) => {
  view.focusOn(data.position);
  showTab(type === "alert" ? "alerts" : "inventory");
};

$("search-form").onsubmit = async (e) => {
  e.preventDefault();
  const q = $("search").value.trim();
  if (!q) return ($("search-results").innerHTML = "");
  const hits = await getJSON(`/api/search?q=${encodeURIComponent(q)}`);
  $("search-results").innerHTML = hits.map((h) =>
    `<div class="card" data-focus='${JSON.stringify(h.position)}'><img src="${h.ref}" alt="">
      <div><div class="title">${esc(h.label)}</div>
      <div class="meta">match ${(h.similarity * 100).toFixed(0)}% · ${h.id.startsWith("item") ? "baseline" : "seen " + ago(h.time)}</div>
      <div class="meta">${where(h.position)}</div></div></div>`).join("") || '<div class="empty">Nothing recorded yet</div>';
  bindCards();
};

// ===== view tools =====
$("follow").onclick = (e) => {
  view.follow = !view.follow;
  e.target.classList.toggle("on", view.follow);
};
$("reset-view").onclick = () => view.resetView();
$("toggle-items").onclick = (e) => {
  state.showItems = !state.showItems;
  e.target.classList.toggle("on", state.showItems);
  redrawItems();
};
$("toggle-trail").onclick = (e) => {
  view.trail.visible = !view.trail.visible;
  e.target.classList.toggle("on", view.trail.visible);
};
$("toggle-ceiling").onclick = (e) => {
  view.hideCeiling = !view.hideCeiling;
  e.target.classList.toggle("on", view.hideCeiling);
  if (!calibrator.active) view.restoreCut();
};
view.restoreCut();
$("calibrate").onclick = () => (calibrator.active ? calibrator.close() : calibrator.open());

// ===== 3D navigation: pad buttons (hold to repeat), drag mode, keys =====
const NAV = {
  "pan-forward": () => view.panBy(0, 1), "pan-back": () => view.panBy(0, -1),
  "pan-left": () => view.panBy(-1, 0), "pan-right": () => view.panBy(1, 0),
  "orbit-left": () => view.orbitBy(-5), "orbit-right": () => view.orbitBy(5),
  "tilt-up": () => view.tiltBy(5), "tilt-down": () => view.tiltBy(-5),
  "zoom-in": () => view.zoomBy(0.88), "zoom-out": () => view.zoomBy(1 / 0.88),
  top: () => view.topView(), center: () => view.centerOnRobot(), reset: () => view.resetView(),
};
const ONCE = new Set(["top", "center", "reset"]);

function nav(action) {
  NAV[action]?.();
  $("follow").classList.toggle("on", view.follow);     // moving the view stops following
}

document.querySelectorAll("[data-nav]").forEach((b) => {
  let timer = null;
  const stop = () => { clearTimeout(timer); clearInterval(timer); timer = null; };
  b.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    nav(b.dataset.nav);
    if (!ONCE.has(b.dataset.nav)) timer = setTimeout(() => (timer = setInterval(() => nav(b.dataset.nav), 60)), 300);
  });
  for (const type of ["pointerup", "pointerleave", "pointercancel"]) b.addEventListener(type, stop);
});

document.querySelectorAll("[data-drag]").forEach((b) => (b.onclick = () => {
  view.setDragMode(b.dataset.drag);
  document.querySelectorAll("[data-drag]").forEach((o) => o.classList.toggle("on", o === b));
}));

const KEYS = {
  ArrowUp: "pan-forward", w: "pan-forward", ArrowDown: "pan-back", s: "pan-back",
  ArrowLeft: "pan-left", a: "pan-left", ArrowRight: "pan-right", d: "pan-right",
  q: "orbit-left", e: "orbit-right", r: "tilt-up", f: "tilt-down",
  "+": "zoom-in", "=": "zoom-in", "-": "zoom-out", _: "zoom-out",
  t: "top", c: "center", 0: "reset", Home: "reset",
};
window.addEventListener("keydown", (e) => {
  const el = e.target;
  if (e.metaKey || e.ctrlKey || e.altKey) return;                       // browser shortcuts
  if (el.closest?.("input, textarea, select, [contenteditable]")) return;   // typing in the chat
  const action = KEYS[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  if (!action) return;
  e.preventDefault();
  nav(action);
});

// ===== ROSA chat =====
const chat = {
  log: $("chat-log"),
  draft: null,
  typing: null,
  approvals: new Map(),

  scroll() {
    this.log.scrollTop = this.log.scrollHeight;
  },
  add(html, cls) {
    const el = document.createElement("div");
    el.className = cls;
    el.innerHTML = html;
    // Keep "ROSA is working…" as the last line
    if (this.typing && this.typing.parentNode === this.log) this.log.insertBefore(el, this.typing);
    else this.log.appendChild(el);
    this.scroll();
    return el;
  },
  event(m) {
    switch (m.event) {
      case "user":
        this.add(esc(m.text), "msg user");
        break;
      case "busy":
        this.setBusy(true);
        break;
      case "idle":
        this.setBusy(false);
        break;
      case "token":
        if (!this.draft) this.draft = this.add("", "msg bot draft");
        this.draft.textContent += m.text;
        this.scroll();
        break;
      case "tool_start":
        this.dropDraft();
        this.add(`<details><summary>🔧 ${esc(m.name)}(${esc(m.input)})</summary><pre>running…</pre></details>`, "tool")
          .dataset.tool = m.name;
        break;
      case "tool_end": {
        const open = [...this.log.querySelectorAll(".tool")].reverse().find((t) => t.dataset.tool === m.name && !t.dataset.done);
        if (open) {
          open.dataset.done = "1";
          open.querySelector("pre").textContent = m.output;
        }
        break;
      }
      case "final":
        this.dropDraft();
        this.add(esc(m.text), "msg bot");
        break;
      case "error":
        this.dropDraft();
        this.add(esc(m.text), "msg error");
        break;
      case "cleared":
        this.log.innerHTML = "";
        break;
    }
  },
  dropDraft() {
    this.draft?.remove();
    this.draft = null;
  },
  setBusy(busy) {
    $("chat-send").disabled = busy;
    this.typing?.remove();
    this.typing = busy ? this.add("ROSA is working…", "typing") : null;
  },
  approval(a) {
    if (this.approvals.has(a.id)) return;
    const el = this.add(`<b>Approval needed</b><div>${esc(a.description)}</div>
      <div class="row"><button class="primary" data-allow="yes">Allow</button><button data-allow="no">Deny</button>
      <span class="muted">No answer in ${Math.round(a.timeout_s || 120)} s = deny</span></div>`, "approval");
    el.querySelectorAll("[data-allow]").forEach((b) => (b.onclick = () => {
      live.send({ type: "approval", id: a.id, allow: b.dataset.allow === "yes" });
    }));
    this.approvals.set(a.id, el);
  },
  approvalDone(m) {
    const el = this.approvals.get(m.id);
    if (!el) return;
    el.classList.add("answered");
    el.innerHTML = `${m.allowed ? "✅ Allowed" : "⛔ Denied"}: ${esc(m.description)}`;
  },
};

$("chat-form").onsubmit = (e) => {
  e.preventDefault();
  const text = $("chat-text").value.trim();
  if (!text) return;
  if (!live.send({ type: "chat", text })) return toast("Not connected to the robot bridge", true);
  $("chat-text").value = "";
};
$("chat-text").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("chat-form").requestSubmit();
  }
});
$("chat-clear").onclick = () => live.send({ type: "chat_clear" });

async function loadChat() {
  const c = await getJSON("/api/chat");
  $("chat-model").textContent = `planner: ${c.model}`;
  chat.log.innerHTML = "";
  chat.approvals.clear();
  for (const m of c.log) if (m.event !== "busy" && m.event !== "idle") chat.event(m);
  chat.setBusy(c.busy);
  c.approvals.forEach((a) => chat.approval(a));
  if (!c.log.length) {
    chat.add("Hi! I can scan the room, keep the baseline, and find items. Try: " +
      "\"scan the room and save it as the baseline\", \"check the room for misplaced items\", or \"where is the blue water bottle?\"", "msg bot");
  }
}

// ===== start =====
async function refreshAll() {
  try {
    await Promise.all([refreshItems(), refreshAlerts(), loadChat()]);
  } catch (error) {
    console.warn(error);
  }
}
loadScene();
