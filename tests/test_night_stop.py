"""The night hook when the session wants to end its turn: wait, go on with the next step, or end the run."""
# ruff: noqa: F811 - the fixtures come from test_night_hook.py

import io
import json
import subprocess
import sys
import time

import pytest

from conftest import SCRIPTS_DIR
from test_night_hook import ID, SCRIPT, ask, bash, prompt, repo, run, tree  # noqa: F401

sys.path.insert(0, str(SCRIPTS_DIR))

import autopilot_next
import night_hook

HELPER = {"id": "a1", "type": "subagent", "status": "running", "description": "x", "agent_type": "firstwright:fullstack-developer"}
SERVER = {"id": "b1", "type": "shell", "status": "running", "command": "npm run dev"}
TIMER = {"id": "b2", "type": "shell", "status": "running", "command": f"cd /x && {SCRIPT} timer"}
BUILDING = [{"ref": "M1-1", "state": "building", "started": 1}, {"ref": "M1-2", "state": "waiting"}]
WAITING = [{"ref": "M1-1", "state": "waiting"}]


@pytest.fixture
def flow(run, monkeypatch):
    """What autopilot_next.py would say; `end` ends the run as the real one does."""
    now = {"step": autopilot_next.Step("work", "go on with M1-1"), "signature": "one", "ended": []}

    def end(project, given, reason):
        now["ended"].append(reason)
        run(state="ended", reason=reason)
        return f"over: {reason}"

    monkeypatch.setattr(autopilot_next, "decide", lambda project, given, when: now["step"])
    monkeypatch.setattr(autopilot_next, "signature", lambda project, given: now["signature"])
    monkeypatch.setattr(autopilot_next, "park_text", lambda given, question: f"park it: {question}")
    monkeypatch.setattr(autopilot_next, "end", end)
    run(tickets=BUILDING)
    return now


@pytest.fixture
def stop(repo, capsys):
    """The next step that the session gets, or "" when its turn ends."""

    def call(*tasks, session="s1", **more):
        payload = {"hook_event_name": "Stop", "session_id": session, "cwd": str(repo), "background_tasks": list(tasks), **more}
        assert night_hook.main(io.StringIO(json.dumps(payload))) == 0
        out = capsys.readouterr().out
        if not out:
            return ""
        said = json.loads(out)
        assert set(said) == {"decision", "reason"} and said["decision"] == "block"
        return said["reason"]

    return call


# --- whose run ---------------------------------------------------------------------


@pytest.mark.parametrize("changes", [{"session": "s2"}, {"state": "planned", "session": None}, {"state": "stopped"}, {"state": "ended"}])
def test_without_a_running_run_of_this_session_the_turn_ends(flow, run, stop, changes):
    folder = run(**changes)
    assert stop() == "" and stop(HELPER) == ""
    assert not flow["ended"] and not (folder / "stops.json").exists()


def test_without_any_run_nothing_is_written(repo, stop):
    assert stop() == "" and not (repo / ".firstwright").exists()


@pytest.mark.parametrize("state", ["running", "stopped", "ended"])
def test_a_mark_from_before_the_end_goes_at_the_next_stop(flow, tree, run, stop, prompt, bash, state):
    folder = run(tickets=BUILDING)
    prompt("hello")
    run(state=state, tickets=BUILDING)
    stop(session="s2")
    assert (folder / "user.json").exists()
    stop()
    assert not (folder / "user.json").exists() and bash("git push")


@pytest.mark.parametrize("state", ["stopped", "ended"])
def test_a_user_who_wrote_after_the_run_lifts_the_limits_for_good(flow, tree, run, stop, prompt, bash, state):
    run(state=state)
    prompt("push it when the helper is done")
    assert not bash("git push")
    assert stop(HELPER) == ""
    prompt("<task-notification>")
    assert not bash("git push")
    assert stop() == "" and not bash("git push")


# --- waiting -----------------------------------------------------------------------


def test_a_helper_with_the_timer_waits_as_often_as_it_likes(flow, stop):
    for _ in range(5):
        assert stop(HELPER, TIMER) == "" and stop(SERVER, HELPER, TIMER) == ""
    assert stop() == "go on with M1-1"


