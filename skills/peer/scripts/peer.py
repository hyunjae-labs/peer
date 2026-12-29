#!/usr/bin/env python3
"""Hand work to Gemini (Google Antigravity CLI, `agy`) and always know what it is doing.

  peer ask NAME "text" | -   give it work, or a message while it works (read after its current step), then wait
        [--dir D] [--model M] [--can read|edit|all] [--new | --conv ID] [--now] [--report-every S]
  peer answer NAME allow | deny ["why"] | "an answer to its question" | skip   [--report-every S]
  peer wait NAME [--report-every S]      wait again (after a report, or when the first wait was killed)
  peer status [NAME]                     what each one is doing right now
  peer log NAME [-f]                     everything it did, with times
  peer stop NAME                         stop it; the conversation stays
  peer chats [N] · peer models · peer usage

Exit codes of ask, answer and wait: 0 it ended with an answer (or was stopped, or the message was delivered to a peer
that another command waits for), 1 it failed, 2 still working (a report), 3 it needs you: a permission, a question,
a sign-in or a used-up limit.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from peer_lib import agy, rules, store, view  # noqa: E402

POLL_S = 0.5
START_S = float(os.environ.get("PEER_START_S") or 3)


def start_worker(peer):
    peer.make()
    with open(peer.dir / "worker.log", "a") as log:
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "_work", peer.name],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            cwd="/",
            start_new_session=True,
        )


def cmd_work(a):
    from peer_lib.worker import Worker

    peer = store.Peer(a.name)
    with peer.lock() as mine:
        if mine:
            Worker(peer).run()


def turn_of(peer, st, want):
    """The turn that took this request: usually the newest, but a waiter may look late."""
    turn = st["turn"]
    while want and turn > 1 and peer.ended_turn(turn - 1).get("handled", 0) >= want:
        turn -= 1
    return turn


def follow(peer, want=0, every=None, turn=None):
    """Wait until there is something to say, say it, and return the exit code. `want`: the request this is about."""
    began, started, tries, missing = time.monotonic(), -9.0, 0, 0
    with peer.waiter() as mine:
        while True:
            mine.touch()
            alive, waiting = peer.alive(), peer.requests()
            st = peer.state()  # after `alive`: a worker writes its last state before it lets go
            taken = st and st.get("handled", 0) >= want
            if taken:
                turn = turn or turn_of(peer, st, want)
                end = peer.ended_turn(turn)  # its own file: the next turn may have begun already
                if end:
                    text, code = view.ended(peer, end)
                    print(text)
                    peer.mark_shown(ended=turn)
                    return code
            soon = peer.pending(want) and time.monotonic() - began < 3  # this message may change what it needs
            if alive and st.get("status") == "needs-answer" and not soon:
                return show_need(peer, st["needs"], every)  # whatever this one waits for, nothing goes on without it
            notice = st.get("notice")
            if taken and notice and alive and notice["id"] > peer.shown().get("notice", 0):
                peer.mark_shown(notice=notice["id"])
                print(f"[peer] {notice['text']}")
                if notice.get("running") and not every:
                    print("You are told this once. If it may never end, add --report-every 1800 to look again later.")
                return still_working(peer, every)
            if every and alive and time.monotonic() - began > every:
                return still_working(peer, every)
            if alive:
                missing = 0
            elif waiting:
                if time.monotonic() - started > START_S:
                    if tries == 3:
                        for path, _ in waiting:
                            path.unlink()
                        why = (peer.dir / "worker.log").read_text(errors="replace").strip().splitlines()[-1:]
                        print(f"[peer] its worker does not start: {' '.join(why)}")
                        return 1
                    started, tries = time.monotonic(), tries + 1
                    start_worker(peer)
            else:
                missing += 1
                if missing > 6:
                    if not st:
                        print(f"[peer] there is no peer called {peer.name!r}")
                    else:
                        print(f"[peer] {view.line(peer)}")
                        print(": ".join(view.take_up(peer, st)))
                    return 1
            time.sleep(POLL_S)


def show_need(peer, need, every):
    peer.mark_shown(need=need["since"])
    text = view.ends(view.need_text(need), view.PRINT_MAX, f"; all of it is in {peer.dir / 'state.json'}")
    print(f"[peer] {peer.name} waits: {text}")
    print(view.how_to_answer(peer.name, need, every))
    return 3


def still_working(peer, every):
    print(f"[peer] {view.line(peer)}")
    print(f"It goes on. Wait again (in the background): peer wait {peer.name}{view.reports(every)}")
    return 2


def follow_or_leave(peer, want, every, turn):
    """One waiter per turn is enough: a second one would only wake Claude twice for the same thing."""
    if peer.has_waiter() and peer.alive():
        end = time.monotonic() + 15
        while time.monotonic() < end and peer.alive():
            st = peer.state()
            if st.get("handled", 0) >= want and not peer.pending(want):
                if st.get("turn") != turn or not peer.has_waiter():
                    break  # it had just ended, so nobody waits for what this began
                print("[peer] delivered. The command that already waits for this peer reports what happens next.")
                return 0
            time.sleep(0.2)
    return follow(peer, want, every)


def cmd_ask(a):
    peer, st = store.Peer(a.name), store.Peer(a.name).state()
    text = sys.stdin.read() if a.text == "-" else a.text
    if not text.strip():
        raise SystemExit("[peer] the text is empty")
    folder = os.path.realpath(os.path.expanduser(a.dir)) if a.dir else None
    if folder and not os.path.isdir(folder):
        raise SystemExit(f"[peer] no such folder: {folder}")
    working = peer.alive() and st.get("status") in store.WORKING
    if working and (a.new or a.conv or a.model or a.can or (folder and folder != st.get("dir"))):
        raise SystemExit(
            f"[peer] {view.line(peer)}\nIt is working: only the text can be sent now. Stop it first to change the rest."
        )
    if a.conv and not folder:
        theirs = next((s.get("cwd") for s in chats() if s["sessionId"] == a.conv), None)
        folder = os.path.realpath(theirs) if theirs and os.path.isdir(theirs) else None
    here = os.path.realpath(os.getcwd())
    if st and not (folder or working or a.new) and not _same_place(here, st.get("dir", here)):
        raise SystemExit(
            f"[peer] {a.name!r} belongs to {st['dir']}. Use another name here, or --dir {st['dir']} to go on with that one."
        )
    new = a.new or bool(folder and st and folder != st.get("dir") and not a.conv)
    want = peer.put(
        "ask",
        text=text,
        dir=folder or (None if a.new else st.get("dir")) or here,
        model=a.model,
        can=a.can or (None if st.get("can") else "read"),
        conv=a.conv,
        new=new,
        now=a.now,
    )
    if not working:
        if st.get("conv") and not new and not a.conv:
            print(
                f"[peer] going on with the conversation of {a.name!r} (turn {st.get('turn', 0) + 1}); --new starts afresh",
                flush=True,
            )
        return follow(peer, want, a.report_every)
    if st.get("status") == "waiting-limit":
        end = time.monotonic() + 15
        while peer.pending(want) and time.monotonic() < end:
            time.sleep(0.1)
        return still_working(peer, a.report_every)  # it reads this when the limit is over, which can take hours
    return follow_or_leave(peer, want, a.report_every, st.get("turn"))


def _same_place(here, there):
    return here == there or here.startswith(there + "/") or there.startswith(here + "/")


def cmd_answer(a):
    peer = store.Peer(a.name)
    st = peer.state()
    if not peer.alive() or st.get("status") != "needs-answer":
        raise SystemExit(f"[peer] it is not waiting for an answer. {view.line(peer)}")
    need = st["needs"]
    if need["since"] > peer.shown().get("need", 0):
        print("[peer] Your answer was not used: this was not shown to you yet.")
        return show_need(peer, need, a.report_every)
    how = view.how_to_answer(a.name, need, a.report_every)
    if need["kind"] == "permission" and a.words[0] not in ("allow", "deny"):
        raise SystemExit(f"[peer] it asks for permission.\n{how}")
    asked = len(need.get("fields") or [])
    if asked and a.words != ["skip"] and len(a.words) != asked:
        raise SystemExit(f"[peer] {asked} answer(s) needed, each in quotes, not {len(a.words)}.\n{how}")
    want = peer.put("answer", words=a.words, need=need["since"])
    end = time.monotonic() + 15
    while peer.pending(want) and time.monotonic() < end:
        time.sleep(0.1)
    code = follow(peer, 0, a.report_every, st["turn"])
    # the command that waited for a later message ended when this question came up
    if code < 2 and not peer.has_waiter() and (peer.requests() or peer.state().get("turn") != st["turn"]):
        again = f"peer wait {peer.name}{view.reports(a.report_every)}"
        print(f"[peer] It goes on with another message. Wait for that (in the background): {again}")
    return code


def cmd_wait(a):
    peer = store.Peer(a.name)
    end = time.monotonic() + 3  # the command that makes it may have been started at the same moment
    while not peer.dir.is_dir():
        if time.monotonic() > end:
            print(f"[peer] there is no peer called {a.name!r}")
            return 1
        time.sleep(0.1)
    st = peer.state()
    if peer.alive() and st.get("status") in store.WORKING:
        return follow(peer, 0, a.report_every, st["turn"])
    # a request nobody has taken yet is what this is about, not the turn that ended before it
    want = max([r["id"] for _, r in peer.requests() if r["kind"] == "ask"], default=0)
    return follow(peer, want, a.report_every)


def cmd_status(a):
    peers = [store.Peer(a.name)] if a.name else store.all_peers()
    for p in peers if a.name else [p for i, p in enumerate(peers) if i < 10 or p.alive()]:
        print(view.line(p))
    if not peers:
        print("no peers yet")


def cmd_log(a):
    peer = store.Peer(a.name)
    path = peer.turn_folder(peer.state().get("turn", 0)) / "activity.log"
    if not path.exists():
        raise SystemExit(f"[peer] {view.line(peer)}")
    with open(path, encoding="utf-8") as f, contextlib.suppress(KeyboardInterrupt):
        while True:
            print(f.read(), end="", flush=True)
            if not a.follow or not peer.alive():
                break
            time.sleep(POLL_S)
    print(view.line(peer))


def cmd_stop(a):
    peer = store.Peer(a.name)
    if not peer.alive():
        for path, _ in peer.requests():
            path.unlink()
        print(f"[peer] nothing to stop. {view.line(peer)}")
        return
    peer.put("stop")
    end = time.monotonic() + 25
    while peer.alive() and time.monotonic() < end:
        time.sleep(0.2)
    print(f"[peer] {view.line(peer)}")
    if peer.alive() and peer.state().get("status") in store.WORKING:
        print(f"[peer] It has not stopped yet; it is still told to. Look again: peer status {a.name}")
        return 1


def chats():
    """The conversations Antigravity knows, newest first."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        line = agy.Client(tmp, os.path.join(tmp, "agy.log"))
        try:
            line.ask("initialize", {"protocolVersion": 1, "clientCapabilities": {}})
            found = line.ask("session/list", {}).get("sessions") or []
        finally:
            line.close()
    return sorted(found, key=lambda s: s.get("updatedAt") or "", reverse=True)


