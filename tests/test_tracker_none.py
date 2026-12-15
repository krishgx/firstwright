"""The none tracker: one Markdown file per milestone in `.firstwright/tickets/`."""

import json
import os
import re
import subprocess
import sys

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

SCRIPT = SCRIPTS_DIR / "tracker_none.py"
SKILL_DIR = PLUGIN_ROOT / "skills" / "make-tickets"
_PASSTHROUGH = ("PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL")


@pytest.fixture
def tracker(sandbox):
    """Run tracker_none.py with arguments in the sandbox project."""

    def run(*args, stdin=""):
        env = {k: os.environ[k] for k in _PASSTHROUGH if k in os.environ}
        env.update(
            HOME=str(sandbox.home),
            USERPROFILE=str(sandbox.home),
            CLAUDE_PLUGIN_ROOT=str(PLUGIN_ROOT),
            CLAUDE_PROJECT_DIR=str(sandbox.project),
        )
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            input=stdin,
            capture_output=True,
            text=True,
            env=env,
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
        "status": "todo",
        "body": f"Body of {ref}.",
    }
    base.update(fields)
    return base


def import_json(*tickets, project="FW"):
    return json.dumps({"project": project, "tickets": list(tickets)})


MILESTONE = {
    "ref": "M3",
    "kind": "milestone",
    "title": "Offline mode",
    "milestone": "M3",
    "sort_order": 0,
    "status": "todo",
    "due_date": "2026-12-19",
    "brief_path": "notes/plans/offline-spec.md",
    "body": "Goal: work offline.\n\n- M3-1: Cache\n- M3-2: Sync",
}


def create(tracker, *tickets):
    result = tracker("create", "-", "--json", stdin=import_json(*tickets))
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def ready_refs(tracker, *args):
    result = tracker("ready", "--json", *args)
    assert result.returncode == 0, result.stderr
    return [t["ref"] for t in json.loads(result.stdout)]


def milestone_file(sandbox, name="M3"):
    return sandbox.project / ".firstwright" / "tickets" / f"{name}.md"


@pytest.fixture
def chain(tracker):
    """M3 with 1 <- 2, 1 <- 3, and 4 blocked by 2 and 3."""
    create(
        tracker,
        MILESTONE,
        ticket("M3-1", sort_order=1, priority="high", due_date="2026-12-19"),
        ticket("M3-2", sort_order=2, blocked_by=["M3-1"]),
        ticket("M3-3", sort_order=3, blocked_by=["M3-1"]),
        ticket("M3-4", sort_order=4, blocked_by=["M3-2", "M3-3"], priority="low"),
    )


# --- create ------------------------------------------------------------------


def test_create_writes_one_readable_file_with_blocked_by_lines(tracker, sandbox):
    out = create(
        tracker,
        MILESTONE,
        ticket("M3-1", sort_order=1),
        ticket("M3-2", sort_order=2, blocked_by=["M3-1"]),
    )
    assert out["created"] == ["M3", "M3-1", "M3-2"]
    path = milestone_file(sandbox)
    assert out["path"] == str(path)
    text = path.read_text(encoding="utf-8")
    assert text.count("# M3: Offline mode") == 1
    assert "## M3-1: Title M3-1" in text
    assert "## M3-2: Title M3-2" in text
    assert "- Blocked by: M3-1" in text
    assert "Body of M3-2." in text


def test_create_reads_import_from_a_file(tracker, sandbox, tmp_path):
    source = tmp_path / "import.json"
    source.write_text(import_json(MILESTONE, ticket("M3-1", sort_order=1)))
    result = tracker("create", str(source))
    assert result.returncode == 0, result.stderr
    assert "M3-1" in result.stdout
    assert milestone_file(sandbox).exists()


def test_dry_run_writes_nothing(tracker, sandbox):
    result = tracker("create", "-", "--dry-run", stdin=import_json(MILESTONE))
    assert result.returncode == 0, result.stderr
    assert "M3" in result.stdout
    assert not milestone_file(sandbox).exists()


def test_show_returns_the_full_ticket_shape(tracker, chain):
    result = tracker("show", "M3-1", "--json")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data == {
        "ref": "M3-1",
        "kind": "task",
        "title": "Title M3-1",
        "milestone": "M3",
        "parent": "M3",
        "sort_order": 1,
        "status": "todo",
        "priority": "high",
        "due_date": "2026-12-19",
        "brief_path": None,
        "blocked_by": [],
        "body": "Body of M3-1.",
        "pr_url": None,
        "notes": [],
    }