@pytest.mark.parametrize("command", [f"{SCRIPT} finish M1-1", f"{SCRIPT} next"])
def test_a_long_command_of_the_night_counts_as_a_helper(flow, stop, command):
    task = {**SERVER, "command": command}
    assert f"{SCRIPT} timer" in stop(task)
    assert all(stop(task, TIMER) == "" for _ in range(4))


def test_a_helper_without_the_timer_needs_one(flow, stop):
    for tasks in ((HELPER,), (HELPER, {**TIMER, "status": "completed"})):
        said = stop(*tasks)
        assert said.endswith(f"\n{SCRIPT} timer") and "end your turn" in said


@pytest.mark.parametrize("command", [f"echo {SCRIPT} timer", "python3 timer.py", f"cat {SCRIPTS_DIR}/autopilot.py"])
def test_only_the_real_timer_is_the_timer(flow, stop, command):
    assert "timer" in stop(HELPER, {**TIMER, "command": command})


def test_a_helper_that_is_done_is_not_waited_for(flow, stop):
    assert stop({**HELPER, "status": "completed"}, TIMER) == "go on with M1-1"


def test_no_new_timer_when_the_time_is_up(flow, stop):
    """It would end at once, wake the session, and so on."""
    flow["step"] = autopilot_next.Step("park", "two hours are over: park M1-1")
    assert stop(HELPER) == "two hours are over: park M1-1"
    flow["step"] = autopilot_next.Step("over", "x", "the stop time is reached")
    assert stop(HELPER) == "over: the stop time is reached"


def test_another_command_with_the_timer_may_run_twice_without_progress(flow, stop):
    monitor = {"id": "m1", "type": "monitor", "status": "running"}
    assert stop(SERVER, monitor, TIMER) == ""
    assert stop(SERVER, TIMER) == ""
    assert stop(SERVER, TIMER) == "over: three stops without any progress"


def test_another_command_without_the_timer_gets_the_step_and_a_hint(flow, stop):
    said = stop(SERVER)
    assert said.startswith("go on with M1-1") and "command of your own" in said and f"{SCRIPT} timer" in said
    assert stop(SERVER, TIMER) == ""
    assert stop(SERVER, TIMER).startswith("over: three stops")


def test_files_that_finish_would_refuse_are_a_round_only_when_no_helper_works_on_them(flow, run, stop):
    folder = run(tickets=BUILDING)
    flow["step"] = autopilot_next.Step("park", "too many rounds", refused="tree1")
    assert stop(HELPER).endswith("timer")
    assert "refused" not in json.loads((folder / "run.json").read_text())["tickets"][0]
    assert stop() == "too many rounds"
    assert json.loads((folder / "run.json").read_text())["tickets"][0]["refused"] == ["tree1"]


# --- the next step -----------------------------------------------------------------


def test_the_summary_is_asked_for_once_before_the_run_ends(run, flow, stop):
    run(tickets=[{"ref": "M1-1", "title": "Bills", "state": "finished", "summary": "Nobody sees old bills"}])
    flow["step"] = autopilot_next.Step("over", "x", "all tickets are done")
    said = stop()
    assert "note summary" in said and "Nobody sees old bills" in said and not flow["ended"]
    assert stop() == "over: all tickets are done"


def test_a_run_that_is_over_ends_with_one_last_message(flow, stop):
    flow["step"] = autopilot_next.Step("over", "x", "all tickets are done")
    assert stop() == "over: all tickets are done"
    assert stop() == "" and flow["ended"] == ["all tickets are done"]


def test_three_stops_without_progress_end_the_run(flow, stop):
    assert stop() == "go on with M1-1"
    assert "park it: What blocks" in stop()
    assert stop() == "over: three stops without any progress"
    assert stop() == ""


def test_without_a_current_ticket_the_second_stop_repeats_the_step(flow, run, stop):
    run(tickets=WAITING)
    flow["step"] = autopilot_next.Step("begin", "x")
    assert stop() == stop() != ""
    assert stop().startswith("over: three stops")


