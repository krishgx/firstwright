"""Script-driven live tracker sync over trackers/contract.md (none, mintask, or future add-ons).

Called automatically by subagent_start.py, subagent_stop.py, and merge_worktree.py.
Always fails open cleanly when no ticket ref or tracker is available.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import fwlib
import slotlib

_EXPLICIT_REF = re.compile(r"(?i)\b(?:ticket|ref|fixing|bug(?:\s+on)?)\s*[:#]?\s*([A-Za-z][A-Za-z0-9]*-\d+)\b")
_PARENT_REF = re.compile(r"(?i)\b(?:parent|fixes|for\s+ticket)\s*[:#]?\s*([A-Za-z][A-Za-z0-9]*-\d+)\b")
_TICKET_REF = re.compile(r"\b(M\d+-\d+|[A-Z]{2,8}-\d+)\b")
_VERDICT = re.compile(r"(?im)^\s*(?:verdict|status)\s*[:=]\s*([A-Za-z0-9 _/-]{2,40})")
_BRANCH_REF = re.compile(r"(?:^|/)(?:fw/)?([A-Za-z][A-Za-z0-9]*-\d+)$")


def _utc_stamp():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def tracker_script(add_ons=True):
    """Path to the active tracker script implementing trackers/contract.md, or None.

    Outside Claude Code tickets are Markdown files whatever the settings say, so the other hooks pass add_ons=False.
    """
    override = os.environ.get("FIRSTWRIGHT_TRACKER_SCRIPT")
    if override and Path(override).is_file():
        return Path(override)
    portable = not (fwlib.plugin_root() / "roles.json").is_file()  # a skill copied on its own, for other tools
    tracker = fwlib.option("tracker") if add_ons and not portable else "none"
    if tracker == "none":
        script = fwlib.plugin_root() / "scripts" / "tracker_none.py"
        return script if script.is_file() and (fwlib.project_folder() / "tickets").is_dir() else None
    addon_name = f"firstwright-{tracker}"
    rel = Path("scripts") / f"tracker_{tracker}.py"
    sibling = fwlib.plugin_root().parent / addon_name / rel
    if sibling.is_file():
        return sibling
    installed = fwlib._read_json(slotlib.claude_config_dir() / "plugins" / "installed_plugins.json").get("plugins") or {}
    for key, entries in installed.items():
        if key.startswith(f"{addon_name}@") and isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict) and (p := entry.get("installPath")):
                    cand = Path(p) / rel
                    if cand.is_file():
                        return cand
    return None


def _run_tracker(script, *args):
    try:
        return subprocess.run(
            [sys.executable, str(script), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=str(fwlib.project_dir()), timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _show(script, ref):
    res = _run_tracker(script, "show", ref, "--json")
    if not res or res.returncode != 0:
        return None
    try:
        data = json.loads(res.stdout)
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def extract_ref(*texts):
    """Best-effort ticket ref from prompt, description, or branch/path text, else None."""
    joined = "\n".join(t for t in texts if isinstance(t, str) and t)
    if not joined:
        return None
    if m := _EXPLICIT_REF.search(joined):
        return m.group(1)
    if m := _TICKET_REF.search(joined):
        return m.group(1)
    return None


def extract_branch_ref(branch="", wt_path=""):
    for raw in (branch or "", Path(wt_path).name if wt_path else ""):
        if m := _BRANCH_REF.search(raw.strip()):
            return m.group(1)
    return None


def _load_state():
    return fwlib._read_json(fwlib.project_folder() / "state.json")


def _save_state(state):
    folder = fwlib.project_folder()
    if not folder.is_dir():
        return
    fwlib.save_state(state)


def _reopen_parent_if_bug(script, ref, ticket, texts):
    """If fixing a bug whose parent/target ticket is in_review or done, reopen parent to in_progress."""
    parent_ref = None
    if ticket and ticket.get("kind") == "bug" and isinstance(ticket.get("parent"), str):
        parent_ref = ticket["parent"]
    if not parent_ref:
        joined = "\n".join(t for t in texts if isinstance(t, str) and t)
        if m := _PARENT_REF.search(joined):
            parent_ref = m.group(1)
    if not parent_ref or parent_ref == ref:
        return False
    parent = _show(script, parent_ref)
    if not parent or parent.get("kind") == "milestone":
        return False
    if parent.get("status") in ("in_review", "done"):
        _run_tracker(script, "move", parent_ref, "in_progress")
        _run_tracker(script, "note", parent_ref, f"{_utc_stamp()}: Reopened to in_progress while fixing bug {ref}.")
        return True
    return False


def _shared(script):
    """Whether other people see what is written to this tracker."""
    return script.name == "tracker_github.py"


def _at_night(payload):
    """Whether this helper belongs to a running autopilot night."""
    import night_reviews  # not at the top: the portable skills carry this file without autopilot

    folder = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd")
    if not folder or not night_reviews.runs_exist(folder):
        return False
    import autopilot_run

    run = autopilot_run.Project(folder).latest()
    return bool(run) and run["state"] == "running" and run["session"] == payload.get("session_id")


def on_night_ticket(ref, status, note=""):
    """Move a ticket of an autopilot night and add a note. Returns what went wrong, or ""; a shared tracker is left alone."""
    script = tracker_script()
    if not script:
        name = fwlib.option("tracker")
        return "" if name == "none" else f"the tracker {name} is not installed"
    if _shared(script):
        return ""
    for args in (("move", ref, status), ("note", ref, note)) if note else (("move", ref, status),):
        res = _run_tracker(script, *args)
        if not res or res.returncode:
            return " ".join((res.stderr if res else "").split()) or f"{script.name} did not answer"
    return ""


def on_subagent_start(payload, add_ons=True):
    """Move ticket to in_progress on SubagentStart and reopen bug parent tickets if needed."""
    try:
        if not isinstance(payload, dict):
            return False
        script = tracker_script(add_ons)
        if not script or (_shared(script) and _at_night(payload)):
            return False
        texts = [
            payload.get("prompt"),
            payload.get("description"),
            payload.get("agent_name"),
            payload.get("branch"),
        ]
        ref = extract_ref(*texts) or extract_branch_ref(payload.get("branch") or "", payload.get("cwd") or "")
        if not ref:
            return False
        ticket = _show(script, ref)
        if not ticket:
            return False
        role = fwlib.agent_role(payload.get("agent_type")) or ""
        # Move ticket to in_progress when developer works on it or when reopening from in_review/done.
        if (role == "fullstack-developer" or ticket.get("status") == "todo") and ticket.get("status") in ("todo", "in_review", "done"):
            _run_tracker(script, "move", ref, "in_progress")
        _reopen_parent_if_bug(script, ref, ticket, texts)

        state = _load_state()
        active = [t for t in (state.get("active_tickets") or []) if isinstance(t, str)]
        if ref not in active:
            active.append(ref)
        state["active_tickets"] = active
        if isinstance(aid := payload.get("agent_id"), str) and aid:
            amap = state.get("agent_tickets") if isinstance(state.get("agent_tickets"), dict) else {}
            amap[aid] = ref
            state["agent_tickets"] = amap
        _save_state(state)
        return True
    except Exception:  # noqa: BLE001 - live sync must always fail open
        return False


def _inspect_agent_stop(payload):
    """Return (hit_cap: bool, summary: str) from SubagentStop payload or agent transcript."""
    stop_reason = str(payload.get("stop_reason") or "").lower()
    if payload.get("hit_max_turns") or "max_turns" in stop_reason or "turn_cap" in stop_reason:
        return True, "stopped at turn cap without final summary"
    last_msg = payload.get("last_assistant_message")
    if isinstance(last_msg, str) and last_msg.strip():
        if m := _VERDICT.search(last_msg):
            return False, f"verdict {m.group(1).strip()}"
        return False, "completed"
    tpath = payload.get("agent_transcript_path")
    if isinstance(tpath, str) and Path(tpath).is_file():
        try:
            lines = Path(tpath).read_text(encoding="utf-8", errors="replace").splitlines()
            for raw in reversed(lines[-40:]):
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue
                if rec.get("type") == "assistant" and isinstance(msg := rec.get("message"), dict):
                    content = msg.get("content")
                    if isinstance(content, list):
                        text_parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
                        has_tool = any(isinstance(b, dict) and b.get("type") == "tool_use" for b in content)
                        joined = "\n".join(text_parts).strip()
                        if has_tool and not joined:
                            return True, "stopped at turn cap without final summary"
                        if m := _VERDICT.search(joined):
                            return False, f"verdict {m.group(1).strip()}"
                        return False, "completed"
                    break
        except OSError:
            pass
    return False, "completed"


def on_subagent_stop(payload, add_ons=True):
    """Record timestamped exit or cap-stop note on SubagentStop; fails open without a ticket ref."""
    try:
        if not isinstance(payload, dict):
            return False
        script = tracker_script(add_ons)
        if not script or (_shared(script) and _at_night(payload)):
            return False
        state = _load_state()
        aid = payload.get("agent_id")
        amap = state.get("agent_tickets") if isinstance(state.get("agent_tickets"), dict) else {}
        ref = amap.pop(aid, None) if isinstance(aid, str) and aid else None
        if not ref:
            ref = extract_ref(payload.get("prompt"), payload.get("description"), payload.get("last_assistant_message"))
        if aid and isinstance(state.get("agent_tickets"), dict):
            state["agent_tickets"] = amap
            _save_state(state)
        if not ref or not _show(script, ref):
            return False
        role = fwlib.agent_role(payload.get("agent_type")) or "agent"
        hit_cap, summary = _inspect_agent_stop(payload)
        tag = "CAP STOP" if hit_cap else "finished"
        _run_tracker(script, "note", ref, f"{_utc_stamp()}: {role} {tag} ({summary}).")
        return True
    except Exception:  # noqa: BLE001 - live sync must always fail open
        return False


def on_worktree_merged(wt_path, branch="", ref=None):
    """Move ticket to in_review after a clean merge_worktree.py run; fails open without a ref."""
    try:
        script = tracker_script()
        if not script:
            return False
        ref = ref or extract_branch_ref(branch, str(wt_path))
        if not ref or not _show(script, ref):
            return False
        _run_tracker(script, "move", ref, "in_review")
        _run_tracker(script, "note", ref, f"{_utc_stamp()}: Merged worktree cleanly into checkout.")
        state = _load_state()
        active = [t for t in (state.get("active_tickets") or []) if isinstance(t, str) and t != ref]
        state["active_tickets"] = active
        _save_state(state)
        return True
    except Exception:  # noqa: BLE001 - live sync must always fail open
        return False
