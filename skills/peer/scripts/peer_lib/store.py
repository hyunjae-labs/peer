"""What peer keeps on disk: one folder per peer under ~/.claude/peer.

Only the worker writes state.json. The command line writes requests into inbox/ and what it has shown into
shown.json, so the two never overwrite each other.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import time
from pathlib import Path

WORKING = ("starting", "working", "needs-answer", "waiting-limit")
ENDED = ("finished", "stopped", "failed", "stuck", "limit", "signed-out")
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}\Z")
WAITER_FRESH_S = 10


def root():
    if os.environ.get("PEER_HOME"):
        return Path(os.environ["PEER_HOME"]).expanduser()
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser() / "peer"


def private_root():
    """The folder of all peers, for the user alone: what is discussed is nobody else's business."""
    folder = root()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.stat().st_mode & 0o077:
        with contextlib.suppress(PermissionError):  # somebody else's folder, chosen with PEER_HOME
            folder.chmod(0o700)
    return folder


def write_json(path, data):
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


class Peer:
    def __init__(self, name):
        if not NAME.match(name):
            raise SystemExit(f"[peer] a name is 1-40 of a-z 0-9 . _ - and starts with a letter or digit: {name!r}")
        self.name = name
        self.dir = root() / name

    def make(self, *below):
        """The folder of this peer, or one in it. Every folder is made here, so the root is always private."""
        folder = (private_root() / self.name).joinpath(*below)
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    # state (written by the worker) and what was shown (written by the command line)

    def state(self):
        return read_json(self.dir / "state.json")

    def save(self, state):
        write_json(self.dir / "state.json", state)

    def turn_folder(self, turn):
        return self.dir / f"{turn:04d}"

    def ended_turn(self, turn):
        """The last state of a turn that is over; {} while it goes on."""
        return read_json(self.turn_folder(turn) / "end.json")

    def shown(self):
        return read_json(self.dir / "shown.json")

    def mark_shown(self, **what):
        before = self.shown()  # a waiter that looks late must not turn it back
        write_json(self.dir / "shown.json", {**before, **{k: max(v, before.get(k, 0)) for k, v in what.items()}})

    # requests: ask, answer, stop

    def put(self, kind, **fields):
        box = self.make("inbox")
        rid = time.time_ns()
        write_json(box / f"{rid}.json", {"id": rid, "kind": kind, **fields})
        return rid

    def pending(self, rid):
        return (self.dir / "inbox" / f"{rid}.json").exists()

    def requests(self):
        found = [(p, read_json(p)) for p in sorted((self.dir / "inbox").glob("[0-9]*.json"))]
        return [(p, r) for p, r in found if r]

    # The worker holds this lock as long as it lives, so a crash or a reboot can never look like work going on.

    @contextlib.contextmanager
    def lock(self, wait=2.0):
        """Yields True when taken, False when another worker keeps it."""
        self.make()
        end = time.monotonic() + wait
        with open(self.dir / "lock", "a") as f:
            got = False
            while not got:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    got = True
                except OSError:
                    if time.monotonic() > end:
                        break
                    time.sleep(0.05)
            yield got

    def alive(self):
        try:
            with open(self.dir / "lock") as f:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return False
        except FileNotFoundError:
            return False
        except OSError:
            return True

    # Who is waiting for the end. A waiter touches its file while it waits, so a killed one goes stale.

    @contextlib.contextmanager
    def waiter(self):
        mine = self.make("waiters") / str(os.getpid())
        mine.touch()
        try:
            yield mine
        finally:
            with contextlib.suppress(OSError):
                mine.unlink()

    def has_waiter(self):
        now = time.time()
        for p in (self.dir / "waiters").glob("[0-9]*"):
            with contextlib.suppress(OSError):
                os.kill(int(p.name), 0)
                if now - p.stat().st_mtime < WAITER_FRESH_S:
                    return True
        return False


def all_peers():
    names = [p.parent.name for p in root().glob("*/state.json")] if root().is_dir() else []
    found = [Peer(n) for n in names if NAME.match(n)]
    return sorted(found, key=lambda p: p.state().get("changed_at", 0), reverse=True)
