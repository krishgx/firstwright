"""Consolidated SessionStart hook: policy, config, addenda, taste, handoff, notices, and session counter."""

from __future__ import annotations

import json
import subprocess

import addenda
import first_run
import fwlib
import policy
import slotlib

TASTE_CAP = 1_500
HANDOFF_CAP = 2_500
TOTAL_CAP = 9_500


def _read_text(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _collect_taste():
    user = _read_text(fwlib.user_config_dir() / "taste.md")
    project = _read_text(fwlib.project_folder() / "taste.md")
    if not user and not project:
        return "", []
    kept, warns, room = {}, [], TASTE_CAP
    for name, body in (("project", project), ("user", user)):
        if not body:
            continue
        if len(body) <= room:
            kept[name] = body
            room -= len(body)
        else:
            warns.append(
                f"firstwright: {name} taste.md ({len(body):,} chars) exceeds the {TASTE_CAP:,}-char cap and was skipped."
            )
    if not kept:
        return "", warns
    lines = ["# firstwright taste (learned preferences; project wins over user)"]
    if "user" in kept:
        lines += ["", "## User taste", kept["user"]]
    if "project" in kept:
        lines += ["", "## Project taste", kept["project"]]
    return "\n".join(lines), warns


def _collect_workflow_config():
    cfg = fwlib.load_config()
    items = []
    if isinstance(wt := cfg.get("worktrees"), str) and wt in ("auto", "ask"):
        items.append(f"worktrees={wt}")
    if isinstance(kmc := cfg.get("keep_main_clean"), bool):
        items.append(f"keep_main_clean={str(kmc).lower()}")
    if not items:
        return ""
    return "Workflow defaults (`.firstwright/config.json`): " + ", ".join(items) + "."


def _collect_handoff():
    path = fwlib.project_folder() / "handoff.md"
    body = _read_text(path)
    if not body:
        return ""
    if len(body) > HANDOFF_CAP:
        body = body[:HANDOFF_CAP].rstrip() + "\n... (truncated; read `.firstwright/handoff.md` for full handoff)"
    return f"# Handoff (`.firstwright/handoff.md`)\n{body}"


def _active_worktrees():
    root = fwlib.project_dir()
    if not (root / ".git").exists():
        return []
    try:
        res = subprocess.run(
            ["git", "-C", str(root), "worktree", "list", "--porcelain"],
            capture_output=True, text=True, timeout=3, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    if res.returncode != 0:
        return []
    paths = [line[9:].strip() for line in res.stdout.splitlines() if line.startswith("worktree ")]
    return paths[1:]  # exclude primary checkout


def _update_state(payload):
    """Increment session count in .firstwright/state.json when project has .firstwright/ or .git."""
    folder = fwlib.project_folder()
    if not folder.is_dir() and not (fwlib.project_dir() / ".git").exists():
        return {}
    state_path = folder / "state.json"
    state = fwlib._read_json(state_path)
    sid = payload.get("session_id") if isinstance(payload, dict) else None
    source = (payload.get("source") or "startup") if isinstance(payload, dict) else "startup"
    is_new = source == "startup" or (isinstance(sid, str) and sid and state.get("last_session_id") != sid)
    if is_new and source != "compact":
        state["sessions"] = int(state.get("sessions") or 0) + 1
        if isinstance(sid, str) and sid:
            state["last_session_id"] = sid
        try:
            fwlib.write_atomic(state_path, json.dumps(state, indent=2) + "\n")
        except OSError:
            pass
    return state


def _collect_pointers(payload, state):
    source = (payload.get("source") or "") if isinstance(payload, dict) else ""
    worktrees = _active_worktrees()
    active_tickets = state.get("active_tickets") if isinstance(state.get("active_tickets"), list) else []
    if source != "compact" and not worktrees and not active_tickets:
        return ""
    lines = ["# Active session pointers" + (" (post-compact recovery)" if source == "compact" else "")]
    if active_tickets:
        lines.append("Active tickets: " + ", ".join(str(t) for t in active_tickets))
    if worktrees:
        lines.append("Active worktrees: " + ", ".join(worktrees))
    if source == "compact" and not worktrees and not active_tickets:
        lines.append("Compaction occurred; check `.firstwright/handoff.md` and tracker state before continuing.")
    return "\n".join(lines)


def main():
    try:
        payload = fwlib.read_input() or {}
        installed = slotlib.at_session_start(payload)
        state = _update_state(payload)
        warnings = []

        try:
            pol = policy.assemble(installed)
            if len(pol) > policy.HOOK_LIMIT:
                warnings.append(
                    f"firstwright: orchestration policy ({len(pol):,} chars) exceeds {policy.HOOK_LIMIT:,}-char hook limit. Run /firstwright:doctor."
                )
                pol = ""
        except Exception as exc:  # noqa: BLE001 - broken install must not crash session start
            warnings.append(f"firstwright: the orchestration policy was not loaded ({exc}). Run /firstwright:doctor.")
            pol = ""

        for fn in (first_run.notice,):
            try:
                if line := fn():
                    warnings.append(line)
            except Exception:  # noqa: BLE001, S110 - notice must not break session start
                pass
        for getter in (fwlib.option_warnings, lambda: slotlib.warnings(installed)):
            try:
                warnings.extend(getter())
            except Exception:  # noqa: BLE001, S110 - warnings must not break session start
                pass
        if tw := policy.tracker_warning(installed):
            warnings.append(f"firstwright: {tw}")

        add_text, add_warn = addenda.collect()
        if add_warn:
            warnings.append(add_warn)
        taste_text, taste_warns = _collect_taste()
        warnings.extend(taste_warns)

        sections = [
            pol,
            _collect_workflow_config(),
            _collect_pointers(payload, state),
            _collect_handoff(),
            taste_text,
            add_text,
        ]
        if warnings:
            sections.append("\n".join(warnings))

        parts, used = [], 0
        for sec in sections:
            if not sec:
                continue
            if used + len(sec) + 2 <= TOTAL_CAP or not parts:
                parts.append(sec)
                used += len(sec) + 2
        context = "\n\n".join(parts)
        out = {}
        if context:
            out["hookSpecificOutput"] = {"hookEventName": "SessionStart", "additionalContext": context}
        if warnings:
            out["systemMessage"] = "\n".join(warnings)
        if out:
            fwlib.emit(out)
    except Exception as exc:  # noqa: BLE001 - never crash SessionStart
        msg = f"firstwright session_start error: {exc}"
        fwlib.emit({"systemMessage": msg, "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
