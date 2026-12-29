"""Whether the session that builds the night has its limits, and how long it could not work.

Claude Code drops the hooks of a skill when a session is closed, also when the user opens it again. So night_hook.py
leaves `session.json` in the run's folder at each tool, a session that is opened again removes it (session_start.py),
and the commands of the night work only while it is there.

A turn that fails, such as at a usage limit, has no `Stop`. A long gap in an open turn is time without work, and it does
not count for the two hours of a ticket.
"""

from __future__ import annotations

import json
import os
import time

import fwlib
from autopilot_plan import Refused

GAP = 15 * 60  # seconds in an open turn without a tool; a command in the foreground takes at most 10 minutes
GO_ON = "`/firstwright:autopilot continue`"


def file_of(project, run):
    return project.runs / run["id"] / "session.json"


def _ref(run):
    return next((ticket["ref"] for ticket in run.get("tickets", ()) if ticket["state"] == "building"), None)


def _with_pause(seen, run, seconds):
    ref, paused = _ref(run), dict(seen.get("paused") or {})
    if ref and seconds > 0:
        paused[ref] = paused.get(ref, 0) + round(seconds)
    return paused


def saw(project, run, session, *, open_turn=True):
    """The hook answers in this session: a tool or a prompt, or with `open_turn=False` the end of a turn."""
    seen, now = fwlib._read_json(file_of(project, run)), time.time()
    gap = now - seen["time"] if seen.get("open") else 0
    paused = _with_pause(seen, run, gap if gap > GAP else 0)
    fwlib.write_atomic(file_of(project, run), json.dumps({"session": session, "time": now, "open": open_turn, "paused": paused}))


def came_back(project, run, since):
    """The session goes on after it was closed. `since` is when the run was last at work; the time from then on is a pause."""
    seen, now = fwlib._read_json(file_of(project, run)), time.time()
    fwlib.write_atomic(file_of(project, run), json.dumps({**seen, "session": run["session"], "time": now, "open": True, "paused": _with_pause(seen, run, now - since)}))


def closed(project, run):
    """The session was opened again, so the hooks of the skill are gone. The rest stays."""
    if seen := fwlib._read_json(file_of(project, run)):
        fwlib.write_atomic(file_of(project, run), json.dumps({**seen, "session": None}))


def paused(project, run, ref):
    """The seconds in which nobody could work on this ticket."""
    return (fwlib._read_json(file_of(project, run)).get("paused") or {}).get(ref, 0)


def need_limits(project):
    """Refuse a command of the night in a session without the night's limits."""
    run, session = project.in_state("running"), os.environ.get("CLAUDE_CODE_SESSION_ID")
    if run["session"] != session:
        raise Refused(f"another session builds the run {run['id']}, so this one changes nothing about it. When that session is gone, the user types {GO_ON} here")
    seen = fwlib._read_json(file_of(project, run))
    if seen.get("session") != session or time.time() - seen.get("time", 0) > GAP:
        raise Refused(f"the limits of the night are off in this session, as after it was closed and opened again. Do no work on the night, and ask the user to type {GO_ON}")
