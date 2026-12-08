"""Web bridge for the misplaced-item detector: ROS 2 <-> the browser.

Run inside the container while sensor fusion and the camera are running
(scripts/start_misplaced.sh does all of it):
    python3 /workspace/misplaced/server.py

    http://localhost:8765/            the web app (built from web/, served from web/dist)
    ws://localhost:8765/ws            live robot pose (10 Hz), scan progress, alerts, ROSA chat
    /api/camera.mjpg                  the robot's camera (MJPEG)
    /api/items, /api/alerts, ...      inventory and alerts (see the routes below)

One process owns the robot, the Chroma database and the ROSA agent, so the scanner,
the web app and the chat never fight over them.
"""
import asyncio
import io
import json
import os
import sys
import threading
import time
from contextlib import asynccontextmanager

import uvicorn
from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage

import config
import misplaced_tools
import ollama_client
from approvals import Approvals
from inventory import Inventory
from scanner import ScanBusy, Scanner

sys.path.insert(0, os.path.join(config.CORE, "odometry"))
import odom_tools  # noqa: E402
from odom_tools import OdomRobot  # noqa: E402


# ===== ROS side: pose, camera, motion =====
class Bridge(OdomRobot):
    """The ROSA robot (fused pose + closed-loop moves) plus the latest camera photo."""

    def __init__(self):
        super().__init__()
        self.frame_cond = threading.Condition()
        self.jpeg, self.frame_time, self.frame_count = None, 0.0, 0
        self.create_subscription(CompressedImage, "/camera/image/compressed", self._on_image,
                                 qos_profile_sensor_data)

    def _on_image(self, msg):
        with self.frame_cond:
            self.jpeg, self.frame_time = bytes(msg.data), time.time()
            self.frame_count += 1
            self.frame_cond.notify_all()

    def fresh(self, after, timeout=8.0):
        """A photo that arrived after `after` (waits for FRESH_FRAMES new ones: the first
        may have been taken while the robot was still turning)."""
        end = time.time() + timeout
        with self.frame_cond:
            start_count = self.frame_count if self.frame_time > after else None
            while True:
                if self.frame_time > after:
                    if start_count is None:
                        start_count = self.frame_count - 1
                    if self.frame_count - start_count >= config.FRESH_FRAMES:
                        break
                left = end - time.time()
                if left <= 0:
                    if self.frame_time > after:
                        break
                    raise RuntimeError("No camera photo: is camera_node running (vision launch)?")
                self.frame_cond.wait(left)
            jpeg = self.jpeg
        return Image.open(io.BytesIO(jpeg)).convert("RGB")

    def latest(self):
        with self.frame_cond:
            return self.jpeg, self.frame_time, self.frame_count


# ===== browser side: every open page gets every event =====
class Hub:
    def __init__(self):
        self.clients = set()
        self.loop = None

    def publish(self, message):
        """Thread-safe: callable from ROS, scanner and agent threads."""
        if self.loop is not None:
            asyncio.run_coroutine_threadsafe(self._send(message), self.loop)

    async def _send(self, message):
        text = json.dumps(message, default=float)
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
            except Exception:
                self.clients.discard(ws)


# ===== ROSA chat =====
PERSONA = (
    "You are the assistant of a small two-wheel robot car that keeps track of the objects in "
    "a room and notices misplaced items. Positions are in meters from the start point (the "
    "start end of the white paper on the floor): x forward, y to the LEFT.")
CAPABILITIES = (
    "scan_room('baseline') records what the room should contain; scan_room('check') compares "
    "the room with that baseline and raises alerts for new or moved items. list_alerts() lists "
    "open alerts. inventory_summary() lists the baseline objects. find_item(description) finds "
    "where an object is by meaning, even if it was named differently. get_pose() reports where "
    "the robot is. turn, drive_distance and go_to(x, y) move the robot; stop_robot() stops it.")
INSTRUCTIONS = (
    "Use the words 'left', 'right', 'forward', 'backward' for directions and positive numbers "
    "for sizes. Every move and scan asks the person for approval in the web app; if they "
    "decline, do not try again unless they ask. Alerts are approved or dismissed by the person "
    "in the web app, never by you. Call one tool at a time. Base every statement only on what "
    "the tools returned; never invent objects or positions.")


