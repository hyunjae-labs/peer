"""What Gemini may do without asking, for each level of `--can`.

read: agy itself blocks file changes (agy.settings_folder), and every shell command comes here: plain look-ups pass, the
      rest is refused without bothering anyone, and Gemini is told to go on without it.
edit: files in the folder and ordinary commands pass. Commands that reach further or are hard to undo go to Claude,
      and Gemini waits for the answer. This is a list of known ones, not a sandbox.
all:  everything passes.
"""

from __future__ import annotations

import os
import re
import shlex

LEVELS = ("read", "edit", "all")

# Commands that only look. The value lists options that would make them write, run something or never end.
_LOOK = {
    "basename": (),
    "cat": (),
    "cd": (),
    "comm": (),
    "cut": (),
    "diff": (),
    "dirname": (),
    "du": (),
    "echo": (),
    "false": (),
    "find": ("-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"),
    "grep": ("--filter", "--pager", "--save-config", "--view"),  # of ugrep, which some call grep
    "head": (),
    "jq": (),
    "ls": (),
    "nl": (),
    "pwd": (),
    "rg": ("--pre", "--hostname-bin"),
    "sort": ("-o", "--output", "--compress-program"),
    "stat": (),
    "tail": ("-f", "-F", "--follow", "--retry"),
    "tr": (),
    "true": (),
    "wc": (),
}
_PRINT_LINES = re.compile(r"((\d+|\$)(,(\d+|\$))?p;?\s*)+")  # the only sed script that counts: sed -n 10,20p
_GIT_LOOK = (
    *("log", "show", "diff", "status", "blame", "grep", "shortlog", "describe", "ls-files", "ls-tree"),
    *("rev-parse", "rev-list", "merge-base", "cat-file", "check-ignore", "name-rev"),
)
# These only look with nothing but such options (`git branch -vv`, but not `git branch new`) ...
_GIT_LIST = {
    "branch": ("-a", "-r", "-v", "-vv", "--all", "--remotes", "--verbose", "--list", "--show-current"),
    "remote": ("-v", "--verbose"),
    "tag": ("-l", "--list"),
}
# ... or when they begin like this.
_GIT_BEGIN = {
    "stash": ("list", "show"),
    "remote": ("get-url",),
    "worktree": ("list",),
    "config": ("--get", "--list", "-l"),
}
_GIT_BAD = ("--output", "--ext-diff", "--textconv", "--filters", "-O", "--open-files-in-pager")
_JQ_LOOPS = re.compile(r"\b(while|until|repeat|recurse|infinite|def)\b")
_JOIN = {"|", "||", "&&", ";", "(", ")"}
_NO_OUTPUT = re.compile(r"(?:2>&1|[12&]?>\s*/dev/null)(?=$|[\s|;&)])")


def _plain(text):
    """No expansion, redirection or second line the shell would act on (what is inside quotes is only text)."""
    quote, i = "", 0
    while i < len(text):
        c = text[i]
        if quote == "'":
            quote = "" if c == "'" else quote
        elif c == "\\":
            if text[i + 1 : i + 2] in ("", "\n"):
                return False
            i += 1
        elif c in "`$" or (not quote and c in "<>{}\n\r"):
            return False
        elif c == quote:
            quote = ""
        elif not quote and c in "'\"":
            quote = c
        i += 1
    return not quote


def _bad(option, banned):
    # a one-letter option can be packed with others (-nf); a long one can carry a value and be shortened (--outp=x)
    name = option.split("=")[0]
    for b in banned:
        if name == b or (b.startswith(name) and name.startswith("--") and len(name) > 2):
            return True
        if len(b) == 2 and option[:1] in ("-", "+") and option[:2] != "--" and b[1] in option[1:]:  # tail +1f too
            return True
    return False


def _git_looks(sub, args):
    if any(_bad(a, _GIT_BAD) for a in args):
        return False
    if sub in _GIT_LOOK or (sub in _GIT_LIST and all(a in _GIT_LIST[sub] for a in args)):
        return True
    return bool(args) and args[0] in _GIT_BEGIN.get(sub, ())


def _looks(words):
    cmd, args = words[0], words[1:]
    if cmd == "git":
        while args[:1] in (["--no-pager"], ["-C"]):
            args = args[2:] if args[0] == "-C" else args[1:]
        return bool(args) and _git_looks(args[0], args[1:])
    if cmd == "sed":
        return (
            len(args) > 1
            and args[0] == "-n"
            and bool(_PRINT_LINES.fullmatch(args[1]))
            and not any(a.startswith("-") for a in args[2:])
        )
    if cmd == "uniq":
        return all(a.startswith("-") and a.strip("-") for a in args)  # a second file name would be written to
    if cmd == "jq" and any(_JQ_LOOPS.search(a) for a in args):
        return False
    return cmd in _LOOK and not any(_bad(a, _LOOK[cmd]) for a in args)


