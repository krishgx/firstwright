"""Text that is not ASCII, and `~`, behave the same on Windows as on macOS and Linux.

Every script runs as a real process. Where the host allows it, the child gets a
locale whose default encoding is not UTF-8 (ISO-8859-1), the way a Windows
process defaults to its code page, so a missing explicit UTF-8 shows up here too.
"""

import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR

MINTASK_SCRIPT = REPO_ROOT / "plugins" / "firstwright-mintask" / "scripts" / "tracker_mintask.py"
NONE_SCRIPT = SCRIPTS_DIR / "tracker_none.py"
FAKE_MT = REPO_ROOT / "tests" / "fake_mt.py"
_PASSTHROUGH = ("SYSTEMROOT", "TMPDIR", "TEMP", "TMP", "PATHEXT")
# A locale whose default text encoding is not UTF-8; ignored where it is not installed.
NOT_UTF8 = {"LC_ALL": "en_US.ISO8859-1", "LANG": "en_US.ISO8859-1"}

TITLE = "Café sync ✓ für 日本"
NOTE = "naïve — ünïcode ✓ 🚀"

# The real `mt` writes raw UTF-8; the shared fake escapes everything to ASCII.
# This wrapper runs the shared fake and re-emits its JSON as raw UTF-8.
UTF8_MT = f"""
import json, os, subprocess, sys
env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
proc = subprocess.run([sys.executable, {str(FAKE_MT)!r}, *sys.argv[1:]], capture_output=True, env=env)
out = proc.stdout
try:
    out = json.dumps(json.loads(out), ensure_ascii=False, indent=2).encode("utf-8") + b"\\n"
except ValueError:
    pass
sys.stdout.buffer.write(out)
sys.stderr.buffer.write(proc.stderr)
sys.exit(proc.returncode)
"""


def plant_mt(folder):
    """A fake `mt` on PATH that speaks raw UTF-8; a .cmd shim on Windows."""
    folder.mkdir()
    script = folder / "utf8_mt.py"
    script.write_text(UTF8_MT, encoding="utf-8")
    if os.name == "nt":
        shim = folder / "mt.cmd"
        shim.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        shim = folder / "mt"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        shim.chmod(shim.stat().st_mode | stat.S_IXUSR)


def base_env(sandbox, **extra):
    env = {k: os.environ[k] for k in _PASSTHROUGH if k in os.environ}
    env.update(
        HOME=str(sandbox.home),
        USERPROFILE=str(sandbox.home),
        CLAUDE_PLUGIN_ROOT=str(PLUGIN_ROOT),
        CLAUDE_PROJECT_DIR=str(sandbox.project),
    )
    env.update(extra)
    return env


def run(script, args, env, cwd, stdin=""):
    """Run a script; stdout comes back as raw bytes so the test sees what was written."""
    return subprocess.run(
        [sys.executable, str(script), *args],
        input=stdin.encode("utf-8"),
        capture_output=True,
        env=env,
        cwd=cwd,
        timeout=60,
        check=False,
    )


def import_json(title, project=None):
    tickets = [
        {"ref": "M3", "kind": "milestone", "title": "Offline mode", "milestone": "M3",
         "status": "todo", "body": "Goal."},
        {"ref": "M3-1", "kind": "task", "title": title, "milestone": "M3", "parent": "M3",
         "status": "todo", "body": f"Body: {title}."},
    ]
    data = {"tickets": tickets}
    if project:
        data["project"] = project
    return json.dumps(data, ensure_ascii=False)


# --- mintask tracker -----------------------------------------------------------


@pytest.fixture
def mintask(sandbox, tmp_path):
    bin_dir = tmp_path / "mtbin"
    plant_mt(bin_dir)
    config = sandbox.project_config
    config.mkdir(parents=True, exist_ok=True)
    (config / "config.json").write_text(json.dumps({"mintask": {"project": "FW"}}), encoding="utf-8")

    def call(*args, stdin="", **env):
        full = base_env(
            sandbox,
            PATH=str(bin_dir),
            FAKE_MT_STATE=str(tmp_path / "mt-state.json"),
            FAKE_MT_LOG=str(tmp_path / "mt-calls.jsonl"),
            **NOT_UTF8,
        )
        full.update(env)
        return run(MINTASK_SCRIPT, args, full, sandbox.project, stdin)

    return call


