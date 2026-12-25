"""Tests for the repository root as an installable plugin (files written by scripts/sync_plugins.py).

The hook tests run a copy of the package the way the tool runs it: each command exactly as
written, from the tool's working folder. Antigravity ignores a hook that exits non-zero, so a
wrong path there means no guard and no warning.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

from portable import PORTABLE_SKILLS

ROLES = ("fullstack-developer", "surgeon-reviewer", "test-automator", "ui-designer", "security-reviewer")
SKILL_COUNT = len(PORTABLE_SKILLS) + 1  # and firstwright-setup, which only the other tools get


def _copy_package(dest: Path, *, keep_links: bool = False) -> Path:
    """Copy what a commit of this tree would hold; Antigravity copies a linked folder as a real one."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    for name in filter(None, listed.split("\0")):
        src, target = REPO_ROOT / name, dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink() and keep_links:
            target.symlink_to(os.readlink(src))
        elif src.is_dir():
            shutil.copytree(src, target)
        elif src.is_file():
            shutil.copy2(src, target)
    return dest


@pytest.fixture(scope="module")
def package(tmp_path_factory):
    return _copy_package(tmp_path_factory.mktemp("installed plugin") / "first wright")


@pytest.fixture
def clean_env(tmp_path):
    """A temp home and no plugin variables, so nothing can come from the user's own setup."""
    home = tmp_path / "home"
    home.mkdir()
    path = os.pathsep.join([str(Path(sys.executable).parent), os.environ["PATH"]])
    return {"HOME": str(home), "PATH": path}


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


# --- Antigravity hooks ---


def _antigravity_hooks(package: Path):
    """Yield (file name, folder Antigravity runs it from, event, command) for every hook."""
    files = [(package / "hooks.json", package)]
    files += [(p, p.parent) for p in sorted((package / "agents" / "hooks").glob("*.json"))]
    for path, folder in files:
        for group in json.loads(path.read_text(encoding="utf-8")).values():
            for event, entries in group.items():
                for entry in entries:
                    for hook in entry.get("hooks", [entry]):
                        yield path.name, folder, event, hook["command"]


def _payload(project: Path, tool: str, args: dict) -> dict:
    return {
        "conversationId": "conv-sub-1",
        "rootConversationId": "conv-root-1",
        "cwd": str(project),
        "workspacePaths": [str(project)],
        "hookEventName": "PreToolUse",
        "toolCall": {"id": "toolu_01", "name": tool, "args": args},
    }


