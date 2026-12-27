"""merge_worktree.py on real temporary git repos and worktrees, run as a real process."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import fake_command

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
    assert "src/notes/plan.md" in proc.stdout
    assert kept(r)


def test_allowed_build_output_is_fine(repo):
    r = repo
    (r.wt / "node_modules" / "pkg").mkdir(parents=True)
    (r.wt / "node_modules" / "pkg" / "index.js").write_text("x\n")
    (r.wt / "run.log").write_text("log\n")
    (r.wt / "src" / "__pycache__").mkdir(parents=True)
    (r.wt / "src" / "__pycache__" / "m.cpython.pyc").write_bytes(b"\x00")
    for cache in (".ruff_cache", ".mypy_cache"):  # both write a `*` .gitignore inside, like the real tools
        (r.wt / cache / "0.16.0").mkdir(parents=True)
        (r.wt / cache / ".gitignore").write_text("*\n")
        (r.wt / cache / "0.16.0" / "123").write_bytes(b"\x00")
    (r.wt / "b.txt").write_text("changed\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.main / "b.txt").read_text() == "changed\n"
    assert not (r.main / "node_modules").exists()
    assert not r.wt.exists()


def test_untracked_symlink_is_refused_and_kept(repo):
    r = repo
    try:
        os.symlink(r.wt / "b.txt", r.wt / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available")
    (r.wt / "n.txt").write_text("new\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 1
    assert "symlink" in proc.stdout and "link.txt" in proc.stdout
    assert not os.path.lexists(r.main / "link.txt")
    assert not (r.main / "n.txt").exists()
    assert os.path.islink(r.wt / "link.txt")
    assert kept(r)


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


def test_process_leaves_the_worktree_before_removing_it(repo, tmp_path, git_env):
    # Windows refuses to delete a folder that is a process's working folder, so the
    # merge must move the process out of the worktree before removing it.
    r = repo
    (r.wt / "sub").mkdir()
    (r.wt / "sub" / "n.txt").write_text("new\n", encoding="utf-8")
    launcher = tmp_path / "launch_merge.py"
    launcher.write_text(
        "import os, sys\n"
        f"sys.path.insert(0, {str(SCRIPT.parent)!r})\n"
        "import merge_worktree\n"
        "code = merge_worktree.main(['.'])\n"
        "print('CWD=' + os.getcwd())\n"
        "sys.exit(code)\n",
        encoding="utf-8",
    )

    proc = subprocess.run(
        [sys.executable, str(launcher)], cwd=r.wt / "sub", env=git_env,
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not r.wt.exists()
    cwd = proc.stdout.strip().splitlines()[-1].removeprefix("CWD=")
    assert Path(cwd).resolve() == r.main.resolve()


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


def test_monorepo_build_output_at_any_depth_is_fine(repo):
    r = repo
    web = r.wt / "packages" / "web"
    ext = r.wt / "apps" / "ext"
    (web / "node_modules" / "react").mkdir(parents=True)
    (web / "node_modules" / "react" / "index.js").write_text("x\n")
    (web / ".next" / "cache").mkdir(parents=True)
    (web / ".next" / "cache" / "build.bin").write_bytes(b"\x00")
    (web / "next-env.d.ts").write_text("/// <reference types='next' />\n")
    (web / ".gitignore").write_text(".next/\nnext-env.d.ts\n")
    (ext / ".wxt" / "types").mkdir(parents=True)
    (ext / ".wxt" / "types" / "imports.d.ts").write_text("x\n")
    (ext / ".gitignore").write_text(".wxt/\n")
    (web / "page.tsx").write_text("export default 1\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.main / "packages" / "web" / "page.tsx").read_text() == "export default 1\n"
    assert (r.main / "apps" / "ext" / ".gitignore").exists()
    assert not (r.main / "packages" / "web" / "next-env.d.ts").exists()
    assert not (r.main / "apps" / "ext" / ".wxt").exists()
    assert not r.wt.exists()


def test_impeccable_ignored_folder_is_refused(repo):
    r = repo
    (r.wt / ".impeccable").mkdir()
    (r.wt / ".impeccable" / "design.md").write_text("keep me\n")
    (r.wt / ".gitignore").write_text(".impeccable/\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 1
    assert ".impeccable/design.md" in proc.stdout
    assert kept(r)


def test_locked_worktree_is_unlocked_and_removed_after_merge(repo):
    r = repo
    (r.wt / "b.txt").write_text("changed\n")
    r.git(r.main, "worktree", "lock", "--reason", "claude agent", str(r.wt))

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.main / "b.txt").read_text() == "changed\n"
    assert not r.wt.exists()
    assert BRANCH not in r.branches()
    assert r.wt.name not in r.git(r.main, "worktree", "list")


def test_dry_run_on_locked_worktree_keeps_the_lock(repo):
    r = repo
    (r.wt / "b.txt").write_text("changed\n")
    r.git(r.main, "worktree", "lock", str(r.wt))

    proc = r.run("--dry-run", str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "locked" in proc.stdout
    assert "locked" in r.git(r.main, "worktree", "list", "--porcelain")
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
    # The agent commits again just as the edits are applied to main.
    fake_command(
        bindir / "git",
        "#!/bin/sh\n"
        'case " $* " in *" apply "*)\n'
        '  case " $* " in *" --check "*|*" --reverse "*) ;;\n'
        f'    *) "{real}" -C "{r.wt}" commit -q --allow-empty -m late ;; esac ;;\n'
        "esac\n"
        f'exec "{real}" "$@"\n',
    )
    git_env["PATH"] = f"{bindir}{os.pathsep}{git_env.get('PATH', '')}"
    (r.wt / "b.txt").write_text("changed\n")
    (r.wt / "n.txt").write_text("new\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "changed during the merge" in proc.stderr and "rolled back" in proc.stderr
    assert (r.main / "b.txt").read_text() == "bee\n"
    assert not (r.main / "n.txt").exists()
    assert kept(r)


def test_into_merges_into_a_second_checkout_and_leaves_main_untouched(repo, tmp_path):
    r = repo
    into = tmp_path / "integration"
    agent = tmp_path / "agent2"
    r.git(r.main, "worktree", "add", "-q", "-b", "integration", str(into))
    (into / "a.txt").write_text("one\nINTEGRATED\nthree\n")
    r.git(into, "commit", "-q", "-am", "integration work")
    r.git(into, "worktree", "add", "-q", "-b", "agent2", str(agent), "integration")
    (agent / "b.txt").write_text("bee\nbuzz\n")
    r.git(agent, "commit", "-q", "-am", "agent commit")
    (agent / "n.txt").write_text("new\n")

    proc = r.run("--into", str(into), str(agent))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (into / "a.txt").read_text() == "one\nINTEGRATED\nthree\n"
    assert (into / "b.txt").read_text() == "bee\nbuzz\n"
    assert (into / "n.txt").read_text() == "new\n"
    assert (r.main / "a.txt").read_text() == "one\ntwo\nthree\n"
    assert (r.main / "b.txt").read_text() == "bee\n"
    assert not (r.main / "n.txt").exists()
    assert r.git(r.main, "status", "--porcelain") == ""
    assert not agent.exists()
    assert "agent2" not in r.branches()
    assert into.is_dir()


@pytest.fixture
def second(repo, tmp_path):
    """A second checkout where someone works, and two agent worktrees that were made from it."""
    r = repo
    r.second, r.one, r.two = tmp_path / "second", tmp_path / "one", tmp_path / "two"
    r.git(r.main, "worktree", "add", "-q", "-b", "feature", str(r.second))
    (r.second / "a.txt").write_text("one\nFEATURE\nthree\n")
    r.git(r.second, "commit", "-q", "-am", "feature work")
    (r.second / "sub").mkdir()
    for path, name in ((r.one, "b.txt"), (r.two, "c.txt")):
        r.git(r.second, "worktree", "add", "-q", "-b", path.name, str(path), "feature")
        (path / name).write_text(f"from {path.name}\n")
    return r


@pytest.mark.parametrize("folder", [".", "sub"])
def test_the_checkout_it_runs_from_is_the_target(second, folder):
    r = second
    dry = r.run("--dry-run", str(r.one), cwd=r.second / folder)
    assert dry.returncode == 0, dry.stdout + dry.stderr
    assert f"would merge cleanly into {r.second.resolve()}\n" in dry.stdout
    assert (r.second / "b.txt").read_text() == "bee\n"

    proc = r.run(str(r.one), cwd=r.second / folder)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"new files into {r.second.resolve()}; removed" in proc.stdout
    assert (r.second / "b.txt").read_text() == "from one\n"
    assert r.git(r.main, "status", "--porcelain") == ""
    assert not r.one.exists() and r.second.is_dir()


@pytest.mark.parametrize("folder", ["main", "one", "."])
def test_main_is_the_target_from_main_the_worktree_itself_and_outside(second, tmp_path, folder):
    r = second
    dry = r.run("--dry-run", str(r.one), cwd=tmp_path / folder)
    assert dry.returncode == 0, dry.stdout + dry.stderr
    assert f"would merge cleanly into {r.main.resolve()}\n" in dry.stdout


def test_another_repository_is_never_the_target(second, tmp_path):
    r = second
    other = tmp_path / "other"
    other.mkdir()
    r.git(other, "init", "-q")
    dry = r.run("--dry-run", str(r.one), cwd=other)
    assert dry.returncode == 0, dry.stdout + dry.stderr
    assert f"would merge cleanly into {r.main.resolve()}\n" in dry.stdout


def test_several_relative_worktrees_all_go_to_the_checkout_it_runs_from(second):
    r = second
    dry = r.run("--dry-run", "../../one", "../../two", cwd=r.second / "sub")
    assert dry.returncode == 0, dry.stdout + dry.stderr
    assert dry.stdout.splitlines()[-1].endswith(f"would merge cleanly into {r.second.resolve()}")

    proc = r.run("../../one", "../../two", cwd=r.second / "sub")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.second / "b.txt").read_text() == "from one\n"
    assert (r.second / "c.txt").read_text() == "from two\n"
    assert r.git(r.main, "status", "--porcelain") == ""


def test_several_worktrees_share_one_target_when_run_from_one_of_them(second):
    r = second
    dry = r.run("--dry-run", ".", str(r.two), cwd=r.one)
    targets = [line.split(" cleanly into ")[1] for line in dry.stdout.splitlines() if " cleanly into " in line]
    assert targets == [str(r.main.resolve())] * 2, dry.stdout + dry.stderr
    assert "a.txt" in dry.stdout and "overlap" in dry.stderr  # both also carry the feature commit that main lacks


def test_a_refusal_names_the_target(second):
    r = second
    (r.second / "b.txt").write_text("my own work\n")
    proc = r.run(str(r.one), cwd=r.second)
    assert proc.returncode == 1
    assert "uncommitted changes in the target checkout" in proc.stdout
    assert f"nothing applied to {r.second.resolve()}" in proc.stderr
    assert (r.second / "b.txt").read_text() == "my own work\n" and r.one.is_dir()


def test_into_conflict_applies_nothing(repo, tmp_path):
    r = repo
    into = tmp_path / "integration"
    r.git(r.main, "worktree", "add", "-q", "-b", "integration", str(into))
    (into / "a.txt").write_text("one\nINTO\nthree\n")
    r.git(into, "commit", "-q", "-am", "integration work")
    (r.wt / "a.txt").write_text("one\nAGENT\nthree\n")

    proc = r.run("--into", str(into), str(r.wt))

    assert proc.returncode == 1
    assert "nothing applied" in proc.stderr
    assert (into / "a.txt").read_text() == "one\nINTO\nthree\n"
    assert kept(r)


def test_into_refuses_bad_targets(repo, tmp_path, git_env):
    r = repo
    (r.wt / "b.txt").write_text("changed\n")
    plain = tmp_path / "plain"
    plain.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    r.git(other, "init", "-q")

    for target, message in (
        (tmp_path / "nope", "no such directory"),
        (plain, "not inside a git worktree"),
        (other, "not a checkout of the same repository"),
        (r.wt, "the worktree itself"),
        (r.wt / "sub", "no such directory"),
    ):
        proc = r.run("--into", str(target), str(r.wt))
        assert proc.returncode == 2, (target, proc.stdout + proc.stderr)
        assert message in proc.stderr, (target, proc.stderr)
    (r.wt / "sub").mkdir()
    proc = r.run("--into", str(r.wt / "sub"), str(r.wt))
    assert proc.returncode == 2 and "the worktree itself" in proc.stderr
    assert (r.main / "b.txt").read_text() == "bee\n"
    assert kept(r)


def test_overlap_with_uncommitted_target_work_applies_nothing(repo):
    r = repo
    (r.wt / "a.txt").write_text("one\nTWO\nthree\n")
    (r.wt / "x.txt").write_text("agent x\n")
    r.git(r.wt, "add", "-A")
    r.git(r.wt, "commit", "-q", "-m", "agent commit")
    (r.wt / "b.txt").write_text("agent bee\n")
    (r.wt / "n.txt").write_text("new\n")
    (r.main / "b.txt").write_text("user bee\n")  # the user's own uncommitted work
    (r.main / "x.txt").write_text("user x\n")  # untracked in main
    (r.main / "d.txt").write_text("unrelated\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "nothing applied" in proc.stderr
    assert "uncommitted changes" in proc.stdout
    assert "  b.txt" in proc.stdout and "  x.txt" in proc.stdout
    assert "  d.txt" not in proc.stdout
    assert (r.main / "b.txt").read_text() == "user bee\n"
    assert (r.main / "x.txt").read_text() == "user x\n"
    assert (r.main / "a.txt").read_text() == "one\ntwo\nthree\n"
    assert not (r.main / "n.txt").exists()
    assert kept(r)


def test_rename_of_a_file_with_uncommitted_target_work_applies_nothing(repo):
    r = repo
    r.git(r.wt, "mv", "b.txt", "renamed.txt")
    r.git(r.wt, "commit", "-q", "-m", "agent rename")
    (r.main / "b.txt").write_text("user bee\n")  # the user's own uncommitted work

    proc = r.run(str(r.wt))

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "  b.txt" in proc.stdout
    assert (r.main / "b.txt").read_text() == "user bee\n"
    assert not (r.main / "renamed.txt").exists()
    assert kept(r)


def test_rename_merges_as_delete_and_add(repo):
    r = repo
    before = (r.main / "b.txt").read_text()
    r.git(r.wt, "mv", "b.txt", "renamed.txt")
    r.git(r.wt, "commit", "-q", "-m", "agent rename")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (r.main / "b.txt").exists()
    assert (r.main / "renamed.txt").read_text() == before


def test_unrelated_uncommitted_target_work_still_merges(repo):
    r = repo
    (r.wt / "b.txt").write_text("changed\n")
    (r.wt / "n.txt").write_text("new\n")
    (r.main / "d.txt").write_text("user dee\n")
    (r.main / "mine.txt").write_text("user file\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.main / "b.txt").read_text() == "changed\n"
    assert (r.main / "d.txt").read_text() == "user dee\n"
    assert (r.main / "mine.txt").read_text() == "user file\n"
    assert not r.wt.exists()


def test_into_overlap_with_uncommitted_target_work_applies_nothing(repo, tmp_path):
    r = repo
    into = tmp_path / "integration"
    r.git(r.main, "worktree", "add", "-q", "-b", "integration", str(into))
    (r.wt / "c.txt").unlink()
    (into / "c.txt").write_text("into sea\n")
    (into / "d.txt").write_text("unrelated\n")

    proc = r.run("--into", str(into), str(r.wt))

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "  c.txt" in proc.stdout and "  d.txt" not in proc.stdout
    assert (into / "c.txt").read_text() == "into sea\n"
    assert kept(r)


def test_output_and_temp_build_dirs_at_any_depth_are_fine(repo):
    r = repo
    app = r.wt / "apps" / "site"
    for name in (".output", ".temp"):
        (app / name / "server").mkdir(parents=True)
        (app / name / "server" / "index.mjs").write_text("x\n")
    (app / ".gitignore").write_text(".output/\n.temp/\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (r.main / "apps" / "site" / ".output").exists()
    assert not r.wt.exists()


def test_ignored_file_identical_in_target_is_skipped(repo):
    r = repo
    (r.main / "notes").mkdir()
    (r.main / "notes" / ".env.local").write_text("KEY=1\n")
    (r.wt / "notes").mkdir()
    (r.wt / "notes" / ".env.local").write_text("KEY=1\n")
    (r.wt / "b.txt").write_text("changed\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "skip" in proc.stdout and ".env.local" in proc.stdout
    assert (r.main / "b.txt").read_text() == "changed\n"
    assert not r.wt.exists()


def test_ignored_file_differing_from_target_still_refuses(repo):
    r = repo
    (r.main / "notes").mkdir()
    (r.main / "notes" / ".env.local").write_text("KEY=1\n")
    (r.wt / "notes").mkdir()
    (r.wt / "notes" / ".env.local").write_text("KEY=2\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 1
    assert "notes" in proc.stdout
    assert (r.main / "notes" / ".env.local").read_text() == "KEY=1\n"
    assert kept(r)


NEXTJS_RULES = (
    "<!-- BEGIN:nextjs-agent-rules -->\n"
    "# This is NOT the Next.js you know\n\n"
    "This version has breaking changes — APIs, conventions, and file structure may all differ"
    " from your training data. Read the relevant guide in `node_modules/next/dist/docs/` before"
    " writing any code. Heed deprecation notices.\n"
    "<!-- END:nextjs-agent-rules -->\n"
)


def test_generated_nextjs_agent_rules_are_skipped(repo):
    r = repo
    web = r.wt / "apps" / "web"
    web.mkdir(parents=True)
    (web / ".gitignore").write_text("AGENTS.md\nCLAUDE.md\n")
    (web / "AGENTS.md").write_text("\n" + NEXTJS_RULES + "\n", encoding="utf-8")
    (web / "CLAUDE.md").write_text(NEXTJS_RULES, encoding="utf-8")

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.count("skip generated Next.js agent rules: apps/web/AGENTS.md") == 1
    assert proc.stdout.count("skip generated Next.js agent rules: apps/web/CLAUDE.md") == 1
    assert (r.main / "apps" / "web" / ".gitignore").exists()
    assert not (r.main / "apps" / "web" / "AGENTS.md").exists()
    assert not (r.main / "apps" / "web" / "CLAUDE.md").exists()
    assert not r.wt.exists()


def test_other_ignored_instruction_file_still_refuses(repo):
    r = repo
    (r.wt / ".gitignore").write_text("notes/\n*.log\nnode_modules/\n__pycache__/\nCLAUDE.md\n")
    (r.wt / "CLAUDE.md").write_text(NEXTJS_RULES + "\nMy own rules.\n", encoding="utf-8")

    proc = r.run(str(r.wt))

    assert proc.returncode == 1
    assert "CLAUDE.md" in proc.stdout
    assert not (r.main / "CLAUDE.md").exists()
    assert kept(r)


def _diverge_for_three_way(r):
    """main and the worktree change lines close enough to break plain context, not to conflict."""
    lines = [f"l{i}\n" for i in range(1, 13)]
    (r.main / "long.txt").write_text("".join(lines))
    r.git(r.main, "add", "long.txt")
    r.git(r.main, "commit", "-q", "-m", "long file")
    r.git(r.wt, "merge", "-q", "--ff-only", "main")
    main_lines, wt_lines = list(lines), list(lines)
    main_lines[4] = "MAIN5\n"
    wt_lines[7] = "AGENT8\n"
    (r.main / "long.txt").write_text("".join(main_lines))
    r.git(r.main, "commit", "-q", "-am", "main moves on")
    (r.wt / "long.txt").write_text("".join(wt_lines))
    merged = list(lines)
    merged[4], merged[7] = "MAIN5\n", "AGENT8\n"
    return "".join(main_lines), "".join(merged)


def test_edits_that_need_a_three_way_merge_land_unstaged(repo):
    r = repo
    _, merged = _diverge_for_three_way(r)
    (r.wt / "b.txt").write_text("changed\n")

    dry = r.run("--dry-run", str(r.wt))
    assert dry.returncode == 0, dry.stdout + dry.stderr
    assert r.git(r.main, "status", "--porcelain") == ""

    proc = r.run(str(r.wt))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.main / "long.txt").read_text() == merged
    assert (r.main / "b.txt").read_text() == "changed\n"
    assert sorted(r.git(r.main, "status", "--porcelain").splitlines()) == [" M b.txt", " M long.txt"]
    assert not r.wt.exists()


def test_three_way_conflict_applies_nothing_and_leaves_the_index_alone(repo):
    r = repo
    main_text, _ = _diverge_for_three_way(r)
    (r.wt / "long.txt").write_text((r.wt / "long.txt").read_text().replace("l5\n", "AGENT5\n"))
    (r.wt / "b.txt").write_text("changed\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "conflict" in proc.stdout and "  long.txt" in proc.stdout
    assert (r.main / "long.txt").read_text() == main_text
    assert r.git(r.main, "status", "--porcelain") == ""
    assert kept(r)


def test_failed_copy_after_three_way_apply_rolls_back_exactly(repo):
    r = repo
    main_text, _ = _diverge_for_three_way(r)
    (r.main / "new").write_text("a file where the agent made a folder\n")
    (r.wt / "new").mkdir()
    (r.wt / "new" / "n.txt").write_text("cannot land\n")

    proc = r.run(str(r.wt))

    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert "rolled back" in proc.stderr
    assert (r.main / "long.txt").read_text() == main_text
    assert r.git(r.main, "status", "--porcelain") == "?? new\n"
    assert kept(r)


def test_usage_errors(repo, tmp_path):
    assert repo.run().returncode == 2
    missing = repo.run(str(tmp_path / "nope"))
    assert missing.returncode == 2 and "no such directory" in missing.stderr
    plain = tmp_path / "plain"
    plain.mkdir()
    not_git = repo.run(str(plain))
    assert not_git.returncode == 2 and "not inside a git worktree" in not_git.stderr


def test_into_three_way_merge_lands_in_the_target_and_leaves_main_untouched(repo, tmp_path):
    r = repo
    lines = [f"l{i}\n" for i in range(1, 13)]
    (r.main / "long.txt").write_text("".join(lines))
    r.git(r.main, "add", "long.txt")
    r.git(r.main, "commit", "-q", "-m", "long file")
    into = tmp_path / "integration"
    agent = tmp_path / "agent2"
    r.git(r.main, "worktree", "add", "-q", "-b", "integration", str(into))
    r.git(into, "worktree", "add", "-q", "-b", "agent2", str(agent), "integration")
    into_lines, agent_lines = list(lines), list(lines)
    into_lines[4], agent_lines[7] = "INTO5\n", "AGENT8\n"
    (into / "long.txt").write_text("".join(into_lines))
    r.git(into, "commit", "-q", "-am", "integration moves on")
    (agent / "long.txt").write_text("".join(agent_lines))

    proc = r.run("--into", str(into), str(agent))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    merged = list(lines)
    merged[4], merged[7] = "INTO5\n", "AGENT8\n"
    assert (into / "long.txt").read_text() == "".join(merged)
    assert r.git(into, "status", "--porcelain") == " M long.txt\n"
    assert (r.main / "long.txt").read_text() == "".join(lines)
    assert r.git(r.main, "status", "--porcelain") == ""
    assert not agent.exists()


def test_multi_worktree_dry_run_detects_overlaps_and_passes_when_disjoint(repo, tmp_path):
    r = repo
    wt2 = tmp_path / "wt2"
    r.git(r.main, "worktree", "add", "-q", "-b", "agent-two", str(wt2))
    (r.wt / "b.txt").write_text("from wt1\n")
    (wt2 / "c.txt").write_text("from wt2\n")

    clean = r.run("--dry-run", str(r.wt), str(wt2))
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert "disjoint" in clean.stdout

    (wt2 / "b.txt").write_text("conflict from wt2\n")
    clash = r.run("--dry-run", str(r.wt), str(wt2))
    assert clash.returncode == 1
    assert "b.txt" in clash.stdout and "overlap" in clash.stderr


def test_multi_worktree_merge_lands_both_and_prunes_stale_entries(repo, tmp_path):
    r = repo
    wt2 = tmp_path / "wt2"
    stale = tmp_path / "stale-wt"
    r.git(r.main, "worktree", "add", "-q", "-b", "agent-two", str(wt2))
    r.git(r.main, "worktree", "add", "-q", "-b", "stale-branch", str(stale))
    import shutil
    shutil.rmtree(stale)
    (r.wt / "b.txt").write_text("wt1 edit\n")
    (wt2 / "c.txt").write_text("wt2 edit\n")

    proc = r.run(str(r.wt), str(wt2))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (r.main / "b.txt").read_text() == "wt1 edit\n"
    assert (r.main / "c.txt").read_text() == "wt2 edit\n"
    assert not r.wt.exists() and not wt2.exists()
    listed = r.git(r.main, "worktree", "list", "--porcelain")
    assert "stale-wt" not in listed
