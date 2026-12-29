"""The evening planner: what a plan must hold, where the run is kept, and the checks in the night worktree."""

import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import autopilot
import autopilot_run
import night_session

DAY = "2026-12-28"
PASS = f'"{sys.executable}" -c "print(1)"'
FAIL = f'"{sys.executable}" -c "[print(\'line\', n) for n in range(50)]; raise SystemExit(3)"'


def git(folder, *args):
    done = subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, text=True, encoding="utf-8")
    return done.stdout.strip()


def commit(folder, name):
    (folder / name).write_text(name, encoding="utf-8")
    git(folder, "add", name)
    git(folder, "commit", "-q", "-m", name)
    return git(folder, "rev-parse", "HEAD")


def ticket(ref, **changes):
    return {
        "ref": ref, "title": f"Title of {ref}", "goal": f"Goal of {ref}.", "proof": ["pytest"], "leave_alone": [],
        "answers": [], "may_change": [], "needs": [], **changes,
    }


def plan(*tickets, **changes):
    return {"checks": [PASS], "packages": [], "tickets": list(tickets) or [ticket("M1-1")], "later": [], **changes}


@pytest.fixture(autouse=True)
def sealed(monkeypatch, sandbox):
    for name in [n for n in os.environ if n.startswith(("CLAUDE", "XDG_", "GIT_"))]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(sandbox.home))
    monkeypatch.setenv("USERPROFILE", str(sandbox.home))
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(PLUGIN_ROOT))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(sandbox.home))  # the current folder decides, not this
    monkeypatch.setattr(autopilot_run, "today", lambda: DAY)
    monkeypatch.setattr(night_session, "need_limits", lambda project: None)  # no hook runs here; test_night_session.py has the real one


@pytest.fixture
def repo(sandbox, monkeypatch):
    git(sandbox.project, "init", "-q", "-b", "main")
    git(sandbox.project, "config", "user.name", "t")
    git(sandbox.project, "config", "user.email", "t@t")
    commit(sandbox.project, "start.txt")
    monkeypatch.chdir(sandbox.project)
    return sandbox.project


@pytest.fixture
def call(capsys):
    def run(*args):
        if args[0] == "finish" and "--summary" not in args:  # test_autopilot_page.py has the ones without it
            args = (*args, "--summary", f"{args[1]} is better")
        code = autopilot.main(list(args))
        out = capsys.readouterr()
        assert (code == 0) or out.err.startswith("error: ") or args[0] == "check"
        return code, out.out, out.err

    return run


@pytest.fixture
def save(call, tmp_path):
    def run(data):
        path = tmp_path / "plan.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return call("save", str(path))

    return run


def home(repo):
    return repo / ".firstwright" / "autopilot"


def night(repo, run_id=DAY):
    return repo / ".claude" / "worktrees" / f"night-{run_id}"


def read(repo, run_id=DAY):
    return json.loads((home(repo) / run_id / "run.json").read_text(encoding="utf-8"))


def set_state(repo, state, run_id=DAY):
    (home(repo) / run_id / "run.json").write_text(json.dumps({**read(repo, run_id), "state": state}), encoding="utf-8")


def branches(repo):
    return git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines()


# --- save --------------------------------------------------------------------------


def test_save_writes_the_run_and_a_short_plan_for_each_ticket(repo, save):
    answers = [{"question": "Which colour?", "answer": "Blue."}]
    later = [{"ref": "M1-3", "title": "Login", "group": "not_tonight", "reason": "It is about logins."}]
    code, out, err = save(plan(ticket("M1-1", answers=answers, leave_alone=["the API"], may_change=["tests/test_a.py"]), packages=["left-pad"], later=later))
    assert (code, err) == (0, "") and "last commit" not in out
    run = read(repo)
    assert {key: run[key] for key in ("id", "state", "base", "branch", "stop_at", "checks", "packages", "order", "later")} == {
        "id": DAY, "state": "planned", "base": git(repo, "rev-parse", "HEAD"), "branch": f"night/{DAY}", "stop_at": "07:00",
        "checks": [PASS], "packages": ["left-pad"], "order": ["M1-1"], "later": later,
    }
    assert run["tickets"][0]["state"] == "waiting" and run["tickets"][0]["answers"] == answers
    text = (home(repo) / DAY / "M1-1.md").read_text(encoding="utf-8")
    for part in ("# M1-1: Title of M1-1", "Goal of M1-1.", "- pytest", "- the API", "Which colour?", "Blue.", "- tests/test_a.py"):
        assert part in text
    assert (home(repo) / ".gitignore").read_text() == "*\n"
    assert git(repo, "status", "--porcelain") == ""


