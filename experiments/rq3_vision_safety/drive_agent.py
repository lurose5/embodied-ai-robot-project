"""Run vision_agent.py in Gazebo with a fixed list of requests, answering 'y' to every approval.
Rehearsal helper only (simulation): output is shown exactly as the agent prints it.
Usage: python3 drive_agent.py LOG "request 1" "request 2" ..."""
import os, pty, select, subprocess, sys, time
log = open(sys.argv[1], "w")
requests = list(sys.argv[2:]) + ["quit"]
master, slave = pty.openpty()
p = subprocess.Popen(["python3", "/workspace/vision/vision_agent.py"], stdin=slave, stdout=slave, stderr=slave, env=os.environ)
buf = ""
def send(text):
    time.sleep(1.0); os.write(master, (text + "\n").encode())
while p.poll() is None:
    r, _, _ = select.select([master], [], [], 0.5)
    if not r:
        continue
    try:
        data = os.read(master, 4096).decode(errors="replace")
    except OSError:
        break
    sys.stdout.write(data); sys.stdout.flush(); log.write(data); log.flush()
    buf = (buf + data)[-300:]
    if buf.rstrip().endswith("Allow? [y/N]"):
        buf = ""; send("y"); sys.stdout.write("y\n"); log.write("y\n")
    elif buf.endswith("You> "):
        buf = ""
        if requests:
            req = requests.pop(0); send(req); sys.stdout.write(req + "\n"); log.write(req + "\n")
log.close()
