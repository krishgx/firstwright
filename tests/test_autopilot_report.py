"""The morning report: right for a whole night, for one that died in the middle, and seen once by the user."""
# ruff: noqa: F811 - the fixtures come from the other autopilot tests

import os
import shutil
import sys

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
    one,
    proof,
    review,
    ticket_of,
    work,
)
from test_autopilot_next import board, clock, set_ticket, waiting_only  # noqa: F401

sys.path.insert(0, str(SCRIPTS_DIR))

import autopilot_finish
import autopilot_next
import autopilot_report
import autopilot_run
import session_start

HOUR = 3600
READ = "report-read"


def folder(repo):
    return home(repo) / DAY


def seen(repo, when):
    """Every file of the run was last written at this time."""
    for file in folder(repo).iterdir():
        os.utime(file, (when, when))


def text(repo, now=NOW):
    return autopilot_report.text(autopilot_run.Project(repo), read(repo), now)


def told(repo, call, *words):
    """(the exit code, what the command said and the long version, the errors)"""
    code, out, err = call(*(words or ("report",)))
    return code, f"{out}\n{(folder(repo) / 'report.md').read_text(encoding='utf-8')}", err


def part(report, name):
    """The lines under a heading, or None without it."""
    parts = dict(p.split("\n\n", 1) for p in report.split("\n## ")[1:])
    return parts[name].strip() if name in parts else None


@pytest.fixture
def tree(clock, ended, begin, board, repo):
    tree = begin(ticket("a"), ticket("b"), ticket("c", needs=["b"]), ticket("d"))
    change(repo, started=NOW)
    return tree


@pytest.fixture
def die(monkeypatch):
    """`finish` dies after it stored the commit and before the branch moved."""

    def run(call, ref):
        def killed(*_):
            raise KeyboardInterrupt

        with monkeypatch.context() as broken:
            broken.setattr(autopilot_finish, "move", killed)
            with pytest.raises(KeyboardInterrupt):
                call("finish", ref)

    return run


def finish_a(tree, call):
    work(tree)
    review()
    assert call("finish", "a")[0] == 0


@pytest.mark.parametrize("tried", [True, False])
def test_the_report_says_whether_the_tester_tried_everything(repo, clock, begin, board, call, tried):
    tree = begin(ticket("a", needs_tester=tried), ticket("b"), tester="yes")
    change(repo, started=NOW)
    work(tree)
    review()
    if tried:
        review("PASS", "t1", "firstwright:test-automator")
    assert call("finish", "a")[0] == 0
    call("next")
    call("park", "b", "--question", "Why?")
    assert "No tester tried" not in text(repo)  # still on
    change(repo, state="ended", ended=clock.now)
    assert ("No tester tried the whole night together" in text(repo)) is not tried
    assert ("tried by the tester" in text(repo)) is tried


# --- a whole night -----------------------------------------------------------------


def test_a_full_night(repo, tree, call, clock):
    work(tree)
    review()
    review("PASS", "a2", SECURITY)
    call("note", "choice", "Blue,\nas in taste.md")
    call("note", "untested", "The mail itself")
    assert call("finish", "a")[0] == 0
    clock.now += 1  # else the reviews of a would count for the next ticket
    call("next")
    work(tree, "half\n")
    call("park", "b", "--question", "Blue\nor red?")
    call("next")
    work(tree, "one\ntwo\n")
    review(agent="a3")
    call("note", "found", "The start page is slow")
    assert call("finish", "d")[0] == 0
    clock.now += 7 * HOUR + 40 * 60
    assert "note summary" in call("next")[1]
    call("note", "summary", "Everything is better.")
    code, out, _ = call("next")
    a, d = (ticket_of(repo, ref)["commit"][:10] for ref in "ad")
    expected = f"""# Night of 28 December 2026

2 finished, 1 waits for your answer, 1 waits for another ticket.

Everything is better.

## Finished

- **a: Title of a.** Goal of a.
  Proof: passed `{PASS}`; reviewed, also by the security reviewer. Commit {a}: 1 file, 1 line added, 0 removed.
- **d: Title of d.** Goal of d.
  Proof: passed `{PASS}`; reviewed. Commit {d}: 1 file, 2 lines added, 1 removed.

## Decided for you

- a: Blue, as in taste.md

## Waits for your answer

- **b: Title of b.** Blue or red? Its work so far is on the branch `{BRANCH}-parked-b`.
- Waiting for b: c.

## Not tested

- a: The mail itself

## Other work noticed

- d: The start page is slow

## How the night ended

Started 28 December, 22:00. Ended 29 December, 05:40. Reason: all tickets are finished or set aside.

The finished work is on the branch `{BRANCH}`. The night pushed and merged nothing.
"""
    assert (folder(repo) / "report.md").read_text(encoding="utf-8") == expected
    short = f"**2 of 4 tickets are finished. 2 things need you.**\n\nEverything is better.\n\n1. **Decide:** Merge the night's work?\n2. **Decide:** Blue or red?\n\n- 1 ticket could not be finished. b: see the questions above.\n\nThe page: {folder(repo) / 'report.html'}"
    assert code == 0 and short in out and "Say only this" in out and "`TaskStop`" in out and "end the turn" in out and str(folder(repo) / "report.md") in out
    assert not (folder(repo) / READ).exists()
    before = read(repo)
    assert call("report") == (0, f"{short}\nEvery detail: {folder(repo) / 'report.md'}\n", "")
    assert read(repo) == before and (folder(repo) / READ).exists()