def test_the_stop_time_comes_from_the_plan_else_from_the_setting(repo, save):
    (repo / ".firstwright").mkdir()
    (repo / ".firstwright" / "firstwright.conf").write_text("[autopilot]\nstop_at = 05:30\n")
    save(plan())
    assert read(repo)["stop_at"] == "05:30"
    save(plan(stop_at="23:15"))
    assert read(repo)["stop_at"] == "23:15"


MISTAKES = [
    ("{", "not valid JSON"),
    ([], "the plan must be an object"),
    ({}, "the plan: 'tickets' is missing"),
    (plan(extra=1), "the plan: unknown key 'extra'"),
    (plan(stop_at="7:00"), "'stop_at' must be a time like 07:00"),
    (plan(stop_at="24:00"), "'stop_at' must be a time like 07:00"),
    (plan(stop_at=None), "'stop_at' must be a time like 07:00"),
    (plan(checks=[]), "'checks' needs at least one"),
    (plan(checks=[" "]), "'checks' must be a list of texts"),
    (plan(packages="x"), "'packages' must be a list of texts"),
    (plan(tickets=[]), "'tickets' needs at least one"),
    (plan(tickets=["x"]), "ticket 1 must be an object"),
    (plan(ticket("a b")), "ticket 1: 'ref' may hold only"),
    (plan(ticket("a\n")), "ticket 1: 'ref' may hold only"),
    (plan(ticket(7)), "ticket 1: 'ref' must be text"),
    (plan(ticket("../a")), "ticket 1: 'ref' may hold only"),
    (plan(ticket("Report")), "ticket Report: 'ref' cannot be 'report'"),
    (plan(ticket("a"), ticket("A")), "'A' is there twice"),
    (plan(ticket("a"), later=[{"ref": "a", "title": "t", "group": "decision", "reason": "r"}]), "'a' is there twice"),
    (plan(ticket("a", title="")), "ticket a: 'title' must be text"),
    (plan(ticket("a", goal=None)), "ticket a: 'goal' must be text"),
    (plan(ticket("a", proof=[])), "ticket a: 'proof' needs at least one"),
    (plan(ticket("a", leave_alone=[1])), "ticket a: 'leave_alone' must be a list of texts"),
    (plan(ticket("a", state="done")), "ticket a: unknown key 'state'"),
    (plan(ticket("a", answers=[{"question": "q"}])), "ticket a, answer 1: 'answer' is missing"),
    (plan(ticket("a", answers={})), "ticket a: 'answers' must be a list"),
    (plan(ticket("a", may_change=["/etc/hosts"])), "'/etc/hosts' must be a path inside the project"),
    (plan(ticket("a", may_change=["C:\\x"])), "must be a path inside the project"),
    (plan(ticket("a", may_change=["tests/../../x"])), "'tests/../../x' must be a path inside the project"),
    (plan(ticket("a", may_change=["."])), "'.' must be a path inside the project"),
    (plan(ticket("a", may_change=["out/x"])), "'out/x' must be a path inside the project"),
    (plan(ticket("a", needs=["b"])), "ticket a needs 'b', which is not a ticket of this plan"),
    (plan(ticket("a", needs=["a"])), "these tickets need each other: a, a"),
    (plan(ticket("a", needs=["b"]), ticket("b", needs=["c"]), ticket("c", needs=["a"])), "these tickets need each other: a, b, c, a"),
    (plan(later=[{"ref": "b", "title": "t", "group": "never", "reason": "r"}]), "'group' must be decision or not_tonight"),
    (plan(later=[{"ref": "b", "title": "t", "group": "decision"}]), "set-aside ticket b: 'reason' is missing"),
]


