"""How a peer looks from outside: one line while it works, and what to do next when it needs something or ends."""

from __future__ import annotations

import shlex
import time

PRINT_MAX = 6000
FRESH_S = 15


def short(text, limit):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def ends(text, limit, where=""):
    """The beginning and the end of a long text."""
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n\n[... {len(text) - limit} characters left out{where} ...]\n\n{text[-half:]}"


def span(seconds):
    s = int(max(0, seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    if s < 86400:
        return f"{s // 3600}h{s % 3600 // 60:02d}m"
    return f"{s // 86400}d{s % 86400 // 3600}h"


def clock(at):
    fmt = "%H:%M" if at - time.time() < 20 * 3600 else "%b %d %H:%M"
    return time.strftime(fmt, time.localtime(at))


def counts(st):
    c = st.get("counts") or {}
    words = (
        ("read", "read {}"),
        ("searched", "searched {}"),
        ("changed", "changed {}"),
        ("ran", "ran {}"),
        ("other", "other tools {}"),
    )
    return ", ".join(w.format(c[k]) for k, w in words if c.get(k))


def doing(st):
    d, running, now = st.get("doing") or {}, st.get("running") or [], time.time()
    bits = [f"{r['what']} ({span(now - r['since'])})" for r in running[:3]]
    if len(running) > 3:
        bits.append(f"{len(running) - 3} more")
    # while something runs, what it last thought or wrote matters only when it is fresh
    if d.get("kind") and (not running or d["kind"] == "retrying" or now - d["since"] < FRESH_S):
        since = f" ({span(now - d['since'])})" if now - d["since"] >= 5 else ""
        if d.get("until"):
            since = f", next in {span(d['until'] - now)}" if d["until"] > now else ", trying now"
        bits.append(d["kind"] + (f": {d['text']}" if d.get("text") else "") + since)
    return " + ".join(bits)


def line(peer):
    """The state of a peer in one line."""
    alive = peer.alive()  # before the state: a worker writes its last state before it lets go
    st = peer.state()
    if not st:
        return f"{peer.name}: nothing yet"
    how, now = st.get("status"), time.time()
    if alive:
        bits = [f"{how} {span(now - st.get('started_at', now))}"]
        if how == "needs-answer":
            bits[0] = f"WAITING FOR AN ANSWER {span(now - st['needs']['since'])}: {short(need_text(st['needs']), 300)}"
        elif how == "waiting-limit":
            bits[0] = f"waiting for the usage limit to end at {clock(st.get('resets', now))}"
        else:
            bits.append(doing(st))
            quiet = now - st.get("sign_at", now)
            bits.append(f"last sign {span(quiet)} ago" if quiet >= FRESH_S else "")
        bits.append(counts(st))
    elif how in ("finished", "stopped", "failed", "stuck", "limit", "signed-out"):
        bits = [f"{how} {span(now - st.get('ended_at', now))} ago", st.get("why", "")]
        if peer.shown().get("ended") != st.get("turn"):
            bits.append("NOT READ YET")
    else:
        bits = [f"LOST while {how}: its worker is gone (reboot or kill)"]
    return f"{peer.name}: " + " · ".join(b for b in [*bits, st.get("dir", "")] if b)


def need_text(need):
    if need["kind"] == "permission":
        return f"may Gemini {need['text']}?"
    out = []
    for i, f in enumerate(need.get("fields") or [], 1):
        options = "  ".join(f"{n}) {t}" for n, (_, t) in enumerate(f["options"], 1))
        number = f"Q{i}. " if len(need["fields"]) > 1 else ""
        several = " (several allowed: 1, 2)" if f["several"] else ""
        out.append(f"{number}{f['text']}{'  ' + options if options else ''}{several}")
    return " / ".join(out) or need["text"]


def reports(every):
    """The option that goes with a printed command, so that the reports that were asked for go on."""
    return f" --report-every {every:g}" if every else ""


def how_to_answer(name, need, every=None):
    more = reports(every)
    if need["kind"] == "permission":
        return (
            f'peer answer {name}{more} allow   or   peer answer {name}{more} deny "why, and what to do instead"\n'
            "Allow it when the user's request covers it; otherwise ask the user. Gemini waits."
        )
    each = " (one answer per question, in order)" if len(need.get("fields") or []) > 1 else ""
    return f'peer answer {name}{more} "<number, option or your own words>"{each}   or   peer answer {name}{more} skip'


def take_up(peer, st):
    """(what is left of a task that broke off, how to go on with it)"""
    if st.get("reached"):
        return "The conversation is kept", f'peer ask {peer.name} "continue"'
    text = shlex.quote(str(peer.turn_folder(st.get("turn", 0)) / "prompt.md"))
    return "Gemini never began, so send the request again", f"peer ask {peer.name} - < {text}"


def ended(peer, st):
    """(text, exit code) for a peer that has ended."""
    name, how, why = peer.name, st["status"], st.get("why", "")
    took = span(st.get("ended_at", 0) - st.get("started_at", 0))
    head = [f"[peer] {name}: {how} after {took} (turn {st.get('turn')}, {st.get('model') or 'default model'})"]
    if counts(st):
        head[0] += f": {counts(st)}"
    if why:
        head.append(f"[peer] {why}")
    if st.get("changed"):
        if st.get("can") == "read":
            head.append("[peer] WARNING: this was a read-only task, yet files were changed. Check them.")
        head.append(f"[peer] changed: {', '.join(st['changed'][:30])}")
    if st.get("refused"):
        head.append(f"[peer] refused: {'; '.join(st['refused'][:10])}")
    body = ""
    if st.get("answer"):
        try:
            with open(st["answer"], encoding="utf-8") as f:
                body = f.read().strip()
        except OSError:
            body = st.get("last_part", "")
        if len(body) > PRINT_MAX:
            last = st.get("last_part", "")
            before = len(body[: len(body) - len(last)].rstrip())
            shown = [ends(last, PRINT_MAX), f"[peer] full answer ({len(body)} characters): {st['answer']}"]
            if before:
                shown.insert(0, f"[peer] Only its last message is shown: {before} characters before it are left out.")
            body = "\n\n".join(shown)
    kept, again = take_up(peer, st)
    over = f"It is over at {clock(st['resets'])}. " if st.get("resets") else ""
    what_next = {
        "failed": f"[peer] {kept}: {again}",
        "stuck": f"[peer] Tried twice. {kept}: {again}",
        "signed-out": "[peer] Only the user can fix this: run `agy` in a terminal and sign in. Then: " + again,
        "limit": f"[peer] Tell the user. {over}Then: {again}",
    }.get(how, "")
    text = "\n".join(head) + (f"\n\n{body}" if body else "") + (f"\n\n{what_next}" if what_next else "")
    return text, {"finished": 0, "stopped": 0, "limit": 3, "signed-out": 3}.get(how, 1)
