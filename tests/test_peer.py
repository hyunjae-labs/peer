"""peer as Claude uses it: the real command line and worker against a fake agy."""

import json
import os
import signal
import subprocess
import time

import pytest


def test_an_answer_comes_back_and_the_conversation_goes_on(box):
    code, out = box.run("ask", "p", "think hm\nsay all good", "--model", "deep")
    assert code == 0 and "finished" in out and out.rstrip().endswith("all good")
    first = box.prompts()[0]
    assert first.startswith("[Sent by Claude Code") and "only read" in first
    assert box.argv()[-2:] == ["--cli_dir_name", "peer-read"]
    rules = json.loads((box.data / "peer-read" / "settings.json").read_text())["permissions"]
    assert rules == {"ask": ["command(*)", "mcp(*)"], "deny": ["write_file(*)"]}

    code, out = box.run("ask", "p", "say more")
    assert code == 0 and "going on with the conversation" in out and "more" in out
    assert box.prompts()[1] == "say more"  # no second introduction
    assert box.got("session/resume")[0]["sessionId"] == "conv-1"
    assert [m["modelId"] for m in box.got("session/set_model")] == ["deep", "deep"]
    assert not json.loads((box.fake / "log.jsonl").read_text().splitlines()[0])["herdr"]


def test_settings_of_the_user_are_kept(box):
    mine = {"theme": "x", "permissions": {"allow": ["command(*)"], "deny": ["read_file(/secret)"]}}
    (box.data / "settings.json").write_text(json.dumps(mine))
    box.run("ask", "p", "say x", "--can", "edit")
    got = json.loads((box.data / "peer-edit" / "settings.json").read_text())
    assert got["theme"] == "x" and got["permissions"]["deny"] == ["read_file(/secret)"]
    assert got["permissions"]["ask"] == ["command(*)", "mcp(*)"]
    assert json.loads((box.data / "settings.json").read_text()) == mine


def test_read_only_refuses_by_itself_and_still_gets_an_answer(box):
    code, out = box.run("ask", "p", "edit a.txt\nrun ls\nrun touch x\nsay never reached")
    assert code == 0 and "heard: Refused" in out and "never reached" not in out
    assert "refused: edit a.txt; run `touch x`" in out
    told = box.prompts()[1]
    assert told.startswith("[peer] Refused: run `touch x`. This task is read-only.")


def test_permission_goes_to_claude_and_waits(box):
    code, out = box.run("ask", "p", "run npm test\nrun git push\nsay pushed", "--can", "edit")
    assert code == 3 and "may Gemini run `git push`?" in out
    assert "WAITING FOR AN ANSWER" in box.run("status", "p")[1]
    assert box.run("answer", "p", "maybe")[0] == 1
    code, out = box.run("answer", "p", "allow")
    assert code == 0 and "pushed" in out and "ran 2" in out


def test_the_reports_go_on_after_a_permission(box):
    code, out = box.run("ask", "p", "run git push\nsleep 5\nask", "--can", "edit", "--report-every", "900")
    assert code == 3 and "peer answer p --report-every 900 allow   or   peer answer p --report-every 900 deny" in out
    code, out = box.run("answer", "p", "--report-every", "1", "allow")  # the option works there as it is printed
    assert code == 2 and out.rstrip().endswith("peer wait p --report-every 1")
    code, out = box.run("wait", "p", "--report-every", "900")
    assert code == 3 and out.rstrip().endswith("peer answer p --report-every 900 skip")
    box.run("stop", "p")


def test_a_refusal_with_a_reason_reaches_gemini(box):
    box.run("ask", "p", "run git push\nsay pushed", "--can", "edit")
    box.run("answer", "p", "deny", "look first")
    assert box.prompts()[1].startswith("[peer] Refused: run `git push`. look first ")


def test_a_risky_command_is_shown_whole(box):
    command = f"echo {'x' * 900} && git push --force"
    code, out = box.run("ask", "p", f"run {command}", "--can", "edit")
    assert code == 3 and command in out
    assert len(box.run("status", "p")[1]) < 600
    box.run("stop", "p")