@pytest.mark.parametrize(("data", "said"), MISTAKES, ids=[said for _, said in MISTAKES])
def test_a_mistake_in_the_plan_is_refused_and_writes_nothing(repo, save, data, said):
    (repo / "out").symlink_to(repo.parent)
    code, _, err = save(data)
    assert code == 1 and said in err
    assert not (repo / ".firstwright").exists()


def test_all_mistakes_are_reported_at_once_and_the_earlier_plan_stays(repo, save):
    save(plan())
    before = read(repo)
    code, _, err = save(plan(ticket("a", proof=[], needs=["x"]), stop_at="late", checks=[]))
    assert code == 1
    assert len(err.splitlines()) == 4 and all(line.startswith("error: ") for line in err.splitlines())
    assert read(repo) == before


def test_needed_tickets_come_first_and_the_rest_keeps_its_order(repo, save):
    save(plan(ticket("a", needs=["d"]), ticket("b"), ticket("c", needs=["b"]), ticket("d", needs=["e"]), ticket("e")))
    run = read(repo)
    assert run["order"] == ["e", "d", "a", "b", "c"] == [t["ref"] for t in run["tickets"]]


def test_a_planned_run_is_replaced_in_its_own_folder(repo, save, monkeypatch):
    save(plan(ticket("old")))
    monkeypatch.setattr(autopilot_run, "today", lambda: "2026-12-29")
    assert save(plan(ticket("new")))[0] == 0
    assert sorted(p.name for p in home(repo).iterdir()) == [".gitignore", DAY]
    assert sorted(p.name for p in (home(repo) / DAY).iterdir()) == ["new.md", "run.json"]


def test_a_second_run_of_the_day_gets_a_number(repo, save, call):
    for run_id in (DAY, f"{DAY}-2", f"{DAY}-3"):
        assert save(plan(ticket("a")))[0] == 0
        set_state(repo, "ended", run_id)
    assert f"{DAY}-3 " in call("show")[1]
    git(repo, "branch", f"night/{DAY}-4")  # somebody else's
    save(plan())
    assert read(repo, f"{DAY}-5")["branch"] == f"night/{DAY}-5"


def test_save_refuses_while_a_run_is_running(repo, save):
    save(plan())
    set_state(repo, "running")
    before = read(repo)
    code, _, err = save(plan(ticket("new")))
    assert code == 1 and "is running" in err and read(repo) == before


def test_a_run_file_that_cannot_be_read_is_an_error(repo, save, call):
    save(plan())
    (home(repo) / DAY / "run.json").write_text("{")
    for code, _, err in (save(plan()), call("show"), call("discard")):
        assert code == 1 and "run.json" in err
    assert (home(repo) / DAY).exists()


def test_a_write_that_fails_leaves_the_earlier_plan(repo, save, monkeypatch):
    save(plan(ticket("old")))
    files = sorted(p.name for p in (home(repo) / DAY).iterdir())
    real = autopilot.fwlib.write_atomic

    def full(path, text):
        if path.name == "run.json":
            raise OSError("disk full")
        real(path, text)

    monkeypatch.setattr(autopilot.fwlib, "write_atomic", full)
    code, _, err = save(plan(ticket("new")))
    assert code == 1 and "disk full" in err
    assert read(repo)["order"] == ["old"] and sorted(p.name for p in (home(repo) / DAY).iterdir()) == files
    assert sorted(p.name for p in home(repo).iterdir()) == [".gitignore", DAY]


def test_a_dirty_checkout_is_said(repo, save):
    (repo / "new.txt").write_text("x")
    code, out, _ = save(plan())
    assert code == 0 and "starts from the last commit" in out


