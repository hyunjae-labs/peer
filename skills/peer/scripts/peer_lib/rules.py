"""What Gemini may do without asking, for each level of `--can`.

read: agy itself blocks file changes (agy.settings_folder), and every shell command comes here: plain look-ups pass, the
      rest is refused without bothering anyone, and Gemini is told to go on without it.
edit: files in the folder and ordinary commands pass. Commands that reach further or are hard to undo go to Claude,
      and Gemini waits for the answer. This is a list of known ones, not a sandbox.
all:  everything passes.
"""

from __future__ import annotations

import fnmatch
import glob
import os
import re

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

# How a shell reads a command line. Both levels judge what this finds, never the bare text alone.

_REDIRECT = re.compile(r"(?:(&>>|&>)|\d*(>>|>\||>&|<<<|<<-|<<|<>|<&|<|>))")
_OPERATOR = re.compile(r"&&|\|\||\|&|[|&;()\n]")
_ARITHMETIC = re.compile(r"\$\(\([\w\s+\-*/%<>=!&|^~?:,$]*\)\)")
_VARIABLE = re.compile(
    r"\$(?:([A-Za-z_]\w*|\d|[#?@*!$-])|\{([A-Za-z_]\w*)\}"
    r"|\{(?:#?\w+|[#?@*!$-]|\w+\[[@*\w]+\]|\w+(?::?[-+=?]|[#%/:^,])[^$`'\"\\{}@]*)\})"
)
_KEYWORDS = {"if", "then", "elif", "else", "fi", "while", "until", "do", "done", "{", "}", "!", "time"}
_HARD = {"case", "select", "coproc", "function"}


class Unclear(Exception):
    """This text cannot be read with certainty."""


class Word:
    """A word without its quotes. `how` says for each character: "." bare, "q" quoted, and for what only the shell knows
    (a variable, the output of a command) "$" bare, "Q" quoted."""

    def __init__(self):
        self.text = self.how = ""

    def add(self, text, how):
        self.text += text
        self.how += how * len(text)

    def unknown(self):
        return "$" in self.how or "Q" in self.how

    def splits(self):
        """What it holds may become options of its own."""
        return self.how[:1] == "$"

    def bare(self, chars):
        return any(c in chars and h == "." for c, h in zip(self.text, self.how))


class Command:
    def __init__(self, feeder=None):
        self.words, self.writes = [], []  # `writes`: the files its output goes to
        self.feeder = feeder  # the command whose output it reads