# --- ready frontier ----------------------------------------------------------


def test_frontier_starts_with_unblocked_slices_only(tracker, chain):
    assert ready_refs(tracker) == ["M3-1"]


def test_blocker_in_todo_keeps_ticket_off_the_frontier(tracker, chain):
    assert tracker("move", "M3-1", "in_progress").returncode == 0
    assert ready_refs(tracker) == []


def test_blocker_in_review_or_done_clears_it(tracker, chain):
    assert tracker("move", "M3-1", "in_review").returncode == 0
    assert ready_refs(tracker) == ["M3-2", "M3-3"]
    assert tracker("move", "M3-2", "done").returncode == 0
    assert ready_refs(tracker) == ["M3-3"]
    assert tracker("move", "M3-3", "in_review").returncode == 0
    assert ready_refs(tracker) == ["M3-4"]


def test_backlog_tickets_are_not_ready(tracker):
    create(tracker, MILESTONE, ticket("M3-1", sort_order=1, status="backlog"))
    assert ready_refs(tracker) == []


def test_backlog_lists_backlog_tickets_and_supports_milestone_filter(tracker):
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
    all_out = tracker("backlog", "--json")
    assert all_out.returncode == 0, all_out.stderr
    assert [t["ref"] for t in json.loads(all_out.stdout)] == ["M3-1", "M4-1"]

    m3_out = tracker("backlog", "--milestone", "M3")
    assert m3_out.returncode == 0, m3_out.stderr
    assert "M3-1" in m3_out.stdout and "M4-1" not in m3_out.stdout


def test_preamble_before_first_heading_is_preserved_on_save(tracker, sandbox):
    create(tracker, MILESTONE, ticket("M3-1", sort_order=1))
    path = milestone_file(sandbox)
    original = path.read_text(encoding="utf-8")
    preamble_note = "Custom project notes before the first ticket."
    path.write_text(preamble_note + "\n\n" + original, encoding="utf-8")

    result = tracker("move", "M3-1", "in_progress")
    assert result.returncode == 0, result.stderr
    updated = path.read_text(encoding="utf-8")
    assert updated.startswith(preamble_note + "\n\n")
    assert "- Status: in_progress" in updated


def test_ready_text_output_and_milestone_filter(tracker, chain):
    create(
        tracker,
        dict(MILESTONE, ref="M4", milestone="M4", title="Other"),
        ticket("M4-1", milestone="M4", parent="M4", sort_order=1),
    )
    result = tracker("ready")
    assert result.returncode == 0, result.stderr
    assert "M3-1" in result.stdout and "M4-1" in result.stdout
    assert ready_refs(tracker, "--milestone", "M4") == ["M4-1"]


# --- move, note, PR ----------------------------------------------------------


def test_move_updates_the_file(tracker, chain, sandbox):
    result = tracker("move", "M3-2", "in_progress", "--json")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["status"] == "in_progress"
    section = milestone_file(sandbox).read_text().split("## M3-2:")[1].split("## M3-3:")[0]
    assert "- Status: in_progress" in section


def test_note_is_appended_and_read_back(tracker, chain, sandbox):
    assert tracker("note", "M3-1", "Picked the cache design.").returncode == 0
    assert tracker("note", "M3-1", "Finished the first half.").returncode == 0
    data = json.loads(tracker("show", "M3-1", "--json").stdout)
    assert [n.split(": ", 1)[1] for n in data["notes"]] == [
        "Picked the cache design.",
        "Finished the first half.",
    ]
    assert re.match(r"\d{4}-\d{2}-\d{2}: ", data["notes"][0])
    assert data["body"] == "Body of M3-1."
    assert "Picked the cache design." in milestone_file(sandbox).read_text()


def test_link_pr(tracker, chain, sandbox):
    url = "https://github.com/acme/app/pull/7"
    result = tracker("link-pr", "M3-2", url, "--json")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["pr_url"] == url
    assert f"- PR: {url}" in milestone_file(sandbox).read_text()


# --- hand edits --------------------------------------------------------------