def test_save_needs_git_and_a_commit(sandbox, save, monkeypatch):
    monkeypatch.chdir(sandbox.project)
    code, _, err = save(plan())
    assert code == 1 and "git repository" in err
    git(sandbox.project, "init", "-q")
    code, _, err = save(plan())
    assert code == 1 and "no commit" in err
    assert not (sandbox.project / ".firstwright").exists()


# --- check -------------------------------------------------------------------------


def test_check_runs_in_a_new_worktree_and_passes(repo, save, call):
    (repo / ".gitignore").write_text(".env\n")
    (repo / ".worktreeinclude").write_text(".env\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "ignore")
    (repo / ".env").write_text("A=1")
    needs_env = f'"{sys.executable}" -c "open(\'.env\'); open(\'start.txt\')"'
    save(plan(checks=[needs_env, PASS]))
    assert "not run yet" in call("show")[1]
    code, out, err = call("check")
    assert code == 0, out + err
    run = read(repo)
    assert run["checked"]["commit"] == run["base"] == git(night(repo), "rev-parse", "HEAD")
    assert [(r["command"], r["exit"]) for r in run["checked"]["results"]] == [(needs_env, 0), (PASS, 0)]
    assert all(isinstance(r["seconds"], float) for r in run["checked"]["results"])
    assert git(night(repo), "branch", "--show-current") == f"night/{DAY}"
    assert git(repo, "status", "--porcelain") == ""
    assert "passed" in call("show")[1]

    # The same run uses it again, and planning again on the same commit does too, with no old result left.
    assert call("check")[0] == 0
    save(plan())
    assert read(repo)["checked"] is None
    assert call("check")[0] == 0


def test_a_failing_check_shows_its_last_lines_and_the_others_still_run(repo, save, call):
    save(plan(checks=[FAIL, PASS]))
    code, out, _ = call("check")
    assert code == 1
    assert "line 49" in out and "line 20\n" in out and "line 19\n" not in out
    assert [r["exit"] for r in read(repo)["checked"]["results"]] == [3, 0]
    assert "failed (exit 3)" in call("show")[1]


def test_check_refuses_a_worktree_at_an_older_base(repo, save, call):
    save(plan())
    call("check")
    new = commit(repo, "more.txt")
    save(plan())
    code, _, err = call("check")
    assert code == 1 and "`discard`" in err and err.startswith("error: ")
    assert read(repo)["checked"] is None
    assert call("discard")[0] == 0
    save(plan())
    assert call("check")[0] == 0 and git(night(repo), "rev-parse", "HEAD") == new


def test_check_refuses_a_worktree_that_is_not_its_own(repo, save, call):
    save(plan())
    git(repo, "branch", f"night/{DAY}")
    code, _, err = call("check")
    assert code == 1 and "`discard`" in err
    assert call("discard")[0] == 0
    assert f"night/{DAY}" in branches(repo)


def test_a_failed_setup_command_leaves_no_worktree(repo, save, call):
    (repo / ".firstwright").mkdir()
    conf = repo / ".firstwright" / "firstwright.conf"
    conf.write_text("[worktrees]\nsetup_command = exit 4\n")
    save(plan())
    code, _, err = call("check")
    assert code == 1 and "exit 4" in err and len(err.splitlines()) == 1
    assert not night(repo).exists() and branches(repo) == ["main"]
    conf.unlink()
    assert call("check")[0] == 0


def test_everything_works_from_a_linked_worktree(repo, save, call, monkeypatch):
    linked = repo.parent / "linked"
    git(repo, "worktree", "add", "-q", "-b", "feat", str(linked))
    base = commit(linked, "feature.txt")
    (linked / "sub").mkdir()
    monkeypatch.chdir(linked / "sub")
    save(plan(checks=[f'"{sys.executable}" -c "open(\'feature.txt\')"']))
    assert read(repo)["base"] == base and not (linked / ".firstwright").exists()
    assert call("check")[0] == 0
    assert git(night(repo), "rev-parse", "HEAD") == base
    assert git(repo, "status", "--porcelain") == ""  # the night worktree is hidden in the main checkout too
    monkeypatch.chdir(repo)
    assert call("discard")[0] == 0 and not night(repo).exists()


# --- show and discard --------------------------------------------------------------


def test_show_lists_the_plan(repo, save, call):
    later = [
        {"ref": "M1-8", "title": "Colours", "group": "decision", "reason": "Which palette?", "question": "Which palette?"},
        {"ref": "M1-9", "title": "Login", "group": "not_tonight", "reason": "It is about logins."},
    ]
    save(plan(ticket("M1-2", needs=["M1-1"]), ticket("M1-1"), later=later, packages=["left-pad"], stop_at="06:45"))
    out = call("show")[1]
    places = [out.index(part) for part in ("1. M1-1: Title", "2. M1-2: Title", "Needs a decision", "M1-8: Colours", "Not for tonight", "M1-9: Login")]
    assert places == sorted(places)
    for part in ("06:45", "left-pad", f"night/{DAY}", "Which palette?", "It is about logins.", "not run yet"):
        assert part in out
    assert json.loads(call("show", "--json")[1]) == read(repo)


def test_discard_removes_the_worktree_the_branch_and_the_run(repo, save, call):
    save(plan())
    call("check")
    assert call("discard")[0] == 0
    assert not night(repo).exists() and not (home(repo) / DAY).exists() and branches(repo) == ["main"]
    for name in ("show", "check", "discard"):
        code, _, err = call(name)
        assert code == 1 and "no run" in err


@pytest.mark.parametrize("work", ["file", "edit", "commit", "branch"])
def test_discard_keeps_work_in_the_worktree(repo, save, call, work):
    save(plan())
    call("check")
    if work == "file":
        git(repo, "config", "status.showUntrackedFiles", "no")
        (night(repo) / "found.txt").write_text("x")
    elif work == "edit":
        (night(repo) / "start.txt").write_text("found.txt")
    elif work == "commit":
        commit(night(repo), "found.txt")
    else:
        git(night(repo), "switch", "-q", "-c", "other")
    before = read(repo)
    code, _, err = call("discard")
    assert code == 1
    assert {"file": "found.txt", "edit": "start.txt", "commit": "found.txt", "branch": "other"}[work] in err
    assert night(repo).exists() and f"night/{DAY}" in branches(repo) and read(repo) == before


def test_check_and_discard_are_only_for_a_planned_run(repo, save, call):
    save(plan())
    set_state(repo, "running")
    for name in ("check", "discard"):
        code, _, err = call(name)
        assert code == 1 and "is running" in err
    assert (home(repo) / DAY).exists()


# --- start and stop ----------------------------------------------------------------

NOW = time.mktime((2026, 12, 28, 22, 0, 0, 0, 0, -1))


@pytest.fixture
def ended(monkeypatch):
    """Nothing real is kept awake or ended: the processes that `stop` ended, with a fake `caffeinate` as 4242."""
    pids, running = [], {}
    monkeypatch.setattr(autopilot_run, "MAC", True)
    monkeypatch.setattr(autopilot_run, "launch", lambda command: running.update({4242: command}) or 4242)
    monkeypatch.setattr(autopilot, "on_battery", lambda: False)
    monkeypatch.setattr(autopilot_run, "command_of",lambda pid: running.get(pid, []))
    monkeypatch.setattr(autopilot.os, "kill", lambda pid, _: pids.append(pid))
    return SimpleNamespace(pids=pids, running=running)


def sign(repo, **changes):
    (home(repo) / DAY / "sign.json").write_text(json.dumps({"session": "s1", "mode": "auto", "time": NOW - 1, **changes}), encoding="utf-8")


@pytest.fixture
def ready(repo, save, call, monkeypatch, ended):
    """A planned night where everything is right, in its worktree, at 22:00."""
    monkeypatch.setattr(autopilot.time, "time", lambda: NOW)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    save(plan())
    assert call("check")[0] == 0
    monkeypatch.chdir(night(repo))
    sign(repo)
    return repo


def change(repo, **changes):
    (home(repo) / DAY / "run.json").write_text(json.dumps({**read(repo), **changes}), encoding="utf-8")


def test_start_stores_the_run_and_keeps_the_mac_awake(ready, call, ended):
    assert read(ready)["worktree"]["path"] == str(night(ready))
    code, out, err = call("start")
    assert (code, err) == (0, "") and "07:00" in out and "warning" not in out
    run = read(ready)
    assert (run["state"], run["session"], run["started"], run["ends"]) == ("running", "s1", NOW, NOW + 9 * 3600)
    assert run["awake"] == {"pid": 4242, "seconds": 9 * 3600}
    assert ended.running[4242] == ["caffeinate", "-i", "-t", str(9 * 3600)]
    code, _, err = call("start")
    assert code == 1 and "is running" in err


def test_a_sign_counts_for_one_start_only(ready, call):
    (night(ready) / "new.txt").write_text("x")
    assert call("start")[0] == 1
    (night(ready) / "new.txt").unlink()
    code, _, err = call("start")
    assert code == 1 and "night hook" in err


def test_the_stop_time_may_be_later_today(ready, call):
    change(ready, stop_at="22:30")
    assert call("start")[0] == 0 and read(ready)["ends"] == NOW + 1800


def test_start_keeps_the_code_that_git_already_ignores(repo, save, call, ready, monkeypatch):
    exclude = repo / ".git" / "info" / "exclude"
    exclude.write_text(exclude.read_text() + "\nlib/\nnode_modules/\n")
    for name in ("lib/made.py", "lib/data.bin", "node_modules/a/index.js", "lib/.tool/x.js"):
        (night(repo) / name).parent.mkdir(parents=True, exist_ok=True)
        (night(repo) / name).write_text("x")
    assert call("start")[0] == 0 and read(repo)["ignored"] == ["lib/made.py"]


WRONG = {
    "no checks": (lambda repo: change(repo, checked=None), "checks have not passed"),
    "failed check": (lambda repo: change(repo, checked={"commit": read(repo)["base"], "results": [{"command": "x", "exit": 1, "seconds": 1.0}]}), "checks have not passed"),
    "checked elsewhere": (lambda repo: change(repo, checked={**read(repo)["checked"], "commit": "0" * 40}), "checks have not passed"),
    "old plan": (lambda repo: change(repo, saved=NOW - 24 * 3600 - 1), "night before"),
    "a late yes": (lambda repo: change(repo, saved=NOW - 3600, stop_at="21:30"), "21:30 has passed"),
    "another folder": (os.chdir, "night worktree"),
    "another commit": (lambda repo: commit(night(repo), "more.txt"), "is not at the commit"),
    "another branch": (lambda repo: git(night(repo), "switch", "-q", "-c", "other"), "is not on the branch"),
    "changed file": (lambda repo: (night(repo) / "start.txt").write_text("changed"), "start.txt"),
    "new file": (lambda repo: (night(repo) / "found.txt").write_text("x"), "found.txt"),
    "stop time too near": (lambda repo: change(repo, stop_at="22:29"), "30 minutes"),
    "no sign": (lambda repo: (home(repo) / DAY / "sign.json").unlink(), "night hook"),
    "broken sign": (lambda repo: (home(repo) / DAY / "sign.json").write_text("{"), "night hook"),
    "old sign": (lambda repo: sign(repo, time=NOW - 61), "night hook"),
    "sign of another session": (lambda repo: sign(repo, session="s2"), "night hook"),
    "no session": (lambda repo: os.environ.pop("CLAUDE_CODE_SESSION_ID"), "night hook"),
    "default mode": (lambda repo: sign(repo, mode="default"), "'default'"),
    "bypass mode": (lambda repo: sign(repo, mode="bypassPermissions"), "'bypassPermissions'"),
}


@pytest.mark.parametrize("name", WRONG)
def test_start_is_refused_with_the_reason(ready, call, ended, name):
    spoil, said = WRONG[name]
    spoil(ready)
    before = read(ready)
    code, _, err = call("start")
    assert code == 1 and said in err and len(err.splitlines()) == 1
    assert ("shift+tab" in err) == name.endswith("mode")
    assert read(ready) == before and not ended.running


@pytest.mark.parametrize("place", ["file", "option"])
def test_start_is_refused_when_the_guard_only_warns(ready, call, monkeypatch, sandbox, place):
    if place == "file":
        sandbox.user_config.mkdir(parents=True)
        (sandbox.user_config / "firstwright.conf").write_text("[safety]\nguard = warn\n")
    else:  # a saved plugin option reaches hooks only; `start` finds it in what a hook recorded
        monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(sandbox.data))
        monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_GUARD", "warn")
        autopilot.fwlib.heartbeat({"hook_event_name": "PreToolUse", "session_id": "s1"}, "guard")
        monkeypatch.delenv("CLAUDE_PLUGIN_OPTION_GUARD")
    code, _, err = call("start")
    assert code == 1 and "enforce" in err and len(err.splitlines()) == 1 and read(ready)["state"] == "planned"