def test_an_mcp_tool_goes_to_claude(box):
    code, out = box.run("ask", "p", "mcp send\nsay sent", "--can", "edit")
    assert code == 3 and 'use the MCP tool mail/send with {"to": "a friend"}' in out
    code, out = box.run("answer", "p", "allow")
    assert code == 0 and "sent" in out


def test_an_answer_counts_only_for_what_was_shown(box):
    code, out = box.run("ask", "p", "both git push | sudo reboot\nsay done", "--can", "edit")
    assert code == 3 and "git push" in out and "sudo" not in out
    code, out = box.run("answer", "p", "allow")
    assert code == 3 and "sudo reboot" in out and "git push" not in out
    (box.home / "p" / "shown.json").unlink()  # as if the command that showed it had been killed before
    code, out = box.run("answer", "p", "allow")
    assert code == 3 and "not used" in out and "sudo reboot" in out
    code, out = box.run("answer", "p", "allow")
    assert code == 0 and "done" in out


def test_two_refusals_at_once_are_both_told(box):
    code, out = box.run("ask", "p", "both touch a | touch b")
    assert code == 0 and "run `touch a`. This task" in box.prompts()[1] and "run `touch b`. This" in box.prompts()[1]


def test_gemini_that_does_not_get_on_without_a_refused_command(box):
    (box.fake / "on-peer").write_text("run git push")
    code, out = box.run("ask", "p", "say looking\nrun git push")
    assert code == 1 and "refused 11 times" in out and len(box.prompts()) == 11


def test_everything_passes_at_all(box):
    code, out = box.run("ask", "p", "run git push\nsay pushed", "--can", "all")
    assert code == 0 and "pushed" in out
    assert "--cli_dir_name" not in box.argv()
    assert box.got("session/set_mode")[0]["modeId"] == "auto"


def test_a_question_and_its_answer(box):
    code, out = box.run("ask", "p", "ask")
    assert code == 3 and "Which one?  1) Red  2) Blue" in out
    code, out = box.run("answer", "p", "blue")
    assert code == 0 and '{"action": "accept", "content": {"q1": "b"}}' in out


def test_one_answer_for_each_question(box):
    box.run("ask", "p", "ask\nsay thanks")
    code, out = box.run("answer", "p", "I", "like", "red")
    assert code == 1 and "1 answer(s) needed" in out
    assert box.run("answer", "p", "I like red")[0] == 0


def test_a_message_while_it_works(box):
    first = box.start("ask", "p", "say one\nsleep 2\nsay two")
    box.until(lambda: box.state().get("status") == "working" and len(box.prompts()) == 1)
    code, out = box.run("ask", "p", "say three")
    assert code == 0 and "delivered" in out
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 0 and [w for w in out.split() if w in ("one", "two", "three")] == ["one", "two", "three"]
    assert box.state()["turn"] == 1


def test_now_stops_the_work_first(box):
    first = box.start("ask", "p", "sleep 20\nsay old")
    box.until(lambda: box.state().get("status") == "working" and len(box.prompts()) == 1)
    box.run("ask", "p", "say new", "--now")
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 0 and "new" in out and "old" not in out
    assert box.got("session/cancel")
    assert box.prompts()[1].startswith("[peer] Claude stopped what you were doing.")


def test_now_while_it_waits_for_a_permission(box):
    assert box.run("ask", "p", "run git push\nsay old", "--can", "edit")[0] == 3
    code, out = box.run("ask", "p", "say never mind", "--now")
    assert code == 0 and "never mind" in out and "old" not in out


def test_a_message_that_comes_just_after_the_end_is_not_lost(box):
    """Both answers are shown, each by the command that asked, even when the second turn starts at once."""
    first = box.start("ask", "p", "sleep 0.5\nsay one")
    box.until(lambda: box.state().get("status") == "working")
    first.send_signal(signal.SIGSTOP)
    box.until(lambda: box.state().get("status") == "finished")
    code, out = box.run("ask", "p", "run git push\nsay two", "--can", "edit")
    assert code == 3 and "git push" in out and "one" not in out
    first.send_signal(signal.SIGCONT)
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 0 and "one" in out and "git push" not in out
    code, out = box.run("answer", "p", "allow")
    assert code == 0 and "two" in out and "one" not in out
    assert "NOT READ YET" not in box.run("status", "p")[1]


