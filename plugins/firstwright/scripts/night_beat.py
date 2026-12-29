"""The heartbeat of a night: a scheduled message in the session, which wakes it when nothing else does.

A helper, a command or the timer wakes the session once. When that turn fails, such as at a usage limit, nothing would
wake it again. So the session schedules a message with `CronCreate` when the night starts. Claude Code sends it only
while the session is idle, and night_hook.py stops it before it reaches the model, so it costs nothing, unless the
session has been silent for too long.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import night_session

MARK = "<firstwright-autopilot-heartbeat>"
SCRIPT = Path(__file__).with_name("autopilot.py").as_posix()
JOB = {
    "cron": "*/10 * * * *",
    "prompt": (
        f"{MARK} The autopilot night was silent for a while, such as after a usage limit. If a helper of the night is still at work, end your turn. "
        f'Otherwise run `python3 "{SCRIPT}" next` and do what it says. '
        "If it says that the limits are off or that the run is over, delete this heartbeat with `CronDelete`, so that it does not come again, and end your turn."
    ),
    "recurring": True,
}
ASK = f"schedule the heartbeat of the night, which wakes this session after a usage limit: call `CronCreate` with exactly {json.dumps(JOB)}"
WAITING = 30 * 60  # seconds after the end of a turn; the timer wakes the session before that


def is_beat(prompt):
    return str(prompt or "").lstrip().startswith(MARK)


def too_early(project, run):
    """Why the heartbeat does not reach the model now, or "" when the session has to be woken."""
    seen = night_session.last(project, run)
    # It comes only to an idle session, so an open turn is one that failed.
    silent = time.time() - seen.get("time", 0)
    return "" if silent > (night_session.GAP if seen.get("open") else WAITING) else "all is well, the night is at work, so this heartbeat was not needed"


def missing(project, run, crons):
    """What the session does when its heartbeat is not scheduled, or "". Asked once, because Claude Code can have schedules switched off."""
    if crons is None or any(is_beat(cron.get("prompt")) for cron in crons) or night_session.last(project, run).get("asked"):
        return ""
    night_session.keep(project, run, asked=True)
    return f"Autopilot: first {ASK}. If that does not work, go on without it. Then run `python3 \"{SCRIPT}\" next` and do what it says."