def test_a_ticket_that_must_be_parked_keeps_its_own_question(flow, stop):
    flow["step"] = autopilot_next.Step("park", "two hours are over: park M1-1")
    assert stop() == stop() == "two hours are over: park M1-1"


def test_progress_resets_the_count(flow, stop):
    for signature in ("one", "two", "one"):
        flow["signature"] = signature
        assert stop() == "go on with M1-1" and "park it" in stop()
    assert not flow["ended"]


def test_a_whole_sequence(flow, stop, prompt):
    assert "timer" in stop(HELPER)
    assert stop(HELPER, TIMER) == ""
    prompt("<task-notification>")
    flow["signature"] = "the helper changed files"
    assert stop(TIMER) == "go on with M1-1"
    assert stop(HELPER, TIMER) == ""
    assert "park it" in stop(TIMER)
    flow["signature"] = "M1-1 is parked"
    assert stop(TIMER) == "go on with M1-1"
    assert "park it" in stop(TIMER)
    assert stop(TIMER) == "over: three stops without any progress"
    assert stop() == ""


# --- with the real autopilot_next.py -----------------------------------------------


@pytest.fixture
def real(tree, run):
    """A running run whose worktree has one commit; writes the run with these tickets."""
    git = ["git", "-C", str(tree), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "start"], check=True)
    base = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()

    def write(state, ends=7200):
        ticket = {"ref": "M1-1", "title": "t", "state": state, "needs": [], "may_change": [], **({"started": time.time()} if state == "building" else {})}
        return run(tickets=[ticket], checks=[], base=base, branch=f"night/{ID}", ends=time.time() + ends, awake=None)

    return write


def test_real_steps_until_three_stops_end_the_run(real, tree, stop):
    folder = real("building")
    assert "fullstack-developer" in stop() and "park M1-1 --question" in stop()
    (tree / "a.py").write_text("x = 1\n")
    assert "surgeon-reviewer" in stop()
    assert stop(HELPER, TIMER) == "" and "park M1-1 --question" in stop()
    assert "three stops without any progress" in stop()
    ended = json.loads((folder / "run.json").read_text())
    assert (ended["state"], ended["reason"]) == ("ended", "three stops without any progress")
    assert stop() == ""


def test_real_begin_and_real_end(real, stop, bash, prompt):
    folder = real("waiting")
    assert f"{SCRIPT} next" in stop()
    real("waiting", ends=60)
    assert "less than 30 minutes" in stop()
    assert json.loads((folder / "run.json").read_text())["state"] == "ended" and stop() == ""
    assert "is over" in bash("git push")
    prompt("push it")
    assert not bash("git push")


def test_a_real_ticket_out_of_time_is_parked_and_not_waited_for(real, stop):
    real("building", ends=-1)
    assert "park M1-1 --question" in stop(HELPER)


# --- errors ------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["decide", "signature"])
def test_an_error_lets_the_session_end_and_tells_the_user(flow, repo, monkeypatch, capsys, name):
    def fail(*args):
        raise ValueError("broken")

    monkeypatch.setattr(autopilot_next, name, fail)
    assert night_hook.main(io.StringIO(json.dumps({"hook_event_name": "Stop", "session_id": "s1", "cwd": str(repo)}))) == 0
    said = json.loads(capsys.readouterr().out)
    assert set(said) == {"systemMessage"} and "broken" in said["systemMessage"]


def test_a_broken_run_file_lets_the_session_end(flow, run, repo, capsys):
    (run() / "run.json").write_text("{")
    assert night_hook.main(io.StringIO(json.dumps({"hook_event_name": "Stop", "session_id": "s1", "cwd": str(repo)}))) == 0
    assert "decision" not in json.loads(capsys.readouterr().out)


def test_the_check_of_the_tools_does_not_need_the_stop_part(flow, tree, bash, monkeypatch):
    monkeypatch.setitem(sys.modules, "night_stop", None)
    assert not bash("git status") and bash("git push")
