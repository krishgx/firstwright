"""Whether the session that builds the night has its limits, and how long it could not work.

Claude Code drops the hooks of a skill when a session is closed, also when the user opens it again. So night_hook.py
leaves `session.json` in the run's folder at each tool, a session that is opened again removes it (session_start.py),
and the commands of the night work only while it is there.

A turn that fails, such as at a usage limit, has no `Stop`. A long gap in an open turn is time without work, and it does
not count for the two hours of a ticket. Between two turns only the timer sees that the computer slept.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import fwlib
import night_reviews
from autopilot_plan import Refused

GAP = 15 * 60  # seconds in an open turn without a tool; a command in the foreground takes at most 10 minutes
SILENT = 12 * 60  # seconds in which a helper writes nothing: it hangs, because its longest command takes 10 minutes
GO_ON = "`/firstwright:autopilot continue`"


def file_of(project, run):
    return project.runs / run["id"] / "session.json"


def _ref(run):
    return next((ticket["ref"] for ticket in run.get("tickets", ()) if ticket["state"] == "building"), None)


def last(project, run):
    """What `session.json` says."""
    return fwlib._read_json(file_of(project, run))


def keep(project, run, **more):
    fwlib.write_atomic(file_of(project, run), json.dumps({**last(project, run), **more}))


def pause(project, run, start, end, ref=None):
    """Nobody worked on the ticket in this time. The same time can come from a closed session and from the timer."""
    if (ref := ref or _ref(run)) and end > start:
        with open(project.runs / run["id"] / "session-pauses.jsonl", "a", encoding="utf-8") as file:
            file.write(json.dumps({"ref": ref, "time": start, "end": end}) + "\n")


def saw(project, run, session, *, open_turn=True):
    """The hook answers in this session: a tool or a prompt, or with `open_turn=False` the end of a turn."""
    seen, now = last(project, run), time.time()
    before, was_closed = seen.get("time", now), "session" in seen and not seen["session"]
    if was_closed or (seen.get("open") and now - before > GAP):
        pause(project, run, before, now)
    keep(project, run, session=session, time=now, open=open_turn)


def came_back(project, run, since):
    """The session goes on after it was closed. `since` is when the run was last at work; the time from then on is a pause."""
    pause(project, run, since, time.time())
    keep(project, run, session=run["session"], time=time.time(), open=True, asked=False)


def know_helpers(project, run, transcript):
    """Remember where Claude Code keeps what the helpers of this session write."""
    folder = str(Path(str(transcript)).with_suffix("") / "subagents") if transcript else None
    if folder and last(project, run).get("helpers") != folder:
        keep(project, run, helpers=folder)


def helper_wrote(project, run):
    """When a helper last wrote something, or None when that is not known."""
    folder = last(project, run).get("helpers")
    try:
        return max((file.stat().st_mtime for file in Path(folder).glob("agent-*.jsonl")), default=None) if folder else None
    except OSError:
        return None


def closed(project, run):
    """The session was opened again, so the hooks of the skill are gone. The rest stays."""
    if last(project, run):
        keep(project, run, session=None)


def paused(project, run, ref):
    """The seconds in which nobody could work on this ticket."""
    seconds = until = 0
    for line in sorted(night_reviews.lines(project.runs / run["id"] / "session-pauses.jsonl"), key=lambda line: line["time"]):
        if line.get("ref") == ref:
            seconds, until = seconds + max(0, line["end"] - max(line["time"], until)), max(until, line["end"])
    return round(seconds)


def builds(main, session):
    """Whether this session has the limits of any night, also when `run.json` cannot be read."""
    return any(fwlib._read_json(file).get("session") == session for file in (main / ".firstwright" / "autopilot").glob("*/session.json"))


def need_limits(project):
    """Refuse a command of the night in a session without the night's limits."""
    run, session = project.in_state("running"), os.environ.get("CLAUDE_CODE_SESSION_ID")
    if run["session"] != session:
        raise Refused(f"another session builds the run {run['id']}, so this one changes nothing about it. When that session is gone, the user types {GO_ON} here")
    seen = last(project, run)
    if seen.get("session") != session or time.time() - seen.get("time", 0) > GAP:
        raise Refused(f"the limits of the night are off in this session, as after it was closed and opened again. Do no work on the night, and ask the user to type {GO_ON}")
