"""Tests for adapters/remove_old_install.py: list and remove what the old script installers wrote.

Every run gets a temp home, a temp Codex home and a temp Antigravity user folder. The names
have a space in them, as real ones can. The codex and agy commands are fakes, and unless a
test says otherwise they answer that the plugin is on.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

import pytest

from conftest import REPO_ROOT, fake_command
from test_codex_setup import FAKE_CODEX, _hooks, _listed

ADAPTERS = REPO_ROOT / "adapters"
SCRIPT = ADAPTERS / "remove_old_install.py"
FIXTURES = Path(__file__).parent / "fixtures"
RELEASES = {
    "codex": FIXTURES / "unmarked_codex_roles",
    "antigravity": FIXTURES / "unmarked_antigravity_installs",
}
TOOLS = tuple(RELEASES)
# Every released set of files, and the installer as it is now.
INSTALLS = [(tool, path.name) for tool in TOOLS for path in sorted(RELEASES[tool].iterdir())]
INSTALLS += [(tool, "current") for tool in TOOLS]
REVIEWER = "fw-surgeon-reviewer"
SUFFIX = {"codex": ".toml", "antigravity": ".md"}
PLUGINS = {"codex": "user codex/plugins", "antigravity": "user agy/plugins"}
AGY_HOOK = "python3 /clone/firstwright/adapters/antigravity/agy_hooks.py session-start"
AGY_PLUGIN = {"name": "firstwright", "enabled": True, "version": "1", "source": "x", "path": str(REPO_ROOT)}


@pytest.fixture
def box(tmp_path):
    """The folder that the tests compare. The fake commands are beside it, in bin."""
    for name in ("bin", "box", "box/home", "box/project"):
        (tmp_path / name).mkdir()
    _fake_codex(tmp_path / "box", _listed(_hooks("trusted")))
    _fake_agy(tmp_path / "box", [AGY_PLUGIN])
    return tmp_path / "box"


def _fake_command(box: Path, name: str, text: str | None) -> None:
    """Put a command on the PATH, or take it away."""
    path = box.parent / "bin" / name
    if text is None:
        path.unlink()
    else:
        fake_command(path, text)


def _fake_codex(box: Path, reply: dict | str | None) -> None:
    _fake_command(box, "codex", None if reply is None else FAKE_CODEX.format(python=sys.executable, reply=reply))


def _fake_agy(box: Path, reply: object, code: int = 0) -> None:
    """An agy whose plugin list is this text, or this data as JSON."""
    text = reply if isinstance(reply, str) else json.dumps(reply)
    script = f'#!/bin/sh\n[ "$*" = "plugin list --json" ] || exit 9\nprintf "%s" {shlex.quote(text)}\nexit {code}\n'
    _fake_command(box, "agy", None if reply is None else script)


def _folders(box: Path, tool: str) -> dict[str, Path]:
    """Where the old installer wrote, by level."""
    if tool == "codex":
        return {"project": box / "project" / ".codex", "user": box / "user codex"}
    return {"project": box / "project" / ".agents", "user": box / "user agy"}


def _python(box: Path, *args: object, cwd: Path | None = None, **env: str) -> subprocess.CompletedProcess:
    base = {
        "HOME": str(box / "home"),
        "CODEX_HOME": str(box / "user codex"),
        "FIRSTWRIGHT_AGY_USER_DIR": str(box / "user agy"),
        "PATH": f"{box.parent / 'bin'}:/usr/bin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",  # Apple's Python writes bytecode under HOME
    }
    return subprocess.run(
        [sys.executable, *map(str, args)],
        env={**base, **env},
        cwd=cwd or box / "project",
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _clean(box: Path, tool: str, *args: object, cwd: Path | None = None, **env: str) -> str:
    proc = _python(box, SCRIPT, tool, *args, cwd=cwd, **env)
    assert (proc.returncode, proc.stderr) == (0, "")
    return proc.stdout


def _refused(box: Path, tool: str, *args: object) -> str:
    before = _tree(box)
    proc = _python(box, SCRIPT, tool, *args)
    assert (proc.returncode, proc.stdout) == (2, "")
    assert proc.stderr.startswith("Error: ") and "Traceback" not in proc.stderr
    assert _tree(box) == before
    return proc.stderr


def _install(box: Path, tool: str, version: str = "current", levels: tuple = ("project", "user"), **env: str) -> None:
    """Install firstwright the old way, with the files of that version."""
    for level in levels:
        proc = _python(box, ADAPTERS / tool / "install.py", "--scope", level, **env)
        assert proc.returncode == 0, proc.stderr
        if version == "current":
            continue
        folder, release = _folders(box, tool)[level], RELEASES[tool] / version
        if tool == "codex":
            shutil.copytree(release, folder / "agents", dirs_exist_ok=True)
        else:
            shutil.copytree(release / "agents", folder / "agents", dirs_exist_ok=True)
            data = _load(folder / "hooks.json")
            _save(folder / "hooks.json", {**data, **_load(release / "hooks.json")})


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _tree(folder: Path) -> dict[str, object]:
    """Everything below folder: links by target, files by bytes, mode and time."""
    found: dict[str, object] = {}
    for path in folder.rglob("*"):
        name = path.relative_to(folder).as_posix()
        if path.is_symlink():
            found[name] = os.readlink(path)
        elif path.is_file():
            info = path.stat()
            found[name] = (path.read_bytes(), info.st_mode, info.st_mtime_ns)
        else:
            found[name] = "folder"
    return found


def _content(folder: Path) -> dict[str, object]:
    """Every file by content; JSON by its data and the order of its keys."""
    return {
        name: json.loads(value[0], object_pairs_hook=list) if name.endswith(".json") else value[0]
        for name, value in _tree(folder).items()
        if isinstance(value, tuple)
    }


def _add_the_users_own_files(box: Path, tool: str) -> None:
    for level, folder in _folders(box, tool).items():
        mine = {"type": "command", "command": f"python3 ~/{level}/café.py", "timeout": 3}
        if tool == "codex":
            groups = {"PreToolUse": [{"matcher": "Bash", "hooks": [mine]}], "Stop": [{"hooks": [mine]}], "Other": []}
            _save(folder / "hooks.json", {"note": "mine", "hooks": groups})
        else:
            _save(folder / "hooks.json", {"zebra": {"PreToolUse": [{"matcher": "x", "hooks": [mine]}]}, "ant": {}})
            (folder / "agents" / "hooks").mkdir(parents=True)
            (folder / "agents" / "hooks" / "mine.hooks.json").write_text("{}\n", encoding="utf-8")
        for name in ("agents/mine", "agents/fw-mine", "agents/notes"):
            path = folder / f"{name}{SUFFIX[tool]}"
            path.parent.mkdir(exist_ok=True)
            path.write_text("my own role\n", encoding="utf-8")
        (folder / "config.toml").write_text('model = "mine"\n', encoding="utf-8")
    # An installed plugin has the same files, and the policy in AGENTS.md may serve another tool.
    for plugins in (PLUGINS[tool], "project/.agents/plugins"):
        plugin = box / plugins / "firstwright"
        shutil.copytree(REPO_ROOT / "agents", plugin / "agents")
        shutil.copy2(REPO_ROOT / "hooks.json", plugin / "hooks.json")
    shutil.copy2(REPO_ROOT / "AGENTS.md", box / "project" / "AGENTS.md")


# --- List and remove ---


@pytest.mark.parametrize(("tool", "version"), INSTALLS)
def test_only_the_old_install_goes_and_everything_else_stays(box, tool, version):
    _add_the_users_own_files(box, tool)
    before = _content(box)
    _install(box, tool, version)
    installed = _tree(box)

    listed = _clean(box, tool)
    assert _tree(box) == installed
    for folder in _folders(box, tool).values():
        assert str(folder / "hooks.json") in listed
    assert str(_folders(box, tool)["project"] / "agents" / f"{REVIEWER}{SUFFIX[tool]}") in listed
    assert "--remove" in listed and "AGENTS.md" in listed
    assert "fw-mine" not in listed

    _clean(box, tool, "--remove")
    after = _content(box)
    if tool == "codex":  # the roles in the Codex home belong to the new setup
        roles = {name: after.pop(name) for name in list(after) if name.startswith("user codex/agents/fw-") and name not in before}
        assert len(roles) == 5
    assert after == before

    again = _tree(box)
    assert "No old" in _clean(box, tool, "--remove")
    assert _tree(box) == again


@pytest.mark.parametrize("tool", TOOLS)
def test_an_install_without_other_files_leaves_no_file_behind(box, tool):
    _install(box, tool)
    _clean(box, tool, "--remove")
    left = {name for name in _tree(box) if "user codex/agents" not in name}
    assert left == {"home", "project", *(str(f.relative_to(box)) for f in _folders(box, tool).values())}


@pytest.mark.parametrize("tool", TOOLS)
def test_nothing_left_over_is_said_plainly_and_nothing_is_written(box, tool):
    assert _clean(box, tool).startswith("No old ")
    assert set(_tree(box)) == {"home", "project"}


@pytest.mark.parametrize("tool", TOOLS)
def test_only_the_named_tool_is_handled(box, tool):
    other = next(name for name in TOOLS if name != tool)
    _install(box, other)
    before = _tree(box)
    assert _clean(box, tool, "--remove").startswith("No old ")
    assert _tree(box) == before


@pytest.mark.parametrize("tool", TOOLS)
def test_the_project_can_be_named(box, tool):
    _install(box, tool, levels=("project",))
    _clean(box, tool, "--project", box / "project", "--remove", cwd=box / "home")
    assert not _content(box / "project")
    assert "not a folder" in _refused(box, tool, "--project", box / "missing")


@pytest.mark.parametrize("tier", ["flash_lite", "pro"])
@pytest.mark.parametrize("version", ["5600680", "ca70269", "current"])
def test_an_antigravity_role_with_another_model_tier_is_still_ours(box, version, tier):
    _install(box, "antigravity", version, levels=("project",))
    if version == "current":
        args = ("--role-model", f"default={tier}")
        assert _python(box, ADAPTERS / "antigravity" / "install.py", *args).returncode == 0
    else:
        for path in (box / "project" / ".agents" / "agents").glob("*.md"):
            lines = path.read_text(encoding="utf-8").split("\n")
            lines[5] = f"model: {tier}"
            path.write_text("\n".join(lines), encoding="utf-8")
    _clean(box, "antigravity", "--remove")
    assert not _content(box)


def _guards(box: Path, tool: str) -> Counter:
    """How often each of our hooks runs, over the user's, the project's and the plugin's hook files."""
    folders = _folders(box, tool).values()
    if tool == "codex":
        files = [REPO_ROOT / "adapters" / "codex" / "hooks.json", *(folder / "hooks.json" for folder in folders)]
    else:
        roots = [REPO_ROOT, *folders]
        files = [root / "hooks.json" for root in roots]
        files += [path for root in roots for path in (root / "agents" / "hooks").glob("*.json")]
    text = "\n".join(path.read_text(encoding="utf-8") for path in files if path.is_file())
    commands = [line.split(f"adapters/{tool}/")[1] for line in text.splitlines() if '"command": ' in line]
    return Counter(command.replace("\\", "").replace('"', "").strip(" ,") for command in commands)


