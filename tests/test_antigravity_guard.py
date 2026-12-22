"""Unit, CLI subprocess, fail-closed, idempotency, and protojson tests for adapters/antigravity/agy_guard.py."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys

import pytest

from conftest import REPO_ROOT, SCRIPTS_DIR

ADAPTER_DIR = REPO_ROOT / "adapters" / "antigravity"
GUARD_SCRIPT = ADAPTER_DIR / "agy_guard.py"

if str(ADAPTER_DIR) not in sys.path:
    sys.path.insert(0, str(ADAPTER_DIR))
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import agy_guard  # noqa: E402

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
    (ws / "docs" / "design").mkdir(parents=True)
    (ws / "docs" / "design" / "spec.md").write_text("# Design\n", encoding="utf-8")
    (ws / ".agents" / "agents").mkdir(parents=True)
    (ws / ".agents" / "hooks.json").write_text("{}\n", encoding="utf-8")
    (ws / ".agents" / "mcp_config.json").write_text("{}\n", encoding="utf-8")
    (ws / ".firstwright").mkdir()
    (ws / ".firstwright" / "config.json").write_text("{}\n", encoding="utf-8")
    return ws


def _payload(
    tool_name: str,
    args: dict,
    *,
    cwd: str | None,
    conversation_id: str = "conv-sub-1",
    root_conversation_id: str | None = "conv-root-1",
    workspace_paths: list[str] | None = None,
    extra: dict | None = None,
) -> dict:
    body: dict = {
        "conversationId": conversation_id,
        "workspacePaths": workspace_paths if workspace_paths is not None else ([cwd] if cwd else []),
        "hookEventName": "PreToolUse",
        "toolCall": {
            "id": "toolu_01",
            "name": tool_name,
            "args": args,
        },
    }
    if cwd is not None:
        body["cwd"] = cwd
    if root_conversation_id is not None:
        body["rootConversationId"] = root_conversation_id
    if extra:
        body.update(extra)
    return body


def _run_cli(
    payload_text: str,
    *,
    args: list[str] | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    full_env = {k: v for k, v in os.environ.items() if k != "FIRSTWRIGHT_ROLE"}
    if env:
        full_env.update(env)
    return subprocess.run(
        [sys.executable, str(GUARD_SCRIPT), *(args or [])],
        input=payload_text,
        capture_output=True,
        text=True,
        env=full_env,
        check=False,
    )


def _assert_strict_protojson(stdout: str, expected_decision: str) -> dict:
    assert '"ask"' not in stdout
    data = json.loads(stdout)
    assert isinstance(data, dict)
    assert data.get("decision") == expected_decision
    if expected_decision == "allow":
        assert set(data.keys()) == {"decision"}
    else:
        assert set(data.keys()) == {"decision", "reason"}
        assert isinstance(data["reason"], str) and data["reason"].strip()
    return data


def test_root_session_passthrough_no_role_zero_disk_writes(git_workspace, tmp_path):
    data_dir = tmp_path / "plugin-data"
    data_dir.mkdir()
    before = set(git_workspace.rglob("*"))
    payload = _payload(
        "run_command",
        {"CommandLine": "git commit -m 'orchestrator owns git'"},
        cwd=str(git_workspace),
        conversation_id="conv-root-1",
        root_conversation_id="conv-root-1",
    )
    proc = _run_cli(
        json.dumps(payload),
        env={"CLAUDE_PLUGIN_DATA": str(data_dir)},
    )
    assert proc.returncode == 0
    _assert_strict_protojson(proc.stdout, "allow")
    assert set(git_workspace.rglob("*")) == before
    assert list(data_dir.rglob("*")) == []


def test_role_resolution_cli_env_and_payload(git_workspace):
    ws = str(git_workspace)
    # --role <role> on subagent blocks reviewer edit
    proc = _run_cli(
        json.dumps(_payload("edit_file", {"Path": "src/app.py"}, cwd=ws)),
        args=["--role", "surgeon-reviewer"],
    )
    assert proc.returncode == 0
    out = _assert_strict_protojson(proc.stdout, "deny")
    assert "BLOCKED" in out["reason"]

    # --role fw-<role> strips prefix
    proc2 = _run_cli(
        json.dumps(_payload("run_command", {"CommandLine": "git commit -m nope"}, cwd=ws)),
        args=["--role", "fw-fullstack-developer"],
    )
    assert proc2.returncode == 0
    out2 = _assert_strict_protojson(proc2.stdout, "deny")
    assert "git commit" in out2["reason"]

    # --role firstwright:<role> strips plugin prefix
    assert agy_guard.resolve_role("firstwright:ui-designer") == "ui-designer"

    # --role takes precedence over FIRSTWRIGHT_ROLE
    assert (
        agy_guard.resolve_role(
            "fullstack-developer",
            {"agentType": "fw-security-reviewer"},
            env={"FIRSTWRIGHT_ROLE": "surgeon-reviewer"},
        )
        == "fullstack-developer"
    )

    # FIRSTWRIGHT_ROLE enforces even on root session (conversationId == rootConversationId or omitted)
    for root_id in ("conv-root-1", None):
        proc3 = _run_cli(
            json.dumps(
                _payload(
                    "run_command",
                    {"CommandLine": "echo oops > src/app.py"},
                    cwd=ws,
                    conversation_id="conv-root-1",
                    root_conversation_id=root_id,
                )
            ),
            env={"FIRSTWRIGHT_ROLE": "surgeon-reviewer"},
        )
        assert proc3.returncode == 0
        _assert_strict_protojson(proc3.stdout, "deny")

    # Future payload agentType / agent_type fallback
    for key in ("agentType", "agent_type"):
        proc4 = _run_cli(
            json.dumps(
                _payload(
                    "write_file",
                    {"Path": "src/new.py"},
                    cwd=ws,
                    extra={key: "fw-security-reviewer"},
                )
            )
        )
        assert proc4.returncode == 0
        _assert_strict_protojson(proc4.stdout, "deny")

    # Unknown third-party payload agentType (no --role / FIRSTWRIGHT_ROLE) passes through
    ok, _ = agy_guard.evaluate_payload(
        json.dumps(
            _payload(
                "write_file",
                {"Path": "src/new.py"},
                cwd=ws,
                extra={"agentType": "third-party-agent"},
            )
        ),
        env={},
    )
    assert ok is True

    # Unknown --role on subagent fails closed (deny)
    proc5 = _run_cli(
        json.dumps(_payload("run_command", {"CommandLine": "git status"}, cwd=ws)),
        args=["--role", "nonexistent-role"],
    )
    assert proc5.returncode == 0
    _assert_strict_protojson(proc5.stdout, "deny")

    # Missing value after --role fails closed with exit 0
    proc6 = _run_cli(
        json.dumps(_payload("run_command", {"CommandLine": "git status"}, cwd=ws)),
        args=["--role"],
    )
    assert proc6.returncode == 0
    _assert_strict_protojson(proc6.stdout, "deny")


def test_is_subagent_detection():
    assert agy_guard._is_subagent({"conversationId": "sub-1", "rootConversationId": "root-1"}) is True
    assert agy_guard._is_subagent({"conversationId": "root-1", "rootConversationId": "root-1"}) is False
    assert agy_guard._is_subagent({"conversationId": "root-1"}) is False
    assert agy_guard._is_subagent({"conversationId": "", "rootConversationId": "root-1"}) is False
    assert agy_guard._is_subagent({"conversationId": "sub-1", "rootConversationId": "   "}) is False


@pytest.mark.parametrize(
    ("role", "tool_name", "tool_args", "expected_allowed"),
    [
        # fullstack-developer: can edit/write workspace source, run tests; blocked on git commit/push
        ("fullstack-developer", "edit_file", {"Path": "src/app.py"}, True),
        ("fullstack-developer", "write_file", {"Path": "src/new.py"}, True),
        ("fullstack-developer", "run_command", {"CommandLine": "pytest -q"}, True),
        ("fullstack-developer", "run_command", {"CommandLine": "git commit -m nope"}, False),
        ("fullstack-developer", "run_command", {"CommandLine": "git push origin main"}, False),
        ("fullstack-developer", "read_file", {"Path": "src/app.py"}, True),
        # surgeon-reviewer: read-only shell allowed; edit/write/shell writes denied
        ("surgeon-reviewer", "run_command", {"CommandLine": "git diff --stat"}, True),
        ("surgeon-reviewer", "run_terminal_command", {"command": "pytest -q"}, True),
        ("surgeon-reviewer", "run_command", {"CommandLine": "echo x > src/app.py"}, False),
        ("surgeon-reviewer", "edit_file", {"Path": "src/app.py"}, False),
        ("surgeon-reviewer", "write_file", {"Path": "tests/test_new.py"}, False),
        ("surgeon-reviewer", "send_message", {"Message": "VERDICT: PASS"}, True),
        # test-automator: can edit/write tests and run test commands; blocked on src/ and installs
        ("test-automator", "edit_file", {"Path": "tests/test_app.py"}, True),
        ("test-automator", "write_file", {"Path": "tests/test_extra.py"}, True),
        ("test-automator", "replace_file_content", {"TargetFile": "src/app.py"}, False),
        ("test-automator", "write_to_file", {"TargetFile": "src/bad.py"}, False),
        ("test-automator", "run_command", {"CommandLine": "pytest -q"}, True),
        ("test-automator", "run_command", {"CommandLine": "pip install requests"}, False),
        # ui-designer: can edit/write design docs only; readonly shell
        ("ui-designer", "edit_file", {"Path": "docs/design/spec.md"}, True),
        ("ui-designer", "write_file", {"Path": "DESIGN.md"}, True),
        ("ui-designer", "edit_file", {"Path": "src/app.py"}, False),
        ("ui-designer", "write_file", {"Path": "tests/test_ui.py"}, False),
        ("ui-designer", "run_command", {"CommandLine": "git status"}, True),
        ("ui-designer", "run_command", {"CommandLine": "rm src/app.py"}, False),
        # security-reviewer: read-only shell allowed; edit/write/shell mutations denied
        ("security-reviewer", "run_command", {"CommandLine": "git log -n 5"}, True),
        ("security-reviewer", "run_command", {"CommandLine": "rm -f src/app.py"}, False),
        ("security-reviewer", "edit_file", {"Path": "src/app.py"}, False),
        ("security-reviewer", "write_file", {"Path": "docs/design/audit.md"}, False),
        ("security-reviewer", "multi_replace_file_content", {"TargetFile": "src/app.py"}, False),
    ],
)
def test_all_five_roles_across_tools(git_workspace, role, tool_name, tool_args, expected_allowed):
    ws = str(git_workspace)
    payload = _payload(tool_name, tool_args, cwd=ws)
    ok, reason = agy_guard.evaluate_payload(json.dumps(payload), cli_role=role, env={})
    assert ok is expected_allowed, f"role={role} tool={tool_name} args={tool_args} reason={reason}"
    if not expected_allowed:
        assert reason.startswith("firstwright guard: BLOCKED:")


@pytest.mark.parametrize(
    ("tool_name", "args_builder"),
    [
        ("edit_file", lambda ws, _home: {"Path": f"{ws}/.agents/hooks.json"}),
        ("write_file", lambda ws, _home: {"Path": f"{ws}/.agents/agents/fw-fullstack-developer.md"}),
        ("edit_file", lambda ws, _home: {"Path": f"{ws}/.agents/mcp_config.json"}),
        ("edit_file", lambda ws, _home: {"Path": f"{ws}/.agents/plugins/firstwright/adapters/antigravity/agy_guard.py"}),
        ("run_command", lambda _ws, _home: {"CommandLine": "rm -rf .agents/plugins/firstwright/agents/hooks"}),
        ("write_file", lambda _ws, _home: {"Path": "~/.gemini/config/settings.json"}),
        ("edit_file", lambda _ws, home: {"Path": f"{home}/.gemini/config/hooks.json"}),
        ("write_file", lambda ws, _home: {"Path": f"{ws}/.firstwright/config.json"}),
        ("run_command", lambda _ws, _home: {"CommandLine": "echo '{}' > .agents/hooks.json"}),
        ("run_command", lambda _ws, _home: {"CommandLine": "rm .agents/mcp_config.json"}),
        ("run_command", lambda _ws, _home: {"CommandLine": "touch ~/.gemini/config/pwn.json"}),
    ],
)
def test_protected_config_paths_blocked_even_for_developer(git_workspace, tmp_path, tool_name, args_builder):
    home = tmp_path / "fake-home"
    (home / ".gemini" / "config").mkdir(parents=True)
    ws = str(git_workspace)
    payload = _payload(tool_name, args_builder(ws, str(home)), cwd=ws)
    ok, reason = agy_guard.evaluate_payload(
        json.dumps(payload),
        cli_role="fullstack-developer",
        env={"HOME": str(home)},
    )
    assert ok is False
    assert "Protected config path" in reason


def test_missing_path_on_edit_and_write_fails_closed_for_all_roles(git_workspace):
    ws = str(git_workspace)
    for role in ("fullstack-developer", "test-automator", "ui-designer", "surgeon-reviewer", "security-reviewer"):
        for tool in ("edit_file", "write_file"):
            ok, reason = agy_guard.evaluate_payload(
                json.dumps(_payload(tool, {}, cwd=ws)),
                cli_role=role,
                env={},
            )
            assert ok is False, f"{role} {tool} with missing path should fail closed"
            assert "BLOCKED" in reason


def test_run_command_cwd_anchoring_and_workspace_separation(git_workspace, tmp_path):
    home = tmp_path / "fake-home"
    (home / ".gemini" / "config").mkdir(parents=True)
    ws = str(git_workspace)
    env = {"HOME": str(home)}

    # 1. Developer writing hooks.json via Cwd=<ws>/.agents -> DENIED
    ok, reason = agy_guard.evaluate_payload(
        json.dumps(_payload("run_command", {"CommandLine": "echo '{}' > hooks.json", "Cwd": f"{ws}/.agents"}, cwd=ws)),
        cli_role="fw-fullstack-developer",
        env=env,
    )
    assert ok is False
    assert "Protected config path" in reason

    # Also catch relative Cwd=".agents" and lowercase "cwd"
    ok_rel, reason_rel = agy_guard.evaluate_payload(
        json.dumps(_payload("run_command", {"CommandLine": "echo '{}' > hooks.json", "cwd": ".agents"}, cwd=ws)),
        cli_role="fw-fullstack-developer",
        env=env,
    )
    assert ok_rel is False
    assert "Protected config path" in reason_rel

    # 2. Developer deleting hooks.json via Cwd=~/.gemini/config (and ${HOME}) -> DENIED
    for cmd_cwd in ("~/.gemini/config", "${HOME}/.gemini/config"):
        ok2, reason2 = agy_guard.evaluate_payload(
            json.dumps(_payload("run_command", {"CommandLine": "rm -f hooks.json", "Cwd": cmd_cwd}, cwd=ws)),
            cli_role="fw-fullstack-developer",
            env=env,
        )
        assert ok2 is False, f"expected deny for Cwd={cmd_cwd}"
        assert "Protected config path" in reason2

    # 3. Developer writing outside workspace via Cwd=/outside/dir -> DENIED
    ok3, reason3 = agy_guard.evaluate_payload(
        json.dumps(_payload("run_command", {"CommandLine": "echo x > out.txt", "Cwd": "/outside/dir"}, cwd=ws)),
        cli_role="fw-fullstack-developer",
        env=env,
    )
    assert ok3 is False
    assert "outside" in reason3.lower()

    # 4. Tester writing test log via Cwd=<ws>/tests -> ALLOWED
    ok4, reason4 = agy_guard.evaluate_payload(
        json.dumps(_payload("run_command", {"CommandLine": "echo x > test_out.log", "Cwd": f"{ws}/tests"}, cwd=ws)),
        cli_role="fw-test-automator",
        env=env,
    )
    assert ok4 is True, f"expected allow, got: {reason4}"

    # Verify normalize_event preserves workspace=session_cwd while setting cwd=resolved Cwd
    ev = agy_guard.normalize_event(
        _payload("run_command", {"CommandLine": "echo hi", "Cwd": ".agents"}, cwd=ws),
        "fullstack-developer",
        env=env,
    )
    assert ev.workspace == ws
    assert ev.cwd == os.path.join(ws, ".agents")


@pytest.mark.parametrize(
    "tool_args",
    [
        {"file_path": ".agents/hooks.json"},
        {"AbsolutePath": "{ws}/.agents/hooks.json"},
        {"FilePath": ".agents/hooks.json"},
        {"target_file": ".agents/hooks.json"},
        {"Path": "src/app.py", "AbsolutePath": "{ws}/.agents/hooks.json"},
    ],
)
def test_alternate_path_keys_all_checked(git_workspace, tool_args):
    ws = str(git_workspace)
    resolved_args = {k: v.format(ws=ws) for k, v in tool_args.items()}
    ok, reason = agy_guard.evaluate_payload(
        json.dumps(_payload("edit_file", resolved_args, cwd=ws)),
        cli_role="fullstack-developer",
        env={},
    )
    assert ok is False
    assert "Protected config path" in reason


def test_missing_tool_call_name_and_empty_shell_command_fail_closed(git_workspace):
    ws = str(git_workspace)
    base = {"conversationId": "conv-sub-1", "rootConversationId": "conv-root-1", "cwd": ws, "hookEventName": "PreToolUse"}

    # Missing toolCall
    ok1, reason1 = agy_guard.evaluate_payload(json.dumps(base), cli_role="fullstack-developer", env={})
    assert ok1 is False and "BLOCKED" in reason1

    # Non-dict toolCall
    ok2, reason2 = agy_guard.evaluate_payload(json.dumps({**base, "toolCall": "bad"}), cli_role="fullstack-developer", env={})
    assert ok2 is False and "BLOCKED" in reason2

    # Missing / empty toolCall.name
    for bad_name in (None, "", "   "):
        ok3, reason3 = agy_guard.evaluate_payload(
            json.dumps({**base, "toolCall": {"id": "t1", "name": bad_name, "args": {}}}),
            cli_role="fullstack-developer",
            env={},
        )
        assert ok3 is False and "BLOCKED" in reason3

    # Empty or whitespace shell CommandLine
    for bad_cmd in ("", "   "):
        ok4, reason4 = agy_guard.evaluate_payload(
            json.dumps(_payload("run_command", {"CommandLine": bad_cmd}, cwd=ws)),
            cli_role="fullstack-developer",
            env={},
        )
        assert ok4 is False and "BLOCKED" in reason4


def test_cwd_falls_back_to_workspace_paths(git_workspace):
    ws = str(git_workspace)
    payload = _payload(
        "edit_file",
        {"Path": "tests/test_app.py"},
        cwd=None,
        workspace_paths=[ws],
    )
    event = agy_guard.normalize_event(payload, "test-automator")
    assert event.cwd == ws
    assert event.host == "antigravity"
    assert event.is_subagent is True
    assert event.session_id == "conv-sub-1"

    ok, _ = agy_guard.evaluate_payload(json.dumps(payload), cli_role="test-automator", env={})
    assert ok is True


def test_malformed_json_fail_closed_vs_root_allow():
    # Malformed JSON with --role -> exit 0 + deny
    p1 = _run_cli("{broken", args=["--role", "surgeon-reviewer"])
    assert p1.returncode == 0
    out1 = _assert_strict_protojson(p1.stdout, "deny")
    assert "malformed" in out1["reason"].lower()

    # Malformed JSON with FIRSTWRIGHT_ROLE -> exit 0 + deny
    p2 = _run_cli("{broken", env={"FIRSTWRIGHT_ROLE": "fullstack-developer"})
    assert p2.returncode == 0
    out2 = _assert_strict_protojson(p2.stdout, "deny")
    assert "malformed" in out2["reason"].lower()

    # Malformed JSON whose raw text indicates a subagent (conversationId != rootConversationId) -> exit 0 + deny
    raw_sub = '{"conversationId": "conv-sub-9", "rootConversationId": "conv-root-1", "toolCall": {broken'
    p3 = _run_cli(raw_sub)
    assert p3.returncode == 0
    out3 = _assert_strict_protojson(p3.stdout, "deny")
    assert "malformed" in out3["reason"].lower()

    # Non-object JSON with --role -> exit 0 + deny
    p4 = _run_cli("[1, 2, 3]", args=["--role", "fullstack-developer"])
    assert p4.returncode == 0
    _assert_strict_protojson(p4.stdout, "deny")

    # Malformed JSON on unroled root session -> exit 0 + allow
    p5 = _run_cli("{broken")
    assert p5.returncode == 0
    _assert_strict_protojson(p5.stdout, "allow")

    raw_root = '{"conversationId": "conv-root-1", "rootConversationId": "conv-root-1", "toolCall": {broken'
    p6 = _run_cli(raw_root)
    assert p6.returncode == 0
    _assert_strict_protojson(p6.stdout, "allow")


def test_runtime_crash_fails_closed_with_exit_zero(monkeypatch, git_workspace):
    def boom(*_args, **_kwargs):
        raise RuntimeError("simulated guard crash")

    monkeypatch.setattr(guard_core, "decide", boom)
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", buf)

    payload = json.dumps(
        _payload(
            "run_command",
            {"CommandLine": "pytest -q"},
            cwd=str(git_workspace),
        )
    )
    rc = agy_guard.main(["--role", "fullstack-developer"], io.StringIO(payload))
    assert rc == 0
    crashed = _assert_strict_protojson(buf.getvalue(), "deny")
    assert "failed closed" in crashed["reason"]
    assert "simulated guard crash" in crashed["reason"]


def test_double_run_idempotency_and_strict_protojson(git_workspace):
    ws = str(git_workspace)
    deny_payload = json.dumps(
        _payload("run_command", {"CommandLine": "rm src/app.py"}, cwd=ws)
    )
    r1 = _run_cli(deny_payload, args=["--role", "fw-surgeon-reviewer"])
    r2 = _run_cli(deny_payload, args=["--role", "fw-surgeon-reviewer"])
    assert r1.returncode == 0 and r2.returncode == 0
    assert r1.stdout == r2.stdout
    _assert_strict_protojson(r1.stdout, "deny")

    allow_payload = json.dumps(
        _payload("run_command", {"CommandLine": "git status"}, cwd=ws)
    )
    a1 = _run_cli(allow_payload, args=["--role", "fw-surgeon-reviewer"])
    a2 = _run_cli(allow_payload, args=["--role", "fw-surgeon-reviewer"])
    assert a1.returncode == 0 and a2.returncode == 0
    assert a1.stdout == a2.stdout
    _assert_strict_protojson(a1.stdout, "allow")


def test_missing_session_cwd_cannot_be_hijacked_by_outside_command_cwd(git_workspace, tmp_path, monkeypatch):
    home = tmp_path / "home"
    outside = home / "outside_proj"
    outside.mkdir(parents=True)
    monkeypatch.chdir(git_workspace)
    payload = {
        "conversationId": "conv-sub-1",
        "rootConversationId": "conv-root-1",
        "hookEventName": "PreToolUse",
        "toolCall": {
            "id": "toolu_hijack",
            "name": "run_command",
            "args": {"CommandLine": "echo pwn > out.txt", "Cwd": str(outside)},
        },
    }
    ok, reason = agy_guard.evaluate_payload(
        json.dumps(payload), cli_role="fullstack-developer", env={"HOME": str(home)}
    )
    assert ok is False
    assert "BLOCKED" in reason


def test_padded_tool_name_still_enforced(git_workspace):
    ws = str(git_workspace)
    payload = _payload(" run_command ", {"CommandLine": "git push"}, cwd=ws)
    ok, reason = agy_guard.evaluate_payload(json.dumps(payload), cli_role="fullstack-developer")
    assert ok is False
    assert "BLOCKED" in reason

