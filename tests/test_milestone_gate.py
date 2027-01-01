"""test_gate.py: a milestone is closed only after the tester passed exactly this code."""

import json
import os
import subprocess
import sys
import time

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import gate_hook
import test_gate

TESTER = "firstwright:test-automator"
TRACKER = f'python3 "{SCRIPTS_DIR}/tracker_none.py"'


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(monkeypatch, sandbox):
    """A project on the branch `work`, with the milestone M1 and its ticket M1-1 in Markdown files."""
    for name in [n for n in os.environ if n.startswith(("CLAUDE", "XDG_", "GIT_", "FIRSTWRIGHT"))]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(sandbox.home))
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(PLUGIN_ROOT))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(sandbox.project))
    folder = sandbox.project
    git(folder, "init", "-q", "-b", "main")
    (folder / "app.py").write_text("one\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "start")
    git(folder, "switch", "-q", "-c", "work")
    monkeypatch.chdir(folder)
    tickets = {"tickets": [{"ref": "M1", "kind": "milestone", "title": "One", "milestone": "M1", "sort_order": 0},
                           {"ref": "M1-1", "title": "Slice", "milestone": "M1", "parent": "M1", "sort_order": 1}]}
    subprocess.run([sys.executable, str(SCRIPTS_DIR / "tracker_none.py"), "create", "-"], input=json.dumps(tickets), text=True, check=True, capture_output=True)
    (folder / "app.py").write_text("two\n")
    return folder


def helper(event, agent="t1", role=TESTER, **more):
    test_gate.record({"session_id": "s", "agent_id": agent, "agent_type": role, "cwd": os.getcwd(), **more}, event)


def tested(says="PASS", agent="t1", role=TESTER):
    helper("start", agent, role)
    helper("stop", agent, role, last_assistant_message=f"STATUS: done\nVERDICT: {says}\nCHECKS: all")


def asked(command, **more):
    return test_gate.refusal({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": os.getcwd(), **more})


CLOSE = f"{TRACKER} move M1 done"


def test_without_a_tester_the_milestone_stays_open(repo):
    said = asked(CLOSE)
    assert "M1 cannot move to done yet: no tester looked at this code" in said and TESTER in said
    assert f"{SCRIPTS_DIR.as_posix()}/test_gate.py" in said and "require_tester = no" in said


def test_a_pass_for_exactly_this_code_opens_it(repo):
    tested()
    assert asked(CLOSE) == "" == asked(CLOSE.replace("done", "in_review"))


@pytest.mark.parametrize("says", [
    "FAIL", "BLOCKED (no database)", "PASS | FAIL", "PASS with two open points", "PASS except Safari", "", "PASS, but the browser checks fail",
    "PASS, except Safari", "PASS; FAIL for the browser", "PASS - 2 checks FAIL", "PASS (browser BLOCKED)", "PASS (not tested: Safari)", "PASSED?", "PASS (2 failed)", "PASS, Safari untested", "PASS pending CI", "PASS (12/12 checks)",
])
def test_only_the_single_word_counts(repo, says):
    tested()
    tested(says, "t2")
    said = asked(CLOSE)
    assert "only the single word PASS counts" in said and ("repeat its verdict" in said) is says.startswith("PASS")


@pytest.mark.parametrize(("report", "said"), [
    ("VERDICT: PASS", "PASS"), ("**VERDICT: PASS**", "PASS"), ("**VERDICT:** PASS.", "PASS"), ("## VERDICT: `PASS`", "PASS"), ("VERDICT: PASS (12 checks)", "PASS (12 checks)"),
    ("STATUS: partial (browser left)\nVERDICT: PASS", "PARTIAL"), ("**STATUS:** partial\nVERDICT: PASS", "PARTIAL"), ("PASS", ""),
])
def test_what_the_report_says(report, said):
    assert test_gate.said(report) == said


def test_an_old_result_does_not_count(repo):
    tested()
    (repo / "app.py").write_text("three\n")
    assert "changed after the tester's last result" in asked(CLOSE)
    (repo / "app.py").write_text("two\n")
    assert asked(CLOSE) == ""


def test_a_commit_or_a_new_ticket_note_is_no_new_code(repo):
    tested()
    subprocess.run([sys.executable, str(SCRIPTS_DIR / "tracker_none.py"), "note", "M1", "x"], check=True, capture_output=True)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "work")
    assert asked(CLOSE) == ""


def test_the_tester_may_add_tests_but_code_that_changes_under_it_spoils_the_result(repo):
    helper("start")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text("x = 1\n")
    helper("stop", last_assistant_message="VERDICT: PASS")
    assert asked(CLOSE) == ""
    helper("start", "t2")
    (repo / "app.py").write_text("four\n")
    helper("stop", "t2", last_assistant_message="VERDICT: PASS")
    assert "changed while the last tester worked (app.py)" in asked(CLOSE)


def test_the_result_still_counts_after_the_merge_with_other_work(repo):
    tested()
    assert test_gate.main(["check", "M1"]) == 0
    git(repo, "add", "app.py")
    git(repo, "commit", "-q", "-m", "work")
    git(repo, "switch", "-q", "main")
    (repo / "other.py").write_text("somebody else\n")
    git(repo, "add", "other.py")
    git(repo, "commit", "-q", "-m", "other work")
    assert "app.py was tested but is different in the merge" in asked(CLOSE)  # not merged yet
    git(repo, "merge", "-q", "--squash", "work")
    git(repo, "commit", "-q", "-m", "M1")
    assert asked(CLOSE) == ""
    (repo / "app.py").write_text("changed on main\n")
    assert "app.py was tested but is different in the merge" in asked(CLOSE)


def test_a_fix_on_the_branch_after_the_check_needs_a_new_test(repo):
    tested()
    assert asked(CLOSE.replace("done", "in_review")) == ""
    (repo / "fix.py").write_text("fix\n")
    assert "changed after" in asked(CLOSE)


def commit(folder, *files):
    git(folder, "add", *(files or ["app.py"]))
    git(folder, "commit", "-q", "-m", "x")


@pytest.mark.parametrize("fix", ["app.py", "fix.py"])
@pytest.mark.parametrize("committed", [True, False])
def test_on_the_default_branch_a_later_fix_needs_a_new_test(repo, fix, committed):
    git(repo, "switch", "-q", "main")
    if committed:
        commit(repo)
    tested()
    assert asked(CLOSE.replace("done", "in_review")) == ""
    if not committed:
        commit(repo)
    assert asked(CLOSE) == ""  # a commit alone changes nothing
    (repo / fix).write_text("broken\n")
    assert "changed after" in asked(CLOSE)
    commit(repo, fix)
    assert "changed after" in asked(CLOSE)


def merge_with_other_work(repo):
    git(repo, "switch", "-q", "main")
    (repo / "other.py").write_text("somebody else\n")
    commit(repo, "other.py")
    git(repo, "merge", "-q", "--squash", "work")
    git(repo, "commit", "-q", "-m", "M1")


def test_a_fix_that_was_tested_again_counts_after_the_merge(repo):
    tested()
    assert asked(CLOSE.replace("done", "in_review")) == ""
    (repo / "fix.py").write_text("fix\n")
    tested("PASS", "t2")
    commit(repo, "app.py", "fix.py")
    merge_with_other_work(repo)
    assert asked(CLOSE) == ""


@pytest.mark.parametrize(("last", "why"), [("FAIL", "the last tester on that branch did not pass it"), (None, "the branch went on after the test (fix.py)")])
def test_a_fix_that_did_not_pass_is_found_after_the_merge(repo, last, why):
    tested()
    assert asked(CLOSE.replace("done", "in_review")) == ""
    (repo / "fix.py").write_text("fix\n")
    if last:
        tested(last, "t2")
    commit(repo, "app.py", "fix.py")
    merge_with_other_work(repo)
    assert why in asked(CLOSE)


@pytest.mark.parametrize("place", [["--detach"], ["-c", "later"]])
def test_after_the_merge_the_name_of_the_branch_does_not_matter(repo, place):
    tested()
    assert test_gate.main(["check", "M1"]) == 0
    commit(repo)
    merge_with_other_work(repo)
    git(repo, "switch", "-q", *place)
    assert asked(CLOSE) == ""


@pytest.mark.parametrize("drop_branch", [True, False])
def test_a_tested_file_that_nobody_committed_is_named(repo, drop_branch):
    (repo / "helper.py").write_text("used by app.py\n")
    tested()
    assert test_gate.main(["check", "M1"]) == 0
    commit(repo)
    (repo / "helper.py").unlink()
    merge_with_other_work(repo)
    if drop_branch:
        git(repo, "branch", "-q", "-D", "work")
    assert "helper.py was tested but is missing from the merge" in asked(CLOSE)


def test_a_file_that_was_deleted_after_the_test_is_found(repo):
    (repo / "used.py").write_text("x\n")
    commit(repo, "used.py")
    git(repo, "branch", "-q", "-f", "main", "work")  # used.py is older than the milestone
    tested()
    assert test_gate.main(["check", "M1"]) == 0
    commit(repo)
    later(repo, "rm", "used.py")
    merge_with_other_work(repo)
    assert "the branch went on after the test (used.py)" in asked(CLOSE)


def later(repo, *args):
    """A commit that is clearly younger than the test."""
    git(repo, *args)
    env = {**os.environ, "GIT_COMMITTER_DATE": f"{int(time.time()) + 60} +0000"}
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "later"], check=True, env=env, capture_output=True)


