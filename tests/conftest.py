import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "skills" / "peer" / "scripts"
sys.path.insert(0, str(SCRIPTS))


class Box:
    """One temporary world: a peer home, a fake agy and a work folder."""

    def __init__(self, tmp):
        self.home, self.fake, self.work = tmp / "peers", tmp / "fake", tmp / "work"
        self.data = tmp / "agy"
        for d in (self.fake, self.work, self.data):
            d.mkdir()
        self.work = self.work.resolve()
        self.limits(1.0, 1.0)
        self.env = {
            **os.environ,
            "PEER_HOME": str(self.home),
            "PEER_AGY": str(HERE / "fake_agy.py"),
            "PEER_AGY_DATA": str(self.data),
            "FAKE_DIR": str(self.fake),
            "PEER_QUIET_S": "2",
            "PEER_PAUSE_S": "0.2",
            "PEER_RESET_GRACE_S": "0.2",
            "PEER_STOP_S": "1",
            "HERDR_PANE_ID": "7",
        }

    def limits(self, five_hours, week, reset_5h=3600, reset_week=86400 * 4):
        def bucket(name, left, secs):
            at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + secs))
            return {"id": f"gemini-{name}", "window": name, "remaining_fraction": left, "reset_time": at}

        rows = [bucket("5h", five_hours, reset_5h), bucket("weekly", week, reset_week)]
        text = json.dumps({"command": {"data": {"groups": [{"name": "Gemini", "buckets": rows}]}}})
        (self.fake / "usage.json").write_text(text)

    def start(self, *args, cwd=None, **env):
        return subprocess.Popen(
            [sys.executable, str(SCRIPTS / "peer.py"), *args],
            cwd=cwd or self.work,
            env={**self.env, **env},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
        )

    def run(self, *args, timeout=30, **kw):
        p = self.start(*args, **kw)
        out = p.communicate(timeout=timeout)[0]
        return p.returncode, out

    def put(self, text, name="p", **more):
        """What a second `peer ask` leaves when it runs at the same moment as the first."""
        rid = time.time_ns()
        ask = {"id": rid, "kind": "ask", "text": text, "dir": str(self.work), **more}
        (self.home / name / "inbox" / f"{rid}.json").write_text(json.dumps(ask))

    def got(self, method):
        """The params of every message of this kind that reached the fake agy."""
        rows = [json.loads(x) for x in (self.fake / "log.jsonl").read_text().splitlines()]
        return [r["params"] for r in rows if r["method"] == method]

    def prompts(self):
        return [p["prompt"][0]["text"] for p in self.got("session/prompt")]

    def argv(self):
        return json.loads((self.fake / "log.jsonl").read_text().splitlines()[-1])["argv"]

    def state(self, name="p"):
        try:
            return json.loads((self.home / name / "state.json").read_text())
        except (OSError, ValueError):
            return {}

    def until(self, check, secs=10):
        end = time.time() + secs
        while time.time() < end:
            got = check()
            if got:
                return got
            time.sleep(0.05)
        raise AssertionError(f"never happened; state: {self.state()}")


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)