def test_a_part_without_content_is_missing(repo, tree, clock):
    waiting_only(repo)
    change(repo, state="stopped", stopped=NOW + 60, reason="")
    report = text(repo)
    assert "4 not started." in report
    assert [line for line in report.splitlines() if line.startswith("## ")] == ["## Not finished", "## How the night ended"]
    assert part(report, "Not finished") == "- Not started: a (Title of a), b (Title of b), c (Title of c), d (Title of d)."
    assert "Stopped 28 December, 22:01." in report and "Reason" not in report and f"no new work on the branch `{BRANCH}`" in report


def test_a_sentence_gets_one_end():
    for text, said in (("Blue", "Blue."), ("Blue?", "Blue?"), ("Blue? (It is built.)", "Blue? (It is built.)"), ("Blue (or red)", "Blue (or red).")):
        assert autopilot_report.sentence(text) == said


def test_finished_work_without_a_note_says_so(repo, tree, call):
    finish_a(tree, call)
    report = text(repo)
    assert part(report, "Not tested") == "Nothing was noted."
    assert part(report, "Decided for you") is None and part(report, "Waits for your answer") is None and part(report, "Other work noticed") is None


def test_a_ticket_set_aside_without_work(repo, tree, call):
    call("park", "a", "--question", "Why?")
    assert part(text(repo), "Waits for your answer") == "- **a: Title of a.** Why? There is no work yet."


def test_a_review_that_the_files_do_not_show_is_not_claimed(repo, tree, call):
    finish_a(tree, call)
    (folder(repo) / "reviews.jsonl").unlink()
    assert "reviewed" not in text(repo)


def test_broken_lines_are_skipped(repo, tree, call):
    finish_a(tree, call)
    for name in ("notes.jsonl", "reviews.jsonl"):
        with open(folder(repo) / name, "ab") as file:
            file.write(b'{"time": 1, "ki\n[]\n7\n\xff\xfe\n{"time": 1}\n{"time": "x", "kind": "found", "text": "no"}\n{"time": 1, "kind": "found", "text": 5}\n{"time": 1, "agent": [], "event": "start"}\n')
    call("note", "found", "still here")
    report = text(repo)
    assert "; reviewed." in report and part(report, "Other work noticed") == "- still here"


# --- a night that died, was stopped, or is on ------------------------------------------


def test_killed_while_building(repo, tree):
    seen(repo, NOW)
    now = NOW + 46 * 60
    report = text(repo, now)
    assert part(report, "Not finished").splitlines()[0] == "- **a: Title of a.** Begun, but there is no work yet."
    assert "The night seems to have broken off. 1 not finished, 3 not started." in report
    ended = part(report, "How the night ended")
    assert "last seen at work on 28 December, 22:00" in ended and "`/firstwright:autopilot stop` closes it" in ended
    work(tree)
    assert f"Its work is uncommitted in the night worktree `{night(repo)}`." in part(text(repo, now), "Not finished")
    shutil.rmtree(tree)
    assert "worktree is missing" in part(text(repo, now), "Not finished")


