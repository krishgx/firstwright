"""What a night does next: each rule of `decide`, whole nights with `next`, the timer, the notes and the board."""
# ruff: noqa: F811 - the fixtures come from the other autopilot tests

import json
import os
import sys
from types import SimpleNamespace

import pytest

from conftest import SCRIPTS_DIR
from test_autopilot import (  # noqa: F401
    DAY,
    NOW,
    PASS,
    call,
    change,
    ended,
    git,
    home,
    night,
    plan,
    read,
    repo,
    save,
    sealed,
    ticket,
)
from test_autopilot_finish import (  # noqa: F401
    BRANCH,
    SECURITY,
    begin,
    current,
    helper,
    hide,
    one,
    proof,
    review,
    ticket_of,
    work,
)

sys.path.insert(0, str(SCRIPTS_DIR))

import autopilot_next
import autopilot_run
import tracker_sync

SCRIPT = f'python3 "{(SCRIPTS_DIR / "autopilot.py").as_posix()}"'
HOUR = 3600


@pytest.fixture
def clock(monkeypatch):
    """A clock that only moves when a test or a `sleep` moves it. `clock.then` runs after each sleep."""

    class Clock:
        now, then, slept = NOW, None, []

        def sleep(self, seconds):
            self.slept.append(seconds)
            self.now += seconds
            if self.then:
                self.then()

    clock = Clock()
    clock.slept = []
    monkeypatch.setattr(autopilot_next.time, "time", lambda: clock.now)
    # Only for this module: Python itself sleeps while it waits for a slow process, and must not move the clock.
    monkeypatch.setattr(autopilot_next, "time", SimpleNamespace(time=lambda: clock.now, sleep=clock.sleep))
    return clock


@pytest.fixture
def tree(clock, ended, begin):
    return begin(ticket("M1-1"), ticket("M1-2"))


@pytest.fixture
def ask(repo, tree, clock):
    """The step that `decide` gives now. It must leave the run as it is."""

    def run():
        project, before = autopilot_run.Project(repo), read(repo)
        step = autopilot_next.decide(project, before, clock.now)
        assert read(repo) == before
        return step

    return run


def set_ticket(repo, ref, **changes):
    change(repo, tickets=[{**t, **changes} if t["ref"] == ref else t for t in read(repo)["tickets"]])


# --- decide, with a current ticket ---------------------------------------------------


def test_the_end_time_sets_the_ticket_aside(repo, ask, clock):
    change(repo, ends=NOW + 60)
    clock.now += 59
    assert ask().kind == "work"
    clock.now += 1
    step = ask()
    assert step.kind == "park" and "Not finished before the stop time. Go on with it?" in step.text
    assert step.text.index("TaskStop") < step.text.index(f"{SCRIPT} park M1-1 --question") < step.text.index(f"{SCRIPT} next")


def test_two_hours_set_the_ticket_aside(ask, clock):
    clock.now += 2 * HOUR - 1
    assert ask().kind == "work"
    clock.now += 1
    step = ask()
    assert step.kind == "park" and "Not finished in two hours" in step.text


def bad_review(tree, number):
    work(tree, f"try {number}\n")
    review("DO NOT SHIP", f"a{number}")


def test_too_many_failed_rounds_set_the_ticket_aside(repo, tree, ask):
    bad_review(tree, 1)
    assert "fix round 1 of 2" in ask().text
    set_ticket(repo, "M1-1", failed=[{"tree": "x", "checks": ["pytest"]}])
    assert "fix round 2 of 2" in ask().text
    bad_review(tree, 2)
    step = ask()
    assert step.kind == "park" and "Still open after 2 fix rounds" in step.text


