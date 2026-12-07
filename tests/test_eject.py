"""Eject: copy a firstwright agent under a new name and register it, through the real scripts."""

import hashlib
import json

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

SOURCE = PLUGIN_ROOT / "agents" / "fullstack-developer.md"
VERSION = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]


@pytest.fixture
def run_eject(tmp_path, run_script):
    """Run eject.py as its own process with command-line arguments, in the sandbox."""

    def run(*args, env=None):
        launcher = tmp_path / "launch_eject.py"
        launcher.write_text(
            "import runpy, sys\n"
            f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
            f"sys.argv = ['eject.py', *{list(args)!r}]\n"
            f"runpy.run_path({str(SCRIPTS_DIR / 'eject.py')!r}, run_name='__main__')\n"
        )
        return run_script(launcher, stdin="", env=env)

    return run


def test_eject_to_project_copies_and_registers_the_agent(run_eject, sandbox):
    result = run_eject("fullstack-developer", "my-dev")
    assert result.code == 0, result.stderr

    target = sandbox.project / ".claude" / "agents" / "my-dev.md"
    text = target.read_text()
    assert text.startswith("---\nname: my-dev\n")
    assert text.replace("name: my-dev\n", "name: fullstack-developer\n", 1) == SOURCE.read_text()

    roles = json.loads((sandbox.project_config / "roles.json").read_text())
    assert roles == {"my-dev": "fullstack-developer"}

    ejected = json.loads((sandbox.project_config / "ejected.json").read_text())
    assert ejected == {
        "my-dev": {
            "agent": "fullstack-developer",
            "sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
            "plugin_version": VERSION,
            "path": str(target),
        }
    }

    policy = (sandbox.project_config / "policy.md").read_text()
    assert "`my-dev`" in policy and "`firstwright:fullstack-developer`" in policy


@pytest.mark.parametrize("eol", [b"\r\n", b"\r"], ids=["crlf", "lone-cr"])
def test_eject_accepts_an_agent_file_with_crlf_line_endings_and_writes_lf(run_eject, sandbox, tmp_path, eol):
    # A plugin copy whose agent file has Windows (or old Mac) line endings.
    plugin = tmp_path / "plugin-copy"
    for rel in (".claude-plugin/plugin.json", "roles.json"):
        dst = plugin / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes((PLUGIN_ROOT / rel).read_bytes())
    lf = SOURCE.read_bytes().replace(b"\r\n", b"\n")
    (plugin / "agents").mkdir()
    (plugin / "agents" / "fullstack-developer.md").write_bytes(lf.replace(b"\n", eol))

    result = run_eject("fullstack-developer", "my-dev", env={"CLAUDE_PLUGIN_ROOT": str(plugin)})
    assert result.code == 0, result.stderr

    out = (sandbox.project / ".claude" / "agents" / "my-dev.md").read_bytes()
    assert b"\r" not in out
    assert out.startswith(b"---\nname: my-dev\n")
    assert out.replace(b"name: my-dev\n", b"name: fullstack-developer\n", 1) == lf


def snapshot(*roots):
    """{path: bytes} for every file under the roots."""
    return {p: p.read_bytes() for root in roots for p in sorted(root.rglob("*")) if p.is_file()}


def test_eject_to_user_registers_in_the_user_folders(run_eject, sandbox, probe):
    result = run_eject("firstwright:ui-designer", "my-designer", "--user")
    assert result.code == 0, result.stderr
    target = sandbox.home / ".claude" / "agents" / "my-designer.md"
    assert target.read_text().startswith("---\nname: my-designer\n")
    assert json.loads((sandbox.user_config / "roles.json").read_text()) == {"my-designer": "ui-designer"}
    ejected = json.loads((sandbox.user_config / "ejected.json").read_text())
    assert ejected["my-designer"]["agent"] == "ui-designer"
    assert ejected["my-designer"]["path"] == str(target)
    assert "`my-designer`" in (sandbox.user_config / "policy.md").read_text()
    assert not (sandbox.project / ".claude").exists()
    assert not sandbox.project_config.exists()
    out = probe('print(json.dumps(fwlib.agent_role("my-designer", project_map=False)))')
    assert out.json == "ui-designer"


def test_eject_keeps_other_entries_and_existing_addenda(run_eject, sandbox):
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "roles.json").write_text('{"helper": "test-automator"}')
    (sandbox.project_config / "policy.md").write_text("Use pnpm.")
    assert run_eject("fullstack-developer", "my-dev").code == 0
    roles = json.loads((sandbox.project_config / "roles.json").read_text())
    assert roles == {"helper": "test-automator", "my-dev": "fullstack-developer"}
    policy = (sandbox.project_config / "policy.md").read_text()
    assert policy.startswith("Use pnpm.\n- Use the agent `my-dev`")
    assert policy.count("\n") == 2