class Shell:
    """The simple commands of a command line, those inside $(...) too. `simple`: nothing in it but commands, operators,
    quotes and output that is thrown away."""

    def __init__(self, text, known=None):
        self.s, self.i, self.known = text, 0, known or {}
        self.commands, self.operators, self.heredocs = [], set(), []
        self.branches = False  # some of it may not run, or run more than once
        self.simple = True
        if "\0" in text or re.search(r"\S\\\n\S|\\\n#", text):
            raise Unclear  # a line that goes on in the middle of a word or an operator
        self.read()

    def at(self, *starts):
        return self.s.startswith(starts, self.i)

    def read(self, closing=False):
        """Up to the end, or to the ")" that closes a substitution."""
        depth, cmd = 0, Command()
        while self.i < len(self.s):
            redirect, op = _REDIRECT.match(self.s, self.i), _OPERATOR.match(self.s, self.i)
            if self.at(" ", "\t"):
                self.i += 1
            elif self.at("\\\n"):
                self.i += 2
            elif self.at("#"):
                if closing:
                    raise Unclear  # shells differ in where such a comment ends
                self.simple = False
                end = self.s.find("\n", self.i)
                self.i = len(self.s) if end < 0 else end
            elif redirect and not self.at("<(", ">("):
                if redirect[0][:2].isdigit():
                    raise Unclear  # `12>a`: a number for bash, a word for zsh
                self.i = redirect.end()
                self.redirect(cmd, redirect[1] or redirect[2])
            elif op:
                op = op[0]
                self.i += len(op)
                self.operators.add(op)
                if op == ";" and self.at(";", "&", "|"):
                    raise Unclear
                if op == "(":
                    if cmd.words or cmd.writes:
                        raise Unclear  # a function, an array or a pattern
                    depth += 1
                elif op == ")" and not depth:
                    if not closing or self.heredocs:
                        raise Unclear
                    self.commands.append(cmd)
                    return
                elif op == ")":
                    depth -= 1
                elif op == "\n":
                    self.skip_heredocs()
                    if cmd.feeder and not cmd.words:
                        continue  # the line ended with a |
                self.commands.append(cmd)
                cmd = Command(cmd if op in ("|", "|&") else None)
            else:
                word = self.word()
                if not cmd.words and set(word.how) == {"."}:
                    if word.text in _HARD:
                        raise Unclear
                    if word.text in _KEYWORDS:
                        self.simple, self.branches = False, True
                        continue
                cmd.words.append(word)
        if closing or depth or self.heredocs:
            raise Unclear
        self.commands.append(cmd)

    def redirect(self, cmd, op):
        while self.at(" ", "\t"):
            self.i += 1
        if self.i == len(self.s) or (_OPERATOR.match(self.s, self.i) or self.at("<", ">", "#")):
            raise Unclear
        to = self.word()
        if op in ("<<", "<<-"):
            if to.unknown():
                raise Unclear
            self.heredocs.append((to.text, "q" in to.how, op == "<<-"))
            self.simple = False
        elif op == ">&" and re.fullmatch(r"\d+-?|-", to.text):
            self.simple = self.simple and to.text in ("1", "2")
        elif op in ("<", "<&", "<<<"):
            self.simple = False
        else:
            if to.bare("!"):
                raise Unclear  # zsh: `>! file`
            cmd.writes.append(to)
            self.simple = self.simple and to.text == "/dev/null"

    def skip_heredocs(self):
        for end, quoted, tabs in self.heredocs:
            begin = self.i
            while True:
                if self.i >= len(self.s):
                    raise Unclear
                stop = self.s.find("\n", self.i)
                stop = len(self.s) if stop < 0 else stop
                line, here = self.s[self.i : stop], self.i
                self.i = min(stop + 1, len(self.s))
                if (line.lstrip("\t") if tabs else line) == end:
                    break
            # without quotes around the end mark the shell runs what is in the text, and may join its lines
            if not quoted and re.search(r"`|\$[(\[]|\\\n", self.s[begin:here]):
                raise Unclear
        self.heredocs.clear()

    def word(self):
        w, s = Word(), self.s
        while self.i < len(s):
            c = s[self.i]
            if self.at("<(", ">("):
                self.inner(w, "$", 2)
            elif c in " \t\n|&;()<>":
                break
            elif c == "\\":
                if self.i + 1 == len(s):
                    raise Unclear
                if s[self.i + 1] != "\n":
                    w.add(s[self.i + 1], "q")
                self.i += 2
            elif c == "'":
                end = s.find("'", self.i + 1)
                if end < 0:
                    raise Unclear
                w.add(s[self.i + 1 : end], "q")
                self.i = end + 1
            elif c == '"':
                self.i += 1
                self.quoted(w)
            elif c in "$`":
                self.expansion(w, "$")
            elif c.isspace() or not c.isprintable():
                raise Unclear
            else:
                self.simple = self.simple and c not in "{}"
                w.add(c, ".")
                self.i += 1
        return w

    def quoted(self, w):
        while not self.at('"'):
            if self.i >= len(self.s):
                raise Unclear
            c, after = self.s[self.i], self.s[self.i + 1 : self.i + 2]
            if c == "\\" and after and after in '$`"\\\n':
                w.add(after if after != "\n" else "", "q")
                self.i += 2
            elif c in "$`":
                self.expansion(w, "Q")
            else:
                w.add(c, "q")
                self.i += 1
        self.i += 1

    def inner(self, w, how, skip):
        """The commands inside $(...) or <(...)."""
        if self.heredocs:
            raise Unclear
        self.simple = False
        begin, self.i = self.i, self.i + skip
        self.read(closing=True)
        w.add(self.s[begin : self.i], how)

    def expansion(self, w, how):
        self.simple = False
        s, begin = self.s, self.i
        if s[begin] == "`":
            end = s.find("`", begin + 1)
            if end < 0 or "\\" in s[begin:end]:
                raise Unclear
            self.commands += Shell(s[begin + 1 : end], self.known).commands
            self.operators.add("`")
            self.i = end + 1
            w.add(s[begin : self.i], how)
            return
        m = _ARITHMETIC.match(s, begin) or _VARIABLE.match(s, begin)
        if m:
            self.i = m.end()
            name = m.re is _VARIABLE and (m[1] or m[2])
            if name in self.known:
                w.add(self.known[name], "q")
            else:
                w.add(m[0], how)
        elif self.at("$(("):
            raise Unclear
        elif self.at("$("):
            self.inner(w, how, 2)
        elif self.at("${", "$[", "$=", "$~", "$^", "$+") or (how == "$" and self.at("$'", '$"')):
            raise Unclear
        else:
            w.add("$", "q")
            self.i += 1


