"""Tests for script-driven tracker_sync.py (none + mintask), bug-parent reopening, and context % hints."""

import json
import os
import subprocess
import sys

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR, fake_command

sys.path.insert(0, str(SCRIPTS_DIR))

import subagent_stop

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
    fake_command(bin_dir / "mt", f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_MT}" "$@"\n')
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
    # Extra context on this event goes to the agent that is stopping and wakes it again, in a loop.
    assert set(out) == {"systemMessage"}

    # 65% mid-milestone with active tickets -> recommends /compact.
    sandbox.project_config.mkdir(parents=True, exist_ok=True)
    (sandbox.project_config / "state.json").write_text(json.dumps({"active_tickets": ["M5-5"]}))
    out = run_script("subagent_stop.py", base).json
    assert "/compact" in out["systemMessage"] and "65%" in out["systemMessage"]

    # 80% even mid-milestone -> recommends /clear after handoff.
    _write_transcript(tpath, 160_000)
    out = run_script("subagent_stop.py", base).json
    assert "/clear" in out["systemMessage"] and "80%" in out["systemMessage"] and "handoff note" in out["systemMessage"]


def _window(model, size):
    return {"model": model, "context_window": {"context_window_size": size}}


@pytest.mark.parametrize("model, used, extra, percent", [
    # Models with 1M by default carry no "[1m]" in their name: 132k is 13%, not 66%.
    ("claude-opus-5-6", 132_000, {}, None),
    ("claude-opus-5-6", 650_000, {}, "65%"),
    ("claude-opus-4-7", 132_000, {}, None),
    ("claude-sonnet-5", 132_000, {}, None),
    ("claude-haiku-5-5", 132_000, {}, None),
    ("claude-fable-5-2", 132_000, {}, None),
    # Older models stay at 200k, also with a date in the name.
    ("claude-opus-4-6", 130_000, {}, "65%"),
    ("claude-haiku-4-5-20251001", 130_000, {}, "65%"),
    ("claude-opus-4-20250514", 130_000, {}, "65%"),
    # An unknown model gives no guess.
    ("some-gateway-alias", 900_000, {}, None),
    # The size Claude Code reports wins, for any model it names.
    ("some-gateway-alias", 65_000, _window("some-gateway-alias", 100_000), "65%"),
    ("claude-opus-4-6", 130_000, _window("claude-opus-4-6[1m]", 1_000_000), None),
    # It describes the subagent, so a different model there says nothing about the main session.
    ("claude-opus-5-6", 132_000, _window("claude-haiku-4-5", 200_000), None),
    ("claude-haiku-4-5", 130_000, _window("claude-opus-5-6", 1_000_000), "65%"),
    # More than the window holds: the size is wrong (an older model on 1M), so no false alarm.
    ("claude-opus-4-6", 400_000, {}, None),
    # A malformed size is ignored.
    ("claude-opus-4-6", 130_000, _window("claude-opus-4-6", "big"), "65%"),
])
def test_context_percent_uses_the_real_window(tmp_path, monkeypatch, model, used, extra, percent):
    for name in ("FIRSTWRIGHT_CONTEXT_LIMIT", "CLAUDE_CODE_DISABLE_1M_CONTEXT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))  # not the [reminders] of whoever runs the tests
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    tpath = tmp_path / "main.jsonl"
    _write_transcript(tpath, used, model=model)
    hint = subagent_stop.context_hint({"transcript_path": str(tpath), **extra})
    assert (percent in hint) if percent else hint is None


@pytest.mark.parametrize("conf, used, said", [
    ("", 120_000, "60%"),
    ("[reminders]\ncontext = off\n", 180_000, None),
    ("[reminders]\nsuggest_compact_at = 30\nsuggest_clear_at = 90\n", 58_000, None),
    ("[reminders]\nsuggest_compact_at = 30\nsuggest_clear_at = 90\n", 60_000, "clean boundary"),
    ("[reminders]\nsuggest_compact_at = 30\nsuggest_clear_at = 90\n", 178_000, "clean boundary"),
    ("[reminders]\nsuggest_compact_at = 30\nsuggest_clear_at = 90\n", 180_000, "fresh session"),
    # /clear below /compact: both defaults count.
    ("[reminders]\nsuggest_compact_at = 30\nsuggest_clear_at = 20\n", 80_000, None),
    ("[reminders]\nsuggest_compact_at = 30\nsuggest_clear_at = 20\n", 130_000, "clean boundary"),
])
def test_the_reminder_follows_the_settings(run_script, sandbox, tmp_path, conf, used, said):
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "firstwright.conf").write_text(conf)
    tpath = tmp_path / "main.jsonl"
    _write_transcript(tpath, used, model="claude-opus-4-6")
    out = run_script("subagent_stop.py", {"hook_event_name": "SubagentStop", "session_id": "s", "transcript_path": str(tpath)})
    if said:
        assert said in out.json["systemMessage"]
    else:
        assert out.stdout == ""


