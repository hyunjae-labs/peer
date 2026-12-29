"""The worker: one detached process per peer while there is work. It keeps the line to Gemini open and writes down what
is going on; the command line only reads that. It ends when the work ends, so an idle peer costs nothing.
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import re
import signal
import time

from . import agy, rules
from .store import write_json
from .view import short, span

QUIET_S = float(os.environ.get("PEER_QUIET_S") or 90)  # thinking sends something every 4-9 s with every model tried
LONG_S = float(os.environ.get("PEER_LONG_S") or 600)
WAITS_S = float(os.environ.get("PEER_WAITS_S") or 180)
TROUBLE_S = float(os.environ.get("PEER_TROUBLE_S") or 60)
LIMIT_WAIT_S = 6 * 3600  # wait out a 5-hour limit; a weekly one goes back to the user
RESET_GRACE_S = float(os.environ.get("PEER_RESET_GRACE_S") or 60)
PAUSE_S = float(os.environ.get("PEER_PAUSE_S") or 60)
STOP_S = float(os.environ.get("PEER_STOP_S") or 10)
TICK_S = 0.5
SAME_CALLS = 6
MAX_REFUSALS = 10
MAX_WAITS = 5  # for a limit that is not over when agy said it would be
NO_SIGN = "no sign from Gemini"
WARNING = r"\n⚠ [^\n]*\n"  # how agy words it, unlike a warning Gemini writes

CANCELLED = {
    "session/request_permission": {"outcome": {"outcome": "cancelled"}},
    "elicitation/create": {"action": "cancel"},
}

_WHO = (
    "[Sent by Claude Code through the program `peer`, not typed by a person. Your answer goes back to Claude in full, "
    "however long, so put the whole result in it. If you need a decision, use ask_question. {can}]\n\n"
)
_CAN = {
    "read": "You may only read here: file changes and commands that change anything are refused. Plain look-ups in the "
    "shell work (ls, cat, head, find, grep, rg, wc, git log/show/diff/blame); for the web use search_web and "
    "read_url_content.",
    "edit": "You may edit files in this folder and run commands. Just run what the task needs and never ask for "
    "permission in your answer: peer holds back a risky command by itself until Claude has decided.",
    "all": "You may edit files and run any command without asking.",
}
_REFUSED = (
    "[peer] Refused: {what} Do not try to get the same thing done another way. Carry on with everything else you were "
    "asked and then give your complete answer."
)
_READ_ONLY = "This task is read-only."
_NOW = "[peer] Claude stopped what you were doing. This comes first now:\n\n"
_CONTINUE = "[peer] {why} Continue from where you stopped."
_CUT_OFF = "The connection was lost while you were working."
_LIMIT_OVER = "A usage limit stopped you; it is over now."
_MAYBE_MISSED = " You may not have read these messages:\n\n"


class Stop(Exception):
    """This run is over. `how` is the state it ends in."""

    def __init__(self, how, why=""):
        super().__init__(why)
        self.how, self.why = how, why


class Worker:
    def __init__(self, peer):
        self.peer = peer
        self.st = peer.state()
        self.saved = 0

    def run(self):
        def told_to_end(*_):
            raise Stop("stopped", "the worker was told to end")

        signal.signal(signal.SIGTERM, told_to_end)
        while True:
            left = self.peer.requests()
            if not left:
                return
            path, req = left[0]
            if req["kind"] == "ask":
                self.task(path, req)
            else:
                path.unlink()  # an answer or a stop for work that is over

    # what everyone can see

    def save(self, now=True, **what):
        self.st.update(what)
        if now or time.monotonic() - self.saved > 1:
            self.st["changed_at"] = time.time()
            self.peer.save(self.st)
            self.saved = time.monotonic()

    def doing(self, kind, text=""):
        if (kind, text) != (self.st["doing"].get("kind"), self.st["doing"].get("text")):
            self.st["doing"] = {"kind": kind, "text": text, "since": time.time()}
            self.save(now=False)

    def note(self, line):
        with open(self.folder / "activity.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {' '.join(line.split())[:400]}\n")

    def notice(self, keys, text, running=False):
        """Something the waiting Claude should hear once, while the work goes on. `running`: about what still runs."""
        keys = {keys} if isinstance(keys, str) else set(keys)
        if keys - self.told:
            self.told |= keys
            self.note(f"notice: {text}")
            self.save(notice={"id": time.time_ns(), "text": text, "running": running})

    # one task: from a request to its end, over as many agy processes as it takes

    def task(self, path, req):
        st = self.st
        self.old_model = st.get("model")
        before = {k: st.get(k) for k in ("conv", "dir", "model", "can", "told_can")}
        for k in ("dir", "model", "can"):
            if req.get(k):
                st[k] = req[k]
        if req.get("conv") or req.get("new"):
            st["conv"] = req.get("conv")
            st["told_can"] = None
        turn = st.get("turn", 0) + 1
        self.folder = self.peer.turn_folder(turn)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.keep_text(req["text"], afresh=True)
        self.told = set()
        self.waits = 0
        self.kept = []  # messages that came while there was no Gemini to read them
        self.parts = []  # [messageId, text]: what Gemini wrote
        for k in ("needs", "notice", "why", "resets", "ended_at", "answer"):
            st.pop(k, None)
        st.update(turn=turn, handled=req["id"], started_at=time.time(), sign_at=time.time())
        st.update(doing={}, running=[], refused=[], changed=[], reached=False)
        st.update(counts={"read": 0, "changed": 0, "ran": 0, "searched": 0, "other": 0})
        self.save(status="starting")
        path.unlink()

        text, again, run = req["text"], 0, None
        try:
            while True:
                run, end = Run(self, text), None
                try:
                    run.go()
                    end = Stop("finished")
                except Stop as e:
                    end = e
                except agy.Broken as e:
                    end = run.trouble(str(e), retry=e.retry)
                except agy.Refused as e:
                    end = run.trouble(str(e), code=e.code)
                finally:
                    if end and end.how == "cut-off" and not again:
                        self.doing("starting again in the same conversation", end.why)
                    if st.pop("needs", None):  # the agy that asked is gone, so nobody can answer it
                        self.save(status="starting")
                    run.close()
                if end.how == "cut-off" and not again:
                    again = 1
                    self.note(f"{end.why}; starting again in the same conversation")
                    text = run.go_on(_CUT_OFF)
                    if run.pause:
                        self.st["doing"]["until"] = time.time() + run.pause
                    self.pause(run.pause)
                elif end.how == "limit" and self.wait_out(end):
                    text = run.go_on(_LIMIT_OVER)
                    self.save(status="starting")
                else:
                    break
                text = "\n\n".join([text, *self.kept])
                self.kept.clear()
        except Stop as e:
            end = e
        except Exception as e:  # a bug here must not look like Gemini still working
            end = Stop("failed", f"peer itself broke: {type(e).__name__}: {e}")
        if end.how == "cut-off":
            end.how = "stuck" if end.why.startswith(NO_SIGN) else "failed"
        if req.get("conv") and run and run.no_conv:  # the conversation it had before is still there
            for k, v in before.items():
                st.pop(k, None) if v is None else st.update({k: v})
        self.finish(end.how, end.why)

    def keep_text(self, text, afresh=False):
        """prompt.md: all that was asked in this turn, to be sent again when Gemini never began."""
        with open(self.folder / "prompt.md", "w" if afresh else "a", encoding="utf-8") as f:
            f.write(text if afresh else "\n\n" + text)

    def stop(self, req):
        """Ends the task. Messages sent before the stop go with it; one sent after it begins a new turn."""
        for path, r in self.peer.requests():
            if r["id"] <= req["id"]:
                path.unlink()
        self.st["handled"] = req["id"]
        raise Stop("stopped", "stopped by request")

    def finish(self, how, why):
        texts = [t.strip() for _, t in self.parts if t.strip()]
        self.st.pop("needs", None)
        if texts:
            (self.folder / "answer.md").write_text("\n\n".join(texts) + "\n", encoding="utf-8")
            self.st["answer"] = str(self.folder / "answer.md")
            self.st["last_part"] = texts[-1]
        self.note(f"{how}{': ' + why if why else ''}")
        if how == "finished":
            for p in self.folder.glob("agy.log*"):
                p.unlink()
        self.save(status=how, why=why, ended_at=time.time(), doing={}, running=[])
        write_json(self.folder / "end.json", self.st)  # last: this is what a waiter looks for

    def joins(self, req):
        """A message for the task that runs now. One on other terms has to wait for a turn of its own."""
        same = all(req.get(k) in (None, self.st.get(k)) for k in ("dir", "model", "can", "conv"))
        return same and not req.get("new")

    def pause(self, secs, until=None):
        """Sleep, but hear a stop, and keep messages for later."""
        until = until or time.time() + secs
        while time.time() < until:
            held = False
            for path, req in self.peer.requests():
                if req["kind"] == "stop":
                    self.stop(req)
                if req["kind"] == "ask":
                    held = held or not self.joins(req)
                    if held:
                        continue
                    self.kept.append((_NOW if req.get("now") else "") + req["text"])
                    self.keep_text(req["text"])
                    self.save(handled=req["id"])
                path.unlink()
            self.save(now=False)
            time.sleep(TICK_S)

    def wait_out(self, end):
        """True when the limit is over; False when it is too far off, so the user has to know."""
        try:
            gone = agy.used_up(self.st.get("model"))
        except agy.Broken:
            gone = []
        resets = max([r for _, r in gone if r] or [0])
        if not gone or not resets:
            end.why += " (agy does not say when it is over)" if gone else ""
            return False
        self.st["resets"] = resets
        self.waits += 1
        if resets - time.time() > LIMIT_WAIT_S or self.waits > MAX_WAITS:
            return False
        at = time.strftime("%H:%M", time.localtime(resets))
        self.save(status="waiting-limit", doing={})
        self.notice(f"limit{resets}", f"Gemini's usage limit is used up until {at}; peer goes on by itself after that")
        self.pause(0, until=max(resets + RESET_GRACE_S, time.time() + PAUSE_S))
        return True


class Run:
    """One agy process working on one task."""

    def __init__(self, worker, text):
        self.w, self.st, self.peer, self.text = worker, worker.st, worker.peer, text
        self.agy = None
        self.session = None
        self.no_conv = False  # agy does not have the conversation to go on with
        self.replies = {}
        self.open = set()  # prompts Gemini has not finished
        self.heard = False  # Gemini has thought, done or said something in this run
        self.writing = False  # the last thing it did was write
        self.whole = False  # and the model call that wrote it is over
        self.fresh = False  # it has written since agy's log said that a model call began
        self.broke = False  # that call failed in the middle of the text
        self.sent = [text]  # and the messages that followed while it worked
        self.tools = {}  # running tool calls
        self.calls = {}  # and all that was said about each: an update may name only what changed
        self.past = set()  # ids of finished ones
        self.needs = []  # permission requests and questions waiting for Claude
        self.cancelling = False
        self.after = []  # what was refused: Gemini has to hear it once that has ended its turn
        self.refusals = 0
        self.same = [None, 0]
        self.last_sign = time.monotonic()
        self.trouble_since = None
        self.fatal = ""  # why agy's log says the model call failed for good
        self.stop_reason = ""
        self.pause = 0
        self.ticked = 0
        self.log = agy.Log(worker.folder / "agy.log")
        with contextlib.suppress(OSError):
            os.unlink(self.log.path)

    # starting and ending

    def go(self):
        st = self.st
        if not os.path.isdir(st["dir"]):
            raise Stop("failed", f"its folder is gone: {st['dir']}")
        self.agy = agy.Client(st["dir"], self.log.path, can=st["can"])
        self.call(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {
                    "fs": {"readTextFile": False, "writeTextFile": False},
                    "elicitation": {"form": {}},
                },
                "clientInfo": {"name": "peer", "version": "0"},
            },
        )
        where = {"cwd": st["dir"], "mcpServers": []}
        if st.get("conv"):
            try:
                got = self.call("session/resume", {"sessionId": st["conv"], **where})
            except agy.Refused as e:
                self.no_conv = e.code != -32000 and agy.kind_of(str(e)) == "other"
                raise
            self.session = st["conv"]
        else:
            got = self.call("session/new", where)
            self.session = got["sessionId"]
        models = got.get("models") or {}
        known = [m.get("modelId") for m in models.get("availableModels") or []]
        if st.get("model"):
            if known and st["model"] not in known:
                wrong, st["model"] = st["model"], self.w.old_model
                raise Stop("failed", f"there is no model {wrong!r}. Now available: {', '.join(known)}")
            try:
                self.call("session/set_model", {"sessionId": self.session, "modelId": st["model"]})
            except agy.Refused as e:
                if known:
                    raise
                raise agy.Broken("agy has no connection to Google: it did not even get the list of models") from e
        else:
            st["model"] = models.get("currentModelId")
        mode = "auto" if st["can"] == "all" else "default"
        self.call("session/set_mode", {"sessionId": self.session, "modeId": mode})
        st["conv"] = self.session
        text = self.text
        if st.get("told_can") != st["can"]:
            text = _WHO.format(can=_CAN[st["can"]]) + text
        self.prompt(text)
        self.w.save(status="working")
        self.w.doing("thinking")
        while True:
            while self.open:
                self.step(TICK_S)
            why = self.gave_up()
            if why:
                raise self.trouble(why)
            if not self.after:
                break
            if self.refusals > MAX_REFUSALS:
                raise Stop("failed", f"Gemini was refused {self.refusals} times and does not get on without it")
            text = _REFUSED.format(what=" ".join(self.after))
            self.after.clear()
            self.prompt(text)
        if self.stop_reason == "cancelled":  # peer's own cancel never comes here
            raise Stop("stopped", "somebody else stopped it, in the app or on the phone")
        if self.stop_reason != "end_turn":
            raise Stop("failed", f"cut short: {self.stop_reason}")
        if not any(t.strip() for _, t in self.w.parts):
            raise Stop("failed", "Gemini ended its turn without an answer")

    def close(self):
        if self.agy:
            self.agy.close(self.session)

    def go_on(self, why):
        """What to say in the next run after this one broke off."""
        if not self.heard:
            return "\n\n".join(self.sent).strip()  # it never got to Gemini, or Gemini never began
        if self.broke or (self.writing and self.open and not self.whole):
            self.w.parts[-1:] = []  # Gemini does not remember a text it did not finish, and writes it again
        text = _CONTINUE.format(why=why)
        return text + (_MAYBE_MISSED + "\n\n".join(self.sent[1:]) if self.sent[1:] else "")

    def gave_up(self):
        """Why the turn failed, or "". agy ends a failed turn like a good one: with a message that is only `⚠ reason`."""
        self.look()
        parts = self.w.parts
        if parts and re.fullmatch(r"\s*⚠.*" if self.fatal else WARNING, parts[-1][1], re.S):
            warning = parts.pop()[1].strip(" \n⚠")
            return self.fatal or warning
        return self.fatal

    def trouble(self, why, code=None, retry=False):
        """How a failure ends: cut-off is tried once more, a limit is waited out, the rest is final."""
        with contextlib.suppress(Stop):
            self.look()
        why = " ".join((self.fatal or why).split())[:600]
        kind = agy.kind_of(why)
        if code == -32000 or kind == "signed-out":
            return Stop("signed-out", why)
        if kind == "limit":
            with contextlib.suppress(agy.Broken):
                if not agy.used_up(self.st.get("model")):
                    self.pause = PAUSE_S  # too many requests at once, not a used-up limit
                    return Stop("cut-off", why)
            return Stop("limit", why)
        if kind in ("busy", "network"):
            self.pause = PAUSE_S
        return Stop("cut-off" if retry or kind in ("busy", "network") else "failed", why)

    # the line to agy

    def call(self, method, params, limit=60):
        rid = self.agy.request(method, params)
        end = time.monotonic() + limit
        while rid not in self.replies:
            if time.monotonic() > end:
                raise agy.Broken(f"agy did not answer {method} within {limit}s")
            self.step(TICK_S)
        return self.replies.pop(rid)

    def prompt(self, text):
        self.look()
        self.fatal = ""
        if not self.open:  # what ran is over with its turn, but a sub-agent goes on
            self.tools = {k: t for k, t in self.tools.items() if k.endswith("/sub")}
            self.st["running"] = list(self.tools.values())
        block = [{"type": "text", "text": text}]
        self.open.add(self.agy.request("session/prompt", {"sessionId": self.session, "prompt": block}))
        self.last_sign = time.monotonic()

    def step(self, wait):
        """Take in what agy sent, then look around once per tick."""
        with contextlib.suppress(queue.Empty):
            msg = self.agy.inbox.get(timeout=wait)
            if msg is None:
                raise agy.Broken(self.agy.why_gone())
            self.last_sign = time.monotonic()
            self.st["sign_at"] = time.time()
            self.take(msg)
        if time.monotonic() - self.ticked > TICK_S:
            self.ticked = time.monotonic()
            self.look()
            self.hear()
            self.watch()
            self.w.save(now=False)

    def take(self, msg):
        if "method" in msg:
            params = msg.get("params") or {}
            if msg["method"] == "session/update":
                self.update(params.get("update") or {})
            elif "id" in msg:
                self.asked(msg["id"], msg["method"], params)
        elif msg.get("id") in self.open:
            self.open.discard(msg["id"])
            if "error" in msg:
                raise agy.Refused(msg["error"])
            self.stop_reason = (msg.get("result") or {}).get("stopReason") or "end_turn"
        elif "error" in msg:
            raise agy.Refused(msg["error"])
        else:
            self.replies[msg.get("id")] = msg.get("result") or {}

    def update(self, u):
        kind = u.get("sessionUpdate")
        if kind == "usage_update":  # agy counts at the end of every model call
            self.whole = True
        if kind in ("agent_thought_chunk", "agent_message_chunk", "tool_call"):
            same = self.writing and kind == "agent_message_chunk"  # one more piece of what it was writing
            self.writing, self.whole = kind == "agent_message_chunk", False
            self.trouble_since = None
            if not (self.writing and (u.get("content") or {}).get("text", "").startswith("\n⚠ ")):
                self.heard, self.fatal = True, ""  # it goes on, so what the log said was not about this turn
                self.st.update(reached=True, told_can=self.st["can"])
        if kind == "agent_thought_chunk":
            self.w.doing("thinking", short((u.get("content") or {}).get("text", ""), 160))
            self.w.note(f"thinking: {self.st['doing']['text']}")
        elif kind == "agent_message_chunk":
            text = (u.get("content") or {}).get("text", "")
            parts, mid = self.w.parts, u.get("messageId")
            if parts and same and parts[-1][0] == mid:
                parts[-1][1] += text
            else:
                if self.broke:
                    parts[-1:] = []  # agy tries again by itself, and Gemini writes the whole text anew
                self.broke = False
                parts.append([mid, text])
            self.fresh = True
            self.w.doing("writing its answer")
        elif kind in ("tool_call", "tool_call_update"):
            self.tool(u)

    def tool(self, u):
        tid, status = u.get("toolCallId"), u.get("status")
        if tid in self.past:
            return
        u = self.calls[tid] = {**self.calls.get(tid, {}), **{k: v for k, v in u.items() if v is not None}}
        t = self.tools.get(tid)
        if t is None:
            t = self.tools[tid] = {"what": describe(u, self.st["dir"]), "since": time.time()}
            self.st["running"] = list(self.tools.values())
            self.w.note(t["what"])
            self.w.doing("")
        if status not in ("completed", "failed"):
            return
        del self.tools[tid], self.calls[tid]
        given = u.get("rawInput") or {}
        begun = u.get("name") == "invoke_subagent" or (u.get("name"), given.get("action")) == ("swarm", "add")
        if begun and status == "completed":
            # agy says nothing at all while a sub-agent works, nor when it is done, so it counts until the turn ends
            role = short(given.get("Role") or given.get("name") or "no name", 60)
            self.tools[f"{tid}/sub"] = {"what": f"sub-agent started: {role}", "since": time.time()}
        self.st["running"] = list(self.tools.values())
        self.past.add(tid)
        kind, out = u.get("kind"), str(u.get("rawOutput") or "")
        took = time.time() - t["since"]
        refused = status == "failed" and ("ermission denied" in out or "permission check failed" in out)
        self.w.note(f"  {'refused' if refused else status}{f' after {span(took)}' if took >= 5 else ''}: {t['what']}")
        if refused:
            if t["what"] not in self.st["refused"]:
                self.st["refused"].append(t["what"])
        elif status == "completed":
            names = {"read": "read", "edit": "changed", "delete": "changed", "move": "changed", "execute": "ran"}
            self.st["counts"][names.get(kind, "searched" if kind in ("search", "fetch") else "other")] += 1
            if names.get(kind) == "changed":
                path = path_of(u, self.st["dir"])
                if path and path not in self.st["changed"]:
                    self.st["changed"].append(path)
        call = (u.get("name"), str(u.get("rawInput")), out)
        self.same = [call, self.same[1] + 1] if call == self.same[0] else [call, 1]
        if self.same[1] == SAME_CALLS:
            self.w.notice(
                f"same{tid}", f"Gemini did the same thing {SAME_CALLS} times with the same result: {t['what']}"
            )
        self.w.doing("thinking")

    # permission and questions

    def asked(self, rid, method, params):
        if self.cancelling and method in CANCELLED:
            self.agy.reply(rid, CANCELLED[method])
        elif method == "session/request_permission":
            call = params.get("toolCall") or {}
            call = {**self.calls.get(call.get("toolCallId"), {}), **{k: v for k, v in call.items() if v is not None}}
            verdict = rules.decide(self.st["can"], call, self.st["dir"])
            what = describe(call, self.st["dir"], whole=verdict == "ask")
            if verdict == "allow":
                self.permit(rid, params, True)
            elif verdict == "refuse":
                self.permit(rid, params, False, what, _READ_ONLY)
            else:
                self.need({"id": rid, "kind": "permission", "text": what, "params": params, "method": method})
        elif method == "elicitation/create":
            props = (params.get("requestedSchema") or {}).get("properties") or {}
            ask = {"id": rid, "kind": "question", "text": params.get("message") or "", "fields": fields(props)}
            self.need({**ask, "method": method})
        else:
            self.agy.reply_unknown(rid, method)

    def permit(self, rid, params, yes, what="", why=""):
        kinds = {o.get("kind"): o.get("optionId") for o in params.get("options") or []}
        choice = kinds.get("allow_once" if yes else "reject_once") or kinds.get(
            "allow_always" if yes else "reject_always"
        )
        chosen = {"outcome": "selected", "optionId": choice} if choice else {"outcome": "cancelled"}
        self.agy.reply(rid, {"outcome": chosen})
        if not yes:
            self.refusals += 1
            self.after.append(f"{what}. {why}")
            self.w.note(f"refused: {what}")

    def need(self, need):
        self.needs.append({**need, "since": time.time()})
        self.show_need()

    def show_need(self):
        if self.needs:
            n = self.needs[0]
            self.w.note(f"waiting for an answer: {n['kind']}: {n['text']}")
            self.w.save(
                status="needs-answer", needs={k: n[k] for k in ("id", "kind", "text", "since", "fields") if k in n}
            )
        else:
            self.st.pop("needs", None)
            self.w.save(status="working")
            self.last_sign = time.monotonic()

    def answer(self, req):
        if not self.needs or req.get("need") != self.needs[0]["since"]:
            return  # an answer counts only for what whoever gave it has seen
        n, words = self.needs.pop(0), req.get("words") or []
        if n["kind"] == "permission":
            yes = words[:1] == ["allow"]
            self.permit(n["id"], n["params"], yes, n["text"], " ".join(words[1:]) or "Claude said no.")
        else:
            self.agy.reply(n["id"], fill(n["fields"], words))
        self.w.note(f"answered: {' '.join(words)}")
        self.show_need()

    # once per tick

    def look(self):
        """agy's log: why a model call failed, when it tries again, and whether it gave up."""
        for what, *rest in self.log.news():
            if what == "call":
                self.fresh = False
                continue
            if what == "fatal":
                if "cancel" not in rest[0]:  # our own cancel is logged the same way
                    self.fatal = rest[0]
                continue
            attempt, reason, wait = rest
            if self.fresh and reason.startswith("stream") and not self.tools:  # a sub-agent's calls are logged here too
                self.broke = True
            kind = agy.kind_of(reason)
            self.last_sign = time.monotonic() + wait  # a retry is a sign too, and its answer needs time of its own
            self.trouble_since = self.trouble_since or time.monotonic()
            why = {"network": "the network connection failed", "busy": "Google's server is overloaded"}.get(
                kind, reason
            )
            self.w.doing("retrying", f"{short(why, 200)}, try {attempt}")
            self.st["doing"]["until"] = time.time() + wait
            self.w.note(f"try {attempt} failed: {reason}")
            if kind == "limit":
                with contextlib.suppress(agy.Broken):
                    if agy.used_up(self.st.get("model")):
                        raise Stop("limit", reason)
            if time.monotonic() - self.trouble_since > TROUBLE_S:
                self.w.notice("trouble", f"{short(why, 200)} for over {span(TROUBLE_S)}; agy keeps trying")

    def hear(self):
        """Requests that came in while Gemini works."""
        held = False
        for path, req in self.peer.requests():
            if req["kind"] == "stop":
                with contextlib.suppress(agy.Broken):  # if it does not stop by itself, close() ends it
                    self.cancel()
                self.w.stop(req)
            if req["kind"] == "answer":
                self.answer(req)
                path.unlink()  # only now: whoever answered looks at the state next
            elif req["kind"] == "ask":
                held = held or not self.open or not self.w.joins(req)  # and what comes after it waits too
                if held:
                    continue  # too early, too late or on other terms: a later tick or the next task has it
                text = req["text"]
                if req.get("now"):
                    self.cancel()
                    self.sent = [""]  # what was asked before no longer counts
                    text = _NOW + text
                self.st["handled"] = req["id"]
                self.sent.append(req["text"])
                self.w.keep_text(req["text"], afresh=bool(req.get("now")))
                self.w.note(f"message from Claude{' (now)' if req.get('now') else ''}: {req['text']}")
                self.prompt(text)
                self.w.save(status="needs-answer" if self.needs else "working")
                path.unlink()

    def cancel(self):
        """End Gemini's turn at once. The conversation stays, and Gemini remembers what it had finished."""
        self.after.clear()
        if self.open:
            self.agy.notify("session/cancel", {"sessionId": self.session})
        for n in self.needs:
            self.agy.reply(n["id"], CANCELLED[n["method"]])
        self.needs.clear()
        self.cancelling = True  # what is asked from now on gets the same reply
        self.st.pop("needs", None)
        self.st["status"] = "working"
        end = time.monotonic() + STOP_S
        while self.open:
            if time.monotonic() > end:
                raise agy.Broken("agy did not stop when asked")
            with contextlib.suppress(queue.Empty):
                msg = self.agy.inbox.get(timeout=TICK_S)
                if msg is None:
                    raise agy.Broken(self.agy.why_gone())
                with contextlib.suppress(agy.Refused):  # an error ends the turn as well
                    self.take(msg)
        self.cancelling = False
        self.tools.clear()
        self.st["running"] = []

    def watch(self):
        now = time.monotonic()
        # Each running thing is told once: Claude knows then, and says itself when it wants to look again (--report-every).
        for tid, t in self.tools.items():
            if time.time() - t["since"] > LONG_S and not self.needs and f"waits{tid}" not in self.w.told:
                self.w.notice(f"long{tid}", f"this has been going for over {span(LONG_S)}: {t['what']}", running=True)
        if self.tools and self.writing and not self.needs and now - self.last_sign > WAITS_S:
            # agy keeps a turn open until background commands end, so a server Gemini started would hold it for ever.
            # News also after "going for over": Gemini has said all it had to say, and nothing but this keeps the turn open.
            said = short(self.w.parts[-1][1][-300:], 300) if self.w.parts else ""
            what = ", ".join(t["what"] for t in self.tools.values())
            self.w.notice(
                {f"waits{tid}" for tid in self.tools},
                f"Gemini only waits for this to end: {what}. The last thing it wrote: {said!r}",
                running=True,
            )
        idle = not self.open or self.needs or self.tools
        if not idle and now - self.last_sign > QUIET_S:
            raise Stop("cut-off", f"{NO_SIGN} for {span(now - self.last_sign)} although nothing was running")