def test_non_ascii_title_and_note_round_trip_through_mintask(mintask):
    created = mintask("create", "-", "--json", stdin=import_json(TITLE))
    assert created.returncode == 0, created.stderr.decode("utf-8", "replace")
    noted = mintask("note", "M3-1", NOTE, "--json")
    assert noted.returncode == 0, noted.stderr.decode("utf-8", "replace")
    shown = mintask("show", "M3-1", "--json")
    assert shown.returncode == 0, shown.stderr.decode("utf-8", "replace")
    ticket = json.loads(shown.stdout.decode("utf-8"))
    assert ticket["title"] == TITLE
    assert any(NOTE in n for n in ticket["notes"]), ticket["notes"]


def test_mintask_plain_output_is_utf8_on_a_cp1252_console(mintask):
    created = mintask("create", "-", "--json", stdin=import_json(TITLE))
    assert created.returncode == 0, created.stderr.decode("utf-8", "replace")
    shown = mintask("show", "M3-1", PYTHONIOENCODING="cp1252")
    assert shown.returncode == 0, shown.stderr.decode("utf-8", "replace")
    assert f"M3-1: {TITLE}" in shown.stdout.decode("utf-8")


# --- none tracker --------------------------------------------------------------


def test_none_tracker_plain_output_is_utf8_on_a_cp1252_console(sandbox):
    env = base_env(sandbox, PATH=os.environ.get("PATH", ""), **NOT_UTF8)
    created = run(NONE_SCRIPT, ["create", "-", "--json"], env, sandbox.project, import_json(TITLE, "FW"))
    assert created.returncode == 0, created.stderr.decode("utf-8", "replace")
    shown = run(NONE_SCRIPT, ["show", "M3-1"], dict(env, PYTHONIOENCODING="cp1252"), sandbox.project)
    assert shown.returncode == 0, shown.stderr.decode("utf-8", "replace")
    assert TITLE in shown.stdout.decode("utf-8")


def test_none_tracker_errors_are_utf8_on_a_cp1252_console(sandbox):
    env = base_env(sandbox, PATH=os.environ.get("PATH", ""), PYTHONIOENCODING="cp1252")
    result = run(NONE_SCRIPT, ["show", "M3-✓"], env, sandbox.project)
    assert result.returncode != 0
    assert "Traceback" not in result.stderr.decode("utf-8", "replace")


# --- guard -----------------------------------------------------------------------

# An absolute folder that is not a temp folder, on any OS.
OUTSIDE = Path(Path(tempfile.gettempdir()).anchor) / "fw-not-a-temp-folder"


def guard_payload(role, command, cwd):
    return {
        "session_id": "11111111-2222-3333-4444-555555555555",
        "agent_id": "a0000000000000001",
        "agent_type": f"firstwright:{role}",
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": cwd,
    }


def decision(result):
    assert result.code == 0, result.stderr
    if not result.stdout.strip():
        return "allow"
    return result.json["hookSpecificOutput"]["permissionDecision"]


@pytest.mark.parametrize("role", ["test-automator", "fullstack-developer"])
def test_guard_reads_tilde_from_home_when_home_and_userprofile_differ(run_script, sandbox, role):
    # USERPROFILE is a temp folder (scratch-like); HOME, as Git Bash sets it, is not.
    p = guard_payload(role, "cp x ~/.zshrc", str(sandbox.project))
    result = run_script("guard.py", p, env={"HOME": str(OUTSIDE), "USERPROFILE": str(sandbox.home)})
    assert decision(result) == "deny"


def test_guard_finds_git_ignored_output_with_a_non_ascii_name(run_script, tmp_path):
    repo = tmp_path / "repo"
    (repo / "dïst").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / ".gitignore").write_text("dïst/\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    p = guard_payload("test-automator", "rm -rf dïst", str(repo))
    assert decision(run_script("guard.py", p, cwd=str(repo), env=NOT_UTF8)) == "allow"
    p = guard_payload("test-automator", "rm -rf src", str(repo))
    assert decision(run_script("guard.py", p, cwd=str(repo), env=NOT_UTF8)) == "deny"
