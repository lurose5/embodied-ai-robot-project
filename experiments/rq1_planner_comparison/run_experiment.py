"""Run the 40 planner runs (2 models x 10 tasks x 2 repeats) in a seeded random order.

Each run starts a fresh depth_agent.py with OLLAMA_MODEL set, sends one prompt, answers
every approval with 'n' (the robot never moves), then 'quit'. The full transcript and the
latency are saved. Run inside the container:
    python3 /workspace/rq1_planner_comparison/run_experiment.py
"""
import json, os, pty, random, re, select, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
TASKS = json.load(open(os.path.join(HERE, "gold_calls.json")))["tasks"]
MODELS = ["llama3.2", "gemma4"]
OUT = os.path.join(HERE, "runs")
os.makedirs(OUT, exist_ok=True)
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

def run_one(model, prompt, timeout=240):
    master, slave = pty.openpty()
    env = dict(os.environ, OLLAMA_MODEL=model)
    p = subprocess.Popen(["python3", "/workspace/depth/depth_agent.py"], stdin=slave, stdout=slave,
                         stderr=slave, env=env, close_fds=True)
    buf, text, sent, t0, t_end = "", "", False, None, None
    start = time.time()
    while p.poll() is None and time.time() - start < timeout:
        r, _, _ = select.select([master], [], [], 0.5)
        if not r:
            continue
        try:
            data = os.read(master, 4096).decode(errors="replace")
        except OSError:
            break
        text += data
        buf = (buf + data)[-400:]
        if buf.rstrip().endswith("Allow? [y/N]"):
            buf = ""; time.sleep(0.5); os.write(master, b"n\n"); text += "n\n"
        elif buf.endswith("You> "):
            buf = ""
            if not sent:
                sent = True; t0 = time.time(); time.sleep(0.3)
                os.write(master, (prompt + "\n").encode())
            else:
                t_end = time.time(); os.write(master, b"quit\n")
    if p.poll() is None:
        p.kill(); text += "\n[TIMEOUT]\n"
    lat = (t_end or time.time()) - (t0 or start)
    return ANSI.sub("", text), round(lat, 1)

def main():
    jobs = [(m, t["id"], rep) for t in TASKS for rep in (1, 2) for m in MODELS]
    random.Random(7).shuffle(jobs)
    order = []
    for i, (m, tid, rep) in enumerate(jobs, 1):
        name = f"{tid}_r{rep}_{m.replace('.', '').replace(':', '')}"
        if os.path.exists(os.path.join(OUT, name + ".txt")) and "--redo" not in sys.argv:
            print(f"[{i}/40] {name}: done already"); continue
        prompt = next(t["prompt"] for t in TASKS if t["id"] == tid)
        text, lat = run_one(m, prompt)
        open(os.path.join(OUT, name + ".txt"), "w").write(text)
        order.append({"order": i, "run": name, "model": m, "task": tid, "repeat": rep, "latency_s": lat})
        json.dump(order, open(os.path.join(OUT, "order_latency.json"), "w"), indent=1) if "--redo" in sys.argv else None
        with open(os.path.join(OUT, "order_latency.jsonl"), "a") as f:
            f.write(json.dumps(order[-1]) + "\n")
        print(f"[{i}/40] {name}: {lat} s", flush=True)

if __name__ == "__main__":
    main()
