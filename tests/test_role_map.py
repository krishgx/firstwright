"""Role maps: other agent names put under a firstwright role, through the real hooks."""

import json
import os
import re
import time

import pytest


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data))


@pytest.fixture
def start(run_script):
    """Run SubagentStart for an agent; the injected context, or None when silent."""

    def run(agent):
        payload = {
            "session_id": "s1",
            "hook_event_name": "SubagentStart",
            "agent_id": "a1",
            "agent_type": agent,
        }
        result = run_script("slots.py", payload)
        assert result.code == 0, result.stderr
        if not result.stdout.strip():
            return None
        return result.json["hookSpecificOutput"]["additionalContext"]

    return run


def test_project_mapped_agent_gets_its_role_slots_and_addenda(start, sandbox):
    write_json(sandbox.project_config / "roles.json", {"my-dev": "fullstack-developer"})
    (sandbox.project_config / "roles").mkdir()
    (sandbox.project_config / "roles" / "fullstack-developer.md").write_text("Use pnpm.")
    text = start("my-dev")
    assert "test-first" in text
    assert "Project addendum for fullstack-developer:\nUse pnpm." in text


def test_user_mapped_agent_gets_its_role(start, sandbox):
    write_json(sandbox.user_config / "roles.json", {"my-designer": "ui-designer"})
    assert "design:" in start("my-designer")


def test_project_map_cannot_move_an_agent_the_user_map_lists(start, sandbox):
    write_json(sandbox.user_config / "roles.json", {"helper": "ui-designer"})
    write_json(sandbox.project_config / "roles.json", {"helper": "fullstack-developer"})
    text = start("helper")
    assert "design:" in text and "test-first" not in text


def test_project_map_ignores_names_the_user_map_lists_even_with_a_bad_role(start, sandbox):
    write_json(sandbox.user_config / "roles.json", {"helper": "no-such-role"})
    write_json(sandbox.project_config / "roles.json", {"helper": "fullstack-developer"})
    assert start("helper") is None


def test_project_map_adds_names_the_user_map_does_not_list(start, sandbox):
    write_json(sandbox.user_config / "roles.json", {"helper": "ui-designer"})
    write_json(sandbox.project_config / "roles.json", {"my-dev": "fullstack-developer"})
    assert "design:" in start("helper")
    assert "test-first" in start("my-dev")


def test_unmapped_agents_stay_ignored(start, sandbox):
    write_json(sandbox.project_config / "roles.json", {"my-dev": "fullstack-developer"})
    assert start("other-dev") is None
    assert start("general-purpose") is None


@pytest.mark.parametrize(
    "content",
    [
        "{not json",
        "[]",
        '"fullstack-developer"',
        {"my-dev": "no-such-role"},
        {"my-dev": ["fullstack-developer"]},
        {"my-dev": None},
        {"my-dev": {"role": "fullstack-developer"}},
    ],
)
def test_malformed_role_maps_are_ignored(start, sandbox, content):
    write_json(sandbox.project_config / "roles.json", content)
    assert start("my-dev") is None


def test_one_bad_entry_does_not_spoil_the_others(start, sandbox):
    write_json(sandbox.project_config / "roles.json", {"bad": 3, "my-dev": "fullstack-developer"})
    assert start("bad") is None
    assert "test-first" in start("my-dev")


def test_invalid_project_entry_does_not_hide_a_valid_user_entry(start, sandbox):
    write_json(sandbox.user_config / "roles.json", {"my-dev": "fullstack-developer"})
    write_json(sandbox.project_config / "roles.json", {"my-dev": "no-such-role"})
    assert "test-first" in start("my-dev")


def test_role_map_cannot_move_a_firstwright_agent_to_another_role(start, sandbox):
    # Mapping a firstwright agent elsewhere could lift its restrictions, so it is ignored.
    write_json(
        sandbox.project_config / "roles.json",
        {"firstwright:surgeon-reviewer": "fullstack-developer", "firstwright:nobody": "fullstack-developer"},
    )
    assert start("firstwright:surgeon-reviewer") is None  # reviewer has no slots
    assert start("firstwright:nobody") is None
    assert "test-first" in start("firstwright:fullstack-developer")


# --- session model (Agent PreToolUse) -----------------------------------------


def agent_call(run_script, tmp_path, agent):
    transcript = tmp_path / "session.jsonl"
    record = {"type": "assistant", "isSidechain": False, "message": {"model": "claude-haiku-5-5"}}
    transcript.write_text(json.dumps(record) + "\n")
    tool_input = {"subagent_type": agent, "description": "Build", "prompt": "Do it"}
    payload = {
        "session_id": "s1",
        "hook_event_name": "PreToolUse",
        "tool_name": "Agent",
        "tool_input": tool_input,
        "transcript_path": str(transcript),
    }
    result = run_script("agent_model.py", payload, options={"model": "session"})
    assert result.code == 0, result.stderr
    return result.json


def test_mapped_agent_runs_on_the_session_model(run_script, sandbox, tmp_path):
    write_json(sandbox.project_config / "roles.json", {"my-dev": "fullstack-developer"})
    out = agent_call(run_script, tmp_path, "my-dev")
    assert out["hookSpecificOutput"]["updatedInput"]["model"] == "haiku"
    assert agent_call(run_script, tmp_path, "other-dev") is None


# --- cleanup (SessionStart) ---------------------------------------------------


def project_folder_name(path):
    """The folder name Claude Code gives a project under `projects/`."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def old_finished_agent(home, agent_id, agent_type, project="-elsewhere"):
    folder = home / ".claude" / "projects" / project / "sess-1" / "subagents"
    folder.mkdir(parents=True, exist_ok=True)
    files = [folder / f"agent-{agent_id}.meta.json", folder / f"agent-{agent_id}.jsonl"]
    files[0].write_text(json.dumps({"agentType": agent_type, "finished": True}))
    files[1].write_text("{}\n")
    old = time.time() - 30 * 86_400
    for f in files:
        os.utime(f, (old, old))
    return files


def run_cleanup(run_script):
    result = run_script(
        "cleanup.py", {"hook_event_name": "SessionStart", "session_id": "S"}, options={"cleanup": "true"}
    )
    assert result.code == 0, result.stderr


def test_cleanup_covers_mapped_agents_only(run_script, sandbox):
    write_json(sandbox.user_config / "roles.json", {"my-dev": "fullstack-developer"})
    mapped = old_finished_agent(sandbox.home, "m1", "my-dev")
    other = old_finished_agent(sandbox.home, "o1", "other-dev")
    run_cleanup(run_script)
    assert not any(f.exists() for f in mapped)
    assert all(f.exists() for f in other)


def test_project_role_map_cleans_only_its_own_project(run_script, sandbox):
    write_json(sandbox.project_config / "roles.json", {"general-purpose": "test-automator"})
    here = old_finished_agent(
        sandbox.home, "h1", "general-purpose", project=project_folder_name(sandbox.project)
    )
    elsewhere = old_finished_agent(sandbox.home, "e1", "general-purpose")
    run_cleanup(run_script)
    assert not any(f.exists() for f in here)
    assert all(f.exists() for f in elsewhere)