@pytest.mark.parametrize("tool", TOOLS)
def test_each_action_is_guarded_twice_or_more_before_and_exactly_once_after(box, tool):
    _install(box, tool)
    before = _guards(box, tool)
    guards = [name for name in before if "_guard.py" in name]
    assert len(guards) == (1 if tool == "codex" else 5)
    assert set(before.values()) == {3}

    _clean(box, tool, "--remove")
    after = _guards(box, tool)
    assert set(after) == set(before) and set(after.values()) == {1}


# --- What is kept ---


@pytest.mark.parametrize(("tool", "version"), INSTALLS)
def test_an_edited_role_is_kept_and_reported(box, tool, version):
    _install(box, tool, version, levels=("project",))
    folder = _folders(box, tool)["project"]
    role = folder / "agents" / f"{REVIEWER}{SUFFIX[tool]}"
    role.write_bytes(role.read_bytes() + b"\n# mine\n")
    want = {role.relative_to(box).as_posix()}
    if tool == "antigravity":  # without this file the role that stays would have no guard
        want.add(f"project/.agents/agents/hooks/{REVIEWER}.hooks.json")
    kept = {name: value for name, value in _tree(box).items() if name in want}

    assert str(role) in _clean(box, tool).split("Keeps:")[1]
    assert str(role) in _clean(box, tool, "--remove").split("Kept:")[1]
    assert {name: value for name, value in _tree(box).items() if value != "folder"} == kept
    assert "Nothing to remove" in _clean(box, tool)