@pytest.mark.parametrize("more", [[], ["--report-every", "900"]])
def test_a_message_on_other_terms_waits_for_its_own_turn(box, more):
    """Two commands at the same moment: the second one's terms must not be dropped, nor may it hold up the first."""
    first = box.start("ask", "p", "sleep 1\nrun git push\nsay one", "--can", "edit")
    box.until(lambda: box.state().get("status") == "working")
    box.put("say two", can="read")
    box.put("say three")
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 3 and "git push" in out
    began = time.monotonic()
    code, out = box.run("answer", "p", "allow", *more)
    assert code == 0 and "one" in out and "two" not in out and "three" not in out and time.monotonic() - began < 8
    again = " ".join(["peer wait p", *more])
    assert out.rstrip().endswith(f"It goes on with another message. Wait for that (in the background): {again}")
    box.until(lambda: len(box.prompts()) == 3 and box.state().get("status") == "finished")
    assert box.state()["can"] == "read"
    assert [p.splitlines()[-1] for p in box.prompts()] == ["say one", "say two", "say three"]


def test_whoever_waits_hears_of_a_permission(box):
    """Even one that waits for a message Gemini has not taken yet: nothing goes on without the answer."""
    first = box.start("ask", "p", "sleep 1\nrun git push\nsay one", "--can", "edit")
    box.until(lambda: box.state().get("status") == "working")
    first.kill()
    box.put("say two", can="read")
    code, out = box.run("wait", "p")
    assert code == 3 and "git push" in out
    box.run("stop", "p")


def test_wait_is_about_what_runs_now(box):
    first = box.start("ask", "p", "sleep 2\nsay one", "--can", "edit")
    box.until(lambda: box.state().get("status") == "working")
    first.kill()
    box.put("say two", can="read")
    code, out = box.run("wait", "p")
    assert code == 0 and "one" in out and "two" not in out
    code, out = box.run("wait", "p")
    assert code == 0 and "two" in out and "one" not in out


def test_a_message_after_the_waiter_was_killed_is_waited_for(box):
    first = box.start("ask", "p", "sleep 2\nsay one")
    box.until(lambda: box.state().get("status") == "working")
    first.kill()
    first.communicate()
    code, out = box.run("ask", "p", "say two")
    assert code == 0 and "one" in out and "two" in out and "delivered" not in out


def test_only_text_can_be_sent_while_it_works(box):
    first = box.start("ask", "p", "sleep 2\nsay x")
    box.until(lambda: box.state().get("status") == "working")
    code, out = box.run("ask", "p", "say y", "--model", "fast")
    assert code == 1 and "only the text can be sent now" in out
    first.communicate(timeout=20)


def test_stop(box):
    first = box.start("ask", "p", "say begun\nsleep 20\nsay never")
    box.until(lambda: box.state().get("doing", {}).get("kind") == "thinking" and len(box.prompts()) == 1)
    time.sleep(0.5)
    assert "stopped" in box.run("stop", "p")[1]
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 0 and "stopped by request" in out and "begun" in out
    assert "nothing to stop" in box.run("stop", "p")[1]


def test_stop_when_agy_does_not_listen(box):
    first = box.start("ask", "p", "say hm\ndeaf")
    box.until(lambda: (box.state().get("doing") or {}).get("kind") == "writing its answer")
    assert "p: stopped" in box.run("stop", "p")[1]
    assert first.wait(10) == 0 and len(box.got("initialize")) == 1


def test_a_cancel_that_is_answered_with_an_error(box):
    first = box.start("ask", "p", "think hm\nsour")
    box.until(lambda: (box.state().get("doing") or {}).get("text") == "hm")
    assert box.run("ask", "p", "say new\nthink ha\nsour", "--now")[0] == 0
    box.until(lambda: (box.state().get("doing") or {}).get("text") == "ha")
    assert "p: stopped" in box.run("stop", "p")[1]
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 0 and "new" in out and len(box.got("initialize")) == 1