def _run_hook(command: str, folder: Path, payload: dict, env: dict) -> dict:
    proc = subprocess.run(
        command,
        shell=True,
        cwd=folder,
        env=env,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"{command!r} from {folder} exited {proc.returncode}: {proc.stderr}"
    return json.loads(proc.stdout)


def _guard(package: Path, role: str, payload: dict, env: dict) -> dict:
    [(folder, command)] = [
        (folder, command)
        for name, folder, event, command in _antigravity_hooks(package)
        if name == f"fw-{role}.hooks.json" and event == "PreToolUse"
    ]
    return _run_hook(command, folder, payload, env)


def test_every_antigravity_hook_command_runs(package, project, clean_env):
    hooks = list(_antigravity_hooks(package))
    assert {name for name, *_ in hooks} == {"hooks.json", *(f"fw-{r}.hooks.json" for r in ROLES)}
    assert len(hooks) == 2 + 2 * len(ROLES)
    for _name, folder, _event, command in hooks:
        _run_hook(command, folder, _payload(project, "run_command", {"CommandLine": "git status"}), clean_env)


@pytest.mark.parametrize(
    ("role", "decision"),
    [("surgeon-reviewer", "deny"), ("security-reviewer", "deny"), ("fullstack-developer", "allow")],
)
def test_antigravity_guard_decides_a_project_edit_by_role(package, project, clean_env, role, decision):
    payload = _payload(project, "write_file", {"TargetFile": str(project / "src" / "app.py")})
    out = _guard(package, role, payload, clean_env)
    assert out["decision"] == decision, out
    if decision == "deny":
        assert "BLOCKED" in out["reason"]


@pytest.mark.parametrize("role", ROLES)
def test_antigravity_guard_denies_a_commit(package, project, clean_env, role):
    out = _guard(package, role, _payload(project, "run_command", {"CommandLine": "git commit -m x"}), clean_env)
    assert out["decision"] == "deny"
    assert "BLOCKED" in out["reason"]


def test_antigravity_session_start_returns_the_policy(package, project, clean_env):
    [(folder, command)] = [(f, c) for _n, f, event, c in _antigravity_hooks(package) if event == "SessionStart"]
    out = _run_hook(command, folder, {"conversationId": "c1", "cwd": str(project)}, clean_env)
    assert "# firstwright orchestration policy" in out["injectSteps"][0]["systemMessage"]["systemMessage"]


# --- Antigravity roles and manifest ---


def test_antigravity_roles_inherit_the_model_and_use_antigravity_names(package):
    agents = {p.stem: p.read_text(encoding="utf-8") for p in (package / "agents").glob("*.md")}
    assert set(agents) == {f"fw-{r}" for r in ROLES}
    for text in agents.values():
        assert "\nmodel: inherit\n" in text
        assert "firstwright:" not in text
    assert "(default `test-first`)" in agents["fw-fullstack-developer"]
    assert "fw-security-reviewer" in agents["fw-surgeon-reviewer"]


def test_antigravity_manifest_takes_name_and_version_from_the_core(package):
    core = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    manifest = json.loads((package / ".antigravity-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert (manifest["name"], manifest["version"]) == (core["name"], core["version"])


def test_generated_files_have_no_personal_content_or_em_dashes(package):
    files = [package / "hooks.json", package / ".antigravity-plugin" / "plugin.json"]
    files += [package / ".codex-plugin" / "plugin.json", package / "adapters" / "codex" / "hooks.json"]
    files += [package / ".agents" / "plugins" / "marketplace.json"]
    for folder in (package / ".agents" / "skills" / "firstwright-setup", package / "agents"):
        files += [p for p in folder.rglob("*") if p.is_file()]
    for path in files:
        # Install commands name the public repository.
        text = path.read_text(encoding="utf-8").lower().replace("krishgx/firstwright", "")
        assert not [bad for bad in ("/users/", "/home/", "krish", "\u2014") if bad in text], path


@pytest.mark.skipif(shutil.which("agy") is None, reason="agy CLI not installed")
def test_antigravity_validates_the_repository_root(clean_env):
    proc = subprocess.run(
        ["agy", "plugin", "validate", str(REPO_ROOT), "--json"],
        env=clean_env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    report = json.loads(proc.stdout)
    counts = report["components"]
    assert (counts["agents"], counts["skills"], counts["hooks"]) == (5, SKILL_COUNT, 1)
    assert '"severity": "error"' not in json.dumps(report)


# --- Codex hooks ---


def _codex_hooks(package: Path) -> dict[str, str]:
    """Event to command, from the hooks file the Codex manifest names."""
    manifest = json.loads((package / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    hooks = json.loads((package / manifest["hooks"]).read_text(encoding="utf-8"))["hooks"]
    return {event: handler["command"] for event, [group] in hooks.items() for handler in group["hooks"]}


def _run_codex_hook(package: Path, project: Path, env: dict, event: str, **fields) -> dict:
    """Run a hook the way Codex does. No output means Codex goes ahead."""
    env = {**env, "PLUGIN_ROOT": str(package), "CLAUDE_PLUGIN_ROOT": str(package)}
    payload = {"session_id": "s1", "cwd": str(project), "hook_event_name": event, **fields}
    proc = subprocess.run(
        _codex_hooks(package)[event],
        shell=True,
        cwd=project,
        env=env,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)["hookSpecificOutput"] if proc.stdout.strip() else {}


def _codex_shell(command: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


CODEX_PATCH = {
    "tool_name": "apply_patch",
    "tool_input": {"command": "*** Begin Patch\n*** Add File: src/app.py\n+x = 1\n*** End Patch"},
}
CODEX_SPAWN = {"tool_name": "spawn_agent", "tool_input": {"agent_type": "fw-surgeon-reviewer", "message": "Review it."}}


def test_every_codex_hook_command_runs(package, project, clean_env):
    assert set(_codex_hooks(package)) == {"SessionStart", "PreToolUse", "SubagentStart", "SubagentStop"}
    for event in _codex_hooks(package):
        role = {} if event == "SessionStart" else {"agent_id": "a1", "agent_type": "fw-fullstack-developer"}
        _run_codex_hook(package, project, clean_env, event, **role, **_codex_shell("git status"))


@pytest.mark.parametrize(
    ("role", "call", "denied"),
    [
        ("surgeon-reviewer", _codex_shell("echo x > src/app.py"), True),
        ("surgeon-reviewer", CODEX_PATCH, True),
        ("security-reviewer", _codex_shell("echo x > src/app.py"), True),
        ("security-reviewer", CODEX_PATCH, True),
        ("fullstack-developer", _codex_shell("git commit -m x"), True),
        ("fullstack-developer", _codex_shell("echo x > src/app.py"), False),
        ("fullstack-developer", CODEX_PATCH, False),
        (None, CODEX_SPAWN, False),
    ],
)
def test_codex_guard_decides_by_role(package, project, clean_env, role, call, denied):
    who = {"agent_id": "a1", "agent_type": f"fw-{role}"} if role else {}
    out = _run_codex_hook(package, project, clean_env, "PreToolUse", **who, **call)
    if denied:
        assert out["permissionDecision"] == "deny"
        assert "BLOCKED" in out["permissionDecisionReason"]
    else:
        assert out == {}


def test_codex_guard_leaves_the_users_own_agents_alone(package, project, clean_env):
    who = {"agent_id": "a1", "agent_type": "security-reviewer"}
    assert _run_codex_hook(package, project, clean_env, "PreToolUse", **who, **_codex_shell("git commit -m x")) == {}


def test_codex_session_start_returns_the_policy(package, project, clean_env):
    out = _run_codex_hook(package, project, clean_env, "SessionStart")
    assert "# firstwright orchestration policy" in out["additionalContext"]


def test_codex_session_start_updates_an_outdated_role(package, project, clean_env, tmp_path):
    env = {**clean_env, "CODEX_HOME": str(tmp_path / "codex home")}
    _run_codex_setup(package, project, {**env, "PATH": "/usr/bin:/bin"})
    role = tmp_path / "codex home" / "agents" / "fw-surgeon-reviewer.toml"
    current = role.read_bytes()
    body = b'name = "fw-surgeon-reviewer"\n'
    role.write_bytes(b"# Generated by firstwright, sha256:%s\n%s" % (hashlib.sha256(body).hexdigest().encode(), body))
    out = _run_codex_hook(package, project, env, "SessionStart")
    assert "# firstwright orchestration policy" in out["additionalContext"]
    assert role.read_bytes() == current


def test_codex_subagent_start_returns_the_project_memory(package, project, clean_env):
    (project / ".firstwright").mkdir()
    (project / ".firstwright" / "project.md").write_text("Uses Postgres.\n", encoding="utf-8")
    role = {"agent_id": "a1", "agent_type": "fw-fullstack-developer"}
    out = _run_codex_hook(package, project, clean_env, "SubagentStart", **role)
    assert "Uses Postgres." in out["additionalContext"]


# --- Codex manifest and install ---


def test_codex_manifest_takes_name_and_version_from_the_core(package):
    core = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    manifest = json.loads((package / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert (manifest["name"], manifest["version"]) == (core["name"], core["version"])
    assert len(list((package / manifest["skills"]).glob("*/SKILL.md"))) == SKILL_COUNT


def _root_of(skill: Path) -> Path:
    """The plugin root by the setup skill's own rule."""
    assert skill.is_file()
    return next(folder for folder in skill.parents if (folder / "adapters" / "codex" / "setup.py").is_file())


# Codex keeps the skills in .agents/skills. Antigravity copies the link, so there they are in skills.
@pytest.mark.parametrize(("tool", "skills"), [("codex", ".agents/skills"), ("antigravity", "skills")])
def test_the_old_install_check_works_from_the_package(package, project, clean_env, tool, skills):
    root = _root_of(package / skills / "firstwright-setup" / "SKILL.md")
    assert root == package
    proc = subprocess.run(
        [sys.executable, str(root / "adapters" / "remove_old_install.py"), tool],
        cwd=project,
        env={**clean_env, "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("No old ")


def _run_codex_setup(plugin: Path, folder: Path, env: dict, *args: str, code: int = 0) -> str:
    """Run the setup script from the plugin root, found from the setup skill's own path."""
    root = _root_of(plugin / ".agents" / "skills" / "firstwright-setup" / "SKILL.md")
    proc = subprocess.run(
        [sys.executable, str(root / "adapters" / "codex" / "setup.py"), *args],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == code, proc.stdout + proc.stderr
    return proc.stdout


def test_codex_setup_works_from_the_package(package, project, clean_env, tmp_path):
    env = {**clean_env, "CODEX_HOME": str(tmp_path / "codex home"), "PATH": "/usr/bin:/bin"}
    _run_codex_setup(package, project, env)
    assert {p.name for p in (tmp_path / "codex home" / "agents").iterdir()} == {f"fw-{r}.toml" for r in ROLES}

    [command] = [line for line in _run_codex_setup(package, project, env, "probe").splitlines() if line.startswith("touch ")]
    who = {"agent_id": "a1", "agent_type": "fw-surgeon-reviewer"}
    assert _run_codex_hook(package, project, env, "PreToolUse", **who, **_codex_shell(command))
    [record] = (tmp_path / "codex home").glob("plugins/data/*/probe.json")
    assert json.loads(record.read_text(encoding="utf-8"))["denied_by"] == str(package / "plugins" / "firstwright")
    # No codex command here, so setup cannot confirm the approval.
    assert "did not confirm" in _run_codex_setup(package, project, env, "verify", code=1)


@pytest.mark.skipif(shutil.which("codex") is None, reason="codex CLI not installed")
def test_codex_installs_the_plugin_with_two_commands(tmp_path, clean_env):
    package = _copy_package(tmp_path / "first wright", keep_links=True)
    codex_home = tmp_path / "codex home"
    codex_home.mkdir()

    def codex(*args: str) -> str:
        proc = subprocess.run(
            ["codex", "plugin", *args],
            env={**clean_env, "CODEX_HOME": str(codex_home)},
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        return proc.stdout

    codex("marketplace", "add", str(package))
    codex("add", "firstwright@firstwright")

    core = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    [row] = [line for line in codex("list").splitlines() if line.startswith("firstwright@firstwright")]
    assert "installed" in row and "not installed" not in row
    assert core["version"] in row.split()

    # Codex leaves links out of the installed copy, so check what the manifest names in there.
    [path] = codex_home.glob("plugins/cache/**/.codex-plugin/plugin.json")
    manifest, installed = json.loads(path.read_text(encoding="utf-8")), path.parents[1]
    assert len(list((installed / manifest["skills"]).glob("*/SKILL.md"))) == SKILL_COUNT
    assert (installed / manifest["hooks"]).is_file()

    # Nobody has approved the hooks in this new Codex home, and the real codex says so.
    assert "guard is OFF" in _run_codex_setup(installed, tmp_path, {**clean_env, "CODEX_HOME": str(codex_home)})


# --- Generator check mode ---


def _sync(repo: Path, env: dict, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(repo / "scripts" / "sync_plugins.py"), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def test_generated_plugin_files_are_in_sync(clean_env):
    proc = _sync(REPO_ROOT, clean_env, "--check")
    assert proc.returncode == 0, proc.stderr


def _edit(path: Path) -> None:
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")


def _add(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x\n", encoding="utf-8")


def _replace_link(path: Path) -> None:
    path.unlink()
    shutil.copytree(path.parent / ".agents" / "skills", path)


def _drifted(proc: subprocess.CompletedProcess) -> list[str]:
    assert proc.returncode == 1
    return [line.split()[1] for line in proc.stderr.splitlines() if line.startswith("  - ")]


@pytest.mark.parametrize(
    ("name", "change"),
    [
        ("hooks.json", _edit),
        ("hooks.json", Path.unlink),
        ("agents/fw-surgeon-reviewer.md", _edit),
        ("agents/hooks/fw-surgeon-reviewer.hooks.json", Path.unlink),
        ("agents/fw-extra.md", _add),
        (".antigravity-plugin/extra.json", _add),
        (".codex-plugin/plugin.json", _edit),
        (".codex-plugin/extra.json", _add),
        (".agents/plugins/marketplace.json", Path.unlink),
        ("adapters/codex/hooks.json", _edit),
        ("adapters/codex/hooks.json", Path.unlink),
        ("plugins/firstwright-mintask/scripts/conffile.py", _edit),
        ("plugins/firstwright-github/scripts/conffile.py", Path.unlink),
        ("skills", Path.unlink),
        ("skills", _replace_link),
    ],
)
def test_check_names_a_drifted_file_and_sync_repairs_it(tmp_path, clean_env, name, change):
    repo = _copy_package(tmp_path / "repo", keep_links=True)
    change(repo / name)

    assert _drifted(_sync(repo, clean_env, "--check")) == [name]

    assert _sync(repo, clean_env).returncode == 0
    assert _sync(repo, clean_env, "--check").returncode == 0
    assert len(list((repo / ".agents" / "skills").iterdir())) == SKILL_COUNT


def test_check_names_every_manifest_after_a_core_version_change(tmp_path, clean_env):
    repo = _copy_package(tmp_path / "repo", keep_links=True)
    core = repo / "plugins" / "firstwright" / ".claude-plugin" / "plugin.json"
    data = json.loads(core.read_text(encoding="utf-8"))
    core.write_text(json.dumps({**data, "version": "99.0.0"}), encoding="utf-8")
    manifests = [".antigravity-plugin/plugin.json", ".codex-plugin/plugin.json"]
    assert _drifted(_sync(repo, clean_env, "--check")) == manifests


def test_sync_keeps_other_plugins_in_the_shared_plugins_folder(tmp_path, clean_env):
    repo = _copy_package(tmp_path / "repo", keep_links=True)
    mine = repo / ".agents" / "plugins" / "mine" / "plugin.json"
    _add(mine)
    assert _sync(repo, clean_env, "--check").returncode == 0
    assert _sync(repo, clean_env).returncode == 0
    assert mine.is_file()


def test_check_ignores_finder_files(tmp_path, clean_env):
    repo = _copy_package(tmp_path / "repo", keep_links=True)
    _add(repo / "agents" / ".DS_Store")
    assert _sync(repo, clean_env, "--check").returncode == 0


def test_generation_ignores_user_and_project_config(tmp_path, clean_env):
    repo = _copy_package(tmp_path / "repo", keep_links=True)
    config = json.dumps({"antigravity": {"models": {"default": "pro"}}})
    for folder in (Path(clean_env["HOME"]) / ".config" / "firstwright", repo / ".firstwright"):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "config.json").write_text(config, encoding="utf-8")
    proc = _sync(repo, clean_env, "--check")
    assert proc.returncode == 0, proc.stderr