@pytest.mark.parametrize("tool", TOOLS)
def test_a_role_that_is_not_ours_is_kept_and_reported(box, tool):
    role = _folders(box, tool)["project"] / "agents" / f"{REVIEWER}{SUFFIX[tool]}"
    role.parent.mkdir(parents=True)
    role.write_text("my own reviewer\n", encoding="utf-8")
    before = _tree(box)
    assert str(role) in _clean(box, tool, "--remove")
    assert _tree(box) == before


MIXED = {
    "another command": {"Stop": [{"type": "command", "command": "python3 mine.py"}]},
    "a longer command": {"Stop": [{"type": "command", "command": f"{AGY_HOOK} && python3 mine.py"}]},
    "a substitution": {"Stop": [{"type": "command", "command": AGY_HOOK.replace("/clone", "/$(mine)")}]},
    "our path as an argument": {"Stop": [{"type": "command", "command": AGY_HOOK.replace(" ", " mine.py ", 1)}]},
    "a handler without a command": {"Stop": [{"type": "prompt", "prompt": "mine"}]},
    "a handler inside a group": {"PreToolUse": [{"matcher": "x", "hooks": [{"type": "command", "command": "mine"}]}]},
    "another shape": {"enabled": True},
}


@pytest.mark.parametrize("extra", MIXED.values(), ids=MIXED.keys())
def test_an_antigravity_group_with_anything_else_in_it_is_kept(box, extra):
    _install(box, "antigravity", levels=("user",))
    folder = box / "user agy"
    role_hooks = folder / "agents" / "hooks" / f"{REVIEWER}.hooks.json"
    for path, group in ((folder / "hooks.json", "firstwright"), (role_hooks, "firstwright-role-guard")):
        data = _load(path)
        data[group] = {**data[group], **extra}
        _save(path, data)
    before = _content(box)

    out = _clean(box, "antigravity", "--remove").split("Kept:")[1]
    assert str(folder / "hooks.json") in out and str(role_hooks) in out
    names = {"user agy/hooks.json", f"user agy/agents/hooks/{REVIEWER}.hooks.json"}
    assert _content(box) == {name: before[name] for name in names}


