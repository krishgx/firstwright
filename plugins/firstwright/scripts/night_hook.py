"""The hook of the autopilot skill, for three events of the main session.

- `PreToolUse`: what the session may do while its night run is on. When the run is over, the same limits stay
  until the user writes. Without a run of this session it allows everything, and only leaves the sign that
  `autopilot.py start` looks for, and `continue` too.
- `UserPromptSubmit`: leaves the mark `user.json` when the user wrote. It counts once the run is over: from a message
  after the end for good, from an earlier one until the end of that turn.
- `Stop`: removes a mark from before the end, and keeps the session going while its run is on (night_stop.py).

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
import night_session
from night_commands import ASIDE, Night, check_line, is_inside, is_local, spell_out

WAY_OUT = "the user ends the run with `/firstwright:autopilot stop`"
LIFT = "the user lifts the limits by writing a message in this session"
NOT_THE_USER = ("<", "[SYSTEM NOTIFICATION")  # how the message of an automatic wake-up starts
FREE = {
    "Read", "Glob", "Grep", "LSP", "ToolSearch", "Skill", "BashOutput", "KillShell", "TodoWrite", "WebFetch", "WebSearch", "PushNotification",
}
GUARDED = {"Bash": "shell", "Monitor": "shell", "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit", "Write": "write"}
PLANNING = {"save", "check", "discard", "start"}
HELPER_ID = re.compile(r"a[0-9a-f]{16}")


def script_call(argv):
    """What `autopilot.py` is asked to do in this part of a command, or ""."""
    words = guard_core._unwrap(argv)
    if words and os.path.basename(words[0]).startswith("python"):
        words = words[1:]
        while words and words[0].startswith("-"):  # such as `-u`
            words = words[1:]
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
    reason = re.sub(r" for subagents(; the (orchestrator|main session)[^.]*)?", "", decision.reason).rstrip(".")  # here it is the main session
    return "" if decision.allowed else f"{reason}. At night this session has a developer's limits: {ASIDE}"


def refusal(payload, tool, given, run, tree):
    """Why this tool may not run at night, or ""."""
    way_out = WAY_OUT if run["state"] == "running" else LIFT
    if payload.get("permission_mode") == "bypassPermissions":
        return f"the mode bypassPermissions skips all checks, so nothing runs in it at night; {way_out}, or switches to auto mode"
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
            return f"the night worktree {tree} is missing, so files and commands cannot be checked; {way_out}"
        kind, command = GUARDED[tool], spell_out(given.get("command") or "")
        if kind != "shell":
            return guarded(payload, tree, kind, path=given.get("notebook_path" if tool == "NotebookEdit" else "file_path"))
        if any(script_call(argv) in PLANNING for argv, _ in guard_core._split_shell(command)):
            return "planning or starting a night needs the user, so `autopilot.py` does not do that now"
        night = Night(run["packages"], payload.get("cwd") or "", str(tree), lambda path: guarded(payload, tree, "write", path=path), tuple(run.get("checks", ())))
        return guarded(payload, tree, kind, command=command) or check_line(command, night)
    if tool.startswith("mcp__") and "playwright" in tool.split("__")[1].lower():
        url = given.get("url") or ""
        if url and not (url.lower().startswith(("file:", "about:")) or is_local(url)):
            return "the browser opens only pages of this computer at night. Read other pages with `WebFetch`"
        return ""
    if tool in FREE or re.fullmatch(r"Task[A-Z]\w+", tool):
        return ""
    return f"{tool or 'this tool'} is not available at night. Use files, the shell, firstwright helpers and web reading, or set the ticket aside"


def find_run(payload):
    """The project and its newest run that was started, or None for both; and whether this session started it."""
    folder = os.environ.get("CLAUDE_PROJECT_DIR") or payload["cwd"]
    if not fwlib.git_root(Path(folder) / "_"):
        return None, None, False
    project = autopilot.Project(folder)
    run = project.latest(started=True)  # a new plan does not lift the limits
    return project, run, bool(run) and run["session"] == payload["session_id"]


def user_mark(project, run):
    """The file that is there when the user wrote."""
    return project.runs / run["id"] / "user.json"


def judge(payload):
    """Why this tool may not run, or ""."""
    tool, given = payload.get("tool_name") or "", payload.get("tool_input") or {}
    command = given.get("command") or "" if tool == "Bash" else ""
    if is_stop(command):
        return ""  # also when nothing else works
    project, run, own = find_run(payload)
    over = own and run["state"] != "running"
    if own and not over:
        night_session.saw(project, run, payload["session_id"])
    calls = {script_call(argv) for argv, _ in guard_core._split_shell(command)} if project else set()
    if run and run["state"] == "running" and "continue" in calls:
        leave_sign(project, run, payload)
    if own and not (over and user_mark(project, run).exists()):
        reason = refusal(payload, tool, given, run, project.tree(run["id"]))
        return f"the run {run['id']} is over, but its limits stay: {LIFT}. {reason}" if over and reason else reason
    if "start" in calls:
        plan = project.latest()
        if plan and plan["state"] == "planned":
            leave_sign(project, plan, payload)
    return ""


def leave_sign(project, run, payload):
    """Show `autopilot.py start` and `continue` that this hook answers, and in which permission mode."""
    fwlib.write_atomic(project.sign(run), json.dumps({"session": payload["session_id"], "mode": payload.get("permission_mode"), "time": time.time()}))


def note_user(payload):
    """Leave the mark when the user wrote, and not when a helper, a command or a timer woke the session."""
    project, run, own = find_run(payload)
    if own and run["state"] == "running":
        night_session.saw(project, run, payload["session_id"])
    if payload["prompt"].lstrip().startswith(NOT_THE_USER):
        return
    if own:
        over = run["state"] != "running"
        fwlib.write_atomic(user_mark(project, run), json.dumps({"time": time.time(), "over": over}))
        if over:  # the report stands right above
            fwlib.write_atomic(project.report_read(run), "")


def running(tasks):
    """What runs in the background: "helper" (also `autopilot.py finish` and `next`), "timer" and "other"."""
    found = set()
    for task in tasks:
        if task.get("status") != "running":
            continue
        calls = {script_call(argv) for argv, _ in guard_core._split_shell(task.get("command") or "")} if task.get("type") == "shell" else set()
        if task.get("type") == "subagent" or calls & {"finish", "next"}:
            found.add("helper")
        else:
            found.add("timer" if "timer" in calls else "other")
    return found


def keep_going(payload):
    """What the session does next instead of ending its turn, or ""."""
    project, run, own = find_run(payload)
    if not own:
        return ""
    mark = user_mark(project, run)
    if not fwlib._read_json(mark).get("over"):
        mark.unlink(missing_ok=True)
    if run["state"] != "running":
        return ""
    night_session.saw(project, run, payload["session_id"])
    import night_stop  # only here, so a mistake in it cannot stop the check of the tools

    step = night_stop.next_step(project, run, running(payload.get("background_tasks") or ()))
    if not step:
        night_session.saw(project, run, payload["session_id"], open_turn=False)
    return step


def main(stream=None):
    event = ""
    try:
        payload = json.loads(stream.read() if stream else sys.stdin.buffer.read().decode("utf-8", "replace"))
        event = payload.get("hook_event_name")
        if event == "UserPromptSubmit":
            note_user(payload)
            return 0
        if event == "Stop":
            if text := keep_going(payload):
                fwlib.emit({"decision": "block", "reason": text})
            return 0
        reason = judge(payload)
    except Exception as exc:  # noqa: BLE001 - a night without this check is worse than a stopped one
        if event == "UserPromptSubmit":
            return 0  # without the mark the limits stay, and a refusal says why
        if event == "Stop":  # going on would only loop
            fwlib.emit({"systemMessage": f"autopilot: the session ends its turn here, because the check for the next step failed: {autopilot.one_line(exc)}"})
            return 0
        reason = f"the night check failed, so nothing runs: {autopilot.one_line(exc)}; {WAY_OUT}"
    if reason:
        fwlib.emit_decision("deny", f"autopilot: {reason}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
