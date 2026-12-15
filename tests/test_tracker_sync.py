"""Tests for script-driven tracker_sync.py (none + mintask), bug-parent reopening, and context % hints."""

import json
import os
import stat
import subprocess
import sys

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR

NONE_SCRIPT = SCRIPTS_DIR / "tracker_none.py"
MINTASK_SCRIPT = REPO_ROOT / "plugins" / "firstwright-mintask" / "scripts" / "tracker_mintask.py"
MERGE_SCRIPT = SCRIPTS_DIR / "merge_worktree.py"
FAKE_MT = REPO_ROOT / "tests" / "fake_mt.py"


def _seed_none_tickets(sandbox, tickets):
    env = {
        **os.environ,
        "HOME": str(sandbox.home),
        "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT),
        "CLAUDE_PROJECT_DIR": str(sandbox.project),
    }
    payload = json.dumps({"project": "FW", "tickets": tickets})
    proc = subprocess.run(
        [sys.executable, str(NONE_SCRIPT), "create", "-", "--json"],
        input=payload, capture_output=True, text=True, env=env, cwd=sandbox.project, check=False,
    )
    assert proc.returncode == 0, proc.stderr


def _show_none(sandbox, ref):
    env = {
        **os.environ,
        "HOME": str(sandbox.home),
        "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT),
        "CLAUDE_PROJECT_DIR": str(sandbox.project),
    }
    proc = subprocess.run(
        [sys.executable, str(NONE_SCRIPT), "show", ref, "--json"],
        capture_output=True, text=True, env=env, cwd=sandbox.project, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_subagent_start_stop_and_cap_stop_notes_on_none_tracker(run_script, sandbox, tmp_path):
    _seed_none_tickets(
        sandbox,
        [
            {"ref": "M1", "kind": "milestone", "title": "Core", "milestone": "M1", "status": "todo", "body": "Goal."},
            {"ref": "M1-1", "kind": "task", "title": "Build API", "milestone": "M1", "parent": "M1", "status": "todo", "body": "Work."},
        ],
    )
    start_payload = {
        "session_id": "s1",
        "hook_event_name": "SubagentStart",
        "agent_id": "a1",
        "agent_type": "firstwright:fullstack-developer",
        "prompt": "Implement ticket M1-1.",
    }
    assert run_script("subagent_start.py", start_payload).code == 0
    assert _show_none(sandbox, "M1-1")["status"] == "in_progress"

    # Normal finish with parsed verdict.
    stop_payload = {
        "session_id": "s1",
        "hook_event_name": "SubagentStop",
        "agent_id": "a1",
        "agent_type": "firstwright:surgeon-reviewer",
        "last_assistant_message": "Looks clean.\nVERDICT: SHIP",
    }
    assert run_script("subagent_stop.py", stop_payload).code == 0
    notes = _show_none(sandbox, "M1-1")["notes"]
    assert any("verdict SHIP" in n for n in notes), notes

    # Cap stop detected from agent transcript ending on tool_use without final summary.
    agent_log = tmp_path / "agent.jsonl"
    agent_log.write_text(
        json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read", "input": {}}]}}) + "\n"
    )
    assert run_script("subagent_start.py", {**start_payload, "agent_id": "a2"}).code == 0
    cap_stop = {
        "session_id": "s1",
        "hook_event_name": "SubagentStop",
        "agent_id": "a2",
        "agent_type": "firstwright:fullstack-developer",
        "agent_transcript_path": str(agent_log),
    }
    assert run_script("subagent_stop.py", cap_stop).code == 0
    notes = _show_none(sandbox, "M1-1")["notes"]
    assert any("CAP STOP" in n and "turn cap" in n for n in notes), notes


def test_bug_parent_reopens_from_in_review_to_in_progress(run_script, sandbox):
    _seed_none_tickets(
        sandbox,
        [
            {"ref": "M1", "kind": "milestone", "title": "Core", "milestone": "M1", "status": "todo", "body": "Goal."},
            {"ref": "M1-1", "kind": "task", "title": "Build login", "milestone": "M1", "parent": "M1", "status": "in_review", "body": "Done."},
            {"ref": "M1-2", "kind": "bug", "title": "Fix cookie", "milestone": "M1", "parent": "M1-1", "status": "todo", "body": "Bug."},
        ],
    )
    payload = {
        "session_id": "s1",
        "hook_event_name": "SubagentStart",
        "agent_id": "a3",
        "agent_type": "firstwright:fullstack-developer",
        "prompt": "Fix bug M1-2.",
    }
    assert run_script("subagent_start.py", payload).code == 0
    assert _show_none(sandbox, "M1-2")["status"] == "in_progress"
    parent = _show_none(sandbox, "M1-1")
    assert parent["status"] == "in_progress"
    assert any("Reopened to in_progress while fixing bug M1-2" in n for n in parent["notes"]), parent["notes"]


def test_merge_worktree_moves_ticket_to_in_review_and_fails_open_without_ref(sandbox, tmp_path):
    repo = sandbox.project
    g = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.txt").write_text("base\n")
    subprocess.run([*g, "-C", str(repo), "add", "a.txt"], check=True)
    subprocess.run([*g, "-C", str(repo), "commit", "-qm", "init"], check=True)
    _seed_none_tickets(
        sandbox,
        [
            {"ref": "M1", "kind": "milestone", "title": "Core", "milestone": "M1", "status": "todo", "body": "Goal."},
            {"ref": "M1-1", "kind": "task", "title": "Build A", "milestone": "M1", "parent": "M1", "status": "in_progress", "body": "Work."},
        ],
    )
    wt = tmp_path / "wt-m1-1"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "-b", "fw/M1-1", str(wt)], check=True)
    (wt / "a.txt").write_text("updated\n")
    env = {**os.environ, "HOME": str(sandbox.home), "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT), "CLAUDE_PROJECT_DIR": str(repo)}
    proc = subprocess.run([sys.executable, str(MERGE_SCRIPT), str(wt)], capture_output=True, text=True, env=env, cwd=repo, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    t = _show_none(sandbox, "M1-1")
    assert t["status"] == "in_review"
    assert any("Merged worktree cleanly" in n for n in t["notes"]), t["notes"]


def test_tracker_sync_works_with_mintask_and_fails_open_without_ref(run_script, sandbox, tmp_path):
    bin_dir = tmp_path / "mtbin"
    bin_dir.mkdir()
    shim = bin_dir / "mt"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_MT}" "$@"\n')
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
    sandbox.project_config.mkdir(parents=True, exist_ok=True)
    (sandbox.project_config / "config.json").write_text(json.dumps({"mintask": {"project": "FW"}}))

    mt_env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
        "FAKE_MT_STATE": str(tmp_path / "mt-state.json"),
        "FAKE_MT_LOG": str(tmp_path / "mt-log.jsonl"),
        "FIRSTWRIGHT_TRACKER_SCRIPT": str(MINTASK_SCRIPT),
    }
    seed = json.dumps({
        "tickets": [
            {"ref": "M2", "kind": "milestone", "title": "Mintask test", "milestone": "M2", "status": "todo", "body": "Goal."},
            {"ref": "M2-1", "kind": "task", "title": "Feature", "milestone": "M2", "parent": "M2", "status": "done", "body": "Done."},
            {"ref": "M2-2", "kind": "bug", "title": "Bugfix", "milestone": "M2", "parent": "M2-1", "status": "todo", "body": "Fix."},
        ]
    })
    full_env = {**os.environ, **mt_env, "HOME": str(sandbox.home), "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT), "CLAUDE_PROJECT_DIR": str(sandbox.project)}
    assert subprocess.run([sys.executable, str(MINTASK_SCRIPT), "create", "-", "--json"], input=seed, capture_output=True, text=True, env=full_env, cwd=sandbox.project, check=False).returncode == 0

    # Fail open with no ticket ref.
    assert run_script("subagent_start.py", {"session_id": "s1", "hook_event_name": "SubagentStart", "agent_id": "a0", "agent_type": "firstwright:fullstack-developer", "prompt": "No ticket here"}, options={"tracker": "mintask"}, env=mt_env).code == 0

    # Bug M2-2 reopens done parent M2-1 to in_progress on mintask too.
    assert run_script("subagent_start.py", {"session_id": "s1", "hook_event_name": "SubagentStart", "agent_id": "a1", "agent_type": "firstwright:fullstack-developer", "prompt": "Fix M2-2"}, options={"tracker": "mintask"}, env=mt_env).code == 0
    parent = json.loads(subprocess.run([sys.executable, str(MINTASK_SCRIPT), "show", "M2-1", "--json"], capture_output=True, text=True, env=full_env, cwd=sandbox.project, check=True).stdout)
    assert parent["status"] == "in_progress"


def _write_transcript(path, input_tokens, model="claude-sonnet-4-6"):
    rec = {
        "type": "assistant",
        "isSidechain": False,
        "message": {
            "model": model,
            "usage": {"input_tokens": input_tokens, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0},
        },
    }
    path.write_text(json.dumps(rec) + "\n")


def test_subagent_stop_context_percent_thresholds(run_script, sandbox, tmp_path):
    tpath = tmp_path / "main.jsonl"
    base = {"session_id": "s1", "hook_event_name": "SubagentStop", "agent_id": "a1", "agent_type": "firstwright:fullstack-developer", "transcript_path": str(tpath)}

    # Below 60% -> silent.
    _write_transcript(tpath, 100_000)
    assert run_script("subagent_stop.py", base).stdout == ""

    # 1M model at 300k = 30% -> silent (does not false-alarm on old 200k rule).
    _write_transcript(tpath, 300_000, model="claude-opus-4-6[1m]")
    assert run_script("subagent_stop.py", base).stdout == ""

    # 65% at clean boundary -> recommends /clear.
    _write_transcript(tpath, 130_000)
    out = run_script("subagent_stop.py", base).json
    assert "/clear" in out["systemMessage"] and "65%" in out["systemMessage"]

    # 65% mid-milestone with active tickets -> recommends /compact.
    sandbox.project_config.mkdir(parents=True, exist_ok=True)
    (sandbox.project_config / "state.json").write_text(json.dumps({"active_tickets": ["M5-5"]}))
    out = run_script("subagent_stop.py", base).json
    assert "/compact" in out["systemMessage"] and "65%" in out["systemMessage"]

    # 80% even mid-milestone -> recommends /clear after handoff.
    _write_transcript(tpath, 160_000)
    out = run_script("subagent_stop.py", base).json
    assert "/clear" in out["systemMessage"] and "80%" in out["systemMessage"] and ".firstwright/handoff.md" in out["systemMessage"]
