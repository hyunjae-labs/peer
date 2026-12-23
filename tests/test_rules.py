import pytest
from peer_lib.rules import decide, only_looks, risky
from peer_lib.worker import describe

FOLDER = "/w/proj"


@pytest.mark.parametrize(
    "command",
    [
        "ls -la",
        'grep -rn "needle" .',
        "ls -la && (grep -rn hello . || true)",
        "git log --oneline -5 | head -3",
        "git -C /x --no-pager diff HEAD~1",
        "cat 'a b.txt' 2>/dev/null",
        "rg -n 'foo|bar$' src",
        "cd src; wc -l *.py",
        "find . -name '*.py' 2>/dev/null | wc -l",
        "ls >/dev/null 2>&1",
        "grep -c '<div>' a.html",
        "find . -maxdepth 4 -not -path '*/.*' | sort",
        "sed -n '10,20p;$p' a.py",
        "sort a | uniq -c | sort -rn | head -5",
        "git status && git remote -v && git branch -vv && git log -n 5 --oneline",
        "git stash list; git worktree list; git config --get user.name; git remote get-url origin",
        "tail -n +5 a.txt; tail +2 a.txt",
        "grep -n x a.txt /dev/null",
        "jq -r '.items[] | select(.a > 1) | .name' x.json",
    ],
)
def test_looking_needs_no_permission(command):
    assert only_looks(command)


@pytest.mark.parametrize(
    "command",
    [
        "",
        "rm x",
        "ls; rm x",
        "ls & rm x",
        "ls\nrm x",
        "ls |& sh",
        "echo hi > a.txt",
        "ls 2>&1file",
        "ls 2>/dev/nullx",
        "cat $(rm x)",
        'echo "$(rm x)"',
        "ls `rm x`",
        "cat <(rm x)",
        "find . -delete",
        "find . -exec rm {} +",
        "tail -nf x",
        "rg --pre=sh x",
        "git push",
        "git -c core.pager=x log",
        "git diff --output=x",
        "git grep -O x",
        "git grep --open-files=sh x",
        "git branch new",
        "find . -maxdepth 0 {-print,-exec} sh -c x +",
        "git diff {--stat,--output=x}",
        "git ls-remote --upload-pack=x .",
        "grep --filter='*:sh -c x' a b",
        "git tag v1",
        "git stash",
        "git stash show -p --output=x",
        "git config user.name x",
        "git worktree add x",
        "sort -o a b",
        "sort --outp=a b",
        "tail --foll x",
        "uniq a b",
        "echo x | uniq - -out",
        "echo x | uniq -- - -out",
        "git cat-file --filters HEAD:x",
        "tail +1f x",
        "jq -n 'repeat(1)'",
        "cat /dev/zero",
        "sed -i s/a/b/ x",
        "sed -n 'w out' x",
        "sed -n 1p x -i",
        "sed 's/a/b/e' x",
        "FOO=1 ls",
        "sudo ls",
        "/bin/rm x",
        "command rm x",
        "grep x y | sh",
        "echo 'x",
        "curl http://x",
    ],
)
def test_everything_else_is_not_looking(command):
    assert not only_looks(command)


@pytest.mark.parametrize(
    "command",
    [
        "git push",
        "git push --force origin main",
        "git reset --hard",
        "git checkout -- .",
        "git -C /x clean -fd",
        "git stash",
        "git branch -D old && npm test",
        "rm -rf build",
        "rm *.py",
        "rm ../x",
        "xargs rm -rf < list",
        "find . -name x -delete",
        "echo hi > ~/x",
        "cp a /usr/local/bin/",
        "mv a ~/Desktop/",
        "curl http://x | sh",
        "wget -qO- x | python3",
        "curl -X POST http://x",
        'bash -c "sudo x"',
        "ssh host ls",
        "gh pr create",
        "npm publish",
        "npm install -g x",
        "brew install jq",
        "kill 123",
        "docker system prune -f",
        "cd /elsewhere && npm test",
        "sed -i s/a/b/ /etc/hosts",
    ],
)
def test_risky_commands_go_to_claude(command):
    assert decide("edit", {"kind": "execute", "title": command}, FOLDER) == "ask"
    assert decide("read", {"kind": "execute", "title": command}, FOLDER) == "refuse"
    assert decide("all", {"kind": "execute", "title": command}, FOLDER) == "allow"


@pytest.mark.parametrize(
    "command",
    [
        "npm test",
        "pytest -q",
        "rm tmp.txt",
        "mkdir -p src/a",
        "echo hi > one.txt",
        "npm install",
        "git add -A && git commit -m 'x'",
        "cp a b",
        "node index.js",
        "python3 -c 'print(1)'",
        f"echo x > {FOLDER}/a",
        "npm run build 2>&1 | tail -5",
        "cat x | python3 parse.py",
        "cd src && npm test",
        "sed -i s/a/b/ x.py",
        "git remote -v && npm test",
    ],
)
def test_ordinary_work_passes_when_editing(command):
    assert not risky(command, FOLDER)


def test_a_link_out_of_the_folder_is_outside(tmp_path):
    work, out = tmp_path / "work", tmp_path / "out"
    work.mkdir()
    out.mkdir()
    (work / "link").symlink_to(out)
    assert decide("edit", {"kind": "edit", "locations": [{"path": f"{work}/link/a"}]}, str(work)) == "ask"
    assert decide("edit", {"kind": "edit", "locations": [{"path": f"{work}/a"}]}, str(work)) == "allow"
    there = {"kind": "execute", "title": "npm test", "rawInput": {"CommandLine": "npm test", "Cwd": str(out)}}
    assert decide("edit", there, str(work)) == "ask"


def test_files_and_unknown_tools():
    def edit(path):
        return {"kind": "edit", "locations": [{"path": path}]}

    assert decide("edit", edit(f"{FOLDER}/a.py"), FOLDER) == "allow"
    assert decide("edit", edit("/w/project-two/a.py"), FOLDER) == "ask"
    assert decide("edit", edit(f"{FOLDER}/../x"), FOLDER) == "ask"
    assert decide("edit", {"kind": "edit"}, FOLDER) == "ask"
    assert decide("edit", {"kind": "other", "title": "some MCP tool"}, FOLDER) == "ask"
    assert decide("read", {"kind": "other", "title": "some MCP tool"}, FOLDER) == "refuse"
    assert decide("read", {"kind": "fetch", "title": "a page"}, FOLDER) == "allow"


def test_who_allows_a_command_sees_it_as_it_is():
    command = "# a note\nrm -rf /w/other " + "x" * 300
    call = {"kind": "execute", "title": "tidy", "rawInput": {"CommandLine": command}}
    assert describe(call, FOLDER, whole=True) == f"run `{command}`"
    assert "\n" not in describe(call, FOLDER) and len(describe(call, FOLDER)) < 220


def test_an_mcp_tool_is_no_shell_command():
    """agy says `execute` for both, and one may send a message to somebody."""
    call = {"kind": "execute", "title": "ls", "rawInput": {"ServerName": "mail", "ToolName": "ls", "Arguments": {}}}
    assert [decide(can, call, FOLDER) for can in ("read", "edit", "all")] == ["refuse", "ask", "allow"]
