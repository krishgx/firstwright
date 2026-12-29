"""The night's limits for helpers. guard.py asks this about a shell command that a helper may run by day.

The hooks of a skill do not see helpers, so guard.py is the only place that can. Without a night of this session it
only looks whether the project has runs.
"""

from __future__ import annotations

import os

import night_reviews


def refusal(payload):
    """Why a helper may not run this shell command at night, or ""."""
    if payload.get("tool_name") != "Bash" or not night_reviews.runs_exist(os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ""):
        return ""
    import night_hook  # only a project with runs needs it

    with night_hook.deadline():
        return night_hook.helper_refusal(payload)
