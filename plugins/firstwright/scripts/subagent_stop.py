"""Consolidated SubagentStop hook: live tracker sync and real context % /compact vs /clear hints."""

from __future__ import annotations

import json
import os
import re
import subprocess

import agent_model
import fwlib
import night_reviews
import settings
import test_gate
import tracker_sync

# "claude-opus-4-6", "claude-haiku-4-5-20251001": family, major, minor. A date is not a minor version.
MODEL = re.compile(r"claude-(opus|sonnet|haiku|fable|mythos)-(\d+)(?:-(\d{1,2}))?(?!\d)")
# First version of each family that has a 1M window without "[1m]" (code.claude.com/docs/en/model-config).
FIRST_1M = {"opus": (4, 7), "sonnet": (5, 0), "haiku": (5, 5), "fable": (5, 0), "mythos": (5, 0)}


def _context_limit(model, payload):
    """Return the main session's context window in tokens, or None when nothing tells it."""
    override = os.environ.get("FIRSTWRIGHT_CONTEXT_LIMIT")
    if override and override.isdigit() and int(override) > 0:
        return int(override)
    # Claude Code 2.1.345+ reports the size, but for the subagent: use it only when both run the same model.
    window = payload.get("context_window")
    size = window.get("context_window_size") if isinstance(window, dict) else None
    reported = str(payload.get("model") or "").lower()
    if isinstance(size, int) and size > 0 and model and reported.replace("[1m]", "") == model.replace("[1m]", ""):
        return size
    found = MODEL.search(model)
    if not found:
        return None
    family, version = found[1], (int(found[2]), int(found[3] or 0))
    if os.environ.get("CLAUDE_CODE_DISABLE_1M_CONTEXT") == "1":
        return 200_000
    return 1_000_000 if "[1m]" in model or version >= FIRST_1M[family] else 200_000


def _context_usage(payload):
    """Return (pct: int, used_tokens: int, limit_tokens: int) from the last main-session assistant usage, else None."""
    transcript_path = payload.get("transcript_path")
    if not transcript_path or not os.path.isfile(transcript_path):
        return None
    try:
        for raw in agent_model._lines_backwards(transcript_path):
            if b'"usage"' not in raw:
                continue
            try:
                rec = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                continue
            if not isinstance(rec, dict) or rec.get("isSidechain") or rec.get("type") != "assistant":
                continue
            msg = rec.get("message")
            if not isinstance(msg, dict) or not isinstance(usage := msg.get("usage"), dict):
                continue
            used = (
                int(usage.get("input_tokens") or 0)
                + int(usage.get("cache_creation_input_tokens") or 0)
                + int(usage.get("cache_read_input_tokens") or 0)
            )
            if used <= 0:
                continue
            limit = _context_limit(str(msg.get("model") or "").lower(), payload)
            if not limit or used > limit:  # more than the window holds: the size is wrong, so say nothing
                return None
            return round(used * 100 / limit), used, limit
    except OSError:
        return None
    return None


def _has_active_mid_milestone_state():
    state = fwlib._read_json(fwlib.project_folder() / "state.json")
    if isinstance(state.get("active_tickets"), list) and state["active_tickets"]:
        return True
    root = fwlib.project_dir()
    if (root / ".git").exists():
        try:
            res = subprocess.run(
                ["git", "-C", str(root), "worktree", "list", "--porcelain"],
                capture_output=True, text=True, timeout=3, check=False,
            )
            if res.returncode == 0:
                trees = [line for line in res.stdout.splitlines() if line.startswith("worktree ")]
                if len(trees) > 1:
                    return True
        except (OSError, subprocess.TimeoutExpired):
            pass
    return False


def context_hint(payload):
    """Return a /compact or /clear recommendation string when context crosses the [reminders] percentages, else None."""
    chosen = {row.setting.key: row.value for row in settings.effective("reminders")}
    usage = _context_usage(payload) if chosen["context"] else None
    if not usage:
        return None
    pct, used, limit = usage
    if pct >= chosen["suggest_clear_at"]:
        return (
            f"Context check: main session is at ~{pct}% ({used:,}/{limit:,} tokens). "
            "Save the handoff note (`handoff` skill) and run `/clear` for a fresh session "
            "(policy, `project.md`, `taste.md`, and the handoff note auto-load on start)."
        )
    if pct >= chosen["suggest_compact_at"]:
        if _has_active_mid_milestone_state():
            return (
                f"Context check: main session is at ~{pct}% ({used:,}/{limit:,} tokens) mid-milestone with active state. "
                "Consider running `/compact` to keep milestone context intact "
                "(policy, `project.md`, `taste.md`, the handoff note, and active pointers re-inject automatically)."
            )
        return (
            f"Context check: main session is at ~{pct}% ({used:,}/{limit:,} tokens) at a clean boundary. "
            "Consider saving the handoff note (`handoff` skill) and running `/clear` before starting the next milestone."
        )
    return None


def main():
    try:
        payload = fwlib.read_input()
        if not isinstance(payload, dict):
            return 0
        night_reviews.record(payload, "stop")
        test_gate.record(payload, "stop", seconds=40)
        tracker_sync.on_subagent_stop(payload)
        hint = context_hint(payload)
        if hint:
            # Never additionalContext: here it goes to the stopping agent and wakes it again, without end.
            fwlib.emit({"systemMessage": hint})
    except Exception:  # noqa: BLE001, S110 - never crash SubagentStop
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
