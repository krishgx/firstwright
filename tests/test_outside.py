"""Tests for outside.py: whether Codex and Antigravity can run a firstwright role with its limits.

Every test gets a temp home and a PATH that holds no real codex or agy.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR, fake_command

sys.path.insert(0, str(SCRIPTS_DIR))

import outside

ROLES = tuple(json.loads((PLUGIN_ROOT / "roles.json").read_text(encoding="utf-8"))["roles"])
REVIEWER = "surgeon-reviewer"
ON = {"hooks": "on", "session_role": True}
EVENTS = ("sessionStart", "preToolUse", "subagentStart", "subagentStop")

# Prints the answer for its arguments; "hang" leaves a child that holds the output open.
FAKE = """#!{python}
import json, subprocess, sys, time
args = " ".join(sys.argv[1:])
with open(__file__ + ".calls", "a") as file:
    file.write(args + "|" + repr(sys.stdin.read() if args != "app-server" else "") + "\\n")
if args == "app-server":
    for line in sys.stdin:
        message = json.loads(line)
        if "id" in message:
            result = {{"data": [{{"hooks": {hooks!r}}}]}} if message["method"] == "hooks/list" else {{}}
            print(json.dumps({{"id": message["id"], "result": result}}), flush=True)
code, out, err = {answers!r}.get(args, (9, "", "unknown command"))
if out == "hang":
    subprocess.Popen(["sleep", "60"])
    time.sleep(60)
