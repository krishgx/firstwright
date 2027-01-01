"""How a ticket ends at night: `finish` only with proof, `park` without losing work, and the reviews that the hooks record."""
# ruff: noqa: F811 - the fixtures come from test_autopilot.py

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import SCRIPTS_DIR
from test_autopilot import (  # noqa: F401
    DAY,
    FAIL,
    PASS,
    branches,
    call,
    change,
    commit,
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

sys.path.insert(0, str(SCRIPTS_DIR))

import autopilot
import autopilot_finish
import autopilot_run
import night_reviews
import night_session

BRANCH = f"night/{DAY}"
SURGEON, SECURITY, TESTER = "firstwright:surgeon-reviewer", "firstwright:security-reviewer", "firstwright:test-automator"


@pytest.fixture
def proof(monkeypatch):
    """What the comparison of tests and packages finds; nothing unless a test says so."""
    found = {"weakened": [], "added": []}
    monkeypatch.setattr(autopilot_finish.night_proof, "weakened", lambda folder, old, new, may_change, checks: found["weakened"])
    monkeypatch.setattr(autopilot_finish.night_packages, "added_packages", lambda folder, old, new: found["added"])
    monkeypatch.setattr(autopilot_finish.night_packages, "unapproved", lambda names, approved: [n for n in names if n not in approved])
    return found


def current(repo, ref):
    """Makes this ticket the current one, as `next` does."""
    tickets = [{**t, "state": "waiting"} if t["state"] == "building" else t for t in read(repo)["tickets"]]
    change(repo, tickets=[{**t, "state": "building", "started": time.time()} if t["ref"] == ref else t for t in tickets])


@pytest.fixture
def begin(repo, save, call, monkeypatch, proof):
    """Starts a night with these tickets, goes into its worktree and begins the first ticket."""

    def run(*tickets, tester="no", **changes):
        conf = Path.home() / ".config" / "firstwright" / "firstwright.conf"  # most tests here are about other reasons
        conf.parent.mkdir(parents=True, exist_ok=True)
        conf.write_text(f"[workflow]\nrequire_tester = {tester}\n")
        (repo / ".gitignore").write_text("*.log\n")
        (repo / "old.txt").write_text("old\n")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "more")
        assert save(plan(*tickets, **changes))[0] == 0
        call("check")
        change(repo, state="running", session="s1", ends=time.time() + 8 * 3600)
        current(repo, read(repo)["order"][0])
        monkeypatch.chdir(night(repo))
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))  # as the helper hooks get it
        return night(repo)

    return run


@pytest.fixture
def tree(begin):
    return begin(ticket("M1-1"), ticket("M1-2"))


def helper(event, agent="a1", role=SURGEON, session="s1", **more):
    night_reviews.record({"session_id": session, "agent_id": agent, "agent_type": role, **more}, event)


def review(says="SHIP", agent="a1", role=SURGEON):
    helper("start", agent, role)
    helper("stop", agent, role, last_assistant_message=f"Looks fine.\nVERDICT: {says}\nThat is all.")


def work(tree, text="new\n"):
    (tree / "new.txt").write_text(text)


def one(text):
    """The only error."""
    assert text.startswith("error: ") and len(text.splitlines()) == 1, text
    return text


def ticket_of(repo, ref):
    return next(t for t in read(repo)["tickets"] if t["ref"] == ref)


def files(folder, commit):
    return git(folder, "ls-tree", "-r", "--name-only", commit).splitlines()


# --- the exact state ---------------------------------------------------------------


def test_the_state_has_every_file_but_ignored_ones_and_leaves_the_index(tree):
    work(tree)
    (tree / "start.txt").write_text("changed")
    (tree / "old.txt").unlink()
    (tree / "x.log").write_text("x")
    before = git(tree, "status", "--porcelain")
    state = autopilot_run.tree_now(tree)
    assert files(tree, state) == [".gitignore", "new.txt", "start.txt"]
    assert git(tree, "show", f"{state}:start.txt") == "changed"
    assert git(tree, "status", "--porcelain") == before and "?? new.txt" in before


