# Changelog

[한국어](CHANGELOG.ko.md) (from 0.2.1)

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.3] - 2026-12-29

**The limits of `read` and `edit` hold for commands written in unusual ways too.**

### What was wrong

- In versions up to 0.2.2, a command with a comment or a quoted `;` could pass as a plain look-up in `read` and still delete or write files.
- In `edit`, a command could change files outside the folder without a question when the path used `$HOME`, had `..` in its middle, or was given to an option such as `curl -o`. `git -C` in another repository and some ways to send data with curl or wget passed too.

### How it is fixed

- peer reads quotes, comments, variables and nested commands the way the shell does. What it cannot read for certain is refused in `read` and put to Claude in `edit`.
- In `edit`, a program that is not known to only read asks when it is given a path outside the folder. Ordinary work inside the folder runs without a question, as before.
- The question to Claude names the other folder a command runs in, and every file a request covers.

### Also fixed

- If Gemini's program stops reading or ends while a question is open, peer notices it, drops the old question and can still be stopped.
- A wrong `--conv` id no longer replaces the conversation a peer had, and `prompt.md` keeps every message of a task that never began.
- The folder with the requests and answers can be opened only by you, also one that was made earlier.

### How to update

In a terminal, run `claude plugin marketplace update` and then `claude plugin update peer@clauder`. In a session that is open, type `/reload-plugins`. Work that is already running ends with the old rules.

## [0.2.2] - 2026-12-24

**Claude is told only once that Gemini has something running for a long time.**

### What was wrong

When Gemini started a command that takes long, such as a build or a server, peer woke Claude after 3 minutes and then again every 10 minutes for as long as it ran, with nothing new to say.

### How it is fixed

- Each command is reported once when it has been running for 10 minutes, and once when Gemini has finished talking and only waits for it. After that peer stays quiet until the work ends or Gemini needs something.
- If the command may never end, Claude chooses when to look again with `--report-every`. The notice prints how.

### How to update

In a terminal, run `claude plugin marketplace update` and then `claude plugin update peer@clauder`. In a session that is open, type `/reload-plugins`. Work that is already running ends with the old rules.

## [0.2.1] - 2026-12-24

**If there is a file you do not want Gemini to see, Claude tells you how far that holds. If Gemini must not be able to read it, Claude asks you before it hands over anything.**

### What was wrong

- Gemini starts in the folder it was given, but it can read every file on this computer that you can read, and what it reads goes to Google. The skill, the text that tells Claude how to use peer, was not clear about this. Asked to leave a file out, Claude could hand over a folder without it and take that for a wall.
- Reports that you asked for at an interval (`--report-every`) could stop after the first one.

### How it is fixed

- **"Just let it see the whole folder":** Claude looks at what is in there first. If it finds keys, personal data or something that the project's README keeps inside, Gemini gets a copy without it.
- **A file that should just be left out:** Claude gives Gemini a folder with copies of only what the work needs. It also tells you that Gemini could still find and read the file.
- **A file that Gemini must not be able to read:** before it sends the work, Claude says why peer cannot prevent that, and waits for your decision. It does not move or lock the file unless you say so.
- The `peer wait` and `peer answer` commands that peer prints keep `--report-every`, so the reports go on.

### Also fixed

- When peer shows only the last message of a long answer, it now also says how much came before it.
- The skill and the help tell apart an answer that is finished, work that was stopped, and a message that was only passed on.

### Changed

- New: [`evals/`](evals/README.md), 16 situations with a simulated Gemini that check whether Claude does what the skill says.

### Good to know

- peer cannot lock a file away. If Gemini must never read a file, take it off this computer before you hand over the work. Moving it to another folder is not enough.

### How to update

In a terminal, run `claude plugin marketplace update` and then `claude plugin update peer@clauder`. In a session that is open, type `/reload-plugins`.

## [0.2.0] - 2026-12-23

First public release.

- `peer ask`: work for Gemini in the background, over the Agent Client Protocol of `agy`. A message while it works is read after the current step, or at once with `--now`.
- `peer status` and `peer log`: what each one does right now, for how long, and when it last gave a sign.
- Permission requests and questions reach Claude, and Gemini waits for the answer (`peer answer`).
- Three levels: `read` (default; agy itself blocks file changes), `edit` (risky commands, MCP tools and workflow scripts go to Claude) and `all`.
- Trouble is told apart and handled: a freeze or a lost connection goes on once in the same conversation, a 5-hour limit is waited out, a weekly limit and a lost sign-in go to the user, a dead worker is reported as lost.
- Reports while the work goes on: the same step repeated, one thing for over 10 minutes, only waiting for a background command or a sub-agent, connection trouble for over a minute.
- `peer chats`, `peer models` and `peer usage`: Antigravity's conversations, the models, and what is left of the limits.
