---
name: peer
description: Hand work to Gemini (Google Antigravity CLI, `agy`) and always know what it is doing - working and on what, waiting for a permission or an answer, stuck, out of usage or signed out - and be woken when it finishes or needs something. Use it for a second opinion, a rebuttal review of your own work, outside research, cross-checking a report or code, or handing off a whole well-specified task to save your own context. Also to go on with an Antigravity conversation from the phone or the app, list conversations, pick a Gemini model, or see how much of the usage limit is left. Trigger on "ask Gemini", "Gemini's opinion", "second opinion from another model", "cross-check with Gemini", "what is Gemini doing", "Antigravity", "agy", or Korean "제미나이", "제미나이한테 물어봐", "제미나이 시켜", "제미나이 뭐 해", "안티그래비티", "다른 모델 의견".
---

# peer: work with Gemini

`peer` below means `python3 <this skill's base directory>/scripts/peer.py`; the base directory is printed as "Base directory for this skill" when this skill loads. Write both words out each time: zsh does not run a variable that holds the two. Its output is English: tell the user in their language. It needs `agy` (installed and signed in) and Python 3.8+ on macOS or Linux.

## Give it work

**Before you hand anything over, look at what is in the folder, and read its README.** Gemini can read all of it, and what it reads goes to Google and cannot be taken back. That holds for "just let it see everything" too: the user may not think of what else lies there. "Private files" below says what to do.

```bash
peer ask <name> "what to do" [--can read|edit|all] [--model ID] [--dir FOLDER] [--report-every 900]
peer ask <name> - < request.md          # a long text from a file
```

**Run it with Bash `run_in_background: true`.** The command stays until Gemini has finished, needs something or is in trouble, and its end wakes you. Go on with other work or end your turn; do not poll. (Only a quick question is worth waiting for in the foreground.)

- `<name>` is a short name for the task (`api-review`). The same name goes on with the same conversation, in its folder; a new name, `--new` or another `--dir` starts one that knows nothing. Several names work side by side.
- `--report-every 900` also wakes you after 15 minutes, with exit 2: for work of half an hour or more, or when the user wants to hear how far it is. The `peer wait` and `peer answer` lines it prints carry the option on.
- `--can`, kept until you change it:

| | Gemini may |
|---|---|
| `read` (default) | read files, search, use the web. It cannot change files (agy itself blocks that), and commands other than plain look-ups are refused, so it cannot run tests |
| `edit` | change files in the folder and run commands. Commands known to be risky (push, recursive delete, global installs, other machines, sending data, killing processes ...) or that name a path outside the folder, MCP tools and workflow scripts come to you first |
| `all` | do everything without a question. Only when the user asked for that |

**Private files.** None of this is a sandbox: the risky commands are a list, and the folder is only where Gemini starts. At every level it can read any file the user can.

- **A file should be left out** (the user or the project's rules say so, or you find keys or personal data that the work does not need): start Gemini in a folder with only a copy of what it needs, and tell the user that the file is out of sight, not out of reach.
- **Gemini must not be able to read it** (a guarantee is asked for, not only leaving it out): peer cannot promise that. Send nothing yet, tell the user why and let them decide. Lock or move their file only if they say so: a program may be using it, and Gemini may still get at it.

## When the command ends

| exit | it means | do |
|---|---|---|
| 0 | it ended or was stopped, and the answer is printed (a long one shortened, with the path of the full text); or your message was only delivered, and the command that already waits brings the answer | use the answer, if there is one |
| 1 | it failed, was cut short, froze twice, or its worker is gone; the reason is printed | remove the cause, then run the command in the last line: `peer ask <name> "continue"`, or the whole request again if Gemini never began |
| 2 | Gemini goes on, but there is something you should know: the same step over and over, one thing for over 10 minutes or only waiting for a background command or sub-agent (each told once), connection trouble, a usage limit that `peer` waits out | nothing wrong: run the `peer wait` line it prints, in the background again; if what Gemini waits for may never end (a server), add `--report-every 1800` to look again, or tell Gemini to end it. Otherwise tell it what to do, or stop it |
| 3 | it needs you or the user now | below |

On exit 3, Gemini waits as long as it takes, so answer right away, with the line it prints:

- **Permission:** `peer answer <name> allow`, or `peer answer <name> deny "why, and what to do instead"`. Allow what the user's request covers; ask the user about anything else. Another request may follow at once: read each one.
- **Question:** `peer answer <name> "2"` (a number, an option or your own words; one argument per question), or `skip`. Answer it yourself if you know; otherwise ask the user.
- **Signed out, or the weekly limit is used up:** only the user can help. Tell them what the output says.

`answer` waits like `ask` does: run it in the background too.

## While it works

```bash
peer status [name]              # what each one is doing right now, in one line
peer log <name>                 # everything it did, with times
peer ask <name> "also check X"  # it reads this after its current step
peer ask <name> "..." --now     # it stops its current step and reads this first
peer stop <name>                # the conversation stays; a later ask goes on with it
```

When the user asks how it is going, run `peer status` and say it in one sentence.

## Write the request

Gemini does not see this conversation, only your text and the files. Say what the goal is, which files to read, what is already ruled out, and what the answer should contain ("every objection with file:line, then a verdict"). For a review, give it your conclusion and ask where it is wrong; that works better than "what do you think". When it should edit, also say what it must not touch.

## Pick a model

Models change often, so this skill names none. Run `peer models` and choose from that list; without `--model` agy's default is used, and a name keeps its model.

| work | pick |
|---|---|
| quick check, short question | a light, fast model or a low effort level |
| routine, well-scoped work | the main model at a medium level |
| review, rebuttal, judgement | the main model at a high level |
| very hard review | the strongest model at its highest level |
| work in many steps | a model made for orchestration if there is one, else the main model at a high level |

A model the user names always wins. When you pass on an answer, say which model gave it (the line `[peer] <name>: finished after …` or `stopped after …` has it).

## Good to know

- **Its answer is a claim, not a result.** Check numbers, "nobody uses this" and "all tests pass" yourself before you rely on them. After `edit`, look at the `changed:` line and the diff; files changed by its commands are not in that line.
- **Conversations are Antigravity's own**: the user sees them in the app and on the phone. To go on with one of those, take its id from `peer chats` and use `--conv <id>`; it works in that conversation's folder. Ask first if the user may be typing in it.
- **Usage:** `peer usage` shows what is left. A used-up 5-hour limit is waited out, and Gemini goes on by itself; a weekly one ends with exit 3.
- **Long outside jobs** (training, big downloads): let Gemini write the script, run and watch it yourself, then ask it for the conclusion under the same name.
- **It reads everything in its folder.** To compare models or inputs fairly, use a folder with only the inputs; an old answer lying there gets copied.
- **Audio and video** in one request must stay under about 24 MB together. Compress them first.
