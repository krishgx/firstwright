#!/usr/bin/env python3
"""Thin OpenAI Codex PreToolUse adapter around firstwright's guard_core.decide().

- Translates Codex PreToolUse payloads (Bash, exec_command, apply_patch, edit/write)
  into guard_core.NormalizedEvent(host="codex").
- Limits a firstwright subagent, and every call of a session that was started with FIRSTWRIGHT_ROLE.
  A firstwright subagent inside such a session needs a yes from both roles.
- Zero disk writes, except to record that it blocked an open setup probe (guard_probe.py).
- Idempotent when fired twice on the same tool call.
- Never emits "ask" (Codex treats "ask" as allow).
- Always exits 0 with explicit permissionDecision="deny" on malformed input or errors
  for subagent and role-session calls (live-verified: Codex fails open on non-zero hook exit).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from pathlib import Path

CORE_SCRIPTS = Path(__file__).resolve().parents[2] / "plugins" / "firstwright" / "scripts"
if str(CORE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CORE_SCRIPTS))

import fwlib  # noqa: E402
import guard_core  # noqa: E402

CODEX_ROLE_PREFIX = "fw-"
_CLAIMS_SUBAGENT = re.compile(r'"agent_(?:type|id)"\s*:\s*"[^"]+"')
_PATCH_PATH = re.compile(r"^\*\*\*\s+(?:Update|Add|Delete)\s+File:\s*(.+?)\s*$|^\*\*\*\s+Move\s+to:\s*(.+?)\s*$", re.MULTILINE)
_SHELL_TOOLS = {"Bash", "exec_command", "shell", "shell_command", "local_shell"}
_INTERACTIVE_SHELLS = {"sh", "bash", "zsh", "dash", "fish", "ksh", "python", "python3", "node", "irb"}


def resolve_role(agent_type: object, roles: dict) -> str | None:
    """Map Codex agent_type (`fw-<role>` or `firstwright:<role>`) to a role key.

    A bare role name is the user's own agent, which the guard must leave alone.
    """
    if not isinstance(agent_type, str) or not agent_type.strip():
        return None
    raw = agent_type.strip()
    for prefix in (CODEX_ROLE_PREFIX, fwlib.PLUGIN_PREFIX):
        if raw.startswith(prefix):
            cand = raw[len(prefix):]
            return cand if cand in roles else None
    return None


def session_role(roles: dict) -> tuple[str | None, str]:
    """(role, problem) of a whole `codex exec` session that firstwright started as one helper, from FIRSTWRIGHT_ROLE."""
    named = os.environ.get("FIRSTWRIGHT_ROLE", "").strip()
    if not named:
        return None, ""
    role = named.removeprefix(CODEX_ROLE_PREFIX)
    return (role, "") if role in roles else (None, f"unknown FIRSTWRIGHT_ROLE {named!r}")


def extract_patch_paths(patch_text: str) -> tuple[str, ...]:
    paths: list[str] = []
    for m in _PATCH_PATH.finditer(patch_text or ""):
        p = (m.group(1) or m.group(2) or "").strip()
        if p and p not in paths:
            paths.append(p)
    return tuple(paths)


def _is_interactive_shell_launch(command: str) -> bool:
    """Codex `write_stdin` skips PreToolUse, so block launching bare interactive shells."""
    for argv, _redirs in guard_core._split_shell(command):
        unwrapped = guard_core._unwrap(argv)
        if not unwrapped:
            continue
        base = os.path.basename(unwrapped[0])
        args = unwrapped[1:]
        if base in _INTERACTIVE_SHELLS:
            # Allow `bash -c ...`, `python3 script.py`, `python3 -c ...`, `python3 -m ...`, `--version`, `-h`.
            non_flag = [a for a in args if not a.startswith("-")]
            has_exec_flag = any(a in ("-c", "-m", "-e", "--eval", "--version", "-V", "-h", "--help") for a in args)
            if not non_flag and not has_exec_flag:
                return True
    return False


def _deny(reason: str) -> None:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )


def normalize_event(payload: dict, role: str) -> guard_core.NormalizedEvent:
    tname = str(payload.get("tool_name") or "")
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else ""
    sid = payload.get("session_id") if isinstance(payload.get("session_id"), str) else ""

    if tname in _SHELL_TOOLS:
        cmd = ti.get("command") or ti.get("cmd") or ""
        return guard_core.NormalizedEvent(
            tool_kind="shell",
            role=role,
            is_subagent=True,
            command=cmd if isinstance(cmd, str) else "",
            cwd=cwd,
            host="codex",
            session_id=sid,
        )

    if tname == "apply_patch":
        patch_text = ti.get("command") or ti.get("input") or ti.get("patch") or ""
        paths = extract_patch_paths(patch_text if isinstance(patch_text, str) else "")
        return guard_core.NormalizedEvent(
            tool_kind="edit",
            role=role,
            is_subagent=True,
            paths=paths,
            cwd=cwd,
            host="codex",
            session_id=sid,
        )

    if tname in ("Edit", "edit_file", "MultiEdit", "NotebookEdit"):
        paths = tuple(v for k in ("file_path", "path", "notebook_path") if isinstance(v := ti.get(k), str) and v)[:1]
        return guard_core.NormalizedEvent(
            tool_kind="edit",
            role=role,
            is_subagent=True,
            paths=paths,
            cwd=cwd,
            host="codex",
            session_id=sid,
        )

    if tname in ("Write", "write_file"):
        paths = tuple(v for k in ("file_path", "path") if isinstance(v := ti.get(k), str) and v)[:1]
        return guard_core.NormalizedEvent(
            tool_kind="write",
            role=role,
            is_subagent=True,
            paths=paths,
            cwd=cwd,
            host="codex",
            session_id=sid,
        )

    return guard_core.NormalizedEvent(
        tool_kind="other",
        role=role,
        is_subagent=True,
        cwd=cwd,
        host="codex",
        session_id=sid,
    )


def _problem(payload: dict, role: str, roles: dict) -> str:
    """Why this role may not make this call, or empty."""
    if not payload.get("tool_name"):
        return f"{role} made a call without a tool name."
    event = normalize_event(payload, role)
    if event.tool_kind == "shell" and not event.command.strip():
        return f"{role} cannot run a shell tool with no readable command."
    if event.tool_kind == "shell" and _is_interactive_shell_launch(event.command):
        return "interactive shells/REPLs are blocked for firstwright roles in Codex because write_stdin bypasses PreToolUse hooks."
    if event.tool_kind == "edit" and payload.get("tool_name") == "apply_patch" and not event.paths:
        # Fail closed on unreadable apply_patch unless role is explicitly allowed all edits? Still block if mode != allow.
        mode = (roles[role].get("guard") or {}).get("Edit", "deny")
        if mode != "allow":
            return f"{role} cannot apply patch with no parseable target paths."
    decision = guard_core.decide(event, roles=roles)
    return "" if decision.allowed else decision.reason


def evaluate_payload(raw: str) -> tuple[bool, str]:
    """Pure evaluation returning (allowed, reason); never raises."""
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        if _CLAIMS_SUBAGENT.search(raw) or os.environ.get("FIRSTWRIGHT_ROLE", "").strip():
            return False, "firstwright guard: malformed Codex hook input for a firstwright role."
        return True, ""

    try:
        roles = fwlib.load_roles()["roles"]
        of_session, problem = session_role(roles)
        if problem:
            return False, f"firstwright guard: BLOCKED: {problem}."
        # Both apply, so an agent that a role session starts never gets wider limits than the session.
        for role in dict.fromkeys((of_session, resolve_role(payload.get("agent_type"), roles))):
            problem = _problem(payload, role, roles) if role else ""
            if problem:
                return False, f"firstwright guard: BLOCKED: {problem}"
        return True, ""
    except Exception as exc:  # noqa: BLE001 - Codex fails open on non-zero exit, so emit explicit deny
        return False, f"firstwright guard error (failed closed): {exc}"


def _record_probe(raw: str, reason: str) -> None:
    # A failed record must never cost the denial.
    with contextlib.suppress(Exception):
        import guard_probe

        guard_probe.record(raw, reason)


def main(stream=None) -> int:
    raw = stream.read() if stream is not None else sys.stdin.buffer.read().decode("utf-8", "replace")
    allowed, reason = evaluate_payload(raw)
    if not allowed:
        if "firstwright-probe-" in raw:
            _record_probe(raw, reason)
        _deny(reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