def test_round_trip_after_hand_edit(tracker, chain, sandbox):
    path = milestone_file(sandbox)
    text = path.read_text()
    # A person marks M3-1 done, drops M3-3 as a blocker of M3-4 and edits a body.
    text = text.replace(
        "## M3-1: Title M3-1\n\n- Kind: task\n- Parent: M3\n- Status: todo",
        "## M3-1: Title M3-1\n\n- Kind: task\n- Parent: M3\n- Status: done",
    )
    text = text.replace("- Blocked by: M3-2, M3-3", "- Blocked by: M3-2")
    text = text.replace("Body of M3-2.", "Body of M3-2.\n\nWith a second paragraph.")
    path.write_text(text)

    assert ready_refs(tracker) == ["M3-2", "M3-3"]
    assert tracker("move", "M3-2", "done").returncode == 0
    assert ready_refs(tracker) == ["M3-3", "M3-4"]
    data = json.loads(tracker("show", "M3-2", "--json").stdout)
    assert data["body"] == "Body of M3-2.\n\nWith a second paragraph."
    assert data["status"] == "done"
    # Writing it back changes only what the command changed.
    assert path.read_text() == text.replace(
        "## M3-2: Title M3-2\n\n- Kind: task\n- Parent: M3\n- Status: todo",
        "## M3-2: Title M3-2\n\n- Kind: task\n- Parent: M3\n- Status: done",
    )


def test_blocked_by_none_and_case_insensitive_fields(tracker, chain, sandbox):
    path = milestone_file(sandbox)
    text = path.read_text().replace("- Blocked by: M3-1\n", "- blocked by: None\n", 1)
    path.write_text(text)
    assert ready_refs(tracker) == ["M3-1", "M3-2"]


# --- errors ------------------------------------------------------------------


def test_duplicate_ref_is_refused(tracker, chain, sandbox):
    before = milestone_file(sandbox).read_text()
    result = tracker("create", "-", stdin=import_json(ticket("M3-2", sort_order=9)))
    assert result.returncode == 1
    assert "M3-2" in result.stderr and "already exists" in result.stderr
    assert milestone_file(sandbox).read_text() == before


def test_duplicate_ref_within_one_import_is_refused(tracker, sandbox):
    result = tracker("create", "-", stdin=import_json(ticket("M3-1"), ticket("M3-1")))
    assert result.returncode == 1
    assert "M3-1" in result.stderr
    assert not milestone_file(sandbox).exists()


@pytest.mark.parametrize(
    "args",
    [("move", "M9-9", "done"), ("note", "M9-9", "x"), ("link-pr", "M9-9", "https://x"), ("show", "M9-9")],
)
def test_unknown_ref_is_a_clear_error(tracker, chain, args):
    result = tracker(*args)
    assert result.returncode == 1
    assert "unknown ticket M9-9" in result.stderr


def test_unknown_status_is_a_clear_error(tracker, chain):
    result = tracker("move", "M3-1", "finished")
    assert result.returncode == 1
    assert "unknown status 'finished'" in result.stderr
    assert "in_review" in result.stderr


def test_unknown_blocker_in_import_is_refused(tracker, sandbox):
    result = tracker("create", "-", stdin=import_json(ticket("M3-1", blocked_by=["M3-7"])))
    assert result.returncode == 1
    assert "M3-7" in result.stderr
    assert not milestone_file(sandbox).exists()


@pytest.mark.parametrize(
    "bad",
    [
        {"status": "started"},
        {"kind": "epic"},
        {"priority": "urgent"},
        {"due_date": "next week"},
        {"milestone": "../escape"},
    ],
)
def test_invalid_import_fields_are_refused(tracker, sandbox, bad):
    result = tracker("create", "-", stdin=import_json(ticket("M3-1", **bad)))
    assert result.returncode == 1
    assert result.stderr.startswith("error: ")
    assert not (sandbox.project / ".firstwright").exists() or not any(
        (sandbox.project / ".firstwright").rglob("*.md")
    )


def test_malformed_json_is_a_clear_error(tracker):
    result = tracker("create", "-", stdin="{not json")
    assert result.returncode == 1
    assert "JSON" in result.stderr


# --- the make-tickets skill --------------------------------------------------


def test_make_tickets_skill_is_portable():
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: make-tickets\n")
    assert "tracker_none.py" in text
    assert not re.search(r"(^|[\s`(])mt ", text)
    assert "allowed-tools" not in text
    assert "/Users/" not in text
    assert "krish" not in text.lower()
    assert "—" not in text
    assert ".scratch/" not in text
    assert (SKILL_DIR / "LICENSE-to-tickets").exists()


def test_tracker_docs_have_no_em_dashes():
    for name in ("contract.md", "none.md"):
        text = (PLUGIN_ROOT / "trackers" / name).read_text(encoding="utf-8")
        assert "—" not in text
        assert "/Users/" not in text
