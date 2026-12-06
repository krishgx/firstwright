"""SessionStart: delete old finished firstwright agent transcripts when cleanup is on.

    cleanup.py              the hook: runs only when the `cleanup` option is on, at most
                            once a day (stamp file in the plugin data folder)
    cleanup.py --dry-run [--days N]
                            list what would be deleted now, ignoring the on/off option
                            and the daily stamp (used by doctor)

Only subagent transcripts are touched: `<config>/projects/<project>/<session>/subagents/
agent-<id>.*`, where `agent-<id>.meta.json` names a firstwright agent (`agentType`
starting with `firstwright:`, or an agent the user role map puts under a firstwright
role, or one the project role map does when the transcript belongs to the current
project) and says `"finished": true`, and every file of that agent
is older than `cleanup_days`. Main sessions live outside `subagents/` and are never
matched. Symlinked folders and files are skipped, never followed or deleted.
"""

import argparse
import json
import os
import re
import stat
import sys
import time
from pathlib import Path

import fwlib
import slotlib

STAMP = "cleanup.stamp"
DAY = 86_400
_META = re.compile(r"(agent-[A-Za-z0-9_-]+)\.meta\.json")


def projects_dir():
    """`projects/` under CLAUDE_CONFIG_DIR, else `~/.claude`."""
    return slotlib.claude_config_dir() / "projects"


def _real_dirs(folder):
    """Subfolders that are real folders, not symlinks."""
    try:
        with os.scandir(folder) as entries:
            return sorted(
                Path(e.path) for e in entries if e.is_dir(follow_symlinks=False)
            )
    except OSError:
        return []


def _regular_files(folder):
    try:
        with os.scandir(folder) as entries:
            return [Path(e.path) for e in entries if e.is_file(follow_symlinks=False)]
    except OSError:
        return []


def _project_folder_names():
    """Names Claude Code may give the current project's folder under `projects/`.

    Claude Code names it after the project path with every character other than a
    letter or digit turned into `-`.
    """
    here = fwlib.project_dir()
    paths = {str(here), os.path.realpath(here)}
    return {re.sub(r"[^A-Za-z0-9]", "-", path) for path in paths}


def _is_firstwright_finished(meta_path, project_map):
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (
        isinstance(meta, dict)
        and isinstance(meta.get("agentType"), str)
        and (
            meta["agentType"].startswith(fwlib.PLUGIN_PREFIX)  # includes retired roles
            or fwlib.agent_role(meta["agentType"], project_map=project_map) is not None
        )
        and meta.get("finished") is True
    )


def _inside(path, root):
    try:
        return os.path.commonpath([os.path.realpath(path), root]) == root
    except ValueError:
        return False


def find_targets(days, now=None):
    """[(agent prefix, [files])] that cleanup would delete for a cutoff of `days` days."""
    root = projects_dir()
    if not root.is_dir() or root.is_symlink():
        return []
    real_root = os.path.realpath(root)
    cutoff = (time.time() if now is None else now) - float(days) * DAY
    targets = []
    here = _project_folder_names()
    for project in _real_dirs(root):
        # A project role map may be committed by anyone, so it only reaches that
        # project's own transcripts.
        project_map = project.name in here
        for session in _real_dirs(project):
            subagents = session / "subagents"
            if subagents.is_symlink() or not subagents.is_dir():
                continue
            files = _regular_files(subagents)
            for meta in sorted(files):
                match = _META.fullmatch(meta.name)
                if not match or not _is_firstwright_finished(meta, project_map):
                    continue
                prefix = match.group(1) + "."
                group = sorted(f for f in files if f.name.startswith(prefix))
                try:
                    newest = max(os.lstat(f).st_mtime for f in group)
                except OSError:
                    continue
                if newest >= cutoff:
                    continue
                group = [
                    f for f in group
                    if _inside(f, real_root)
                    and os.path.realpath(f.parent) == os.path.realpath(subagents)
                ]
                if group:
                    targets.append((match.group(1), group))
    return targets


def delete(targets):
    """Delete the target files; returns (agents removed, files removed)."""
    agents = files = 0
    folders = set()
    for _, group in targets:
        removed = 0
        for path in group:
            try:
                if not stat.S_ISREG(os.lstat(path).st_mode):
                    continue
                os.unlink(path)
                removed += 1
            except OSError:
                continue
            folders.add(path.parent)
        files += removed
        agents += 1 if removed else 0
    for folder in folders:
        try:
            folder.rmdir()  # only succeeds when empty
        except OSError:
            pass
    return agents, files


def _due(stamp):
    """True when the stamp is missing, a day old, or in the future (clock change)."""
    try:
        age = time.time() - stamp.stat().st_mtime
    except OSError:
        return True
    return age >= DAY or age < 0


def _touch(stamp):
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(time.strftime("%Y-%m-%dT%H:%M:%S%z") + "\n", encoding="utf-8")


def run_hook():
    fwlib.read_input()
    if not fwlib.option("cleanup"):
        return 0
    data = fwlib.data_dir()
    if data is None:
        return 0
    stamp = data / STAMP
    try:
        if not _due(stamp):
            return 0
        _touch(stamp)  # before deleting, so a failure never retries every session
        agents, files = delete(find_targets(fwlib.option("cleanup_days")))
    except Exception:  # noqa: BLE001 - cleanup must never break session start
        return 0
    if agents:
        days = fwlib.option("cleanup_days")
        fwlib.emit_context(
            "SessionStart",
            f"firstwright cleanup: deleted {files} files from {agents} finished firstwright"
            f" agent transcripts older than {days} days.",
        )
    return 0


def dry_run(days):
    targets = find_targets(days)
    files = sum(len(group) for _, group in targets)
    print(
        f"Cleanup dry run: {len(targets)} finished firstwright agent transcripts"
        f" ({files} files) older than {days} days under {projects_dir()}."
    )
    for _, group in targets:
        for path in group:
            print(f"  {path}")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        return run_hook()
    parser = argparse.ArgumentParser(prog="cleanup.py", description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", required=True)
    parser.add_argument("--days", type=float, help="Cutoff in days (default: cleanup_days).")
    args = parser.parse_args(argv)
    days = args.days if args.days is not None else fwlib.option("cleanup_days")
    if days < 1:
        parser.error("--days must be at least 1")
    days = int(days) if float(days).is_integer() else days
    return dry_run(days)


if __name__ == "__main__":
    raise SystemExit(main())