def test_the_limit_of_rounds_is_a_setting_of_the_main_checkout(repo, tree, ask, monkeypatch):
    (repo / ".firstwright" / "firstwright.conf").write_text("[workflow]\nmax_fix_rounds = 1\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tree))
    bad_review(tree, 1)
    assert "fix round 1 of 1" in ask().text and os.environ["CLAUDE_PROJECT_DIR"] == str(tree)
    bad_review(tree, 2)
    assert ask().kind == "park"


def test_two_reviewers_of_the_same_state_are_one_round(tree, ask):
    work(tree)
    review("DO NOT SHIP")
    review("FAIL", "a2", SECURITY)
    text = ask().text
    assert "fix round 1 of 2" in text and "surgeon-reviewer" in text and "security-reviewer" in text


def test_a_review_without_a_verdict_or_from_before_is_no_failed_round(repo, tree, ask, clock):
    bad_review(tree, 1)
    clock.now += 1
    current(repo, "M1-1")
    helper("start", "a2")
    helper("stop", "a2", last_assistant_message="I ran out of turns")
    step = ask()
    assert "fix round" not in step.text and "start `firstwright:surgeon-reviewer`" in step.text


def test_nothing_built_yet_starts_a_developer(repo, ask):
    step = ask()
    assert step.kind == "work" and "M1-1" in step.text and "start a fresh `firstwright:fullstack-developer`" in step.text
    assert f"`{(home(repo) / DAY / 'M1-1.md').as_posix()}`" in step.text
    for part in ("in the background", f"{SCRIPT} timer", "end the turn"):
        assert part in step.text


def test_a_good_review_of_exactly_this_state_leads_to_finish(tree, ask):
    work(tree)
    review()
    step = ask()
    assert step.kind == "work" and f"{SCRIPT} finish M1-1" in step.text and "Change no file" in step.text and f"{SCRIPT} note untested" in step.text
    work(tree, "later\n")
    assert "finish M1-1" not in ask().text


def test_a_reviewer_hears_which_verdict_counts(tree, ask):
    work(tree)
    assert "`VERDICT: SHIP`" in ask().text and "without a condition" in ask().text


def test_the_newest_review_counts(tree, ask):
    work(tree)
    review("DO NOT SHIP")
    review("SHIP", "a2")
    assert "finish M1-1" in ask().text
    review("SHIP WITH FIXES (tiers: Must-fix)", "a3")
    assert "word for word" in ask().text


def test_a_bad_security_review_is_not_good(tree, ask):
    work(tree)
    review()
    review("PASS WITH FIXES", "a2", SECURITY)
    text = ask().text
    assert "word for word" in text and "security-reviewer" in text


def test_a_failed_check_leads_to_a_fix_and_not_to_the_same_finish(repo, tree, ask):
    work(tree)
    review()
    set_ticket(repo, "M1-1", failed=[{"tree": autopilot_run.tree_now(tree), "checks": ["npm test"]}])
    text = ask().text
    assert "fix round 1 of 2" in text and "npm test" in text and "fullstack-developer" in text


def test_work_without_a_review_is_looked_at_first(repo, tree, ask, proof):
    change(repo, packages=["left-pad"])
    work(tree)
    text = ask().text
    assert text.index("diff") < text.index("start `firstwright:surgeon-reviewer`") and "`firstwright:security-reviewer` when" in text
    assert "change nothing" in text and "for the rest" in text
    proof["added"] = ["left-pad"]
    assert "`firstwright:security-reviewer`, because the change adds left-pad" in ask().text
    review()
    assert "finish M1-1`" not in ask().text
    review("PASS", "a2", SECURITY)
    assert "finish M1-1`" in ask().text


# --- decide, without one -------------------------------------------------------------


def test_without_a_ticket_the_time_and_the_list_decide(repo, ask):
    set_ticket(repo, "M1-1", state="parked", question="Why?", time=NOW)
    change(repo, ends=NOW + 1800)
    assert ask().kind == "begin"
    change(repo, ends=NOW + 1799)
    step = ask()
    assert step.kind == "over" and "30 minutes" in step.reason
    set_ticket(repo, "M1-2", state="finished", commit="0" * 40, time=NOW)
    assert ask().reason == "all tickets are finished or set aside"


# --- signature and end ---------------------------------------------------------------


def test_the_signature_changes_with_every_progress(repo, tree, clock):
    project, seen = autopilot_run.Project(repo), []

    def look():
        seen.append(autopilot_next.signature(project, read(repo)))
        assert seen[-1] == autopilot_next.signature(project, read(repo))

    look()
    work(tree)
    look()
    review("DO NOT SHIP")
    look()
    set_ticket(repo, "M1-1", failed=[{"tree": "x", "checks": ["x"]}])
    look()
    set_ticket(repo, "M1-1", state="parked")
    look()
    assert len(set(seen)) == 5
    clock.now += HOUR
    look()
    assert seen[-1] == seen[-2]


def test_end_stores_the_run_and_lets_the_computer_sleep(repo, tree, ended, save):
    ended.running[4242] = autopilot_run.caffeinate(60)
    change(repo, awake={"pid": 4242, "seconds": 60})
    project = autopilot_run.Project(repo)
    text = autopilot_next.end(project, read(repo), "three stops without any progress")
    run = read(repo)
    assert (run["state"], run["ended"], run["reason"]) == ("ended", NOW, "three stops without any progress") and ended.pids == [4242]
    long = (home(repo) / DAY / "report.md").read_text(encoding="utf-8")
    assert "three stops" in text and "three stops" in long and "**M1-1: Title of M1-1.** Begun, but there is no work yet." in long and "Not started: M1-2 (Title of M1-2)" in long
    assert save(plan())[0] == 0 and read(repo, f"{DAY}-2")["state"] == "planned"


def test_end_does_not_overwrite_a_stop_of_the_user(repo, tree):
    before = read(repo)
    change(repo, state="stopped", reason="enough")
    assert "enough" in autopilot_next.end(autopilot_run.Project(repo), before, "other")
    assert (read(repo)["state"], read(repo)["reason"]) == ("stopped", "enough")


# --- next ----------------------------------------------------------------------------


@pytest.fixture
def board(monkeypatch):
    """The calls that a fake tracker gets."""
    calls = []
    monkeypatch.setattr(tracker_sync, "tracker_script", lambda add_ons=True: SCRIPTS_DIR / "tracker_none.py")
    monkeypatch.setattr(tracker_sync, "_run_tracker", lambda script, *args: calls.append((os.environ["CLAUDE_PROJECT_DIR"], *args)) or type("Done", (), {"returncode": 0, "stderr": ""}))
    return calls


def waiting_only(repo):
    change(repo, tickets=[{**t, "state": "waiting"} for t in read(repo)["tickets"]])


def test_a_whole_night(repo, clock, ended, begin, call, board):
    tree = begin(ticket("a"), ticket("b"), ticket("c", needs=["b"]), ticket("d"))
    waiting_only(repo)
    code, out, err = call("next")
    assert (code, err) == (0, "") and "Autopilot, ticket a" in out and "fullstack-developer" in out
    assert (ticket_of(repo, "a")["state"], ticket_of(repo, "a")["started"]) == ("building", NOW)
    assert call("next")[1] == out  # asking again changes nothing
    work(tree)
    review()
    assert "finish a" in call("next")[1] and call("finish", "a")[0] == 0

    clock.now += 60
    assert "ticket b" in call("next")[1]
    work(tree, "half\n")
    assert call("park", "b", "--question", "Blue\nor red?")[0] == 0

    clock.now += 60
    out = call("next")[1]
    assert "ticket d" in out and "running:" not in out
    work(tree, "last\n")
    review(agent="a2")
    assert call("finish", "d")[0] == 0

    asked = call("next")[1]
    assert f"{SCRIPT} note summary" in asked and all(ticket_of(repo, ref)["summary"].rstrip(".") in asked for ref in "ad") and read(repo)["state"] == "running"
    code, out, _ = call("next")  # it is asked only once: a night ends without a summary too
    long = (home(repo) / DAY / "report.md").read_text(encoding="utf-8")
    assert code == 0 and "Blue or red?" in out and "all tickets are finished or set aside" in long and "Waiting for b: c." in long
    run = read(repo)
    assert run["state"] == "ended" and run["ended"] == clock.now
    assert [t["state"] for t in run["tickets"]] == ["finished", "parked", "parked", "finished"]
    assert git(tree, "log", "--format=%s", f"{run['base']}..").splitlines() == ["d: Title of d", "a: Title of a"]
    assert "is ended" in one(call("next")[2])

    assert {folder for folder, *_ in board} == {str(repo)}
    assert [(verb, ref, *([] if verb == "note" else rest)) for _, verb, ref, *rest in board] == [
        ("move", "a", "in_progress"), ("move", "a", "in_review"), ("note", "a"), ("move", "b", "in_progress"), ("move", "b", "todo"), ("note", "b"),
        ("move", "d", "in_progress"), ("move", "d", "in_review"), ("note", "d"),
    ]
    notes = {ref: rest[0] for _, verb, ref, *rest in board if verb == "note"}
    assert ticket_of(repo, "a")["commit"][:10] in notes["a"] and "checks passed" in notes["a"] and notes["b"].endswith("Blue or red?")


def check_file(text):
    """A check that fails when new.txt holds this text, or for "" when broken.log is there."""
    code = f"import os; raise SystemExit(os.path.exists('new.txt') and open('new.txt').read() == '{text}' or os.path.exists('broken.log'))"
    return f'"{sys.executable}" -c "{code}"'


@pytest.mark.parametrize("broken", [True, False])
def test_after_failed_checks_the_project_itself_is_checked(repo, clock, ended, begin, call, broken):
    tree = begin(ticket("a"), ticket("b"), checks=[check_file("bad")])
    work(tree, "bad")
    review()
    assert call("finish", "a")[0] == 1
    call("park", "a", "--question", "Why?")
    if broken:
        (tree / "broken.log").write_text("ignored by git, like a broken database")
    code, out, _ = call("next")
    assert code == 0 and "running:" in out
    if broken:
        assert autopilot_next.BROKEN in out and (read(repo)["state"], read(repo)["reason"]) == ("ended", autopilot_next.BROKEN)
        assert ticket_of(repo, "b")["state"] == "waiting"
    else:
        assert "ticket b" in out and ticket_of(repo, "b")["state"] == "building"


def test_a_stop_during_those_checks_counts(repo, clock, ended, begin, call, monkeypatch):
    begin(ticket("a"), ticket("b"))
    set_ticket(repo, "a", state="parked", question="Why?", time=NOW, failed=[{"tree": "x", "checks": ["x"]}])
    monkeypatch.setattr(autopilot_next, "run_checks", lambda *_: change(repo, state="stopped") or [])
    assert "is stopped" in one(call("next")[2]) and ticket_of(repo, "b")["state"] == "waiting"


def test_a_stop_while_next_begins_a_ticket_counts(repo, tree, call, monkeypatch):
    waiting_only(repo)
    real = autopilot_next.tree_now
    monkeypatch.setattr(autopilot_next, "tree_now", lambda *given: change(repo, state="stopped", reason="enough") or real(*given))
    assert "is stopped" in one(call("next")[2])
    assert (read(repo)["state"], read(repo)["reason"], ticket_of(repo, "M1-1")["state"]) == ("stopped", "enough", "waiting")


@pytest.mark.parametrize("reviewed", [True, False])
@pytest.mark.parametrize(("found", "said"), [
    ({"weakened": ["tests/test_a.py: 1 existing line changed"]}, "tests/test_a.py"),
    ({"added": ["evil"]}, "evil"),
])
def test_work_that_finish_would_refuse_goes_to_a_developer_first(tree, ask, proof, found, said, reviewed):
    work(tree)
    if reviewed:
        review()
        review("PASS", "a2", SECURITY)
    proof.update(found)
    step = ask()
    assert step.kind == "work" and said in step.text and "fix round 1 of 2" in step.text
    assert "fullstack-developer" in step.text and f"{SCRIPT} park M1-1 --question" in step.text
    assert "finish M1-1`" not in step.text and "surgeon-reviewer" not in step.text


def test_new_code_that_git_ignores_is_not_nothing(repo, tree, ask):
    hide(tree)
    text = ask().text
    assert "lib/new.py" in text and "nothing is built yet" not in text


def test_code_that_the_checks_generated_is_no_work_on_the_next_ticket(repo, tree, call):
    waiting_only(repo)
    hide(tree, "lib/generated.py")
    assert "nothing is built yet" in call("next")[1]
    hide(tree)
    text = call("next")[1]
    assert "lib/new.py" in text and "generated.py" not in text


def test_each_state_that_finish_would_refuse_is_one_fix_round(repo, tree, call, proof):
    proof["weakened"] = ["tests/test_a.py: changed"]
    work(tree, "one\n")
    for _ in range(3):
        assert "fix round 1 of 2" in call("next")[1]
    work(tree, "two\n")
    assert "fix round 2 of 2" in call("next")[1] and len(ticket_of(repo, "M1-1")["refused"]) == 2
    work(tree, "three\n")
    assert "Still open after 2 fix rounds" in call("next")[1]


def test_a_security_no_is_not_forgotten_when_a_file_changes(tree, ask):
    work(tree)
    review("BLOCK", "a1", SECURITY)
    work(tree, "fixed\n")
    text = ask().text
    assert "`firstwright:security-reviewer`, because" in text
    review(agent="a2")
    assert "finish M1-1`" not in ask().text
    review("PASS", "a3", SECURITY)
    assert "finish M1-1`" in ask().text


def test_files_that_were_left_behind_are_no_work_on_the_next_ticket(repo, tree, call):
    (tree / ".gitignore").write_text("*.log\n*.tmp\n")
    (tree / "x.tmp").write_text("x")
    call("park", "M1-1", "--question", "Why?")
    assert "nothing is built yet" in call("next")[1]
    work(tree)
    step = call("next")[1]
    assert "no reviewer has approved" in step and "look at screenshots" in step


def test_next_completes_a_finish_that_was_cut_off(repo, tree, call, monkeypatch):
    def die(*_):
        raise KeyboardInterrupt

    work(tree)
    review()
    with monkeypatch.context() as broken:
        broken.setattr(autopilot_next.place.__globals__["autopilot_board"], "tell", lambda *_: None)
        broken.setitem(autopilot_next.place.__globals__, "move", die)
        with pytest.raises(KeyboardInterrupt):
            call("finish", "M1-1")
    code, out, _ = call("next")
    assert code == 0 and "completed" in out and "ticket M1-2" in out and "nothing is built yet" in out
    assert git(tree, "rev-parse", BRANCH) == read(repo)["last"]


def test_next_works_only_in_the_night_worktree_of_a_running_run(repo, tree, call, monkeypatch):
    before = read(repo)
    monkeypatch.chdir(repo)
    assert "enter " in one(call("next")[2]) and read(repo) == before
    change(repo, state="stopped")
    assert "is stopped" in one(call("next")[2])


# --- the timer -----------------------------------------------------------------------


def test_the_timer_returns_after_its_minutes(tree, call, clock):
    code, out, _ = call("timer")
    assert code == 0 and clock.now == NOW + 20 * 60 and "20 minutes passed" in out and "no file changed" in out
    assert "TaskStop" not in out and f"{SCRIPT} timer" in out and f"{SCRIPT} next" in out
    assert max(clock.slept) <= 30
    call("timer", "--minutes", "5")
    assert clock.now == NOW + 25 * 60


def test_the_second_timer_without_a_change_says_what_hangs(tree, call, clock):
    call("timer")
    out = call("timer")[1]
    assert "2 in a row" in out and "TaskStop" in out and "40 minutes" in out
    work(tree)  # between two timers
    assert "TaskStop" not in call("timer")[1]
    clock.then = lambda: work(tree, f"at {clock.now}\n")
    out = call("timer")[1]
    assert "files changed" in out and "TaskStop" not in out
    clock.then = None
    assert "TaskStop" not in call("timer")[1]


@pytest.mark.parametrize(("ends", "started", "at"), [(NOW + 600, NOW, NOW + 600), (NOW + 8 * HOUR, NOW - 2 * HOUR + 300, NOW + 300), (NOW - 5, NOW, NOW)])
def test_the_timer_returns_when_the_time_is_up(repo, tree, call, clock, ends, started, at):
    change(repo, ends=ends)
    set_ticket(repo, "M1-1", started=started)
    out = call("timer")[1]
    assert clock.now == at and "is up" in out and f"{SCRIPT} next" in out and f"{SCRIPT} timer" not in out


@pytest.mark.parametrize(("event", "said"), [
    (lambda repo: change(repo, state="stopped"), "the run is over"),
    (lambda repo: change(repo, state="ended"), "the run is over"),
    (lambda repo: current(repo, "M1-2"), "M1-1 is no longer the current ticket"),
])
def test_the_timer_sees_the_end_of_the_run_or_ticket_soon(repo, tree, call, clock, event, said):
    clock.then = lambda: event(repo) if NOW + 300 <= clock.now < NOW + 330 else None
    code, out, _ = call("timer")
    assert code == 0 and said in out and clock.now <= NOW + 330


def test_the_timer_is_for_a_running_run_and_a_real_wait(repo, tree, call):
    assert "at least one minute" in one(call("timer", "--minutes", "0")[2])
    change(repo, state="ended")
    assert "is ended" in one(call("timer")[2])


# --- notes ---------------------------------------------------------------------------


def test_notes_are_kept_for_the_morning(repo, tree, call):
    assert call("note", "choice", "M1-1: Blue, as in taste.md")[0] == 0  # the report names the ticket itself
    set_ticket(repo, "M1-1", state="parked")
    assert call("note", "found", " The café page\nis slow ")[0] == 0
    lines = [json.loads(line) for line in (home(repo) / DAY / "notes.jsonl").read_text(encoding="utf-8").splitlines()]
    assert lines == [
        {"time": NOW, "kind": "choice", "text": "Blue, as in taste.md", "ticket": "M1-1"},
        {"time": NOW, "kind": "found", "text": "The café page is slow", "ticket": None},
    ]
    assert "empty" in one(call("note", "untested", " ")[2])
    change(repo, state="stopped")
    assert "is stopped" in one(call("note", "found", "x")[2])
    with pytest.raises(SystemExit):
        call("note", "idea", "x")


# --- the board -----------------------------------------------------------------------


def test_a_board_that_fails_costs_one_line(repo, tree, call, board, monkeypatch):
    waiting_only(repo)
    for answer in (lambda *_: None, lambda *_: type("Done", (), {"returncode": 1, "stderr": "no such\nticket"}), lambda *_: 1 / 0):
        monkeypatch.setattr(tracker_sync, "_run_tracker", answer)
        waiting_only(repo)
        code, out, _ = call("next")
        assert code == 0 and out.count("note: the board") == 1 and "ticket M1-1" in out
    monkeypatch.setattr(tracker_sync, "tracker_script", lambda add_ons=True: None)
    waiting_only(repo)
    assert "the board" not in call("next")[1]  # no tracker, no board
    (repo / ".firstwright" / "firstwright.conf").write_text("[tickets]\ntracker = mintask\n")
    waiting_only(repo)
    assert "mintask is not installed" in call("next")[1]


def test_a_shared_board_is_left_alone_at_night(repo, tree, call, board, monkeypatch):
    monkeypatch.setattr(tracker_sync, "tracker_script", lambda add_ons=True: SCRIPTS_DIR / "tracker_github.py")
    waiting_only(repo)
    assert "the board" not in call("next")[1]
    work(tree)
    review()
    assert call("finish", "M1-1")[0] == 0
    call("next")
    assert "the board" not in call("park", "M1-2", "--question", "Why?")[1]
    assert board == []


def test_the_real_file_board_of_the_main_checkout_moves(repo, tree, call):
    tickets = repo / ".firstwright" / "tickets"
    tickets.mkdir()
    data = {"tickets": [{"ref": "M1", "kind": "milestone", "title": "Core", "milestone": "M1"}, {"ref": "M1-1", "title": "Build", "milestone": "M1", "parent": "M1", "sort_order": 1}]}
    (repo / "import.json").write_text(json.dumps(data))
    os.environ["CLAUDE_PROJECT_DIR"] = str(repo)
    made = tracker_sync._run_tracker(SCRIPTS_DIR / "tracker_none.py", "create", str(repo / "import.json"))
    assert made.returncode == 0, made.stderr
    out = call("park", "M1-1", "--question", "Blue or red?")[1]
    assert "the board" not in out
    os.environ["CLAUDE_PROJECT_DIR"] = str(repo)
    shown = tracker_sync._show(SCRIPTS_DIR / "tracker_none.py", "M1-1")
    assert shown["status"] == "todo" and "Blue or red?" in shown["notes"][-1]


def test_the_last_ticket_asks_for_the_tester_together_with_the_review(repo, clock, ended, begin):
    tree = begin(ticket("M1-1"), tester="yes")

    def step():
        return autopilot_next.decide(autopilot_run.Project(repo), read(repo), clock.now).text

    work(tree)
    both = step()
    assert "start `firstwright:surgeon-reviewer`" in both and "At the same time start `firstwright:test-automator`" in both
    review()
    only = step()
    assert "no tester passed them" in only and "surgeon-reviewer" not in only
    review("PASS", "t1", "firstwright:test-automator")
    assert "the review of exactly these files is good" in step() and "finish M1-1" in step()
    review("FAIL", "t2", "firstwright:test-automator")
    assert "fix round 1" in step() and "`firstwright:test-automator` found something" in step()


@pytest.mark.parametrize("marked", [False, True])
def test_a_tester_that_cannot_test_starts_no_fix_round(repo, clock, ended, begin, marked):
    tree = begin(ticket("M1-1", needs_tester=marked), tester="yes")
    work(tree)
    review()
    review("BLOCKED (no browser)", "t1", "firstwright:test-automator")
    step = autopilot_next.decide(autopilot_run.Project(repo), read(repo), clock.now).text
    assert "fix round" not in step and "fullstack-developer" not in step
    assert ("park M1-1" in step) is marked and ("finish M1-1" in step) is not marked