def only_looks(command):
    """True for a command line made only of look-up commands. Anything unclear is False."""
    text = _NO_OUTPUT.sub(" ", command.strip())
    if not _plain(text):
        return False
    lex = shlex.shlex(text, posix=True, punctuation_chars=True)
    lex.commenters = ""
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError:
        return False
    if any(t.startswith("/dev/") and t != "/dev/null" for t in tokens):
        return False  # /dev/zero never ends
    parts = [[]]
    for t in tokens:
        if t in _JOIN:
            parts.append([])
        elif t and set(t) <= set("|&;()"):
            return False  # a lone & (background), |& or a mix like );
        else:
            parts[-1].append(t)
    parts = [p for p in parts if p]
    return bool(parts) and all(_looks(p) for p in parts)


# Anywhere in the text, so that `bash -c "sudo x"` counts too. A false alarm only costs Claude a question.
_RISKY = re.compile(
    r"""\b(sudo|doas|su|ssh|scp|sftp|rsync|dd|mkfs\S*|diskutil|kill|pkill|killall|launchctl|systemctl|shutdown|reboot
      |crontab|osascript|security|chown|eval|gh|aws|gcloud|az|kubectl|helm|terraform|heroku|vercel|netlify|flyctl
      |wrangler|twine)\s
    |\b(npm|pnpm|yarn|cargo|uv|poetry|gem|docker|podman)\s+(\S+\s+)?(publish|push|login|prune|rmi?)\b
    |\b(npm|pnpm|yarn)\s.*\s(-g|--global)\b | \b(brew|apt|apt-get|dnf|yum|pacman)\s
    |\brm\s+(\S+\s+)*?-\w*[rR] | \brm\b.*(\*|--recursive) | \s-delete\b | \bchmod\s+(\S+\s+)*?-\w*R
    |\|\s*(sudo\s+)?(ba|z|da|fi)?sh\b | \|\s*(python|perl|ruby|node)[\d.]*\s*(-\s*)?($|[;|&])
    |\bdefaults\s+write\b | \bcurl\b.*\s(-X|--request|-d|--data\S*|-F|--form\S*|-T|--upload-file)\b""",
    re.X | re.S,
)
_GIT = re.compile(r"\bgit\s+(?:-\S+\s+(?:[^-\s]\S*\s+)?)*([a-z][\w-]*)([^|;&\n]*)")
_GIT_FINE = ("add", "commit", "init", "fetch", "mv", "apply")
_TOUCHES = re.compile(
    r"\b(?:rm|mv|cp|ln|tee|touch|mkdir|rmdir|chmod|truncate|install|cd|pushd|sed\s+-i)\s+([^|;&]*)|>>?\s*(\S+)"
)


def inside(path, folder):
    # links are followed, so one inside the folder that points out of it does not count as inside
    path, folder = os.path.realpath(os.path.join(folder, os.path.expanduser(path))), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def risky(command, folder):
    """True for a command that reaches beyond the folder or is hard to undo, as far as its text shows."""
    if _RISKY.search(command + " "):
        return True
    if any(m[1] not in _GIT_FINE and not _git_looks(m[1], m[2].split()) for m in _GIT.finditer(command)):
        return True
    for m in _TOUCHES.finditer(command):
        for word in (m.group(1) or m.group(2) or "").replace('"', " ").replace("'", " ").split():
            if word[0] in "/~$" or word.startswith(".."):
                if not (word.startswith(("/dev/null", "/dev/std", "/tmp/")) or inside(word, folder)):
                    return True
    return False


def decide(can, call, folder):
    """'allow', 'refuse' or 'ask' (Claude decides) for a permission request about this tool call."""
    if can == "all":
        return "allow"
    kind, command = call.get("kind"), command_of(call)
    if kind in ("read", "search", "fetch", "think"):
        return "allow"
    if command and only_looks(command):
        return "allow"
    if can == "read":
        return "refuse"
    if command:
        where = (call.get("rawInput") or {}).get("Cwd") or folder
        return "ask" if risky(command, folder) or not inside(where, folder) else "allow"
    if kind in ("edit", "delete", "move"):
        paths = [w.get("path") for w in call.get("locations") or []]
        return "allow" if paths and all(p and inside(p, folder) for p in paths) else "ask"
    return "ask"


def command_of(call):
    """The shell command, or "" for any other tool. An MCP tool is of kind `execute` too, and it may send a message."""
    return str((call.get("rawInput") or {}).get("CommandLine") or "") if call.get("kind") == "execute" else ""