# --- The user's folder inside the project ---


@pytest.mark.parametrize("inside", ["home", "project"])
def test_a_project_folder_that_is_the_codex_home_keeps_its_roles(box, inside):
    codex_home = str(box / inside / ".codex")
    _install(box, "codex", levels=("user",), CODEX_HOME=codex_home)
    before = _content(box)
    env = {"CODEX_HOME": "" if inside == "home" else codex_home}
    assert "Kept:" not in _clean(box, "codex", "--remove", cwd=box / inside, **env)
    del before[f"{inside}/.codex/hooks.json"]
    assert len(before) == 5
    assert _content(box) == before


def test_a_linked_codex_home_is_recognized(box):
    _install(box, "codex", levels=("project",))
    (box / "user codex").symlink_to(box / "project" / ".codex")
    _clean(box, "codex", "--remove")
    assert len(_content(box)) == 5


def test_an_antigravity_user_folder_inside_the_project_is_cleaned_once(box):
    folder = str(box / "project" / ".agents")
    _install(box, "antigravity", levels=("user",), FIRSTWRIGHT_AGY_USER_DIR=folder)
    listed = _clean(box, "antigravity", FIRSTWRIGHT_AGY_USER_DIR=folder)
    assert listed.count(f"{REVIEWER}.md") == 1
    _clean(box, "antigravity", "--remove", FIRSTWRIGHT_AGY_USER_DIR=folder)
    assert not _content(box)


# --- Links ---


# Where links may lead: a project's only inside the project, the user's anywhere.
LINKS = {"project": "project", "user": "."}