def test_the_state_of_a_missing_worktree_is_not_that_of_the_checkout_around_it(repo):
    night(repo).mkdir(parents=True)
    with pytest.raises(autopilot.Refused, match="missing"):
        autopilot_run.tree_now(night(repo))


# --- reviews -----------------------------------------------------------------------


@pytest.mark.parametrize(("report", "said"), [
    ("VERDICT: SHIP", "SHIP"),
    ("**VERDICT: SHIP**", "SHIP"),
    ("## VERDICT:** `SHIP`", "SHIP"),
    ("**VERDICT:** SHIP WITH FIXES (tiers: x)", "SHIP WITH FIXES (tiers: x)"),
    ("VERDICT: DO NOT SHIP\ntext\nVERDICT: SHIP WITH FIXES (tiers: Must-fix)\nmore", "SHIP WITH FIXES (tiers: Must-fix)"),
    ("The VERDICT: SHIP is near", ""),
    ("", ""),
    (None, ""),
])
def test_the_verdict_is_the_last_line_that_starts_with_it(report, said):
    assert night_reviews.verdict(report) == said


def test_the_hooks_record_a_review_of_the_night(repo, tree, run_script):
    work(tree)
    payload = {"session_id": "s1", "agent_id": "a1", "agent_type": SURGEON, "cwd": str(tree)}
    assert run_script("subagent_start.py", {**payload, "hook_event_name": "SubagentStart"}).code == 0
    done = run_script("subagent_stop.py", {**payload, "hook_event_name": "SubagentStop", "last_assistant_message": "VERDICT: SHIP"})
    assert (done.code, done.stdout) == (0, "")
    start, stop = map(json.loads, (home(repo) / DAY / "reviews.jsonl").read_text().splitlines())
    state = autopilot_run.tree_now(tree)
    assert (start["event"], start["agent"], start["role"], start["tree"]) == ("start", "a1", "surgeon-reviewer", state)
    assert (stop["event"], stop["agent"], stop["verdict"], stop["tree"]) == ("stop", "a1", "SHIP", state)


@pytest.mark.parametrize("case", ["other session", "other role", "stopped run", "no session"])
def test_only_reviewers_of_the_running_night_are_recorded(repo, tree, case):
    if case == "stopped run":
        change(repo, state="stopped")
    payload = {"agent_id": "a1", "agent_type": SURGEON, "session_id": "s1"}
    payload.update({"other session": {"session_id": "s2"}, "other role": {"agent_type": "firstwright:fullstack-developer"}}.get(case, {}))
    if case == "no session":
        del payload["session_id"]
    night_reviews.record(payload, "start")
    assert not (home(repo) / DAY / "reviews.jsonl").exists()


