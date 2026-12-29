"""A night whose session was closed or hit a usage limit: the limits, `continue`, and the time that does not count."""
# ruff: noqa: F811 - the fixtures come from the other autopilot tests

import io
import json
import os
import sys

import pytest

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
import night_beat
import night_hook
import night_session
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
    for module in (night_session, night_beat, night_hook, autopilot_report):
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
    assert "`/firstwright:autopilot continue`" in line and "`/firstwright:autopilot stop`" in line and "another window" in line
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


def test_time_closed_while_a_helper_was_at_work_does_not_count(repo, hook, call, clock):
    helper = {"type": "subagent", "status": "running"}
    timer = {"type": "shell", "status": "running", "command": f"{SCRIPT} timer"}
    hook("PreToolUse")
    clock.now += 5 * MINUTE
    assert hook("Stop", background_tasks=[helper, timer]) == ""  # the session waits, which is its usual state
    clock.now += 3 * HOUR
    opened()
    hook("PreToolUse", command=f"{SCRIPT} show --json")
    hook("PreToolUse", command=f"{SCRIPT} continue")
    assert call("continue")[0] == 0
    assert paused(repo) == 3 * HOUR
    assert "Autopilot, ticket M1-1" in call("next")[1]


def test_a_session_that_was_replaced_changes_nothing_any_more(repo, hook, call, clock, monkeypatch):
    def takes_over(session):
        clock.now += 46 * MINUTE
        monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", session)
        assert hook("PreToolUse", session=session, command=f"{SCRIPT} continue") == ""
        assert call("continue")[0] == 0

    hook("PreToolUse")
    seen(repo, NOW)
    takes_over("s2")
    for more in ({"command": "git push"}, {"command": "ls"}, {"command": f"{SCRIPT} continue && ls"}, {"tool_name": "Edit"}, {"tool_name": "Agent"}):
        assert "another session took over" in hook("PreToolUse", session="s1", **more), more
    assert hook("PreToolUse", session="s1", tool_name="Read") == ""
    assert hook("Stop", session="s1") == ""
    assert hook("PreToolUse", session="s3", command="ls") == ""  # it never built this night
    seen(repo, clock.now)
    takes_over("s1")
    assert "another session took over" in hook("PreToolUse", session="s2", command="ls")
    assert "another session took over" not in hook("PreToolUse", session="s1", command="ls")
    change(repo, state="ended")
    assert hook("PreToolUse", session="s2", command="ls") == ""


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


def test_sleep_while_a_helper_works_does_not_count(repo, hook, call, clock):
    """Only the timer sees it, and two timers can see the same sleep."""
    hook("UserPromptSubmit")
    timers = [{"type": "subagent", "status": "running"}, {"type": "shell", "status": "running", "command": f"{SCRIPT} timer"}]
    assert hook("Stop", background_tasks=timers) == ""
    began = clock.now

    def sleeps():
        clock.now += 3 * HOUR
        clock.then = None

    clock.then = sleeps
    assert "20 minutes" not in call("timer")[1]
    assert paused(repo) == 3 * HOUR + autopilot_next.POLL
    night_session.pause(autopilot_run.Project(repo), read(repo), began + HOUR, began + 2 * HOUR)
    assert paused(repo) == 3 * HOUR + autopilot_next.POLL
    assert autopilot_next.decide(autopilot_run.Project(repo), read(repo), clock.now).kind == "work"
    hook("UserPromptSubmit")
    assert paused(repo) == 3 * HOUR + autopilot_next.POLL


def test_a_helper_that_writes_nothing_is_noticed_soon(repo, hook, call, clock, tmp_path):
    """After an outage a helper can hang in its own retry. Without its files, two timers in a row say it."""
    helpers = tmp_path / "chat" / "subagents"
    helpers.mkdir(parents=True)
    hook("PreToolUse", tool_name="Agent", tool_input={"subagent_type": "firstwright:fullstack-developer"}, transcript_path=str(tmp_path / "chat.jsonl"))
    assert "wrote anything" not in call("timer")[1], "nothing is known about helpers"
    wrote = helpers / "agent-a1.jsonl"
    wrote.write_text("{}", encoding="utf-8")
    began = clock.now
    os.utime(wrote, (began, began))
    hook("PreToolUse")
    out = call("timer")[1]
    assert "wrote anything for 12 minutes" in out and "TaskStop" in out and began + 12 * MINUTE < clock.now < began + 13 * MINUTE

    def works():
        os.utime(wrote, (clock.now, clock.now))

    hook("PreToolUse")
    clock.then = works
    began = clock.now
    assert "wrote anything" not in call("timer")[1] and clock.now == began + 20 * MINUTE


def test_a_helper_does_not_hang_because_the_computer_slept(repo, hook, call, clock, tmp_path):
    (tmp_path / "chat" / "subagents").mkdir(parents=True)
    hook("PreToolUse", tool_name="Agent", tool_input={"subagent_type": "firstwright:fullstack-developer"}, transcript_path=str(tmp_path / "chat.jsonl"))
    wrote = tmp_path / "chat" / "subagents" / "agent-a1.jsonl"
    wrote.write_text("{}", encoding="utf-8")
    os.utime(wrote, (clock.now, clock.now))
    began = clock.now
    clock.then = lambda: setattr(clock, "now", clock.now + (HOUR if clock.now < began + MINUTE else 0))
    assert "wrote anything for 12 minutes" in call("timer")[1] and clock.now > began + HOUR + 12 * MINUTE