def shell(text, known=None):
    """The command line as the shell reads it, or None when that is not certain."""
    try:
        return Shell(text, known)
    except (Unclear, RecursionError):
        return None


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
    text = command.strip()
    line = None if "\n" in text else shell(text)
    if not line or not line.simple or not line.operators <= _JOIN:
        return False
    parts = [[w.text for w in c.words] for c in line.commands]
    if any(re.match(r"/+dev/", os.path.normpath(w)) and w != "/dev/null" for p in parts for w in p):
        return False  # /dev/zero never ends
    if any(c.writes and not c.words for c in line.commands):
        return False
    parts = [p for p in parts if p]
    return bool(parts) and all(_looks(p) for p in parts)


# Anywhere in the text, so that `python3 -c "os.system('sudo x')"` counts too. A false alarm only costs Claude a question.
_RISKY = re.compile(
    r"""\b(sudo|doas|su|ssh|scp|sftp|rsync|dd|mkfs\S*|diskutil|kill|pkill|killall|launchctl|systemctl|shutdown|reboot
      |crontab|osascript|security|chown|eval|gh|aws|gcloud|az|kubectl|helm|terraform|heroku|vercel|netlify|flyctl
      |wrangler|twine)\s
    |\b(npm|pnpm|yarn|cargo|uv|poetry|gem|docker|podman)\s+(\S+\s+)?(publish|push|login|prune|rmi?)\b
    |\b(npm|pnpm|yarn)\s.*\s(-g|--global)\b | \b(brew|apt|apt-get|dnf|yum|pacman)\s
    |\brm\s+(\S+\s+)*?-\w*[rR] | \brm\b.*(\*|--recursive) | \s-delete\b | \bchmod\s+(\S+\s+)*?-\w*R
    |\|\s*(sudo\s+)?(ba|z|da|fi)?sh\b | \|\s*(python|perl|ruby|node)[\d.]*\s*(-\s*)?($|[;|&])
    |\bdefaults\s+write\b""",
    re.X | re.S,
)
# curl sends something: -d x, -dx, and after options without a value (-sXPOST); long names may be shortened
_SENDS = r"(?:-[fgiIjklLnNOpqRsSvVZ#0-9]*[XdFT]|--(?:req|da|js|form|up))"
_CURL = re.compile(r"\bcurl\b[^|;\n]*\s" + _SENDS)
_WGET_SENDS = r"--(?:po|bo|me)"
_WGET = re.compile(r"\bwget\b[^|;\n]*\s" + _WGET_SENDS)
_GIT = re.compile(r"\bgit\s+(?:-\S+\s+(?:[^-\s]\S*\s+)?)*([a-z][\w-]*)([^|;&\n]*)")
_GIT_FINE = ("add", "commit", "init", "fetch", "mv", "apply")
_TOUCHES = re.compile(
    r"\b(?:rm|mv|cp|ln|tee|touch|mkdir|rmdir|chmod|truncate|install|cd|pushd|sed\s+-i)\s+([^|;&]*)|>>?\s*(\S+)"
)
_TOUCH = set("rm mv cp ln tee touch mkdir rmdir chmod truncate install cd pushd".split())
# Any other program may write to a path it is given. These only read what they name (or run it: source), whatever else is
# in the line; git, sed and shells are judged on their own.
_READS = (set(_LOOK) - {"sort", "find"}) | set(
    "awk gawk mawk cmp date df exit export file for hostname id less local man md5 md5sum more printf ps read readlink"
    " realpath return set sha256sum shasum sleep source strings test type uname unset wait whereis which . : [ [[".split()
)
_WRAPPERS = {"command", "env", "exec", "nice", "nohup", "timeout", "xargs"}
# Options that name what is written, for programs that let them be packed (-sSLo/x) or whose value may be a variable.
_OUTPUT = {
    "curl": r"-[fgiIjklLnNOpqRsSvVZ#0-9]*[oDc]|--output(-dir)?|--dump-header|--cookie-jar|--stderr|--trace(-ascii)?",
    "wget": r"-\w*[oOPa]|--output-(document|file)|--directory-prefix|--append-output",
    "tar": r"-?\w*[fC]|--file|--directory",
    "sort": r"-\w*o|--output",
    "find": r"-fprint0?|-fprintf|-fls",
    "unzip": r"-\w*d",
}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "csh", "tcsh"}
_MANAGERS = {"npm", "pnpm", "yarn", "cargo", "uv", "poetry", "gem", "docker", "podman"}
_MOVES_HOME = re.compile(r"(HOME|PWD|OLDPWD|CDPATH|GIT_DIR|GIT_WORK_TREE|GIT_INDEX_FILE|BASH_ENV)(\+?=.*)?", re.S)
_ASSIGNS = re.compile(r"[A-Za-z_]\w*\+?=")
_DEVICE = re.compile(r"/dev/(null|tty|stdin|stdout|stderr|fd/\d+)")


