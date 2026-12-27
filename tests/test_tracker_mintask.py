"""The mintask tracker add-on: the contract operations through a fake `mt` on PATH."""

import json
import os
import re
import subprocess
import sys

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR, fake_command

sys.path.insert(0, str(SCRIPTS_DIR))

import settings

ADDON_ROOT = REPO_ROOT / "plugins" / "firstwright-mintask"
SCRIPT = ADDON_ROOT / "scripts" / "tracker_mintask.py"
SKILL = ADDON_ROOT / "skills" / "tracker" / "SKILL.md"
FAKE_MT = REPO_ROOT / "tests" / "fake_mt.py"
# PATHEXT lets shutil.which find mt.cmd on Windows; COMSPEC names the cmd.exe that runs it.
_PASSTHROUGH = (
    "SYSTEMROOT", "PATHEXT", "COMSPEC", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL",
)

WRITES = ("import", "move", "note", "link")


class Mt:
    """The fake mt: its bin folder, state file and call log."""

    def __init__(self, root):
        self.bin = root / "bin"
        self.bin.mkdir()
        self.state = root / "mt-state.json"
        self.log = root / "mt-calls.jsonl"
        if os.name == "nt":
            # Windows cannot run a shebang script and shutil.which needs a PATHEXT
            # extension, so plant a batch file; %* passes the arguments on as given.
            wrapper = self.bin / "mt.cmd"
            wrapper.write_text(
                f'@"{sys.executable}" "{FAKE_MT}" %*\r\n@exit /b %ERRORLEVEL%\r\n',
                encoding="utf-8",
            )
        else:
            fake_command(self.bin / "mt", f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_MT}" "$@"\n')

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def commands(self):
        return [c["argv"][0] for c in self.calls()]

    def writes(self):
        """Calls that would change the board (an import without --dry-run counts)."""
        return [
            c
            for c in self.calls()
            if c["argv"][0] in WRITES and "--dry-run" not in c["argv"]
        ]


@pytest.fixture
def mt(tmp_path):
    return Mt(tmp_path)


def write_config(folder, data):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "config.json").write_text(json.dumps(data))


def write_conf(folder, text):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "firstwright.conf").write_text(text)


@pytest.fixture
def tracker(sandbox, mt):
    """Run tracker_mintask.py in the sandbox project with the fake mt on PATH."""
    write_config(sandbox.project_config, {"mintask": {"project": "FW"}})

    def run(*args, stdin="", path=None, env=None):
        full = {k: os.environ[k] for k in _PASSTHROUGH if k in os.environ}
        full.update(
            PATH=str(mt.bin) if path is None else path,
            HOME=str(sandbox.home),
            USERPROFILE=str(sandbox.home),
            CLAUDE_PROJECT_DIR=str(sandbox.project),
            FAKE_MT_STATE=str(mt.state),
            FAKE_MT_LOG=str(mt.log),
        )
        full.update(env or {})
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            input=stdin,
            capture_output=True,
            text=True,
            env=full,
            cwd=sandbox.project,
            timeout=30,
            check=False,
        )

    return run


def ticket(ref, **fields):
    base = {
        "ref": ref,
        "kind": "task",
        "title": f"Title {ref}",
        "milestone": "M3",
        "parent": "M3",
        "body": f"Body of {ref}.",
    }
    base.update(fields)
    return base


MILESTONE = {
    "ref": "M3",
    "kind": "milestone",
    "title": "Offline mode",
    "milestone": "M3",
    "sort_order": 0,
    "due_date": "2026-12-19",
    "body": "Goal: work offline.",
}


def import_json(*tickets):
    return json.dumps({"tickets": list(tickets)})


def create(tracker, *tickets):
    result = tracker("create", "-", "--json", stdin=import_json(*tickets))
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.fixture
def chain(tracker, mt):
    """M3 with 1 <- 2, 1 <- 3, and 4 blocked by 2 and 3; the call log starts empty."""
    create(
        tracker,
        MILESTONE,
        ticket("M3-1", sort_order=1, priority="high"),
        ticket("M3-2", sort_order=2, blocked_by=["M3-1"]),
        ticket("M3-3", sort_order=3, blocked_by=["M3-1"]),
        ticket("M3-4", sort_order=4, blocked_by=["M3-2", "M3-3"]),
    )
    mt.log.unlink()


def ready_refs(tracker, *args):
    result = tracker("ready", "--json", *args)
    assert result.returncode == 0, result.stderr
    return [t["ref"] for t in json.loads(result.stdout)]


# --- create ------------------------------------------------------------------


