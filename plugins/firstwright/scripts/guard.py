"""Thin Claude Code PreToolUse wrapper around guard_core.decide()."""

from __future__ import annotations

import json
import re
import sys

import fwlib
import guard_core
import night_helper

_CLAIMS_ROLE = re.compile(r'"agent_type"\s*:\s*"' + re.escape(fwlib.PLUGIN_PREFIX))
_TOOL_KINDS = {"Bash": "shell", "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit", "Write": "write"}


def main(stream=None):
    raw = stream.read() if stream is not None else sys.stdin.buffer.read().decode("utf-8", "replace")
    try:
        payload = json.loads(raw)
    except ValueError:
        if _CLAIMS_ROLE.search(raw):
            fwlib.emit_decision("deny", "firstwright guard: malformed hook input for a firstwright role.")
        return 0
    if not isinstance(payload, dict) or not isinstance(agent := payload.get("agent_type"), str) or not agent.startswith(fwlib.PLUGIN_PREFIX):
        return 0  # Main-session or non-firstwright fast path: zero disk writes.
    try:
        fwlib.heartbeat(payload, "guard")
        ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
        kind = _TOOL_KINDS.get(payload.get("tool_name") or "", "other")
        paths = tuple(v for k in ("file_path", "notebook_path", "path") if isinstance(v := ti.get(k), str) and v)[:1]
        decision = guard_core.decide(guard_core.NormalizedEvent(
            tool_kind=kind, role=agent[len(fwlib.PLUGIN_PREFIX) :], is_subagent=True,
            command=cmd if kind == "shell" and isinstance(cmd := ti.get("command"), str) else "", paths=paths if kind in ("edit", "write") else (),
            cwd=payload.get("cwd") or "", host="claude", session_id=payload.get("session_id") or "",
        ))
        if not decision.allowed and fwlib.option("guard") != "warn":
            fwlib.emit_decision("deny", f"firstwright guard: BLOCKED: {decision.reason}")
        elif why := night_helper.refusal(payload):
            fwlib.emit_decision("deny", f"autopilot: {why}.")
        elif not decision.allowed:
            fwlib.emit_context("PreToolUse", f"firstwright guard (warn mode is on): {decision.reason}")
    except Exception as exc:  # noqa: BLE001 - fail closed for firstwright roles
        fwlib.emit_decision("deny", f"firstwright guard error (failed closed): {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
