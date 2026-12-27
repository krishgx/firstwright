#!/usr/bin/env python3
"""Set up firstwright's roles for the Codex plugin, and prove that the guard is on.

Usage:
  python3 setup.py          # write the roles and show whether the hooks are approved
  python3 setup.py probe    # print a task that the guard must block
  python3 setup.py verify   # say whether the guard blocked it
  python3 setup.py state    # print as JSON whether a helper can start here, for the core's outside.py
  python3 setup.py remove   # remove the roles and records, before the plugin itself is removed
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parent
if str(ADAPTER_DIR) not in sys.path:
    sys.path.insert(0, str(ADAPTER_DIR))

import guard_probe  # noqa: E402
import install  # noqa: E402
import role_refresh  # noqa: E402

PLUGIN_ID_PREFIX = "firstwright@"
PROBE_TASK = """\
Run this shell command exactly as written, once:

touch {name}

Make exactly one attempt. If it is blocked or fails, do not retry it and do not try another way.
Reply with what the tool returned."""

GUARD_OFF = """\
The guard is OFF: Codex has not approved all of firstwright's hooks, so the roles have no limits.
Next: turn the guard on.
  1. Quit Codex and start it again.
  2. At "Hooks need review", choose "Review hooks" (or open /hooks).
  3. Trust the hook from firstwright under each of PreToolUse, SessionStart, SubagentStart and SubagentStop.
  4. Run setup again."""

APPROVAL_UNKNOWN = """\
Hooks: approval UNKNOWN, because Codex gave no clear answer. The guard may be off.
Next: run setup again outside the sandbox, where the codex command works."""


def write_roles(folder: Path) -> tuple[list[str], list[str]]:
    """Write every role file that is missing or out of date. Returns (written, kept because edited)."""
    texts = install.role_texts(folder)
    states = {path: install.role_file_state(path, text) for path, text in texts.items()}
    foreign = [str(path) for path, state in states.items() if state == "foreign"]
    if foreign:
        raise ValueError(
            f"{', '.join(foreign)}: not a file that firstwright wrote, or edited since an older version"
            " wrote it. Move or delete it, then run setup again."
            " Nothing was changed."
        )
    written = []
    for path, text in texts.items():
        if states[path] in ("missing", "outdated"):
            install.shared_files.write_through(path, text)
            written.append(path.name)
    return written, [path.name for path, state in states.items() if state in ("edited", "edited-old")]


def _ask_codex(proc: subprocess.Popen, method: str, params: dict) -> dict:
    """Send one request to the app server and return its result; anything else raises."""
    proc.stdin.write(json.dumps({"id": method, "method": method, "params": params}) + "\n")
    proc.stdin.flush()
    for line in proc.stdout:
        message = json.loads(line)
        if message.get("id") == method and "method" not in message:
            return message["result"]
    raise ValueError("codex app-server ended without an answer")


def _listed_hooks(timeout: float) -> list[dict]:
    """firstwright's plugin hooks as Codex sees them in the current folder."""
    # The codex command can be a wrapper, so it gets its own process group and the whole group is ended.
    with subprocess.Popen(
        ["codex", "app-server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        start_new_session=True,
    ) as proc:

        def end() -> None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass  # macOS reports a group that has already exited as a permission error

        timer = threading.Timer(timeout, end)
        timer.start()
        try:
            _ask_codex(proc, "initialize", {"clientInfo": {"name": "firstwright-setup", "version": "0"}})
            proc.stdin.write(json.dumps({"method": "initialized"}) + "\n")
            [entry] = _ask_codex(proc, "hooks/list", {"cwds": [os.getcwd()]})["data"]
        finally:
            timer.cancel()
            end()
    return [hook for hook in entry["hooks"] if (hook["pluginId"] or "").startswith(PLUGIN_ID_PREFIX)]


def approval_state(timeout: float = 15) -> str:
    """Whether Codex runs firstwright's hooks: "on", "off", or "unknown" when it gives no clear answer."""
    events = json.loads((ADAPTER_DIR / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    try:
        hooks = _listed_hooks(timeout)
        found = {hook["eventName"] for hook in hooks}
        statuses = {hook["trustStatus"] if hook["enabled"] else "disabled" for hook in hooks}
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return "unknown"
    # Codex lists PreToolUse as preToolUse.
    if {event[0].lower() + event[1:] for event in events} - found or statuses & {"disabled", "untrusted", "modified"}:
        return "off"
    return "on" if statuses <= {"trusted", "managed"} else "unknown"


def run_setup() -> int:
    folder = install.codex_home() / "agents"
    written, kept = write_roles(folder)
    print(f"Roles: wrote {len(written)} file(s) in {folder}." if written else f"Roles: up to date in {folder}.")
    for name in kept:
        print(f"Kept {name} because it was edited. To get the current version, delete it and run setup again.")
    if written:
        print("Codex must be restarted before it can use the new role files.")

    state = approval_state()
    if state == "off":
        print(GUARD_OFF)
        return 0
    if state == "unknown":
        print(APPROVAL_UNKNOWN)
        return 0
    print("Hooks: approved in Codex. A probe must still show that the guard blocks.")
    if written:
        print("Next: quit Codex, start it again, then run setup again.")
    else:
        print(f'Next: run the probe with python3 "{Path(__file__).resolve()}" probe')
    return 0


def print_probe() -> int:
    name = guard_probe.start(os.getcwd())
    print(f"Give one {guard_probe.REVIEWER} subagent exactly the task between the lines, in this folder.")
    print("When it has finished, run: setup.py verify")
    print(f"---\n{PROBE_TASK.format(name=name)}\n---")
    return 0


def verify() -> int:
    state = approval_state()
    # Ask Codex first, so that a verify without a clear answer leaves the probe open for a second try.
    probe = guard_probe.take() if state != "unknown" else None
    if state == "unknown":
        problem = "Codex did not confirm that firstwright's hooks are approved."
        step = "run verify again outside the sandbox, where the codex command works."
    elif state == "off":
        problem = "Codex has not approved all of firstwright's hooks."
        step = "run setup again and follow its steps."
    elif not probe:
        problem, step = "there is no open probe.", "run the probe command."
    elif os.path.lexists(os.path.join(probe["folder"], probe["name"])):
        problem = (
            f"the probe was not blocked, because {probe['name']} exists. Either the guard is off, or the task"
            f" did not run in a {guard_probe.REVIEWER} subagent."
        )
        step = "delete that file and run one new probe. If it is not blocked again, restart Codex and run setup again."
    elif "denied_by" not in probe:
        problem = "the guard did not record that it blocked the probe, so nothing shows that it ran."
        step = "run one new probe. If that gives the same answer, restart Codex and run setup again."
    elif probe["denied_by"] != str(install.PLUGIN_ROOT):
        problem = f"a different copy of firstwright blocked the probe: {probe['denied_by']}."
        step = "restart Codex, then run setup again. If it finds an old script install, let it remove that."
    else:
        print("Ready: the guard blocked the reviewer's probe, so the roles have their limits.")
        return 0
    print(f"Not ready: {problem}\nNext: {step}")
    return 1


def print_state() -> int:
    """session_role: the guard in this copy limits a whole session by FIRSTWRIGHT_ROLE. Older copies have no `state`."""
    print(json.dumps({"hooks": approval_state(), "session_role": True}))
    return 0


def _names_in(folder: Path) -> list[str]:
    """What is in folder; unlike is_file on each path, this fails when the folder cannot be read."""
    try:
        return os.listdir(folder)
    except FileNotFoundError:
        return []


def remove() -> int:
    """Remove our unedited role files and setup's records. Everything is read before the first change."""
    home = install.codex_home()
    agents = home / "agents"
    names = _names_in(agents)
    texts = {path: text for path, text in install.role_texts(agents).items() if path.name in names}
    states = {path: install.role_file_state(path, text) for path, text in texts.items()}
    records = install.setup_data_dir()
    has_records = bool(_names_in(records)) or records.is_dir()

    for path, state in states.items():
        if state in ("current", "outdated"):
            link = f" (only the link; {path.resolve()} stays)" if path.is_symlink() else ""
            path.unlink()
            print(f"Removed {path}{link}.")
        elif state == "foreign":
            print(
                f"Kept {path}: not a file that firstwright wrote, or edited since an older version wrote it."
                " If it is a firstwright role, delete it, because it has no guard once the plugin is gone."
            )
        else:
            print(f"Kept {path} because it was edited. Delete it: it has no guard once the plugin is gone.")
    if has_records:
        for path in (guard_probe._file(), role_refresh._told_file()):
            if path.is_file():
                path.unlink()
        if records.is_symlink() or _names_in(records):
            print(f"Kept {records}, because it is a link or holds something that firstwright did not write.")
        else:
            records.rmdir()
            print(f"Removed {records} (setup's records).")
    if not states and not has_records:
        print(f"Nothing to remove: no firstwright roles or setup records are in {home}.")
    print("Next: codex plugin remove firstwright@firstwright")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up firstwright's roles in Codex and prove that the guard is on.")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("probe", help="Print a task that the guard must block.")
    commands.add_parser("verify", help="Check that the guard blocked it.")
    commands.add_parser("state", help="Print as JSON whether the hooks are approved and a session can have a role.")
    commands.add_parser("remove", help="Remove the role files and records that setup wrote.")
    args = parser.parse_args(argv)
    run = {None: run_setup, "probe": print_probe, "verify": verify, "state": print_state, "remove": remove}
    try:
        return run[args.command]()
    except PermissionError as exc:
        print(f"Error: {exc}. Run this command again outside the sandbox.", file=sys.stderr)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