def test_create_checks_with_a_dry_run_then_imports(tracker, mt):
    out = create(tracker, MILESTONE, ticket("M3-1", sort_order=1), ticket("M3-2", blocked_by=["M3-1"]))
    assert out["milestone"] == "M3"
    assert out["created"] == ["M3", "M3-1", "M3-2"]
    assert out["dry_run"] is False
    assert "FW" in out["stored"]
    calls = mt.calls()
    assert [c["argv"][0] for c in calls] == ["import", "import"]
    assert "--dry-run" in calls[0]["argv"] and "--dry-run" not in calls[1]["argv"]
    assert all("--json" in c["argv"] for c in calls)
    assert calls[1]["import"]["project"] == "FW"


def test_tickets_without_status_are_sent_as_todo(tracker, mt):
    create(tracker, MILESTONE, ticket("M3-1"), ticket("M3-2", status="backlog"))
    sent = {t["ref"]: t["status"] for t in mt.writes()[0]["import"]["tickets"]}
    assert sent == {"M3": "todo", "M3-1": "todo", "M3-2": "backlog"}


def test_create_dry_run_stores_nothing(tracker, mt):
    result = tracker("create", "-", "--dry-run", stdin=import_json(MILESTONE, ticket("M3-1")))
    assert result.returncode == 0, result.stderr
    assert "would create M3-1" in result.stdout
    assert mt.commands() == ["import"]
    assert mt.writes() == []


def test_create_refuses_an_existing_ref(tracker, mt, chain):
    result = tracker("create", "-", stdin=import_json(ticket("M3-9"), ticket("M3-2", title="Clobber")))
    assert result.returncode == 1
    assert "M3-2" in result.stderr and "already exists" in result.stderr
    assert mt.writes() == []
    show = json.loads(tracker("show", "M3-2", "--json").stdout)
    assert show["title"] == "Title M3-2"


def test_create_refuses_a_ref_twice_in_one_import(tracker, mt):
    result = tracker("create", "-", stdin=import_json(ticket("M3-1"), ticket("M3-1")))
    assert result.returncode == 1
    assert "M3-1" in result.stderr
    assert mt.calls() == []


def test_create_refuses_a_different_project_in_the_import(tracker, mt):
    result = tracker("create", "-", stdin=json.dumps({"project": "XY", "tickets": [ticket("M3-1")]}))
    assert result.returncode == 1
    assert "XY" in result.stderr and "FW" in result.stderr
    assert mt.calls() == []


# --- ready -------------------------------------------------------------------


def test_ready_lists_the_frontier_for_the_project(tracker, mt, chain):
    assert ready_refs(tracker) == ["M3-1"]
    assert mt.calls()[0]["argv"][:3] == ["ready", "--project", "FW"]


def test_ready_follows_moves_and_maps_blockers_to_refs(tracker, mt, chain):
    assert tracker("move", "M3-1", "in_review").returncode == 0
    result = tracker("ready", "--json")
    data = json.loads(result.stdout)
    assert [t["ref"] for t in data] == ["M3-2", "M3-3"]
    assert data[0]["blocked_by"] == ["M3-1"]
    assert data[0]["parent"] == "M3"


def test_ready_passes_the_milestone(tracker, mt, chain):
    assert ready_refs(tracker, "--milestone", "M3") == ["M3-1"]
    argv = mt.calls()[0]["argv"]
    assert argv[argv.index("--milestone") + 1] == "M3"


def test_ready_text_output(tracker, chain):
    result = tracker("ready")
    assert result.returncode == 0, result.stderr
    assert "M3-1" in result.stdout and "Title M3-1" in result.stdout


# --- move, note, PR, show ----------------------------------------------------


def test_move_addresses_the_ticket_by_key_and_ref(tracker, mt, chain):
    result = tracker("move", "M3-2", "in_progress", "--json")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "in_progress"
    assert mt.writes()[0]["argv"][:3] == ["move", "FW:M3-2", "in_progress"]


def test_note_is_read_back_as_a_dated_string(tracker, mt, chain):
    assert tracker("note", "M3-1", "Picked the cache design.").returncode == 0
    result = tracker("note", "M3-1", "Finished the first half.", "--json")
    assert result.returncode == 0, result.stderr
    notes = json.loads(result.stdout)["notes"]
    assert [n.split(": ", 1)[1] for n in notes] == ["Picked the cache design.", "Finished the first half."]
    assert all(re.match(r"\d{4}-\d{2}-\d{2}: ", n) for n in notes)
    assert mt.writes()[0]["argv"] == ["note", "FW:M3-1", "--json", "--", "Picked the cache design."]


