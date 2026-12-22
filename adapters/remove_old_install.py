#!/usr/bin/env python3
"""List or remove what firstwright's script installer left behind, now that the plugin does its work.

Usage:
  python3 adapters/remove_old_install.py codex                 # list only, for this folder and the user
  python3 adapters/remove_old_install.py antigravity --remove  # remove what the list shows

Only the named tool is handled, because the other one may still rely on its script install.

What keeps this safe:
  - Everything is planned first. --remove changes nothing unless the plugin's own guard is on.
  - Roles go before the hooks that guard them, and hooks that a remaining role uses stay.
  - The project can be a clone with crafted links, so nothing is followed out of it.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
TOOLS = {"codex": "Codex", "antigravity": "Antigravity"}

# The arguments that the Antigravity installer gave to each of our scripts.
_AGY_SCRIPT = re.compile(r"(?:.*[\\/])?adapters[\\/]antigravity[\\/](agy_guard|agy_hooks)\.py")
_AGY_ARGS = {
    "agy_guard": re.compile(r"--role \S+"),
    "agy_hooks": re.compile(r"session-start|subagent-start|subagent-stop --role \S+"),
}

GUARD_NOT_ON = (
    "firstwright's plugin is not confirmed as active in {tool}. Until it is, the old hooks are the only guard"
    " that the roles have, so they must stay. Nothing was changed. Next: {step}, then run this command again."
)
NEXT_STEP = {
    "codex": "run the firstwright-setup skill and approve the plugin's hooks, outside the sandbox",
    "antigravity": "make sure that `agy plugin list` shows firstwright as enabled, and use the installed plugin's"
    " copy of this script, which the firstwright-setup skill does",
}


def _load(tool: str, name: str) -> ModuleType:
    """Load adapters/<tool>/<name>.py; the adapters share file names, so not by import."""
    spec = importlib.util.spec_from_file_location(f"{tool}_{name}", ROOT / "adapters" / tool / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- Paths ---


def _real(path: Path) -> Path:
    """Where path leads, with every link followed. Unlike resolve, this never fails on a loop."""
    return Path(os.path.realpath(path))


def _entry(path: Path) -> Path:
    """Where path itself is: links in its folders are followed, but not path when it is a link."""
    return _real(path.parent) / path.name


def _file_id(path: Path) -> tuple[int, int] | None:
    """The same for every path to one file, whatever links or letter case it uses."""
    try:
        info = os.stat(path)
    except (OSError, ValueError):
        return None
    return info.st_dev, info.st_ino


# --- The plan ---


class StoppedPartway(Exception):
    """A removal that failed after its first change. Its args are the cause and a line for each change made."""


def _line(path: Path, what: str) -> str:
    return f"  - {path} ({what})"


@dataclass
class Plan:
    """What to change, in order, and what to keep. Nothing is written before apply."""

    project: Path  # fully resolved
    project_level: Path | None  # .codex or .agents in the project; None when that is the user's own folder
    protected: set[Path] = field(default_factory=set)  # must stay, with everything below, whatever links there
    # Real location -> (path to show, what it is, the new text or None to remove it).
    changes: dict[Path, tuple[Path, str, str | None]] = field(default_factory=dict)
    kept: list[tuple[Path, str]] = field(default_factory=list)

    def protect(self, *places: Path) -> None:
        for place in places:
            self.protected |= {_entry(place), _real(place)}

    def leaves_project(self, path: Path) -> bool:
        """Whether path is at project level but really outside the project. Then it is reported and stays."""
        if self.project_level is None or not path.is_relative_to(self.project_level) or not os.path.lexists(path):
            return False
        real = _real(path)
        if real.is_relative_to(self.project):
            return False
        self.kept.append((path, f"it leads to {real}, outside the project"))
        return True

    def change(self, path: Path, what: str, text: str | None = None) -> None:
        # A new text goes through a link; a removal takes away the link itself.
        real = _entry(path) if text is None else _real(path)
        if any(real.is_relative_to(place) for place in self.protected):
            self.kept.append((path, "the plugin or its setup uses it"))
            return
        if real != path:
            what += f"; its real location is {real}"
        if text is None and path.is_symlink():
            what += f"; only the link goes, and {_real(path)} stays"
        self.changes.setdefault(real, (path, what, text))

    def remove_emptied(self, folder: Path) -> None:
        """Remove folder too when the changes so far take away everything in it."""
        if folder.is_dir() and not folder.is_symlink():
            entries = {_real(folder) / entry.name for entry in folder.iterdir()}
            if entries and entries <= set(self.changes):
                self.change(folder, "folder, empty after this")

    def change_hooks(self, path: Path, rest: dict, empty: dict) -> None:
        """Leave only rest in a hooks file. A file that then says nothing goes, unless it is a link."""
        if rest == empty and not path.is_symlink():
            self.change(path, "hooks file, holds only firstwright's hooks")
        else:
            text = json.dumps(rest, indent=2, ensure_ascii=False) + "\n"
            self.change(path, "only firstwright's hooks in it; the rest of the file stays", text)

    def check(self) -> None:
        for real, (_path, _what, text) in self.changes.items():
            if not os.access(real.parent, os.W_OK | os.X_OK):
                raise PermissionError(f"{real.parent} cannot be changed; nothing was changed")
            (text or "").encode("utf-8")

    def apply(self, write_through) -> None:
        self.check()
        done = []
        for real, (path, what, text) in self.changes.items():
            try:
                if text is not None:
                    write_through(path, text)
                elif real.is_dir() and not real.is_symlink():
                    real.rmdir()
                else:
                    real.unlink()
            except OSError as exc:
                if not done:
                    raise
                raise StoppedPartway(str(exc), *done) from exc
            done.append(_line(path, what))


def _start(project: Path, name: str, user: Path) -> tuple[list[Path], Plan]:
    """The folders to look in, and an empty plan. Only the user's folder when both are the same one."""
    ours = project / name
    if ours.exists() and user.exists() and ours.samefile(user):
        return [user], Plan(project, None)
    return [ours, user], Plan(project, ours)


