"""Talking to Gemini: the Google Antigravity CLI (`agy`) as a server for the Agent Client Protocol (ACP).

ACP is JSON-RPC over stdin/stdout. agy says what it thinks and which tool it runs, asks before it needs permission or
an answer and waits for it, takes messages while it works, and can be cancelled. Nothing here reads a screen.
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from .store import read_json, write_json

DATA = Path(os.environ.get("PEER_AGY_DATA") or "~/.gemini/antigravity-cli").expanduser()


class Broken(Exception):
    """agy went away or stopped answering. `retry`: starting it again may help."""

    def __init__(self, why, retry=True):
        super().__init__(why)
        self.retry = retry


class Refused(Exception):
    """agy answered a request with an error."""

    def __init__(self, error):
        super().__init__(error.get("message") or json.dumps(error))
        self.code = error.get("code")


def find():
    return os.environ.get("PEER_AGY") or shutil.which("agy") or os.path.expanduser("~/.local/bin/agy")


def environment():
    # agy's herdr hook would report itself as the agent of the pane Claude runs in
    return {k: v for k, v in os.environ.items() if not k.startswith("HERDR_")}


def settings_folder(can):
    """The user's own agy settings plus the rules this level needs, in a folder of their own.

    Commands and MCP tools are always asked, whatever the user allows elsewhere, so they come to rules.py. A read-only
    peer cannot change files at all: agy enforces that, tells Gemini and lets it go on. `--cli_dir_name` moves only
    settings and logs: conversations stay where the app and the phone see them.
    """
    settings = read_json(DATA / "settings.json")
    rules = dict(settings.get("permissions") or {})
    rules["ask"] = sorted({*rules.get("ask", []), "command(*)", "mcp(*)"})
    if can == "read":
        rules["deny"] = sorted({*rules.get("deny", []), "write_file(*)"})
    settings["permissions"] = rules
    folder = DATA / f"peer-{can}"
    folder.mkdir(parents=True, exist_ok=True)
    if read_json(folder / "settings.json") != settings:
        write_json(folder / "settings.json", settings)
    return folder.name


class Client:
    """One agy process. Messages from it wait in `inbox`; `None` there means it is gone."""

    def __init__(self, folder, log, can="all"):
        cmd = [find(), "acp", "--log-file", str(log)]
        if can != "all":
            cmd += ["--cli_dir_name", settings_folder(can)]
        self.errors = open(f"{log}.err", "w+", encoding="utf-8", errors="replace")
        try:
            self.proc = subprocess.Popen(
                cmd,
                cwd=folder,
                env=environment(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self.errors,
                text=True,
                encoding="utf-8",
                errors="replace",
                start_new_session=True,
            )
        except OSError as e:
            raise Broken(f"could not start agy ({cmd[0]}): {e.strerror or e}", retry=False) from e
        self.inbox = queue.Queue()
        self.outbox = queue.Queue()  # what agy has not read yet; `None` there closes the line
        self.last_id = 0
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._send, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            with contextlib.suppress(ValueError):
                self.inbox.put(json.loads(line))
        self.inbox.put(None)

    def _send(self):
        # a thread of its own: agy may stop reading, and whoever writes a long text then waits for ever
        with contextlib.suppress(OSError, ValueError):
            for line in iter(self.outbox.get, None):
                self.proc.stdin.write(line)
                self.proc.stdin.flush()
            self.proc.stdin.close()
            return
        self.inbox.put(None)

    def _write(self, message):
        self.outbox.put(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n")

    def request(self, method, params):
        self.last_id += 1
        self._write({"id": self.last_id, "method": method, "params": params})
        return self.last_id

    def notify(self, method, params):
        self._write({"method": method, "params": params})

    def reply(self, rid, result):
        self._write({"id": rid, "result": result})

    def reply_unknown(self, rid, method):
        self._write({"id": rid, "error": {"code": -32601, "message": f"peer does not support {method}"}})

    def ask(self, method, params, limit=30):
        """One request and its answer, for a line that is used for nothing else."""
        rid, end = self.request(method, params), time.monotonic() + limit
        while time.monotonic() < end:
            with contextlib.suppress(queue.Empty):
                got = self.inbox.get(timeout=0.2)
                if got is None:
                    raise Broken(self.why_gone())
                if got.get("id") == rid and "method" not in got:
                    if "error" in got:
                        raise Refused(got["error"])
                    return got.get("result") or {}
        raise Broken(f"agy did not answer {method} within {limit}s")

    def why_gone(self):
        with contextlib.suppress(OSError, ValueError):
            self.errors.flush()
            self.errors.seek(0)
            last = [x.strip() for x in self.errors.read().splitlines() if x.strip()][-3:]
            if last:
                return "agy ended: " + " / ".join(last)[:600]
        return f"agy ended (exit code {self.proc.poll()})"

    def close(self, session=None):
        if session and self.proc.poll() is None:
            self.request("session/close", {"sessionId": session})
        self.outbox.put(None)
        for sig, wait in ((None, 4), (signal.SIGTERM, 2), (signal.SIGKILL, 2)):
            with contextlib.suppress(OSError):
                if sig:
                    os.killpg(self.proc.pid, sig)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(wait)
                break
        self.errors.close()


class Log:
    """agy's own log of one run: the only place that says why a model call failed and when it tries again."""

    CALL = re.compile(r"\bURL: \S+:streamGenerateContent\b")
    RETRY = re.compile(r"Run: attempt (\d+) failed \((.*)\), retrying in ([0-9hms.µn]+)\s*$")
    FATAL = re.compile(r"agent executor error: (?:generating and executing: )?(.*)$")

    def __init__(self, path):
        self.path, self.at = path, 0

    def news(self):
        """New ('call',), ('retry', attempt, reason, seconds) and ('fatal', reason) entries since the last look."""
        try:
            with open(self.path, "rb") as f:
                f.seek(self.at)
                data = f.read()
        except OSError:
            return []
        data = data[: data.rfind(b"\n") + 1]
        self.at += len(data)
        found = []
        for line in data.decode("utf-8", "replace").splitlines():
            m = self.RETRY.search(line)
            if m:
                found.append(("retry", int(m.group(1)), m.group(2), seconds(m.group(3))))
                continue
            m = self.FATAL.search(line)
            if m:
                found.append(("fatal", m.group(1)))
            elif self.CALL.search(line):
                found.append(("call",))
        return found


