"""What the session does when it wants to end its turn while its night run is on. night_hook.py calls this for a `Stop`.

`stops.json` in the run's folder counts the stops without any progress; the third in a row ends the run.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import autopilot_next
import fwlib

SCRIPT = Path(__file__).with_name("autopilot.py").as_posix()
TIMER = (
    "A helper or a command of the night is still running, but no timer is. Start the timer with Bash and `run_in_background`, then end your turn. "
    f'Whichever finishes first wakes you:\n\npython3 "{SCRIPT}" timer'
)
OWN = (
    " If you only wait for a command of your own that still runs in the background, start the timer with Bash and `run_in_background` instead, "
    f'then end your turn:\n\npython3 "{SCRIPT}" timer'
)
MOST = 3  # stops without progress


def count(project, run):
    """How many stops in a row, with this one, had no progress."""
    file, now = project.runs / run["id"] / "stops.json", autopilot_next.signature(project, run)
    last = fwlib._read_json(file)
    number = last["count"] + 1 if last.get("signature") == now else 1
    fwlib.write_atomic(file, json.dumps({"signature": now, "count": number}))
    return number


def next_step(project, run, running):
    """The text that keeps the session going, or "" to let it wait. `running` holds "helper", "timer" and "other"."""
    if {"helper", "timer"} <= running:
        return ""
    step = autopilot_next.decide(project, run, time.time())
    if step.kind == "over":
        return autopilot_next.last_words(project, run, step.reason) or autopilot_next.end(project, run, step.reason)
    number = count(project, run)
    if number >= MOST:
        return autopilot_next.end(project, run, "three stops without any progress")
    # Not when the time is up: a new timer would end at once. Files that a helper still changes are no failed round.
    if "helper" in running and (step.kind != "park" or step.refused):
        return TIMER
    if step.kind != "park" and {"other", "timer"} <= running:
        return ""
    autopilot_next.keep_refused(project, run, step)
    if step.kind == "park":
        return step.text
    if number > 1 and any(ticket["state"] == "building" for ticket in run["tickets"]):
        return autopilot_next.park_text(run, "What blocks this ticket? The session stopped twice without any progress.")
    return step.text + (OWN if "other" in running else "")