def _links_first(paths: list[Path]) -> list[Path]:
    """So that a file which another level links to is emptied, and not taken away under the link."""
    return sorted(paths, key=lambda path: not path.is_symlink())


def _plan_roles(plan: Plan, installer: ModuleType, folder: Path) -> None:
    """Plan the removal of our role files in folder."""
    for path, text in installer.role_texts(folder).items():
        if plan.leaves_project(path):
            continue
        state = installer.role_file_state(path, text)
        if state in ("current", "outdated"):
            plan.change(path, "role")
        elif state != "missing":
            foreign = "not a file that firstwright wrote, or edited since an older version wrote it"
            plan.kept.append((path, foreign if state == "foreign" else "edited"))


# --- Codex ---


def plan_codex(installer: ModuleType, project: Path) -> tuple[list[Path], Plan]:
    shared, home = installer.shared_files, installer.codex_home()
    folders, plan = _start(project, ".codex", home)
    # Setup writes the roles in the Codex home, so only the hooks there are old.
    plan.protect(home / "plugins", *installer.role_texts(home / "agents"))
    inside = [folder for folder in folders if not plan.leaves_project(folder)]
    for agents in [folder / "agents" for folder in inside if folder == plan.project_level]:
        if not plan.leaves_project(agents):
            _plan_roles(plan, installer, agents)
            plan.remove_emptied(agents)
    for path in _links_first([folder / "hooks.json" for folder in inside]):
        if plan.leaves_project(path):
            continue
        rest = json.loads(shared.with_codex_hooks(path, {"hooks": {}}))
        if rest["hooks"] != shared.read_hooks(path).get("hooks", {}):
            plan.change_hooks(path, rest, {"hooks": {}})
    return folders, plan


# --- Antigravity ---


def _is_own_agy_handler(handler: object) -> bool:
    command = handler.get("command") if isinstance(handler, dict) else None
    try:
        python, script, *args = shlex.split(command) if isinstance(command, str) else ()
    except ValueError:  # too few words, or quotes that do not match
        return False
    found = _AGY_SCRIPT.fullmatch(script)
    return bool(
        python == "python3"
        and found
        and _AGY_ARGS[found.group(1)].fullmatch(" ".join(args))
        # The installer quoted every word, so any other shell syntax is the user's.
        and shlex.join([python, script, *args]) == command
    )


