"""Portable skill folders on their own, as `npx skills add` copies them into a project."""

import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from conftest import REPO_ROOT

SKILLS = REPO_ROOT / ".agents" / "skills"
# What Claude Code fills in inside a skill. Other tools leave it as it is.
PLACEHOLDER = re.compile(r"\$\{?(?:CLAUDE_|ARGUMENTS|user_config)|(?:^|\s)!`")
COMMAND = re.compile(r'python3 "<folder of (?:this file|SKILL\.md)>/([^"]+)"')


@pytest.fixture
def copy_skill(tmp_path):
    return lambda name: shutil.copytree(SKILLS / name, tmp_path / "other place" / name)


@pytest.fixture
def run(tmp_path):
    """Run a copied script with a bare environment, so nothing leads Python back to the repository."""
    home = tmp_path / "home"
    home.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for who in ("AUTHOR", "COMMITTER"):
        env.update({f"GIT_{who}_NAME": "Test", f"GIT_{who}_EMAIL": "test@example.com"})

    def call(*command, cwd):
        command = [str(part) for part in command]
        if command[0].endswith(".py"):
            command = [sys.executable, "-E", "-s", *command]
        proc = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, timeout=60, check=False)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        return proc.stdout

    return call


def _files(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("path", sorted(p for p in SKILLS.rglob("*") if p.is_file()), ids=lambda p: str(p.relative_to(SKILLS)))
def test_no_portable_file_needs_claude_code_to_fill_it_in(path):
    text = path.read_text(encoding="utf-8")
    found = PLACEHOLDER.search(text) if path.suffix == ".md" else re.search(r"\$\{(?:CLAUDE_|user_config)", text)
    assert not found, found


@pytest.mark.parametrize("path", sorted(SKILLS.rglob("*.md")), ids=lambda p: str(p.relative_to(SKILLS)))
def test_no_portable_text_sends_the_user_to_a_claude_code_command(path):
    """Only the setup skill may, because it tells Claude Code users where to go."""
    if path.relative_to(SKILLS).parts[0] == "firstwright-setup":
        pytest.skip("names the command of each tool")
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"\bfirstwright:[a-z]", text)
    assert "auto-loaded" not in text  # only firstwright's hooks load notes


@pytest.mark.parametrize("name", ["handoff", "make-tickets", "merge-worktree", "firstwright-setup"])
def test_every_file_a_skill_names_is_in_its_own_folder(name):
    commands = [rel for doc in (SKILLS / name).rglob("*.md") for rel in COMMAND.findall(doc.read_text(encoding="utf-8"))]
    assert commands
    text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    for rel in {*commands, *re.findall(r"`<folder of this file>/([^`\"]+)`", text)}:
        assert (SKILLS / name / rel).is_file(), rel


def test_make_tickets_says_that_the_tracker_is_none_and_offers_no_add_on():
    folder = SKILLS / "make-tickets"
    assert "tracker is `none`" in (folder / "SKILL.md").read_text(encoding="utf-8")
    for doc in folder.rglob("*.md"):
        text = doc.read_text(encoding="utf-8")
        assert not re.search(r"add-on|mintask|\bmt\b|adapter", text, re.IGNORECASE), doc


def test_make_tickets_works_from_its_own_folder(copy_skill, run, tmp_path):
    skill = copy_skill("make-tickets")
    shipped = _files(skill)
    project = tmp_path / "my project"
    project.mkdir()
    base = {"milestone": "M1", "body": "Text."}
    tickets = [
        {**base, "ref": "M1", "kind": "milestone", "title": "Plan", "sort_order": 0},
        {**base, "ref": "M1-1", "title": "First", "parent": "M1", "sort_order": 1},
        {**base, "ref": "M1-2", "title": "Second", "parent": "M1", "sort_order": 2, "blocked_by": ["M1-1"]},
    ]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"tickets": tickets}), encoding="utf-8")
    tracker = skill / "scripts" / "tracker_none.py"

    def ready():
        return [ticket["ref"] for ticket in json.loads(run(tracker, "ready", "--json", cwd=project))]

    run(tracker, "create", plan, cwd=project)
    assert (project / ".firstwright" / "tickets" / "M1.md").is_file()
    assert ready() == ["M1-1"]
    run(tracker, "move", "M1-1", "in_review", cwd=project)
    assert ready() == ["M1-2"]
    assert _files(skill) == shipped


def test_handoff_files_a_note_from_its_own_folder(copy_skill, run, tmp_path):
    skill = copy_skill("handoff")
    shipped = _files(skill)
    draft = tmp_path / ".firstwright" / "handoff-draft.md"
    draft.parent.mkdir()
    draft.write_text("Next: ship it.", encoding="utf-8")
    run(skill / "scripts" / "save_handoff.py", cwd=tmp_path)
    assert (tmp_path / ".firstwright" / "handoff.md").read_text(encoding="utf-8") == "Next: ship it.\n"
    assert _files(skill) == shipped


def test_merge_worktree_works_from_its_own_folder_and_moves_the_ticket(copy_skill, run, tmp_path):
    skill = copy_skill("merge-worktree")
    shipped = _files(skill)
    main, worktree = tmp_path / "main checkout", tmp_path / "agent work"
    main.mkdir()
    (main / "a.txt").write_text("one\n", encoding="utf-8")
    tickets = [
        {"ref": "M1", "kind": "milestone", "title": "Plan", "milestone": "M1"},
        {"ref": "M1-1", "title": "First", "milestone": "M1", "parent": "M1", "status": "in_progress"},
    ]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"tickets": tickets}), encoding="utf-8")
    run(skill / "scripts" / "tracker_none.py", "create", plan, cwd=main)
    board = main / ".firstwright" / "tickets" / "M1.md"
    run("git", "init", "-q", "-b", "main", cwd=main)
    run("git", "add", "-A", cwd=main)
    run("git", "commit", "-q", "-m", "init", cwd=main)
    run("git", "worktree", "add", "-q", "-b", "fw/M1-1", worktree, cwd=main)
    (worktree / "a.txt").write_text("two\n", encoding="utf-8")
    script = skill / "scripts" / "merge_worktree.py"

    assert "dry run" in run(script, "--dry-run", worktree, cwd=main)
    assert (main / "a.txt").read_text(encoding="utf-8") == "one\n"
    assert worktree.is_dir()

    run(script, worktree, cwd=main)
    assert (main / "a.txt").read_text(encoding="utf-8") == "two\n"
    assert not worktree.exists()
    assert "- Status: in_review" in board.read_text(encoding="utf-8")
    assert _files(skill) == shipped


@pytest.mark.parametrize("folder", sorted(SKILLS.glob("*/scripts")), ids=lambda path: path.parent.name)
def test_the_scripts_of_a_skill_load_with_only_their_own_folder(folder, tmp_path):
    names = [path.stem for path in folder.glob("*.py")]
    code = f"import sys; sys.path.insert(0, {str(folder)!r}); [__import__(name) for name in {names!r}]"
    done = subprocess.run([sys.executable, "-B", "-I", "-c", code], cwd=tmp_path, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