@pytest.mark.parametrize("how", ["rebase", "merge"])
def test_a_branch_that_first_took_in_the_other_work_is_fine(repo, how):
    git(repo, "stash", "-q")
    git(repo, "switch", "-q", "main")
    (repo / "other.py").write_text("somebody else\n")
    commit(repo, "other.py")
    git(repo, "switch", "-q", "work")
    git(repo, "stash", "pop", "-q")
    time.sleep(1.1)  # git counts in seconds
    tested()
    assert test_gate.main(["check", "M1"]) == 0
    commit(repo)
    git(repo, how, "-q", "main", *(["-m", "take in main"] if how == "merge" else []))
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", *(["--no-ff", "-m", "M1"] if how == "merge" else ["--ff-only"]), "work")
    assert asked(CLOSE) == ""
    git(repo, "switch", "-q", "work")
    (repo / "fix.py").write_text("late\n")
    later(repo, "add", "fix.py")
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", *(["--no-ff", "-m", "more"] if how == "merge" else ["--ff-only"]), "work")
    assert "the branch went on after the test (fix.py)" in asked(CLOSE)


@pytest.mark.parametrize("squash", [True, False])
def test_an_older_slice_that_no_tester_saw_is_found(repo, squash):
    git(repo, "switch", "-q", "-c", "slice", "main")
    (repo / "slice2.py").write_text("x\n")
    git(repo, "add", "slice2.py")
    old = {**os.environ, "GIT_COMMITTER_DATE": f"{int(time.time()) - 600} +0000"}
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "slice"], check=True, env=old, capture_output=True)
    git(repo, "switch", "-q", "work")
    tested()
    assert test_gate.main(["check", "M1"]) == 0
    commit(repo)
    git(repo, "merge", "-q", "-m", "slice", "slice")
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", *(["--squash"] if squash else ["--no-ff", "-m", "M1"]), "work")
    if squash:
        git(repo, "commit", "-q", "-m", "M1")
    assert "the branch went on after the test (slice2.py)" in asked(CLOSE)