class Chat:
    def __init__(self, hub):
        self.hub = hub
        self.agent = None
        self.busy = False
        self.log = []                 # recent chat events, so a reloaded page can show them
        self.lock = threading.Lock()

    def _emit(self, **event):
        event = dict(event, type="chat", time=time.time())
        if event["event"] != "token":
            with self.lock:
                self.log = (self.log + [event])[-200:]
        self.hub.publish(event)

    def _build(self):
        from langchain_ollama import ChatOllama
        from rosa import ROSA, RobotSystemPrompts

        llm = ChatOllama(model=config.CHAT_MODEL, temperature=0, num_ctx=16384,
                         base_url=config.CHAT_URL)
        tools = [misplaced_tools.scan_room, misplaced_tools.list_alerts,
                 misplaced_tools.inventory_summary, misplaced_tools.find_item,
                 odom_tools.get_pose, odom_tools.turn, odom_tools.drive_distance,
                 odom_tools.go_to, odom_tools.stop_robot]
        prompts = RobotSystemPrompts(embodiment_and_persona=PERSONA,
                                     about_your_capabilities=CAPABILITIES,
                                     critical_instructions=INSTRUCTIONS)
        return ROSA(ros_version=2, llm=llm, tools=tools, prompts=prompts, verbose=False,
                    streaming=True, accumulate_chat_history=True, max_iterations=20)

    def submit(self, text):
        with self.lock:
            if self.busy:
                return False
            self.busy = True
        threading.Thread(target=self._run, args=(text,), daemon=True).start()
        return True

    def clear(self):
        with self.lock:
            self.log = []
        if self.agent is not None and not self.busy:
            self.agent.clear_chat()
        self.hub.publish({"type": "chat", "event": "cleared"})

    def _run(self, text):
        self._emit(event="user", text=text)
        self._emit(event="busy")
        try:
            if self.agent is None:
                self.agent = self._build()
            asyncio.run(self._stream(text))
        except Exception as error:
            self._emit(event="error", text=f"{type(error).__name__}: {error}")
        finally:
            with self.lock:
                self.busy = False
            self._emit(event="idle")

    async def _stream(self, text):
        async for e in self.agent.astream(text):
            kind = e.get("type")
            if kind == "token":
                self._emit(event="token", text=e["content"])
            elif kind == "tool_start":
                self._emit(event="tool_start", name=e["name"], input=_short(e.get("input")))
            elif kind == "tool_end":
                out = e.get("output")
                self._emit(event="tool_end", name=e["name"], output=_short(getattr(out, "content", out), 4000))
            elif kind == "final":
                self._emit(event="final", text=e["content"])
            elif kind == "error":
                self._emit(event="error", text=e["content"])


def _short(value, limit=500):
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if len(text) <= limit else text[:limit] + " ..."


# ===== the service =====
class Service:
    def __init__(self):
        self.hub = Hub()
        self.robot = Bridge()
        self.inventory = Inventory()
        self.approvals = Approvals(self.hub.publish)
        self.scanner = Scanner(self.robot, self.robot, self.inventory, self.hub.publish)
        self.chat = Chat(self.hub)
        # ROSA's move tools ask the web page instead of the terminal, and share this robot
        odom_tools._approved = self.approvals.ask
        odom_tools._robot = self.robot
        misplaced_tools.SERVICE = self

    def state(self):
        pose = self.robot.pose()
        _, frame_time, _ = self.robot.latest()
        return {"type": "state", "pose": pose, "truth": self.robot.pose("ground_truth"),
                "camera_age_s": None if not frame_time else round(time.time() - frame_time, 1),
                "scan": self.scanner.status, "chat_busy": self.chat.busy,
                "approvals": self.approvals.open_requests(),
                "counts": {"items": len(self.inventory.items()),
                           "open_alerts": len(self.inventory.alerts("open"))}}


service = None


async def pose_loop():
    last = None
    while True:
        pose = service.robot.pose()
        now = time.time()
        if pose is not None and (pose != last or int(now) % 2 == 0):
            service.hub.publish({"type": "pose", "pose": pose, "truth": service.robot.pose("ground_truth"),
                                 "t": now})
            last = pose
        await asyncio.sleep(0.1)


@asynccontextmanager
async def lifespan(app):
    service.hub.loop = asyncio.get_running_loop()
    task = asyncio.create_task(pose_loop())
    yield
    task.cancel()
    service.robot.stop()


app = FastAPI(title="Misplaced-item detector", lifespan=lifespan)


# ----- state, inventory, alerts -----
@app.get("/api/state")
def get_state():
    return service.state()


@app.get("/api/items")
def get_items():
    return service.inventory.items()


@app.get("/api/observations")
def get_observations(scan_id: str = ""):
    where = {"scan_id": scan_id} if scan_id else None
    return service.inventory.items(service.inventory.observations, where=where)


