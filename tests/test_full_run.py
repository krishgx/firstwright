"""full_run.py: one full test run at a time on the computer, and how long the last ones took."""

import json
import os
import signal
import subprocess
import sys
import time

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import full_run
import guard_core

SCRIPT = str(SCRIPTS_DIR / "full_run.py")
PY = sys.executable


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv(full_run.INSIDE, raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def start(home):
    """Start a full run in the background; what still runs at the end is stopped."""
    running = []

    def go(code, *options, cwd=home):
        cwd.mkdir(exist_ok=True)
        child = subprocess.Popen([PY, SCRIPT, *options, PY, "-c", code], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        running.append(child)
        return child

    yield go
    (home / "go").touch()  # also ends what a killed run left behind
    for child in running:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=20)


def until(path, seconds=15):
    end = time.monotonic() + seconds
    while not path.exists():
        assert time.monotonic() < end, f"{path} did not come"
        time.sleep(0.02)


def hold(home):
    """Python code that says it is at work and then goes on until `go` is there."""
    return f"import pathlib, time\nh = pathlib.Path({str(home)!r})\n(h / 'on').touch()\nwhile not (h / 'go').exists(): time.sleep(0.02)"


def test_a_second_run_in_another_project_waits_and_says_for_what(home, start):
    first = start(hold(home), cwd=home / "one")
    until(home / "on")
    second = start(f"import pathlib; print(pathlib.Path({str(home / 'go')!r}).exists())", cwd=home / "two")
    line = second.stderr.readline()
    assert "waiting" in line and "one, started" in line and "-c 'import pathlib, time h" in line
    assert second.poll() is None
    (home / "go").touch()
    out, err = second.communicate(timeout=20)
    assert (first.wait(timeout=20), second.returncode, out.strip()) == (0, 0, "True")
    assert "ended with exit code 0" in err


@pytest.mark.skipif(os.name == "nt", reason="signals")
@pytest.mark.parametrize("number", [signal.SIGKILL, signal.SIGTERM])
def test_a_run_that_was_killed_never_blocks_the_next(home, start, number):
    first = start(hold(home))
    until(home / "on")
    first.send_signal(number)
    first.wait(timeout=20)
    second = start("print('ran')", "--wait=0.1")
    assert second.communicate(timeout=20)[0].strip() == "ran" and second.returncode == 0


def test_a_stopped_run_takes_its_command_along(home, start):
    first = start(hold(home) + "\n")
    until(home / "on")
    first.terminate()
    assert first.wait(timeout=20) == 128 + signal.SIGTERM


def test_after_the_wait_nothing_runs(home, start):
    start(hold(home))
    until(home / "on")
    second = start(f"import pathlib; pathlib.Path({str(home / 'ran')!r}).touch()", "--wait=0")
    err = second.communicate(timeout=20)[1]
    assert second.returncode == full_run.BUSY and "nothing ran" in err and not (home / "ran").exists()
    (home / "go").touch()


def test_a_full_run_inside_a_full_run_does_not_wait_for_itself(home, start):
    child = start(f"import subprocess, sys; sys.exit(subprocess.call([{PY!r}, {SCRIPT!r}, '--wait=0', {PY!r}, '-c', 'raise SystemExit(7)']))")
    child.communicate(timeout=20)
    assert child.returncode == 7


@pytest.mark.parametrize(("argv", "code"), [([], 2), (["--wait=soon", "x"], 2), (["--wait"], 2), (["no-such-program-here"], 127)])
def test_wrong_calls(home, argv, code):
    assert full_run.main(argv) == code


def test_a_folder_that_cannot_be_written_stops_nobody(home, monkeypatch, capsys):
    (home / "file").write_text("")
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / "file"))
    assert full_run.main([PY, "-c", "pass"]) == 0
    assert "starts at once" in capsys.readouterr().err


# --- times -------------------------------------------------------------------------


def test_a_slower_run_is_noticed(home):
    assert full_run.remember("npm test", 40) == ""
    assert full_run.remember("npm test", 42) == ""
    assert full_run.remember("npm test", 49) == ""  # 20% more
    said = full_run.remember("npm test", 60)
    assert "43% slower than the 42 s of before" in said
    assert full_run.remember("other", 500) == ""
    assert [seconds for _, seconds in full_run.times()["npm test"]] == [40, 42, 49, 60]


