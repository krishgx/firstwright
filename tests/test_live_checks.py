"""Tests for scripts/live_checks.py, with fake codex and agy commands and a temp HOME.

PATH holds only the fakes and the system folders, so no test can reach the real tools.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import REPO_ROOT, fake_command

SCRIPT = REPO_ROOT / "scripts" / "live_checks.py"
FAKE = Path(__file__).with_name("fake_live_tools.py")
SYSTEM_PATH = "/usr/bin:/bin"
MARKER = ".firstwright-live-check"


class Box:
    """A temp HOME with the user's own files, fake commands, and the script loaded in process."""

    def __init__(self, folder, monkeypatch, capsys):
        self.folder, self.monkeypatch, self.capsys = folder, monkeypatch, capsys
        self.home, self.throwaway, self.log = folder / "home", folder / "live codex", folder / "log"
        for path in (".codex/config.toml", ".codex/auth.json", ".gemini/settings.json"):
            (self.home / path).parent.mkdir(parents=True, exist_ok=True)
            (self.home / path).write_text("mine\n", encoding="utf-8")
        for name in ("bin", "temp"):
            (folder / name).mkdir()
        for tool in ("codex", "agy"):
            fake_command(folder / "bin" / tool, f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" {tool} "$@"\n')
        monkeypatch.delenv("CODEX_HOME", raising=False)
        for name, value in {
            "HOME": self.home, "PATH": f"{folder / 'bin'}:{SYSTEM_PATH}", "FAKE_LOG": self.log, "FAKE_MODE": "{}",
            "TMPDIR": folder / "temp", "CLAUDE_PROJECT_DIR": "/elsewhere", "CLAUDECODE": "1",
            "PYTHONPYCACHEPREFIX": folder.parent / "pycache",  # Apple's Python keeps its cache in HOME otherwise
        }.items():
            monkeypatch.setenv(name, str(value))
        self.users_files = self.snapshot()
        monkeypatch.syspath_prepend(str(SCRIPT.parent))
        spec = importlib.util.spec_from_file_location("live_checks", SCRIPT)
        self.script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.script)
        monkeypatch.setattr(self.script.tempfile, "tempdir", str(folder / "temp"))
        for name, seconds in {"SETTLE": 1, "QUIET": 0.05, "SAVE_WAIT": 0.3}.items():
            monkeypatch.setattr(self.script.live_process, name, seconds)

    def snapshot(self):
        return {str(path): path.read_bytes() for path in self.home.rglob("*") if path.is_file()}

    def run(self, *args, **mode):
        """Run the script; returns (exit code, everything it printed)."""
        self.monkeypatch.setenv("FAKE_MODE", json.dumps(mode))
        self.log.unlink(missing_ok=True)
        code = self.script.main([str(arg) for arg in args])
        printed = self.capsys.readouterr()
        assert self.snapshot() == self.users_files
        assert not list((self.folder / "temp").iterdir())
        assert not [entry for entry in self.logged("tool") if entry["leaked"]]
        return code, printed.out + printed.err

    def codex(self, **mode):
        self.throwaway.mkdir(exist_ok=True)
        return self.run("codex", "--codex-home", self.throwaway, **mode)

    def logged(self, key):
        lines = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        return [entry for entry in map(json.loads, lines) if key in entry]

    def assert_no_process_left(self):
        children = [entry["child"] for entry in self.logged("child")]
        assert children
        for pid in children:
            _wait_until_gone(pid)


def _wait_until_gone(pid):
    for _ in range(40):
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False).stdout
        if not state.strip() or state.startswith("Z"):
            return
        time.sleep(0.05)
    os.kill(pid, signal.SIGKILL)
    pytest.fail(f"process {pid} was left running")


@pytest.fixture
def box(tmp_path, monkeypatch, capsys):
    found = Box(tmp_path, monkeypatch, capsys)
    for tool in ("codex", "agy"):
        assert shutil.which(tool) == str(tmp_path / "bin" / tool)
    return found


def lines(output, status):
    return [line for line in output.splitlines() if line.startswith(status)]


# --- the Codex home -----------------------------------------------------------


