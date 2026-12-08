"""ROSA tools for the misplaced-item detector. server.py sets SERVICE before the agent
starts, so the tools work on the same scanner, database and robot as the web app.

Positions use the odom frame: x meters forward of the start point (the start end of the
white paper), y meters to its LEFT. go_to(x, y) from odom_tools drives there.
"""
import time

from langchain_core.tools import tool

import ollama_client

SERVICE = None          # set by server.py: object with scanner, inventory, approvals, robot
SCAN_TIMEOUT_S = 1200


def _where(p):
    return "unknown place" if p is None else f"x = {p[0]:.2f} m, y = {p[1]:.2f} m"


@tool
def scan_room(purpose: str) -> str:
    """Turn in place a full circle, photograph the room, and record every object.
    purpose: 'baseline' to save what the room should contain (replaces the old baseline),
    or 'check' to compare the room with the baseline and raise alerts for new or moved items."""
    mode = str(purpose).strip().lower()
    if mode not in ("baseline", "check"):
        return "Invalid purpose: use 'baseline' or 'check'. Nothing was scanned."
    s = SERVICE
    if not s.robot.ready():
        return "No /odometry/filtered: is sensor fusion running? Nothing was scanned."
    what = "replace the baseline" if mode == "baseline" else "check the room against the baseline"
    if not s.approvals.ask(f"Scan the room to {what}: the robot turns in place a full circle"):
        return "The human declined. The robot did not move."
    try:
        scan_id = s.scanner.start(mode)
    except Exception as error:
        return f"Could not start the scan: {error}"
    end = time.time() + SCAN_TIMEOUT_S
    while time.time() < end:
        st = s.scanner.status
        if st.get("scan_id") == scan_id and st.get("state") in ("done", "failed"):
            break
        time.sleep(1.0)
    st = s.scanner.status
    if st.get("state") != "done":
        return f"The scan did not finish: {st.get('message', 'timed out')}"
    summary = st["summary"]
    lines = [summary["text"]]
    for alert_id in summary.get("alerts", []):
        a = next((x for x in s.inventory.alerts() if x["id"] == alert_id), None)
        if a:
            extra = f", {a['moved_m']} m from its baseline place" if a["kind"] == "moved" else ""
            lines.append(f"- alert {a['id']}: {a['kind']} item '{a['label']}' at {_where(a['position'])}{extra}")
    if summary.get("not_seen"):
        lines.append("Not seen this time: " + ", ".join(n["label"] for n in summary["not_seen"][:10]))
    lines.append("A person approves or dismisses alerts in the web app.")
    return "\n".join(lines)


@tool
def list_alerts() -> str:
    """List the open alerts: new items, and items that moved away from their baseline place."""
    alerts = SERVICE.inventory.alerts("open")
    if not alerts:
        return "No open alerts."
    out = []
    for a in alerts:
        extra = f", moved {a['moved_m']} m" if a["kind"] == "moved" else ""
        out.append(f"- {a['id']}: {a['kind']} item '{a['label']}' at {_where(a['position'])}{extra}, "
                   f"seen {a.get('times_seen', 1)} time(s)")
    return f"{len(alerts)} open alerts (a person approves them in the web app):\n" + "\n".join(out)


@tool
def inventory_summary() -> str:
    """List the objects in the baseline (what the room should contain) and where they are."""
    items = SERVICE.inventory.items()
    if not items:
        return "The baseline is empty. Run scan_room('baseline') first."
    lines = [f"- {i['label']} at {_where(i['position'])}" for i in items]
    return f"{len(items)} baseline objects:\n" + "\n".join(lines)


@tool
def find_item(description: str) -> str:
    """Find where an object is, from a description such as 'my keys' or 'blue water bottle'.
    Searches the pictures of the baseline and of the latest scans by meaning, not by name."""
    inv = SERVICE.inventory
    vector = ollama_client.embed_texts([str(description)])[0]
    hits = inv.search(vector, 3) + inv.search(vector, 3, inv.observations)
    if not hits:
        return "Nothing recorded yet. Run scan_room first."
    hits.sort(key=lambda h: -h["similarity"])
    lines = []
    for h in hits[:4]:
        when = time.strftime("%H:%M", time.localtime(h["time"]))
        kind = "baseline" if h["id"].startswith("item") else f"scan at {when}"
        lines.append(f"- '{h['label']}' at {_where(h['position'])} ({kind}, match {h['similarity']:.2f})")
    return ("Closest pictures to '" + str(description) + "' (text-to-picture matches above about "
            "0.5 are usually right):\n" + "\n".join(lines))