def path_of(call, folder):
    where = call.get("locations") or [{}]
    path = where[0].get("path") or (call.get("rawInput") or {}).get("Path") or ""
    return shown_path(path, folder)


def shown_path(path, folder):
    return os.path.relpath(path, folder) if path.startswith(folder.rstrip("/") + "/") else path


def describe(call, folder, whole=False):
    """One line about a tool call. `whole`: as it is, line by line, for whoever has to allow it."""
    kind, given = call.get("kind"), call.get("rawInput") or {}
    title = short(str(call.get("title") or call.get("name") or "a tool"), 200)
    path = path_of(call, folder)
    if whole:  # whoever allows it allows all of them
        path = ", ".join(shown_path(w["path"], folder) for w in call.get("locations") or [] if w.get("path")) or path
    if rules.command_of(call):
        cwd = str(given.get("Cwd") or folder)
        there = os.path.realpath(os.path.join(folder, cwd)) != os.path.realpath(folder)
        command = rules.command_of(call) if whole else short(rules.command_of(call), 200)
        return f"run `{command}`{f' in {cwd}' if there else ''}"
    if given.get("ToolName"):
        with_what = json.dumps(given.get("Arguments") or {}, ensure_ascii=False)
        text = f"use the MCP tool {given.get('ServerName')}/{given['ToolName']} with {with_what}"
        return text if whole else short(text, 200)
    if given.get("Script") or given.get("ScriptPath"):
        text = f"run a workflow script: {given.get('Script') or given['ScriptPath']}"
        return text if whole else short(text, 200)
    if kind in ("read", "edit", "delete", "move") and path:
        return f"{kind} {path}"
    if kind in ("search", "fetch"):
        return f"{kind}: {title}"
    return title