def _is_own_agy_group(group: object) -> bool:
    """Whether every command in a named group of Antigravity hooks is ours, and nothing else is in it."""
    if not isinstance(group, dict) or not all(isinstance(entries, list) for entries in group.values()):
        return False
    handlers = []
    for entry in (entry for entries in group.values() for entry in entries):
        inner = entry.get("hooks") if isinstance(entry, dict) else None
        handlers += inner if isinstance(inner, list) else [entry]
    return bool(handlers) and all(_is_own_agy_handler(handler) for handler in handlers)


def _named_json_files(role: Path) -> set[str]:
    """Everything in a role file that can be the name of a JSON file. Too many names do no harm."""
    names = set()
    for line in role.read_bytes().decode("utf-8", "replace").splitlines():
        if ".json" in line:
            names.add(re.sub(r"^\s*(?:hooks:)?\s*(?:- )?", "", line).strip(" \t'\""))  # may hold spaces
            names.update(re.findall(r"[^\s\"'\[\],]+\.json", line))
    return names


def _remaining_roles(plan: Plan, folder: Path) -> list[Path]:
    """The roles in and below folder that stay. Our own roles are planned by now."""
    return [path for path in folder.rglob("*.md") if _entry(path) not in plan.changes and path.is_file()]


def _mentions(role: Path, name: str) -> bool:
    return name in role.read_bytes().decode("utf-8", "replace").casefold()


def _used_hook_files(roles: list[Path]) -> tuple[dict[tuple[int, int], Path], set[tuple[Path, str]]]:
    """The files that these roles name, each with one such role; and every (role, file name) found this way."""
    used, found_names = {}, set()
    for role in roles:
        for name in _named_json_files(role):
            for folder in (role.parent, _real(role).parent):
                found = _file_id(folder / os.path.expanduser(name))
                if found:
                    used[found] = role
                    found_names.add((role, os.path.basename(name).casefold()))
    return used, found_names


def plan_antigravity(installer: ModuleType, project: Path) -> tuple[list[Path], Plan]:
    shared, user = installer.shared_files, installer.agy_user_dir()
    folders, plan = _start(project, ".agents", user)
    plan.protect(user / "plugins")
    plugins = project / ".agents" / "plugins"
    if _real(plugins).is_relative_to(project):
        plan.protect(plugins)
    mixed = "holds something that firstwright did not write"

    inside = [folder for folder in folders if not plan.leaves_project(folder)]
    agents_folders = [folder / "agents" for folder in inside if not plan.leaves_project(folder / "agents")]
    for agents in agents_folders:
        _plan_roles(plan, installer, agents)
    # A role in a folder that is left alone can still use hooks that are not, so look in every folder.
    remaining = {folder / "agents": _remaining_roles(plan, folder / "agents") for folder in folders}
    used, found_names = _used_hook_files([role for roles in remaining.values() for role in roles])
    for hooks in [agents / "hooks" for agents in agents_folders if not plan.leaves_project(agents / "hooks")]:
        for path in [hooks / f"{role.stem}.hooks.json" for role in installer.role_texts(hooks)]:
            groups = {} if plan.leaves_project(path) else shared.read_hooks(path)
            if not groups:
                continue
            # A role beside it can also name it in a way we cannot follow. Then the bare name is enough.
            name = path.name.casefold()
            unclear = (role for role in remaining[hooks.parent] if (role, name) not in found_names and _mentions(role, name))
            role = used.get(_file_id(path)) or next(unclear, None)
            if not all(_is_own_agy_group(group) for group in groups.values()):
                plan.kept.append((path, mixed))
            elif role:
                plan.kept.append((path, f"{role} uses it, and stays"))
            else:
                plan.change(path, "hooks of a role")
    for agents in agents_folders:
        plan.remove_emptied(agents / "hooks")
        plan.remove_emptied(agents)

    for path in _links_first([folder / "hooks.json" for folder in inside]):
        data = {} if plan.leaves_project(path) else shared.read_hooks(path)
        if "firstwright" not in data:
            continue
        if _is_own_agy_group(data["firstwright"]):
            plan.change_hooks(path, {name: group for name, group in data.items() if name != "firstwright"}, {})
        else:
            plan.kept.append((path, f'its "firstwright" group {mixed}'))
    return folders, plan