def test_note_text_that_looks_like_a_flag_stays_text(tracker, mt, chain):
    result = tracker("note", "M3-1", "--model gpt was used", "--json")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["notes"][0].endswith(": --model gpt was used")
    assert mt.writes()[0]["argv"] == ["note", "FW:M3-1", "--json", "--", "--model gpt was used"]


def test_option_values_starting_with_a_dash_are_refused(tracker, mt, chain):
    result = tracker("ready", "--milestone=--project")
    assert result.returncode == 1 and "milestone" in result.stderr and "'-'" in result.stderr
    result = tracker("link-pr", "M3-2", "--", "-x")
    assert result.returncode == 1 and "pull request URL" in result.stderr
    assert mt.calls() == []


@pytest.mark.parametrize("ref", ["M3-1\n", "-M3", "M3 1"])
def test_refs_must_match_in_full(tracker, mt, chain, ref):
    result = tracker("show", "--", ref)
    assert result.returncode == 1 and "invalid ref" in result.stderr
    assert mt.calls() == []


@pytest.mark.parametrize("key", ["A", "AB1", "--json", "F W", "F-W", "FW\nX"])
def test_project_key_is_validated_on_read(tracker, mt, sandbox, key):
    write_config(sandbox.project_config, {"mintask": {"project": key}})
    result = tracker("ready")
    assert result.returncode == 1 and "invalid mintask project key" in result.stderr
    assert mt.calls() == []


def test_link_pr(tracker, mt, chain):
    url = "https://github.com/acme/app/pull/7"
    result = tracker("link-pr", "M3-2", url, "--json")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["pr_url"] == url
    argv = mt.writes()[0]["argv"]
    assert argv[:2] == ["link", "FW:M3-2"] and argv[argv.index("--pr") + 1] == url


def test_show_maps_keys_back_to_refs(tracker, chain):
    result = tracker("show", "M3-4", "--json")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "ref": "M3-4",
        "kind": "task",
        "title": "Title M3-4",
        "milestone": "M3",
        "parent": "M3",
        "sort_order": 4,
        "status": "todo",
        "priority": None,
        "due_date": None,
        "brief_path": None,
        "blocked_by": ["M3-2", "M3-3"],
        "body": "Body of M3-4.",
        "pr_url": None,
        "notes": [],
    }


@pytest.fixture
def board_ticket(tracker, mt, chain):
    """A ticket made on the board itself: it has no ref, only its board key."""
    state = json.loads(mt.state.read_text())
    project = state["projects"]["FW"]
    row = dict.fromkeys(project["tickets"][0]) | {
        "number": project["next"], "kind": "task", "title": "Made on the board", "body": "",
        "status": "backlog", "blocked_by": [], "notes": [],
    }
    project["next"] += 1
    project["tickets"].append(row)
    mt.state.write_text(json.dumps(state))
    return f"FW-{row['number']}"


def test_every_operation_takes_the_board_key_that_backlog_lists(tracker, mt, board_ticket):
    listed = json.loads(tracker("backlog", "--json").stdout)
    assert [t["ref"] for t in listed] == [board_ticket]
    mt.log.unlink()
    url = "https://github.com/acme/app/pull/7"
    for args in (["show", board_ticket], ["move", board_ticket, "todo"], ["note", board_ticket, "Hi."], ["link-pr", board_ticket, url]):
        result = tracker(*args, "--json")
        assert result.returncode == 0, result.stderr
        shown = json.loads(result.stdout)
        assert (shown["ref"], shown["title"]) == (board_ticket, "Made on the board")
    assert (shown["status"], shown["pr_url"], len(shown["notes"])) == ("todo", url, 1)
    assert {c["argv"][1] for c in mt.calls()} == {board_ticket}


@pytest.mark.parametrize("ref", ["FW-x", "FW-1a", "AB-1"])
def test_refs_that_only_resemble_a_board_key_stay_refs(tracker, mt, ref):
    create(tracker, dict(MILESTONE, ref=ref))
    result = tracker("show", ref, "--json")
    assert result.returncode == 0, result.stderr
    assert mt.calls()[-1]["argv"][1] == f"FW:{ref}"


def test_create_refuses_a_ref_that_reads_as_a_board_key(tracker, mt):
    result = tracker("create", "-", stdin=import_json(MILESTONE, ticket("FW-1")))
    assert result.returncode == 1
    assert "'FW-1'" in result.stderr and "board key" in result.stderr
    assert mt.calls() == []


