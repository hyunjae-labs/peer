# Design notes

What peer has to get right is one thing: **Claude must never wait without knowing for what.** Everything here follows from that. Facts were measured with agy 1.6.2 on macOS on 2026-12-22 and 23.

## Why the Agent Client Protocol

`agy` can be driven in three ways.

| | sees each step | permission | question | message while it works |
|---|---|---|---|---|
| its screen, through a terminal multiplexer | by guessing from the text | a dialog to recognise and to press keys in | the same | typed in, unread for an unknown time |
| `agy -p` with streamed JSON | yes | refused at once; the run still reports SUCCESS | skipped, and its text is lost | after the turn |
| **`agy acp`** | yes, thinking included | **asks and waits** (200 s tried) | **asks and waits** | **read after the current step** |

So peer is an ACP client. No screen, no result files, no "reply with ACK".

## Parts

- **`peer.py`** runs a command. `ask`, `answer` and `wait` stay until there is something to say; run as a background command, their end is what wakes Claude.
- **One worker per busy peer**, detached, so that it outlives the command, the shell and the Claude session. It holds the line to agy, writes what is going on to `state.json` and ends with the work. An idle peer costs nothing.
- Requests go through `inbox/`. The worker alone writes the state; the commands only read it.
- A request on other terms than the running task (two commands at the same moment) waits for a turn of its own, and what comes after it waits too. Everybody who waits hears of a permission or a question, whatever they wait for: without an answer nothing goes on.
- The worker holds a file lock while it lives. A state that says "working" without that lock is **lost** work (kill, reboot), and is reported so within seconds. agy ends by itself when the worker is gone, because its standard input closes.
- Each finished turn keeps its own `end.json`, so a waiter that looks late still shows the answer it waited for, even when the next turn has begun.

## Is it alive?

- While a model thinks, agy sends a piece of its thoughts every few seconds: with the five models tried, the longest silence was 8.6 s. **90 s without any sign, with nothing running and no retry announced, is a freeze.** peer ends agy, resumes the conversation and asks Gemini to go on. A second freeze is reported as stuck. Tried by letting a proxy hold all traffic: noticed after 1m30s, and the work was finished with the right result.
- A command that takes longer than 5 s runs in the background, but its tool call stays "in progress" until it really ends, and the turn stays open. So a running tool explains silence. The other side of this: a server that Gemini starts would keep the turn open for ever. So each running thing is reported once when it has been going for 10 minutes, and once when Gemini has said all it had to say and only waits for it (three minutes of silence). It is not reported again after that: Claude knows, and chooses with `--report-every` whether and when to look again. (Until 0.2.1 the first came back every 10 minutes.)
- **Sub-agents are the exception.** The call that starts one completes at once and then nothing comes until the parent uses the result. (Network traffic shows that work goes on, but reading it needs different tools on each system.) So from the first sub-agent to the end of the turn, silence is reported, never taken for a freeze.
- agy retries failed model calls by itself, about 8 times in 150 s, and says so only in its log (`Run: attempt N failed (reason), retrying in D`). peer reads those lines, and the ones that mark the beginning of a call, and nothing else there: normal logs also contain "You are not logged into Antigravity" and 429 errors of side requests that do not matter. A retry counts as a sign, and the call it leads to gets its own 90 s. Tried with a connection that was cut for 100 s: peer kept out of it, and the work was finished.
- **A connection that breaks while Gemini writes leaves half a text behind.** agy then sends the whole text again as another message, from its first word; so does Gemini when peer has to start it again. peer drops the half, and only that: the end of every model call is marked by a `usage_update`, its beginning by a line in the log, so that a complete text is not taken for a half one. Tried by cutting the line in the middle of a list of 120 items: each came out once.
- **Without a connection agy starts all the same, but with an empty list of models, and calls the right one unknown.** peer says that there is no connection. It waits a minute before its own second try, because agy has already tried for 150 s by then.
- When agy gives up, the turn ends like a good one, with a message that is only `⚠ reason`. That is recognised and never passed on as an answer.
- Only a turn that ends with `end_turn` and some text is "finished". `cancelled` without a cancel from peer means that somebody stopped it in the app or on the phone; anything else (`max_tokens`, `refusal`) is reported as cut short.
- After a failure Claude is told how to go on, and that depends on whether Gemini had begun: "continue" to a conversation that never got the request would lose it. So peer notes the first sign of each turn, and otherwise says to send the request again.

## Permission

- agy's own `default` mode asks for every command, but not for file changes in the folder. Its `auto` mode asks for almost nothing: it ran `rm -rf` on a test folder and tried `git push --force`. So `read` and `edit` use `default`, and peer decides: look-ups pass, risky commands go to Claude (in `edit`) or are refused (in `read`).
- **Read-only has to be agy's rule, not a request in the prompt.** ACP has no way to pass settings, and `--settings` does not work with `acp`. `--cli_dir_name` does: it moves only settings and logs, so peer keeps a copy of the user's settings with `write_file(*)` denied, while conversations stay in the common list. A file change blocked that way is told to Gemini, and it goes on.
- A command refused by the client ends Gemini's turn without an answer. So peer then sends one more message: what was refused, why, and to finish the rest.
- **Commands of a sub-agent or a swarm come as the same kind of request**, so the levels hold for them too (tried with a shell command in both). A refusal there also ends the turn of the main conversation; after peer's message it told its sub-agent to go on without the command.
- **An MCP tool has the kind `execute`, like a shell command**, and may send a message to somebody. Only a request with a command line is judged by its text; MCP tools and workflow scripts are refused in `read` and go to Claude in `edit`.
- Who allows something must have seen it: the command is shown as it is, line by line, and an answer counts only for the request that was shown. Two can wait at the same time.
- Whether a command only looks is decided by a strict parser: a list of commands, no redirection, no expansion, no second line or comment, no options that write or run something. Anything unclear is not a look-up. The same reading of quotes, operators, variables and `$(...)` finds the risky commands in `edit`: a text it cannot read with certainty, or a path only the shell knows (`rm "$X"`), goes to Claude. A program that is not known to only read also goes to Claude when it is given a path outside the folder (`curl -o ~/x`, `tar -C /x`). The list of risky commands itself works the other way round and can miss some; it is there to ask before the usual accidents, not to hold back an attacker.

## Limits, sign-in, overload

- Told apart by the reason in agy's log or in its answer, then checked with `agy usage --json`: a 429 while nothing is used up is only "too many requests at once" and is tried again after a minute.
- Limit that ends within 6 hours: wait until then plus a minute, go on. Later than that (the weekly one): tell the user.
- These paths are tested with imitated errors only.

The idea to hold work on a limit and go on after it, and to notice an agent that repeats itself, comes from reading [amux](https://github.com/mixpeek/amux). No code was taken.

## How it was checked

- The tests run the real commands and the real worker against a stand-in for agy that can freeze, die, lose the network, run out of usage or ask at the wrong moment. Each defect found later got a test that fails without its fix.
- With the real Gemini: reviews and a bug fix, questions, permissions (allowed, refused, from a sub-agent, for an MCP tool and a workflow), messages while it works, long and background commands, a cut and a frozen connection, a killed worker.
- Gemini reviewed the code three times through peer itself, for 15, 23 and 14 minutes in the background. The findings were checked against the code and the real agy; most were real.

## Not done on purpose

- **Other agents.** Other CLIs speak ACP too, but levels, limits and logs differ for each. One that works well first.
- **Stopping Gemini by itself** when it repeats a step or takes long. Claude can judge that; a program cannot.
- **A window to watch it.** `peer log NAME -f` is one, and the app shows the conversation.
