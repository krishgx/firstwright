"""The hook of the autopilot skill, for three events of the main session.

- `PreToolUse`: what the session may do while its night run is on. When the run is over, the same limits stay
  until the user writes. Without a run of this session it allows everything, and only leaves the sign that
  `autopilot.py start` looks for, and `continue` too.
- `UserPromptSubmit`: stops the heartbeat of the night (night_beat.py) while it is not needed, and leaves the mark `user.json` when the user wrote. It counts once the run is over: from a message
  after the end for good, from an earlier one until the end of that turn.
- `Stop`: removes a mark from before the end, and keeps the session going while its run is on (night_stop.py).

Helpers do not come by here: guard.py asks `helper_refusal` for them (night_helper.py). Like the guard, this is a seatbelt against honest mistakes, not a sandbox.
The rules for single shell commands are in night_commands.py.
"""

from __future__ import annotations

import json
import os
import re
import signal
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import autopilot
import fwlib
import guard_core
import night_beat
import night_reviews
import night_session
from night_commands import ASIDE, Night, check_line, is_inside, is_local

WAY_OUT = "the user ends the run with `/firstwright:autopilot stop`"
LIFT = "the user lifts the limits by writing a message in this session"
NOT_THE_USER = ("<", "[SYSTEM NOTIFICATION")  # how the message of an automatic wake-up starts
FREE = {
    "Read", "Glob", "Grep", "LSP", "ToolSearch", "Skill", "BashOutput", "KillShell", "TodoWrite", "WebFetch", "WebSearch", "PushNotification", "CronList", "CronDelete",
}
READING = {"Read", "Glob", "Grep", "ToolSearch", "Skill", "EnterWorktree"}  # what a session may still do after another one took over
GUARDED = {"Bash": "shell", "Monitor": "shell", "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit", "Write": "write"}
PLANNING = {"save", "check", "discard", "start"}
HELPERS = {"fullstack-developer", "surgeon-reviewer", "security-reviewer"}  # the others have a browser, which only this hook limits
HELPER_ID = re.compile(r"a[0-9a-f]{16}")
SLOWEST = 7  # seconds; Claude Code gives a hook 10, and lets the tool run when it takes longer


@contextmanager
def deadline(seconds=None):
    """Raise when a check takes too long, so that it refuses. Windows has no such signal."""

    def late(*_):
        raise TimeoutError("it took too long")

    if not hasattr(signal, "SIGALRM"):
        yield
        return
    before = signal.signal(signal.SIGALRM, late)
    signal.alarm(seconds or SLOWEST)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)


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


def at_night(payload, run, tree, command):
    """Why the night's own rules refuse a shell command, or ""."""
    return check_line(command, Night(run["packages"], payload.get("cwd") or "", str(tree), lambda path: guarded(payload, tree, "write", path=path), tuple(run.get("checks", ()))))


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
        if fwlib.agent_role(given.get("subagent_type")) not in HELPERS:
            return "a night needs only a developer and the two reviewers: `finish` runs the checks, and this session looks at pages itself. Do it that way"
        return "helpers work in the night worktree. Start this one without `isolation`" if given.get("isolation") else ""
    if tool == "CronCreate":
        return "" if night_beat.is_beat(given.get("prompt")) else f"at night only the heartbeat is scheduled: {night_beat.ASK}"
    if tool == "SendMessage":
        return "" if HELPER_ID.fullmatch(str(given.get("to"))) else "messages go only to a helper of this session, by its agent id. Use that id, or start a new helper"
    if tool == "EnterWorktree":
        path = given.get("path")
        return "" if path and os.path.realpath(path) == os.path.realpath(tree) else f"all work happens in the night worktree. Enter only {tree}"
    if tool in GUARDED:
        if not (tree / ".git").exists():  # else the guard would take the main checkout for the workspace
            return f"the night worktree {tree} is missing, so files and commands cannot be checked; {way_out}"
        kind, command = GUARDED[tool], given.get("command") or ""
        if kind != "shell":
            return guarded(payload, tree, kind, path=given.get("notebook_path" if tool == "NotebookEdit" else "file_path"))
        if any(script_call(argv) in PLANNING for argv, _ in guard_core._split_shell(command)):
            return "planning or starting a night needs the user, so `autopilot.py` does not do that now"
        return guarded(payload, tree, kind, command=command) or at_night(payload, run, tree, command)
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


def limits(payload):
    """The project, and the run whose limits this session has now, or None for it. For the hooks that are always there.

    Opening a session again ends the limits, because the hooks of the skill are gone then; `session.json` tells that.
    """
    project, run, own = find_run(payload)
    on = own and night_session.last(project, run).get("session") == payload["session_id"]
    return project, run if on and (run["state"] == "running" or not user_mark(project, run).exists()) else None


def helper_refusal(payload):
    """Why a helper of this session may not run a shell command, or "". What it may do by day, the guard has already checked."""
    try:
        project, run = limits(payload)
    except autopilot.Refused:  # a run that cannot be read concerns only the session that builds it
        if night_session.builds(night_reviews.main_of(os.environ.get("CLAUDE_PROJECT_DIR") or payload["cwd"]), payload["session_id"]):
            raise
        return ""
    if not run:
        return ""
    command = (payload.get("tool_input") or {}).get("command") or ""
    if any(script_call(argv) for argv, _ in guard_core._split_shell(command)):
        return "only the main session runs `autopilot.py`. Report what you did, and it takes the next step"
    tree = project.tree(run["id"])
    return guarded(payload, tree, "shell", command=command) or at_night(payload, run, tree, command)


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
        if tool in ("Agent", "Task"):
            night_session.know_helpers(project, run, payload.get("transcript_path"))
    calls = {script_call(argv) for argv, _ in guard_core._split_shell(command)} if project else set()
    if run and run["state"] == "running" and "continue" in calls:
        leave_sign(project, run, payload)
    if run and run["state"] == "running" and payload["session_id"] in run.get("replaced", ()):
        harmless = tool in READING or (calls and calls <= {"continue", "show", "report"})
        return "" if harmless else f"another session took over the run {run['id']}, so this one changes nothing any more. The user closes it"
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
    """Leave the mark when the user wrote, and not when a helper, a command or a timer woke the session. Returns why the message goes no further, or ""."""
    project, run, own = find_run(payload)
    on = own and run["state"] == "running"
    if night_beat.is_beat(payload["prompt"]) and (early := night_beat.too_early(project, run) if on else "this session builds no night now"):
        return early
    if on:
        night_session.saw(project, run, payload["session_id"])
    if payload["prompt"].lstrip().startswith(NOT_THE_USER):
        return ""
    if own:
        over = run["state"] != "running"
        fwlib.write_atomic(user_mark(project, run), json.dumps({"time": time.time(), "over": over}))
        if over:  # the report stands right above
            fwlib.write_atomic(project.report_read(run), "")
    return ""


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
    if text := night_beat.missing(project, run, payload.get("session_crons")):
        return text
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
            if early := note_user(payload):
                fwlib.emit({"decision": "block", "reason": f"autopilot: {early}", "hookSpecificOutput": {"hookEventName": event, "suppressOriginalPrompt": True}})
            return 0
        if event == "Stop":
            if text := keep_going(payload):
                fwlib.emit({"decision": "block", "reason": text})
            return 0
        with deadline():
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
