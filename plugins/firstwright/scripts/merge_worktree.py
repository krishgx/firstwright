"""Merge an agent worktree's work into the checkout you run this from, prove it landed, then remove it.

Usage: merge_worktree.py [--dry-run] [--into <checkout>] <worktree-path> [<worktree-path> ...]

The target is the checkout of the same repository that the command runs from. Run from
inside a worktree that is being merged, or from outside the repository, the target is
the main checkout. --into names another one. The diff is taken from the merge base with
the target, and every result names it. "main" in the code below means the target.

Order, exactly:
  1. Check everything before touching the target: the worktree's branch is at
     its HEAD, no path it changed has uncommitted changes there, the edits apply
     (three-way onto the target's newer commits when plain context no longer matches, only
     when that leaves no conflict), no new file collides with a different file there,
     and no git-ignored path would vanish with the worktree. Expected build output, an
     ignored file identical in the target and a generated Next.js AGENTS.md or CLAUDE.md are
     fine to lose.
  2. Apply the edits (committed and uncommitted, deletions and binary included)
     and copy the new files. Symlinked new files are refused so nothing is lost when
     the worktree is removed.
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

sys.dont_write_bytecode = True  # a copied skill can sit in the user's repository

OK, REFUSED, USAGE, FAILED = 0, 1, 2, 3

# Git-ignored paths that are expected build or tool output and safe to lose with the worktree.
ALLOWED_IGNORED_DIRS = {
    "node_modules", ".venv", "venv", ".direnv", ".next", ".turbo", ".cache", "dist", "build", "out",
    "coverage", "target", "__pycache__", ".pytest_cache", "test-results", "playwright-report",
    "blob-report", ".wxt", ".ruff_cache", ".mypy_cache", ".output", ".temp",
}
ALLOWED_IGNORED_SUFFIXES = (".tsbuildinfo", ".log")
ALLOWED_IGNORED_NAMES = {".DS_Store", "next-env.d.ts"}
# Next.js writes an ignored AGENTS.md or CLAUDE.md holding only this block; it is regenerated.
NEXTJS_RULES = (b"<!-- BEGIN:nextjs-agent-rules -->", b"<!-- END:nextjs-agent-rules -->")
INSTRUCTION_FILES = {"AGENTS.md", "CLAUDE.md"}


class Stop(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def git(cwd, *args, check=True, env=None):
    """Run git with an argument list (no shell); returns raw stdout bytes."""
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, check=False, env=env)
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
# (diff.noprefix, mnemonicPrefix, color.ui=always, diff.external, textconv, diff.submodule,
# diff.renames). A rename is a deletion plus a new file, so applying it checks the old
# file's content and both paths count as changed.
DIFF = (
    "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--submodule=short",
    "--no-renames", "--src-prefix=a/", "--dst-prefix=b/",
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
        "edited": split_z(git(wt, *DIFF, "--name-only", "-z", base).stdout),
        "untracked": split_z(git(wt, "ls-files", "--others", "--exclude-standard", "-z").stdout),
    }


def ignored_allowed(path):
    parts = path.split("/")
    if any(p in ALLOWED_IGNORED_DIRS for p in parts):
        return True
    return path.endswith(ALLOWED_IGNORED_SUFFIXES) or parts[-1] in ALLOWED_IGNORED_NAMES


def ignored_at_risk(wt, path):
    """Yield the files in an ignored path other than symlinks and build output.

    `ls-files --directory` collapses a folder whose contents are all ignored (for
    example `src/` holding only `src/__pycache__/`), so such folders are walked.
    """
    full = wt / path
    if full.is_symlink() or ignored_allowed(path):
        return
    if not full.is_dir():
        yield path
        return
    for root, dirs, files in os.walk(full):
        rel_root = Path(root).relative_to(wt).as_posix()
        dirs[:] = [
            d for d in dirs
            if not (Path(root, d).is_symlink() or ignored_allowed(f"{rel_root}/{d}"))
        ]
        for name in files:
            if not (Path(root, name).is_symlink() or ignored_allowed(f"{rel_root}/{name}")):
                yield f"{rel_root}/{name}"


def generated_nextjs_rules(path):
    """True for an AGENTS.md or CLAUDE.md that is only the block Next.js generates."""
    if path.name not in INSTRUCTION_FILES or not path.is_file():
        return False
    text = path.read_bytes().strip()
    begin, end = NEXTJS_RULES
    return (
        text.startswith(begin) and text.endswith(end)
        and text.count(begin) == 1 and text.count(end) == 1
    )


def identical(src, dst):
    return dst.is_file() and filecmp.cmp(src, dst, shallow=False)


def dirty_paths(main):
    """Paths with uncommitted changes (staged, unstaged or untracked) in a checkout."""
    items = iter(split_z(git(main, "status", "--porcelain", "-z", "--untracked-files=all").stdout))
    paths = set()
    for item in items:
        paths.add(item[3:])
        if {"R", "C"} & set(item[:2]):  # a rename or copy is followed by its source path
            paths.add(next(items, ""))
    return paths


def three_way(main, patch_file):
    """Merge the patch onto main's HEAD in a scratch index, never touching main.

    Returns (conflicted paths, error text). On success both are empty and patch_file
    is replaced by the merged result as a plain patch against main, so the apply,
    the proof and the rollback stay exactly the plain path (changes end up unstaged).
    """
    env = {**os.environ, "GIT_INDEX_FILE": str(patch_file.parent / "scratch-index")}
    git(main, "read-tree", "HEAD", env=env)
    result = git(main, *APPLY, "--cached", "--3way", str(patch_file), check=False, env=env)
    unmerged = split_z(git(main, "ls-files", "--unmerged", "-z", env=env).stdout)
    conflicted = sorted({line.split("\t", 1)[1] for line in unmerged})
    if conflicted or result.returncode != 0:
        return conflicted, os.fsdecode(result.stderr).strip()
    patch_file.write_bytes(git(main, *DIFF, "--binary", "--cached", "HEAD", env=env).stdout)
    return [], ""


def toplevel(path):
    path = Path(path)
    if not path.is_dir():
        raise Stop(USAGE, f"no such directory: {path}")
    top = git(path, "rev-parse", "--show-toplevel", check=False)
    if top.returncode != 0:
        raise Stop(USAGE, f"{path} is not inside a git worktree")
    return Path(os.fsdecode(top.stdout).strip())


def current_checkout(targets):
    """The checkout this command runs from, or None: outside the repository, or in a worktree that is being merged."""
    top = git(Path.cwd(), "rev-parse", "--show-toplevel", check=False)
    if top.returncode != 0:
        return None
    here, merged = os.fsdecode(top.stdout).strip(), [toplevel(target) for target in targets]
    if any(same_path(here, wt) for wt in merged) or not any(same_path(t["path"], here) for t in worktrees(merged[0])):
        return None
    return here


def merge(target, dry_run, into=None, ticket=None):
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
        return _merge(wt, main, base, branch, state, patch_file, ignored, dry_run, locked, ticket=ticket)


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


def _check_edits(main, patch_file):
    """Print why the edits cannot land and return False, or return True when they apply."""
    check = git(main, *APPLY, "--check", str(patch_file), check=False)
    if check.returncode == 0:
        return True
    error = os.fsdecode(check.stderr).strip()
    conflicted, three_way_error = three_way(main, patch_file)
    if conflicted:
        print("Edited files that conflict with the target checkout:")
        for f in conflicted:
            print(f"  {f}")
        return False
    if not three_way_error:
        check = git(main, *APPLY, "--check", str(patch_file), check=False)
        if check.returncode == 0:
            print("edits merged three-way onto the target checkout's newer commits")
            return True
        three_way_error = os.fsdecode(check.stderr).strip()
    print("Edited files that do not apply to the target checkout:")
    for line in f"{error}\n{three_way_error}".splitlines():
        print(f"  {line}")
    return False


def _merge(wt, main, base, branch, state, patch_file, ignored, dry_run, locked, ticket=None):
    patch, edited, untracked = state["patch"], state["edited"], state["untracked"]
    # 1. Check everything before touching the target.
    bad = False
    new_files, touched = [], set(edited)
    for f in untracked:
        src = wt / f
        if src.is_symlink():
            print(f"New path is a symlink (recreate it by hand or remove it, then rerun): {f}")
            bad = True
            continue
        if not src.is_file():
            print(f"New path is not a regular file (nested repository?), copy it by hand: {f}")
            bad = True
            continue
        new_files.append(f)
        dst = main / f
        if identical(src, dst):
            continue
        touched.add(f)
        if os.path.lexists(dst):
            print(f"New file already exists with different content in the target checkout: {f}")
            bad = True
    # Never touch the user's own uncommitted work in main; unrelated dirty paths are fine.
    overlap = sorted(touched & dirty_paths(main))
    if overlap:
        print("Paths the merge would change that have uncommitted changes in the target checkout:")
        for f in overlap:
            print(f"  {f}")
        bad = True
    elif patch and not _check_edits(main, patch_file):
        bad = True
    # Git-ignored files are invisible to the diff (e.g. private notes/), so any the agent
    # made would vanish with the worktree. Symlinks, build output, files identical in
    # main and generated Next.js agent rules are fine to lose.
    # git lists a folder holding only ignored files and that folder's own entries too.
    seen = set()
    for entry in ignored:
        f = entry.rstrip("/")
        for rel in ignored_at_risk(wt, f):
            if rel in seen:
                continue
            seen.add(rel)
            if generated_nextjs_rules(wt / rel):
                print(f"skip generated Next.js agent rules: {rel}")
            elif identical(wt / rel, main / rel):
                print(f"skip ignored file identical in the target checkout: {rel}")
            else:
                print(f"Git-ignored path the agent may have made (copy it by hand or delete it, then rerun): {rel}")
                bad = True
    if bad:
        raise Stop(REFUSED, f"nothing applied to {main}; resolve the items above by hand (see the firstwright:merge-worktree skill)")
    if dry_run:
        print(f"dry run: {len(edited)} edited and {len(new_files)} new files would merge cleanly into {main}")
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
            raise Stop(FAILED, "edits did not all land in the target checkout")
        for f in new_files:
            dst = main / f
            if not (dst.is_file() and filecmp.cmp(wt / f, dst, shallow=False)):
                raise Stop(FAILED, f"new file differs after copy: {f}")
    except Stop as stop:
        problems = _rollback(main, patch_file, applied, copied, made_dirs)
        undone = (
            "rolled back, the target checkout is as before"
            if not problems
            else "rollback incomplete, check the target checkout: " + "; ".join(problems)
        )
        raise Stop(FAILED, f"{stop}; target {main}: {undone}; worktree kept at {wt}") from stop

    # 4. Remove the worktree and its branch. Leave it first: Windows refuses to delete
    # a folder that is this process's working folder.
    os.chdir(main)
    if locked:
        git(main, "worktree", "unlock", str(wt))
    git(main, "worktree", "remove", "--force", str(wt))
    if branch:
        git(main, "branch", "-D", branch)
    git(main, "worktree", "prune", check=False)
    removed = f"{wt} and branch {branch}" if branch else str(wt)
    print(f"merged {len(edited)} edited and {len(new_files)} new files into {main}; removed {removed}")
    try:
        import tracker_sync
        tracker_sync.on_worktree_merged(wt, branch, ref=ticket)
    except Exception:  # noqa: BLE001, S110 - tracker sync must never break merge
        pass
    return OK


def _touched_paths(target, into=None):
    wt = toplevel(target)
    trees = worktrees(wt)
    if not trees:
        raise Stop(USAGE, f"no worktrees listed for {wt}")
    main = toplevel(into) if into is not None else Path(trees[0]["path"])
    wt_head = os.fsdecode(git(wt, "rev-parse", "HEAD").stdout).strip()
    base = os.fsdecode(git(main, "merge-base", "HEAD", wt_head).stdout).strip()
    edited = split_z(git(wt, *DIFF, "--name-only", "-z", base).stdout)
    untracked = split_z(git(wt, "ls-files", "--others", "--exclude-standard", "-z").stdout)
    return wt, set(edited) | set(untracked)


def preflight_many(targets, into=None):
    """Dry-run check across multiple worktrees, refusing on per-worktree issues or path overlaps."""
    seen, overlaps = {}, {}
    for target in targets:
        merge(target, dry_run=True, into=into)
        wt, paths = _touched_paths(target, into=into)
        for p in paths:
            if p in seen:
                overlaps.setdefault(p, {str(seen[p])}).add(str(wt))
            else:
                seen[p] = wt
    if overlaps:
        print("Paths modified by more than one worktree:")
        for p, wts in sorted(overlaps.items()):
            print(f"  {p} ({', '.join(sorted(wts))})")
        raise Stop(REFUSED, "cross-worktree path overlap; merge sequentially and resolve conflicts by hand")
    where = toplevel(into) if into is not None else worktrees(toplevel(targets[0]))[0]["path"]
    print(f"dry run: {len(targets)} worktrees have disjoint paths and would merge cleanly into {where}")
    return OK


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="merge_worktree.py",
        description="Merge one or more agent worktrees into the checkout you run this from, then remove them.",
    )
    parser.add_argument("--dry-run", action="store_true", help="check only; change nothing")
    parser.add_argument(
        "--into", metavar="CHECKOUT",
        help="merge into this checkout of the same repository instead of the one you run this from",
    )
    parser.add_argument("--ticket", metavar="REF", help="optional ticket ref to move to in_review on clean merge")
    parser.add_argument("worktrees", nargs="+", help="one or more paths inside agent worktrees")
    args = parser.parse_args(argv)
    # A merge ends in another working folder, so the paths and the target are settled before the first one.
    targets = [os.path.abspath(path) for path in args.worktrees]
    try:
        into = os.path.abspath(args.into) if args.into is not None else current_checkout(targets)
        if len(targets) == 1:
            return merge(targets[0], args.dry_run, into, ticket=args.ticket)
        preflight_many(targets, into)
        if args.dry_run:
            return OK
        for wt in targets:
            merge(wt, False, into)
        return OK
    except Stop as stop:
        sys.stdout.flush()  # the items above come first when both streams are piped
        print(f"merge-worktree: {stop}", file=sys.stderr)
        return stop.code


if __name__ == "__main__":
    raise SystemExit(main())