def test_a_fail_after_main_was_taken_in_spoils_the_older_pass(repo):
    git(repo, "stash", "-q")
    git(repo, "switch", "-q", "main")
    (repo / "other.py").write_text("somebody else\n")
    commit(repo, "other.py")
    git(repo, "switch", "-q", "work")
    git(repo, "stash", "pop", "-q")
    time.sleep(1.1)
    tested()
    assert test_gate.main(["check", "M1"]) == 0
    commit(repo)
    git(repo, "merge", "-q", "-m", "take in main", "main")
    tested("FAIL", "t2")
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "M1", "work")
    (repo / "more.py").write_text("somebody else\n")
    commit(repo, "more.py")
    assert "the last tester on that branch did not pass it" in asked(CLOSE)


def test_without_a_branch_the_reason_is_named(repo):
    git(repo, "switch", "-q", "--detach")
    tested()
    assert test_gate.main(["check", "M1"]) == 0
    commit(repo)
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "switch", "-q", "main")
    (repo / "other.py").write_text("somebody else\n")
    commit(repo, "other.py")
    git(repo, "merge", "-q", "-m", "M1", head)
    assert "worked without a branch" in asked(CLOSE)


def test_the_pass_of_another_milestone_says_nothing_about_this_one(repo):
    tested()
    assert test_gate.main(["check", "M0"]) == 0
    commit(repo)
    merge_with_other_work(repo)
    git(repo, "switch", "-q", "-c", "next")
    (repo / "next.py").write_text("M1\n")
    commit(repo, "next.py")
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", "next")
    assert "changed after" in asked(CLOSE)


