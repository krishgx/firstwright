"""Create and bootstrap agent worktrees (.worktreeinclude copy + worktree_setup command).

Usage:
    worktree_setup.py create <worktree-path> -b <branch> [--from <ref>] [--dry-run]
    worktree_setup.py bootstrap <worktree-path> [--source <checkout>] [--dry-run]

Exit codes:
    0  created/bootstrapped cleanly (or clean --dry-run)
    1  bootstrap command or git worktree creation failed
    2  usage or validation error
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import fwlib

OK, FAILED, USAGE = 0, 1, 2
INCLUDE_FILE = ".worktreeinclude"


class Stop(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False)
    if check and proc.returncode != 0:
        raise Stop(FAILED, f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc


def _toplevel(path: Path) -> Path:
    if not path.is_dir():
        raise Stop(USAGE, f"no such directory: {path}")
    proc = _git(path, "rev-parse", "--show-toplevel", check=False)
    if proc.returncode != 0:
        raise Stop(USAGE, f"{path} is not inside a git repository")
    return Path(proc.stdout.strip()).resolve()


def _within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def parse_worktreeinclude(source: Path) -> list[str]:
    """Return non-empty, non-comment relative patterns from `.worktreeinclude`."""
    include_path = source / INCLUDE_FILE
    if not include_path.is_file():
        return []
    patterns: list[str] = []
    for raw in include_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("/", "\\")) or ".." in Path(line).parts:
            raise Stop(USAGE, f"invalid pattern in {INCLUDE_FILE}: {line!r} (must be relative inside repo)")
        patterns.append(line)
    return patterns


def resolve_include_files(source: Path) -> list[Path]:
    """Expand `.worktreeinclude` patterns into sorted relative file paths under `source`."""
    patterns = parse_worktreeinclude(source)
    if not patterns:
        return []
    root = source.resolve()
    found: list[Path] = []
    seen: set[Path] = set()
    for pattern in patterns:
        matches = sorted(root.glob(pattern))
        for match in matches:
            if match.is_symlink() or not match.is_file():
                continue
            if not _within(match, root):
                continue
            rel = match.resolve().relative_to(root)
            if rel not in seen:
                seen.add(rel)
                found.append(rel)
    return found


def copy_included_files(source: Path, worktree: Path, *, dry_run: bool = False) -> list[str]:
    """Copy matching `.worktreeinclude` files from `source` to `worktree` (without overwriting)."""
    copied: list[str] = []
    for rel in resolve_include_files(source):
        src = source / rel
        dst = worktree / rel
        if os.path.lexists(dst):
            continue
        copied.append(rel.as_posix())
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    return copied


def configured_setup_command(source: Path) -> str:
    """Read `worktree_setup` from project or user config.json (project wins)."""
    prev = os.environ.get("CLAUDE_PROJECT_DIR")
    os.environ["CLAUDE_PROJECT_DIR"] = str(source)
    try:
        raw = fwlib.load_config().get("worktree_setup")
    finally:
        if prev is None:
            os.environ.pop("CLAUDE_PROJECT_DIR", None)
        else:
            os.environ["CLAUDE_PROJECT_DIR"] = prev
    return raw.strip() if isinstance(raw, str) and raw.strip() else ""


def run_setup_command(command: str, source: Path, worktree: Path, *, dry_run: bool = False) -> None:
    """Run the configured `worktree_setup` command inside `worktree`."""
    if not command:
        return
    if dry_run:
        print(f"dry run: would run worktree_setup in {worktree}: {command}")
        return
    env = dict(os.environ)
    env["FIRSTWRIGHT_SOURCE_DIR"] = str(source.resolve())
    env["FIRSTWRIGHT_WORKTREE_DIR"] = str(worktree.resolve())
    proc = subprocess.run(command, shell=True, cwd=str(worktree), env=env, capture_output=True, text=True, check=False)
    if proc.stdout.strip():
        print(proc.stdout.strip())
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or f"exit {proc.returncode}"
        raise Stop(FAILED, f"worktree_setup command failed (exit {proc.returncode}): {err}")
    print(f"ran worktree_setup in {worktree}: {command}")


def _primary_worktree(wt: Path) -> Path | None:
    proc = _git(wt, "worktree", "list", "--porcelain", "-z", check=False)
    if proc.returncode != 0:
        return None
    for field in proc.stdout.split("\0"):
        if field.startswith("worktree "):
            return Path(field[len("worktree "):]).resolve()
    return None


def bootstrap(worktree_path: Path, source_path: Path | None = None, *, dry_run: bool = False) -> int:
    wt = _toplevel(worktree_path)
    if source_path is not None:
        src = _toplevel(source_path)
    else:
        candidate = _toplevel(fwlib.project_dir())
        if candidate == wt and (primary := _primary_worktree(wt)) is not None:
            src = primary
        else:
            src = candidate
    copied = copy_included_files(src, wt, dry_run=dry_run)
    if copied:
        verb = "dry run: would copy" if dry_run else "copied"
        print(f"{verb} {len(copied)} .worktreeinclude file(s): {', '.join(copied)}")
    cmd = configured_setup_command(src)
    run_setup_command(cmd, src, wt, dry_run=dry_run)
    if not copied and not cmd:
        print(f"{'dry run: ' if dry_run else ''}no .worktreeinclude files or worktree_setup command configured")
    return OK


def _hide_from_git(src: Path, target: Path) -> None:
    """List a worktree folder inside the project in this clone's own exclude file, unless git ignores it already."""
    if not _within(target, src) or _git(src, "check-ignore", "-q", str(target), check=False).returncode == 0:
        return
    rel = target.resolve().relative_to(src.resolve())
    if rel.parent.as_posix() in (".firstwright/worktrees", ".claude/worktrees"):
        rel = rel.parent  # one line for every agent worktree
    line = "/" + re.sub(r"([\\*?\[\]])", r"\\\1", rel.as_posix()) + "/\n"
    exclude = src / _git(src, "rev-parse", "--git-path", "info/exclude").stdout.strip()
    try:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        text = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        with exclude.open("a", encoding="utf-8") as file:
            file.write(("\n" if text and not text.endswith("\n") else "") + line)
    except (OSError, UnicodeError) as exc:
        print(f"warning: could not add {line.strip()} to {exclude}, so git shows the worktree as untracked: {exc}", file=sys.stderr)