def test_a_few_seconds_are_no_news_and_only_the_last_times_stay(home):
    assert [full_run.remember("x", n) for n in (1, 2, 3, 4, 5, 6, 7)] == [""] * 7
    assert [seconds for _, seconds in full_run.times()["x"]] == [3, 4, 5, 6, 7]


def test_a_failed_run_leaves_no_time_and_a_broken_file_is_replaced(home):
    assert full_run.main([PY, "-c", "raise SystemExit(3)"]) == 3
    assert full_run.times() == {}
    (home / "cache" / "firstwright" / "test-times.json").write_text("[broken")
    assert full_run.main([PY, "-c", "pass"]) == 0
    assert len(full_run.times()) == 1


def test_worktrees_share_the_times_of_their_project(home):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull}
    repo = home / "repo"
    for args in (["init", "-q", str(repo)], ["-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"],
                 ["-C", str(repo), "worktree", "add", "-q", str(home / "tree")]):
        subprocess.run(["git", *args], check=True, env=env, capture_output=True)
    os.chdir(home / "tree")
    full_run.remember("npm test", 12)
    assert "npm test" in full_run.times(repo) and full_run.times(home) == {}


# --- who sees through it -----------------------------------------------------------


@pytest.mark.parametrize(("command", "allowed"), [("npm test", True), ("git push", False), ("npm install left-pad", False)])
@pytest.mark.parametrize("options", ["", "--wait=3 "])
def test_the_guard_judges_the_command_behind_it(tmp_path, command, allowed, options):
    event = guard_core.NormalizedEvent(
        tool_kind="shell", role="test-automator", is_subagent=True, command=f'python3 "{SCRIPT}" {options}{command}', cwd=str(tmp_path), host="claude")
    assert guard_core.decide(event).allowed is allowed


def test_the_helper_is_told_the_real_path(run_script):
    event = {"session_id": "s", "hook_event_name": "SubagentStart", "agent_id": "a", "agent_type": "firstwright:test-automator"}
    text = json.loads(run_script("subagent_start.py", event).stdout)["hookSpecificOutput"]["additionalContext"]
    path = text.split('python3 "', 1)[1].split('"', 1)[0]
    assert os.path.samefile(path, SCRIPT) and (PLUGIN_ROOT / "scripts" / "check_port.py").exists()


@pytest.mark.skipif(os.name == "nt", reason="no shebang lines")
@pytest.mark.parametrize("name", ["check_port.py", "full_run.py", "test_gate.py", "tracker_none.py", "worktree_setup.py"])
def test_a_script_that_the_policy_names_is_found_by_its_bare_name(name, tmp_path):
    env = {**os.environ, "PATH": f"{SCRIPTS_DIR / 'named'}{os.pathsep}{os.environ['PATH']}"}
    plain = subprocess.run([PY, str(SCRIPTS_DIR / name), "--wrong"], capture_output=True, text=True, cwd=tmp_path, check=False)
    short = subprocess.run([name, "--wrong"], capture_output=True, text=True, cwd=tmp_path, env=env, check=False)
    assert (short.returncode, short.stderr) == (plain.returncode, plain.stderr) and plain.returncode == 2


def test_the_guard_also_looks_behind_the_bare_name(tmp_path):
    for command, allowed in (("full_run.py npm test", True), ("full_run.py --wait=3 git push", False)):
        event = guard_core.NormalizedEvent(tool_kind="shell", role="test-automator", is_subagent=True, command=command, cwd=str(tmp_path), host="claude")
        assert guard_core.decide(event).allowed is allowed


@pytest.mark.skipif(os.name == "nt", reason="no shell")
def test_session_start_puts_them_on_the_path_once_and_last(run_script, tmp_path):
    file = tmp_path / "with space" / "env.sh"
    file.parent.mkdir()
    file.write_text("export A=1\n")
    for source in ("startup", "compact"):
        run_script("session_start.py", {"hook_event_name": "SessionStart", "session_id": "s", "source": source}, env={"CLAUDE_ENV_FILE": str(file)})
    assert file.read_text().startswith("export A=1\n") and file.read_text().count("export PATH=") == 1
    shown = subprocess.run(["/bin/sh", "-c", f'. "{file}"; command -v test_gate.py; echo "$PATH"'], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}, check=True).stdout.splitlines()
    assert shown[0] == str(SCRIPTS_DIR.resolve() / "named" / "test_gate.py") and shown[1].startswith("/usr/bin:/bin:")