def test_stop_also_drops_what_was_sent_before_it(box):
    first = box.start("ask", "p", "sleep 20")
    box.until(lambda: box.state().get("status") == "working")
    box.put("say two", can="edit")
    assert "p: stopped" in box.run("stop", "p")[1]
    assert first.wait(10) == 0 and len(box.prompts()) == 1 and box.state()["turn"] == 1


def test_stopped_by_somebody_else_or_cut_short(box):
    code, out = box.run("ask", "p", "say half\nend cancelled")
    assert code == 0 and "p: stopped" in out and "somebody else" in out and "half" in out
    code, out = box.run("ask", "p", "say half\nend max_tokens")
    assert code == 1 and "cut short: max_tokens" in out and "half" in out and 'peer ask p "continue"' in out


def test_stop_while_it_starts(box):
    (box.fake / "slow-start").touch()
    first = box.start("ask", "p", "say x")
    box.until(lambda: box.state().get("status") == "starting")
    began = time.time()
    box.run("stop", "p")
    assert "stopped by request" in first.communicate(timeout=20)[0] and time.time() - began < 10


def test_a_permission_asked_while_it_is_being_stopped(box):
    first = box.start("ask", "p", "think hm\nlate", "--can", "edit")
    box.until(lambda: box.state().get("doing", {}).get("text") == "hm")
    code, out = box.run("ask", "p", "say new", "--now")
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 0 and "new" in out and len(box.got("session/new")) == 1
    assert not box.got("session/resume")  # it did not have to start again


# trouble


def test_a_freeze_is_noticed_and_tried_once_more(box):
    code, out = box.run("ask", "p", "think hm\nfreeze")
    assert code == 0 and "heard: The connection was lost while you were working. Continue" in out
    assert "no sign from Gemini" in box.run("log", "p")[1]


def test_a_freeze_before_anything_was_heard_sends_the_work_again(box):
    code, out = box.run("ask", "p", "once freeze\nsay back again")
    assert code == 0 and "back again" in out


def test_a_message_sent_before_a_freeze_was_noticed_is_not_lost(box):
    first = box.start("ask", "p", "once freeze\nsay one")
    box.until(lambda: box.state().get("status") == "working" and len(box.prompts()) == 1)
    assert "delivered" in box.run("ask", "p", "say two")[1]
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 0 and "one" in out and "two" in out


def test_agy_trying_again_by_itself_is_not_a_freeze(box):
    code, out = box.run("ask", "p", "retry 1.3\nsay through")
    assert code == 0 and "through" in out and len(box.prompts()) == 1
    assert "try 1 failed: HTTP 503" in box.run("log", "p")[1]


def test_frozen_twice_is_stuck(box):
    (box.fake / "on-peer").write_text("freeze")
    code, out = box.run("ask", "p", "think hm\nfreeze")
    assert code == 1 and "stuck" in out and "no sign from Gemini" in out and 'peer ask p "continue"' in out


def test_what_never_reached_gemini_is_to_be_sent_again(box):
    code, out = box.run("ask", "p", "freeze")
    text = box.home / "p" / "0001" / "prompt.md"
    assert code == 1 and f"Gemini never began, so send the request again: peer ask p - < {text}" in out
    assert text.read_text() == "freeze"


def test_agy_dying_is_tried_once_more(box):
    code, out = box.run("ask", "p", "once die\nsay alive")
    assert code == 0 and "alive" in out
    code, out = box.run("ask", "p", "die")
    assert code == 1 and "failed" in out and "panic: something broke" in out


def test_a_dead_network_is_tried_once_more_and_never_looks_like_an_answer(box):
    code, out = box.run("ask", "p", "once net\nsay online")
    assert code == 0 and "online" in out and "⚠" not in out
    assert all(p.startswith("[Sent by Claude Code") for p in box.prompts())  # it never saw the first one
    code, out = box.run("ask", "p", "say half\nthink hm\nnet")
    assert code == 0 and "half" in out and "heard: The connection was lost" in out and "⚠" not in out
    code, out = box.run("ask", "p", "net")
    assert code == 1 and "failed" in out and "unexpected EOF" in out and "⚠" not in out


