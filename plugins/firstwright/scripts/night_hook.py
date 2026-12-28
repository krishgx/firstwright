"""PreToolUse hook of the autopilot skill: what the main session may do while its night run is on.

Without a run of this session it allows everything, and only leaves the sign that `autopilot.py start` looks for.
Helpers do not come by here; guard.py limits them. Like the guard, this is a seatbelt against honest mistakes, not a sandbox.
The rules for single shell commands are in night_commands.py.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import autopilot
import fwlib
import guard_core
from night_commands import ASIDE, Night, check_line, is_inside, is_local, spell_out

WAY_OUT = "the user ends the run with `/firstwright:autopilot stop`"
FREE = {
    "Read", "Glob", "Grep", "LSP", "ToolSearch", "Skill", "BashOutput", "KillShell", "ScheduleWakeup", "TodoWrite", "WebFetch", "WebSearch", "PushNotification",
}
GUARDED = {"Bash": "shell", "Monitor": "shell", "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit", "Write": "write"}
HELPER_ID = re.compile(r"a[0-9a-f]{16}")


def script_call(argv):
    """What `autopilot.py` is asked to do in this part of a command, or ""."""
    words = guard_core._unwrap(argv)
    words = words[1:] if words and os.path.basename(words[0]).startswith("python") else words
    return words[1] if len(words) > 1 and re.split(r"[\\/]", words[0])[-1] == "autopilot.py" else ""


def is_stop(command):
    """Whether the whole command is `autopilot.py stop`, with nothing that runs or writes something else."""
    parts = list(guard_core._split_shell(command))
    return bool(parts) and all(script_call(argv) == "stop" and not redirs for argv, redirs in parts) and not re.search(r"`|[$<>]\(", command)


def guarded(payload, tree, kind, *, command="", path=None):
    """Why the guard would stop a developer here, or ""."""
    decision = guard_core.decide(guard_core.NormalizedEvent(
        tool_kind=kind, role="fullstack-developer", is_subagent=True, command=command, paths=(path,) if path else (),
        cwd=payload.get("cwd") or "", session_id=payload["session_id"], workspace=str(tree),
    ))
    return "" if decision.allowed else f"{decision.reason.rstrip('.')}. At night this session has a developer's limits: {ASIDE}"


def refusal(payload, tool, given, run, tree):
    """Why this tool may not run at night, or ""."""
    if payload.get("permission_mode") == "bypassPermissions":
        return f"the mode bypassPermissions skips all checks, so nothing runs in it at night; {WAY_OUT}, or switches to auto mode"
    if tool == "AskUserQuestion":
        return "nobody can answer at night. Decide small things from the plan, `taste.md` and the project's style and note the choice; for bigger ones set the ticket aside with the question"
    if tool in ("Agent", "Task"):
        if not fwlib.agent_role(given.get("subagent_type")):
            return "only `firstwright:` helpers start at night, because the guard limits those. Use one of them"
        if not is_inside(payload.get("cwd"), tree):
            return f"a helper works in the folder that this session is in, and that is outside the night worktree. Go to {tree} first"
        return "helpers work in the night worktree. Start this one without `isolation`" if given.get("isolation") else ""
    if tool == "SendMessage":
        return "" if HELPER_ID.fullmatch(str(given.get("to"))) else "messages go only to a helper of this session, by its agent id. Use that id, or start a new helper"
    if tool == "EnterWorktree":
        path = given.get("path")
        return "" if path and os.path.realpath(path) == os.path.realpath(tree) else f"all work happens in the night worktree. Enter only {tree}"
    if tool in GUARDED:
        if not (tree / ".git").exists():  # else the guard would take the main checkout for the workspace
            raise ValueError(f"the night worktree {tree} is missing")
        kind, command = GUARDED[tool], spell_out(given.get("command") or "")
        if kind != "shell":
            return guarded(payload, tree, kind, path=given.get("notebook_path" if tool == "NotebookEdit" else "file_path"))
        night = Night(run["packages"], payload.get("cwd") or "", str(tree), lambda path: guarded(payload, tree, "write", path=path))
        return guarded(payload, tree, kind, command=command) or check_line(command, night)
    if tool.startswith("mcp__") and "playwright" in tool.split("__")[1].lower():
        url = given.get("url") or ""
        if url and not (url.lower().startswith(("file:", "about:")) or is_local(url)):
            return "the browser opens only pages of this computer at night. Read other pages with `WebFetch`"
        return ""
    if tool in FREE or re.fullmatch(r"Task[A-Z]\w+", tool):
        return ""
    return f"{tool or 'this tool'} is not available at night. Use files, the shell, firstwright helpers and web reading, or set the ticket aside"


def judge(payload):
    tool, given = payload.get("tool_name") or "", payload.get("tool_input") or {}
    command = given.get("command") or "" if tool == "Bash" else ""
    if is_stop(command):
        return ""  # also when nothing else works
    folder = os.environ.get("CLAUDE_PROJECT_DIR") or payload["cwd"]
    if not fwlib.git_root(Path(folder) / "_"):
        return ""
    project = autopilot.Project(folder)
    run = project.latest()
    if run and run["state"] == "running" and run["session"] == payload["session_id"]:
        return refusal(payload, tool, given, run, project.tree(run["id"]))
    if run and run["state"] == "planned" and any(script_call(argv) == "start" for argv, _ in guard_core._split_shell(command)):
        fwlib.write_atomic(project.sign(run), json.dumps({"session": payload["session_id"], "mode": payload.get("permission_mode"), "time": time.time()}))
    return ""


def main(stream=None):
    try:
        reason = judge(json.loads(stream.read() if stream else sys.stdin.buffer.read().decode("utf-8", "replace")))
    except Exception as exc:  # noqa: BLE001 - a night without this check is worse than a stopped one
        reason = f"the night check failed, so nothing runs: {autopilot.one_line(exc)}; {WAY_OUT}"
    if reason:
        fwlib.emit_decision("deny", f"autopilot: {reason}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
