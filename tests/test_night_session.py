"""A night whose session was closed or hit a usage limit: the limits, `continue`, and the time that does not count."""
# ruff: noqa: F811 - the fixtures come from the other autopilot tests

import io
import json
import sys

import pytest

import night_session
from conftest import SCRIPTS_DIR
from test_autopilot import (  # noqa: F401
    NOW,
    call,
    change,
    ended,
    home,
    night,
    plan,
    read,
    ready,
    repo,
    save,
    sealed,
    sign,
    ticket,
)
from test_autopilot_finish import begin, proof  # noqa: F401
from test_autopilot_next import clock, tree  # noqa: F401
from test_autopilot_report import seen

sys.path.insert(0, str(SCRIPTS_DIR))

import autopilot_next
import autopilot_report
import autopilot_run
import night_hook
import session_start

REAL = night_session.need_limits
MINUTE, HOUR = 60, 3600
DAY = "2026-12-28"
SCRIPT = f'python3 "{SCRIPTS_DIR}/autopilot.py"'
AT_NIGHT = [("next",), ("timer",), ("note", "found", "x"), ("finish", "M1-1"), ("park", "M1-1", "--question", "Why?")]


@pytest.fixture
def real(tree, clock, monkeypatch):
    """A running night in the session s1, with the real check and one clock for all."""
    monkeypatch.setattr(night_session, "need_limits", REAL)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    for module in (night_session, night_hook, autopilot_report):
        monkeypatch.setattr(module, "time", autopilot_next.time)
    return tree


@pytest.fixture
def hook(real, capsys):
    """An event of the main session."""

    def run(event, session="s1", command=f"{SCRIPT} next", prompt="<task-notification>", **more):
        payload = {
            "hook_event_name": event, "session_id": session, "cwd": str(real), "permission_mode": "auto",
            "tool_name": "Bash", "tool_input": {"command": command}, "prompt": prompt, **more,
        }
        assert night_hook.main(io.StringIO(json.dumps(payload))) == 0
        return capsys.readouterr().out

    return run


def paused(repo, ref="M1-1"):
    return night_session.paused(autopilot_run.Project(repo), read(repo), ref)


def opened(session="s1", source="resume"):
    return session_start.night_report({"source": source, "session_id": session})


# --- the limits --------------------------------------------------------------------


@pytest.mark.parametrize("words", AT_NIGHT, ids=lambda words: words[0])
def test_the_commands_of_the_night_need_the_hook(repo, real, call, words):
    before = read(repo)
    code, _, err = call(*words)
    assert code == 1 and "limits of the night are off" in err and "`/firstwright:autopilot continue`" in err
    assert read(repo) == before


def test_the_hook_opens_the_commands_until_the_session_is_opened_again(repo, hook, call, clock):
    hook("PreToolUse")
    assert call("next")[0] == 0
    clock.now += 14 * MINUTE  # a long command in front of it
    assert call("next")[0] == 0
    line = opened()
    assert "`/firstwright:autopilot continue`" in line and "`/firstwright:autopilot stop`" in line
    assert "limits of the night are off" in call("next")[2]


def test_a_hook_that_no_longer_answers_is_noticed(hook, call, clock):
    hook("PreToolUse")
    clock.now += 16 * MINUTE
    assert "limits of the night are off" in call("next")[2]


@pytest.mark.parametrize(("session", "source"), [("s2", "resume"), ("s1", "compact"), ("s1", "startup")])
def test_other_sessions_and_a_summary_change_nothing(hook, call, session, source):
    hook("PreToolUse")
    assert opened(session, source) is None
    assert call("next")[0] == 0


def test_another_session_does_not_build_the_same_night(repo, hook, call, monkeypatch):
    hook("PreToolUse")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s2")
    assert "another session builds the run" in call("next")[2]


# --- continue ----------------------------------------------------------------------


def test_continue_brings_the_night_back(repo, real, hook, call, clock, ended):
    hook("PreToolUse")
    (home(repo) / DAY / "stops.json").write_text("{}")
    clock.now += 3 * HOUR
    opened()
    hook("PreToolUse", command=f"{SCRIPT} continue")
    code, out, err = call("continue")
    assert (code, err) == (0, "") and "continued" in out
    run = read(repo)
    assert run["session"] == "s1" and run["awake"]["pid"] in ended.running
    assert not (home(repo) / DAY / "stops.json").exists()
    assert paused(repo) == 3 * HOUR
    code, out, _ = call("next")
    assert code == 0 and "Autopilot, ticket M1-1" in out


def test_continue_without_the_hook_is_refused(repo, real, call):
    before = read(repo)
    code, _, err = call("continue")
    assert code == 1 and "night hook" in err and "`/firstwright:autopilot continue`" in err and read(repo) == before


def test_a_new_session_takes_over_only_when_the_old_one_is_silent(repo, hook, call, clock, monkeypatch):
    hook("PreToolUse")
    seen(repo, NOW)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s2")
    for wait, code in ((44 * MINUTE, 1), (2 * MINUTE, 0)):
        clock.now += wait
        hook("PreToolUse", session="s2", command=f"{SCRIPT} continue")
        done = call("continue")
        assert done[0] == code and (not code or "claude --resume s1" in done[2])
    assert read(repo)["session"] == "s2" and call("next")[0] == 0
    assert paused(repo) == 46 * MINUTE


@pytest.mark.parametrize("state", ["planned", "ended", "stopped"])
def test_only_a_running_run_continues(repo, real, call, state):
    change(repo, state=state)
    assert f"is {state}" in call("continue")[2]


# --- the time that does not count --------------------------------------------------


def test_a_usage_limit_does_not_use_up_the_two_hours(repo, hook, clock):
    project = autopilot_run.Project(repo)
    hook("UserPromptSubmit")
    clock.now += 100 * MINUTE  # the turn failed, so no Stop came
    hook("UserPromptSubmit")
    assert paused(repo) == 100 * MINUTE and paused(repo, "M1-2") == 0
    clock.now = NOW + 2 * HOUR + 1
    assert autopilot_next.decide(project, read(repo), clock.now).kind == "work"
    clock.now = NOW + 2 * HOUR + 100 * MINUTE
    assert "Not finished in two hours" in autopilot_next.decide(project, read(repo), clock.now).text


def test_waiting_for_a_helper_and_short_gaps_count(repo, hook, clock):
    helper = {"type": "subagent", "status": "running"}
    timer = {"type": "shell", "status": "running", "command": f"{SCRIPT} timer"}
    hook("PreToolUse")
    clock.now += 14 * MINUTE
    assert hook("Stop", background_tasks=[helper, timer]) == ""  # the turn ends
    clock.now += 20 * MINUTE
    hook("UserPromptSubmit")
    assert paused(repo) == 0


def test_the_last_sign_of_life_is_the_session_and_not_its_reopening(repo, hook, clock):
    hook("PreToolUse")
    project = autopilot_run.Project(repo)
    before = night_session.file_of(project, read(repo))
    clock.now += HOUR
    at = json.loads(before.read_text())["time"]
    opened()
    assert json.loads(before.read_text())["time"] == at


# --- before the night --------------------------------------------------------------


@pytest.mark.parametrize(("value", "warned"), [(False, True), (True, False), (None, False)])
def test_start_warns_when_claude_code_would_not_go_on_after_a_limit(ready, call, tmp_path, monkeypatch, value, warned):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({} if value is None else {"autoContinueAtUsageLimit": value}))
    code, out, _ = call("start")
    assert code == 0 and ("Continue automatically at usage limit" in out) == warned
