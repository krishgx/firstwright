"""scripts/compare_guard.py: a guard change that allows a refused command must fail."""

import contextlib
import json
import shutil
import subprocess
import sys

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR

sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(SCRIPTS_DIR))

import compare_guard
import guard_cases

import guard_core

ASK = compare_guard.ask


def plugin_copy(folder, *changes):
    """A folder with a copy of the plugin's guard, after the (old, new) text changes to guard_core.py."""
    plugin = folder / "plugins" / "firstwright"
    shutil.copytree(PLUGIN_ROOT / "scripts", plugin / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(PLUGIN_ROOT / "roles.json", plugin)
    guard = plugin / "scripts" / "guard_core.py"
    text = guard.read_text(encoding="utf-8")
    for old, new in changes:
        assert text.count(old) == 1, f"guard_core.py changed, so update this test: {old}"
        text = text.replace(old, new)
    guard.write_text(text, encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def ask_once():
    """compare_guard.ask, but the same guard answers the same cases only once, to save time."""
    ask, known = compare_guard.ask, {}

    def cached(plugin, project, cases, roles):
        guard = tuple((plugin / name).read_bytes() for name in ("scripts/guard_core.py", "roles.json"))  # all that `compare` changes
        key = (guard, tuple(cases), tuple(roles))
        if key not in known:
            known[key] = ask(plugin, project, cases, roles)
        return known[key]

    return cached


@pytest.fixture(scope="module")
def project():
    """One temp project for all tests, because a guard only judges and never changes it."""
    with compare_guard.temp_project() as folder:
        yield folder


@pytest.fixture
def compare(tmp_path, capsys, monkeypatch, ask_once, project):
    """Compare the current guard with a changed copy; returns the exit code and the output."""
    monkeypatch.setattr(compare_guard, "ask", ask_once)
    monkeypatch.setattr(compare_guard, "temp_project", lambda: contextlib.nullcontext(project))

    def run(*changes, intended=(), args=()):
        listed = tmp_path / "intended.json"
        listed.write_text(json.dumps(list(intended)), encoding="utf-8")
        new = plugin_copy(tmp_path / "new", *changes)
        code = compare_guard.main(["--base-dir", str(REPO_ROOT), "--new-dir", str(new), "--intended", str(listed), *args])
        captured = capsys.readouterr()
        return code, captured.out + captured.err

    return run


@pytest.fixture
def few_cases(monkeypatch):
    """Only a few cases, for the tests that are not about the cases themselves."""
    cases = [("shell", "git push"), ("shell", "git push --tags"), ("shell", "gh pr merge 1"), ("shell", "ls"), ("edit", ".git/config")]
    monkeypatch.setattr(guard_cases, "all_cases", lambda: cases)


@pytest.fixture
def one_command(monkeypatch):
    """The real ways of writing and the real paths, but one blocked command, to save time."""
    monkeypatch.setattr(guard_cases, "BLOCKED", ["git push"])


@pytest.fixture
def only_ways(monkeypatch, one_command):
    """The real ways of writing one blocked command, and nothing else."""
    monkeypatch.setattr(guard_cases, "RULES", [])
    monkeypatch.setattr(guard_cases, "PATHS", [])


@pytest.fixture
def only_rules_and_paths(monkeypatch, one_command):
    """The real rules, and edits of the real paths. Of the commands for a path only `git add`."""
    for name, value in {"HEREDOCS": [], "WAYS": ["CMD"], "PATH_COMMANDS": ["git add PATH"]}.items():
        monkeypatch.setattr(guard_cases, name, value)


# --- the mistakes that the check must catch, with the real cases --------------

SECOND_READING = "for text in dict.fromkeys((cmd, rest, live)):"
MISTAKES = {
    "line joining": (
        [
            ('yield from _read_shell(cmd, "#", depth)', 'yield from _read_shell(cmd.replace("\\\\\\n", ""), "#", depth)'),
            (SECOND_READING, "for text in ():"),
        ],
        '"# note \\\\\\ngit push"',
        "Git mutation `git push`",
    ),
    "heredoc text left out": (
        [(SECOND_READING, "for text in (rest,):")],
        "\"bash <<'EOF'\\necho a # note\\ngit push\\nEOF\"",
        "Git mutation `git push`",
    ),
    "no keywords": (
        [('KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{"}', "KEYWORDS = set()")],
        '"if true; then git push; fi"',
        "Git mutation `git push`",
    ),
    "worktree judged as the main project": (
        [("own = _own_ws(os.path.realpath(full), real_ws)", "own = real_ws")],
        '".firstwright/worktrees/M1-2/src/app.py"',
        "test-automator may only write test files",
    ),
}


@pytest.mark.parametrize("mistake", MISTAKES)
def test_a_known_mistake_fails_and_names_a_fitting_case(request, compare, mistake):
    request.getfixturevalue("only_rules_and_paths" if "worktree" in mistake else "only_ways")
    changes, case, reason = MISTAKES[mistake]
    code, out = compare(*changes)
    assert code == 1
    assert case in out and reason in out


def test_a_guard_that_crashes_fails_even_where_the_command_was_allowed(only_ways, compare):
    code, out = compare(("    if i >= len(args):\n        return None\n", "    if 'status' in args:\n        raise KeyError('oops')\n    if i >= len(args):\n        return None\n"))
    assert code == 1
    assert '"git status"' in out and "KeyError: 'oops'" in out


def test_no_change_passes(compare, monkeypatch):
    monkeypatch.setattr(compare_guard, "ask", ASK)  # without ask_once, so that the unchanged copy answers for itself
    code, out = compare()
    assert code == 0, out
    assert "Nothing that was refused is allowed now" in out


def test_every_blocked_command_is_refused_when_written_plainly(project):
    """Otherwise its cases would compare nothing."""
    cases = [("shell", command) for command in guard_cases.BLOCKED + guard_cases.RULES]
    answers = compare_guard.ask(PLUGIN_ROOT, project, cases, ["surgeon-reviewer"])
    assert [case for (case, _), (verdict, _) in answers.items() if verdict != "refused"] == []


TABLES = (
    "GIT_DENY", "GH_DENY", "DEPLOY_CLIS", "PUBLISH_TOOLS", "PUBLISH_VERBS", "WRITE_CMDS", "LINTERS", "FORMATTERS", "WRAPPERS", "KEYWORDS", "REDIRS",
)


@pytest.mark.parametrize("table", TABLES)
def test_every_entry_of_a_guard_table_has_a_case_that_would_miss_it(monkeypatch, project, table):
    """When this fails, add a plain command for the entry to RULES in guard_cases.py."""
    commands = guard_cases.RULES + [way.replace("CMD", "git push") for way in guard_cases.WAYS]
    entries, missed = getattr(guard_core, table), []
    env = {**compare_guard.fixed_env(project.parent), "CLAUDE_PLUGIN_ROOT": str(project.parent / "plugin")}

    def refused(command, role):
        return not guard_core.decide(guard_core.NormalizedEvent("shell", role, True, command=command, cwd=str(project)), env=env).allowed

    for entry in entries:
        words = entry if isinstance(entry, tuple) else (entry,)
        asked = [(command, role) for command in commands if all(word in command for word in words) for role in ("surgeon-reviewer", "fullstack-developer")]
        before = [case for case in asked if refused(*case)]
        monkeypatch.setattr(guard_core, table, entries - {entry})
        if all(refused(*case) for case in before):
            missed.append(entry)
        monkeypatch.setattr(guard_core, table, entries)
    assert missed == []


RULE_MISTAKES = {
    "git options that take a value": ('{"-C", "-c", "--git-dir"', '{"-C", "--git-dir"', "git -c a=b push"),
    "git submodule": ('if sub == "submodule"', 'if sub == "no-submodule"', "git submodule update"),
    "an edit without a path": ('return Deny(f"{event.role} cannot {event.tool_kind} file with', 'return Allow() or Deny(f"{event.role} cannot {event.tool_kind} file with', ""),
    "claude command": ('base in ("claude", "codex", "agy")', 'base in ()', "claude -p hi"),
    "links to protected files": ("for cand in (os.path.abspath(full), os.path.realpath(full)):", "for cand in (os.path.abspath(full),):", "src/link.json"),
    "the installed plugin": ('        os.path.join(ws, ".agents", "plugins", "firstwright"),\n', "", ".agents/plugins/firstwright/x.py"),
    "the user's Antigravity folder": (', os.path.join(home, ".gemini", "config"),', ",", "git add ~/.gemini/config/hooks.json"),
}


def test_rules_that_are_gone_fail(only_rules_and_paths, compare):
    """All in one run, to save time: each rule has cases that no other one refuses."""
    code, out = compare(*((old, new) for old, new, _ in RULE_MISTAKES.values()))
    assert code == 1
    assert [name for name, (_, _, case) in RULE_MISTAKES.items() if f" {json.dumps(case)}\n" not in out] == []


# --- intended loosening, errors and git, with a few cases ---------------------

ALLOW_PUSH = ('"commit", "push", "pull"', '"commit", "pull"')
PUSH = {"roles": ["fullstack-developer"], "kind": "shell", "case": "git push", "reason": "the developer may push now"}


def test_a_loosened_case_is_shown_with_its_roles_and_old_reason(few_cases, compare):
    code, out = compare(ALLOW_PUSH)
    assert code == 1
    assert "Compared 5 cases for 5 roles" in out
    assert 'shell "git push"' in out and "surgeon-reviewer" in out and "Git mutation `git push`" in out
    assert "gh pr merge" not in out


def test_an_intended_entry_covers_only_its_own_case_and_roles(few_cases, compare):
    code, out = compare(ALLOW_PUSH, intended=[PUSH])
    assert code == 1 and "9 loosened" in out


@pytest.mark.parametrize("entries", [
    [{**PUSH, "roles": "all"}, {**PUSH, "roles": "all", "case": "git push --tags"}],
    [{"roles": "all", "kind": "shell", "prefix": "git push", "reason": "all roles may push now"}],
])
def test_intended_entries_make_loosened_cases_pass(few_cases, compare, entries):
    code, out = compare(ALLOW_PUSH, intended=entries)
    assert code == 0, out
    assert "may push now" in out and "can be deleted" not in out


@pytest.mark.parametrize("change", [
    {"reason": None}, {"reason": ""}, {"reason": "ok"}, {"case": ""}, {"roles": []}, {"prefix": "git"}, {"kind": "bash"},
])
def test_a_wrong_intended_entry_is_an_error(few_cases, compare, change):
    entry = {key: value for key, value in {**PUSH, **change}.items() if value is not None}
    code, out = compare(ALLOW_PUSH, intended=[entry])
    assert code == 2 and "entry 1" in out


def test_an_unused_intended_entry_is_reported_and_passes(few_cases, compare):
    code, out = compare(intended=[PUSH])
    assert code == 0
    assert "can be deleted" in out and "git push" in out


def test_an_intended_entry_that_the_base_has_too_no_longer_counts(few_cases, compare, tmp_path):
    """It was for an earlier change. Otherwise it would allow the same loosening again, years later."""
    entry = {"roles": "all", "kind": "shell", "prefix": "git push", "reason": "all roles may push now"}
    base = plugin_copy(tmp_path / "base")
    (base / "scripts").mkdir()
    (base / "scripts" / "guard_intended.json").write_text(json.dumps([entry]), encoding="utf-8")
    code, out = compare(ALLOW_PUSH, intended=[entry], args=["--base-dir", str(base)])
    assert code == 1 and "10 loosened" in out and "can be deleted" in out
    shutil.rmtree(tmp_path / "new")
    code, out = compare(ALLOW_PUSH, intended=[{**entry, "reason": "allowed again, for a new reason"}], args=["--base-dir", str(base)])
    assert code == 0, out


def test_newly_refused_cases_are_counted_and_listed_on_request(few_cases, compare, tmp_path):
    refuse_ls = ('    if base == "git":\n', '    if base == "ls":\n        return "No listing."\n    if base == "git":\n')
    code, out = compare(refuse_ls)
    assert code == 0 and "Newly refused: 5" in out and "No listing." not in out
    shutil.rmtree(tmp_path / "new")
    code, out = compare(refuse_ls, args=["--list-refused"])
    assert code == 0 and 'shell "ls"' in out and "No listing." in out


def test_cases_that_the_base_never_refuses_are_an_error(monkeypatch, compare):
    monkeypatch.setattr(guard_cases, "all_cases", lambda: [("shell", "ls"), ("edit", "src/app.py")])
    code, out = compare()
    assert code == 2 and "fullstack-developer" in out


def test_an_unknown_ref_is_an_error(capsys):
    assert compare_guard.main(["--base", "no-such-ref"]) == 2
    assert "no-such-ref" in capsys.readouterr().err


def test_the_working_tree_is_compared_with_a_commit_and_stays_as_it_is(tmp_path):
    repo = plugin_copy(tmp_path / "repo")
    shutil.copytree(REPO_ROOT / "scripts", repo / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    with open(repo / "scripts" / "guard_cases.py", "a", encoding="utf-8") as cases:
        cases.write("\n\ndef all_cases():\n    return [('shell', 'git push')]\n")

    def git(*args):
        command = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args]
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout

    intended = repo / "scripts" / "guard_intended.json"
    intended.write_text(json.dumps([{**PUSH, "roles": "all"}]), encoding="utf-8")  # in the base too, so it does not count
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "base")
    guard = repo / "plugins" / "firstwright" / "scripts" / "guard_core.py"
    guard.write_text(guard.read_text(encoding="utf-8").replace(*ALLOW_PUSH), encoding="utf-8")
    before = git("status", "--porcelain")

    command = [sys.executable, "-B", str(repo / "scripts" / "compare_guard.py"), "--base", "HEAD"]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 1, result.stderr
    assert 'shell "git push"' in result.stdout
    assert git("status", "--porcelain") == before == " M plugins/firstwright/scripts/guard_core.py\n"