def test_the_tracker_sync_goes_on_without_reminders(tmp_path, monkeypatch, capsys):
    (tmp_path / ".firstwright").mkdir()
    (tmp_path / ".firstwright" / "firstwright.conf").write_text("[reminders]\ncontext = off\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(subagent_stop.fwlib, "read_input", lambda: {"session_id": "s"})
    synced = []
    monkeypatch.setattr(subagent_stop.tracker_sync, "on_subagent_stop", synced.append)
    assert subagent_stop.main() == 0
    assert synced == [{"session_id": "s"}] and capsys.readouterr().out == ""


@pytest.mark.parametrize(("tracker", "state", "session", "written"), [
    ("github", "running", "s1", False),
    ("github", "running", "s2", True),  # another session of the user goes on as by day
    ("github", "ended", "s1", True),
    ("none", "running", "s1", True),
])
def test_helpers_of_a_night_write_nothing_that_others_see(sandbox, monkeypatch, tracker, state, session, written):
    subprocess.run(["git", "init", "-q", str(sandbox.project)], check=True)
    folder = sandbox.project_config / "autopilot" / "2026-12-28"
    folder.mkdir(parents=True)
    (folder / "run.json").write_text(json.dumps({"id": folder.name, "state": state, "session": "s1"}))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(sandbox.project))
    sync, calls = subagent_stop.tracker_sync, []
    monkeypatch.setattr(sync, "tracker_script", lambda add_ons=True: SCRIPTS_DIR / f"tracker_{tracker}.py")
    monkeypatch.setattr(sync, "_show", lambda script, ref: {"ref": ref, "status": "todo"})
    monkeypatch.setattr(sync, "_run_tracker", lambda script, *args: calls.append(args[0]))
    payload = {"session_id": session, "agent_id": "a1", "agent_type": "firstwright:fullstack-developer", "prompt": "ticket M1-1"}
    assert sync.on_subagent_start(payload) is written and sync.on_subagent_stop(payload) is written
    assert calls == (["move", "note"] if written else [])


def test_context_limit_settings_win(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    tpath = tmp_path / "main.jsonl"
    _write_transcript(tpath, 130_000, model="claude-opus-5-6")
    payload = {"transcript_path": str(tpath)}
    monkeypatch.setenv("CLAUDE_CODE_DISABLE_1M_CONTEXT", "1")
    assert "65%" in subagent_stop.context_hint(payload)
    monkeypatch.setenv("FIRSTWRIGHT_CONTEXT_LIMIT", "1000000")
    assert subagent_stop.context_hint(payload) is None


@pytest.mark.parametrize("place", ["claude", "codex", "antigravity", "portable"])
def test_the_tracker_setting_counts_in_claude_code_only(sandbox, tmp_path, place):
    """The other tools are told to write Markdown tickets, so their hooks must not move tickets somewhere else."""
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "firstwright.conf").write_text("[tickets]\ntracker = github\n", encoding="utf-8")
    (sandbox.project_config / "tickets").mkdir()
    folder, event = {
        "claude": (SCRIPTS_DIR, "tracker_sync.on_subagent_start(job); tracker_sync.on_subagent_stop(job)"),
        "codex": (REPO_ROOT / "adapters" / "codex", "import codex_hooks as h; h.handle_event('subagent-start', job); h.handle_event('subagent-stop', job)"),
        "antigravity": (REPO_ROOT / "adapters" / "antigravity", "import agy_hooks as h; h.handle_event('subagent-start', call); h.handle_event('subagent-stop', job)"),
        "portable": (REPO_ROOT / ".agents" / "skills" / "merge-worktree" / "scripts", "tracker_sync.on_worktree_merged('wt', 'fw/M1-1')"),
    }[place]
    code = f"""
import sys; sys.path[:0] = [{str(folder)!r}]
if {place in ("codex", "antigravity")}: sys.path.append({str(SCRIPTS_DIR)!r})
import tracker_sync
used = set()
tracker_sync._run_tracker = lambda script, *args: used.add(script.name)
job = {{"agent_type": "fw-surgeon-reviewer", "agent_id": "a1", "prompt": "ticket M1-1", "last_assistant_message": "ticket M1-1"}}
call = {{"toolCall": {{"name": "invoke_subagent", "args": {{"Subagents": [{{"TypeName": "fw-surgeon-reviewer", "Prompt": "ticket M1-1"}}]}}}}}}
{event}
print(*used)
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "FIRSTWRIGHT"))}
    env |= {"CLAUDE_PROJECT_DIR": str(sandbox.project_config.parent), "HOME": str(tmp_path / "home")}
    done = subprocess.run([sys.executable, "-B", "-c", code], env=env, capture_output=True, text=True, check=False)
    assert done.stdout.strip() == ("tracker_github.py" if place == "claude" else "tracker_none.py"), done.stderr
