#!/usr/bin/env python3
"""A stand-in for `agy`: the parts of its ACP server that peer uses, with trouble on request.

What a prompt says decides what happens, one step per line:
  [peer] ... (what peer itself says: repeated as the answer, or what the file `on-peer` says is done)
  say TEXT · think TEXT · run CMD · both CMD | CMD · mcp TOOL · edit PATH · ask · sleep S · bg CMD S · sub S · swarm S
  same · partial
  silent S · retry S · late · deaf · sour · freeze · die · vanish (dies with a permission open) · net · busy · limit · odd · end REASON
  half TEXT (and no more of it) · cut [TEXT] (the connection breaks in the middle of it, or before it)
`once STEP` does the step only the first time a prompt with that line comes. FAKE_DIR holds the record of what came in
(log.jsonl), usage.json for `agy usage`, `signed-out` when nobody is signed in,
`offline` without a connection, and `clogged` when agy stops reading once a conversation is open.
"""

import json
import os
import queue
import sys
import threading
import time

HOME = os.environ["FAKE_DIR"]
LOG = next((sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--log-file"), os.devnull)
inbox, waiting, cancelled = queue.Queue(), {}, threading.Event()
open_prompts, count = [], [0]


def record(**what):
    with open(f"{HOME}/log.jsonl", "a") as f:
        f.write(json.dumps(what) + "\n")


def send(**message):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
    sys.stdout.flush()


def update(sort, /, **what):
    send(method="session/update", params={"sessionId": "conv-1", "update": {"sessionUpdate": sort, **what}})


def agy_log(text):
    with open(LOG, "a") as f:
        f.write(f"I1223 10:00:00.000000 1 machine_generate.go:599] {text}\n")


def tool(kind, title, status="completed", out="ok", tid=None, **more):
    count[0] += 1
    tid = tid or f"call_{os.getpid()}_{count[0]}"
    raw = {"CommandLine": title} if kind == "execute" else {"Path": title}
    where = [] if kind == "execute" else [{"path": os.path.abspath(title)}]
    call = {"toolCallId": tid, "name": kind, "kind": kind, "title": title, "rawInput": raw, "locations": where}
    call.update(more)
    return tid, call, {"status": status, "rawOutput": {"output": out}}


def request(method, params):
    """Ask the client something and wait for its answer, like agy does."""
    count[0] += 1
    rid = f"r{count[0]}"
    waiting[rid] = queue.Queue()
    send(id=rid, method=method, params={"sessionId": "conv-1", **params})
    while not cancelled.is_set():
        try:
            return waiting[rid].get(timeout=0.05)
        except queue.Empty:
            pass
    return {}


def permitted(call, end):
    """Do what needs a permission. False when it was refused, which ends the turn."""
    options = [{"optionId": "yes", "kind": "allow_once"}, {"optionId": "no", "kind": "reject_once"}]
    update("tool_call", **call, status="in_progress")
    got = request("session/request_permission", {"toolCall": call, "options": options})
    if (got.get("outcome") or {}).get("optionId") == "yes":
        update("tool_call_update", **call, **end)
        return True
    out = {"output": "permission check failed: user denied permission to run command"}
    update("tool_call_update", **call, status="failed", rawOutput=out)
    return False


def sleep(secs, silent=False):
    end = spoke = time.time() + secs
    while time.time() < end and not cancelled.is_set():
        time.sleep(0.02)
        if not silent and abs(time.time() - spoke) > 0.5:
            spoke = time.time()
            update("agent_thought_chunk", content={"type": "text", "text": "hm"}, messageId="t")


def step(line, n):
    """False when the turn ends here."""
    word, _, rest = line.partition(" ")
    if word == "once":
        mark = f"{HOME}/once-{rest.replace(' ', '-')}"
        if os.path.exists(mark):
            return True
        open(mark, "w").close()
        return step(rest, n)
    if word == "[peer]":
        if os.path.exists(f"{HOME}/on-peer"):
            return all([step(x, n) for x in open(f"{HOME}/on-peer").read().splitlines()])
        return step(f"say heard: {rest}", n)
    if word == "say":
        step(f"half {rest}", n)
        update("usage_update", used=1, size=2)
    elif word == "half":
        update("agent_message_chunk", content={"type": "text", "text": rest}, messageId=f"m{n}")
    elif word == "cut":
        agy_log("URL: https://x/v1internal:streamGenerateContent?alt=sse Trace: 0x1 ResponseID: y")
        time.sleep(0.7)
        if rest:
            step(f"say {rest[: len(rest) // 2]}", f"{n}cut")
        agy_log("Run: attempt 1 failed (stream reading error: unexpected EOF), retrying in 100ms")
        time.sleep(0.7)
        return step(f"say {rest}", n) if rest else True
    elif word == "think":
        update("agent_thought_chunk", content={"type": "text", "text": rest}, messageId=f"m{n}")
    elif word == "sleep":
        sleep(float(rest))
    elif word == "run":
        tid, call, end = tool("execute", rest)
        return permitted(call, end)
    elif word == "both":  # two at the same moment
        calls = [tool("execute", x.strip()) for x in rest.split("|")]
        done = []
        both = [threading.Thread(target=lambda c=c, e=e: done.append(permitted(c, e))) for _, c, e in calls]
        for t in both:
            t.start()
            time.sleep(0.1)
        for t in both:
            t.join()
        return all(done)
    elif word == "mcp":
        given = {"ServerName": "mail", "ToolName": rest, "Arguments": {"to": "a friend"}}
        tid, call, end = tool("execute", f"MCP Tool {rest}", rawInput=given)
        return permitted({**call, "name": "call_mcp_tool"}, end)
    elif word == "edit":
        tid, call, end = tool("edit", rest)
        update("tool_call", **call, status="in_progress")
        if "peer-read" in sys.argv:
            out = {"output": "Permission denied for write_file. Matches user-configured deny rule."}
            update("tool_call_update", **call, status="failed", rawOutput=out)
        else:
            update("tool_call_update", **call, **end)
    elif word == "bg":
        cmd, secs = rest.rsplit(" ", 1)
        tid, call, end = tool("execute", cmd)
        update("tool_call", **call, status="in_progress")
        step("say it runs in the background", f"{n}bg")
        sleep(float(secs), silent=True)
        update("tool_call_update", **call, **end)
    elif word in ("sub", "swarm"):
        given = {"Role": "Checker"} if word == "sub" else {"action": "add", "name": "Checker"}
        tid, call, end = tool("other", f"Run {word}", rawInput=given)
        call["name"] = "invoke_subagent" if word == "sub" else word
        update("tool_call", **call, status="in_progress")
        update("tool_call_update", **call, **end)
        step("say I wait for its report", f"{n}sub")
        sleep(float(rest), silent=True)
    elif word == "retry":  # quiet for S seconds, a failed try in the log, then quiet for that long again
        sleep(float(rest), silent=True)
        agy_log(f"Run: attempt 1 failed (HTTP 503: No capacity), retrying in {rest}s")
        sleep(float(rest) * 2, silent=True)
    elif word == "partial":  # updates that name only what changed
        for name in ("a.txt", "b.txt"):
            tid, call, end = tool("edit", name)
            update("tool_call", **call, status="in_progress")
            update("tool_call_update", toolCallId=tid, title=None, **end)
    elif word == "same":
        for _ in range(6):
            tid, call, end = tool("read", "a.txt")
            update("tool_call", **call, status="in_progress")
            update("tool_call_update", **call, **end)
    elif word == "ask":
        form = {
            "type": "object",
            "properties": {
                "q1": {
                    "title": "Which one?",
                    "oneOf": [{"const": "a", "title": "Red"}, {"const": "b", "title": "Blue"}],
                },
                "q1_other": {"type": "string"},
            },
        }
        got = request("elicitation/create", {"mode": "form", "message": "1 question", "requestedSchema": form})
        update("agent_message_chunk", content={"type": "text", "text": f"got {json.dumps(got)}"}, messageId=f"m{n}")
    elif word == "late":  # asks for a permission after it was cancelled, and waits for the reply
        while not cancelled.is_set():
            time.sleep(0.02)
        cancelled.clear()
        step("run git push late", n)
        cancelled.set()
    elif word == "silent":
        sleep(float(rest), silent=True)
    elif word == "sour":  # answers a cancel with an error
        while not cancelled.is_set():
            time.sleep(0.02)
        cancelled.clear()
        for rid in open_prompts:
            send(id=rid, error={"code": -32800, "message": "Request cancelled"})
        open_prompts.clear()
        return False
    elif word == "deaf":
        while True:
            time.sleep(1)
    elif word == "end":
        reason.append(rest)
        return False
    elif word == "freeze":
        while not cancelled.is_set():
            time.sleep(0.05)
    elif word == "vanish":
        threading.Thread(target=step, args=("run git push", n), daemon=True).start()
        time.sleep(3)
        return step("die", n)
    elif word == "die":
        sys.stderr.write("panic: something broke\n")
        sys.stderr.flush()
        os._exit(2)
    elif word in ("net", "busy", "limit", "odd"):
        why = {
            "net": 'request failed: Post "https://x": unexpected EOF',
            "busy": "HTTP 503 Service Unavailable: No capacity available for model x on the server",
            "limit": "HTTP 429 RESOURCE_EXHAUSTED: You have exhausted your quota on this model.",
            "odd": "HTTP 400 Bad Request: this cannot work",
        }[word]
        agy_log(f"Run: attempt 1 failed ({why}), retrying in 200ms")
        time.sleep(0.3)
        agy_log(f"agent executor error: generating and executing: {why}")
        update("agent_message_chunk", content={"type": "text", "text": "\n⚠ It did not work.\n"}, messageId=f"m{n}")
        return False
    return not cancelled.is_set()


def turn(text):
    n = 0
    lines = [text]
    while lines:
        for line in lines.pop(0).splitlines():
            n += 1
            for waiting_text in list(more):  # what came in while working is read between steps
                more.remove(waiting_text)
                lines.append(waiting_text)
            if not step(line.strip(), f"{os.getpid()}-{time.time_ns()}"):
                lines.clear()
                break
        lines += more
        more.clear()
    why = "cancelled" if cancelled.is_set() else (reason.pop() if reason else "end_turn")
    cancelled.clear()
    done, open_prompts[:] = list(open_prompts), []
    for rid in done:
        send(id=rid, result={"stopReason": why})


more, reason = [], []


def serve():
    busy = None
    for line in sys.stdin:
        m = json.loads(line)
        method, params = m.get("method"), m.get("params") or {}
        record(
            method=method,
            params=params,
            id=m.get("id"),
            result=m.get("result"),
            argv=sys.argv[1:],
            herdr=any(k[:6] == "HERDR_" for k in os.environ),
        )
        if method is None:
            waiting[m["id"]].put(m.get("result") or {})
        elif method == "session/cancel":
            if open_prompts:
                cancelled.set()
        elif method == "session/prompt":
            text = params["prompt"][0]["text"]
            running = busy and busy.is_alive() and open_prompts
            open_prompts.append(m["id"])
            if running:
                more.append(text)
            else:
                if busy:
                    busy.join()
                busy = threading.Thread(target=turn, args=(text,), daemon=True)
                busy.start()
        elif method == "session/new" and os.path.exists(f"{HOME}/slow-start"):
            pass  # never answers
        elif method in ("session/new", "session/resume"):
            if os.path.exists(f"{HOME}/signed-out"):
                send(id=m["id"], error={"code": -32000, "message": "authentication required. Run 'agy' to log in."})
            elif params.get("sessionId") == "gone":
                send(id=m["id"], error={"code": -32602, "message": "session not found"})
            else:
                models = {"currentModelId": "fast", "availableModels": [{"modelId": "fast"}, {"modelId": "deep"}]}
                if os.path.exists(f"{HOME}/offline"):
                    models = {}
                send(id=m["id"], result={"sessionId": params.get("sessionId") or "conv-1", "models": models})
        elif method == "session/set_model" and os.path.exists(f"{HOME}/offline"):
            send(id=m["id"], error={"code": -32602, "message": f"Unknown model ID: {params['modelId']}"})
        elif method == "session/list":
            chat = {"sessionId": "conv-9", "title": "From the phone", "updatedAt": "2026-12-23T01:00:00Z", "cwd": HOME}
            send(id=m["id"], result={"sessions": [chat]})
        else:
            send(id=m["id"], result={})
            if method == "session/set_mode" and os.path.exists(f"{HOME}/clogged"):
                time.sleep(600)


if sys.argv[1:2] == ["usage"]:
    print(open(f"{HOME}/usage.json").read())
elif sys.argv[1:2] == ["models"]:
    print("fast\ndeep")
else:
    serve()
