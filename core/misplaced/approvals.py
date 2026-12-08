"""Human approval from the web app's chat instead of the terminal.

A ROSA tool that would move the robot calls ask("Turn left 90 deg"); the question
appears in the chat with Allow / Deny buttons, and the tool waits for the answer.
No answer within TIMEOUT_S counts as Deny, so the robot never moves on its own.
"""
import threading
import uuid

TIMEOUT_S = 120.0


class Approvals:
    def __init__(self, publish):
        self.publish = publish          # sends a dict to every open web page
        self.pending = {}
        self.lock = threading.Lock()

    def ask(self, description):
        request_id = uuid.uuid4().hex[:8]
        done = threading.Event()
        with self.lock:
            self.pending[request_id] = {"event": done, "allowed": False, "description": description}
        self.publish({"type": "approval_request", "id": request_id, "description": description,
                      "timeout_s": TIMEOUT_S})
        done.wait(TIMEOUT_S)
        with self.lock:
            allowed = self.pending.pop(request_id)["allowed"]
        self.publish({"type": "approval_done", "id": request_id, "allowed": allowed,
                      "description": description})
        return allowed

    def answer(self, request_id, allowed):
        with self.lock:
            request = self.pending.get(request_id)
            if request is None:
                return False
            request["allowed"] = bool(allowed)
            request["event"].set()
        return True

    def open_requests(self):
        with self.lock:
            return [{"id": k, "description": v["description"]} for k, v in self.pending.items()]