@pytest.mark.parametrize("level", LINKS)
@pytest.mark.parametrize("tool", TOOLS)
def test_a_linked_hooks_file_is_changed_through_the_link_and_keeps_its_mode(box, tool, level):
    _install(box, tool, levels=(level,))
    path = _folders(box, tool)[level] / "hooks.json"
    real = path.rename(box / LINKS[level] / "dotfiles.json")
    real.chmod(0o640)
    path.symlink_to(real)
    for args in ((), ("--remove",)):
        [line] = [line for line in _clean(box, tool, *args).splitlines() if str(path) in line]
        assert str(real) in line
    assert path.is_symlink() and real.stat().st_mode & 0o777 == 0o640
    assert _load(real) == ({"hooks": {}} if tool == "codex" else {})
    assert _clean(box, tool).startswith("No old ")


@pytest.mark.parametrize(("tool", "level"), [("codex", "project"), ("antigravity", "project"), ("antigravity", "user")])
def test_a_linked_role_or_agents_folder(box, tool, level):
    _install(box, tool, levels=(level,))
    agents, target = _folders(box, tool)[level] / "agents", box / LINKS[level]
    real = agents.rename(target / "dotfiles")
    agents.symlink_to(real)
    role = real / f"{REVIEWER}{SUFFIX[tool]}"
    role.rename(target / "role")
    role.symlink_to(target / "role")
    [line] = [line for line in _clean(box, tool, "--remove").splitlines() if str(agents / role.name) in line]
    assert str(role) in line and str(target / "role") in line
    assert agents.is_symlink() and real.is_dir()
    assert set(_content(box)) == {(target / "role").relative_to(box).as_posix()}


# --- Project links that lead out of the project ---


@pytest.mark.parametrize("part", ["", "agents", "hooks.json", "role"])
@pytest.mark.parametrize("tool", TOOLS)
def test_a_project_link_to_another_project_is_left_alone(box, tool, part):
    other = (box / "project").rename(box / "other project")
    (box / "project").mkdir()
    assert _python(box, ADAPTERS / tool / "install.py", cwd=other).returncode == 0
    name = Path(_folders(box, tool)["project"].name) / part.replace("role", f"agents/{REVIEWER}{SUFFIX[tool]}")
    link = box / "project" / name
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(other / name)
    before = _tree(box)
    out = _clean(box, tool, "--remove")
    assert _tree(box) == before
    assert str(link) in out and str(other / name) in out and "outside the project" in out


def test_a_project_plugins_link_does_not_protect_a_user_role(box):
    _install(box, "antigravity", levels=("user",))
    link = box / "project" / ".agents" / "plugins"
    link.parent.mkdir()
    link.symlink_to(box / "user agy" / "agents" / f"{REVIEWER}.md")
    assert "Kept:" not in _clean(box, "antigravity", "--remove")
    assert link.is_symlink() and not _content(box)


@pytest.mark.parametrize("project", ["project", "."], ids=["home outside", "home inside"])
def test_a_linked_role_in_the_codex_home_stays(box, project):
    _install(box, "codex", levels=("user",))
    agents = box / "user codex" / "agents"
    role = agents / f"{REVIEWER}.toml"
    role.symlink_to(role.rename(box / "role.toml"))
    (box / project / ".codex").mkdir()
    (box / project / ".codex" / "agents").symlink_to(agents)
    out = _clean(box, "codex", "--remove", "--project", box / project)
    assert role.is_symlink() and len(list(agents.iterdir())) == 5
    assert str(box / project / ".codex" / "agents") in out


@pytest.mark.parametrize("tool", TOOLS)
def test_a_link_that_leads_to_itself_changes_nothing(box, tool):
    folder = _folders(box, tool)["project"]
    folder.symlink_to(folder)
    before = _tree(box)
    assert "Traceback" not in _python(box, SCRIPT, tool, "--remove").stderr
    assert _tree(box) == before


# --- Hook files that a role still uses ---


def _role_hooks(box: Path, level: str) -> Path:
    return _folders(box, "antigravity")[level] / "agents" / "hooks" / f"{REVIEWER}.hooks.json"


def _edit_the_users_reviewer(box: Path) -> Path:
    role = box / "user agy" / "agents" / f"{REVIEWER}.md"
    role.write_bytes(role.read_bytes() + b"\nmine\n")
    return role


