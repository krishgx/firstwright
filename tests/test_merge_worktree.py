"""merge_worktree.py on real temporary git repos and worktrees, run as a real process."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "plugins" / "firstwright" / "scripts" / "merge_worktree.py"
BRANCH = "agent-work"


@pytest.fixture
def git_env(tmp_path):
    """A git environment that ignores the user's own git config."""
    home = tmp_path / "githome"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="Test",
        GIT_AUTHOR_EMAIL="test@example.com",
        GIT_COMMITTER_NAME="Test",
        GIT_COMMITTER_EMAIL="test@example.com",
    )
    return env


@pytest.fixture
def repo(tmp_path, git_env):
    """A main checkout with one commit and an agent worktree on its own branch."""
    main = tmp_path / "main"
    wt = tmp_path / "wt"
    main.mkdir()

    def git(cwd, *args):
        proc = subprocess.run(
            ["git", *args], cwd=cwd, env=git_env, capture_output=True, text=True, check=False
        )
        assert proc.returncode == 0, proc.stderr
        return proc.stdout

    git(main, "init", "-q", "-b", "main")
    (main / "a.txt").write_text("one\ntwo\nthree\n")
    (main / "b.txt").write_text("bee\n")
    (main / "c.txt").write_text("sea\n")
    (main / "d.txt").write_text("dee\n")
    (main / ".gitignore").write_text("notes/\n*.log\nnode_modules/\n__pycache__/\n")
    git(main, "add", "-A")
    git(main, "commit", "-q", "-m", "init")
    git(main, "worktree", "add", "-q", "-b", BRANCH, str(wt))

    class Repo:
        pass

    r = Repo()
    r.main, r.wt, r.git = main, wt, git

    def run(*args, cwd=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            cwd=cwd or tmp_path,
            env=git_env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    r.run = run
    r.branches = lambda: git(main, "branch", "--format=%(refname:short)").split()
    return r


def kept(r):
    return r.wt.is_dir() and BRANCH in r.branches()


def test_merges_committed_uncommitted_new_and_deleted_files(repo):
    r = repo
    (r.wt / "a.txt").write_text("one\nTWO\nthree\n")
    (r.wt / "bin.dat").write_bytes(bytes(range(256)))
    (r.wt / "c.txt").unlink()
    r.git(r.wt, "add", "-A")
    r.git(r.wt, "commit", "-q", "-m", "agent commit")
    (r.wt / "b.txt").write_text("bee\nbuzz\n")  # uncommitted edit
    (r.wt / "d.txt").unlink()  # uncommitted delete
    (r.wt / "new" / "deep").mkdir(parents=True)
    (r.wt / "new" / "deep" / "n.txt").write_text("fresh\n")  # untracked new file
    (r.wt / "nul.bin").write_bytes(b"\x00\xff\x00binary")  # untracked binary

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.main / "a.txt").read_text() == "one\nTWO\nthree\n"
    assert (r.main / "b.txt").read_text() == "bee\nbuzz\n"
    assert (r.main / "bin.dat").read_bytes() == bytes(range(256))
    assert not (r.main / "c.txt").exists()
    assert not (r.main / "d.txt").exists()
    assert (r.main / "new" / "deep" / "n.txt").read_text() == "fresh\n"
    assert (r.main / "nul.bin").read_bytes() == b"\x00\xff\x00binary"
    assert not r.wt.exists()
    assert BRANCH not in r.branches()
    assert "merged" in proc.stdout