def test_only_the_agents_and_firstwright_folders_are_written(run_eject, sandbox):
    before = snapshot(sandbox.home, sandbox.project, sandbox.data)
    assert run_eject("fullstack-developer", "my-dev").code == 0
    assert run_eject("surgeon-reviewer", "my-reviewer", "--user").code == 0
    changed = {p for p, b in snapshot(sandbox.home, sandbox.project, sandbox.data).items()
               if before.get(p) != b}
    expected = {
        sandbox.project / ".claude" / "agents" / "my-dev.md",
        sandbox.home / ".claude" / "agents" / "my-reviewer.md",
    } | {folder / name for folder in (sandbox.project_config, sandbox.user_config)
         for name in ("roles.json", "ejected.json", "policy.md")}
    assert changed == expected


def test_dry_run_lists_every_write_and_changes_nothing(run_eject, sandbox):
    result = run_eject("fullstack-developer", "my-dev", "--dry-run", "--json")
    assert result.code == 0, result.stderr
    assert snapshot(sandbox.home, sandbox.project, sandbox.data) == {}
    out = result.json
    assert out["ok"] is True and out["dry_run"] is True and out["errors"] == []
    assert (out["agent"], out["new_name"], out["role"], out["scope"]) == (
        "fullstack-developer", "my-dev", "fullstack-developer", "project")
    assert out["writes"] == [
        {"path": str(sandbox.project / ".claude" / "agents" / "my-dev.md"), "action": "create"},
        {"path": str(sandbox.project_config / "roles.json"), "action": "create"},
        {"path": str(sandbox.project_config / "ejected.json"), "action": "create"},
        {"path": str(sandbox.project_config / "policy.md"), "action": "create"},
    ]


def test_an_existing_agent_file_is_refused_and_nothing_is_written(run_eject, sandbox):
    target = sandbox.project / ".claude" / "agents" / "my-dev.md"
    target.parent.mkdir(parents=True)
    target.write_text("mine")
    before = snapshot(sandbox.home, sandbox.project, sandbox.data)
    result = run_eject("fullstack-developer", "my-dev", "--json")
    assert result.code == 1
    assert result.json["ok"] is False and "already exists" in result.json["errors"][0]
    assert snapshot(sandbox.home, sandbox.project, sandbox.data) == before


@pytest.mark.parametrize(
    ("agent", "new_name", "message"),
    [
        ("fullstack-developer", "firstwright:my-dev", "must not start with"),
        ("fullstack-developer", "../evil", "not a valid agent name"),
        ("fullstack-developer", "a/b", "not a valid agent name"),
        ("fullstack-developer", ".hidden", "not a valid agent name"),
        ("no-such-agent", "my-dev", "no firstwright agent"),
        ("../agents/x", "my-dev", "not a valid agent name"),
    ],
)
def test_bad_names_are_refused_and_nothing_is_written(run_eject, sandbox, agent, new_name, message):
    result = run_eject(agent, new_name, "--json")
    assert result.code == 1
    assert message in result.json["errors"][0]
    assert snapshot(sandbox.home, sandbox.project, sandbox.data) == {}


def test_a_name_mapped_to_another_role_is_refused(run_eject, sandbox):
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "roles.json").write_text('{"my-dev": "ui-designer"}')
    result = run_eject("fullstack-developer", "my-dev")
    assert result.code == 1 and "already maps" in result.stderr
    assert not (sandbox.project / ".claude").exists()


def test_a_malformed_role_map_is_refused_not_overwritten(run_eject, sandbox):
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "roles.json").write_text("{oops")
    assert run_eject("fullstack-developer", "my-dev").code == 1
    assert (sandbox.project_config / "roles.json").read_text() == "{oops"


def test_ejected_agent_keeps_its_slots_and_addenda(run_eject, run_script, sandbox):
    assert run_eject("fullstack-developer", "my-dev").code == 0
    (sandbox.project_config / "roles").mkdir()
    (sandbox.project_config / "roles" / "fullstack-developer.md").write_text("Use pnpm.")
    payload = {"session_id": "s1", "hook_event_name": "SubagentStart",
               "agent_id": "a1", "agent_type": "my-dev"}
    result = run_script("slots.py", payload)
    assert result.code == 0, result.stderr
    text = result.json["hookSpecificOutput"]["additionalContext"]
    assert "test-first" in text
    assert "Project addendum for fullstack-developer:\nUse pnpm." in text


def test_ejected_agent_git_push_is_blocked_by_the_guard(run_eject, run_script, sandbox):
    assert run_eject("fullstack-developer", "my-dev").code == 0
    payload = {
        "session_id": "11111111-2222-3333-4444-555555555555",
        "agent_id": "a0000000000000001",
        "agent_type": "my-dev",
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "git push origin main"},
        "cwd": str(sandbox.project),
    }
    result = run_script("guard.py", payload)
    assert result.code == 0, result.stderr
    out = result.json["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"].startswith("[firstwright guard: fullstack-developer, Bash ")