@pytest.mark.parametrize(
    ("level", "names", "reference"),
    [
        ("project", "project", "hooks/{name}"),
        ("user", "user", "hooks/{name}"),
        ("user", "user", "hooks/link.json"),
        ("project", "user", '"{folder}/{name}"'),
        ("project", "user", "{folder}/{name}"),
        ("user", "project", "[hooks/other.json, {folder}/{name}]"),
    ],
)
def test_hooks_that_the_users_own_role_names_are_kept(box, level, names, reference):
    _install(box, "antigravity")
    hooks = _role_hooks(box, names)
    (hooks.parent / "link.json").symlink_to(hooks)
    mine = _folders(box, "antigravity")[level] / "agents" / "my-reviewer.md"
    text = (mine.parent / f"{REVIEWER}.md").read_text(encoding="utf-8")
    named = reference.format(name=hooks.name, folder=hooks.parent)
    mine.write_text(text.replace(f"hooks/{hooks.name}", named), encoding="utf-8")

    kept = _clean(box, "antigravity", "--remove").split("Kept:")[1]
    assert str(hooks) in kept and "my-reviewer.md" in kept
    assert mine.is_file() and list(box.rglob("fw-*")) == [hooks]


@pytest.mark.parametrize(
    ("place", "reference"),
    [
        ("team/my-reviewer.md", "hooks/{name}"),
        ("my-reviewer.md", ".agents/agents/hooks/{name}"),
        ("my-reviewer.md", '["{folder}/a b/../{name}"]'),
    ],
    ids=["subfolder", "from-the-project-root", "list-with-a-space"],
)
def test_hooks_named_in_an_unusual_way_are_kept(box, place, reference):
    _install(box, "antigravity")
    hooks = _role_hooks(box, "project")
    agents = hooks.parents[1]
    mine = agents / place
    mine.parent.mkdir(exist_ok=True)
    text = (agents / f"{REVIEWER}.md").read_text(encoding="utf-8")
    named = reference.format(name=hooks.name, folder=hooks.parent)
    mine.write_text(text.replace(f"hooks/{hooks.name}", named), encoding="utf-8")

    kept = _clean(box, "antigravity", "--remove").split("Kept:")[1]
    assert str(hooks) in kept and "my-reviewer.md" in kept
    assert mine.is_file() and list(box.rglob("fw-*")) == [hooks]


def test_hooks_of_an_edited_user_role_stay_when_the_project_links_to_them(box):
    _install(box, "antigravity", levels=("user",))
    role = _edit_the_users_reviewer(box)
    link = box / "project" / ".agents" / "agents" / "hooks"
    link.parent.mkdir(parents=True)
    link.symlink_to(role.parent / "hooks")
    kept = _clean(box, "antigravity", "--remove").split("Kept:")[1]
    assert str(link) in kept and str(_role_hooks(box, "user")) in kept
    assert role.is_file() and _role_hooks(box, "user").is_file()


def test_hooks_of_an_edited_user_role_stay_when_they_are_in_the_project(box):
    _install(box, "antigravity")
    role = _edit_the_users_reviewer(box)
    shutil.rmtree(role.parent / "hooks")
    (role.parent / "hooks").symlink_to(_role_hooks(box, "project").parent)
    _clean(box, "antigravity", "--remove")
    assert role.is_file() and _role_hooks(box, "user").is_file()


def test_hooks_of_a_protected_role_are_kept(box):
    _install(box, "antigravity", levels=("project",))
    role = box / "project" / ".agents" / "agents" / f"{REVIEWER}.md"
    (box / "project" / ".agents" / "plugins").symlink_to(role)
    _clean(box, "antigravity", "--remove")
    assert role.is_file() and _role_hooks(box, "project").is_file()


# --- The plugin's guard must be on before anything goes ---


CODEX_NOT_ON = {"off": _listed(_hooks("untrusted")), "no plugin": _listed([]), "unknown": "not json", "no codex": None}
AGY_NOT_ON = {
    "missing": [{**AGY_PLUGIN, "name": "other"}],
    "disabled": [{**AGY_PLUGIN, "enabled": False}],
    "not clearly enabled": [{**AGY_PLUGIN, "enabled": "true"}],
    "another path": [{**AGY_PLUGIN, "path": str(REPO_ROOT / "plugins")}],
    "no path": [{"name": "firstwright", "enabled": True}],
    "another shape": {"plugins": [AGY_PLUGIN]},
    "strange entries": [None, "firstwright"],
    "not json": "firstwright (enabled)",
    "no agy": None,
}


