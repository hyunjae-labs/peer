# peer

**Hand work to Gemini from Claude Code, and always know what it is doing.** Gemini works in the background through the Google Antigravity CLI (`agy`). Claude sees each step it takes, answers when it needs a permission or a decision, can add to the task while it runs, and is woken when it finishes or gets into trouble.

Part of the same family as [scribe](https://github.com/hyunjae-labs/scribe) (records), [lore](https://github.com/hyunjae-labs/lore) (knowledge) and [tendr](https://github.com/hyunjae-labs/tendr) (care).

**For macOS and Linux. Windows is not supported.**

[한국어 README](README.ko.md) · [Changelog](CHANGELOG.md)

---

## Why

A second opinion from another model, research, or a cross-check of a report is worth having, and each can eat a large share of Claude's context. Handing it to Gemini is easy. Knowing what happens next is not: a headless call shows nothing until it ends, and a wait of ten minutes may turn out to be a question nobody saw, a refused permission, a used-up limit or a dead connection.

peer makes each of those visible:

```
$ peer status
api-review: working 3m12s · run `npm test` (41s) · read 12, ran 3 · ~/code/my-app
pricing: WAITING FOR AN ANSWER 20s: may Gemini run `git push origin main`? · changed 2 · ~/code/shop
papers: working 1m05s · retrying: the network connection failed, try 3, next in 15s · ~/notes
```

![Claude hands work to peer; peer watches Gemini and wakes Claude only when needed](docs/how-en.png)

## What you get

- **One line that says what is going on**: thinking (and about what), which command or file, a sub-agent at work, trying again after an error, waiting for you.
- **Claude is woken once, at the right moment**: finished, a permission, a question, the same step over and over, something running for more than 10 minutes, a connection in trouble, a freeze, a used-up limit, signed out. Each is told apart.
- **Gemini waits for the answer.** `peer answer NAME allow`, `deny "why"`, or the answer to its question; then it carries on where it was.
- **You can talk to it while it works.** A message is read after its current step; `--now` stops that step first.
- **Read-only unless you say otherwise.** By default agy itself blocks file changes, and only look-up commands run. `--can edit` lets it work in its folder and puts risky commands and MCP tools to Claude; `--can all` lets it do everything.
- **Trouble does not end the work.** A frozen or lost connection is noticed and the same conversation goes on. A used-up 5-hour limit is waited out.
- **The conversations are Antigravity's own**, so you can go on with one you started in the app or on the phone, and see there what Claude discussed.

You use it by asking Claude in plain words.

> Ask Gemini to review this design doc and find what is wrong · Have Gemini cross-check these numbers against the CSV · Let Gemini write the tests for this module · What is Gemini doing right now?

---

## Install

In Claude Code:

```
/plugin marketplace add hyunjae-labs/clauder
/plugin install peer@clauder
```

[clauder](https://github.com/hyunjae-labs/clauder) is the author's collection of Claude Code plugins. If you have already added it, run only the second line.

You need macOS or Linux, Claude Code, `python3` 3.8 or later (standard library only), and the Google Antigravity CLI `agy`, installed and signed in. peer looks for `agy` on `PATH`, then at `~/.local/bin/agy`; `PEER_AGY` names another path.

The skill can be called directly as `/peer:peer`. To run the tool yourself: `python3 <skill folder>/scripts/peer.py <command>`.

---

## Commands

| command | what it does |
|---|---|
| `peer ask NAME "text"` | give it work, or a message while it works, and wait. `-` reads the text from standard input. `--can read\|edit\|all`, `--model ID`, `--dir FOLDER`, `--new`, `--conv ID`, `--now`, `--report-every S` |
| `peer answer NAME allow` · `deny "why"` · `"answer"` · `skip` | answer a permission request or a question. `--report-every S` |
| `peer wait NAME` | wait again after a report. `--report-every S` |
| `peer status [NAME]` · `peer log NAME [-f]` | what each one is doing; everything it did, with times |
| `peer stop NAME` | stop it; the conversation stays |
| `peer chats [N]` · `peer models` · `peer usage` | Antigravity's conversations, the models, what is left of the limits |

Exit codes of `ask`, `answer` and `wait`: 0 it ended (or your message was passed on to a Gemini that is still working), 1 it failed, 2 it goes on but there is something to know, 3 it needs you.

What Claude is told to do with them is in [skills/peer/SKILL.md](skills/peer/SKILL.md).

## Limits

- **Gemini only**, through `agy`. Checked with agy 1.6.2 on macOS. On Linux only the tests run, with a stand-in for agy.
- **Read-only is not private.** Gemini can read every file you can, outside the folder too, and what it reads goes to Google.
- **`edit` is not a sandbox.** Risky commands are recognised by their text, from a list. A script that Gemini writes and runs can do anything your user can. Use a copy or a git worktree when that matters.
- **Used-up limits and a lost sign-in were tested only with imitated errors**, because they cannot be produced at will. A permission, a question, a cut connection, a freeze, a killed worker and long commands were tested with the real Gemini.
- **A sub-agent of Gemini cannot be watched.** agy reports that it started, and then nothing until its result is used. peer shows how long that has been.
- **A freeze takes 90 seconds to notice.** While it thinks, Gemini sends a sign every few seconds; after 90 seconds without one, and with nothing running, peer starts it again in the same conversation, once.
- It relies on agy's [Agent Client Protocol](https://agentclientprotocol.com) server and, for the reason of a failed model call, on its log. A new version of agy can change either.
- Not affiliated with Google or Anthropic.

## Files

Everything is under `~/.claude/peer/<name>/`: the current state, and for each turn the request, the answer and the log of steps. Delete a folder to forget a peer; the conversation stays in Antigravity. For `read` and `edit`, peer keeps a copy of your agy settings with its own permission rules in `~/.gemini/antigravity-cli/peer-read` and `peer-edit`; your own settings are not touched.

## Development

```
skills/peer/SKILL.md              the guide Claude reads
skills/peer/scripts/peer.py       the commands
skills/peer/scripts/peer_lib/     worker (one per busy peer), agy (protocol, log, usage), rules, store, view
tests/                            the real commands against a stand-in for agy
evals/                            what Claude does with the guide, one folder per situation
docs/DESIGN.md                    why it is built this way, and what was measured
```

`ruff check`, `ruff format --check` and `uv run --no-project --with pytest --with pytest-xdist python -m pytest -q -n 4` must pass.

What Claude does with the skill is measured in [`evals/`](evals/README.md): situations from real use, each played through in a real Claude Code session, with the results.

## License

MIT