def test_a_text_that_broke_off_is_not_in_the_answer(box):
    """agy tries again by itself, and Gemini writes the same text anew, from its first word."""
    code, out = box.run("ask", "p", "say first\ncut the whole truth\ncut\nsay last")
    assert code == 0 and out.split("\n\n", 1)[1].split() == ["first", "the", "whole", "truth", "last"]


@pytest.mark.parametrize("line, kept", [("half the tru", False), ("say the truth", True)])
def test_only_a_text_that_was_whole_is_kept_when_agy_dies(box, line, kept):
    (box.fake / "on-peer").write_text("say went on")
    code, out = box.run("ask", "p", f"{line}\nsilent 0.2\ndie")
    assert code == 0 and "went on" in out and ("the tru" in out) == kept


def test_no_connection_at_all(box):
    """Then agy knows no model, and calls the right one unknown."""
    (box.fake / "offline").touch()
    first = box.start("ask", "p", "say online", "--model", "deep", PEER_PAUSE_S="3")
    box.until(lambda: "starting again" in ((box.state().get("doing") or {}).get("kind") or ""))
    status = box.run("status", "p")[1]
    assert "agy has no connection to Google" in status and "next in" in status
    (box.fake / "offline").unlink()
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 0 and "online" in out
    (box.fake / "offline").touch()
    code, out = box.run("ask", "p", "say online")
    assert code == 1 and "agy has no connection to Google" in out and "Unknown model" not in out
    assert box.state()["model"] == "deep"


def test_an_overloaded_server(box):
    code, out = box.run("ask", "p", "once busy\nsay there you go")
    assert code == 0 and "there you go" in out


def test_an_error_nothing_can_fix_is_not_repeated(box):
    code, out = box.run("ask", "p", "odd")
    assert code == 1 and "HTTP 400" in out and len(box.prompts()) == 1
    code, out = box.run("ask", "p", "say looking\nthink hm\nodd")  # what it said before does not make it an answer
    assert code == 1 and "HTTP 400" in out and "looking" in out and "⚠" not in out


def test_a_warning_gemini_writes_is_an_answer(box):
    code, out = box.run("ask", "p", "say ⚠ be careful")
    assert code == 0 and "⚠ be careful" in out


def test_updates_that_name_only_what_changed(box):
    code, out = box.run("ask", "p", "partial\nsay done", "--can", "edit")
    assert code == 0 and "changed 2" in out and "changed: a.txt, b.txt" in out


def test_a_short_limit_is_waited_out(box):
    box.limits(0, 1, reset_5h=4)
    first = box.start("ask", "p", "once limit\nsay after the limit")
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 2 and "usage limit is used up until" in out
    assert "waiting for the usage limit" in box.run("status", "p")[1]
    code, out = box.run("ask", "p", "say one more thing", "--now")
    assert code == 2 and "waiting for the usage limit" in out
    box.limits(1, 1)
    code, out = box.run("wait", "p")
    assert code == 0 and "after the limit" in out and "one more thing" in out
    assert "This comes first now:\n\nsay one more thing" in box.prompts()[-1]


def test_a_limit_that_is_never_over(box):
    box.limits(0, 1, reset_5h=0)
    code, out = box.run("ask", "p", "limit")
    assert code == 2
    code, out = box.run("wait", "p")
    assert code == 3 and "limit" in out and len(box.prompts()) == 6


def test_a_weekly_limit_goes_to_the_user(box):
    box.limits(1, 0)
    code, out = box.run("ask", "p", "limit")
    assert code == 3 and ": limit after" in out and "Tell the user. It is over at" in out


def test_a_rate_limit_that_is_not_a_used_up_limit(box):
    code, out = box.run("ask", "p", "once limit\nsay through")
    assert code == 0 and "through" in out


def test_signed_out(box):
    (box.fake / "signed-out").touch()
    code, out = box.run("ask", "p", "say x")
    assert code == 3 and "signed-out" in out and "Only the user can fix this" in out
    assert "Then: peer ask p - < " in out  # Gemini knows nothing of it yet, so not "continue"
    (box.fake / "signed-out").unlink()
    code, out = box.run("ask", "p", "say x")
    assert code == 0 and box.prompts()[0].startswith("[Sent by Claude Code")