def create(worktree_path: Path, branch: str, start_ref: str | None = None, *, dry_run: bool = False) -> int:
    src = _toplevel(fwlib.project_dir())
    target = worktree_path if worktree_path.is_absolute() else (src / worktree_path)
    if target.exists():
        raise Stop(USAGE, f"target path already exists: {target}")
    if dry_run:
        ref_note = f" from {start_ref}" if start_ref else ""
        print(f"dry run: would create worktree {target} on branch {branch}{ref_note}")
        rels = [p.as_posix() for p in resolve_include_files(src)]
        if rels:
            print(f"dry run: would copy {len(rels)} .worktreeinclude file(s): {', '.join(rels)}")
        cmd = configured_setup_command(src)
        if cmd:
            print(f"dry run: would run worktree_setup in {target}: {cmd}")
        return OK

    target.parent.mkdir(parents=True, exist_ok=True)
    args = ["worktree", "add", str(target), "-b", branch]
    if start_ref:
        args.append(start_ref)
    _git(src, *args)
    _hide_from_git(src, target)
    print(f"created worktree {target} on branch {branch}")
    return bootstrap(target, src, dry_run=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="worktree_setup.py",
        description="Create and bootstrap firstwright agent worktrees.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="create a git worktree and bootstrap it")
    p_create.add_argument("path", help="path for the new worktree")
    p_create.add_argument("-b", "--branch", required=True, help="new branch name for the worktree")
    p_create.add_argument("--from", dest="start_ref", default=None, help="optional starting git ref")
    p_create.add_argument("--dry-run", action="store_true", help="show actions without changing anything")

    p_boot = sub.add_parser("bootstrap", help="copy .worktreeinclude files and run worktree_setup in an existing worktree")
    p_boot.add_argument("path", help="path to the existing worktree")
    p_boot.add_argument("--source", default=None, help="source checkout (defaults to current project)")
    p_boot.add_argument("--dry-run", action="store_true", help="show actions without changing anything")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "create":
            return create(Path(args.path), args.branch, start_ref=args.start_ref, dry_run=args.dry_run)
        return bootstrap(
            Path(args.path),
            Path(args.source) if args.source else None,
            dry_run=args.dry_run,
        )
    except Stop as stop:
        print(f"worktree-setup: {stop}", file=sys.stderr)
        return stop.code


if __name__ == "__main__":
    raise SystemExit(main())