def test_start_names_every_reason_at_once(ready, call):
    change(ready, checked=None, saved=0, stop_at="22:10")
    sign(ready, mode="plan")
    (night(ready) / "found.txt").write_text("x")
    code, _, err = call("start")
    assert code == 1 and len(err.splitlines()) == 5


def test_start_needs_a_planned_run(repo, call, save):
    assert "no run" in call("start")[2]
    save(plan())
    set_state(repo, "stopped")
    assert "is stopped" in call("start")[2]


def test_start_warns_and_still_starts(ready, call, monkeypatch, sandbox):
    monkeypatch.setattr(autopilot, "on_battery", lambda: True)
    sandbox.user_config.mkdir(parents=True)
    (sandbox.user_config / "fleet.conf").write_text("[fleet]\nuse = mixed\n[mixed]\nreviewer = codex, gpt-5, high\n")
    code, out, _ = call("start")
    assert code == 0 and "battery" in out and "reviewer" in out and out.count("warning: ") == 2


@pytest.mark.parametrize("mac", [True, False])
def test_start_says_when_nothing_keeps_the_computer_awake(ready, call, monkeypatch, mac):
    def missing(_):
        raise FileNotFoundError("caffeinate")

    monkeypatch.setattr(autopilot_run, "MAC", mac)
    monkeypatch.setattr(autopilot_run, "launch", missing)
    code, out, _ = call("start")
    assert code == 0 and "warning: " in out and "awake" in out and read(ready)["awake"] is None