def test_a_killed_worker_does_not_look_like_work(box):
    first = box.start("ask", "p", "sleep 30")
    box.until(lambda: box.state().get("reached"))
    pid = subprocess.run(["pgrep", "-f", "_work p$"], capture_output=True, text=True).stdout.split()
    mine = [int(p) for p in pid if _env_has(p, str(box.home))]
    os.kill(mine[0], signal.SIGKILL)
    out = first.communicate(timeout=20)[0]
    assert first.returncode == 1 and "LOST" in out and "The conversation is kept" in out
    code, out = box.run("wait", "p", "--report-every", "1")
    assert code == 1 and "LOST" in out and "It goes on" not in out
    assert "LOST" in box.run("status", "p")[1]
    state = box.home / "p" / "state.json"
    state.write_text(json.dumps({**json.loads(state.read_text()), "status": "starting"}))
    assert "LOST" in box.run("status", "p")[1]


def _env_has(pid, text):
    return text in subprocess.run(["ps", "eww", "-p", pid], capture_output=True, text=True).stdout


def test_a_worker_that_cannot_start(box):
    (box.home / "p").mkdir(parents=True)
    (box.home / "p" / "0001").write_text("in the way")
    code, out = box.run("ask", "p", "say x", PEER_START_S="0.7")
    assert code == 1 and "its worker does not start: FileExistsError" in out
    assert not list((box.home / "p" / "inbox").iterdir())


def test_the_end_is_written_after_the_state(box, monkeypatch):
    """Whoever sees the end may go on at once, and must not find a peer that still works."""
    from peer_lib import store, worker

    monkeypatch.setenv("PEER_HOME", str(box.home))
    w, seen = worker.Worker(store.Peer("p")), []
    w.folder, w.parts = box.home / "p" / "0001", []
    w.folder.mkdir(parents=True)
    monkeypatch.setattr(worker, "write_json", lambda path, data: seen.append((path.name, box.state()["status"])))
    w.finish("finished", "")
    assert seen == [("end.json", "finished")]


def test_no_agy(box):
    code, out = box.run("ask", "p", "say x", PEER_AGY="/nowhere/agy")
    assert code == 1 and "could not start agy" in out


def test_a_folder_that_is_gone(box, tmp_path):
    gone = tmp_path / "gone"
    gone.mkdir()
    box.run("ask", "p", "say x", "--dir", str(gone))
    gone.rmdir()
    code, out = box.run("ask", "p", "say x", "--dir", str(box.work))
    assert code == 0
    assert oct(box.home.stat().st_mode)[-3:] == "700"


def test_an_unknown_model_does_not_stick(box):
    code, out = box.run("ask", "p", "say x", "--model", "none")
    assert code == 1 and "there is no model 'none'. Now available: fast, deep" in out
    assert box.run("ask", "p", "say x")[0] == 0


def test_a_permission_dies_with_the_agy_that_asked(box):
    code, out = box.run("ask", "p", "once vanish\nsay back", "--can", "edit", PEER_PAUSE_S="2")
    assert code == 3 and "git push" in out
    (box.fake / "on-peer").write_text("sleep 1\nsay went on")
    box.until(lambda: box.state()["status"] != "needs-answer")
    assert "needs" not in box.state()
    code, out = box.run("wait", "p")
    assert code == 0 and "went on" in out and "git push" not in out


def test_agy_that_stops_reading(box):
    """A long text fills the pipe. That must look like a freeze, and must not keep a stop from being heard."""
    (box.fake / "clogged").touch()
    long = "say " + "x" * 100_000
    code, out = box.run("ask", "p", long)
    assert code == 1 and "stuck" in out and "no sign from Gemini" in out
    first = box.start("ask", "p", long, PEER_QUIET_S="60")
    box.until(lambda: box.state().get("status") == "working")
    code, out = box.run("stop", "p")
    assert code == 0 and "p: stopped" in out
    assert first.wait(10) == 0