def _is_refused_for_the_guard(box: Path, tool: str) -> None:
    _install(box, tool)
    assert "Would remove:" in _clean(box, tool)
    error = _refused(box, tool, "--remove")
    assert "only guard" in error and "Nothing was changed" in error and "Next:" in error


@pytest.mark.parametrize("reply", CODEX_NOT_ON.values(), ids=CODEX_NOT_ON.keys())
def test_codex_removal_is_refused_unless_the_plugin_hooks_are_approved(box, reply):
    _fake_codex(box, reply)
    _is_refused_for_the_guard(box, "codex")


@pytest.mark.parametrize("reply", AGY_NOT_ON.values(), ids=AGY_NOT_ON.keys())
def test_antigravity_removal_is_refused_unless_this_plugin_is_enabled(box, reply):
    _fake_agy(box, reply)
    _is_refused_for_the_guard(box, "antigravity")


def test_an_agy_that_fails_is_a_refusal(box):
    _fake_agy(box, [AGY_PLUGIN], code=1)
    _is_refused_for_the_guard(box, "antigravity")


def test_an_agy_that_does_not_answer_is_a_refusal(box, monkeypatch):
    # The child holds the output open, as the real command behind a wrapper script would.
    _fake_command(box, "agy", "#!/bin/sh\nsleep 30 &\nsleep 30\n")
    monkeypatch.setenv("PATH", f"{box.parent / 'bin'}:/usr/bin:/bin")
    spec = importlib.util.spec_from_file_location("remove_old_install", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)  # dataclasses looks its module up
    spec.loader.exec_module(module)
    start = time.monotonic()
    assert module.agy_plugin_is_on(timeout=0.5) is False
    assert time.monotonic() - start < 10


def test_the_antigravity_plugin_may_be_listed_by_a_linked_path(box):
    _install(box, "antigravity")
    (box / "plugin").symlink_to(REPO_ROOT)
    _fake_agy(box, [{**AGY_PLUGIN, "name": "other"}, {**AGY_PLUGIN, "path": str(box / "plugin")}])
    assert "Removed:" in _clean(box, "antigravity", "--remove")


@pytest.mark.parametrize("tool", TOOLS)
def test_nothing_to_remove_needs_no_plugin(box, tool):
    _fake_codex(box, None)
    _fake_agy(box, None)
    assert _clean(box, tool, "--remove").startswith("No old ")


@pytest.mark.parametrize("tool", TOOLS)
def test_a_shortened_remove_option_is_refused(box, tool):
    _install(box, tool)
    before = _tree(box)
    assert _python(box, SCRIPT, tool, "--rem").returncode == 2
    assert _tree(box) == before


# --- Output ---


@pytest.mark.parametrize("tool", TOOLS)
def test_control_characters_are_never_printed(box, tool):
    path = _folders(box, tool)["project"] / "hooks.json"
    path.parent.mkdir()
    path.write_text('{"\\u001b[2Jx\\nRemoved:": 1, "\\u001b[2Jx\\nRemoved:": 2}', encoding="utf-8")
    error = _refused(box, tool)
    assert len(error.splitlines()) == 1 and "\x1b" not in error and "\\x1b[2Jx\\nRemoved:" in error

    project = box / "pro\x1b[2J\nject"
    project.mkdir()
    (project / path.parent.name).symlink_to(box / "home")
    out = _clean(box, tool, "--project", project)
    assert "\x1b" not in out and "pro\\x1b[2J\\nject" in out
    assert "\x1b" not in _refused(box, tool, "--project", project / "missing")


def test_the_antigravity_folder_must_be_a_full_path_or_start_with_a_tilde(box):
    for script, *args in ((SCRIPT, "antigravity"), (ADAPTERS / "antigravity" / "install.py", "--scope", "user")):
        proc = _python(box, script, *args, FIRSTWRIGHT_AGY_USER_DIR="relative")
        assert proc.returncode == 2 and proc.stderr.startswith("Error: ")
        assert "FIRSTWRIGHT_AGY_USER_DIR must be a full path" in proc.stderr
        assert set(_tree(box)) == {"home", "project"}
    _install(box, "antigravity", levels=("user",), FIRSTWRIGHT_AGY_USER_DIR="~/my agy")
    assert (box / "home" / "my agy" / "hooks.json").is_file()
    assert "Removed:" in _clean(box, "antigravity", "--remove", FIRSTWRIGHT_AGY_USER_DIR="~/my agy")
    assert not _content(box)


