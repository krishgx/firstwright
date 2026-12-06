"""Doctor report, hook heartbeats, and what hooks may write (acceptance 14 and 15)."""

import json
import os
import sys
import time

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

HOOKS = json.loads((PLUGIN_ROOT / "hooks" / "hooks.json").read_text())["hooks"]


def hook_scripts():
    """[(event, matcher, script file name)] from hooks.json."""
    found = []
    for event, entries in HOOKS.items():
        for entry in entries:
            for hook in entry["hooks"]:
                found.append((event, entry.get("matcher"), hook["args"][0].rsplit("/", 1)[-1]))
    return found


def doctor(run_script, tmp_path, *args, **kwargs):
    wrapper = tmp_path / "doctor_cli.py"
    wrapper.write_text(
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        f"sys.argv = [{str(SCRIPTS_DIR / 'doctor.py')!r}] + {list(args)!r}\n"
        f"runpy.run_path({str(SCRIPTS_DIR / 'doctor.py')!r}, run_name='__main__')\n"
    )
    result = run_script(wrapper, stdin="", **kwargs)
    assert result.code == 0, result.stderr
    assert result.stderr == ""
    return result.stdout


def test_fresh_machine(run_script, tmp_path):
    empty_path = tmp_path / "empty-bin"
    empty_path.mkdir()
    out = doctor(run_script, tmp_path, env={"CLAUDE_PLUGIN_DATA": None, "PATH": str(empty_path)})
    assert "version unknown" in out and "minimum 2.1.334" in out
    assert "plugin data folder is not set" in out
    assert "Policy: " in out and "hook limit 9,500: ok" in out
    assert "Addenda: none." in out
    assert "ui-designer design:" in out
    assert "cleanup: false (default)" in out
    assert "cleanup_days: 7 (default)" in out
    assert "Cleanup: off; would delete if turned on: 0 " in out


def test_version_check(run_script, tmp_path):
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337 (Claude Code)")
    assert "Claude Code: 2.1.337, minimum 2.1.334: ok." in out
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.300 (Claude Code)")
    assert "2.1.300, minimum 2.1.334: too old" in out


def test_hook_activity_and_options_come_from_heartbeats(run_script, tmp_path):
    session = {"hook_event_name": "SessionStart", "session_id": "S1", "source": "startup"}
    run_script("policy.py", session, options={"cleanup": "true", "guard": "warn"})
    run_script("guard.py", {"hook_event_name": "PreToolUse", "session_id": "OLD",
                            "tool_name": "Bash", "tool_input": {"command": "ls"}})
    out = doctor(run_script, tmp_path, "--session", "S1", "--claude-version", "2.1.337")
    assert "policy (SessionStart): ok, fired this session" in out
    assert "guard (PreToolUse Bash|Edit|Write|MultiEdit|NotebookEdit): last ran" in out
    assert "not yet this session" in out
    assert "slots (SubagentStart): never ran" in out
    assert "cleanup: true\n" in out
    assert "guard: warn\n" in out
    assert "model: defaults (default)" in out
    assert "Cleanup: on;" in out


def test_reports_config_problems(run_script, sandbox, tmp_path):
    sandbox.user_config.mkdir(parents=True)
    (sandbox.user_config / "skills.json").write_text(
        json.dumps({"ui-designer": {"design": {"skill": "firstwright:no-such-skill"}}})
    )
    sandbox.project_config.mkdir()
    (sandbox.project_config / "policy.md").write_text("Project rule.\n")
    sub = sandbox.home / ".claude" / "projects" / "-p" / "s" / "subagents"
    sub.mkdir(parents=True)
    meta = sub / "agent-a1.meta.json"
    meta.write_text(json.dumps({"agentType": "firstwright:test-automator", "finished": True}))
    old = time.time() - 30 * 86_400
    os.utime(meta, (old, old))

    out = doctor(run_script, tmp_path, options={"cleanup_days": "zero"})
    assert "warning: firstwright: ui-designer slot 'design'" in out
    assert "Addenda: project 13 characters" in out
    assert "cleanup_days: 7 (default; the saved value 'zero' is not valid)" in out
    assert "would delete if turned on: 1 finished" in out
    assert meta.exists()