def inside(path, folder):
    # links are followed, so one inside the folder that points out of it does not count as inside
    path, folder = os.path.realpath(os.path.join(folder, os.path.expanduser(path))), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _variants(word):
    """What the shell makes of {a,b} in it."""
    if not word.bare("{"):
        return [word.text]
    marks = {"{": "\1", ",": "\2", "}": "\3"}
    todo = ["".join(marks.get(c, c) if h == "." else c for c, h in zip(word.text, word.how))]
    done = []
    while todo:
        text = todo.pop()
        m = re.search("\1([^\1\3]*)\3", text)
        if not m:
            done.append(text.replace("\1", "{").replace("\2", ",").replace("\3", "}"))
        elif "\2" in m[1]:
            todo += [text[: m.start()] + x + text[m.end() :] for x in m[1].split("\2")]
        elif ".." in m[1] and not re.fullmatch(r"\w+\.\.\w+(\.\.-?\d+)?", m[1]):
            raise Unclear
        else:
            todo.append(f"{text[: m.start()]}{{{m[1]}}}{text[m.end() :]}")
        if len(todo) + len(done) > 100:
            raise Unclear
    return done


def _sed_files(script, brackets):
    """The files a sed script writes to. None: not clear, or it runs a command. `brackets`: a / in [...] ends nothing
    (seds differ)."""

    def upto(mark, i):
        inside_set = False
        while i < len(script):
            c = script[i]
            if c == "\\":
                i += 1
            elif c == mark and not inside_set:
                return i + 1
            elif brackets and c == "[" and not inside_set:
                inside_set = True
                i += 2 if script[i + 1 : i + 2] == "^" else 1  # a ] that comes first belongs to the set
            elif c == "]":
                inside_set = False
            i += 1
        raise Unclear

    def line_end(i):
        end = script.find("\n", i)
        return len(script) if end < 0 else end

    files, i = [], 0
    try:
        while i < len(script):
            c = script[i]
            i += 1
            if c == "/":
                i = upto("/", i)
            elif c == "\\":
                i = upto(script[i : i + 1], i + 1)
            elif c in "sy":
                mark = script[i : i + 1]
                i = upto(mark, i + 1)
                brackets, before = False, brackets  # there are no sets in the second half
                i = upto(mark, i)
                brackets = before
                flags = re.compile(r"[gpiIemM0-9]*").match(script, i)
                i = flags.end()
                if "e" in flags[0]:
                    return None
                if script[i : i + 1] == "w":
                    files.append(script[i + 1 : line_end(i)].strip())
                    i = line_end(i)
            elif c in "wW":
                files.append(script[i : line_end(i)].strip())
                i = line_end(i)
            elif c in "rR#":
                i = line_end(i)
            elif c in "aic":
                i = line_end(i)
                while script[i - 1 : i] == "\\" and i < len(script):
                    i = line_end(i + 1)
            elif c in "btT:":
                i = re.compile(r"[^;\n}]*").match(script, i).end()
            elif not (c.isspace() or c.isdigit() or c in "$,~+!;{}IMdDgGhHlnNpPqQxzF="):
                return None
    except Unclear:
        return None
    return files