@pytest.mark.parametrize("tool", TOOLS)
def test_a_removal_that_stops_partway_says_what_is_gone_and_can_be_finished(box, tool):
    env = {"CODEX_HOME": str(box / "user\ncodex"), "FIRSTWRIGHT_AGY_USER_DIR": str(box / "user\nagy")}
    _install(box, tool, **env)
    folder = _folders(box, tool)["project"]
    command =box.parent / "bin" / {"codex": "codex", "antigravity": "agy"}[tool]
    real = command.rename(command.with_name("real"))
    command.with_name(f"{command.name}.script").rename(command.with_name("real.script"))
    # Another program takes a hooks file away after the plan is made.
    takes_away = f"rm -f {shlex.quote(str(folder / 'hooks.json'))}"
    _fake_command(box, command.name, f'#!/bin/sh\n{takes_away}\nexec {shlex.quote(str(real))} "$@"\n')

    proc = _python(box, SCRIPT, tool, "--remove", **env)
    assert (proc.returncode, proc.stdout) == (2, "")
    role = folder / "agents" / f"{REVIEWER}{SUFFIX[tool]}"
    assert not role.exists()
    error, title, *removed, last = proc.stderr.splitlines()
    assert error.startswith("Error: ") and title == "Already removed:" and "again" in last
    assert any(str(role) in line for line in removed) and all(line.startswith("  - ") for line in removed)
    assert "othing was changed" not in proc.stderr

    _clean(box, tool, "--remove", **env)
    assert _clean(box, tool, **env).startswith("No old ")


@pytest.mark.parametrize("linked", ["folder", "file"])
def test_project_roles_that_the_codex_home_links_to_are_kept(box, linked):
    _install(box, "codex", levels=("project",))
    ours, home = box / "project" / ".codex" / "agents", box / "user codex"
    home.mkdir()
    if linked == "folder":
        (home / "agents").symlink_to(ours)
    else:
        (home / "agents").mkdir()
        (home / "agents" / f"{REVIEWER}.toml").symlink_to(ours / f"{REVIEWER}.toml")
    (home / "hooks.json").symlink_to(ours.parent / "hooks.json")
    _clean(box, "codex", "--remove")
    assert (home / "agents" / f"{REVIEWER}.toml").is_file()
    assert len(list(ours.iterdir())) == (5 if linked == "folder" else 1)
    assert _load(home / "hooks.json") == {"hooks": {}}


def test_an_installed_plugin_behind_a_link_is_not_touched(box):
    plugin = box / "user agy" / "plugins" / "firstwright"
    shutil.copytree(REPO_ROOT / "agents", plugin / "agents")
    (box / "project" / ".agents").mkdir()
    (box / "project" / ".agents" / "agents").symlink_to(plugin / "agents")
    before = _tree(box)
    _clean(box, "antigravity", "--remove")
    assert _tree(box) == before


# --- Files that cannot be changed safely ---


@pytest.mark.parametrize("level", ["project", "user"])
@pytest.mark.parametrize("content", [b"{broken", b"[]", b'{"a": 1, "a": 2}', b'{"a": "\xff"}'])
@pytest.mark.parametrize("tool", TOOLS)
def test_a_broken_hooks_file_stops_everything(box, tool, content, level):
    _install(box, tool)
    path = _folders(box, tool)[level] / "hooks.json"
    path.write_bytes(content)
    for args in ((), ("--remove",)):
        assert str(path) in _refused(box, tool, *args)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores folder permissions")
@pytest.mark.parametrize("tool", TOOLS)
def test_a_folder_that_cannot_be_changed_stops_everything(box, tool):
    _install(box, tool)
    folder = _folders(box, tool)["user"]
    folder.chmod(0o500)
    try:
        assert "outside the sandbox" in _refused(box, tool, "--remove")
    finally:
        folder.chmod(0o700)
