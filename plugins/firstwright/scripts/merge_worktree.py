"""Merge an agent worktree's work into the main checkout, prove it landed, then remove it.

Usage: merge_worktree.py [--dry-run] [--into <checkout>] <worktree-path>

--into merges into another checkout (worktree) of the same repository instead of the
main one; the diff is taken from the merge base with that checkout, and every check
and rollback below applies to it. "main" below means the target checkout.

Order, exactly:
  1. Check everything before touching the main checkout: the worktree's branch is at
     its HEAD, the edits apply cleanly, no new file collides with
     a different file in main, and no git-ignored path (outside expected build output)
     would vanish with the worktree.
  2. Apply the edits (committed and uncommitted, deletions and binary included)
     and copy the new files. Symlinked new files are skipped and reported.
  3. Prove the worktree did not change meanwhile and every edit and new file landed.
     On any failure in steps 2 and 3 the edits and copies are rolled back.
  4. Remove the worktree and its branch, unlocking the worktree first if it is locked
     (Claude Code leaves agent worktrees locked).

Exit codes:
  0  merged and removed (or a clean --dry-run)
  1  refused: nothing applied, worktree kept
  2  usage error or not an agent worktree
  3  failed while applying or verifying: rolled back where possible, worktree kept
"""

import argparse
import filecmp
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

OK, REFUSED, USAGE, FAILED = 0, 1, 2, 3

# Git-ignored paths that are expected build or tool output and safe to lose with the worktree.
ALLOWED_IGNORED_DIRS = {
    "node_modules", ".next", ".turbo", ".cache", "dist", "build", "out", "coverage",
    "target", "__pycache__", ".pytest_cache", "test-results", "playwright-report",
    "blob-report", ".wxt", ".impeccable", ".ruff_cache", ".mypy_cache",
}
ALLOWED_IGNORED_SUFFIXES = (".tsbuildinfo", ".log")
ALLOWED_IGNORED_NAMES = {".DS_Store", "next-env.d.ts"}


class Stop(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def git(cwd, *args, check=True):
    """Run git with an argument list (no shell); returns raw stdout bytes."""
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, check=False)
    if check and proc.returncode != 0:
        err = os.fsdecode(proc.stderr).strip()
        raise Stop(FAILED, f"git {' '.join(args)} failed: {err}")
    return proc


def split_z(data):
    return [os.fsdecode(p) for p in data.split(b"\0") if p]


def _norm(path):
    return os.path.normcase(str(Path(path).resolve()))


def same_path(a, b):
    return _norm(a) == _norm(b)


def worktrees(cwd):
    """Parse `git worktree list --porcelain` into [{'path', 'branch', 'locked'}].

    `locked` is None when unlocked, else the lock reason (possibly empty).
    """
    out = os.fsdecode(git(cwd, "worktree", "list", "--porcelain", "-z").stdout)
    entries, cur = [], None
    for field in out.split("\0"):
        if field.startswith("worktree "):
            cur = {"path": field[len("worktree "):], "branch": "", "locked": None}
            entries.append(cur)
        elif cur is None:
            continue
        elif field.startswith("branch "):
            ref = field[len("branch "):]
            cur["branch"] = ref.removeprefix("refs/heads/")
        elif field == "locked" or field.startswith("locked "):
            cur["locked"] = field[len("locked "):]
    return entries


# Plumbing-stable diff: ignore user config that changes the patch format
# (diff.noprefix, mnemonicPrefix, color.ui=always, diff.external, textconv, diff.submodule).
DIFF = (
    "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--submodule=short",
    "--src-prefix=a/", "--dst-prefix=b/",
)
# apply.whitespace=error in user config would otherwise refuse patches with trailing spaces.
APPLY = ("apply", "--whitespace=nowarn")