# --- Is the plugin's own guard on? ---


def agy_plugin_is_on(timeout: float = 30) -> bool:
    """Whether Antigravity says that this copy of firstwright is an enabled plugin. No clear answer is a no."""
    with tempfile.TemporaryFile() as out:
        try:
            # agy can be a wrapper, so it gets its own process group and the whole group is ended.
            proc = subprocess.Popen(
                ["agy", "plugin", "list", "--json"],
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            return False
        try:
            code = proc.wait(timeout)
        except subprocess.TimeoutExpired:
            return False
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass  # macOS reports a group that has already exited as a permission error
            proc.wait()
        out.seek(0)
        try:
            plugins = json.loads(out.read())
        except ValueError:
            return False
    return code == 0 and isinstance(plugins, list) and any(_is_this_plugin(plugin) for plugin in plugins)


def _is_this_plugin(plugin: object) -> bool:
    if not isinstance(plugin, dict) or not isinstance(plugin.get("path"), str):
        return False
    return plugin.get("name") == "firstwright" and plugin.get("enabled") is True and _real(plugin["path"]) == ROOT


def require_plugin_guard(tool: str) -> None:
    is_on = _load("codex", "setup").approval_state() == "on" if tool == "codex" else agy_plugin_is_on()
    if not is_on:
        raise ValueError(GUARD_NOT_ON.format(tool=TOOLS[tool], step=NEXT_STEP[tool]))


# --- Command line ---


def report(tool: str, folders: list[Path], plan: Plan, removed: bool) -> list[str]:
    if not plan.changes and not plan.kept:
        return [f"No old {TOOLS[tool]} script install is left over in {' or '.join(map(str, folders))}."]
    lines = [f"Looked for an old {TOOLS[tool]} script install in {' and '.join(map(str, folders))}."]
    if plan.changes:
        lines.append("Removed:" if removed else "Would remove:")
        lines += [_line(path, what) for path, what, _text in plan.changes.values()]
    else:
        lines.append("Nothing to remove.")
    if plan.kept:
        lines.append("Kept:" if removed else "Keeps:")
        lines += [_line(path, why) for path, why in plan.kept]
    lines.append("A firstwright section in AGENTS.md, if there is one, stays, because other tools may use it.")
    if plan.changes and not removed:
        lines.append("Nothing was changed. To remove these, run this command again with --remove.")
    return lines


def main(argv: list[str] | None = None) -> int:
    # The guard keeps roles from using --remove by its name, so a shortened form must not work.
    parser = argparse.ArgumentParser(
        description="List or remove what firstwright's script installer left behind.", allow_abbrev=False
    )
    parser.add_argument("tool", choices=tuple(TOOLS), help="The tool whose old install to look for.")
    parser.add_argument("--project", default=".", help="Project folder to look in, besides the user's. Defaults to cwd.")
    parser.add_argument("--remove", action="store_true", help="Remove what the list shows. Without it nothing changes.")
    args = parser.parse_args(argv)
    installer = _load(args.tool, "install")
    visible = installer.shared_files.visible
    try:
        project = _real(Path(args.project))
        if not project.is_dir():
            raise ValueError(f"{project} is not a folder.")
        find = {"codex": plan_codex, "antigravity": plan_antigravity}[args.tool]
        folders, plan = find(installer, project)
        if args.remove and plan.changes:
            os.chdir(project)  # the tools answer for the current folder
            require_plugin_guard(args.tool)
            plan.apply(installer.shared_files.write_through)
    except StoppedPartway as exc:
        cause, *done = map(visible, exc.args)
        lines = [f"Error: the removal stopped partway: {cause}", "Already removed:", *done]
        lines.append("Fix the cause, then run this command again with --remove to finish the job.")
        print("\n".join(lines), file=sys.stderr)
        return 2
    except PermissionError as exc:
        print(visible(f"Error: {exc}. Run this command again outside the sandbox."), file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError) as exc:  # RuntimeError: no home folder, or a loop of links
        print(visible(f"Error: {exc}"), file=sys.stderr)
        return 2
    print("\n".join(map(visible, report(args.tool, folders, plan, args.remove))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
