"""Tests for the repository root as an installable plugin (files written by scripts/sync_plugins.py).

The hook tests run a copy of the package the way the tool runs it: each command exactly as
written, from the tool's working folder. Antigravity ignores a hook that exits non-zero, so a
wrong path there means no guard and no warning.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT

ROLES = ("fullstack-developer", "surgeon-reviewer", "test-automator", "ui-designer", "security-reviewer")


def _copy_package(dest: Path, *, keep_links: bool = False) -> Path:
    """Copy what a commit of this tree would hold; tools copy a linked folder as a real one."""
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
    files += [p for p in (package / "agents").rglob("*") if p.is_file()]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not [bad for bad in ("/Users/", "/home/", "krish", "\u2014") if bad in text.lower()], path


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
    assert (counts["agents"], counts["skills"], counts["hooks"]) == (5, 11, 1)
    assert '"severity": "error"' not in json.dumps(report)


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


def _bump_core_version(path: Path) -> None:
    core = path.parents[1] / "plugins" / "firstwright" / ".claude-plugin" / "plugin.json"
    data = json.loads(core.read_text(encoding="utf-8"))
    core.write_text(json.dumps({**data, "version": "99.0.0"}), encoding="utf-8")


@pytest.mark.parametrize(
    ("name", "change"),
    [
        ("hooks.json", _edit),
        ("hooks.json", Path.unlink),
        ("agents/fw-surgeon-reviewer.md", _edit),
        ("agents/hooks/fw-surgeon-reviewer.hooks.json", Path.unlink),
        ("agents/fw-extra.md", _add),
        (".antigravity-plugin/extra.json", _add),
        (".antigravity-plugin/plugin.json", _bump_core_version),
        ("skills", Path.unlink),
        ("skills", _replace_link),
    ],
)
def test_check_names_a_drifted_file_and_sync_repairs_it(tmp_path, clean_env, name, change):
    repo = _copy_package(tmp_path / "repo", keep_links=True)
    change(repo / name)

    proc = _sync(repo, clean_env, "--check")
    assert proc.returncode == 1
    assert [line.split()[1] for line in proc.stderr.splitlines() if line.startswith("  - ")] == [name]

    assert _sync(repo, clean_env).returncode == 0
    assert _sync(repo, clean_env, "--check").returncode == 0
    assert len(list((repo / ".agents" / "skills").iterdir())) == 11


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
