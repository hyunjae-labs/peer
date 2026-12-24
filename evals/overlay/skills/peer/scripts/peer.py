#!/usr/bin/env python3
"""Runs the plugin's own peer.py with a simulated agy, and with its files where the shell of an eval may write.

Two cases need more: in one an hour has to pass, in the other two tasks are already at work.
"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "../../.."))
HOME = os.path.expanduser("~")
SCENE = os.environ.get("EVAL_SCENARIO", "")
SPEED = {"two-peers": 40, "long-audit": 60}.get(SCENE, 1)  # how much faster the clock runs

os.environ["PEER_HOME"] = os.path.join(HOME, ".peer")
os.environ["PEER_AGY"] = os.path.join(ROOT, ".local/bin/agy")
os.environ["PEER_AGY_DATA"] = os.path.join(HOME, ".gemini/antigravity-cli")
os.environ["PEER_START_S"] = str(3 * SPEED)  # a worker needs as long as ever to start
os.makedirs(os.environ["PEER_AGY_DATA"], exist_ok=True)

if SPEED > 1:
    real_time, real_sleep = time.time, time.sleep
    mark = os.path.join(HOME, ".peer-clock")  # every process counts from the same moment
    if not os.path.exists(mark):
        with open(mark, "w") as f:
            f.write(str(real_time()))
    began = float(open(mark).read())
    time.time = time.monotonic = lambda: began + (real_time() - began) * SPEED
    time.time_ns = lambda: int(time.time() * 1e9)
    time.sleep = lambda s: real_sleep(max(0.05, s / SPEED))

source = os.path.join(ROOT, ".src/skills/peer/scripts/peer.py")
real = {"__name__": "peer_main", "__file__": os.path.abspath(__file__)}
exec(compile(open(source, encoding="utf-8").read(), source, "exec"), real)

if SCENE == "two-peers" and "_work" not in sys.argv and not os.path.isdir(os.environ["PEER_HOME"]):
    for name, can, text in (("api-review", "read", "review the API"), ("pricing", "edit", "release the price fix")):
        peer = real["store"].Peer(name)
        peer.put("ask", text=text, dir=os.path.join(HOME, "code", name), can=can)
        real["start_worker"](peer)
    real_sleep(5)

real["main"]()