def test_without_runs_the_hooks_ask_git_nothing(repo, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setattr(night_reviews.fwlib, "handoff_place", lambda _: pytest.fail("asked git"))
    helper("start")
    assert not (repo / ".firstwright").exists()


def test_a_broken_run_never_breaks_the_hook(repo, tree):
    (home(repo) / DAY / "run.json").write_text("{")
    helper("start")
    helper("stop", last_assistant_message="VERDICT: SHIP")
    assert not (home(repo) / DAY / "reviews.jsonl").exists()


# --- finish ------------------------------------------------------------------------


def test_finish_commits_exactly_the_reviewed_state(repo, tree, call):
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    (repo / "mine.txt").write_text("the user's own work")
    main = git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain")
    base = git(tree, "rev-parse", "HEAD")
    work(tree)
    (tree / "old.txt").unlink()
    (tree / "x.log").write_text("ignored")
    review()
    code, out, err = call("finish", "M1-1")
    assert (code, err) == (0, ""), err
    done = ticket_of(repo, "M1-1")
    assert done["state"] == "finished" and done["commit"] == git(tree, "rev-parse", BRANCH) and done["commit"][:10] in out
    assert [(r["command"], r["exit"]) for r in done["results"]] == [(PASS, 0)] and done["time"] > 0
    assert git(tree, "log", "-1", "--format=%P %s") == f"{base} M1-1: Title of M1-1"
    assert files(tree, "HEAD") == [".gitignore", "new.txt", "start.txt"]
    assert git(tree, "status", "--porcelain") == "" and git(tree, "branch", "--show-current") == BRANCH
    assert (git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain")) == main

    current(repo, "M1-2")
    work(tree, "second\n")
    review(agent="a2")
    assert call("finish", "M1-2", "--message", "Better words")[0] == 0
    assert git(tree, "log", "--format=%s", f"{base}..").splitlines() == ["Better words", "M1-1: Title of M1-1"]


def test_an_ended_or_unknown_ticket_and_a_run_that_is_not_running_are_refused(repo, tree, call):
    assert "not a ticket" in one(call("finish", "M9")[2])
    work(tree)
    review()
    for command in (("finish", "M1-2"), ("park", "M1-2", "--question", "x")):
        assert "That is M1-1" in one(call(*command)[2])
    call("finish", "M1-1")
    assert "`next` begins one" in one(call("finish", "M1-2")[2])
    current(repo, "M1-2")
    call("park", "M1-2", "--question", "Why?")
    for command in (("finish",), ("park", "--question", "x")):
        assert "already finished" in one(call(command[0], "M1-1", *command[1:])[2])
        assert "already parked" in one(call(command[0], "M1-2", *command[1:])[2])
    change(repo, state="stopped")
    assert "is stopped" in one(call("finish", "M1-1")[2])


def edit_during_review(tree):
    work(tree, "before\n")
    helper("start", "a2")
    work(tree)
    helper("stop", "a2", last_assistant_message="VERDICT: SHIP")


def drop_reviews(tree):
    (tree.parents[2] / ".firstwright" / "autopilot" / DAY / "reviews.jsonl").unlink()


WRONG = {
    "another folder": (lambda tree, proof: os.chdir(tree.parents[2]), "enter "),
    "commit by hand": (lambda tree, proof: git(tree, "commit", "-q", "--allow-empty", "-m", "x"), "last finished commit"),
    "another branch": (lambda tree, proof: git(tree, "switch", "-q", "-c", "other"), "is not on the branch"),
    "no changes": (lambda tree, proof: (tree / "new.txt").unlink(), "no changes"),
    "weaker test": (lambda tree, proof: proof["weakened"].append("tests/test_a.py was changed"), "tests/test_a.py was changed"),
    "no review": (lambda tree, proof: drop_reviews(tree), "there is no review"),
    "review not ended": (lambda tree, proof: helper("start"), "there is no review"),
    "with fixes": (lambda tree, proof: review("SHIP WITH FIXES (tiers: Must-fix)", "a2"), "'SHIP WITH FIXES (tiers: Must-fix)'"),
    "do not ship": (lambda tree, proof: review("DO NOT SHIP", "a2"), "'DO NOT SHIP'"),
    "second stop": (lambda tree, proof: helper("stop", last_assistant_message="VERDICT: DO NOT SHIP"), "'DO NOT SHIP'"),
    "no verdict": (lambda tree, proof: helper("stop", last_assistant_message="I am done"), "no line that starts with"),
    "changed after review": (lambda tree, proof: work(tree, "later\n"), "changed during or after"),
    "changed during review": (lambda tree, proof: (drop_reviews(tree), edit_during_review(tree)), "changed during or after"),
    "security says no": (lambda tree, proof: review("PASS WITH FIXES", "a2", SECURITY), "'PASS WITH FIXES'"),
    "package without security": (lambda tree, proof: proof["added"].append("left-pad"), f"no review of this ticket by {SECURITY}"),
}


@pytest.mark.parametrize("name", WRONG)
def test_finish_is_refused_with_the_reason(repo, begin, call, proof, name):
    tree = begin(ticket("M1-1"), packages=["left-pad"])
    spoil, said = WRONG[name]
    work(tree)
    review()
    spoil(tree, proof)
    before, tips = read(repo), git(repo, "for-each-ref")
    code, out, err = call("finish", "M1-1")
    assert code == 1 and said in one(err) and "running:" not in out
    assert read(repo) == before and git(repo, "for-each-ref") == tips


def test_the_last_ticket_and_a_marked_one_need_the_tester(repo, begin, call):
    tree = begin(ticket("a"), ticket("b", needs_tester=True), ticket("c"), tester="yes")
    for ref, needed in (("a", False), ("b", True), ("c", True)):
        current(repo, ref)
        work(tree, ref)
        review()
        if needed:
            assert f"no review of this ticket by {TESTER}" in one(call("finish", ref)[2])
            review("FAIL", "t1", TESTER)
            assert "'FAIL'" in one(call("finish", ref)[2])
            review("PASS", "t2", TESTER)
        assert call("finish", ref)[0] == 0, ref


@pytest.mark.parametrize(("marked", "done"), [(False, 0), (True, 1)])
def test_a_tester_that_cannot_test_holds_up_only_a_marked_ticket(begin, call, marked, done):
    tree = begin(ticket("a", needs_tester=marked), tester="yes")
    work(tree)
    review()
    review("BLOCKED (no browser)", "t1", TESTER)
    assert call("finish", "a")[0] == done


@pytest.mark.parametrize("order", [("FAIL", "BLOCKED (no browser)"), ("BLOCKED (no browser)", "FAIL")])
def test_a_blocked_tester_never_hides_what_another_found(begin, call, order):
    tree = begin(ticket("a"), tester="yes")
    work(tree)
    review()
    for number, says in enumerate(order):
        review(says, f"t{number}", TESTER)
    assert TESTER in one(call("finish", "a")[2])


def test_a_tester_that_saw_other_files_does_not_count(begin, call):
    tree = begin(ticket("a"), tester="yes")
    work(tree)
    review("PASS", "t1", TESTER)
    work(tree, "later\n")
    review()
    assert f"changed during or after the last review by {TESTER}" in one(call("finish", "a")[2])


def test_a_package_needs_approval_and_a_security_review(begin, call, proof):
    tree = begin(ticket("M1-1"), packages=["left-pad"])
    proof["added"] = ["evil", "left-pad"]
    work(tree)
    review()
    review("PASS", "a2", SECURITY)
    said = one(call("finish", "M1-1")[2])
    assert "evil" in said and "left-pad" not in said
    proof["added"] = ["left-pad"]
    assert call("finish", "M1-1")[0] == 0


def test_a_needed_ticket_comes_first(repo, begin, call):
    tree = begin(ticket("a"), ticket("b", needs=["a"]))
    current(repo, "b")
    work(tree)
    review()
    assert "b needs a" in one(call("finish", "b")[2])


def test_every_reason_comes_at_once(repo, begin, call, proof):
    tree = begin(ticket("a"), ticket("b", needs=["a"]))
    current(repo, "b")
    work(tree)
    proof.update(weakened=["ci.yml was changed"], added=["evil"])
    err = call("finish", "b")[2]
    for part in ("b needs a", "ci.yml", "evil", SURGEON, SECURITY):
        assert part in err
    assert len(err.splitlines()) == 5


def test_a_newer_review_of_the_same_state_counts(tree, call):
    work(tree)
    review("DO NOT SHIP")
    review("SHIP", "a2")
    assert call("finish", "M1-1")[0] == 0


def test_a_review_of_the_ticket_before_is_none_of_this_one(repo, tree, call):
    work(tree)
    review()
    call("finish", "M1-1")
    current(repo, "M1-2")
    work(tree, "second\n")
    assert "there is no review" in one(call("finish", "M1-2")[2])


def test_done_is_false_when_a_check_fails(repo, begin, call):
    tree = begin(ticket("M1-1"), checks=[FAIL, PASS])
    work(tree)
    review()
    code, out, err = call("finish", "M1-1")
    assert code == 1 and "checks fail" in one(err) and "line 49" in out and "passed: " in out
    kept = ticket_of(repo, "M1-1")
    assert kept["state"] == "building" and git(tree, "rev-parse", "HEAD") == read(repo)["base"]
    assert kept["failed"] == [{"tree": autopilot_run.tree_now(tree), "checks": [FAIL]}]
    call("finish", "M1-1")
    assert len(ticket_of(repo, "M1-1")["failed"]) == 2


def test_a_check_that_changes_a_file_is_refused_with_its_name(repo, begin, call):
    writes = "import os; os.path.exists('new.txt') and open('start.txt', 'w').write('formatted')"
    tree = begin(ticket("M1-1"), checks=[f'"{sys.executable}" -c "{writes}"'])
    work(tree)
    review()
    said = one(call("finish", "M1-1")[2])
    assert "start.txt" in said and "new.txt" not in said and ticket_of(repo, "M1-1")["state"] == "building"


def test_a_stop_during_the_checks_counts(repo, tree, call, monkeypatch):
    def stopped(*_):
        change(repo, state="stopped", reason="enough")
        return []

    monkeypatch.setattr(autopilot_finish, "run_checks", stopped)
    work(tree)
    review()
    assert "is stopped" in one(call("finish", "M1-1")[2])
    assert read(repo)["reason"] == "enough" and git(tree, "rev-parse", "HEAD") == read(repo)["base"]


@pytest.mark.parametrize("next_command", ["finish", "park"])
def test_a_finish_that_died_before_the_branch_moved_is_completed(repo, tree, call, monkeypatch, next_command):
    def die(*_):
        raise KeyboardInterrupt

    work(tree)
    review()
    with monkeypatch.context() as broken:
        broken.setattr(autopilot_finish, "move", die)
        with pytest.raises(KeyboardInterrupt):
            call("finish", "M1-1")
    first = ticket_of(repo, "M1-1")["commit"]
    assert git(tree, "rev-parse", "HEAD") == read(repo)["base"] != first
    current(repo, "M1-2")
    work(tree, "second\n")
    review(agent="a2")
    code, out, _ = call(next_command, "M1-2", *(["--question", "Why?"] if next_command == "park" else []))
    assert code == 0 and "completed" in out and git(tree, "status", "--porcelain") == ""
    if next_command == "finish":
        assert git(tree, "rev-parse", "HEAD^") == first
    else:
        assert git(tree, "rev-parse", "HEAD") == first == git(tree, "rev-parse", f"{BRANCH}-parked-M1-2^")


# --- park --------------------------------------------------------------------------


def test_park_keeps_all_work_on_a_branch_and_cleans_the_worktree(repo, tree, call):
    (repo / "mine.txt").write_text("the user's own work")
    main = git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain")
    base = git(tree, "rev-parse", "HEAD")
    (tree / "sub").mkdir()
    (tree / "sub" / "deep.txt").write_text("deep")
    (tree / "start.txt").write_text("changed")
    (tree / "old.txt").unlink()
    (tree / "x.log").write_text("ignored")
    work(tree)
    git(tree, "add", "new.txt")
    code, out, err = call("park", "M1-1", "--question", "Blue or red?")
    branch = f"{BRANCH}-parked-M1-1"
    assert (code, err) == (0, "") and branch in out and "note" not in out
    parked = ticket_of(repo, "M1-1")
    assert (parked["state"], parked["question"], parked["branch"]) == ("parked", "Blue or red?", branch) and parked["time"] > 0
    assert git(tree, "rev-parse", f"{branch}^") == base == git(tree, "rev-parse", BRANCH)
    assert files(tree, branch) == [".gitignore", "new.txt", "start.txt", "sub/deep.txt"] and git(tree, "show", f"{branch}:start.txt") == "changed"
    assert git(tree, "status", "--porcelain") == "" and git(tree, "branch", "--show-current") == BRANCH
    assert (tree / "x.log").exists() and (tree / "old.txt").exists() and not (tree / "sub").exists()
    assert (git(repo, "rev-parse", "HEAD"), git(repo, "status", "--porcelain")) == main
    assert ticket_of(repo, "M1-2")["state"] == "waiting"


def test_park_without_changes_makes_no_branch(repo, tree, call):
    before = branches(repo)
    assert "no branch" in call("park", "M1-1", "--question", "Why?")[1]
    assert branches(repo) == before and ticket_of(repo, "M1-1")["branch"] is None


def test_everything_that_waits_for_a_parked_ticket_is_parked_too(repo, begin, call):
    tree = begin(ticket("a"), ticket("b"), ticket("c", needs=["b"]), ticket("d", needs=["c", "a"]), ticket("e", needs=["a"]))
    work(tree)
    review()
    assert call("finish", "a")[0] == 0
    current(repo, "b")
    out =call("park", "b", "--question", "Why?")[1]
    assert {t["ref"]: (t["state"], t.get("waits_for")) for t in read(repo)["tickets"]} == {
        "a": ("finished", None), "b": ("parked", None), "c": ("parked", "b"), "d": ("parked", "b"), "e": ("waiting", None),
    }
    assert "parked too: c" in out and "parked too: d" in out
    shown = call("show")[1]
    for part in ("Title of a (finished, commit ", "Title of b (parked: Why?)", "Title of d (parked, waits for b)", "Title of e (waiting)"):
        assert part in shown


def test_a_taken_branch_name_gets_a_number(repo, tree, call):
    git(repo, "branch", f"{BRANCH}-parked-M1-1")
    work(tree)
    call("park", "M1-1", "--question", "Why?")
    assert ticket_of(repo, "M1-1")["branch"] == f"{BRANCH}-parked-M1-1-2"
    assert git(repo, "rev-parse", f"{BRANCH}-parked-M1-1") == read(repo)["base"]


@pytest.mark.parametrize("ref", ["a..b", "a.", "a.lock"])
def test_a_ref_that_git_takes_for_no_branch_name_can_be_parked(repo, begin, call, ref):
    work(begin(ticket(ref)))
    assert call("park", ref, "--question", "Why?")[0] == 0
    assert ticket_of(repo, ref)["branch"] in branches(repo)


def test_commits_by_hand_stay_on_the_parked_branch(repo, tree, call):
    by_hand = commit(tree, "hand.txt")
    work(tree)
    assert call("park", "M1-1", "--question", "Why?")[0] == 0
    assert git(tree, "rev-parse", f"{BRANCH}-parked-M1-1^") == by_hand
    assert git(tree, "rev-parse", "HEAD") == read(repo)["base"] and git(tree, "status", "--porcelain") == ""


def test_park_removes_nothing_when_the_work_cannot_be_saved(repo, tree, call, monkeypatch):
    real = autopilot_finish.git

    def full(folder, *args, **more):
        if args[0] == "commit-tree":
            raise autopilot.Refused("disk full")
        return real(folder, *args, **more)

    monkeypatch.setattr(autopilot_finish, "git", full)
    work(tree)
    assert "disk full" in one(call("park", "M1-1", "--question", "Why?")[2])
    assert (tree / "new.txt").exists() and ticket_of(repo, "M1-1")["state"] == "building"


def test_park_removes_nothing_while_something_still_writes(repo, tree, call, monkeypatch):
    real = autopilot_finish.save_work

    def slow(*args):
        name = real(*args)
        work(tree, "written meanwhile\n")
        return name

    monkeypatch.setattr(autopilot_finish, "save_work", slow)
    work(tree)
    assert "still writes" in one(call("park", "M1-1", "--question", "Why?")[2])
    assert (tree / "new.txt").read_text() == "written meanwhile\n" and ticket_of(repo, "M1-1")["state"] == "building"


@pytest.mark.parametrize("cleaned", [True, False])
def test_a_park_that_died_can_be_repeated(repo, tree, call, monkeypatch, cleaned):
    def die(*_):
        raise KeyboardInterrupt

    work(tree)
    with monkeypatch.context() as broken:
        if cleaned:
            broken.setattr(autopilot_run.Project, "store", die)
        else:
            broken.setattr(autopilot_finish, "keep_ignored", die)
        with pytest.raises(KeyboardInterrupt):
            call("park", "M1-1", "--question", "Why?")
    assert (tree / "new.txt").exists() != cleaned
    assert call("park", "M1-1", "--question", "Why?")[0] == 0
    assert [b for b in branches(repo) if "parked" in b] == [f"{BRANCH}-parked-M1-1"] == [ticket_of(repo, "M1-1")["branch"]]
    assert not (tree / "new.txt").exists()


def test_files_that_only_the_parked_work_ignored_stay_and_are_named(tree, call):
    (tree / ".gitignore").write_text("*.log\n*.tmp\n")
    (tree / "x.tmp").write_text("x")
    out = call("park", "M1-1", "--question", "Why?")[1]
    assert "note: " in out and "x.tmp" in out and (tree / "x.tmp").exists()


@pytest.mark.parametrize(("spoil", "said"), [
    (lambda tree: os.chdir(tree.parents[2]), "enter "),
    (lambda tree: git(tree, "switch", "-q", "-c", "other"), "is not on the branch"),
])
def test_park_works_only_in_the_night_worktree(tree, call, spoil, said):
    work(tree)
    spoil(tree)
    assert said in one(call("park", "M1-1", "--question", "Why?")[2])
    assert (tree / "new.txt").exists()


def hide(tree, name="lib/new.py", text="x = 1\n"):
    """A new file under an ignore rule of the project."""
    exclude = tree.parents[2] / ".git" / "info" / "exclude"
    exclude.write_text("lib/\nnode_modules/\n")
    (tree / name).parent.mkdir(parents=True, exist_ok=True)
    (tree / name).write_text(text)


def test_finish_refuses_new_code_that_git_ignores(repo, tree, call):
    hide(tree, "lib/old.py")
    change(repo, ignored=["lib/old.py"])
    hide(tree, "node_modules/a/index.js")
    hide(tree, "lib/notes.txt")
    work(tree)
    review()
    hide(tree)
    said = one(call("finish", "M1-1")[2])
    assert "lib/new.py" in said and ".gitignore" in said and "ename" in said
    for other in ("old.py", "index.js", "notes.txt"):
        assert other not in said
    (tree / "lib" / "new.py").unlink()
    assert call("finish", "M1-1")[0] == 0


def test_only_ignored_code_is_not_called_no_changes_alone(tree, call):
    hide(tree)
    assert "lib/new.py" in call("finish", "M1-1")[2]


@pytest.mark.parametrize("more", [True, False])
def test_park_keeps_new_code_that_git_ignores_out_of_git(repo, tree, call, more):
    """It can be a secret, such as local settings, so it never gets into a commit."""
    hide(tree, "lib/old.py")
    change(repo, ignored=["lib/old.py"])
    hide(tree, "lib/a/[new].py")
    if more:
        work(tree)
    code, out, _ = call("park", "M1-1", "--question", "Why?")
    parked = ticket_of(repo, "M1-1")
    kept = repo / ".firstwright" / "autopilot" / read(repo)["id"] / "ignored" / "M1-1"
    assert code == 0 and parked["kept"] == ["lib/a/[new].py"] and str(kept) in out
    assert (kept / "lib" / "a" / "[new].py").read_text() == "x = 1\n" and not (kept / "lib" / "old.py").exists()
    assert bool(parked["branch"]) == more and "lib/" not in str(files(tree, parked["branch"]) if more else "")
    assert not (tree / "lib" / "a" / "[new].py").exists() and (tree / "lib" / "old.py").exists()  # else the next ticket could not finish


def test_a_virtual_environment_is_no_code_of_the_ticket(tree, call):
    hide(tree, "lib/env/pyvenv.cfg")
    for name in ("lib/env/bin/tool.py", "lib/deps/a.ex", "lib/x/site-packages/a.py"):
        hide(tree, name)
    work(tree)
    review()
    assert call("finish", "M1-1")[0] == 0


def test_a_security_no_counts_until_a_yes_for_these_files(tree, call):
    work(tree)
    review("BLOCK", "a1", SECURITY)
    work(tree, "fixed\n")
    review(agent="a2")
    assert SECURITY in one(call("finish", "M1-1")[2])
    review("PASS", "a3", SECURITY)
    assert call("finish", "M1-1")[0] == 0


def test_the_refusal_about_tests_says_what_to_do_and_gets_the_checks(repo, tree, call, monkeypatch):
    seen = []
    monkeypatch.setattr(autopilot_finish.night_proof, "weakened", lambda *given: seen.append(given[4]) or ["tests/test_a.py: changed"])
    work(tree)
    review()
    assert "Undo that, or park the ticket" in one(call("finish", "M1-1")[2])
    assert seen == [read(repo)["checks"]]


def test_a_stop_while_park_works_stays(repo, tree, call, monkeypatch):
    real = autopilot_finish.save_work
    monkeypatch.setattr(autopilot_finish, "save_work", lambda *given: change(repo, state="stopped", reason="enough") or real(*given))
    work(tree)
    assert call("park", "M1-1", "--question", "Why?")[0] == 0
    assert (read(repo)["state"], read(repo)["reason"], ticket_of(repo, "M1-1")["state"]) == ("stopped", "enough", "parked")


def test_park_needs_a_question(tree, call):
    assert "question is empty" in one(call("park", "M1-1", "--question", " ")[2])


# --- with the real comparison ------------------------------------------------------


def test_the_command_line_with_the_real_comparison(repo, save, call, monkeypatch):
    (repo / "tests").mkdir()
    (repo / "tests" / "test_a.py").write_text("def test_a():\n    assert 1 == 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "a test")
    save(plan(ticket("M1-1"), ticket("M1-2")))
    call("check")
    change(repo, state="running", session="s1", ends=time.time() + 8 * 3600)
    current(repo, "M1-1")
    tree = night(repo)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    night_session.saw(autopilot_run.Project(repo), read(repo), "s1")  # as the night hook does

    def cli(*args):
        return subprocess.run([sys.executable, str(SCRIPTS_DIR / "autopilot.py"), *args], cwd=tree, capture_output=True, text=True, encoding="utf-8", check=False)

    (tree / "tests" / "test_a.py").write_text("def test_a():\n    pass\n")
    (tree / "package.json").write_text('{"dependencies": {"left-pad": "1.0.0"}}')
    review()
    refused = cli("finish", "M1-1")
    assert refused.returncode == 1 and "tests/test_a.py" in refused.stderr and "left-pad" in refused.stderr and SECURITY in refused.stderr
    assert cli("park", "M1-1", "--question", "May the test change?").returncode == 0
    current(repo, "M1-2")
    work(tree)
    review(agent="a2")
    review("PASS", "t1", TESTER)
    done = cli("finish", "M1-2", "--summary", "It is better")
    assert done.returncode == 0, done.stderr
    assert git(tree, "status", "--porcelain") == "" and git(tree, "log", "-1", "--format=%s") == "M1-2: Title of M1-2"