def test_unknown_status_is_refused_before_mt_runs(tracker, mt, chain):
    result = tracker("move", "M3-1", "finished")
    assert result.returncode == 1
    assert "unknown status 'finished'" in result.stderr
    assert mt.calls() == []


def test_unknown_ref_passes_mt_error_through(tracker, chain):
    result = tracker("show", "M9-9")
    assert result.returncode == 1
    assert "M9-9" in result.stderr and "not found" in result.stderr


# --- project key -------------------------------------------------------------


def test_missing_project_key_says_how_to_set_it(tracker, mt, sandbox):
    (sandbox.project_config / "config.json").unlink()
    result = tracker("ready")
    assert result.returncode == 1
    assert "project key" in result.stderr and "set-project" in result.stderr
    assert mt.calls() == []


def test_set_project_saves_to_the_project_conf_and_drops_only_its_old_key(tracker, sandbox):
    write_config(sandbox.project_config, {"other": {"keep": True}, "mintask": {"project": "OLD", "more": 1}})
    result = tracker("set-project", "ab", "--json")
    assert result.returncode == 0, result.stderr
    conf = sandbox.project_config / "firstwright.conf"
    assert json.loads(result.stdout) == {"project": "AB", "path": str(conf)}
    assert conf.read_text() == f"{settings.PROJECT_HEAD}\n[tickets]\nmintask_project = AB\n"
    left = json.loads((sandbox.project_config / "config.json").read_text())
    assert left == {"other": {"keep": True}, "mintask": {"more": 1}}
    assert tracker("project").stdout.strip() == "AB"


def test_set_project_does_not_follow_a_link_out_of_the_project(tracker, sandbox):
    outside = sandbox.home / "elsewhere.conf"
    outside.write_text("# not the project's\n")
    sandbox.project_config.mkdir(exist_ok=True)
    (sandbox.project_config / "firstwright.conf").symlink_to(outside)
    result = tracker("set-project", "AB")
    assert result.returncode == 1 and "outside the project" in result.stderr
    assert outside.read_text() == "# not the project's\n"


def test_set_project_removes_a_config_that_held_nothing_else(tracker, sandbox):
    result = tracker("set-project", "AB")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"saved mintask project AB in {sandbox.project_config / 'firstwright.conf'}"
    assert [p.name for p in sandbox.project_config.iterdir()] == ["firstwright.conf"]


def test_set_project_keeps_the_users_comments_and_other_settings(tracker, sandbox):
    write_conf(sandbox.project_config, "# mine\n[tickets]\ntracker = mintask\nmintask_project = OLD  # our board\n\n[team]\ndesigner = off\n")
    config = sandbox.project_config / "config.json"
    config.write_text('{"other":1}')
    result = tracker("set-project", "AB")
    assert result.returncode == 0, result.stderr
    assert (sandbox.project_config / "firstwright.conf").read_text() == (
        "# mine\n[tickets]\ntracker = mintask\nmintask_project = AB  # our board\n\n[team]\ndesigner = off\n"
    )
    assert config.read_text() == '{"other":1}'  # nothing of ours in it, so not even its spacing changes


def test_set_project_leaves_an_unreadable_conf_and_the_old_key_alone(tracker, sandbox):
    conf = sandbox.project_config / "firstwright.conf"
    conf.write_bytes(b"\xff\xfe")
    result = tracker("set-project", "AB")
    assert result.returncode == 1
    assert result.stderr.startswith("error: ") and "not UTF-8" in result.stderr
    assert conf.read_bytes() == b"\xff\xfe"
    assert tracker("project").stdout.strip() == "FW"


def test_project_key_places_from_strongest_to_weakest(tracker, sandbox):
    write_conf(sandbox.project_config, "[tickets]\nmintask_project = pconf\n")
    write_config(sandbox.project_config, {"mintask": {"project": "PJSON"}})
    write_conf(sandbox.user_config, "[tickets]\nmintask_project = UCONF\n")
    write_config(sandbox.user_config, {"mintask": {"project": "UJSON"}})
    for folder, name, key in (
        (sandbox.project_config, "firstwright.conf", "PCONF"),
        (sandbox.project_config, "config.json", "PJSON"),
        (sandbox.user_config, "firstwright.conf", "UCONF"),
        (sandbox.user_config, "config.json", "UJSON"),
    ):
        assert tracker("project").stdout.strip() == key
        (folder / name).unlink()
    assert "set-project" in tracker("project").stderr