def test_conflict_applies_nothing_and_keeps_worktree(repo):
    r = repo
    (r.main / "a.txt").write_text("one\nMAIN\nthree\n")
    r.git(r.main, "commit", "-q", "-am", "main moves on")
    (r.wt / "a.txt").write_text("one\nAGENT\nthree\n")
    (r.wt / "b.txt").write_text("changed\n")
    (r.wt / "n.txt").write_text("new\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 1
    assert "nothing applied" in proc.stderr
    assert "a.txt" in proc.stdout
    assert (r.main / "a.txt").read_text() == "one\nMAIN\nthree\n"
    assert (r.main / "b.txt").read_text() == "bee\n"
    assert not (r.main / "n.txt").exists()
    assert kept(r)


def test_differing_existing_file_applies_nothing(repo):
    r = repo
    (r.main / "n.txt").write_text("main version\n")
    (r.wt / "n.txt").write_text("agent version\n")
    (r.wt / "b.txt").write_text("changed\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 1
    assert "different content" in proc.stdout and "n.txt" in proc.stdout
    assert (r.main / "n.txt").read_text() == "main version\n"
    assert (r.main / "b.txt").read_text() == "bee\n"
    assert kept(r)


def test_identical_existing_file_is_fine(repo):
    r = repo
    (r.main / "n.txt").write_text("same\n")
    (r.wt / "n.txt").write_text("same\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not r.wt.exists()


def test_git_ignored_path_applies_nothing(repo):
    r = repo
    (r.wt / "notes").mkdir()
    (r.wt / "notes" / "plan.md").write_text("private\n")
    (r.wt / "b.txt").write_text("changed\n")
    (r.wt / "n.txt").write_text("new\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 1
    assert "notes" in proc.stdout
    assert (r.main / "b.txt").read_text() == "bee\n"
    assert not (r.main / "n.txt").exists()
    assert not (r.main / "notes").exists()
    assert kept(r)


def test_git_ignored_path_inside_build_only_folder_is_caught(repo):
    r = repo
    (r.wt / "src" / "__pycache__").mkdir(parents=True)
    (r.wt / "src" / "__pycache__" / "m.pyc").write_bytes(b"\x00")
    (r.wt / "src" / "notes").mkdir()
    (r.wt / "src" / "notes" / "plan.md").write_text("private\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 1
    assert "src" in proc.stdout
    assert kept(r)


def test_allowed_build_output_is_fine(repo):
    r = repo
    (r.wt / "node_modules" / "pkg").mkdir(parents=True)
    (r.wt / "node_modules" / "pkg" / "index.js").write_text("x\n")
    (r.wt / "run.log").write_text("log\n")
    (r.wt / "src" / "__pycache__").mkdir(parents=True)
    (r.wt / "src" / "__pycache__" / "m.cpython.pyc").write_bytes(b"\x00")
    (r.wt / "b.txt").write_text("changed\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.main / "b.txt").read_text() == "changed\n"
    assert not (r.main / "node_modules").exists()
    assert not r.wt.exists()


def test_symlink_is_skipped_and_reported(repo):
    r = repo
    try:
        os.symlink(r.wt / "b.txt", r.wt / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    (r.wt / "n.txt").write_text("new\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "skip symlink: link.txt" in proc.stdout
    assert not os.path.lexists(r.main / "link.txt")
    assert (r.main / "n.txt").read_text() == "new\n"


def test_dry_run_changes_nothing(repo):
    r = repo
    (r.wt / "a.txt").write_text("one\nTWO\nthree\n")
    r.git(r.wt, "commit", "-q", "-am", "agent commit")
    (r.wt / "b.txt").write_text("changed\n")
    (r.wt / "c.txt").unlink()
    (r.wt / "n.txt").write_text("new\n")

    proc = r.run("--dry-run", str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "dry run: 3 edited and 1 new files would merge cleanly" in proc.stdout
    assert (r.main / "a.txt").read_text() == "one\ntwo\nthree\n"
    assert (r.main / "b.txt").read_text() == "bee\n"
    assert (r.main / "c.txt").exists()
    assert not (r.main / "n.txt").exists()
    assert kept(r)


def test_dry_run_still_reports_refusals(repo):
    r = repo
    (r.wt / "notes").mkdir()
    (r.wt / "notes" / "plan.md").write_text("private\n")

    proc = r.run("--dry-run", str(r.wt))

    assert proc.returncode == 1
    assert kept(r)


def test_works_from_relative_path_inside_worktree(repo):
    r = repo
    (r.wt / "sub").mkdir()
    (r.wt / "sub" / "n.txt").write_text("new\n")

    proc = r.run(".", cwd=r.wt / "sub")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.main / "sub" / "n.txt").read_text() == "new\n"


def test_refuses_main_checkout(repo):
    proc = repo.run(str(repo.main))

    assert proc.returncode == 2
    assert "main checkout" in proc.stderr
    assert kept(repo)


def test_user_diff_config_does_not_break_the_merge(repo):
    r = repo
    for key, value in (
        ("diff.noprefix", "true"),
        ("diff.mnemonicPrefix", "true"),
        ("color.ui", "always"),
        ("color.diff", "always"),
        ("diff.external", "false"),
        ("diff.submodule", "log"),
        ("apply.whitespace", "error"),
    ):
        r.git(r.main, "config", key, value)
    (r.wt / "a.txt").write_text("one\ntwo  \nthree\n")  # trailing whitespace
    r.git(r.wt, "commit", "-q", "-am", "agent commit")
    (r.wt / "b.txt").write_text("bee\nbuzz\n")
    (r.wt / "n.txt").write_text("new\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.main / "a.txt").read_text() == "one\ntwo  \nthree\n"
    assert (r.main / "b.txt").read_text() == "bee\nbuzz\n"
    assert (r.main / "n.txt").read_text() == "new\n"
    assert not r.wt.exists()


def test_locked_worktree_is_refused(repo):
    r = repo
    (r.wt / "b.txt").write_text("changed\n")
    r.git(r.main, "worktree", "lock", "--reason", "in use", str(r.wt))

    proc = r.run(str(r.wt))

    assert proc.returncode == 1
    assert "locked" in proc.stderr and "in use" in proc.stderr
    assert (r.main / "b.txt").read_text() == "bee\n"
    assert kept(r)


def test_failed_copy_rolls_back_the_applied_edits(repo):
    r = repo
    (r.main / "new").write_text("a file where the agent made a folder\n")  # untracked in main
    (r.wt / "b.txt").write_text("changed\n")
    (r.wt / "c.txt").unlink()
    (r.wt / "aa" / "deep").mkdir(parents=True)
    (r.wt / "aa" / "deep" / "first.txt").write_text("copied before the failure\n")
    (r.wt / "new").mkdir()
    (r.wt / "new" / "n.txt").write_text("cannot land\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 3
    assert "copying new files failed" in proc.stderr and "rolled back" in proc.stderr
    assert (r.main / "b.txt").read_text() == "bee\n"
    assert (r.main / "c.txt").read_text() == "sea\n"
    assert not (r.main / "aa").exists()
    assert (r.main / "new").read_text() == "a file where the agent made a folder\n"
    assert kept(r)


@pytest.mark.skipif(os.name == "nt", reason="uses a POSIX shell wrapper around git")
def test_worktree_that_moves_during_the_merge_is_rolled_back(repo, tmp_path, git_env):
    import shutil

    r = repo
    real = shutil.which("git", path=git_env.get("PATH"))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    wrapper = bindir / "git"
    # The agent commits again just as the edits are applied to main.
    wrapper.write_text(
        "#!/bin/sh\n"
        'case " $* " in *" apply "*)\n'
        '  case " $* " in *" --check "*|*" --reverse "*) ;;\n'
        f'    *) "{real}" -C "{r.wt}" commit -q --allow-empty -m late ;; esac ;;\n'
        "esac\n"
        f'exec "{real}" "$@"\n'
    )
    wrapper.chmod(0o755)
    git_env["PATH"] = f"{bindir}{os.pathsep}{git_env.get('PATH', '')}"
    (r.wt / "b.txt").write_text("changed\n")
    (r.wt / "n.txt").write_text("new\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "changed during the merge" in proc.stderr and "rolled back" in proc.stderr
    assert (r.main / "b.txt").read_text() == "bee\n"
    assert not (r.main / "n.txt").exists()
    assert kept(r)


def test_usage_errors(repo, tmp_path):
    assert repo.run().returncode == 2
    missing = repo.run(str(tmp_path / "nope"))
    assert missing.returncode == 2 and "no such directory" in missing.stderr
    plain = tmp_path / "plain"
    plain.mkdir()
    not_git = repo.run(str(plain))
    assert not_git.returncode == 2 and "not inside a git worktree" in not_git.stderr
