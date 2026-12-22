"""Tests for worktree_setup.py (.worktreeinclude copy, worktree_setup command, dry-run, merge compat)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

SETUP_SCRIPT = SCRIPTS_DIR / "worktree_setup.py"
MERGE_SCRIPT = SCRIPTS_DIR / "merge_worktree.py"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")
    (repo / ".gitignore").write_text(".env\n.env.local\napps/**/.env*\n.venv/\n.firstwright/worktrees/\n", encoding="utf-8")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", ".gitignore", "README.md")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


def _run_setup(repo: Path, home: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT),
        "CLAUDE_PROJECT_DIR": str(repo),
    }
    return subprocess.run(
        [sys.executable, str(SETUP_SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=str(cwd or repo),
        check=False,
    )


def test_create_copies_worktreeinclude_runs_setup_and_merges_cleanly(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    repo = _init_repo(tmp_path)

    (repo / ".env").write_text("API_KEY=local-only\n", encoding="utf-8")
    (repo / "apps" / "web").mkdir(parents=True)
    (repo / "apps" / "web" / ".env.local").write_text("WEB=1\n", encoding="utf-8")
    (repo / ".worktreeinclude").write_text("# ignored env files\n\n.env\napps/**/.env.local\n", encoding="utf-8")
    (repo / ".firstwright").mkdir()
    # Setup command simulates creating a Python .venv and writing a marker verifying env vars.
    setup_cmd = (
        f'{sys.executable} -c "'
        "import os, pathlib; "
        "pathlib.Path('.venv/bin').mkdir(parents=True, exist_ok=True); "
        "pathlib.Path('.venv/bin/python').write_text(os.environ['FIRSTWRIGHT_SOURCE_DIR'] + '|' + os.environ['FIRSTWRIGHT_WORKTREE_DIR'])"
        '"'
    )
    (repo / ".firstwright" / "config.json").write_text(json.dumps({"worktree_setup": setup_cmd}), encoding="utf-8")

    wt = repo / ".firstwright" / "worktrees" / "m1-1"
    # Dry run changes nothing.
    dry = _run_setup(repo, home, "create", str(wt), "-b", "fw/m1-1", "--dry-run")
    assert dry.returncode == 0, dry.stderr
    assert not wt.exists()
    assert ".env" in dry.stdout and "apps/web/.env.local" in dry.stdout
    assert "would run worktree_setup" in dry.stdout

    # Real create + bootstrap.
    res = _run_setup(repo, home, "create", str(wt), "-b", "fw/m1-1")
    assert res.returncode == 0, res.stderr
    assert (wt / ".env").read_text(encoding="utf-8") == "API_KEY=local-only\n"
    assert (wt / "apps" / "web" / ".env.local").read_text(encoding="utf-8") == "WEB=1\n"
    marker = (wt / ".venv" / "bin" / "python").read_text(encoding="utf-8")
    assert marker == f"{repo.resolve()}|{wt.resolve()}"

    # Simulate developer edit in worktree, then prove merge_worktree.py accepts .env + .venv cleanly.
    (wt / "feature.txt").write_text("new feature\n", encoding="utf-8")
    merged = subprocess.run(
        [sys.executable, str(MERGE_SCRIPT), str(wt)],
        capture_output=True,
        text=True,
        cwd=str(repo),
        check=False,
    )
    assert merged.returncode == 0, f"stdout={merged.stdout}\nstderr={merged.stderr}"
    assert (repo / "feature.txt").read_text(encoding="utf-8") == "new feature\n"
    assert not wt.exists()


def test_bootstrap_existing_worktree_from_inside_worktree_and_no_overwrite(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    repo = _init_repo(tmp_path)

    (repo / ".env").write_text("FROM_MAIN=1\n", encoding="utf-8")
    (repo / ".worktreeinclude").write_text(".env\nREADME.md\n", encoding="utf-8")
    wt = tmp_path / "wt-existing"
    _git(repo, "worktree", "add", str(wt), "-b", "fw/existing")
    (wt / "README.md").write_text("edited in wt\n", encoding="utf-8")

    # Run bootstrap with CLAUDE_PROJECT_DIR pointing at wt itself; should auto-resolve primary checkout.
    res = _run_setup(wt, home, "bootstrap", str(wt), cwd=wt)
    assert res.returncode == 0, res.stderr
    assert (wt / ".env").read_text(encoding="utf-8") == "FROM_MAIN=1\n"
    assert (wt / "README.md").read_text(encoding="utf-8") == "edited in wt\n"


def test_rejects_traversal_patterns_and_surfaces_failed_setup_command(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    repo = _init_repo(tmp_path)
    wt = tmp_path / "wt-bad"
    _git(repo, "worktree", "add", str(wt), "-b", "fw/bad")

    (repo / ".worktreeinclude").write_text("../outside.env\n", encoding="utf-8")
    bad = _run_setup(repo, home, "bootstrap", str(wt))
    assert bad.returncode == 2
    assert "invalid pattern" in bad.stderr

    (repo / ".worktreeinclude").unlink()
    (repo / ".firstwright").mkdir()
    (repo / ".firstwright" / "config.json").write_text(
        json.dumps({"worktree_setup": f'{sys.executable} -c "import sys; sys.exit(7)"'}),
        encoding="utf-8",
    )
    fail = _run_setup(repo, home, "bootstrap", str(wt))
    assert fail.returncode == 1
    assert "exit 7" in fail.stderr


def test_a_new_worktree_is_not_shown_as_untracked(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    repo = _init_repo(tmp_path)
    (repo / ".gitignore").write_text(".env\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "ignore less")
    exclude = repo / ".git" / "info" / "exclude"
    exclude.write_text("mine", encoding="utf-8")  # no final newline

    for name in ("M1-1", "M1-2"):
        proc = _run_setup(repo, home, "create", f".firstwright/worktrees/{name}", "-b", f"fw/{name}")
        assert proc.returncode == 0, proc.stderr
    status = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True, check=True).stdout
    assert status == ""
    assert exclude.read_text(encoding="utf-8") == "mine\n/.firstwright/worktrees/\n"

    outside = _run_setup(repo, home, "create", str(tmp_path / "elsewhere"), "-b", "fw/outside")
    assert outside.returncode == 0, outside.stderr
    assert exclude.read_text(encoding="utf-8") == "mine\n/.firstwright/worktrees/\n"


def test_the_exclude_line_names_only_the_worktree_folder(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    repo = _init_repo(tmp_path)
    exclude = repo / ".git" / "info" / "exclude"
    exclude.write_text("", encoding="utf-8")
    for path in ("worktrees/a", "trees [x]/b*"):  # the first could sit beside the user's own files
        proc = _run_setup(repo, home, "create", path, "-b", f"fw/{path[-2]}{len(path)}".replace("/", "x"))
        assert proc.returncode == 0, proc.stderr
    assert exclude.read_text(encoding="utf-8").splitlines() == ["/worktrees/a/", "/trees \\[x\\]/b\\*/"]
    status = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True, check=True).stdout
    assert status == ""


def test_an_exclude_file_that_cannot_be_read_does_not_stop_the_setup(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    repo = _init_repo(tmp_path)
    (repo / ".gitignore").write_text(".env\n", encoding="utf-8")
    (repo / ".env").write_text("A=1\n", encoding="utf-8")
    (repo / ".worktreeinclude").write_text(".env\n", encoding="utf-8")
    (repo / ".git" / "info" / "exclude").write_bytes(b"caf\xe9\n")
    proc = _run_setup(repo, home, "create", ".firstwright/worktrees/M1", "-b", "fw/M1")
    assert proc.returncode == 0, proc.stderr
    assert "could not" in proc.stderr
    assert (repo / ".firstwright" / "worktrees" / "M1" / ".env").is_file()
    assert (repo / ".git" / "info" / "exclude").read_bytes() == b"caf\xe9\n"