def fields(props):
    """The questions of a form, in order: key, text, options, whether several may be picked, key for a free answer."""
    out = []
    for key, p in props.items():
        if key.endswith("_other") and key[: -len("_other")] in props:
            continue
        several = p.get("type") == "array"
        options = (p.get("items") or {}) if several else p
        listed = (
            options.get("oneOf")
            or options.get("anyOf")
            or [{"const": c, "title": str(c)} for c in options.get("enum", [])]
        )
        out.append(
            {
                "key": key,
                "text": p.get("title") or p.get("description") or key,
                "type": p.get("type"),
                "options": [[o.get("const"), str(o.get("title") or o.get("const"))] for o in listed],
                "several": several,
                "other": f"{key}_other" if f"{key}_other" in props else None,
            }
        )
    return out


def fill(asked, words):
    """The reply to a form: one word per question, an option by its number or text, or a free answer."""
    if words == ["skip"] and not any(t.lower() == "skip" for f in asked[:1] for _, t in f["options"]):
        return {"action": "decline"}
    content = {}
    for f, word in zip(asked, words):
        picks = [word.strip()]
        if f["several"] and not any(t.lower() == picks[0].lower() for _, t in f["options"]):
            picks = [w.strip() for w in word.split(",")]
        found = []
        for w in picks:
            by_text = [c for c, t in f["options"] if t.lower() == w.lower()]
            by_number = [f["options"][int(w) - 1][0]] if w.isdigit() and 0 < int(w) <= len(f["options"]) else []
            found += (by_text or by_number)[:1]
        if f["options"] and len(found) == len(picks):
            content[f["key"]] = found if f["several"] else found[0]
        elif f["other"]:
            content[f["other"]] = word
        elif f["several"]:
            content[f["key"]] = picks
        elif f["type"] == "boolean":
            content[f["key"]] = word.lower() in ("yes", "true", "y", "1")
        elif f["type"] in ("number", "integer") and re.fullmatch(r"-?\d+", word):
            content[f["key"]] = int(word)
        elif f["type"] == "number" and re.fullmatch(r"-?\d+\.\d+", word):
            content[f["key"]] = float(word)
        else:
            content[f["key"]] = word
    return {"action": "accept", "content": content}