def cmd_chats(a):
    for s in chats()[: a.n]:
        print(
            f"{s['sessionId']}  {(s.get('updatedAt') or '')[:16]}Z  {view.short(s.get('title') or '', 50)!r}  {s.get('cwd') or ''}"
        )


def cmd_models(a):
    return subprocess.run([agy.find(), "models"], stdin=subprocess.DEVNULL, env=agy.environment()).returncode


def cmd_usage(a):
    for r in agy.usage():
        full = f", full again {view.clock(r['resets'])}" if r["resets"] else ""
        print(f"{r['group']}: {r['left']:.0%} left of the {r['window']} limit{full}")


def main():
    ap = argparse.ArgumentParser(prog="peer", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="command")

    def command(name, run, *args):
        p = sub.add_parser(name)
        for flags, options in args:
            p.add_argument(*flags, **options)
        p.set_defaults(run=run)
        return p

    name = (["name"], {})
    every = (
        ["--report-every"],
        {"type": float, "metavar": "S", "help": "also come back after S seconds with a report (exit code 2)"},
    )
    ask = command("ask", cmd_ask, name, (["text"], {"help": "the text, or - to read it from standard input"}), every)
    ask.add_argument(
        "--dir",
        help="folder Gemini works in (default: this one; a peer keeps its folder, and another one starts a new conversation)",
    )
    ask.add_argument("--model", help="a model id from `peer models` (a peer keeps its model)")
    ask.add_argument("--can", choices=rules.LEVELS, help="read (default), edit, or all without asking")
    which = ask.add_mutually_exclusive_group()
    which.add_argument("--new", action="store_true", help="a new conversation under this name")
    which.add_argument("--conv", metavar="ID", help="go on with this conversation (`peer chats`)")
    ask.add_argument("--now", action="store_true", help="stop what it does and read this first")
    command("answer", cmd_answer, name, (["words"], {"nargs": "+"}), every)
    command("wait", cmd_wait, name, every)
    command("status", cmd_status, (["name"], {"nargs": "?"}))
    command("log", cmd_log, name, (["-f", "--follow"], {"action": "store_true"}))
    command("stop", cmd_stop, name)
    command("chats", cmd_chats, (["n"], {"nargs": "?", "type": int, "default": 10}))
    command("models", cmd_models)
    command("usage", cmd_usage)
    command("_work", cmd_work, name)
    a = ap.parse_args()
    try:
        sys.exit(a.run(a) or 0)
    except (agy.Broken, agy.Refused) as e:
        sys.exit(f"[peer] {e}")
    except KeyboardInterrupt:
        sys.exit("\n[peer] No longer waiting. Gemini goes on: peer status")


if __name__ == "__main__":
    main()