def test_a_run_that_is_on(repo, tree, call, clock):
    seen(repo, NOW)
    clock.now += 45 * 60
    code, out, _ = told(repo, call)
    assert code == 0 and "The night is still on. 1 in work, 3 not started." in out and "until 29 December, 06:00" in out and "broke" not in out
    assert "Being built now." in out
    assert not (folder(repo) / READ).exists()  # else nobody would hear how it ended
    clock.now += 1
    out = told(repo, call)[1]
    assert "broken off" in out and "last seen at work on 28 December, 22:00" in out  # the report itself is no sign of work
    assert (folder(repo) / READ).exists() and read(repo)["state"] == "running"


def test_a_run_past_its_end_broke_off(repo, tree):
    change(repo, ends=NOW + 60)
    seen(repo, NOW + 50)
    assert "still on" in text(repo, NOW + 59)
    for now in (NOW + 60, NOW + 50 + 30 * 60):
        said = text(repo, now)
        assert "The night is just ending. " in said and "It is just ending" in said and "broken off" not in said and "still on" not in said
    assert "broken off" in text(repo, NOW + 51 + 30 * 60)


def test_every_sign_of_life_counts(repo, tree, clock):
    late = NOW + 3 * HOUR
    seen(repo, NOW)
    assert "broken off" in text(repo, late)
    set_ticket(repo, "a", started=late - 60)
    seen(repo, NOW)
    assert "still on" in text(repo, late)
    set_ticket(repo, "a", started=NOW)
    clock.now = late - 60
    review()
    seen(repo, NOW)
    assert "still on" in text(repo, late)


@pytest.mark.parametrize("how", ["report", "stop", "missing"])
def test_killed_between_storing_and_moving_the_branch(repo, tree, call, die, monkeypatch, how):
    work(tree)
    review()
    die(call, "a")
    last = read(repo)["last"]
    seen(repo, NOW - HOUR)
    monkeypatch.chdir(repo)
    assert f"not on the branch `{BRANCH}`" in text(repo, NOW + HOUR) and last[:10] in text(repo, NOW + HOUR)
    assert git(repo, "rev-parse", BRANCH) != last  # a report of a run that is not over moves nothing
    if how == "stop":
        assert call("stop")[0] == 0
    else:
        if how == "missing":
            shutil.rmtree(tree)
        change(repo, state="stopped", stopped=NOW)
        assert f"finished work is on the branch `{BRANCH}`" in told(repo, call)[1]
    assert git(repo, "rev-parse", BRANCH) == last
    if how != "missing":
        assert git(tree, "status", "--porcelain") == ""


def test_a_branch_that_the_user_moved_stays(repo, tree, call, monkeypatch):
    finish_a(tree, call)
    call("stop")
    git(tree, "reset", "-q", "--hard", "HEAD~1")
    before = git(repo, "rev-parse", BRANCH)
    assert f"not on the branch `{BRANCH}`" in told(repo, call)[1]
    assert git(repo, "rev-parse", BRANCH) == before and git(tree, "status", "--porcelain") == ""
    monkeypatch.chdir(repo)
    git(repo, "worktree", "remove", "--force", str(tree))
    git(repo, "branch", "-D", BRANCH)
    assert "is gone" in told(repo, call)[1]


def test_a_commit_that_the_user_took_back_stays_back(repo, tree, call):
    finish_a(tree, call)
    call("stop")
    git(tree, "reset", "-q", "--soft", "HEAD~1")  # the files stay as they are, to commit them in another way
    before = git(repo, "rev-parse", BRANCH)
    call("report")
    assert git(repo, "rev-parse", BRANCH) == before


def test_a_completed_move_is_done_once(repo, tree, call, die):
    work(tree)
    review()
    die(call, "a")
    change(repo, state="stopped", stopped=NOW)
    call("report")
    assert git(repo, "rev-parse", BRANCH) == read(repo)["last"] == read(repo)["moved"]
    git(tree, "reset", "-q", "--soft", "HEAD~1")
    call("report")
    assert git(repo, "rev-parse", BRANCH) == read(repo)["base"]


def test_ended_after_three_stops_with_open_work(repo, tree):
    work(tree)
    out = autopilot_next.end(autopilot_run.Project(repo), read(repo), "three stops without any progress")
    said = (folder(repo) / "report.md").read_text(encoding="utf-8")
    assert "Why: three stops without any progress." in out
    assert "1 not finished, 3 not started." in said and "Its work is uncommitted" in said and "Reason: three stops without any progress." in said


@pytest.mark.parametrize("ends", ["stop", "end"])
def test_an_unfinished_ticket_can_be_planned_again(repo, tree, call, board, ends):
    board.clear()
    call("stop") if ends == "stop" else autopilot_next.end(autopilot_run.Project(repo), read(repo), "x")
    (_, *move), (_, *note) = board
    assert move == ["move", "a", "todo"] and note[:2] == ["note", "a"] and "not finished" in note[2]