def seconds(text):
    """Go's duration text: 4s, 25.79s, 1m12.5s, 300ms."""
    unit = {"h": 3600, "m": 60, "s": 1, "ms": 0.001, "µs": 1e-6, "ns": 1e-9}
    return sum(float(n) * unit[u] for n, u in re.findall(r"([0-9.]+)(ms|µs|ns|h|m|s)", text))


SIGNED_OUT = re.compile(
    r"authentication (is )?(required|expired|failed|timed out)|not (signed|logged) in(to)?\b|(sign|log) in again"
    r"|UNAUTHENTICATED|invalid_grant|credential revoked",
    re.I,
)
LIMIT = re.compile(r"RESOURCE_EXHAUSTED|HTTP 429|quota|usage limit|out of AI credits", re.I)
BUSY = re.compile(r"No capacity|UNAVAILABLE|HTTP 5\d\d|overloaded", re.I)
NETWORK = re.compile(r"\bEOF\b|connection|network|dial tcp|no such host|timeout|timed out|TLS handshake", re.I)


def kind_of(reason):
    if SIGNED_OUT.search(reason):
        return "signed-out"
    if LIMIT.search(reason):
        return "limit"
    if BUSY.search(reason):
        return "busy"
    return "network" if NETWORK.search(reason) else "other"


def usage():
    """[{group, window, left (0-1), resets (unix seconds or None)}], as agy reports it. Raises Broken."""
    try:
        r = subprocess.run(
            [find(), "usage", "--json"],
            capture_output=True,
            text=True,
            timeout=40,
            stdin=subprocess.DEVNULL,
            env=environment(),
        )
        groups = json.loads(r.stdout)["command"]["data"]["groups"]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as e:
        raise Broken("agy did not say how much is left (`agy usage`)") from e
    rows = []
    for g in groups:
        for b in g.get("buckets", []):
            # a value of 0 may be left out of the JSON
            row = {"group": g.get("name"), "id": b.get("id", ""), "window": b.get("window"), "resets": None}
            row["left"] = float(b.get("remaining_fraction") or 0)
            with contextlib.suppress(KeyError, ValueError, TypeError):
                row["resets"] = _utc(b["reset_time"])
            rows.append(row)
    return rows


def _utc(text):
    import calendar

    return calendar.timegm(time.strptime(text[:19], "%Y-%m-%dT%H:%M:%S"))


def used_up(model):
    """The used-up limits of this model's group: (window, resets) pairs."""
    gemini = not (model or "").startswith(("claude", "gpt"))
    return [
        (r["window"], r["resets"]) for r in usage() if r["left"] <= 0.005 and r["id"].startswith("gemini") == gemini
    ]