@pytest.mark.parametrize(
    "content",
    [b"", b"[tickets]\nmintask_project =\n", b"[tickets\nmintask_project = AB\n", b"[tickets]\nmintask_project: AB\n", b"\xff\xfe\x00"],
)
def test_an_empty_or_broken_conf_leaves_the_choice_to_the_next_place(tracker, sandbox, content):
    (sandbox.project_config / "firstwright.conf").write_bytes(content)
    assert tracker("project").stdout.strip() == "FW"


@pytest.mark.parametrize("content", ["", "{broken", "[]", '{"mintask": {"project": " "}}', '{"mintask": "FW"}'])
def test_an_empty_or_broken_project_config_leaves_the_choice_to_the_user(tracker, sandbox, content):
    (sandbox.project_config / "config.json").write_text(content)
    write_conf(sandbox.user_config, "[tickets]\nmintask_project = USR\n")
    assert tracker("project").stdout.strip() == "USR"


@pytest.mark.parametrize("key", ["A", "ABCDEFG", "AB1", "A-B"])
def test_set_project_refuses_keys_mintask_rejects(tracker, sandbox, key):
    config = sandbox.project_config / "config.json"
    before = config.read_text() if config.exists() else None
    result = tracker("set-project", key)
    assert result.returncode != 0
    assert (config.read_text() if config.exists() else None) == before


def test_set_project_refuses_to_overwrite_a_malformed_config(tracker, sandbox):
    (sandbox.project_config / "config.json").write_text("{broken")
    result = tracker("set-project", "AB")
    assert result.returncode == 1
    assert (sandbox.project_config / "config.json").read_text() == "{broken"


def test_project_file_wins_over_user_file(tracker, sandbox):
    write_config(sandbox.user_config, {"mintask": {"project": "USR"}})
    assert tracker("project").stdout.strip() == "FW"
    (sandbox.project_config / "config.json").unlink()
    assert tracker("project").stdout.strip() == "USR"
    xdg = sandbox.home / "xdg"
    write_config(xdg / "firstwright", {"mintask": {"project": "XDG"}})
    assert tracker("project", env={"XDG_CONFIG_HOME": str(xdg)}).stdout.strip() == "XDG"


# --- mt missing or failing ---------------------------------------------------


def test_mt_missing_is_a_clear_error(tracker, tmp_path):
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    result = tracker("create", "-", stdin=import_json(MILESTONE), path=str(empty))
    assert result.returncode == 1
    assert "mt" in result.stderr and "not found" in result.stderr
    assert "Traceback" not in result.stderr


def test_mt_failing_changes_nothing(tracker, mt):
    result = tracker(
        "create", "-", stdin=import_json(MILESTONE, ticket("M3-1")), env={"FAKE_MT_FAIL": "1"}
    )
    assert result.returncode == 1
    assert "mt login" in result.stderr
    assert mt.writes() == []
    assert "Traceback" not in result.stderr


# --- skills ------------------------------------------------------------------


def test_backlog_lists_backlog_tickets_and_milestone_filter(tracker, mt):
    create(
        tracker,
        MILESTONE,
        ticket("M3-1", sort_order=1, status="backlog", priority="high"),
        ticket("M3-2", sort_order=2, status="todo"),
    )
    create(
        tracker,
        dict(MILESTONE, ref="M4", milestone="M4", title="Other"),
        ticket("M4-1", milestone="M4", parent="M4", sort_order=1, status="backlog"),
    )
    mt.log.unlink()

    all_out = tracker("backlog", "--json")
    assert all_out.returncode == 0, all_out.stderr
    assert [t["ref"] for t in json.loads(all_out.stdout)] == ["M3-1", "M4-1"]

    m3_out = tracker("backlog", "--milestone", "M3")
    assert m3_out.returncode == 0, m3_out.stderr
    assert "M3-1" in m3_out.stdout and "M4-1" not in m3_out.stdout
    assert mt.writes() == []


def test_tracker_skill_names_the_script_and_every_operation():
    text = SKILL.read_text(encoding="utf-8")
    assert text.startswith("---\nname: tracker\n")
    assert "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_mintask.py" in text
    for command in ("create", "ready", "backlog", "move", "note", "link-pr", "show", "set-project"):
        assert command in text
    assert "—" not in text and "/Users/" not in text


def test_make_tickets_loads_add_on_trackers_by_skill_name():
    text = (PLUGIN_ROOT / "skills" / "make-tickets" / "SKILL.md").read_text(encoding="utf-8")
    assert "firstwright-<tracker>:tracker" in text
    assert "firstwright-mintask/" not in text
    setup = (PLUGIN_ROOT / "skills" / "setup" / "SKILL.md").read_text(encoding="utf-8")
    assert "mintask" in setup and "firstwright-mintask" in setup