def test_a_project_without_a_commit_can_pass(repo):
    subprocess.run(["rm", "-rf", str(repo / ".git")], check=True)
    git(repo, "init", "-q", "-b", "main")
    assert "no tester" in asked(CLOSE)
    tested()
    assert asked(CLOSE) == ""


@pytest.mark.parametrize(("says", "opens"), [("PASS", True), ("FAIL", False)])
def test_when_git_is_too_slow_the_verdict_alone_counts(repo, monkeypatch, says, opens):
    def slow(folder):
        raise TimeoutError("it took too long")

    with monkeypatch.context() as broken:
        broken.setattr(test_gate, "code_now", slow)
        tested(says)
    assert (asked(CLOSE) == "") is opens


def test_a_fail_without_the_files_beats_an_older_pass(repo, monkeypatch):
    def slow(folder):
        raise TimeoutError("it took too long")

    tested()
    with monkeypatch.context() as broken:
        broken.setattr(test_gate, "code_now", slow)
        tested("FAIL", "t2")
    assert "the last tester says 'FAIL'" in asked(CLOSE)


def test_a_verdict_without_the_files_counts_only_for_this_commit_and_an_hour(repo, monkeypatch):
    def slow(folder):
        raise TimeoutError("it took too long")

    with monkeypatch.context() as broken:
        broken.setattr(test_gate, "code_now", slow)
        tested()
    assert asked(CLOSE) == ""
    with monkeypatch.context() as clock:
        later = time.time() + 3601
        clock.setattr(test_gate.time, "time", lambda: later)
        assert "changed after" in asked(CLOSE)
    commit(repo)
    assert "changed after" in asked(CLOSE)


def test_two_testers_that_stop_together_both_count(repo):
    for agent in ("t1", "t2", "t3", "t4"):
        helper("start", agent)
    code = "import json, sys, test_gate; test_gate.record(json.loads(sys.argv[1]), 'stop')"
    stops = [subprocess.Popen([sys.executable, "-c", code, json.dumps({"agent_id": a, "agent_type": TESTER, "cwd": str(repo), "last_assistant_message": "VERDICT: PASS"})],
                              cwd=repo, env={**os.environ, "PYTHONPATH": str(SCRIPTS_DIR)}) for a in ("t1", "t2", "t3", "t4")]
    assert [stop.wait(timeout=60) for stop in stops] == [0] * 4
    data = json.loads(test_gate._file(repo).read_text())
    assert len(data["results"]) == 4 and data["started"] == {}


def test_a_ticket_with_two_names_is_one_ticket(repo, monkeypatch, capsys):
    real = test_gate.tracker_sync._show
    monkeypatch.setattr(test_gate.tracker_sync, "_show", lambda script, ref: real(script, "M1" if ref == "FW-50" else ref))
    move = CLOSE.replace("M1", "FW-50")
    assert "skip M1 --reason" in asked(move)
    assert test_gate.main(["skip", "FW-50", "--reason", "a text"]) == 0
    assert asked(move) == "" == asked(CLOSE) and "M1 may go on" in capsys.readouterr().out


@pytest.mark.parametrize("command", [
    f"{TRACKER} move M1-1 done",  # a slice
    f"{TRACKER} move M1 in_progress",
    f"{TRACKER} show M1 && echo done",
    f'{TRACKER} note M1 "move it to done"',
    "mv a done", "git commit -m 'move M1 done'",
    f"{TRACKER} move M9 done",  # unknown: the tracker says so itself
])
def test_everything_else_goes_through(repo, command):
    assert asked(command) == ""


@pytest.mark.parametrize("command", [
    f"{TRACKER} move M1-1 done && {TRACKER} move M1 done", f"cd . ; {TRACKER} move M1 done --json", "mt move FW:M1 done", 'python3 "/x/tracker_mintask.py" move M1 done',
])
def test_the_move_is_found_in_every_form(repo, command):
    assert "M1 cannot move" in asked(command)


@pytest.mark.parametrize("command", ["sed -i '' 's/in_progress/done/' .firstwright/tickets/M1.md", "perl -pi -e 's/todo/done/' ./.firstwright/tickets/M1.md"])
def test_a_command_that_edits_the_ticket_file_is_a_move_too(repo, command):
    assert "M1 cannot move to done" in asked(command)
    assert asked("grep done .firstwright/tickets/M1.md") == "" == asked("sed -n '/done/p' .firstwright/tickets/M1.md")


