"""PermissionRequest: refuse at night what would wait for the user, also for helpers, so that the night goes on.

By day, and in every other session, it says nothing, and Claude Code asks as always. The hooks of a skill do not see
helpers, so this one is in hooks.json.
"""

from __future__ import annotations

import os

import fwlib
import night_reviews

SAID = (
    "autopilot: this needs the user's permission, and nobody can answer at night. Go on without it, or set the ticket aside with a question. "
    "If everything is refused, end your turn: the run then ends with its report."
)


def main():
    try:
        payload = fwlib.read_input()
        if payload and night_reviews.runs_exist(os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ""):
            import night_hook  # only a project with runs needs it

            if night_hook.limits(payload)[1]:
                fwlib.emit({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "deny", "message": SAID}}})
    except Exception:  # noqa: BLE001, S110 - then Claude Code asks, as by day
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