class _Judge:
    """Whether a command line reaches beyond the folder. `places`: where it may be when a command of it runs."""

    def __init__(self, folder, places):
        self.folder, self.places = folder, places

    def fine(self, path):
        if inside(path, self.folder):
            return True
        return inside(path, "/tmp") and not inside("/tmp", path)

    def path_out(self, path, globs=True):
        path = os.path.expanduser(path)
        if path.startswith("~"):
            return True
        if _DEVICE.fullmatch(path):
            return False
        if globs and any(p[:1] == "." and p != ".." and fnmatch.fnmatchcase("..", p) for p in path.split("/")):
            return True  # .* is the folder above, too
        for place in self.places:
            full = os.path.join(place, path)
            # `cd link/..` goes by the names, everything else by where the link leads
            found = [full, os.path.normpath(full), *(glob.glob(full) if globs and glob.has_magic(path) else [])]
            if not all(self.fine(p) for p in found):
                return True
        return False

    def out(self, word):
        if word.unknown() or (word.text[:1] == "=" and word.bare("=")):  # zsh: =name is the path of that command
            return True
        for text in _variants(word):
            if text.startswith("-"):
                m = re.search(r"=(.*)|([/~].*|\.\..*)", text, re.S)
                text = m and (m[1] or m[2])
            if text and self.path_out(text, word.bare("*?[")):
                return True
        return False

    def text(self, command):
        """The first net: known words anywhere in the text, also in one that is handed to another program."""
        if _RISKY.search(command + " ") or _CURL.search(command) or _WGET.search(command):
            return True
        if any(m[1] not in _GIT_FINE and not _git_looks(m[1], m[2].split()) for m in _GIT.finditer(command)):
            return True
        for m in _TOUCHES.finditer(command):
            for word in (m.group(1) or m.group(2) or "").replace('"', " ").replace("'", " ").split():
                word = re.sub(r"^\$(HOME\b|\{HOME\})", "~", word.rstrip(")}],"))
                if (word[:1] in ("/", "~") or ".." in word) and self.path_out(word):
                    return True
        return False

    def risky(self, command):
        if "\0" in command or self.text(command):
            return True
        known = {"HOME": os.path.expanduser("~")}
        if len(self.places) == 1 and not re.search(r"cd|pushd|popd", command):
            known["PWD"] = self.places[0]
        line = shell(command, known)
        if not line:
            return True
        # Where each command runs is certain when every one before it ran, here and not in a shell of its own.
        # (`a && cd b; c`: the cd may not have run, so && and ; together are not certain.)
        pipe = {"|", "|&"}
        steady = not line.branches and (line.operators <= pipe | {"&&"} or line.operators <= pipe | {";", "\n"})
        piped = [c.feeder for c in line.commands if c.feeder]
        here, at = list(self.places), []
        for c in line.commands:
            at.append(here)
            for i, w in enumerate(c.words):
                if w.text in ("cd", "pushd"):
                    to = [x for x in c.words[i + 1 :] if not x.text.startswith("-")][:1]
                    if not to or to[0].unknown():
                        return True
                    new = [os.path.join(p, v) for p in self.places for v in _variants(to[0])]
                    go = os.path.normpath(os.path.join(here[0], os.path.expanduser(to[0].text)))
                    steady = steady and not (i or c.feeder or c in piped or to[0].bare("*?[{"))
                    steady = steady and (line.operators <= pipe | {"&&"} or os.path.isdir(go))
                    here = [go]
                    self.places = list(dict.fromkeys([*self.places, *new]))
                    if len(self.places) > 32:
                        return True
        everywhere = self.places
        for c, places in zip(line.commands, at):
            self.places = places if steady else everywhere
            if self.command(c):
                return True
        return False

    def command(self, c):
        if any(self.out(w) for w in c.writes) or any(_MOVES_HOME.fullmatch(w.text) for w in c.words):
            return True
        words = list(c.words)
        while words and _ASSIGNS.match(words[0].text) and words[0].how[0] == ".":
            words.pop(0)
        if not words:
            return False
        first, texts = words[0], [w.text for w in words]
        if first.unknown() or first.text[:1] == "=" or (first.bare("*?[{}") and first.text not in ("[", "[[")):
            return True  # which command is it?
        names = [os.path.basename(t).lower() for t in texts]
        if _RISKY.search(" ".join([names[0], *texts[1:]]) + " "):
            return True
        if texts[0] != "cd" and not any(w.unknown() for w in words) and _looks(texts):
            return False
        for i, name in enumerate(names):
            rest = words[i + 1 :]
            by_list = {"xargs", "find"} & set(names[:i])  # the files come from another command
            in_place = name in ("sed", "perl") and any(re.match(r"-\w*i|--in-place", w.text) for w in rest)
            if name in _TOUCH or in_place:
                if any(self.out(w) for w in words[1:]) or ("xargs" in by_list and not self.lists_files(c.feeder)):
                    return True
            elif name == "git":
                if self.git(rest):
                    return True
            elif name in _SHELLS:
                if by_list or self.script(rest):
                    return True
            elif name == "source" or (name == "." and not i):
                if any(w.unknown() for w in rest[:1]):
                    return True
            elif name in _MANAGERS:
                if any(w.unknown() for w in rest[:2]):
                    return True
            elif name in ("curl", "find", "wget"):
                sends = {"curl": _SENDS, "wget": _WGET_SENDS}.get(name)
                if any(w.splits() or (sends and re.match(sends, w.text)) for w in rest):
                    return True
            if name == "sed" and self.sed(rest):
                return True
        return self.names_outside(words, names)

    def names_outside(self, words, names):
        """The general rule: a program that does not only read is given a path outside the folder."""
        k = 0
        while k < len(names) and names[k] in _WRAPPERS:
            k += 1
            while k < len(names) and re.match(r"-|\{\}$|\d+\w?$|[A-Za-z_]\w*=", words[k].text):
                k += 1
        name = names[k] if k < len(names) else ""
        if name in _READS or name in _SHELLS or name in ("git", "sed"):
            return False
        output = _OUTPUT.get(name)
        for before, w in zip(words, words[1:]):
            if output and w.unknown():
                begin = w.text[: re.search("[$Q]", w.how).start()].rstrip("=")
                if re.fullmatch(output, begin) or (not begin and re.fullmatch(output, before.text)):
                    return True
            if w.how[:1] in ("$", "Q") or re.match(r"\w+://", w.text):
                continue
            for text in _variants(w):
                if text.startswith("-"):
                    if "=" in text:
                        text = text.partition("=")[2]
                    elif output and not text.startswith("--"):
                        m = re.search(r"[/~].*|\.\..*", text, re.S)  # it may follow other letters: -sSLo/x
                        text = m[0] if m else ""
                    else:
                        text = text[2:]
                elif re.match(r"[A-Za-z_][\w.-]*=[/~.]", text):
                    text = text.partition("=")[2]  # make PREFIX=/x
                if text and self.path_out(text, w.bare("*?[")):
                    return True
        return False

    def sed(self, args):
        """A file that a sed script writes to is outside, or the script runs a command."""
        scripts, plain, i = [], [], 0
        while i < len(args):
            text = args[i].text
            m = re.match(r"-[nErsuzal]*e(.*)|--expression=(.*)", text, re.S)
            if m or text == "--expression":
                value = m and (m[1] or m[2])
                if not value:
                    i += 1
                scripts += [(value, args[i])] if value else [(w.text, w) for w in args[i : i + 1]]
            elif re.fullmatch(r"-[nErsuzal]*f|--file", text):
                scripts.append(("", args[i]))  # a script in a file
                i += 1
            elif text == "-i" and args[i + 1 : i + 2] and re.fullmatch(r"(\.\w+)?", args[i + 1].text):
                i += 1  # of the sed of macOS: the ending of the backup
            elif not text.startswith("-"):
                plain.append((text, args[i]))
            i += 1
        for text, word in scripts or plain[:1]:
            found = [f for f in (_sed_files(text, True), _sed_files(text, False)) if f is not None]
            if not found or any(self.path_out(f, False) or (word.unknown() and "$" in f) for fs in found for f in fs):
                return True
        return False

    def lists_files(self, c):
        """The output of this command is a list of files in the folder."""
        while c and c.words and not any(self.out(w) for w in c.words[1:]):
            name, args = c.words[0].text, [w.text for w in c.words[1:]]
            if name == "find" or (name == "git" and args[:1] == ["ls-files"]):
                return True
            if name in ("grep", "rg", "git") and any(re.fullmatch(r"-\w*l\w*|--files.*|--name-only", a) for a in args):
                return True
            c = c.feeder if name in ("sort", "uniq", "head", "tail", "grep") else None
        return False

    def script(self, args):
        """The arguments of a shell: judge the text after -c; what comes from elsewhere is unknown."""
        given, i = False, 0
        while i < len(args) and args[i].text[:1] in ("-", "+"):
            option = args[i].text
            if option in ("--version", "--help"):
                return False
            if option[:2] != "--":
                given = given or "c" in option
                if "s" in option[1:] and not given:
                    return True
            i += 2 if re.fullmatch(r"[-+]\w*[oO]|--rcfile|--init-file", option) else 1
        if i >= len(args) or args[i].unknown():
            return True
        if given:
            return _Judge(self.folder, list(self.places)).risky(args[i].text)
        return args[i].text.startswith("/dev/")

    def git(self, args):
        where, i = [], 0
        while i < len(args) and args[i].text.startswith("-"):
            name, eq, _ = args[i].text.partition("=")
            if name in ("--git-dir", "--work-tree") and eq:
                where.append(args[i])
            elif name in ("-C", "--git-dir", "--work-tree"):
                where += args[i + 1 : i + 2]
            i += 2 if name in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") and not eq else 1
        if i >= len(args):
            return False
        sub, rest = args[i], args[i + 1 :]
        if _git_looks(sub.text, [w.text for w in rest]) and not any(w.splits() for w in rest):
            return False
        if sub.unknown() or sub.text not in _GIT_FINE:
            return True
        return any(self.out(w) for w in where + (rest if sub.text == "init" else []))


def risky(command, folder, where=None):
    """True for a command that reaches beyond the folder or is hard to undo, as far as its text shows, and for one whose
    text is not clear. `where`: the folder it runs in."""
    try:
        return _Judge(folder, [os.path.join(folder, where or folder)]).risky(command)
    except Unclear:
        return True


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
        return "ask" if not inside(where, folder) or risky(command, folder, where) else "allow"
    if kind in ("edit", "delete", "move"):
        paths = [w.get("path") for w in call.get("locations") or []]
        return "allow" if paths and all(p and inside(p, folder) for p in paths) else "ask"
    return "ask"


def command_of(call):
    """The shell command, or "" for any other tool. An MCP tool is of kind `execute` too, and it may send a message."""
    return str((call.get("rawInput") or {}).get("CommandLine") or "") if call.get("kind") == "execute" else ""