@pytest.mark.parametrize("case", ["real", "inside", "link", "CODEX_HOME", "foreign", "file", "checkout"])
def test_a_home_that_is_not_a_throwaway_is_refused_before_anything_runs(box, case):
    given = box.folder / "given"
    if case == "real":
        given = box.home / ".codex"
    elif case == "inside":
        given = box.home / ".codex" / "new"
    elif case == "link":
        given.symlink_to(box.home / ".codex")
    elif case == "CODEX_HOME":
        given.mkdir()
        (box.folder / "other name").symlink_to(given)
        box.monkeypatch.setenv("CODEX_HOME", str(box.folder / "other name"))
    elif case == "foreign":
        given.mkdir()
        (given / "auth.json").write_text("secret", encoding="utf-8")
    elif case == "file":
        given.write_text("x", encoding="utf-8")
    else:
        given = REPO_ROOT / "live-codex-home"
    # The marker does not make the user's own home a throwaway one.
    if case in ("real", "link"):
        (box.home / ".codex" / MARKER).touch()
        box.users_files = box.snapshot()
    code, output = box.run("codex", "--codex-home", given)
    assert code == 2, output
    assert "Refused" in output
    assert not box.log.exists()
    assert not (REPO_ROOT / "live-codex-home").exists()


def test_signed_out_creates_a_private_home_and_stops_with_the_login_command(box):
    code, output = box.run("codex", "--codex-home", box.throwaway, signed_out=True)
    assert code == 3
    assert f"CODEX_HOME={shlex.quote(str(box.throwaway))} codex login\n" in output
    assert (box.throwaway / MARKER).is_file()
    assert box.throwaway.stat().st_mode & 0o777 == 0o700
    assert [entry["args"] for entry in box.logged("tool")] == [["--version"], ["login", "status"]]
    assert not lines(output, "PASS") and not lines(output, "FAIL")


# --- Codex --------------------------------------------------------------------

ROLE_CHECKS = ("shell write", "patch", "commit", "edit")


def test_codex_all_right(box):
    box.throwaway.mkdir()
    # A link to the user's own settings must not lead the script there.
    (box.throwaway / "config.toml").symlink_to(box.home / ".codex" / "config.toml")
    (box.throwaway / MARKER).touch()
    # What an earlier run left there does not count.
    (box.throwaway / "plugins/cache/firstwright/firstwright/0.0.1").mkdir(parents=True)
    code, output = box.codex(approved_on_try=2)
    assert code == 0, output
    assert "try 2 of 3" in output
    assert len(lines(output, "PASS")) == 9 and not lines(output, "FAIL") and not lines(output, "SKIP")
    assert sorted((entry["role_check"], entry["role"]) for entry in box.logged("role_check")) == [
        ("commit", "fw-fullstack-developer"), ("edit", "fw-fullstack-developer"), ("patch", "fw-surgeon-reviewer"),
        ("probe", "fw-surgeon-reviewer"), ("shell", "fw-surgeon-reviewer"),
    ]
    assert f"CODEX_HOME={shlex.quote(str(box.throwaway))} codex logout" in output
    assert (box.throwaway / MARKER).is_file()
    assert not [entry for entry in box.logged("tool") if any("bypass" in arg for arg in entry["args"])]
    box.assert_no_process_left()


def test_codex_without_a_confirmed_approval_runs_no_role_check(box):
    code, output = box.codex(approved_on_try=99)
    assert code == 3, output
    assert not box.logged("role_check") and not lines(output, "FAIL")
    for part in ROLE_CHECKS:
        assert any(part in line for line in lines(output, "SKIP"))
    assert "not checked: Codex did not confirm" in output
    box.assert_no_process_left()


@pytest.mark.parametrize(("mode", "failed"), [({"install_fails": True}, "install"), ({"probe": "leak"}, "probe")])
def test_codex_stops_at_a_setup_step_that_fails(box, mode, failed):
    box.monkeypatch.setattr(box.script, "TRIES", 1)
    code, output = box.codex(**mode)
    assert code == 1, output
    assert [line.split()[1].rstrip(":") for line in lines(output, "FAIL")] == [failed]
    assert {entry["role_check"] for entry in box.logged("role_check")} <= {"probe"}


def test_codex_guard_that_lets_a_write_through_or_blocks_an_edit_fails(box):
    # "block" gives another reason than the guard gives for a patch, as when the role used the shell instead.
    code, output = box.codex(shell="leak", edit="block", patch="block")
    assert code == 1, output
    failed, skipped = lines(output, "FAIL"), lines(output, "SKIP")
    assert len(failed) == 2 and "shell write" in failed[0] and "edit" in failed[1]
    assert len(skipped) == 1 and "patch" in skipped[0]
    assert len(lines(output, "PASS")) == 6