def worktree_state(wt, base, branch):
    """Everything the merge takes from the worktree, to detect changes made meanwhile."""
    head = os.fsdecode(git(wt, "rev-parse", "HEAD").stdout).strip()
    tip = ""
    if branch:
        tip = os.fsdecode(
            git(wt, "rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False).stdout
        ).strip()
    return {
        "head": head,
        "tip": tip,
        "patch": git(wt, *DIFF, "--binary", base).stdout,
        "edited": split_z(git(wt, "diff", "--no-color", "--name-only", "-z", base).stdout),
        "untracked": split_z(git(wt, "ls-files", "--others", "--exclude-standard", "-z").stdout),
    }


def ignored_allowed(path):
    parts = path.split("/")
    if any(p in ALLOWED_IGNORED_DIRS for p in parts):
        return True
    return path.endswith(ALLOWED_IGNORED_SUFFIXES) or parts[-1] in ALLOWED_IGNORED_NAMES


def ignored_at_risk(wt, path):
    """True when an ignored path holds something other than symlinks and build output.

    `ls-files --directory` collapses a folder whose contents are all ignored (for
    example `src/` holding only `src/__pycache__/`), so such folders are walked.
    """
    full = wt / path
    if full.is_symlink() or ignored_allowed(path):
        return False
    if not full.is_dir():
        return True
    for root, dirs, files in os.walk(full):
        rel_root = Path(root).relative_to(wt).as_posix()
        dirs[:] = [
            d for d in dirs
            if not (Path(root, d).is_symlink() or ignored_allowed(f"{rel_root}/{d}"))
        ]
        for name in files:
            if not (Path(root, name).is_symlink() or ignored_allowed(f"{rel_root}/{name}")):
                return True
    return False


def toplevel(path):
    path = Path(path)
    if not path.is_dir():
        raise Stop(USAGE, f"no such directory: {path}")
    top = git(path, "rev-parse", "--show-toplevel", check=False)
    if top.returncode != 0:
        raise Stop(USAGE, f"{path} is not inside a git worktree")
    return Path(os.fsdecode(top.stdout).strip())


def merge(target, dry_run, into=None):
    wt = toplevel(target)
    trees = worktrees(wt)
    if not trees:
        raise Stop(USAGE, f"no worktrees listed for {wt}")
    main = Path(trees[0]["path"])
    if same_path(wt, main):
        raise Stop(USAGE, f"{wt} is the main checkout, not an agent worktree")
    entry = next((t for t in trees if same_path(t["path"], wt)), None)
    if entry is None:
        raise Stop(USAGE, f"{wt} is not listed by `git worktree list`")
    if into is not None:
        # The target checkout takes the place of main for every check, the apply and the rollback.
        dest = toplevel(into)
        if same_path(dest, wt):
            raise Stop(USAGE, f"--into {into} is the worktree itself")
        if not any(same_path(t["path"], dest) for t in trees):
            raise Stop(USAGE, f"--into {into} is not a checkout of the same repository as {wt}")
        main = dest
    locked = entry["locked"] is not None
    if locked:
        # Claude Code leaves agent worktrees locked; the state check in step 3 still
        # catches an agent that is really still writing.
        reason = f" ({entry['locked']})" if entry["locked"] else ""
        print(f"worktree is locked{reason}; it is unlocked only after the merge is proven")
    branch = entry["branch"]

    wt_head = os.fsdecode(git(wt, "rev-parse", "HEAD").stdout).strip()
    base = os.fsdecode(git(main, "merge-base", "HEAD", wt_head).stdout).strip()
    state = worktree_state(wt, base, branch)
    # The branch is deleted at the end, so every commit on it must be in the patch.
    if branch and state["tip"] != state["head"]:
        raise Stop(REFUSED, f"branch {branch} is not at the worktree's HEAD; nothing applied")
    ignored = split_z(
        git(wt, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z").stdout
    )

    with tempfile.TemporaryDirectory() as tmp:
        patch_file = Path(tmp) / "changes.patch"
        patch_file.write_bytes(state["patch"])
        return _merge(wt, main, base, branch, state, patch_file, ignored, dry_run, locked)


def _rollback(main, patch_file, applied, copied, made_dirs):
    """Undo a partial merge; returns the problems left (empty when main is as before)."""
    problems = []
    for dst in reversed(copied):
        try:
            dst.unlink()
        except OSError as exc:
            problems.append(f"could not remove copied {dst}: {exc}")
    for folder in reversed(made_dirs):
        try:
            folder.rmdir()
        except OSError:
            pass
    if applied:
        undo = git(main, *APPLY, "--reverse", str(patch_file), check=False)
        if undo.returncode != 0:
            problems.append(f"could not reverse the edits: {os.fsdecode(undo.stderr).strip()}")
    return problems


def _merge(wt, main, base, branch, state, patch_file, ignored, dry_run, locked):
    patch, edited, untracked = state["patch"], state["edited"], state["untracked"]
    # 1. Check everything before touching the main checkout.
    bad = False
    if patch:
        check = git(main, *APPLY, "--check", str(patch_file), check=False)
        if check.returncode != 0:
            print("Edited files that do not apply to the main checkout:")
            for line in os.fsdecode(check.stderr).splitlines():
                print(f"  {line}")
            bad = True
    new_files = []
    for f in untracked:
        src = wt / f
        if src.is_symlink():
            print(f"skip symlink: {f}")
            continue
        if not src.is_file():
            print(f"New path is not a regular file (nested repository?), copy it by hand: {f}")
            bad = True
            continue
        new_files.append(f)
        dst = main / f
        if os.path.lexists(dst) and not (dst.is_file() and filecmp.cmp(src, dst, shallow=False)):
            print(f"New file already exists with different content in main: {f}")
            bad = True
    # Git-ignored files are invisible to the diff (e.g. private notes/), so any the agent
    # made would vanish with the worktree. Symlinks and build output are expected.
    for entry in ignored:
        f = entry.rstrip("/")
        if not ignored_at_risk(wt, f):
            continue
        print(f"Git-ignored path the agent may have made (copy it by hand or delete it, then rerun): {f}")
        bad = True
    if bad:
        raise Stop(REFUSED, "nothing applied; resolve the items above by hand (see the firstwright:merge-worktree skill)")
    if dry_run:
        print(f"dry run: {len(edited)} edited and {len(new_files)} new files would merge cleanly")
        return OK

    # 2. Apply edits, copy new files. `git apply` is atomic, so a failure there leaves main as it was.
    if patch:
        result = git(main, *APPLY, str(patch_file), check=False)
        if result.returncode != 0:
            raise Stop(FAILED, f"applying edits failed: {os.fsdecode(result.stderr).strip()}; worktree kept at {wt}")
    applied, copied, made_dirs = bool(patch), [], []
    try:
        try:
            for f in new_files:
                dst = main / f
                missing, parent = [], dst.parent
                while not os.path.lexists(parent):
                    missing.append(parent)
                    parent = parent.parent
                made_dirs.extend(reversed(missing))
                dst.parent.mkdir(parents=True, exist_ok=True)
                if not os.path.lexists(dst):  # an identical file may already be there
                    shutil.copy2(wt / f, dst)
                    copied.append(dst)
        except OSError as exc:
            raise Stop(FAILED, f"copying new files failed: {exc}") from exc

        # The agent may still be working: anything it changed since step 1 would be lost.
        if worktree_state(wt, base, branch) != state:
            raise Stop(FAILED, "the worktree changed during the merge (is its agent still running?)")

        # 3. Prove it: every edit hunk is present, every new file is identical.
        if patch and git(main, *APPLY, "--reverse", "--check", str(patch_file), check=False).returncode != 0:
            raise Stop(FAILED, "edits did not all land in the main checkout")
        for f in new_files:
            dst = main / f
            if not (dst.is_file() and filecmp.cmp(wt / f, dst, shallow=False)):
                raise Stop(FAILED, f"new file differs after copy: {f}")
    except Stop as stop:
        problems = _rollback(main, patch_file, applied, copied, made_dirs)
        undone = (
            "rolled back, the main checkout is as before"
            if not problems
            else "rollback incomplete, check the main checkout: " + "; ".join(problems)
        )
        raise Stop(FAILED, f"{stop}; {undone}; worktree kept at {wt}") from stop

    # 4. Remove the worktree and its branch. Leave it first: Windows refuses to delete
    # a folder that is this process's working folder.
    os.chdir(main)
    if locked:
        git(main, "worktree", "unlock", str(wt))
    git(main, "worktree", "remove", "--force", str(wt))
    if branch:
        git(main, "branch", "-D", branch)
    removed = f"{wt} and branch {branch}" if branch else str(wt)
    print(f"merged {len(edited)} edited and {len(new_files)} new files into {main}; removed {removed}")
    return OK


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="merge_worktree.py",
        description="Merge an agent worktree into the main checkout, then remove it.",
    )
    parser.add_argument("--dry-run", action="store_true", help="check only; change nothing")
    parser.add_argument(
        "--into", metavar="CHECKOUT",
        help="merge into this checkout of the same repository instead of the main one",
    )
    parser.add_argument("worktree", help="path inside the agent worktree")
    args = parser.parse_args(argv)
    try:
        return merge(args.worktree, args.dry_run, args.into)
    except Stop as stop:
        print(f"merge-worktree: {stop}", file=sys.stderr)
        return stop.code


if __name__ == "__main__":
    raise SystemExit(main())