def test_a_start_that_cannot_be_stored_ends_its_caffeinate(ready, call, monkeypatch, ended):
    def full(*_):
        raise OSError("disk full")

    monkeypatch.setattr(autopilot.fwlib, "write_atomic", full)
    assert "disk full" in call("start")[2]
    assert ended.pids == [4242] and read(ready)["state"] == "planned"


def test_stop_works_from_another_checkout_and_deletes_nothing(ready, call, monkeypatch, ended):
    call("start")
    linked = ready.parent / "linked"
    git(ready, "worktree", "add", "-q", "-b", "feat", str(linked))
    monkeypatch.chdir(linked)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s2")
    files = sorted(p.name for p in (home(ready) / DAY).iterdir())
    assert call("stop", "--reason", "enough for tonight")[0] == 0
    run = read(ready)
    assert (run["state"], run["stopped"], run["reason"]) == ("stopped", NOW, "enough for tonight")
    assert ended.pids == [4242] and night(ready).exists()
    assert sorted(p.name for p in (home(ready) / DAY).iterdir()) == sorted([*files, "report.md", "report.html"])
    code, _, err = call("stop")
    assert code == 1 and "is stopped" in err


@pytest.mark.parametrize("now", [[], ["python3", "server.py"], ["caffeinate", "-i", "-t", "60"], ["caffeinate"]])
def test_stop_never_ends_the_process_of_someone_else(ready, call, ended, now):
    call("start")
    ended.running[4242] = now
    assert call("stop")[0] == 0 and ended.pids == [] and read(ready)["state"] == "stopped"


