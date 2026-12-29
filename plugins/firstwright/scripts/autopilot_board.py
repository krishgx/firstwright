"""What the ticket board shows of a night. A board that fails never stops the night: it costs one printed line."""

from __future__ import annotations

import os

import settings
import tracker_sync
from autopilot_plan import one_line


def tell(project, ref, status, note=""):
    """Move the ticket on the user's board, and add a note. The board is that of the main checkout."""
    try:
        with project.main_settings():
            settings.load_options(session=os.environ.get("CLAUDE_CODE_SESSION_ID"))  # only hooks get the plugin options
            wrong = tracker_sync.on_night_ticket(ref, status, one_line(note))
    except Exception as exc:  # noqa: BLE001 - the night is worth more than the board
        wrong = one_line(exc)
    if wrong:
        print(f"note: the board does not show {ref} as {status}: {wrong}. Go on without it")
