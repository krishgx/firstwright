"""Unit, payload double-run, crash fail-closed, and lifecycle tests for adapters/codex."""

import io
import json
import subprocess
import sys

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR

ADAPTER_DIR = REPO_ROOT / "adapters" / "codex"
sys.path.insert(0, str(ADAPTER_DIR))
sys.path.insert(0, str(SCRIPTS_DIR))

import codex_guard  # noqa: E402
import codex_hooks  # noqa: E402
import install as codex_install  # noqa: E402

import guard_core  # noqa: E402


@pytest.fixture()
def git_workspace(tmp_path):
    ws = tmp_path / "repo"
    ws.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    (ws / "src").mkdir()
    (ws / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (ws / "tests").mkdir()
    (ws / "tests" / "test_app.py").write_text("assert True\n", encoding="utf-8")
    return ws


def _run_guard_cli(payload_text: str):
    return subprocess.run(
        [sys.executable, str(ADAPTER_DIR / "codex_guard.py")],
        input=payload_text,
        capture_output=True,
        text=True,
        check=False,
    )


def test_install_generates_valid_codex_agents_and_hooks(tmp_path):
    target = tmp_path / "proj"
    target.mkdir()
    written = codex_install.install(target / ".codex", write_agents_md=True)
    names = {p.name for p in written}
    assert {
        "fw-fullstack-developer.toml",
        "fw-surgeon-reviewer.toml",
        "fw-test-automator.toml",
        "fw-ui-designer.toml",
        "fw-security-reviewer.toml",
        "hooks.json",
        "AGENTS.md",
    } == names

    # Check TOML structure and exact name match
    for role in json.loads((PLUGIN_ROOT / "roles.json").read_text())["roles"]:
        toml_text = (target / ".codex" / "agents" / f"fw-{role}.toml").read_text(encoding="utf-8")
        assert f'name = "fw-{role}"' in toml_text
        assert "description = " in toml_text
        assert "developer_instructions = \"\"\"" in toml_text
        if sys.version_info >= (3, 11):
            import tomllib

            parsed = tomllib.loads(toml_text)
            assert parsed["name"] == f"fw-{role}"
            assert parsed["developer_instructions"].strip()

    hooks = json.loads((target / ".codex" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert set(hooks) == {"SessionStart", "PreToolUse", "SubagentStart", "SubagentStop"}

    # Role text uses the names that exist in Codex
    agents = {p.stem: p.read_text(encoding="utf-8") for p in (target / ".codex" / "agents").glob("*.toml")}
    assert not [name for name, text in agents.items() if "firstwright:" in text]
    assert "(default `test-first`)" in agents["fw-fullstack-developer"]
    assert "fw-security-reviewer" in agents["fw-surgeon-reviewer"]

    # Optional role filtering
    target2 = tmp_path / "proj2"
    target2.mkdir()
    written2 = codex_install.install(target2 / ".codex", include_designer=False, include_security=False)
    names2 = {p.name for p in written2}
    assert "fw-ui-designer.toml" not in names2
    assert "fw-security-reviewer.toml" not in names2
    assert "fw-fullstack-developer.toml" in names2


def _files(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _commands(hooks_path, event):
    groups = json.loads(hooks_path.read_text(encoding="utf-8"))["hooks"][event]
    return [handler["command"] for group in groups for handler in group["hooks"]]


def test_install_keeps_the_users_agents_md_and_adds_one_section(tmp_path):
    mine = b"# My rules\n\nUse tabs. Caf\xc3\xa9.\n"
    agents_md = tmp_path / "AGENTS.md"
    agents_md.write_bytes(mine)

    codex_install.install(tmp_path / ".codex", write_agents_md=True)
    first = agents_md.read_bytes()
    assert first.startswith(mine)
    codex_install.install(tmp_path / ".codex", write_agents_md=True)
    assert agents_md.read_bytes() == first
    assert first.count(b"# firstwright orchestration policy") == 1


def test_install_keeps_the_users_codex_hooks_and_replaces_an_old_clones(tmp_path):
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    hooks_path = codex_dir / "hooks.json"
    old = codex_install.build_hooks_json(tmp_path / "old clone" / "adapters" / "codex")
    lint = {"matcher": "Bash", "hooks": [{"type": "command", "command": "my-lint", "timeout": 5}]}
    old["hooks"]["PreToolUse"].insert(0, lint)
    old["hooks"]["Stop"] = [{"hooks": [{"type": "command", "command": "say done"}]}]
    old["note"] = "mine"
    hooks_path.write_text(json.dumps(old), encoding="utf-8")

    codex_install.install(codex_dir)
    first = hooks_path.read_bytes()
    codex_install.install(codex_dir)
    assert hooks_path.read_bytes() == first

    data = json.loads(first)
    assert data["note"] == "mine"
    assert data["hooks"]["Stop"] == old["hooks"]["Stop"]
    assert data["hooks"]["PreToolUse"][0] == lint
    guard = str(ADAPTER_DIR / "codex_guard.py")
    assert _commands(hooks_path, "PreToolUse") == ["my-lint", f'python3 "{guard}"']
    for event in ("SessionStart", "SubagentStart", "SubagentStop"):
        assert len(_commands(hooks_path, event)) == 1
    assert "old clone" not in first.decode("utf-8")


@pytest.mark.parametrize(
    ("name", "content"),
    [
        (".codex/hooks.json", b"{not json"),
        (".codex/hooks.json", b"[]"),
        (".codex/hooks.json", b'{"hooks": {"Stop": {}}}'),
        (".codex/hooks.json", b'{"hooks": {"Stop": [], "Stop": []}}'),
        ("AGENTS.md", b"caf\xe9\n"),
        ("AGENTS.md", b"<!-- firstwright:begin -->\nno end\n"),
    ],
)
def test_cli_refuses_a_file_it_cannot_merge_and_writes_nothing(tmp_path, capsys, name, content):
    path = tmp_path / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(content)
    before = _files(tmp_path)

    assert codex_install.main(["--target", str(tmp_path), "--with-agents-md"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("Error: ") and path.name in err
    assert _files(tmp_path) == before
    assert not (tmp_path / ".codex" / "agents").exists()


def test_guard_blocks_and_allows_codex_tools(git_workspace):
    ws = str(git_workspace)

    # Main session (no agent_type) passes immediately
    ok, _ = codex_guard.evaluate_payload(json.dumps({
        "session_id": "s1",
        "cwd": ws,
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "git commit -m ok"},
    }))
    assert ok is True

    # Reviewer cannot write via Bash
    ok, reason = codex_guard.evaluate_payload(json.dumps({
        "session_id": "s1",
        "agent_id": "a1",
        "agent_type": "fw-surgeon-reviewer",
        "cwd": ws,
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "echo oops > src/app.py"},
    }))
    assert ok is False
    assert "BLOCKED" in reason

    # Reviewer CAN read via Bash
    ok, _ = codex_guard.evaluate_payload(json.dumps({
        "session_id": "s1",
        "agent_id": "a1",
        "agent_type": "fw-surgeon-reviewer",
        "cwd": ws,
        "hook_event_name": "PreToolUse",
        "tool_name": "exec_command",
        "tool_input": {"cmd": "git diff --stat"},
    }))
    assert ok is True

    # Test automator apply_patch: allowed on tests/, blocked on src/
    patch_test = "*** Begin Patch\n*** Update File: tests/test_app.py\n@@\n+assert 1 == 1\n*** End Patch"
    ok, _ = codex_guard.evaluate_payload(json.dumps({
        "session_id": "s1",
        "agent_id": "a2",
        "agent_type": "fw-test-automator",
        "cwd": ws,
        "tool_name": "apply_patch",
        "tool_input": {"command": patch_test},
    }))
    assert ok is True

    patch_src = "*** Begin Patch\n*** Update File: src/app.py\n@@\n+x = 2\n*** End Patch"
    ok, reason = codex_guard.evaluate_payload(json.dumps({
        "session_id": "s1",
        "agent_id": "a2",
        "agent_type": "fw-test-automator",
        "cwd": ws,
        "tool_name": "apply_patch",
        "tool_input": {"command": patch_src},
    }))
    assert ok is False
    assert "test files" in reason

    # Developer blocked from git commit and bare interactive bash (write_stdin mitigation)
    ok, reason = codex_guard.evaluate_payload(json.dumps({
        "session_id": "s1",
        "agent_id": "a3",
        "agent_type": "fw-fullstack-developer",
        "cwd": ws,
        "tool_name": "Bash",
        "tool_input": {"command": "git commit -m nope"},
    }))
    assert ok is False
    assert "git commit" in reason

    ok, reason = codex_guard.evaluate_payload(json.dumps({
        "session_id": "s1",
        "agent_id": "a3",
        "agent_type": "fw-fullstack-developer",
        "cwd": ws,
        "tool_name": "exec_command",
        "tool_input": {"cmd": "bash"},
    }))
    assert ok is False
    assert "interactive shells" in reason


def test_double_run_idempotency_and_never_emits_ask(git_workspace):
    payload = json.dumps({
        "session_id": "s1",
        "agent_id": "a1",
        "agent_type": "fw-surgeon-reviewer",
        "cwd": str(git_workspace),
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "rm src/app.py"},
    })
    r1 = _run_guard_cli(payload)
    r2 = _run_guard_cli(payload)
    assert r1.returncode == 0 and r2.returncode == 0
    assert r1.stdout == r2.stdout
    out = json.loads(r1.stdout)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert '"ask"' not in r1.stdout


def test_crash_and_malformed_json_fail_closed_with_exit_zero(monkeypatch, git_workspace):
    # Malformed JSON that claims a subagent must fail closed with exit 0 + deny JSON (Codex fails open on exit 1)
    bad = _run_guard_cli('{"agent_type": "fw-surgeon-reviewer", "tool_input": {broken')
    assert bad.returncode == 0
    out = json.loads(bad.stdout)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"

    # Unexpected runtime exception inside guard_core.decide must also fail closed with exit 0 + deny JSON
    def boom(*_args, **_kwargs):
        raise RuntimeError("simulated guard crash")

    monkeypatch.setattr(guard_core, "decide", boom)
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", buf)
    payload = json.dumps({
        "session_id": "s1",
        "agent_id": "a1",
        "agent_type": "fw-fullstack-developer",
        "cwd": str(git_workspace),
        "tool_name": "Bash",
        "tool_input": {"command": "pytest"},
    })
    rc = codex_guard.main(io.StringIO(payload))
    assert rc == 0
    crashed = json.loads(buf.getvalue())
    assert crashed["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "failed closed" in crashed["hookSpecificOutput"]["permissionDecisionReason"]


# --- A whole session as one role (FIRSTWRIGHT_ROLE) ---

WRITE, READ, TEST = "echo x > src/app.py", "cat src/app.py", "echo x > tests/test_app.py"


def _in_session(monkeypatch, role, workspace, command, **extra):
    """The guard's answer to a shell command in a session that was started as this role."""
    if role is None:
        monkeypatch.delenv("FIRSTWRIGHT_ROLE", raising=False)
    else:
        monkeypatch.setenv("FIRSTWRIGHT_ROLE", role)
    payload = {"session_id": "s1", "cwd": str(workspace), "tool_name": "Bash", "tool_input": {"command": command}, **extra}
    return codex_guard.evaluate_payload(json.dumps(payload))


@pytest.mark.parametrize("role", ["surgeon-reviewer", "fw-surgeon-reviewer"])
def test_a_session_started_as_a_reviewer_reads_and_does_not_write(monkeypatch, git_workspace, role):
    allowed, reason = _in_session(monkeypatch, role, git_workspace, WRITE)
    assert not allowed and "firstwright guard: BLOCKED: surgeon-reviewer" in reason
    assert _in_session(monkeypatch, role, git_workspace, READ) == (True, "")


def test_a_session_started_as_an_unknown_role_is_denied_with_its_name(monkeypatch, git_workspace):
    for extra in ({}, {"agent_type": "fw-fullstack-developer"}):
        allowed, reason = _in_session(monkeypatch, "fw-nobody", git_workspace, READ, **extra)
        assert not allowed and "fw-nobody" in reason


@pytest.mark.parametrize("raw", ["", "{broken", "null", "[]", "{}", '{"tool_name": "Bash"}', '{"tool_name": "Bash", "tool_input": {"command": ["rm", "x"]}}'])
def test_a_malformed_payload_is_denied_only_in_a_session_with_a_role(monkeypatch, raw):
    monkeypatch.setenv("FIRSTWRIGHT_ROLE", "surgeon-reviewer")
    allowed, reason = codex_guard.evaluate_payload(raw)
    assert not allowed and "subagent" not in reason
    monkeypatch.delenv("FIRSTWRIGHT_ROLE")
    assert codex_guard.evaluate_payload(raw) == (True, "")


@pytest.mark.parametrize("agent", ["explorer", "surgeon-reviewer", "fw-nobody", "fw-fullstack-developer", "firstwright:fullstack-developer"])
def test_an_agent_inside_a_role_session_keeps_the_limits_of_the_session(monkeypatch, git_workspace, agent):
    allowed, reason = _in_session(monkeypatch, "surgeon-reviewer", git_workspace, WRITE, agent_type=agent)
    assert not allowed and "surgeon-reviewer" in reason
    assert _in_session(monkeypatch, "surgeon-reviewer", git_workspace, READ, agent_type=agent) == (True, "")


def test_a_stricter_agent_inside_a_role_session_also_keeps_its_own_limits(monkeypatch, git_workspace):
    assert _in_session(monkeypatch, "fullstack-developer", git_workspace, WRITE) == (True, "")
    allowed, reason = _in_session(monkeypatch, "fullstack-developer", git_workspace, WRITE, agent_type="fw-surgeon-reviewer")
    assert not allowed and "surgeon-reviewer" in reason


@pytest.mark.parametrize("role", [None, "", " "])
def test_a_plain_session_is_untouched(monkeypatch, git_workspace, role):
    for command in (WRITE, "git commit -m x", "bash"):
        assert _in_session(monkeypatch, role, git_workspace, command) == (True, "")


def test_the_interactive_shell_message_is_true_for_a_role_session(monkeypatch, git_workspace):
    allowed, reason = _in_session(monkeypatch, "fullstack-developer", git_workspace, "bash")
    assert not allowed and "interactive shells" in reason and "subagent" not in reason


@pytest.mark.parametrize(
    ("note_size", "project_size", "taste_size", "loaded"),
    [(1_500, 0, 0, True), (2_600, 0, 0, False), (1_500, 1_900, 0, False), (1_500, 1_900, 1_400, False)],
)
def test_codex_session_start_loads_the_whole_handoff_or_points_to_it(
    tmp_path, monkeypatch, note_size, project_size, taste_size, loaded
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    folder = tmp_path / "proj" / ".firstwright"
    folder.mkdir(parents=True)
    note = "NOTE-START " + "n" * note_size + " NOTE-END"
    (folder / "handoff.md").write_text(note, encoding="utf-8")
    (folder / "project.md").write_text("p" * project_size, encoding="utf-8")
    (folder / "taste.md").write_text("t" * taste_size, encoding="utf-8")

    ctx = codex_hooks.build_session_context(str(folder.parent))
    assert len(ctx) <= codex_hooks.CODEX_CONTEXT_CAP
    assert (note in ctx) is loaded
    assert ("NOTE-START" in ctx) is loaded
    assert (str(folder / "handoff.md") in ctx) is not loaded
    assert ("read the whole file and catch up" in ctx) is not loaded


def test_codex_session_start_and_tracker_sync_lifecycle(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / ".firstwright").mkdir()
    (proj / ".firstwright" / "project.md").write_text("Codex project memory.\n", encoding="utf-8")
    (proj / ".firstwright" / "taste.md").write_text("Prefer short functions.\n", encoding="utf-8")
    (proj / ".firstwright" / "handoff.md").write_text("Next: run M1-1.\n", encoding="utf-8")
    (proj / ".firstwright" / "roles").mkdir()
    (proj / ".firstwright" / "roles" / "fullstack-developer.md").write_text("Use strict types.\n", encoding="utf-8")

    # Seed markdown tracker ticket M1-1
    tracker_none = SCRIPTS_DIR / "tracker_none.py"
    imp = {
        "tickets": [
            {"ref": "M1", "kind": "milestone", "title": "Init", "milestone": "M1", "sort_order": 0},
            {"ref": "M1-1", "kind": "task", "title": "Build API", "milestone": "M1", "parent": "M1", "sort_order": 1},
        ]
    }
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(PLUGIN_ROOT))
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_TRACKER", "none")
    subprocess.run(
        [sys.executable, str(tracker_none), "create", "-"],
        input=json.dumps(imp),
        text=True,
        cwd=str(proj),
        check=True,
    )

    # SessionStart injects compact context under Codex token cap
    out = codex_hooks.handle_event("session-start", {"cwd": str(proj)})
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert len(ctx) <= codex_hooks.CODEX_CONTEXT_CAP
    assert "Full (OpenAI Codex adapter)" in ctx
    assert "Codex project memory." in ctx
    assert "Prefer short functions." in ctx
    assert "Next: run M1-1." in ctx

    # SubagentStart -> moves M1-1 to in_progress and injects project memory, taste, and role addenda
    sub_out = codex_hooks.handle_event("subagent-start", {
        "cwd": str(proj),
        "agent_id": "codex-a1",
        "agent_type": "fw-fullstack-developer",
        "prompt": "Implement ticket M1-1",
    })
    sub_ctx = sub_out["hookSpecificOutput"]["additionalContext"]
    assert sub_out["hookSpecificOutput"]["hookEventName"] == "SubagentStart"
    assert "Codex project memory." in sub_ctx
    assert "Prefer short functions." in sub_ctx
    assert "Use strict types." in sub_ctx
    assert "Next: run M1-1." not in sub_ctx
    shown = json.loads(
        subprocess.run([sys.executable, str(tracker_none), "show", "M1-1", "--json"], capture_output=True, text=True, cwd=str(proj), check=True).stdout
    )
    assert shown["status"] == "in_progress"

    # SubagentStop -> records dated note
    codex_hooks.handle_event("subagent-stop", {
        "cwd": str(proj),
        "agent_id": "codex-a1",
        "agent_type": "fw-fullstack-developer",
        "last_assistant_message": "VERDICT: PASS",
    })
    shown2 = json.loads(
        subprocess.run([sys.executable, str(tracker_none), "show", "M1-1", "--json"], capture_output=True, text=True, cwd=str(proj), check=True).stdout
    )
    assert any("fullstack-developer finished" in n for n in shown2["notes"])


@pytest.mark.parametrize("role", ["surgeon-reviewer", "nobody"])
def test_a_session_that_is_one_helper_does_not_get_the_main_sessions_policy(tmp_path, monkeypatch, role):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("FIRSTWRIGHT_ROLE", raising=False)
    assert "orchestrat" in json.dumps(codex_hooks.handle_event("session-start", {"cwd": str(tmp_path)}))
    monkeypatch.setenv("FIRSTWRIGHT_ROLE", role)
    assert codex_hooks.handle_event("session-start", {"cwd": str(tmp_path)}) is None