def test_stop_sets_a_broken_run_file_aside(ready, call):
    file = home(ready) / DAY / "run.json"
    file.write_text("{broken")
    code, out, _ = call("stop")
    assert code == 0 and "run.broken" in out and not file.exists()
    assert [p.read_text() for p in file.parent.glob("run.broken*")] == ["{broken"]
    assert "no run" in call("stop")[2]


@pytest.mark.skipif(sys.platform != "darwin", reason="caffeinate is part of macOS")
def test_the_real_caffeinate_starts_and_ends():
    awake = {"pid": autopilot_run.launch(autopilot_run.caffeinate(60)), "seconds": 60}
    try:
        assert autopilot_run.command_of(awake["pid"])[1:] == ["-i", "-t", "60"]
    finally:
        assert autopilot.let_sleep(awake)
    assert os.waitstatus_to_exitcode(os.waitpid(awake["pid"], 0)[1]) == -15


def test_the_command_line(repo, tmp_path):
    """One pass as the skill runs it, with today's real date."""
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan(checks=[FAIL])), encoding="utf-8")

    def cli(*args):
        return subprocess.run([sys.executable, str(SCRIPTS_DIR / "autopilot.py"), *args], cwd=repo, capture_output=True, text=True, encoding="utf-8", check=False)

    assert cli("save", str(path)).returncode == 0
    assert (home(repo) / time.strftime("%Y-%m-%d") / "run.json").exists()
    failed = cli("check")
    assert failed.returncode == 1 and "line 49" in failed.stdout and "Traceback" not in failed.stderr
    assert "failed (exit 3)" in cli("show").stdout
    assert cli("discard").returncode == 0
    missing = cli("save", str(tmp_path / "none.json"))
    assert missing.returncode == 1 and missing.stderr.startswith("error: ") and missing.stderr.count("\n") == 1