def test_an_edit_of_the_ticket_file_is_a_move_too(repo):
    path = repo / ".firstwright" / "tickets" / "M1.md"
    text = path.read_text()
    milestone, slices = text.index("- Status: todo"), text.rindex("- Status: todo")
    assert milestone < slices

    def edit(tool, **given):
        return test_gate.refusal({"tool_name": tool, "tool_input": {"file_path": str(path), **given}, "cwd": str(repo)})

    closed = text.replace("- Status: todo", "- Status: done", 1)
    only_slice = text[:slices] + "- Status: done" + text[slices + len("- Status: todo"):]
    assert "M1 cannot move to done" in edit("Write", content=closed)
    assert "M1 cannot move to done" in edit("Edit", old_string="- Status: todo", new_string="- Status: done", replace_all=True)
    assert "M1 cannot move to done" in edit("MultiEdit", edits=[{"old_string": "- Status: todo", "new_string": "- Status: done"}])
    assert edit("Write", content=only_slice) == "" == edit("Edit", old_string="Slice", new_string="Slice, done")
    assert edit("Write", content="not a ticket file, done") == ""
    tested()
    assert edit("Write", content=closed) == ""


def test_the_user_can_skip_it_and_the_ticket_says_so(repo, capsys):
    assert test_gate.main(["check", "M1"]) == 1
    assert test_gate.main(["skip", "M1", "--reason", " "]) == 2
    assert test_gate.main(["skip", "M1", "--reason", "only a text changed"]) == 0
    assert asked(CLOSE) == ""
    assert "Goes on without a tester's result, as the user decided: only a text changed" in (repo / ".firstwright" / "tickets" / "M1.md").read_text()
    capsys.readouterr()
    assert test_gate.main(["check", "M1"]) == 0 and "skipped" in capsys.readouterr().out


def test_it_can_be_switched_off(repo, sandbox):
    (repo / ".firstwright" / "firstwright.conf").write_text("[workflow]\nrequire_tester = no\n")
    assert asked(CLOSE) == ""


def test_helpers_and_other_tools_are_none_of_its_business(repo):
    assert asked(CLOSE, agent_id="a1") == ""
    assert test_gate.refusal({"tool_name": "Edit", "tool_input": {"file_path": "x"}}) == ""
    tested(role="firstwright:surgeon-reviewer")
    assert "no tester" in asked(CLOSE)


def test_the_real_hooks_from_start_to_done(repo, run_script):
    def hook(script, **payload):
        return run_script(script, {"session_id": "s", "cwd": str(repo), **payload})

    event = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": CLOSE}}
    first = hook("gate_hook.py", **event).json["hookSpecificOutput"]
    assert first["permissionDecision"] == "deny" and "no tester" in first["permissionDecisionReason"]
    hook("subagent_start.py", hook_event_name="SubagentStart", agent_id="t1", agent_type=TESTER)
    hook("subagent_stop.py", hook_event_name="SubagentStop", agent_id="t1", agent_type=TESTER, last_assistant_message="VERDICT: PASS")
    assert hook("gate_hook.py", **event).stdout == ""


def test_other_commands_never_load_the_gate(run_script, monkeypatch):
    monkeypatch.setitem(sys.modules, "test_gate", None)  # an import would raise, and the hook would hide that
    for raw in (b'{"tool_input": {"command": "ls"}}', b"", b"\xff", b'{"tool_input": {"command": "echo done"}}'):
        monkeypatch.setattr(sys, "stdin", type("In", (), {"buffer": type("B", (), {"read": staticmethod(lambda raw=raw: raw)})}))
        assert gate_hook.main() == 0
    assert run_script("gate_hook.py", stdin="move done {broken").code == 0


def test_the_project_gets_no_file(repo, sandbox):
    before = sorted(path for path in repo.rglob("*") if ".git/" not in path.as_posix())
    tested()
    assert test_gate.main(["check", "M1"]) == 0
    assert sorted(path for path in repo.rglob("*") if ".git/" not in path.as_posix()) == before
    assert test_gate._file(repo).is_relative_to(sandbox.home) and not test_gate._file(repo).is_relative_to(repo)