def test_a_closed_session_after_a_sleep_counts_once(repo, hook, call, clock):
    hook("UserPromptSubmit")
    clock.now += MINUTE
    timers = [{"type": "subagent", "status": "running"}, {"type": "shell", "status": "running", "command": f"{SCRIPT} timer"}]
    hook("Stop", background_tasks=timers)
    night_session.pause(autopilot_run.Project(repo), read(repo), clock.now, clock.now + 6 * HOUR)
    clock.now += 6 * HOUR
    opened()
    hook("PreToolUse", command="ls")
    assert paused(repo) == 6 * HOUR


def test_sleep_in_an_open_turn_counts_once(repo, hook, call, clock):
    hook("UserPromptSubmit")
    clock.then = lambda: setattr(clock, "now", clock.now + (3 * HOUR if clock.now < NOW + HOUR else 0))
    call("timer")
    hook("UserPromptSubmit")
    assert 3 * HOUR <= paused(repo) < 3 * HOUR + 30 * MINUTE


def test_the_last_sign_of_life_is_the_session_and_not_its_reopening(repo, hook, clock):
    hook("PreToolUse")
    project = autopilot_run.Project(repo)
    before = night_session.file_of(project, read(repo))
    clock.now += HOUR
    at = json.loads(before.read_text())["time"]
    opened()
    assert json.loads(before.read_text())["time"] == at


# --- the heartbeat -----------------------------------------------------------------

HELPER = {"type": "subagent", "status": "running"}
TIMER = {"type": "shell", "status": "running", "command": f"{SCRIPT} timer"}
CRONS = [{"id": "c1", "schedule": "*/10 * * * *", "recurring": True, "prompt": night_beat.JOB["prompt"]}]


def beat(hook, session="s1"):
    """Whether the heartbeat reaches the model."""
    out = hook("UserPromptSubmit", session=session, prompt=night_beat.JOB["prompt"])
    assert not out or json.loads(out)["decision"] == "block"
    return not out


def test_the_heartbeat_wakes_a_session_whose_turn_failed(repo, hook, clock):
    hook("PreToolUse")
    clock.now += 14 * MINUTE
    assert not beat(hook)
    clock.now += 2 * MINUTE
    assert beat(hook)  # and this turn fails too: the limit lasts
    clock.now += 10 * MINUTE
    assert not beat(hook)
    clock.now += 10 * MINUTE
    assert beat(hook)
    assert paused(repo) == 36 * MINUTE


def test_the_heartbeat_lets_a_session_wait_for_its_helper(hook, clock):
    hook("PreToolUse")
    assert hook("Stop", background_tasks=[HELPER, TIMER], session_crons=CRONS) == ""
    clock.now += 29 * MINUTE  # the timer comes after 20
    assert not beat(hook)
    clock.now += 2 * MINUTE
    assert beat(hook)


def test_the_heartbeat_is_not_the_user(repo, hook, clock):
    hook("PreToolUse")
    clock.now += HOUR
    assert beat(hook)
    assert not (home(repo) / DAY / "user.json").exists()


def test_the_heartbeat_reaches_no_session_without_a_running_night(repo, hook, clock):
    hook("PreToolUse")
    clock.now += HOUR
    assert not beat(hook, session="s2")
    change(repo, state="ended")
    assert not beat(hook)
    assert not (home(repo) / DAY / "user.json").exists()


def test_a_missing_heartbeat_is_asked_for_once(repo, hook, call):
    hook("PreToolUse")
    said = hook("Stop", background_tasks=[HELPER, TIMER], session_crons=[{"prompt": "check the deploy"}])
    assert "CronCreate" in said and night_beat.MARK in said
    hook("PreToolUse")
    assert hook("Stop", background_tasks=[HELPER, TIMER], session_crons=[]) == ""  # schedules can be switched off
    opened()
    hook("PreToolUse", command=f"{SCRIPT} continue")
    assert "CronCreate" in call("continue")[1]
    assert "CronCreate" in hook("Stop", background_tasks=[HELPER, TIMER], session_crons=[])


def test_a_heartbeat_that_is_no_longer_needed_is_removed(repo, hook, call):
    """Claude Code brings schedules back when a session is opened again, and then no hook stops them."""
    assert "`CronDelete`" in night_beat.JOB["prompt"]
    hook("PreToolUse")
    opened()
    assert "limits of the night are off" in call("next")[2]
    assert "`CronDelete`" in call("stop")[1]
    assert "is stopped" in call("next")[2]


def test_only_the_heartbeat_is_scheduled_at_night(hook):
    assert hook("PreToolUse", tool_name="CronCreate", tool_input=night_beat.JOB) == ""
    assert "only the heartbeat" in hook("PreToolUse", tool_name="CronCreate", tool_input={"cron": "* * * * *", "prompt": "push it"})


# --- before the night --------------------------------------------------------------


@pytest.mark.parametrize("off", [True, False])
def test_start_asks_for_the_heartbeat_and_warns_when_schedules_are_off(ready, call, monkeypatch, off):
    monkeypatch.delenv("CLAUDE_CODE_DISABLE_CRON", raising=False)
    if off:
        monkeypatch.setenv("CLAUDE_CODE_DISABLE_CRON", "1")
    code, out, _ = call("start")
    assert code == 0 and json.dumps(night_beat.JOB) in out and ("warning: CLAUDE_CODE_DISABLE_CRON" in out) == off