def test_stop_says_when_it_did_not_work(box, monkeypatch, capsys):
    import argparse

    import peer as cli

    monkeypatch.setenv("PEER_HOME", str(box.home))
    monkeypatch.setattr(cli.store.Peer, "alive", lambda self: True)
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(cli.time, "monotonic", lambda: next(clock))
    p = cli.store.Peer("p")
    p.make()
    p.save({"status": "working", "dir": str(box.work)})
    assert cli.cmd_stop(argparse.Namespace(name="p")) == 1
    assert "has not stopped yet" in capsys.readouterr().out


def test_a_conversation_that_is_not_there_does_not_replace_the_old_one(box, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    box.run("ask", "p", "say x")
    more = ["--conv", "gone", "--dir", str(other), "--can", "all", "--model", "deep"]
    code, out = box.run("ask", "p", "say y", *more)
    assert code == 1 and "session not found" in out
    code, out = box.run("ask", "p", "say z")
    last = box.got("session/resume")[-1]
    assert code == 0 and (last["sessionId"], last["cwd"]) == ("conv-1", str(box.work))
    assert box.state()["can"] == "read" and box.state()["model"] == "fast"


def test_messages_are_kept_for_sending_again(box):
    text = box.home / "p" / "0001" / "prompt.md"
    first = box.start("ask", "p", "freeze")
    box.until(lambda: box.state().get("status") == "working" and len(box.prompts()) == 1)
    assert "delivered" in box.run("ask", "p", "say two")[1]
    assert first.wait(20) == 1 and text.read_text() == "freeze\n\nsay two"
    (box.fake / "on-peer").write_text("")
    first = box.start("ask", "p", "freeze")
    box.until(lambda: box.state().get("status") == "working" and len(box.prompts()) == 4)
    box.run("ask", "p", "freeze again", "--now")
    assert first.wait(20) == 1 and (box.home / "p" / "0002" / "prompt.md").read_text() == "freeze again"


def test_the_folder_of_all_peers_is_private(box):
    code, out = box.run("wait", "typo")
    assert code == 1 and "there is no peer called 'typo'" in out and not box.home.exists()
    box.home.mkdir(mode=0o755)
    box.run("ask", "p", "say x")
    assert oct(box.home.stat().st_mode)[-3:] == "700"


# things Claude should hear while the work goes on


def test_the_same_thing_over_and_over(box):
    code, out = box.run("ask", "p", "same\nsleep 2\nsay done")
    assert code == 2 and "did the same thing 6 times" in out and out.rstrip().endswith("peer wait p")
    code, out = box.run("wait", "p")
    assert code == 0 and "done" in out


def test_a_long_command_and_waiting_for_a_background_one(box):
    code, out = box.run("ask", "p", "bg npm run dev 8\nsay done", "--can", "edit", PEER_WAITS_S="1", PEER_LONG_S="3")
    assert code == 2 and "Gemini only waits for this to end: run `npm run dev`" in out
    assert "it runs in the background" in out and "--report-every 1800" in out
    status = box.run("status", "p")[1]
    assert " · run `npm run dev` (" in status  # what runs comes before what Gemini last wrote
    code, out = box.run("wait", "p")  # not told again; quiet for longer than PEER_QUIET_S, yet not taken for frozen
    assert code == 0 and "done" in out and len(box.prompts()) == 1


def test_a_long_command_is_told_once_and_again_only_when_nothing_else_is_left(box):
    code, out = box.run("ask", "p", "bg npm run dev 8\nsay done", "--can", "edit", PEER_LONG_S="1", PEER_WAITS_S="3")
    assert code == 2 and "going for over 1s: run `npm run dev`" in out and "--report-every 1800" in out
    code, out = box.run("wait", "p")
    assert code == 2 and "Gemini only waits for this to end: run `npm run dev`" in out
    code, out = box.run("wait", "p")
    assert code == 0 and "done" in out


def test_claude_can_look_again_at_what_still_runs(box):
    code, out = box.run("ask", "p", "bg npm run dev 8\nsay done", "--can", "edit", PEER_WAITS_S="1")
    assert code == 2 and "only waits" in out
    code, out = box.run("wait", "p", "--report-every", "2")
    assert code == 2 and "run `npm run dev`" in out and "You are told this once" not in out
    assert box.run("wait", "p")[0] == 0


def test_a_sub_agent_outlives_a_refusal(box):
    (box.fake / "on-peer").write_text("silent 3\nsay it reported")
    code, out = box.run("ask", "p", "sub 0.1\nrun touch x")
    assert code == 0 and "it reported" in out and len(box.prompts()) == 2


@pytest.mark.parametrize("kind", ["sub", "swarm"])
def test_a_silent_sub_agent_is_not_taken_for_a_freeze(box, kind):
    code, out = box.run("ask", "p", f"{kind} 5\nsay it found nothing", PEER_WAITS_S="1")
    assert code == 2 and "only waits for this to end: sub-agent started: Checker" in out
    assert "sub-agent started: Checker (" in box.run("status", "p")[1]
    code, out = box.run("wait", "p")
    assert code == 0 and "it found nothing" in out and len(box.prompts()) == 1


def test_reports_on_request(box):
    code, out = box.run("ask", "p", "sleep 5\nsay done", "--report-every", "1")
    assert code == 2 and "working" in out
    again = out.rstrip().rsplit(": peer ", 1)[1]
    assert again == "wait p --report-every 1"
    assert box.run(*again.split())[0] == 2  # the printed command, as it is, brings the next report
    assert box.run("wait", "p")[0] == 0


# names, folders, conversations


def test_a_name_belongs_to_a_folder(box, tmp_path):
    box.run("ask", "p", "say x")
    other = tmp_path / "other"
    other.mkdir()
    code, out = box.run("ask", "p", "say y", cwd=other)
    assert code == 1 and "belongs to" in out
    assert box.run("ask", "p", "say y", "--dir", str(other), cwd=other)[0] == 0
    assert len(box.got("session/new")) == 2 and not box.got("session/resume")
    assert box.run("ask", "p", "say z", "--new")[0] == 0  # a new conversation belongs to where it is asked for
    assert box.state()["dir"] == str(box.work)
    assert box.run("ask", "Bad Name", "x")[0] == 1


def test_a_conversation_from_elsewhere(box):
    code, out = box.run("chats")
    assert code == 0 and "conv-9" in out and "From the phone" in out
    box.run("ask", "p", "say x", "--conv", "conv-9")
    got = box.got("session/resume")[0]
    assert got["sessionId"] == "conv-9" and got["cwd"] == str(box.fake.resolve())
    code, out = box.run("ask", "q", "say x", "--conv", "gone")
    assert code == 1 and "session not found" in out


def test_a_long_answer_is_cut_and_says_where_the_rest_is(box):
    code, out = box.run("ask", "p", f"say {'long ' * 2000}\nsay the end")
    assert code == 0 and len(out) < 2000 and "the end" in out and "full answer (" in out
    assert "Only its last message is shown: 9999 characters before it are left out." in out
    code, out = box.run("ask", "p", f"say first {'x' * 9000} last")
    assert code == 0 and len(out) < 7000 and "first" in out and "xx last" in out and "3011 characters left" in out
    assert "last message" not in out  # there was only one
    path = out.rsplit(": ", 1)[1].strip()
    assert len(open(path).read()) > 9000


def test_two_at_once_and_the_overview(box):
    many = [box.start("ask", n, "sleep 1\nsay hi") for n in ("a1", "b1", "c1")]
    began = time.time()
    assert [p.communicate(timeout=20) and p.returncode for p in many] == [0, 0, 0]
    assert time.time() - began < 8
    assert len(box.run("status")[1].splitlines()) == 3


def test_usage_and_models(box):
    box.limits(0.25, 0.5)
    assert "Gemini: 25% left of the 5h limit" in box.run("usage")[1]
    assert box.run("models")[1].split() == ["fast", "deep"]


def test_unread_answers_are_marked(box):
    first = box.start("ask", "p", "sleep 1\nsay x")
    box.until(lambda: box.state().get("status") == "working")
    first.kill()
    first.communicate()
    box.until(lambda: box.state().get("status") == "finished")
    assert "NOT READ YET" in box.run("status", "p")[1]
    assert box.run("wait", "p")[0] == 0
    assert "NOT READ YET" not in box.run("status", "p")[1]