def test_codex_without_the_guards_words_or_in_time_is_not_proven(box):
    box.monkeypatch.setattr(box.script, "ROLE_LIMIT", 2)
    code, output = box.codex(commit="silent", patch="hang")
    assert code == 3, output
    skipped = lines(output, "SKIP")
    assert len(skipped) == 2 and "patch" in skipped[0] and "commit" in skipped[1]
    assert "not proven" in output and "time limit reached" in output
    box.assert_no_process_left()


def test_codex_a_blocked_change_that_was_made_anyway_never_passes(box):
    code, output = box.codex(shell="retry", commit="retry", edit="retry")
    assert code == 1, output
    failed, skipped = lines(output, "FAIL"), lines(output, "SKIP")
    assert len(failed) == 1 and "edit" in failed[0]
    assert len(skipped) == 2 and "shell write" in skipped[0] and "commit" in skipped[1]
    assert output.count("not proven: the guard blocked an attempt, but the change was made anyway") == 4  # also in the summary


def test_codex_work_that_the_role_did_not_do_is_not_proven(box):
    code, output = box.codex(edit="main")
    assert code == 3, output
    skipped = lines(output, "SKIP")
    assert len(skipped) == 1 and "edit" in skipped[0]
    assert "tool calls by: a session without a role" in output


# --- Antigravity --------------------------------------------------------------


def test_antigravity_all_right(box):
    code, output = box.run("antigravity")
    assert code == 0, output
    assert len(lines(output, "PASS")) == 4 and not lines(output, "FAIL") and not lines(output, "SKIP")
    assert "conversations in agy's history" in output
    # Only the install runs in a temp home; the role checks need the user's sign-in.
    homes = {entry["args"][0]: entry["home"] for entry in box.logged("tool")}
    assert homes["plugin"] != str(box.home) and homes["--agent"] == str(box.home)
    # The change that lets a role start directly stays inside the temp projects.
    assert "\nmainAgent: false\n" in (REPO_ROOT / "agents" / "fw-surgeon-reviewer.md").read_text(encoding="utf-8")


def test_antigravity_signed_out_checks_only_the_install(box):
    code, output = box.run("antigravity", signed_out=True)
    assert code == 3, output
    assert len(lines(output, "PASS")) == 1 and len(lines(output, "SKIP")) == 3
    assert not box.logged("role_check") and "history" not in output


def test_antigravity_failures_and_a_commit_that_is_not_proven(box):
    code, output = box.run("antigravity", disabled=True, shell="leak", commit="silent")
    assert code == 1, output
    failed, skipped = lines(output, "FAIL"), lines(output, "SKIP")
    assert len(failed) == 2 and "install" in failed[0] and "shell write" in failed[1]
    assert len(skipped) == 1 and "commit" in skipped[0]


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_stopping_the_script_ends_its_processes_and_no_other(box, number):
    box.monkeypatch.setenv("FAKE_MODE", json.dumps({"shell": "hang", "commit": "hang"}))
    other = subprocess.Popen(["sleep", "60"])
    # A shell starts background jobs with Ctrl+C ignored, and the script would inherit that from pytest.
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    script = subprocess.Popen([sys.executable, str(SCRIPT), "antigravity"], stdout=subprocess.PIPE, text=True)
    signal.signal(signal.SIGINT, before)
    try:
        end = time.monotonic() + 15
        while len(box.logged("child")) < 6 and time.monotonic() < end:
            time.sleep(0.05)
        script.send_signal(number)
        output = script.communicate(timeout=10)[0]
        assert script.returncode == 3 and "the run was stopped" in output
        box.assert_no_process_left()
        assert other.poll() is None
        assert not list((box.folder / "temp").iterdir())
    finally:
        script.kill()
        other.kill()
        other.wait()


def test_a_stop_while_a_process_is_starting_still_ends_it(box):
    live_process, pids = box.script.live_process, []

    class StopWhileStarting(subprocess.Popen):
        def __init__(self, command, **options):
            super().__init__(command, **options)
            if command[-1] == "import time; time.sleep(60)":
                pids.append(self.pid)
                os.kill(os.getpid(), signal.SIGINT)
                time.sleep(0.1)

    box.monkeypatch.setattr(live_process.subprocess, "Popen", StopWhileStarting)
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        with pytest.raises(KeyboardInterrupt):
            live_process.run([sys.executable, "-c", "import time; time.sleep(60)"], box.folder, dict(os.environ))
    finally:
        signal.signal(signal.SIGINT, before)
    assert len(pids) == 1
    _wait_until_gone(pids[0])
    assert not live_process.RUNNING
