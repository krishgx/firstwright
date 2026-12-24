"""The handoff note lives in the main checkout, one per branch, so it outlives the worktree that wrote it."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys

import pytest

from conftest import REPO_ROOT, SCRIPTS_DIR

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fwlib


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "adapters" / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


@pytest.fixture
def main(tmp_path):
    folder = tmp_path / "main"
    folder.mkdir()
    _git(folder, "init", "-q", "-b", "main")
    _git(folder, "commit", "-q", "--allow-empty", "-m", "start")
    return folder


def _worktree(main, name, branch):
    folder = main.parent / name
    _git(main, "worktree", "add", "-q", *(["-b", branch] if branch else ["--detach"]), str(folder))
    return folder


def _note(main, branch, text, day=1):
    return _write(main / ".firstwright" / "handoffs" / "branches" / f"{branch}.md", text, day)


def _write(path, text, day=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    stamp = 1_800_000_000 + day * 86_400
    os.utime(path, (stamp, stamp))
    return path


def _collect(folder, cap=2_500):
    return fwlib.collect_handoff("# Handoff", cap, folder)


def test_each_branch_loads_its_own_note(main):
    one, two = _worktree(main, "one", "feat/one"), _worktree(main, "two", "feat/two")
    _note(main, "feat/one", "Note one.", day=1)
    _note(main, "main", "Note main.", day=3)
    _note(main, "feat/two", "Note two.", day=2)
    assert [_collect(f)[0] for f in (one, two, main)] == ["# Handoff\nNote one.", "# Handoff\nNote two.", "# Handoff\nNote main."]


def test_a_note_outlives_its_worktree_and_branch(main):
    old = _worktree(main, "old", "feat/old")
    path = _note(main, "feat/old", "Next: ship it.", day=2)
    _note(main, "feat/older", "older", day=1)
    _git(main, "worktree", "remove", "--force", str(old))
    _git(main, "branch", "-D", "feat/old")
    new = _worktree(main, "new", "feat/new")
    whole, pointer = _collect(new)
    assert whole.endswith("\nNext: ship it.")
    for text in (whole, pointer, _collect(new, cap=5)[1]):
        assert "`feat/new`" in text and "`feat/old`, 2027-01-1" in text and "only to continue that work" in text
    assert _collect(new, cap=5)[0] == "" and str(path) in pointer and "ship it" not in pointer


def test_a_long_note_of_the_branch_is_pointed_to(main):
    path = _note(main, "main", "n" * 3_000)
    whole, pointer = _collect(main)
    assert whole == "" and str(path) in pointer and "read the whole file and catch up" in pointer


def test_detached_checkouts_with_the_same_folder_name_keep_their_own_notes(main, run_script):
    one, two = _worktree(main, "1a/app", None), _worktree(main, "3c/app", None)
    _note(main, "main", "Note main.")
    assert "`main`" in _collect(one)[1]
    for tree, text in ((one, "Task one."), (two, "Task two.")):
        assert _save(run_script, tree, text).code == 0
    assert [_collect(tree)[0] for tree in (one, two)] == ["# Handoff\nTask one.", "# Handoff\nTask two."]


def test_no_git_and_no_notes_still_work(tmp_path, main):
    assert _collect(tmp_path) == ("", "") == _collect(main)
    _write(tmp_path / ".firstwright" / "handoff.md", "Plain folder.")
    assert "Plain folder." in _collect(tmp_path)[0]


def test_a_note_in_the_old_place_is_still_found(main):
    tree = _worktree(main, "tree", "feat/tree")
    _write(main / ".firstwright" / "handoff.md", "Old main note.", day=1)
    assert "Old main note." in _collect(main)[0]
    pointer = _collect(tree)[1]
    assert str(main / ".firstwright" / "handoff.md") in pointer and "main checkout" in pointer
    # A session that could not write to the main checkout saved it here: newer than its branch note, so it wins.
    _note(main, "feat/tree", "Branch note.", day=2)
    assert "Branch note." in _collect(tree)[0]
    _write(tree / ".firstwright" / "handoff.md", "Saved here.", day=3)
    _note(main, "feat/other", "Other.", day=4)
    assert "Saved here." in _collect(tree)[0]


@pytest.mark.parametrize("old_place", [True, False])
def test_the_main_checkout_hears_about_a_newer_note(main, old_place):
    if old_place:
        _write(main / ".firstwright" / "handoff.md", "Earlier milestone.", day=1)
    else:
        _note(main, "main", "Earlier milestone.", day=1)
    path = _note(main, "feat/new", "SECRET-BODY", day=2)
    for text in (_collect(main)[0], _collect(main, cap=5)[1]):
        assert "newer note" in text and str(path) in text and "SECRET-BODY" not in text
    assert "Earlier milestone." in _collect(main)[0]


def test_an_archived_note_is_never_offered(main):
    _write(main / ".firstwright" / "handoffs" / "2026-12-24-M10.md", "Archived.")
    assert _collect(main) == ("", "")


@pytest.mark.parametrize("kind", ["bare", "submodule"])
def test_a_note_outlives_its_worktree_without_a_main_checkout(tmp_path, main, run_script, kind):
    if kind == "bare":
        repo = tmp_path / "bare.git"
        _git(tmp_path, "clone", "-q", "--bare", str(main), str(repo))
    else:
        repo = tmp_path / "super" / "sub"
        _git(tmp_path, "init", "-q", "-b", "main", "super")
        _git(repo.parent, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(main), "sub")
        assert _save(run_script, repo, "Note of the submodule.").code == 0
        assert "Note of the submodule." in _collect(repo)[0]
    folder = tmp_path / "tree"
    _git(repo, "worktree", "add", "-q", "-b", "feat/one", str(folder))
    out = _save(run_script, folder, "Note of the worktree.")
    assert out.code == 0 and "warning" not in out.stdout
    assert _collect(folder)[0] == "# Handoff\nNote of the worktree."
    _git(repo, "worktree", "remove", "--force", str(folder))
    _git(repo, "worktree", "add", "-q", "-b", "feat/two", str(tmp_path / "next"))
    whole = _collect(tmp_path / "next")[0]
    assert whole.endswith("Note of the worktree.") and "`feat/one`" in whole


def test_every_tool_shows_the_note_after_the_worktree_is_gone(main, run_script, monkeypatch, tmp_path):
    old = _worktree(main, "old", "feat/old")
    _note(main, "feat/old", "Next: ship it.")
    shutil.rmtree(old)
    new = _worktree(main, "new", "feat/new")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    out = run_script("session_start.py", {"source": "startup", "session_id": "s"}, env={"CLAUDE_PROJECT_DIR": str(new)})
    contexts = [
        json.loads(out.stdout)["hookSpecificOutput"]["additionalContext"],
        _load("codex_hooks_note", "codex/codex_hooks.py").build_session_context(str(new)),
        _load("agy_hooks_note", "antigravity/agy_hooks.py").build_session_context(str(new)),
    ]
    for ctx in contexts:
        assert "Next: ship it." in ctx and "`feat/old`" in ctx


# --- save_handoff.py: files the note that the session wrote ---------------------


def _save(run_script, folder, text=None):
    if text is not None:
        _write(folder / ".firstwright" / "handoff-draft.md", text)
    return run_script("save_handoff.py", cwd=folder)


def _tree(folder):
    root = folder / ".firstwright"
    return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in root.rglob("*.md")}


def test_save_files_the_note_in_the_main_checkout_and_archives_the_earlier_ones(main, run_script):
    tree = _worktree(main, "tree", "feat/tree")
    _write(tree / ".firstwright" / "handoff.md", "Old place.")
    out = _save(run_script, tree, "First.")
    note = main / ".firstwright" / "handoffs" / "branches" / "feat" / "tree.md"
    assert out.code == 0 and f"saved: {note}" in out.stdout and "warning" not in out.stdout
    assert _tree(tree) == {}
    assert _collect(tree)[0] == "# Handoff\nFirst."
    for text in ("Second.", "Third."):
        os.utime(note, (1_800_000_000, 1_800_000_000))
        assert _save(run_script, tree, text).code == 0
    archive = "handoffs/2027-01-1"
    kept = _tree(main)
    assert kept.pop("handoffs/branches/feat/tree.md") == "Third.\n"
    assert all(name.startswith(archive) and "-feat-tree" in name for name in kept)
    assert sorted(kept.values()) == ["First.\n", "Old place.\n", "Second.\n"]


def test_save_from_a_subfolder_and_in_the_main_checkout(main, run_script):
    (main / "src").mkdir()
    _write(main / ".firstwright" / "handoff-draft.md", "Main note.")
    assert _save(run_script, main / "src").code == 0
    assert _tree(main) == {"handoffs/branches/main.md": "Main note.\n"}


def test_save_without_git_keeps_the_note_in_the_project(tmp_path, run_script):
    assert _save(run_script, tmp_path, "One.").code == 0
    out = _save(run_script, tmp_path, "Two.")
    assert out.code == 0 and "warning" not in out.stdout
    kept = _tree(tmp_path)
    assert kept.pop("handoff.md") == "Two.\n" and list(kept.values()) == ["One.\n"]


def test_save_keeps_the_note_here_when_the_main_checkout_refuses(main, run_script):
    tree = _worktree(main, "tree", "feat/tree")
    main.chmod(0o555)
    try:
        out = _save(run_script, tree, "Kept.")
    finally:
        main.chmod(0o755)
    assert out.code == 0 and "cannot write to the main checkout" in out.stdout and "lost when this worktree is deleted" in out.stdout
    assert _tree(tree) == {"handoff.md": "Kept.\n"}
    assert "Kept." in _collect(tree)[0]


def test_save_without_a_draft_changes_nothing(main, run_script):
    _note(main, "main", "Stays.")
    for text in (None, "  \n"):
        out = _save(run_script, main, text)
        assert out.code == 1 and "handoff-draft.md first" in out.stderr
    assert _tree(main)["handoffs/branches/main.md"] == "Stays."