def test_reports_guard_command_additions(run_script, sandbox, tmp_path):
    assert "Guard command additions: none." in doctor(run_script, tmp_path)
    sandbox.user_config.mkdir(parents=True)
    (sandbox.user_config / "guard.json").write_text(json.dumps({"allow": {"exec": ["dc", "arch"]}}))
    sandbox.project_config.mkdir()
    (sandbox.project_config / "guard.json").write_text("{nope")
    out = doctor(run_script, tmp_path)
    assert "Guard command additions: user (exec: arch, dc). Ignored " in out
    assert "guard.json is not valid JSON." in out


def test_missing_python3_is_a_loud_warning_with_the_fix(run_script, tmp_path):
    empty_path = tmp_path / "empty-bin"
    empty_path.mkdir()
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": str(empty_path)})
    assert "Python for hooks: WARNING: `python3` is not on the PATH" in out
    assert "no firstwright hook can run" in out
    assert "python.org" in out and "mklink /H python3.exe python.exe" in out


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell stand-ins for python3")
def test_python3_version_is_reported_and_checked(run_script, tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "python3"
    fake.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    fake.chmod(0o755)
    have = ".".join(str(n) for n in sys.version_info[:3])
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": str(bindir)})
    assert f"Python for hooks: `python3` is {have} at {fake}: ok." in out

    fake.write_text("#!/bin/sh\necho 3.8.10\n")
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": str(bindir)})
    assert f"WARNING: `python3` at {fake} is Python 3.8.10" in out and "3.10 or newer" in out

    fake.write_text("#!/bin/sh\nexit 9009\n")  # what the Windows Store stub does
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": str(bindir)})
    assert f"WARNING: `python3` at {fake} did not run" in out and "Microsoft Store" in out


# --- acceptance 15 -----------------------------------------------------------


def _snapshot(root, skip):
    state = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if os.path.join(folder, d) not in skip and d != "__pycache__"]
        for name in files:
            path = os.path.join(folder, name)
            st = os.lstat(path)
            state[path] = (st.st_size, st.st_mtime_ns)
    return state


def _payload(event, matcher, project):
    base = {"session_id": "S", "hook_event_name": event, "cwd": str(project),
            "transcript_path": str(project / "missing.jsonl")}
    if event == "SessionStart":
        return dict(base, source="startup")
    if event == "SubagentStart":
        return dict(base, agent_id="a1", agent_type="firstwright:ui-designer")
    if matcher == "Agent":
        return dict(base, tool_name="Agent",
                    tool_input={"subagent_type": "firstwright:test-automator", "prompt": "x"})
    return dict(base, agent_type="firstwright:fullstack-developer", tool_name="Bash",
                tool_input={"command": "ls"})


def test_hooks_write_only_to_data_dir_temp_and_project_folder(run_script, sandbox, tmp_path):
    (sandbox.home / ".claude" / "projects").mkdir(parents=True)
    sandbox.project_config.mkdir()
    allowed = {str(sandbox.data), str(sandbox.project_config)}
    watched = [tmp_path, PLUGIN_ROOT]
    before = {str(r): _snapshot(r, allowed) for r in watched}

    scripts = hook_scripts()
    for options in ({}, {"cleanup": "true", "model": "session", "guard": "warn"}):
        for event, matcher, script in scripts:
            payload = _payload(event, matcher, sandbox.project)
            result = run_script(script, payload, options=options)
            assert result.code == 0, (script, result.stderr)

    after = {str(r): _snapshot(r, allowed) for r in watched}
    probe_files = {str(tmp_path / "probe.py")}
    for root, now in after.items():
        changed = {p for p in set(before[root]) | set(now)
                   if before[root].get(p) != now.get(p) and p not in probe_files}
        assert not changed, changed

    beats = {p.stem for p in (sandbox.data / "heartbeat").glob("*.json")}
    assert beats == {s[:-3] for _, _, s in scripts}