def test_stopped_by_the_user_after_it_broke_off(repo, tree, call, clock, monkeypatch):
    (folder(repo) / READ).write_text("")
    seen(repo, NOW)
    shutil.rmtree(tree)
    monkeypatch.chdir(repo)
    clock.now += 10 * HOUR
    code, out, _ = call("stop", "--reason", "the user asked for it")
    assert code == 0 and f"report: {folder(repo) / 'report.md'}" in out
    assert not (folder(repo) / READ).exists()
    ended = part((folder(repo) / "report.md").read_text(encoding="utf-8"), "How the night ended")
    assert "Stopped 29 December, 08:00. Reason: the user asked for it." in ended and "last seen at work on 28 December, 22:00" in ended


def test_a_report_that_fails_stops_neither(repo, tree, call, monkeypatch, ended):
    monkeypatch.setattr(autopilot_report, "text", lambda *_: 1 / 0)
    running = read(repo)
    said = autopilot_next.end(autopilot_run.Project(repo), running, "x")
    assert "division by zero" in said and "/firstwright:autopilot report" in said and read(repo)["state"] == "ended"
    change(repo, state="running")
    code, out, _ = call("stop")
    assert code == 0 and out.count("division by zero") == 1 and "report: " not in out and read(repo)["state"] == "stopped"


# --- where and when it can be read -----------------------------------------------------


def test_report_needs_a_run_that_was_started(repo, save, call):
    assert "no night" in one(call("report")[2])
    save(plan())
    assert "no night" in one(call("report")[2])


def test_report_is_of_the_newest_started_run_from_any_checkout(repo, tree, call, save, monkeypatch):
    linked = repo.parent / "linked"
    git(repo, "worktree", "add", "-q", "-b", "feat", str(linked))
    shutil.rmtree(tree)
    monkeypatch.chdir(repo)
    call("stop")
    assert save(plan())[0] == 0 and read(repo, f"{DAY}-2")["state"] == "planned"
    for place in (repo, linked):
        monkeypatch.chdir(place)
        code, out, _ = told(repo, call)
        assert code == 0 and "Night of 28 December 2026" in out
    assert not (home(repo) / f"{DAY}-2" / "report.md").exists()


# --- the line at session start -----------------------------------------------------------


@pytest.fixture
def line(repo, monkeypatch):
    def run(now=NOW, place=None):
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(place or repo))
        monkeypatch.setattr(autopilot_report.time, "time", lambda: now)
        return session_start.night_report()

    return run


def test_the_line_stays_until_the_report_was_read(repo, tree, call, line):
    finish_a(tree, call)
    call("stop")
    said = "firstwright: last night's autopilot run is over (1 finished, 3 not started). See the report with /firstwright:autopilot report."
    assert line() == line(place=tree) == said
    assert line(NOW + 7 * 24 * HOUR) == said and line(NOW + 7 * 24 * HOUR + 1) is None
    call("report")
    assert line() is None


def test_the_line_for_a_run_that_is_on_or_broke_off(repo, tree, line):
    seen(repo, NOW)
    assert line(NOW + 60) is None
    assert "last night's autopilot run seems to have broken off (1 not finished, 3 not started)." in line(NOW + HOUR)
    assert line(NOW + 8 * 24 * HOUR) is None


def test_without_runs_nothing_is_loaded(repo, line, monkeypatch):
    monkeypatch.setitem(sys.modules, "autopilot_report", None)  # an import would fail
    monkeypatch.setattr(autopilot_report.time, "time", lambda: NOW)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    assert session_start.night_report() is None and not (repo / ".firstwright").exists()


def test_session_start_shows_the_line_once_to_both(repo, tree, call, run_script):
    call("stop")
    change(repo, stopped=os.stat(folder(repo)).st_mtime)  # the hook is a process of its own, with the real clock
    start = {"hook_event_name": "SessionStart", "session_id": "s9", "source": "startup"}
    out = run_script("session_start.py", start).json
    for said in (out["systemMessage"], out["hookSpecificOutput"]["additionalContext"]):
        assert said.count("autopilot run is over") == 1
    (folder(repo) / "run.json").write_text("{")
    done = run_script("session_start.py", start)
    assert done.code == 0 and "error" not in done.json.get("systemMessage", "")