@app.get("/api/alerts")
def get_alerts(status: str = ""):
    return service.inventory.alerts(status or None)


@app.post("/api/alerts/{alert_id}/{action}")
def resolve_alert(alert_id: str, action: str):
    if action not in ("approve", "dismiss"):
        raise HTTPException(404)
    alert = service.inventory.resolve_alert(alert_id, approve=(action == "approve"))
    if alert is None:
        raise HTTPException(409, "No open alert with that id")
    service.hub.publish({"type": "alerts"})
    service.hub.publish({"type": "inventory"})
    return alert


@app.get("/api/scans")
def get_scans():
    return service.inventory.scans()


@app.post("/api/scan")
def start_scan(body: dict = Body(default={})):
    """For tests and scripts. In normal use, ask ROSA in the chat (it asks for approval)."""
    try:
        return {"scan_id": service.scanner.start(body.get("mode", "check"), body.get("steps"),
                                                 body.get("step_deg"))}
    except ScanBusy as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))


@app.get("/api/search")
def search(q: str, n: int = 5):
    vector = ollama_client.embed_texts([q])[0]
    inv = service.inventory
    hits = inv.search(vector, n) + inv.search(vector, n, inv.observations)
    return sorted(hits, key=lambda h: -h["similarity"])[:n]


# ----- camera -----
@app.get("/api/camera.jpg")
def camera_jpg():
    jpeg, _, _ = service.robot.latest()
    if jpeg is None:
        raise HTTPException(503, "No camera photo yet")
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/camera.mjpg")
async def camera_mjpg():
    async def frames():
        seen = -1
        while True:
            jpeg, _, count = service.robot.latest()
            if jpeg is not None and count != seen:
                seen = count
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
            await asyncio.sleep(0.05)
    return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame")


# ----- scene calibration (shared with the web app) -----
@app.get("/api/scene")
def get_scene():
    try:
        with open(config.SCENE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


@app.put("/api/scene")
def put_scene(body: dict = Body(...)):
    body["saved"] = time.strftime("%Y-%m-%d %H:%M:%S")
    tmp = config.SCENE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(body, f, indent=2)
    os.replace(tmp, config.SCENE_FILE)
    service.hub.publish({"type": "scene"})
    return body


# ----- chat -----
@app.get("/api/chat")
def chat_log():
    return {"busy": service.chat.busy, "log": service.chat.log,
            "approvals": service.approvals.open_requests(), "model": config.CHAT_MODEL}


@app.websocket("/ws")
async def websocket(ws: WebSocket):
    await ws.accept()
    service.hub.clients.add(ws)
    await ws.send_text(json.dumps(service.state(), default=float))
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            kind = msg.get("type")
            if kind == "chat" and str(msg.get("text", "")).strip():
                if not service.chat.submit(str(msg["text"]).strip()):
                    await ws.send_text(json.dumps({"type": "chat", "event": "error",
                                                   "text": "ROSA is still answering the last message."}))
            elif kind == "chat_clear":
                service.chat.clear()
            elif kind == "approval":
                service.approvals.answer(msg.get("id"), msg.get("allow") is True)
            elif kind == "stop":
                service.robot.stop()
    except (WebSocketDisconnect, RuntimeError, ValueError):
        pass
    finally:
        service.hub.clients.discard(ws)


# ----- files: reference pictures, photos, and the built web app -----
def mount_files():
    app.mount("/data/refs", StaticFiles(directory=service.inventory.refs), name="refs")
    app.mount("/data/frames", StaticFiles(directory=service.inventory.frames), name="frames")
    if os.path.isdir(config.WEB_DIST):
        app.mount("/", StaticFiles(directory=config.WEB_DIST, html=True), name="web")
    else:
        @app.get("/")
        def no_web():
            return JSONResponse({"message": "Web app not built: run 'npm run build' in web/"})


def main():
    global service
    service = Service()
    mount_files()
    print(f"Misplaced-item bridge on http://0.0.0.0:{config.BRIDGE_PORT} "
          f"(detector {config.DETECT_MODEL}, embeddings {config.EMBED_MODEL}, chat {config.CHAT_MODEL}"
          f"{'' if config.CHAT_URL == config.OLLAMA_URL else ' at ' + config.CHAT_URL})",
          flush=True)
    # Short graceful shutdown: an open camera stream (MJPEG) would otherwise keep it alive
    uvicorn.run(app, host="0.0.0.0", port=config.BRIDGE_PORT, log_level="warning",
                timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
