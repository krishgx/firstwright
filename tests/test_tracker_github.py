"""Offline contract and tracker_sync integration tests for plugins/firstwright-github."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import REPO_ROOT, SCRIPTS_DIR, fake_command

TRACKER_DIR = REPO_ROOT / "plugins" / "firstwright-github" / "scripts"
TRACKER = TRACKER_DIR / "tracker_github.py"
sys.path[:0] = [str(SCRIPTS_DIR), str(TRACKER_DIR)]
import tracker_github  # noqa: E402

import settings  # noqa: E402

FAKE_GH = r'''#!/usr/bin/env python3
"""Stateful fake `gh` CLI backed by a JSON state file in FAKE_GH_STATE."""
import json
import os
import sys
from pathlib import Path

STATE_PATH = Path(os.environ["FAKE_GH_STATE"])


def load():
    if STATE_PATH.is_file():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"repo": "acme/demo", "labels": {}, "milestones": [], "issues": [], "next_num": 1, "calls": []}


def save(state):
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def find_issue(state, num):
    for issue in state["issues"]:
        if issue["number"] == int(num):
            return issue
    raise SystemExit(f"issue {num} not found")


def main():
    args = sys.argv[1:]
    state = load()
    state["calls"].append(args)

    # Strip -R / --repo flags cleanly
    cleaned = []
    i = 0
    while i < len(args):
        if args[i] in ("-R", "--repo"):
            i += 2
            continue
        cleaned.append(args[i])
        i += 1
    args = cleaned

    if args[:2] == ["repo", "view"]:
        save(state)
        print(json.dumps({"nameWithOwner": state["repo"]}))
        return 0

    if args[:2] == ["label", "create"]:
        name = args[2]
        state["labels"][name] = True
        save(state)
        return 0

    if args[:1] == ["api"]:
        if "-X" in args and "POST" in args:
            title = ""
            due_on = None
            for idx, tok in enumerate(args):
                if tok == "-f" and idx + 1 < len(args):
                    kv = args[idx + 1]
                    if kv.startswith("title="):
                        title = kv.split("=", 1)[1]
                    elif kv.startswith("due_on="):
                        due_on = kv.split("=", 1)[1]
            ms = {"number": len(state["milestones"]) + 1, "title": title, "due_on": due_on}
            state["milestones"].append(ms)
            save(state)
            print(json.dumps(ms))
            return 0
        save(state)
        print(json.dumps(state["milestones"]))
        return 0

    if args[:2] == ["issue", "list"]:
        save(state)
        print(json.dumps(state["issues"]))
        return 0

    if args[:2] == ["issue", "create"]:
        title, body, milestone, labels = "", "", None, []
        i = 2
        while i < len(args):
            if args[i] == "--title":
                title = args[i + 1]
                i += 2
            elif args[i] == "--body-file":
                body = sys.stdin.read() if args[i + 1] == "-" else Path(args[i + 1]).read_text(encoding="utf-8")
                i += 2
            elif args[i] == "--body":
                body = args[i + 1]
                i += 2
            elif args[i] == "--milestone":
                milestone = args[i + 1]
                i += 2
            elif args[i] == "--label":
                labels.append(args[i + 1])
                i += 2
            else:
                i += 1
        num = state["next_num"]
        state["next_num"] += 1
        issue = {
            "number": num,
            "title": title,
            "body": body,
            "state": "OPEN",
            "labels": [{"name": lbl} for lbl in labels],
            "milestone": {"title": milestone} if milestone else None,
            "parent": None,
            "blockedBy": [],
            "comments": [],
            "url": f"https://github.com/{state['repo']}/issues/{num}",
        }
        state["issues"].append(issue)
        save(state)
        print(issue["url"])
        return 0

    if args[:2] == ["issue", "edit"]:
        issue = find_issue(state, args[2])
        i = 3
        while i < len(args):
            if args[i] == "--parent":
                issue["parent"] = {"number": int(args[i + 1])}
                i += 2
            elif args[i] == "--add-blocked-by":
                bnum = int(args[i + 1])
                if not any(b["number"] == bnum for b in issue["blockedBy"]):
                    issue["blockedBy"].append({"number": bnum})
                i += 2
            elif args[i] == "--add-label":
                lbl = args[i + 1]
                if not any(x["name"] == lbl for x in issue["labels"]):
                    issue["labels"].append({"name": lbl})
                i += 2
            elif args[i] == "--remove-label":
                lbl = args[i + 1]
                issue["labels"] = [x for x in issue["labels"] if x["name"] != lbl]
                i += 2
            elif args[i] == "--body-file":
                issue["body"] = sys.stdin.read() if args[i + 1] == "-" else Path(args[i + 1]).read_text(encoding="utf-8")
                i += 2
            else:
                i += 1
        save(state)
        return 0

    if args[:2] == ["issue", "close"]:
        issue = find_issue(state, args[2])
        issue["state"] = "CLOSED"
        save(state)
        return 0

    if args[:2] == ["issue", "reopen"]:
        issue = find_issue(state, args[2])
        issue["state"] = "OPEN"
        save(state)
        return 0

    if args[:2] == ["issue", "comment"]:
        issue = find_issue(state, args[2])
        body = ""
        for idx, tok in enumerate(args):
            if tok == "--body" and idx + 1 < len(args):
                body = args[idx + 1]
        issue["comments"].append({"body": body, "createdAt": "2026-12-15T12:00:00Z"})
        save(state)
        return 0

    sys.stderr.write(f"unsupported fake gh args: {args}\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
'''


@pytest.fixture()
def gh_env(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_command(bin_dir / "gh", FAKE_GH)
    state_file = tmp_path / "gh_state.json"
    proj = tmp_path / "proj"
    proj.mkdir()
    xdg = tmp_path / "xdg"
    xdg.mkdir()
    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["FAKE_GH_STATE"] = str(state_file)
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    env["XDG_CONFIG_HOME"] = str(xdg)
    return proj, state_file, env


def _inproc_gh(state_file):
    """In-process stateful fake gh dispatcher matching FAKE_GH behavior."""
    ns = {}
    exec(compile(FAKE_GH.split("\n", 1)[1], "fake_gh", "exec"), ns)

    def _call(*args, stdin=None, expect_json=False, repo=None):
        old_argv, old_stdin, old_stdout, old_stderr = sys.argv, sys.stdin, sys.stdout, sys.stderr
        cmd = ["gh", *args]
        if repo and args and args[0] in ("issue", "label", "repo") and "-R" not in args and "--repo" not in args:
            cmd.extend(["-R", repo])
        out_buf, err_buf = io.StringIO(), io.StringIO()
        ns["STATE_PATH"] = state_file
        sys.argv, sys.stdin, sys.stdout, sys.stderr = cmd, io.StringIO(stdin or ""), out_buf, err_buf
        try:
            rc = ns["main"]()
        finally:
            sys.argv, sys.stdin, sys.stdout, sys.stderr = old_argv, old_stdin, old_stdout, old_stderr
        if rc != 0:
            raise tracker_github.TrackerError(err_buf.getvalue().strip() or f"exit {rc}")
        raw = out_buf.getvalue()
        return json.loads(raw or "null") if expect_json else raw.strip()

    return _call


def run_gh_inproc(gh_env, monkeypatch, *args, stdin=None):
    proj, state_file, env = gh_env
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.setenv("XDG_CONFIG_HOME", env["XDG_CONFIG_HOME"])
    monkeypatch.setenv("FAKE_GH_STATE", str(state_file))
    monkeypatch.setattr(tracker_github, "gh", _inproc_gh(state_file))
    old_stdin, old_stdout, old_stderr = sys.stdin, sys.stdout, sys.stderr
    out_buf, err_buf = io.StringIO(), io.StringIO()
    sys.stdin, sys.stdout, sys.stderr = io.StringIO(stdin or ""), out_buf, err_buf
    try:
        rc = tracker_github.main(list(args))
    finally:
        sys.stdin, sys.stdout, sys.stderr = old_stdin, old_stdout, old_stderr
    return subprocess.CompletedProcess(list(args), rc, out_buf.getvalue(), err_buf.getvalue())


def run_gh_tracker(gh_env, *args, stdin=None):
    proj, _state, env = gh_env
    return subprocess.run(
        [sys.executable, str(TRACKER), *args],
        input=stdin,
        capture_output=True,
        text=True,
        cwd=str(proj),
        env=env,
        check=False,
    )


SAMPLE_IMPORT = {
    "tickets": [
        {
            "ref": "M1",
            "kind": "milestone",
            "title": "Auth milestone",
            "milestone": "M1",
            "sort_order": 0,
            "status": "todo",
            "due_date": "2026-12-20",
            "body": "Deliver auth.",
        },
        {
            "ref": "M1-1",
            "kind": "task",
            "title": "Add login endpoint",
            "milestone": "M1",
            "parent": "M1",
            "sort_order": 1,
            "status": "todo",
            "priority": "high",
            "body": "Build /login.",
        },
        {
            "ref": "M1-2",
            "kind": "task",
            "title": "Add session middleware",
            "milestone": "M1",
            "parent": "M1",
            "sort_order": 2,
            "status": "todo",
            "priority": "medium",
            "blocked_by": ["M1-1"],
            "body": "Check cookies.",
        },
        {
            "ref": "M1-3",
            "kind": "task",
            "title": "Deferred SSO",
            "milestone": "M1",
            "parent": "M1",
            "sort_order": 3,
            "status": "backlog",
            "priority": "low",
            "body": "Later.",
        },
    ]
}


def test_full_six_operation_contract(gh_env, monkeypatch):
    _proj, state_file, _env = gh_env

    # 1. dry-run validates and writes nothing
    dry = run_gh_inproc(gh_env, monkeypatch, "create", "-", "--dry-run", "--json", stdin=json.dumps(SAMPLE_IMPORT))
    assert dry.returncode == 0, dry.stderr
    assert json.loads(dry.stdout)["dry_run"] is True
    assert json.loads(state_file.read_text())["issues"] == []

    # 2. real create creates milestone, parent, sub-issues, and blocked-by links
    created = run_gh_inproc(gh_env, monkeypatch, "create", "-", "--json", stdin=json.dumps(SAMPLE_IMPORT))
    assert created.returncode == 0, created.stderr
    cdata = json.loads(created.stdout)
    assert cdata["created"] == ["M1", "M1-1", "M1-2", "M1-3"]

    state = json.loads(state_file.read_text())
    assert [m["title"] for m in state["milestones"]] == ["M1"]
    assert len(state["issues"]) == 4
    by_title = {i["title"]: i for i in state["issues"]}
    assert "<!-- fw-ref: M1-1 -->" in by_title["Add login endpoint"]["body"]
    assert by_title["Add login endpoint"]["parent"]["number"] == by_title["Auth milestone"]["number"]
    assert by_title["Add session middleware"]["blockedBy"] == [{"number": by_title["Add login endpoint"]["number"]}]

    # Duplicate create is refused without adding any issues
    dup = run_gh_inproc(gh_env, monkeypatch, "create", "-", stdin=json.dumps(SAMPLE_IMPORT))
    assert dup.returncode == 1
    assert "already exists" in dup.stderr
    assert len(json.loads(state_file.read_text())["issues"]) == 4

    # 3. ready frontier lists only unblocked todo slices (M1-1)
    ready = run_gh_inproc(gh_env, monkeypatch, "ready", "--json")
    assert ready.returncode == 0, ready.stderr
    assert [t["ref"] for t in json.loads(ready.stdout)] == ["M1-1"]

    # 4. backlog lists backlog tickets only (M1-3)
    bl = run_gh_inproc(gh_env, monkeypatch, "backlog", "--json")
    assert bl.returncode == 0, bl.stderr
    assert [t["ref"] for t in json.loads(bl.stdout)] == ["M1-3"]

    # 5. move M1-1 -> in_review unblocks M1-2; move M1-1 -> done closes issue; reopen works
    mv = run_gh_inproc(gh_env, monkeypatch, "move", "M1-1", "in_review", "--json")
    assert mv.returncode == 0, mv.stderr
    assert json.loads(mv.stdout)["status"] == "in_review"
    ready2 = run_gh_inproc(gh_env, monkeypatch, "ready", "--json")
    assert [t["ref"] for t in json.loads(ready2.stdout)] == ["M1-2"]

    done = run_gh_inproc(gh_env, monkeypatch, "move", "M1-1", "done", "--json")
    assert done.returncode == 0
    assert json.loads(done.stdout)["status"] == "done"
    m1_1_issue = next(i for i in json.loads(state_file.read_text())["issues"] if "fw-ref: M1-1" in i["body"])
    assert m1_1_issue["state"] == "CLOSED"

    reopened = run_gh_inproc(gh_env, monkeypatch, "move", "M1-1", "in_progress", "--json")
    assert reopened.returncode == 0
    assert json.loads(reopened.stdout)["status"] == "in_progress"
    m1_1_issue2 = next(i for i in json.loads(state_file.read_text())["issues"] if "fw-ref: M1-1" in i["body"])
    assert m1_1_issue2["state"] == "OPEN"

    # 6. note posts a comment returned as a dated note
    noted = run_gh_inproc(gh_env, monkeypatch, "note", "M1-1", "Verified login flow", "--json")
    assert noted.returncode == 0, noted.stderr
    assert json.loads(noted.stdout)["notes"] == ["2026-12-15: Verified login flow"]

    # 7. link-pr records pr_url and posts comment
    linked = run_gh_inproc(gh_env, monkeypatch, "link-pr", "M1-1", "https://github.com/acme/demo/pull/42", "--json")
    assert linked.returncode == 0, linked.stderr
    ldata = json.loads(linked.stdout)
    assert ldata["pr_url"] == "https://github.com/acme/demo/pull/42"
    assert any("https://github.com/acme/demo/pull/42" in n for n in ldata["notes"])

    # 8. show returns full contract shape
    shown = run_gh_inproc(gh_env, monkeypatch, "show", "M1-2", "--json")
    assert shown.returncode == 0
    sdata = json.loads(shown.stdout)
    assert sdata["parent"] == "M1"
    assert sdata["blocked_by"] == ["M1-1"]


def test_set_repo_and_error_paths(gh_env, monkeypatch):
    proj, _state, _env = gh_env
    res = run_gh_inproc(gh_env, monkeypatch, "set-repo", "org/custom-repo", "--json")
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout)["repo"] == "org/custom-repo"
    conf = proj / ".firstwright" / "firstwright.conf"
    assert json.loads(res.stdout)["path"] == str(conf)
    assert conf.read_text() == f"{settings.PROJECT_HEAD}\n[tickets]\ngithub_repo = org/custom-repo\n"
    assert [p.name for p in conf.parent.iterdir()] == ["firstwright.conf"]

    repo = run_gh_inproc(gh_env, monkeypatch, "repo")
    assert repo.returncode == 0
    assert repo.stdout.strip() == "org/custom-repo"

    bad_status = run_gh_inproc(gh_env, monkeypatch, "move", "M1-1", "bogus")
    assert bad_status.returncode == 1
    assert "unknown status" in bad_status.stderr

    bad_blocker = {
        "tickets": [
            {"ref": "M2-1", "title": "Oops", "milestone": "M2", "blocked_by": ["NO-SUCH"]},
        ]
    }
    res_bad = run_gh_inproc(gh_env, monkeypatch, "create", "-", stdin=json.dumps(bad_blocker))
    assert res_bad.returncode == 1
    assert "unknown ref" in res_bad.stderr


@pytest.fixture()
def places(gh_env):
    """The project's and the user's firstwright folders."""
    proj, _state, env = gh_env
    project, user = proj / ".firstwright", Path(env["XDG_CONFIG_HOME"]) / "firstwright"
    project.mkdir()
    user.mkdir()
    return project, user


def test_repo_places_from_strongest_to_weakest(gh_env, monkeypatch, places):
    files = []
    for folder in places:
        files += [folder / "firstwright.conf", folder / "config.json"]
    for number, path in enumerate(files):
        repo = f"org/place-{number}"
        path.write_text(f"[tickets]\ngithub_repo = {repo}\n" if path.suffix == ".conf" else json.dumps({"github": {"repo": repo}}))
    for number, path in enumerate(files):
        assert run_gh_inproc(gh_env, monkeypatch, "repo").stdout.strip() == f"org/place-{number}"
        path.unlink()
    assert run_gh_inproc(gh_env, monkeypatch, "repo").stdout.strip() == "acme/demo"  # the git remote


@pytest.mark.parametrize("content", [b"", b"[tickets]\ngithub_repo =\n", b"[tickets\ngithub_repo = a/b\n", b"\xff\xfe\x00"])
def test_an_empty_or_broken_conf_leaves_the_choice_to_the_next_place(gh_env, monkeypatch, places, content):
    project, user = places
    (project / "firstwright.conf").write_bytes(content)
    (project / "config.json").write_text('{"github": {"repo": "org/old"}}')
    assert run_gh_inproc(gh_env, monkeypatch, "repo").stdout.strip() == "org/old"
    (project / "config.json").write_text("{broken")
    (user / "config.json").write_text('{"github": {"repo": "org/user"}}')
    assert run_gh_inproc(gh_env, monkeypatch, "repo").stdout.strip() == "org/user"


def test_set_repo_does_not_follow_a_link_out_of_the_project(gh_env, monkeypatch, places, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere") / "other.conf"
    outside.write_text("# not the project's\n")
    (places[0] / "firstwright.conf").symlink_to(outside)
    res = run_gh_inproc(gh_env, monkeypatch, "set-repo", "org/new")
    assert res.returncode == 1 and "outside the project" in res.stderr
    assert outside.read_text() == "# not the project's\n"


def test_set_repo_keeps_comments_and_drops_only_its_old_key(gh_env, monkeypatch, places):
    project, _user = places
    conf, config = project / "firstwright.conf", project / "config.json"
    conf.write_text("# mine\n[tickets]\ntracker = github # issues\n")
    config.write_text('{"github": {"repo": "org/old", "more": 1}, "mintask": {"project": "FW"}}')
    res = run_gh_inproc(gh_env, monkeypatch, "set-repo", "org/new")
    assert res.returncode == 0, res.stderr
    assert res.stdout.strip() == f"saved github repo org/new in {conf}"
    assert conf.read_text() == "# mine\n[tickets]\ntracker = github # issues\ngithub_repo = org/new\n"
    assert json.loads(config.read_text()) == {"github": {"more": 1}, "mintask": {"project": "FW"}}


@pytest.mark.parametrize(("name", "content"), [("config.json", b"{broken"), ("firstwright.conf", b"\xff\xfe")])
def test_set_repo_changes_nothing_when_a_file_is_broken(gh_env, places, name, content):
    project, _user = places
    (project / name).write_bytes(content)
    res = run_gh_tracker(gh_env, "set-repo", "org/new")  # as its own process: nothing of the core on its path
    assert res.returncode == 1 and res.stderr.startswith("error: ")
    assert {p.name: p.read_bytes() for p in project.iterdir()} == {name: content}


def test_tracker_sync_plugs_into_firstwright_github_including_bug_parent_reopen(gh_env, monkeypatch):
    proj, _state, env = gh_env
    # Create a completed parent ticket and a bug ticket pointing to it
    imp = {
        "tickets": [
            {"ref": "M9", "kind": "milestone", "title": "Payments", "milestone": "M9", "sort_order": 0},
            {"ref": "M9-1", "kind": "task", "title": "Stripe checkout", "milestone": "M9", "parent": "M9", "sort_order": 1, "status": "done"},
            {"ref": "M9-2", "kind": "bug", "title": "Fix webhook 500", "milestone": "M9", "parent": "M9-1", "sort_order": 2, "status": "todo"},
        ]
    }
    res = run_gh_tracker(gh_env, "create", "-", stdin=json.dumps(imp))
    assert res.returncode == 0, res.stderr

    # Wire tracker_sync.py directly with tracker=github (zero core changes)
    monkeypatch.setenv("PATH", env["PATH"])
    monkeypatch.setenv("FAKE_GH_STATE", env["FAKE_GH_STATE"])
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    monkeypatch.setenv("XDG_CONFIG_HOME", env["XDG_CONFIG_HOME"])
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(REPO_ROOT / "plugins" / "firstwright"))
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_TRACKER", "github")
    (proj / ".firstwright").mkdir(exist_ok=True)

    sys.path.insert(0, str(SCRIPTS_DIR))
    import tracker_sync

    assert tracker_sync.tracker_script() == TRACKER

    # SubagentStart on bug M9-2 moves M9-2 -> in_progress AND reopens done parent M9-1 -> in_progress
    ok = tracker_sync.on_subagent_start({
        "agent_id": "agent-bug-1",
        "agent_type": "firstwright:fullstack-developer",
        "prompt": "Fix ticket M9-2 webhook 500",
    })
    assert ok is True

    bug = json.loads(run_gh_tracker(gh_env, "show", "M9-2", "--json").stdout)
    parent = json.loads(run_gh_tracker(gh_env, "show", "M9-1", "--json").stdout)
    assert bug["status"] == "in_progress"
    assert parent["status"] == "in_progress"
    assert any("Reopened to in_progress while fixing bug M9-2" in n for n in parent["notes"])

    # SubagentStop adds CAP STOP note
    ok_stop = tracker_sync.on_subagent_stop({
        "agent_id": "agent-bug-1",
        "agent_type": "firstwright:fullstack-developer",
        "hit_max_turns": True,
    })
    assert ok_stop is True
    bug_after = json.loads(run_gh_tracker(gh_env, "show", "M9-2", "--json").stdout)
    assert any("CAP STOP" in n for n in bug_after["notes"])

    # Clean worktree merge moves M9-2 -> in_review
    ok_merge = tracker_sync.on_worktree_merged(proj / ".firstwright" / "worktrees" / "M9-2", branch="fw/M9-2")
    assert ok_merge is True
    bug_merged = json.loads(run_gh_tracker(gh_env, "show", "M9-2", "--json").stdout)
    assert bug_merged["status"] == "in_review"