print(err, file=sys.stderr)
print(out)
sys.exit(code)
"""


class Box:
    def __init__(self, root: Path):
        self.root, self.bin = root, root / "bin"
        self.codex_home, self.agy_plugin = root / "codex home", root / "home/.gemini/config/plugins/firstwright"

    def fake(self, name, answers):
        hooks = [{"pluginId": "firstwright@firstwright", "enabled": True, "trustStatus": "trusted", "eventName": e} for e in EVENTS]
        fake_command(self.bin / name, FAKE.format(python=sys.executable, answers=answers, hooks=hooks))

    def calls(self, name):
        path = self.bin / f"{name}.script.calls"
        return [line.split("|") for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def codex(self, login=(0, "", "Logged in using ChatGPT"), plugins=(9, "", "no such command")):
        self.fake("codex", {"login status": login, "plugin list": plugins})

    def codex_copy(self, state, version="1.0.0"):
        """An installed copy whose setup.py prints this for `state`, or that does not know `state`."""
        folder = self.codex_home / "plugins/cache/firstwright/firstwright" / version / "adapters/codex"
        folder.mkdir(parents=True)
        text = state if isinstance(state, str) else json.dumps(state)
        body = "sys.exit(2)" if state is None else f"print({text!r}) if sys.argv[1:] == ['state'] else sys.exit(3)"
        (folder / "setup.py").write_text(f"import sys\n{body}\n", encoding="utf-8")

    def agy(self, plugins="default", models=(0, "some-model\tSome Model", "")):
        if plugins == "default":
            plugins = [{"name": "other", "enabled": True}, {"name": "firstwright", "enabled": True, "path": str(self.agy_plugin)}]
        text = plugins if isinstance(plugins, str) else json.dumps(plugins)
        self.fake("agy", {"plugin list --json": (0, text, "a warning"), "models": models})

    def agy_copy(self):
        shutil.copytree(REPO_ROOT / "agents", self.agy_plugin / "agents")
        shutil.copytree(REPO_ROOT / "adapters/antigravity", self.agy_plugin / "adapters/antigravity")

    def tree(self):
        return {str(p): p.read_bytes() for top in (self.codex_home, self.root / "home") for p in top.rglob("*") if p.is_file()}


@pytest.fixture
def box(tmp_path, monkeypatch):
    for name in ("bin", "home", "project"):
        (tmp_path / name).mkdir()
    box = Box(tmp_path)
    monkeypatch.setenv("PATH", os.pathsep.join([str(box.bin), "/usr/bin", "/bin"]))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CODEX_HOME", str(box.codex_home))
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(PLUGIN_ROOT))
    monkeypatch.chdir(tmp_path / "project")
    return box


def not_ready(tool, role=REVIEWER):
    """The reason, checked to be one plain sentence."""
    ok, reason = outside.ready(tool, role)
    assert ok is False
    assert reason.endswith(".") and ". " not in reason and "\n" not in reason and "Traceback" not in reason
    return reason


# --- Codex ---


@pytest.mark.parametrize("role", ROLES)
def test_codex_is_ready_for_every_role_and_gets_no_input(box, role):
    box.codex()
    box.codex_copy(ON)
    assert outside.ready("codex", role) == (True, "")
    assert box.calls("codex") == [["login status", "''"]]


def test_codex_is_ready_with_this_checkout_installed_and_nothing_is_written(box):
    box.codex()
    version = box.codex_home / "plugins/cache/firstwright/firstwright/1.0.0"
    skip = shutil.ignore_patterns("__pycache__")
    shutil.copytree(REPO_ROOT / "adapters", version / "adapters", ignore=skip)
    shutil.copytree(PLUGIN_ROOT, version / "plugins/firstwright", ignore=skip)
    before = box.tree()
    assert outside.ready("codex", REVIEWER) == (True, "")
    assert box.tree() == before


def test_codex_without_its_command_is_not_ready(box):
    box.codex_copy(ON)
    assert "Install Codex" in not_ready("codex")


@pytest.mark.parametrize("login", [(0, "", "Not logged in"), (1, "", "Logged in"), (0, "some words", ""), (0, "", "")])
def test_codex_signed_out_is_not_ready(box, login):
    box.codex(login=login)
    box.codex_copy(ON)
    assert "codex login" in not_ready("codex")


def test_codex_without_firstwright_is_not_ready(box):
    box.codex()
    assert "Install firstwright in Codex" in not_ready("codex")


@pytest.mark.parametrize(
    ("state", "words"),
    [
        (None, "Update firstwright in Codex"),
        ("not json", "Update firstwright in Codex"),
        ("[]", "Update firstwright in Codex"),
        ({"hooks": "on"}, "Update firstwright in Codex"),
        ({"hooks": "on", "session_role": "yes"}, "Update firstwright in Codex"),
        ({"hooks": "off", "session_role": True}, "/hooks"),
        ({"hooks": "unknown", "session_role": True}, "did not say"),
        ({"session_role": True}, "did not say"),
    ],
)
def test_codex_needs_approved_hooks_and_the_session_role(box, state, words):
    box.codex()
    box.codex_copy(state)
    assert words in not_ready("codex")


def test_codex_with_several_copies_uses_the_newest(box):
    box.codex()
    box.codex_copy(None, "0.9.0")
    box.codex_copy(ON, "0.10.0")
    assert outside.ready("codex", REVIEWER) == (True, "")


def test_codex_with_several_copies_uses_the_one_that_codex_lists(box):
    row = "firstwright@firstwright  installed, enabled  0.9.0  /some/where"
    box.codex(plugins=(0, f"PLUGIN  STATUS  VERSION\nother@x  installed  0.10.0\n{row}", ""))
    box.codex_copy(None, "0.9.0")
    box.codex_copy(ON, "0.10.0")
    assert "Update firstwright in Codex" in not_ready("codex")


def test_a_relative_codex_home_is_not_ready(box, monkeypatch):
    box.codex()
    monkeypatch.setenv("CODEX_HOME", "relative")
    assert "CODEX_HOME" in not_ready("codex")


# --- Antigravity ---


@pytest.mark.parametrize("role", ROLES)
def test_antigravity_is_ready_for_every_role_and_gets_no_input(box, role):
    box.agy()
    box.agy_copy()
    before = box.tree()
    assert outside.ready("antigravity", role) == (True, "")
    assert box.calls("agy") == [["plugin list --json", "''"], ["models", "''"]]
    assert box.tree() == before


def test_antigravity_without_a_path_in_the_list_uses_its_plugin_folder(box):
    box.agy([{"name": "firstwright", "enabled": True}])
    box.agy_copy()
    assert outside.ready("antigravity", REVIEWER) == (True, "")


def test_antigravity_without_its_command_is_not_ready(box):
    box.agy_copy()
    assert "Install Antigravity" in not_ready("antigravity")


@pytest.mark.parametrize(
    ("plugins", "words"),
    [
        ([], "Install firstwright in Antigravity"),
        ([{"name": "firstwright", "enabled": False}], "Enable firstwright in Antigravity"),
        ([{"name": "firstwright", "enabled": "yes"}], "Enable firstwright in Antigravity"),
        ("not json", "agy plugin list"),
        ({"plugins": []}, "agy plugin list"),
        ([{"name": "firstwright", "enabled": True, "path": "/nowhere"}], "Update firstwright in Antigravity"),
    ],
)
def test_antigravity_needs_firstwright_as_an_enabled_plugin(box, plugins, words):
    box.agy(plugins)
    box.agy_copy()
    assert words in not_ready("antigravity")


@pytest.mark.parametrize("models", [(0, "", "Error: sign in to continue"), (1, "some-model\tSome Model", ""), (0, "", "")])
def test_antigravity_signed_out_is_not_ready(box, models):
    box.agy(models=models)
    box.agy_copy()
    assert "sign in" in not_ready("antigravity")


@pytest.mark.parametrize("missing", ["  - hooks/fw-surgeon-reviewer.hooks.json", "hooks", "guard", "role"])
def test_antigravity_needs_a_role_that_brings_its_guard(box, missing):
    box.agy()
    box.agy_copy()
    role = box.agy_plugin / "agents/fw-surgeon-reviewer.md"
    files = {"role": role, "hooks": role.parent / "hooks/fw-surgeon-reviewer.hooks.json",
             "guard": box.agy_plugin / "adapters/antigravity/agy_guard.py"}
    if missing in files:
        files[missing].unlink()
    else:  # the same words in the instructions do not count
        text = role.read_text(encoding="utf-8")
        role.write_text(text.replace(f"\n{missing}\n", "\n", 1) + f"\n{missing}\n", encoding="utf-8")
    assert "Update firstwright in Antigravity" in not_ready("antigravity")
    if missing != "guard":
        assert outside.ready("antigravity", "fullstack-developer") == (True, "")


# --- Both ---


@pytest.mark.parametrize(("tool", "command"), [("codex", "login status"), ("antigravity", "plugin list --json")])
def test_a_tool_that_hangs_is_ended_at_the_time_limit(box, monkeypatch, tool, command):
    box.fake("codex" if tool == "codex" else "agy", {command: (0, "hang", "")})
    monkeypatch.setattr(outside, "LIMIT", 1)
    start = time.monotonic()
    assert "no answer" in not_ready(tool)
    assert time.monotonic() - start < 20


def test_nothing_escapes_and_unknown_names_are_not_ready(box, monkeypatch):
    assert "nobody" in not_ready("codex", "nobody")
    assert "t3" in not_ready("t3")
    box.codex()

    def boom(*_args):
        raise RuntimeError("two\nlines. here")

    monkeypatch.setattr(outside, "_run", boom)
    assert "could not be checked" in not_ready("codex")


def test_command_line_checks_every_role_with_one_look_at_the_tool(box, capsys):
    box.agy()
    box.agy_copy()
    assert outside.main(["ready", "antigravity"]) == 0
    assert capsys.readouterr().out == "antigravity is ready.\n"
    assert len(box.calls("agy")) == 2

    (box.agy_plugin / "agents/fw-ui-designer.md").unlink()
    assert outside.main(["ready", "antigravity", "--json"]) == 1
    answer = json.loads(capsys.readouterr().out)
    assert (answer["tool"], answer["role"], answer["ready"]) == ("antigravity", None, False)
    assert "fw-ui-designer" in answer["reason"]
    assert outside.main(["ready", "antigravity", "--role", "firstwright:surgeon-reviewer", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "tool": "antigravity", "role": "firstwright:surgeon-reviewer", "ready": True, "reason": "",
    }


def test_the_script_runs_as_a_command(box):
    done = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "outside.py"), "ready", "codex"], capture_output=True, text=True, timeout=60, check=False
    )
    assert (done.returncode, done.stderr) == (1, "")
    assert done.stdout.startswith("codex is not ready: Install Codex")


@pytest.mark.parametrize("own", [
    f"{folder}/{name}" for folder in (".agents", ".agent", "_agents", "_agent")
    for name in ("hooks.json", "mcp_config.json", "plugins.json", "plugins/theirs/plugin.json")
])
def test_antigravity_is_not_started_where_the_project_brings_something_that_runs(box, monkeypatch, own):
    box.agy()
    box.agy_copy()
    project = box.root / "project"
    (project / ".git").mkdir()
    (project / "src").mkdir()
    monkeypatch.chdir(project / "src")
    # Harmless: skills, a list of plugins, and what the user has in their own home.
    for path in (project / ".agents/skills/a/SKILL.md", project / ".agents/plugins/marketplace.json", box.root / "home/.agents/hooks.json"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}", encoding="utf-8")
    assert outside.ready("antigravity", REVIEWER) == (True, "")
    path = project / own
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    assert "without asking you" in not_ready("antigravity")


def test_antigravity_does_not_take_a_plugin_of_the_project_for_ours(box):
    box.agy([{"name": "firstwright", "enabled": True, "path": str(box.root / "project/plugin")}])
    assert "belongs to this project" in not_ready("antigravity")
