"""Tests for adapters/antigravity/install.py (agent generation, hooks merge, model tiers, agy validate)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT

ADAPTER_DIR = REPO_ROOT / "adapters" / "antigravity"
INSTALL_SCRIPT = ADAPTER_DIR / "install.py"
ROLES = json.loads((PLUGIN_ROOT / "roles.json").read_text(encoding="utf-8"))["roles"]

EXPECTED_PRETOOL_MATCHER = (
    "run_command|edit_file|write_file|replace_file_content|"
    "multi_replace_file_content|write_to_file|run_terminal_command"
)
READONLY_TOOLS = ["read_file", "run_command", "send_message"]
EDIT_TOOLS = ["read_file", "edit_file", "write_file", "run_command", "send_message"]


def _load_installer():
    spec = importlib.util.spec_from_file_location("agy_install_mod", INSTALL_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parse_frontmatter(md_text: str) -> tuple[dict, str]:
    """Minimal strict parser for the generated agent YAML frontmatter (no PyYAML needed)."""
    m = re.match(r"^---\n(.*?)\n---\n(.*)\Z", md_text, re.DOTALL)
    assert m is not None, f"Missing YAML frontmatter:\n{md_text[:200]}"
    fm_lines = m.group(1).splitlines()
    body = m.group(2)

    data: dict[str, object] = {}
    current_list_key: str | None = None
    for line in fm_lines:
        if not line.strip():
            continue
        if line.startswith("  - "):
            assert current_list_key is not None, f"Unexpected list item: {line}"
            lst = data[current_list_key]
            assert isinstance(lst, list)
            lst.append(line[4:].strip())
            continue
        current_list_key = None
        assert ":" in line, f"Invalid YAML line: {line}"
        key, raw_val = line.split(":", 1)
        key = key.strip()
        val = raw_val.strip()
        if val == "":
            data[key] = []
            current_list_key = key
        elif val == "true":
            data[key] = True
        elif val == "false":
            data[key] = False
        elif val.startswith('"') and val.endswith('"'):
            data[key] = json.loads(val)
        else:
            data[key] = val
    return data, body


def _run_cli(args: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    full_env = dict(os.environ)
    if env:
        for k, v in env.items():
            if v is None:
                full_env.pop(k, None)
            else:
                full_env[k] = v
    return subprocess.run(
        [sys.executable, str(INSTALL_SCRIPT), *args],
        capture_output=True,
        text=True,
        env=full_env,
        cwd=str(cwd) if cwd else None,
        check=False,
    )


def test_project_scope_install_generates_agents_hooks_and_agents_md(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    agy_install = _load_installer()

    proj = tmp_path / "proj"
    proj.mkdir()
    agy_dir = proj / ".agents"

    written = agy_install.install(agy_dir, write_agents_md=True)
    written_set = {p.resolve() for p in written}

    expected_paths = {
        (agy_dir / "hooks.json").resolve(),
        (proj / "AGENTS.md").resolve(),
    }
    for role in ROLES:
        expected_paths.add((agy_dir / "agents" / f"fw-{role}.md").resolve())
        expected_paths.add((agy_dir / "agents" / "hooks" / f"fw-{role}.hooks.json").resolve())

    assert written_set == expected_paths
    for p in expected_paths:
        assert p.is_file(), f"Expected file missing: {p}"

    agents_md = (proj / "AGENTS.md").read_text(encoding="utf-8")
    assert "firstwright" in agents_md.lower()


def test_agent_frontmatter_tools_and_per_role_hooks_structure(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    agy_install = _load_installer()

    proj = tmp_path / "proj"
    proj.mkdir()
    agy_dir = proj / ".agents"
    agy_install.install(agy_dir)

    guard_path = str((ADAPTER_DIR / "agy_guard.py").resolve())
    hooks_path = str((ADAPTER_DIR / "agy_hooks.py").resolve())

    for role, spec in ROLES.items():
        agent_md = (agy_dir / "agents" / f"fw-{role}.md").read_text(encoding="utf-8")
        fm, body = _parse_frontmatter(agent_md)

        assert fm["name"] == f"fw-{role}"
        assert isinstance(fm["description"], str) and len(fm["description"]) > 10
        assert fm["subagent"] is True
        assert fm["mainAgent"] is False
        assert fm["model"] == "inherit"
        assert fm["hooks"] == [f"hooks/fw-{role}.hooks.json"]

        guard_cfg = spec.get("guard") or {}
        if guard_cfg.get("Edit") == "deny" and guard_cfg.get("Write") == "deny":
            assert fm["tools"] == READONLY_TOOLS
            assert "edit_file" not in fm["tools"]
            assert "write_file" not in fm["tools"]
        else:
            assert fm["tools"] == EDIT_TOOLS

        # Body contains role instructions and Antigravity role-guard note (no leftover Claude frontmatter)
        assert not body.lstrip().startswith("---")
        assert f"fw-{role}" in body
        # Skills have no plugin prefix outside Claude Code
        assert "firstwright:test-first" not in agent_md
        assert ("(default `test-first`)" in body) == (role == "fullstack-developer")

        # Per-role hooks file
        role_hooks = json.loads(
            (agy_dir / "agents" / "hooks" / f"fw-{role}.hooks.json").read_text(encoding="utf-8")
        )
        assert list(role_hooks.keys()) == ["firstwright-role-guard"]
        group = role_hooks["firstwright-role-guard"]
        assert set(group.keys()) == {"PreToolUse", "Stop"}

        pre_entries = group["PreToolUse"]
        assert isinstance(pre_entries, list) and len(pre_entries) == 1
        assert pre_entries[0]["matcher"] == EXPECTED_PRETOOL_MATCHER
        assert pre_entries[0]["hooks"] == [
            {
                "type": "command",
                "command": shlex.join(["python3", guard_path, "--role", role]),
                "timeout": 10,
            }
        ]

        # Stop must be a FLAT list of command handlers (no matcher wrapper)
        stop_entries = group["Stop"]
        assert stop_entries == [
            {
                "type": "command",
                "command": shlex.join(["python3", hooks_path, "subagent-stop", "--role", role]),
                "timeout": 10,
            }
        ]

    # Root hooks.json structure
    root_hooks = json.loads((agy_dir / "hooks.json").read_text(encoding="utf-8"))
    assert "firstwright" in root_hooks
    fw_group = root_hooks["firstwright"]
    assert fw_group == {
        "SessionStart": [
            {
                "type": "command",
                "command": shlex.join(["python3", hooks_path, "session-start"]),
                "timeout": 15,
            }
        ],
        "PreToolUse": [
            {
                "matcher": "invoke_subagent",
                "hooks": [
                    {
                        "type": "command",
                        "command": shlex.join(["python3", hooks_path, "subagent-start"]),
                        "timeout": 10,
                    }
                ],
            }
        ],
    }


def test_user_scope_cli_uses_env_override_and_skips_agents_md(tmp_path):
    user_agy_dir = tmp_path / "custom-agy-user"
    xdg_dir = tmp_path / "xdg"

    proc = _run_cli(
        ["--scope", "user", "--with-agents-md"],
        env={
            "FIRSTWRIGHT_AGY_USER_DIR": str(user_agy_dir),
            "XDG_CONFIG_HOME": str(xdg_dir),
        },
        cwd=tmp_path,
    )
    assert proc.returncode == 0, proc.stderr
    assert (user_agy_dir / "hooks.json").is_file()
    for role in ROLES:
        assert (user_agy_dir / "agents" / f"fw-{role}.md").is_file()
        assert (user_agy_dir / "agents" / "hooks" / f"fw-{role}.hooks.json").is_file()
    # --with-agents-md only applies to --scope project
    assert not (user_agy_dir.parent / "AGENTS.md").exists()
    assert not (tmp_path / "AGENTS.md").exists()


def test_user_scope_cli_defaults_to_home_gemini_config(tmp_path):
    fake_home = tmp_path / "fake-home"
    fake_home.mkdir()
    env = {
        "HOME": str(fake_home),
        "USERPROFILE": str(fake_home),
        "XDG_CONFIG_HOME": str(tmp_path / "xdg"),
    }
    full_env = dict(os.environ)
    full_env.pop("FIRSTWRIGHT_AGY_USER_DIR", None)
    full_env.update(env)

    proc = subprocess.run(
        [sys.executable, str(INSTALL_SCRIPT), "--scope", "user"],
        capture_output=True,
        text=True,
        env=full_env,
        cwd=str(tmp_path),
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    expected_dir = fake_home / ".gemini" / "config"
    assert (expected_dir / "hooks.json").is_file()
    assert (expected_dir / "agents" / "fw-fullstack-developer.md").is_file()


def test_hooks_json_preserves_existing_groups_is_idempotent_and_rejects_invalid_json(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    agy_install = _load_installer()

    proj = tmp_path / "proj"
    agy_dir = proj / ".agents"
    agy_dir.mkdir(parents=True)
    existing_group = {
        "PreToolUse": [
            {
                "matcher": "edit_file",
                "hooks": [{"type": "command", "command": "my-linter", "timeout": 5}],
            }
        ]
    }
    hooks_file = agy_dir / "hooks.json"
    hooks_file.write_text(json.dumps({"my-linter": existing_group}, indent=2) + "\n", encoding="utf-8")

    agy_install.install(agy_dir)
    first_snapshot = {p: p.read_text(encoding="utf-8") for p in sorted(agy_dir.rglob("*")) if p.is_file()}
    merged = json.loads(hooks_file.read_text(encoding="utf-8"))
    assert merged["my-linter"] == existing_group
    assert "firstwright" in merged

    # Second run is strictly idempotent
    agy_install.install(agy_dir)
    second_snapshot = {p: p.read_text(encoding="utf-8") for p in sorted(agy_dir.rglob("*")) if p.is_file()}
    assert first_snapshot == second_snapshot

    # Invalid JSON in hooks.json raises clearly and does NOT clobber the file
    bad_proj = tmp_path / "bad_proj"
    bad_agy = bad_proj / ".agents"
    bad_agy.mkdir(parents=True)
    bad_raw = "{not valid json"
    (bad_agy / "hooks.json").write_text(bad_raw, encoding="utf-8")

    with pytest.raises(ValueError, match=r"hooks\.json"):
        agy_install.install(bad_agy)
    assert (bad_agy / "hooks.json").read_text(encoding="utf-8") == bad_raw

    # Non-dict JSON in hooks.json also raises cleanly
    list_proj = tmp_path / "list_proj"
    list_agy = list_proj / ".agents"
    list_agy.mkdir(parents=True)
    (list_agy / "hooks.json").write_text("[]\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"hooks\.json"):
        agy_install.install(list_agy)


def test_install_keeps_the_users_agents_md_and_adds_one_section(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    agy_install = _load_installer()
    proj = tmp_path / "proj"
    proj.mkdir()
    mine = b"# My rules\n\nUse tabs. Caf\xc3\xa9.\n"
    agents_md = proj / "AGENTS.md"
    agents_md.write_bytes(mine)

    agy_install.install(proj / ".agents", write_agents_md=True)
    first = agents_md.read_bytes()
    assert first.startswith(mine)
    agy_install.install(proj / ".agents", write_agents_md=True)
    assert agents_md.read_bytes() == first
    assert first.count(b"# firstwright orchestration policy") == 1


@pytest.mark.parametrize(
    ("name", "content"),
    [
        (".agents/hooks.json", b"{not json"),
        (".agents/hooks.json", b'{"note": "caf\xe9"}'),
        (".agents/hooks.json", b'{"mine": {"Stop": []}, "mine": {}}'),
        ("AGENTS.md", b"caf\xe9\n"),
        ("AGENTS.md", b"<!-- firstwright:begin -->\nno end\n"),
    ],
)
def test_cli_refuses_a_file_it_cannot_merge_and_writes_nothing(tmp_path, name, content):
    proj = tmp_path / "proj"
    path = proj / name
    path.parent.mkdir(parents=True)
    path.write_bytes(content)

    proc = _run_cli(
        ["--target", str(proj), "--with-agents-md"], env={"XDG_CONFIG_HOME": str(tmp_path / "xdg")}
    )
    assert proc.returncode == 2
    assert proc.stderr.startswith("Error: ") and path.name in proc.stderr
    assert "Traceback" not in proc.stderr
    assert [p for p in proj.rglob("*") if p.is_file()] == [path]
    assert path.read_bytes() == content


def test_install_keeps_non_ascii_text_in_the_users_hooks(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    agy_install = _load_installer()
    hooks_path = tmp_path / "proj" / ".agents" / "hooks.json"
    hooks_path.parent.mkdir(parents=True)
    hooks_path.write_text('{"caf\u00e9": {}}', encoding="utf-8")
    agy_install.install(hooks_path.parent)
    assert '"caf\u00e9"' in hooks_path.read_text(encoding="utf-8")


def test_model_tier_presets_and_precedence(tmp_path, monkeypatch):
    xdg = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    agy_install = _load_installer()

    # 1. --model tiers maps opus -> pro, sonnet -> flash
    p1 = tmp_path / "p1"
    p1.mkdir()
    agy_install.install(p1 / ".agents", model_preset="tiers")
    models_p1 = {
        role: _parse_frontmatter((p1 / ".agents" / "agents" / f"fw-{role}.md").read_text(encoding="utf-8"))[0]["model"]
        for role in ROLES
    }
    assert models_p1 == {
        "fullstack-developer": "pro",
        "surgeon-reviewer": "pro",
        "test-automator": "flash",
        "ui-designer": "pro",
        "security-reviewer": "flash",
    }

    # 2. Precedence: CLI --role-model > project config.json > user config.json > --model preset
    user_cfg = xdg / "firstwright" / "config.json"
    user_cfg.parent.mkdir(parents=True, exist_ok=True)
    user_cfg.write_text(
        json.dumps(
            {
                "antigravity": {
                    "models": {
                        "default": "flash_lite",
                        "surgeon-reviewer": "pro",
                        "test-automator": "flash",
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    p2 = tmp_path / "p2"
    (p2 / ".firstwright").mkdir(parents=True)
    (p2 / ".firstwright" / "config.json").write_text(
        json.dumps(
            {
                "antigravity": {
                    "models": {
                        "default": "flash",
                        "ui-designer": "pro",
                        "test-automator": "flash_lite",
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    proc = _run_cli(
        [
            "--target",
            str(p2),
            "--model",
            "tiers",
            "--role-model",
            "fullstack-developer=pro",
            "--role-model",
            "fw-test-automator=pro",
        ],
        env={"XDG_CONFIG_HOME": str(xdg)},
    )
    assert proc.returncode == 0, proc.stderr

    models_p2 = {
        role: _parse_frontmatter((p2 / ".agents" / "agents" / f"fw-{role}.md").read_text(encoding="utf-8"))[0]["model"]
        for role in ROLES
    }
    assert models_p2 == {
        "fullstack-developer": "pro",  # CLI --role-model (no fw- prefix)
        "test-automator": "pro",  # CLI --role-model (with fw- prefix) overrides project flash_lite
        "ui-designer": "pro",  # project config specific role
        "surgeon-reviewer": "flash",  # project config default overrides user config specific role
        "security-reviewer": "flash",  # project config default overrides user config default
    }

    # 3. Verify user config wins over --model preset when project config is absent
    p3 = tmp_path / "p3"
    p3.mkdir()
    agy_install.install(p3 / ".agents", model_preset="inherit")
    models_p3 = {
        role: _parse_frontmatter((p3 / ".agents" / "agents" / f"fw-{role}.md").read_text(encoding="utf-8"))[0]["model"]
        for role in ROLES
    }
    assert models_p3 == {
        "fullstack-developer": "flash_lite",  # user default
        "surgeon-reviewer": "pro",  # user role override
        "test-automator": "flash",  # user role override
        "ui-designer": "flash_lite",  # user default
        "security-reviewer": "flash_lite",  # user default
    }

    # 4. CLI --role-model default=<tier> overrides project/user configs while specific CLI --role-model wins over default
    proc_cli_def = _run_cli(
        [
            "--target",
            str(p2),
            "--role-model",
            "default=flash_lite",
            "--role-model",
            "surgeon-reviewer=pro",
        ],
        env={"XDG_CONFIG_HOME": str(xdg)},
    )
    assert proc_cli_def.returncode == 0, proc_cli_def.stderr
    models_p2_def = {
        role: _parse_frontmatter((p2 / ".agents" / "agents" / f"fw-{role}.md").read_text(encoding="utf-8"))[0]["model"]
        for role in ROLES
    }
    assert models_p2_def == {
        "fullstack-developer": "flash_lite",
        "surgeon-reviewer": "pro",
        "test-automator": "flash_lite",
        "ui-designer": "flash_lite",
        "security-reviewer": "flash_lite",
    }


def test_invalid_model_tier_and_unknown_role_rejected(tmp_path, monkeypatch):
    xdg = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    agy_install = _load_installer()

    proj = tmp_path / "proj"
    proj.mkdir()

    # Invalid tier via CLI
    proc_bad_tier = _run_cli(
        ["--target", str(proj), "--role-model", "fullstack-developer=gemini-4-neon-high"],
        env={"XDG_CONFIG_HOME": str(xdg)},
    )
    assert proc_bad_tier.returncode != 0
    err = proc_bad_tier.stderr + proc_bad_tier.stdout
    assert "gemini-4-neon-high" in err
    for valid in ("inherit", "flash_lite", "flash", "pro"):
        assert valid in err

    # Unknown role via CLI
    proc_bad_role = _run_cli(
        ["--target", str(proj), "--role-model", "nonexistent-role=pro"],
        env={"XDG_CONFIG_HOME": str(xdg)},
    )
    assert proc_bad_role.returncode != 0
    assert "nonexistent-role" in (proc_bad_role.stderr + proc_bad_role.stdout)

    # Malformed --role-model without '='
    proc_bad_fmt = _run_cli(
        ["--target", str(proj), "--role-model", "fullstack-developer"],
        env={"XDG_CONFIG_HOME": str(xdg)},
    )
    assert proc_bad_fmt.returncode != 0

    # Invalid tier in project config.json fails clearly
    bad_cfg_proj = tmp_path / "bad_cfg_proj"
    (bad_cfg_proj / ".firstwright").mkdir(parents=True)
    (bad_cfg_proj / ".firstwright" / "config.json").write_text(
        json.dumps({"antigravity": {"models": {"fullstack-developer": "gemini-4-neon-high"}}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="gemini-4-neon-high") as exc_info:
        agy_install.install(bad_cfg_proj / ".agents")
    for valid in ("inherit", "flash_lite", "flash", "pro"):
        assert valid in str(exc_info.value)

    # Invalid tier in user config.json also fails clearly
    bad_xdg = tmp_path / "bad_xdg"
    (bad_xdg / "firstwright").mkdir(parents=True)
    (bad_xdg / "firstwright" / "config.json").write_text(
        json.dumps({"antigravity": {"models": {"default": "opus"}}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="opus"):
        agy_install.install(proj / ".agents", user_config_dir=bad_xdg / "firstwright")


def test_optional_role_flags_omit_agent_and_hook_files(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    proj = tmp_path / "proj"
    proj.mkdir()

    proc = _run_cli(
        ["--target", str(proj), "--no-designer", "--no-security"],
        env={"XDG_CONFIG_HOME": str(tmp_path / "xdg")},
    )
    assert proc.returncode == 0, proc.stderr

    agents_dir = proj / ".agents" / "agents"
    hooks_dir = agents_dir / "hooks"

    assert not (agents_dir / "fw-ui-designer.md").exists()
    assert not (hooks_dir / "fw-ui-designer.hooks.json").exists()
    assert not (agents_dir / "fw-security-reviewer.md").exists()
    assert not (hooks_dir / "fw-security-reviewer.hooks.json").exists()

    for required in ("fullstack-developer", "surgeon-reviewer", "test-automator"):
        assert (agents_dir / f"fw-{required}.md").is_file()
        assert (hooks_dir / f"fw-{required}.hooks.json").is_file()


def test_hook_commands_use_safe_shell_quoting_for_special_chars(tmp_path):
    agy_install = _load_installer()
    special_adapter_dir = tmp_path / 'dir with $space `tick` "quote"'
    special_adapter_dir.mkdir()
    resolved_dir = special_adapter_dir.resolve()
    expected_guard = str(resolved_dir / "agy_guard.py")
    expected_hooks = str(resolved_dir / "agy_hooks.py")

    role_hooks = agy_install.build_role_hooks_json("fullstack-developer", adapter_dir=special_adapter_dir)
    group = role_hooks["firstwright-role-guard"]
    guard_cmd = group["PreToolUse"][0]["hooks"][0]["command"]
    stop_cmd = group["Stop"][0]["command"]

    root_hooks = agy_install.build_root_firstwright_hooks(adapter_dir=special_adapter_dir)
    session_cmd = root_hooks["SessionStart"][0]["command"]
    start_cmd = root_hooks["PreToolUse"][0]["hooks"][0]["command"]

    # shlex.split recovers exact argv without losing characters or double-quote expansion
    assert shlex.split(guard_cmd) == ["python3", expected_guard, "--role", "fullstack-developer"]
    assert shlex.split(stop_cmd) == ["python3", expected_hooks, "subagent-stop", "--role", "fullstack-developer"]
    assert shlex.split(session_cmd) == ["python3", expected_hooks, "session-start"]
    assert shlex.split(start_cmd) == ["python3", expected_hooks, "subagent-start"]

    # Must use single-quote POSIX shell escaping (not double quotes that expand $ or `)
    for cmd in (guard_cmd, stop_cmd, session_cmd, start_cmd):
        assert f'"{expected_guard}"' not in cmd
        assert f'"{expected_hooks}"' not in cmd
        # Verify POSIX sh parses the exact argument literally without expanding $space or `tick`
        proc = subprocess.run(
            ["/bin/sh", "-c", f"set -- {cmd}; printf '%s\\n' \"$2\""],
            capture_output=True,
            text=True,
            check=True,
        )
        expected_script = expected_guard if cmd == guard_cmd else expected_hooks
        assert proc.stdout.rstrip("\n") == expected_script


@pytest.mark.parametrize("tier", ["inherit", "pro"])
def test_a_role_file_holds_a_checksum_of_the_rest_of_the_file(tmp_path, monkeypatch, tier):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    _load_installer().install(tmp_path / "agy", role_models={"default": tier})
    paths = list((tmp_path / "agy" / "agents").glob("*.md"))
    assert len(paths) == len(ROLES)
    for path in paths:
        first, marker, rest = path.read_bytes().split(b"\n", 2)
        checksum = hashlib.sha256(first + b"\n" + rest).hexdigest()
        assert (first, marker.decode()) == (b"---", f"# Generated by firstwright, sha256:{checksum}")
        assert f"\nmodel: {tier}\n".encode() in rest


@pytest.mark.skipif(shutil.which("agy") is None, reason="agy CLI not installed")
def test_generated_agents_pass_agy_plugin_validate(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    agy_install = _load_installer()

    # Create a temporary Antigravity plugin wrapper with plugin.json + generated agents/
    plugin_dir = tmp_path / "fw-agy-plugin"
    plugin_dir.mkdir()
    (plugin_dir / "plugin.json").write_text(
        json.dumps(
            {
                "name": "firstwright-agy-test",
                "version": "0.1.0",
                "description": "Validation wrapper for generated firstwright Antigravity agents.",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    agy_install.install(plugin_dir, model_preset="tiers")

    proc = subprocess.run(
        ["agy", "plugin", "validate", str(plugin_dir), "--strict", "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"agy plugin validate failed: stdout={proc.stdout} stderr={proc.stderr}"
    assert proc.stdout.strip(), f"Empty JSON output from agy plugin validate; stderr={proc.stderr}"
    report = json.loads(proc.stdout)
    assert report.get("components", {}).get("agents") == len(ROLES)
    assert report.get("components", {}).get("hooks") == 1

    findings: list[dict] = []
    if isinstance(report, dict):
        if isinstance(report.get("findings"), list):
            findings.extend(report["findings"])
        for plugin in report.get("plugins") or []:
            if isinstance(plugin, dict) and isinstance(plugin.get("findings"), list):
                findings.extend(plugin["findings"])

    errors = [f for f in findings if isinstance(f, dict) and f.get("severity") == "error"]
    assert not errors, f"agy plugin validate reported errors: {json.dumps(errors, indent=2)}"
    agent_warnings = [
        f
        for f in findings
        if isinstance(f, dict)
        and f.get("severity") == "warning"
        and str(f.get("file", "")).startswith("agents/")
    ]
    assert not agent_warnings, f"agy plugin validate reported agent warnings: {json.dumps(agent_warnings, indent=2)}"
