"""Consolidated SubagentStop hook: live tracker sync and real context % /compact vs /clear hints."""

from __future__ import annotations

import json
import os
import subprocess

import agent_model
import fwlib
import tracker_sync

COMPACT_PCT = 60
CLEAR_PCT = 75


def _context_usage(transcript_path):
    """Return (pct: int, used_tokens: int, limit_tokens: int) from the last main-session assistant usage, else None."""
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
            model = str(msg.get("model") or "").lower()
            override = os.environ.get("FIRSTWRIGHT_CONTEXT_LIMIT")
            if override and override.isdigit() and int(override) > 0:
                limit = int(override)
            else:
                limit = 1_000_000 if "[1m]" in model else 200_000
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


def context_hint(transcript_path):
    """Return a /compact or /clear recommendation string when context crosses thresholds, else None."""
    usage = _context_usage(transcript_path)
    if not usage:
        return None
    pct, used, limit = usage
    if pct >= CLEAR_PCT:
        return (
            f"Context check: main session is at ~{pct}% ({used:,}/{limit:,} tokens). "
            "Save `.firstwright/handoff.md` and run `/clear` for a fresh session "
            "(policy, `project.md`, `taste.md`, and `.firstwright/handoff.md` auto-load on start)."
        )
    if pct >= COMPACT_PCT:
        if _has_active_mid_milestone_state():
            return (
                f"Context check: main session is at ~{pct}% ({used:,}/{limit:,} tokens) mid-milestone with active state. "
                "Consider running `/compact` to keep milestone context intact "
                "(policy, `project.md`, `taste.md`, `.firstwright/handoff.md`, and active pointers re-inject automatically)."
            )
        return (
            f"Context check: main session is at ~{pct}% ({used:,}/{limit:,} tokens) at a clean boundary. "
            "Consider saving `.firstwright/handoff.md` and running `/clear` before starting the next milestone."
        )
    return None


def main():
    try:
        payload = fwlib.read_input()
        if not isinstance(payload, dict):
            return 0
        tracker_sync.on_subagent_stop(payload)
        hint = context_hint(payload.get("transcript_path"))
        if hint:
            fwlib.emit(
                {
                    "systemMessage": hint,
                    "hookSpecificOutput": {"hookEventName": "SubagentStop", "additionalContext": hint},
                }
            )
    except Exception:  # noqa: BLE001, S110 - never crash SubagentStop
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