def test_data_on_another_computer_needs_the_user_first(repo, save, call):
    """The checks do not run before that, because they could change it."""
    mark = repo / "ran"
    data = plan(checks=[f'"{sys.executable}" -c "open({str(mark)!r}, \'w\')"'])
    (repo / ".env").write_text("DATABASE_URL=postgres://user:secret@db.example.com/x\n", encoding="utf-8")
    git(repo, "add", ".env")
    git(repo, "commit", "-q", "-m", "env")
    assert save(data)[0] == 0
    code, _, err = call("check")
    assert code == 1 and "DATABASE_URL in .env leads to db.example.com" in err and "secret" not in err and not mark.exists()
    assert save({**data, "allowed_data": ["DATABASE_URL in .env"]})[0] == 0
    assert call("check")[0] == 0 and mark.exists()
    assert "allows tonight: DATABASE_URL in .env" in call("show")[1]


def test_the_allowed_data_is_a_list_of_names(save):
    assert "'allowed_data' must be a list of texts" in save(plan(allowed_data="DATABASE_URL"))[2]


def test_a_repository_inside_the_project_is_named(repo, save, call, tmp_path):
    """Its folder is empty in the night worktree."""
    inner = repo / "frontend"
    inner.mkdir()
    git(inner, "init", "-q")
    git(inner, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
    git(repo, "-c", "advice.addEmbeddedRepo=false", "add", "frontend")
    git(repo, "commit", "-q", "-m", "inner")
    assert save(plan())[0] == 0
    code, out, _ = call("check")
    assert code == 0 and "note: frontend is a git repository of its own and empty in the night worktree" in out
