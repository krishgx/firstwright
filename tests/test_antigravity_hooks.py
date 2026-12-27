"""Unit and CLI subprocess tests for adapters/antigravity/agy_hooks.py."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR

ADAPTER_DIR = REPO_ROOT / "adapters" / "antigravity"
HOOKS_SCRIPT = ADAPTER_DIR / "agy_hooks.py"
TRACKER_NONE = SCRIPTS_DIR / "tracker_none.py"

_PASSTHROUGH = ("PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL")


def _run_hook_cli(
    event: str,
    stdin_text: str,
    *,
    role: str | None = None,
    cwd: Path | None = None,
    home: Path | None = None,
    env_extra: dict[str, str | None] | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, str(HOOKS_SCRIPT), event]
    if role is not None:
        cmd.extend(["--role", role])
    env = {k: os.environ[k] for k in _PASSTHROUGH if k in os.environ}
    env["CLAUDE_PLUGIN_ROOT"] = str(PLUGIN_ROOT)
    env["CLAUDE_PLUGIN_OPTION_TRACKER"] = "none"
    if home is not None:
        env["HOME"] = str(home)
        env["USERPROFILE"] = str(home)
        env["XDG_CONFIG_HOME"] = str(home / ".config")
    for k, v in (env_extra or {}).items():
        if v is None:
            env.pop(k, None)
        else:
            env[k] = v
    return subprocess.run(
        cmd,
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=str(cwd) if cwd is not None else str(REPO_ROOT),
        check=False,
    )


def test_session_start_root_injects_policy_taste_and_handoff(tmp_path):
    home = tmp_path / "home"
    proj = tmp_path / "proj"
    (proj / ".firstwright").mkdir(parents=True)
    home.mkdir()

    # Over-cap taste.md and project.md should be truncated to their caps
    (proj / ".firstwright" / "project.md").write_text("Bookmind core invariants.\n" + ("p" * 2_500), encoding="utf-8")
    (proj / ".firstwright" / "taste.md").write_text("Prefer crisp interfaces.\n" + ("x" * 2_000), encoding="utf-8")
    (proj / ".firstwright" / "handoff.md").write_text("Next slice: M7-3 hooks.\n", encoding="utf-8")

    payload = {
        "conversationId": "conv-root-1",
        "rootConversationId": "conv-root-1",
        "cwd": str(proj),
    }
    proc = _run_hook_cli("session-start", json.dumps(payload), cwd=tmp_path, home=home)
    assert proc.returncode == 0, proc.stderr

    out = json.loads(proc.stdout)
    assert "injectSteps" in out
    assert isinstance(out["injectSteps"], list) and len(out["injectSteps"]) == 1
    ctx = out["injectSteps"][0]["systemMessage"]["systemMessage"]

    assert "Support level: **Advisory**" not in ctx
    assert (
        "Support level: **Full (Google Antigravity adapter)**: per-agent hooks run `agy_guard.py` "
        "to enforce role limits on `fw-*` subagents (`fw-fullstack-developer`, `fw-surgeon-reviewer`, "
        "`fw-test-automator`, `fw-ui-designer`, `fw-security-reviewer`)."
    ) in ctx
    assert "Bookmind core invariants." in ctx
    assert "Prefer crisp interfaces." in ctx
    assert "truncated to cap" in ctx
    assert "Next slice: M7-3 hooks." in ctx
    assert len(ctx) <= 12_000


def test_session_start_uses_workspace_paths_and_user_taste_fallback(tmp_path):
    home = tmp_path / "home"
    user_fw = home / ".config" / "firstwright"
    user_fw.mkdir(parents=True)
    (user_fw / "taste.md").write_text("User-global taste note.\n", encoding="utf-8")

    proj = tmp_path / "proj"
    (proj / ".firstwright").mkdir(parents=True)
    (proj / ".firstwright" / "handoff.md").write_text("Handoff from workspacePaths.\n", encoding="utf-8")

    payload = {
        "conversationId": "conv-root-2",
        "workspacePaths": [str(proj)],
    }
    proc = _run_hook_cli("session-start", json.dumps(payload), cwd=tmp_path, home=home)
    assert proc.returncode == 0, proc.stderr

    out = json.loads(proc.stdout)
    ctx = out["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "User-global taste note." in ctx
    assert "Handoff from workspacePaths." in ctx


@pytest.mark.parametrize(("size", "loaded"), [(1_500, True), (2_600, False)])
def test_session_start_loads_the_whole_handoff_or_points_to_it(tmp_path, size, loaded):
    home = tmp_path / "home"
    home.mkdir()
    proj = tmp_path / "proj"
    (proj / ".firstwright").mkdir(parents=True)
    note = "NOTE-START " + "n" * size + " NOTE-END"
    (proj / ".firstwright" / "handoff.md").write_text(note, encoding="utf-8")

    proc = _run_hook_cli("session-start", json.dumps({"cwd": str(proj)}), cwd=tmp_path, home=home)
    assert proc.returncode == 0, proc.stderr
    ctx = json.loads(proc.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert (note in ctx) is loaded
    assert ("NOTE-START" in ctx) is loaded
    assert (str(proj / ".firstwright" / "handoff.md") in ctx) is not loaded
    assert ("read the whole file and catch up" in ctx) is not loaded


def _seed_tickets(proj: Path, tickets: list[dict]) -> None:
    env = {k: os.environ[k] for k in _PASSTHROUGH if k in os.environ}
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    env["CLAUDE_PLUGIN_ROOT"] = str(PLUGIN_ROOT)
    env["CLAUDE_PLUGIN_OPTION_TRACKER"] = "none"
    subprocess.run(
        [sys.executable, str(TRACKER_NONE), "create", "-"],
        input=json.dumps({"tickets": tickets}),
        text=True,
        env=env,
        cwd=str(proj),
        check=True,
    )


def _show_ticket(proj: Path, ref: str) -> dict:
    env = {k: os.environ[k] for k in _PASSTHROUGH if k in os.environ}
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    env["CLAUDE_PLUGIN_ROOT"] = str(PLUGIN_ROOT)
    env["CLAUDE_PLUGIN_OPTION_TRACKER"] = "none"
    res = subprocess.run(
        [sys.executable, str(TRACKER_NONE), "show", ref, "--json"],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(proj),
        check=True,
    )
    return json.loads(res.stdout)


def test_session_start_suppresses_injection_for_subagent(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    payload = {
        "conversationId": "conv-child-42",
        "rootConversationId": "conv-root-1",
        "cwd": str(proj),
    }
    proc = _run_hook_cli("session-start", json.dumps(payload), cwd=proj, home=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {}


def test_session_start_injects_project_memory_taste_and_addenda_for_subagent(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    proj = tmp_path / "proj"
    (proj / ".firstwright" / "roles").mkdir(parents=True)
    (proj / ".firstwright" / "project.md").write_text("Never touch prod seed account.\n", encoding="utf-8")
    (proj / ".firstwright" / "taste.md").write_text("Keep functions small.\n", encoding="utf-8")
    (proj / ".firstwright" / "handoff.md").write_text("Orchestrator handoff only.\n", encoding="utf-8")
    (proj / ".firstwright" / "roles" / "fullstack-developer.md").write_text("Mirror apps/web ESLint.\n", encoding="utf-8")

    payload = {
        "conversationId": "conv-child-42",
        "rootConversationId": "conv-root-1",
        "agentType": "fw-fullstack-developer",
        "cwd": str(proj),
    }
    proc = _run_hook_cli("session-start", json.dumps(payload), cwd=tmp_path, home=home)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    ctx = out["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "Never touch prod seed account." in ctx
    assert "Keep functions small." in ctx
    assert "Mirror apps/web ESLint." in ctx
    # Must NOT leak orchestrator policy or handoff into subagents
    assert "firstwright orchestration policy" not in ctx
    assert "Orchestrator handoff only." not in ctx


def test_subagent_start_moves_ticket_to_in_progress_and_allows(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _seed_tickets(
        proj,
        [
            {"ref": "M7", "kind": "milestone", "title": "Antigravity", "milestone": "M7", "sort_order": 0},
            {"ref": "M7-3", "kind": "task", "title": "Hooks", "milestone": "M7", "parent": "M7", "sort_order": 1},
        ],
    )

    payload = {
        "conversationId": "conv-root-1",
        "cwd": str(proj),
        "toolCall": {
            "name": "invoke_subagent",
            "args": {
                "TypeName": "fw-fullstack-developer",
                "Role": "Implement M7-3 hooks",
                "Prompt": "Ticket: M7-3 — build agy_hooks.py",
            },
        },
    }
    proc = _run_hook_cli("subagent-start", json.dumps(payload), cwd=tmp_path, home=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {"decision": "allow"}
    assert _show_ticket(proj, "M7-3")["status"] == "in_progress"


def test_subagent_start_reopens_bug_parent_from_in_review_and_done(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _seed_tickets(
        proj,
        [
            {"ref": "M7", "kind": "milestone", "title": "Antigravity", "milestone": "M7", "sort_order": 0},
            {
                "ref": "M7-1",
                "kind": "task",
                "title": "Feature A",
                "milestone": "M7",
                "parent": "M7",
                "status": "in_review",
                "sort_order": 1,
            },
            {
                "ref": "M7-2",
                "kind": "bug",
                "title": "Fix crash in A",
                "milestone": "M7",
                "parent": "M7-1",
                "status": "todo",
                "sort_order": 2,
            },
            {
                "ref": "M7-3",
                "kind": "task",
                "title": "Feature B",
                "milestone": "M7",
                "parent": "M7",
                "status": "done",
                "sort_order": 3,
            },
            {
                "ref": "M7-4",
                "kind": "bug",
                "title": "Fix edge case in B",
                "milestone": "M7",
                "parent": "M7-3",
                "status": "todo",
                "sort_order": 4,
            },
        ],
    )

    # Reopen in_review parent via single-entry form
    payload_1 = {
        "cwd": str(proj),
        "toolCall": {
            "args": {
                "TypeName": "fw-fullstack-developer",
                "Role": "Fix bug M7-2",
                "Prompt": "Fixing bug M7-2",
            }
        },
    }
    proc1 = _run_hook_cli("subagent-start", json.dumps(payload_1), cwd=tmp_path, home=tmp_path)
    assert proc1.returncode == 0
    assert json.loads(proc1.stdout) == {"decision": "allow"}
    assert _show_ticket(proj, "M7-2")["status"] == "in_progress"
    parent1 = _show_ticket(proj, "M7-1")
    assert parent1["status"] == "in_progress"
    assert any("Reopened to in_progress while fixing bug M7-2" in n for n in parent1["notes"])

    # Reopen done parent via Subagents list form
    payload_2 = {
        "workspacePaths": [str(proj)],
        "toolCall": {
            "args": {
                "Subagents": [
                    {
                        "TypeName": "firstwright:fullstack-developer",
                        "Role": "Fix bug M7-4",
                        "Prompt": "Ticket M7-4",
                    }
                ]
            }
        },
    }
    proc2 = _run_hook_cli("subagent-start", json.dumps(payload_2), cwd=tmp_path, home=tmp_path)
    assert proc2.returncode == 0
    assert json.loads(proc2.stdout) == {"decision": "allow"}
    assert _show_ticket(proj, "M7-4")["status"] == "in_progress"
    parent2 = _show_ticket(proj, "M7-3")
    assert parent2["status"] == "in_progress"
    assert any("Reopened to in_progress while fixing bug M7-4" in n for n in parent2["notes"])


def test_subagent_start_list_form_and_ignores_non_firstwright_subagents(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _seed_tickets(
        proj,
        [
            {"ref": "M7", "kind": "milestone", "title": "Antigravity", "milestone": "M7", "sort_order": 0},
            {"ref": "M7-1", "kind": "task", "title": "Untouched", "milestone": "M7", "parent": "M7", "sort_order": 1},
            {"ref": "M7-2", "kind": "task", "title": "Bare role", "milestone": "M7", "parent": "M7", "sort_order": 2},
        ],
    )

    payload = {
        "cwd": str(proj),
        "toolCall": {
            "args": {
                "Subagents": [
                    {"TypeName": "general-purpose", "Role": "Explore M7-1", "Prompt": "Ticket M7-1"},
                    {"TypeName": "fw-not-a-role", "Role": "Other M7-1", "Prompt": "Ticket M7-1"},
                    {"TypeName": "fullstack-developer", "Role": "Build M7-2", "Prompt": "Ticket M7-2"},
                ]
            }
        },
    }
    proc = _run_hook_cli("subagent-start", json.dumps(payload), cwd=tmp_path, home=tmp_path)
    assert proc.returncode == 0
    assert json.loads(proc.stdout) == {"decision": "allow"}
    assert _show_ticket(proj, "M7-1")["status"] == "todo"
    assert _show_ticket(proj, "M7-2")["status"] == "in_progress"


def test_subagent_start_allows_even_when_tracker_sync_raises(tmp_path, monkeypatch):
    sys.path.insert(0, str(ADAPTER_DIR))
    sys.path.insert(0, str(SCRIPTS_DIR))
    import agy_hooks

    import tracker_sync

    def boom(_payload):
        raise RuntimeError("simulated tracker crash")

    monkeypatch.setattr(tracker_sync, "on_subagent_start", boom)
    out = agy_hooks.handle_event(
        "subagent-start",
        {
            "cwd": str(tmp_path),
            "toolCall": {
                "args": {
                    "TypeName": "fw-fullstack-developer",
                    "Role": "Build M7-3",
                    "Prompt": "Ticket M7-3",
                }
            },
        },
    )
    assert out == {"decision": "allow"}


def test_subagent_stop_records_completion_note_from_last_user_input(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _seed_tickets(
        proj,
        [
            {"ref": "M7", "kind": "milestone", "title": "Antigravity", "milestone": "M7", "sort_order": 0},
            {"ref": "M7-3", "kind": "task", "title": "Hooks", "milestone": "M7", "parent": "M7", "sort_order": 1},
        ],
    )

    payload = {
        "cwd": str(proj),
        "fullyIdle": True,
        "terminationReason": "END_TURN",
        "lastUserInput": "Implement ticket M7-3 cleanly.",
    }
    proc = _run_hook_cli(
        "subagent-stop",
        json.dumps(payload),
        role="fullstack-developer",
        cwd=tmp_path,
        home=tmp_path,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out == {}
    assert "decision" not in out

    ticket = _show_ticket(proj, "M7-3")
    assert any("fullstack-developer finished (completed)." in n for n in ticket["notes"])


def test_subagent_stop_records_cap_stop_for_cap_termination_reasons(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _seed_tickets(
        proj,
        [
            {"ref": "M7", "kind": "milestone", "title": "Antigravity", "milestone": "M7", "sort_order": 0},
            {"ref": "M7-1", "kind": "task", "title": "T1", "milestone": "M7", "parent": "M7", "sort_order": 1},
            {"ref": "M7-2", "kind": "task", "title": "T2", "milestone": "M7", "parent": "M7", "sort_order": 2},
            {"ref": "M7-3", "kind": "task", "title": "T3", "milestone": "M7", "parent": "M7", "sort_order": 3},
        ],
    )

    for ref, reason, role in (
        ("M7-1", "MAX_INVOCATIONS", "fullstack-developer"),
        ("M7-2", "MAX_FORCED_INVOCATIONS", "fw-test-automator"),
        ("M7-3", "MAX_TOKEN_BUDGET_EXCEEDED", "fw-surgeon-reviewer"),
    ):
        payload = {
            "cwd": str(proj),
            "fullyIdle": True,
            "terminationReason": reason,
            "lastUserInput": f"Work on {ref}",
        }
        proc = _run_hook_cli("subagent-stop", json.dumps(payload), role=role, cwd=tmp_path, home=tmp_path)
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout) == {}

    assert any("fullstack-developer CAP STOP" in n for n in _show_ticket(proj, "M7-1")["notes"])
    assert any("test-automator CAP STOP" in n for n in _show_ticket(proj, "M7-2")["notes"])
    assert any("surgeon-reviewer CAP STOP" in n for n in _show_ticket(proj, "M7-3")["notes"])


def test_subagent_stop_reads_ref_and_verdict_from_transcript_jsonl(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _seed_tickets(
        proj,
        [
            {"ref": "M7", "kind": "milestone", "title": "Antigravity", "milestone": "M7", "sort_order": 0},
            {"ref": "M7-5", "kind": "task", "title": "Review", "milestone": "M7", "parent": "M7", "sort_order": 1},
            {"ref": "M7-6", "kind": "task", "title": "Protojson", "milestone": "M7", "parent": "M7", "sort_order": 2},
        ],
    )

    # Chat-style JSONL with a corrupt line in the middle
    transcript_1 = tmp_path / "t1.jsonl"
    transcript_1.write_text(
        "\n".join(
            [
                json.dumps({"role": "user", "content": "Please review ticket M7-5."}),
                "{corrupt json line",
                json.dumps({"role": "assistant", "content": "All checks look good.\nVERDICT: PASS"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    proc1 = _run_hook_cli(
        "subagent-stop",
        json.dumps(
            {
                "cwd": str(proj),
                "fullyIdle": True,
                "terminationReason": "END_TURN",
                "transcriptPath": str(transcript_1),
            }
        ),
        role="fw-surgeon-reviewer",
        cwd=tmp_path,
        home=tmp_path,
    )
    assert proc1.returncode == 0, proc1.stderr
    assert json.loads(proc1.stdout) == {}
    t5 = _show_ticket(proj, "M7-5")
    assert any("surgeon-reviewer finished (verdict PASS)." in n for n in t5["notes"])

    # Antigravity protojson step-style JSONL
    transcript_2 = tmp_path / "t2.jsonl"
    transcript_2.write_text(
        "\n".join(
            [
                json.dumps({"userInput": {"items": [{"text": "Verify ticket M7-6"}]}}),
                json.dumps({"plannerResponse": {"response": "Tests green.\nStatus: APPROVED"}}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    proc2 = _run_hook_cli(
        "subagent-stop",
        json.dumps(
            {
                "cwd": str(proj),
                "fullyIdle": True,
                "terminationReason": "END_TURN",
                "transcriptPath": str(transcript_2),
            }
        ),
        role="test-automator",
        cwd=tmp_path,
        home=tmp_path,
    )
    assert proc2.returncode == 0, proc2.stderr
    assert json.loads(proc2.stdout) == {}
    t6 = _show_ticket(proj, "M7-6")
    assert any("test-automator finished (verdict APPROVED)." in n for n in t6["notes"])


def test_subagent_stop_skips_when_not_fully_idle_or_user_canceled(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _seed_tickets(
        proj,
        [
            {"ref": "M7", "kind": "milestone", "title": "Antigravity", "milestone": "M7", "sort_order": 0},
            {"ref": "M7-3", "kind": "task", "title": "Hooks", "milestone": "M7", "parent": "M7", "sort_order": 1},
        ],
    )

    for payload in (
        {
            "cwd": str(proj),
            "fullyIdle": False,
            "terminationReason": "END_TURN",
            "lastUserInput": "Ticket M7-3",
        },
        {
            "cwd": str(proj),
            "fullyIdle": True,
            "terminationReason": "USER_CANCELED",
            "lastUserInput": "Ticket M7-3",
        },
    ):
        proc = _run_hook_cli(
            "subagent-stop",
            json.dumps(payload),
            role="fullstack-developer",
            cwd=tmp_path,
            home=tmp_path,
        )
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout) == {}

    assert _show_ticket(proj, "M7-3")["notes"] == []


def test_subagent_stop_combines_last_user_input_ref_and_transcript_verdict(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _seed_tickets(
        proj,
        [
            {"ref": "M7", "kind": "milestone", "title": "Antigravity", "milestone": "M7", "sort_order": 0},
            {"ref": "M7-7", "kind": "task", "title": "Security", "milestone": "M7", "parent": "M7", "sort_order": 1},
        ],
    )
    transcript = tmp_path / "sec.jsonl"
    transcript.write_text(
        json.dumps(
            {
                "type": "assistant",
                "message": {"content": [{"type": "text", "text": "No issues.\nVERDICT: PASS"}]},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    proc = _run_hook_cli(
        "subagent-stop",
        json.dumps(
            {
                "cwd": str(proj),
                "fullyIdle": True,
                "terminationReason": "END_TURN",
                "lastUserInput": "Audit ticket M7-7",
                "transcriptPath": str(transcript),
            }
        ),
        role="security-reviewer",
        cwd=tmp_path,
        home=tmp_path,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout) == {}
    t7 = _show_ticket(proj, "M7-7")
    assert any("security-reviewer finished (verdict PASS)." in n for n in t7["notes"])


@pytest.mark.parametrize(
    ("event", "role", "expected"),
    [
        ("session-start", None, {}),
        ("subagent-start", None, {"decision": "allow"}),
        ("subagent-stop", "fullstack-developer", {}),
    ],
)
@pytest.mark.parametrize("bad_stdin", ["{not valid json", "[1, 2, 3]", ""])
def test_malformed_json_fails_open_with_exit_zero(tmp_path, event, role, expected, bad_stdin):
    proc = _run_hook_cli(event, bad_stdin, role=role, cwd=tmp_path, home=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == expected


def test_missing_tracker_fails_open_cleanly(tmp_path):
    proj = tmp_path / "no-tickets-proj"
    proj.mkdir()

    start_payload = {
        "cwd": str(proj),
        "toolCall": {
            "args": {
                "TypeName": "fw-fullstack-developer",
                "Role": "Build M9-1",
                "Prompt": "Ticket M9-1",
            }
        },
    }
    proc_start = _run_hook_cli(
        "subagent-start",
        json.dumps(start_payload),
        cwd=tmp_path,
        home=tmp_path,
        env_extra={"CLAUDE_PLUGIN_OPTION_TRACKER": "nonexistent"},
    )
    assert proc_start.returncode == 0, proc_start.stderr
    assert json.loads(proc_start.stdout) == {"decision": "allow"}

    stop_payload = {
        "cwd": str(proj),
        "fullyIdle": True,
        "terminationReason": "END_TURN",
        "lastUserInput": "Ticket M9-1",
        "transcriptPath": str(tmp_path / "does-not-exist.jsonl"),
    }
    proc_stop = _run_hook_cli(
        "subagent-stop",
        json.dumps(stop_payload),
        role="fullstack-developer",
        cwd=tmp_path,
        home=tmp_path,
        env_extra={"CLAUDE_PLUGIN_OPTION_TRACKER": "nonexistent"},
    )
    assert proc_stop.returncode == 0, proc_stop.stderr
    assert json.loads(proc_stop.stdout) == {}


def test_unexpected_exception_in_main_fails_open(monkeypatch, tmp_path):
    sys.path.insert(0, str(ADAPTER_DIR))
    sys.path.insert(0, str(SCRIPTS_DIR))
    import agy_hooks

    def boom(*_args, **_kwargs):
        raise RuntimeError("unexpected crash")

    monkeypatch.setattr(agy_hooks, "handle_event", boom)

    for argv, expected in (
        (["session-start"], {}),
        (["subagent-start"], {"decision": "allow"}),
        (["subagent-stop", "--role", "fullstack-developer"], {}),
    ):
        buf = io.StringIO()
        monkeypatch.setattr(sys, "stdout", buf)
        rc = agy_hooks.main(argv, stream=io.StringIO(json.dumps({"cwd": str(tmp_path)})))
        assert rc == 0
        assert json.loads(buf.getvalue()) == expected


def test_session_start_enforces_overall_context_cap(monkeypatch, tmp_path):
    sys.path.insert(0, str(ADAPTER_DIR))
    sys.path.insert(0, str(SCRIPTS_DIR))
    import agy_hooks

    import policy

    monkeypatch.setattr(
        policy,
        "assemble_advisory",
        lambda support: f"{support}\n" + ("A" * 15_000),
    )
    ctx = agy_hooks.build_session_context(str(tmp_path))
    assert len(ctx) <= agy_hooks.AGY_CONTEXT_CAP
    assert "truncated for Antigravity SessionStart limit" in ctx


def test_subagent_stop_ignores_ticket_ids_in_system_message_and_tool_outputs(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    _seed_tickets(
        proj,
        [
            {"ref": "M7", "kind": "milestone", "title": "Antigravity", "milestone": "M7", "sort_order": 0},
            {"ref": "M7-1", "kind": "task", "title": "Unrelated", "milestone": "M7", "parent": "M7", "sort_order": 1},
        ],
    )

    transcript = tmp_path / "non_ticket.jsonl"
    transcript.write_text(
        "\n".join(
            [
                json.dumps({"systemMessage": {"systemMessage": "Handoff mentions M7-1 in progress."}}),
                json.dumps({"role": "user", "content": "Inspect the README for typos."}),
                json.dumps({"type": "tool_result", "name": "read_file", "content": "See ticket M7-1 for details."}),
                json.dumps(
                    {
                        "role": "user",
                        "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "Ticket M7-1 file body"}],
                    }
                ),
                json.dumps({"toolResponse": {"output": "M7-1 referenced in read_file output"}}),
                json.dumps({"role": "assistant", "content": "Fixed two typos in the README."}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    proc = _run_hook_cli(
        "subagent-stop",
        json.dumps(
            {
                "cwd": str(proj),
                "fullyIdle": True,
                "terminationReason": "END_TURN",
                "lastUserInput": "Inspect the README for typos.",
                "transcriptPath": str(transcript),
            }
        ),
        role="fullstack-developer",
        cwd=tmp_path,
        home=tmp_path,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {}
    assert _show_ticket(proj, "M7-1")["notes"] == []


def test_subagent_stop_skips_transcript_when_ref_and_last_assistant_msg_present(tmp_path, monkeypatch):
    sys.path.insert(0, str(ADAPTER_DIR))
    sys.path.insert(0, str(SCRIPTS_DIR))
    import agy_hooks

    proj = tmp_path / "proj"
    proj.mkdir()
    _seed_tickets(
        proj,
        [
            {"ref": "M7", "kind": "milestone", "title": "Antigravity", "milestone": "M7", "sort_order": 0},
            {"ref": "M7-8", "kind": "task", "title": "Skip transcript", "milestone": "M7", "parent": "M7", "sort_order": 1},
        ],
    )

    def fail_if_called(_path):
        raise AssertionError("_read_transcript should not be called when ref and lastAssistantMessage are present")

    monkeypatch.setattr(agy_hooks, "_read_transcript", fail_if_called)
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_TRACKER", "none")

    out = agy_hooks.handle_event(
        "subagent-stop",
        {
            "cwd": str(proj),
            "fullyIdle": True,
            "terminationReason": "END_TURN",
            "lastUserInput": "Review ticket M7-8",
            "lastAssistantMessage": "Looks great.\nVERDICT: PASS",
            "transcriptPath": str(tmp_path / "huge.jsonl"),
        },
        role="fw-surgeon-reviewer",
    )
    assert out == {}
    t8 = _show_ticket(proj, "M7-8")
    assert any("surgeon-reviewer finished (verdict PASS)." in n for n in t8["notes"])


def test_handle_event_restores_claude_project_dir(tmp_path, monkeypatch):
    sys.path.insert(0, str(ADAPTER_DIR))
    sys.path.insert(0, str(SCRIPTS_DIR))
    import agy_hooks

    proj = tmp_path / "proj"
    proj.mkdir()

    # Case 1: previously set value is restored
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/original/project/dir")
    agy_hooks.handle_event(
        "session-start",
        {
            "conversationId": "conv-child",
            "rootConversationId": "conv-root",
            "cwd": str(proj),
        },
    )
    assert os.environ.get("CLAUDE_PROJECT_DIR") == "/original/project/dir"

    # Case 2: previously unset value stays unset
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    agy_hooks.handle_event(
        "session-start",
        {
            "conversationId": "conv-child",
            "rootConversationId": "conv-root",
            "cwd": str(proj),
        },
    )
    assert os.environ.get("CLAUDE_PROJECT_DIR") is None


def test_a_session_that_is_one_helper_does_not_get_the_main_sessions_policy(tmp_path):
    start = json.dumps({"cwd": str(tmp_path)})
    assert "orchestrat" in _run_hook_cli("session-start", start, cwd=tmp_path, home=tmp_path).stdout
    helper = _run_hook_cli("session-start", start, cwd=tmp_path, home=tmp_path, env_extra={"FIRSTWRIGHT_ROLE": "surgeon-reviewer"})
    assert json.loads(helper.stdout) == {}
