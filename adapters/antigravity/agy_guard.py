#!/usr/bin/env python3
"""Thin Google Antigravity PreToolUse adapter around firstwright's guard_core.decide().

- Translates camelCase Antigravity PreToolUse payloads (run_command, edit_file,
  write_file, and aliases) into guard_core.NormalizedEvent(host="antigravity").
- Emits strict Antigravity protojson on stdout and ALWAYS exits 0:
  - allow: {"decision": "allow"}
  - deny:  {"decision": "deny", "reason": "..."}
  - never emits {} or "ask".
- Zero disk writes on all calls; instant allow passthrough when no role is active.
- Idempotent on repeated calls with the same payload.
- Fails closed (exit 0 + deny JSON) on malformed input or runtime errors when a role
  is active or a subagent payload is detected.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path

CORE_SCRIPTS = Path(__file__).resolve().parents[2] / "plugins" / "firstwright" / "scripts"
if str(CORE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CORE_SCRIPTS))

import fwlib  # noqa: E402
import guard_core  # noqa: E402

AGY_ROLE_PREFIX = "fw-"
_SHELL_TOOLS = {"run_command", "run_terminal_command"}
_EDIT_TOOLS = {"edit_file", "replace_file_content", "multi_replace_file_content"}
_WRITE_TOOLS = {"write_file", "write_to_file"}

_CONV_ID_RE = re.compile(r'"conversationId"\s*:\s*"([^"]+)"')
_ROOT_CONV_ID_RE = re.compile(r'"rootConversationId"\s*:\s*"([^"]+)"')
_PAYLOAD_ROLE_RE = re.compile(r'"agent(?:Type|_type)"\s*:\s*"[^"]+"')


def _is_subagent(payload: dict) -> bool:
    """True when conversationId and rootConversationId are non-empty strings that differ."""
    conv = payload.get("conversationId")
    root = payload.get("rootConversationId")
    if isinstance(conv, str) and isinstance(root, str):
        conv_s, root_s = conv.strip(), root.strip()
        return bool(conv_s and root_s and conv_s != root_s)
    return False


def _raw_looks_like_subagent(raw: str) -> bool:
    conv = _CONV_ID_RE.search(raw)
    root = _ROOT_CONV_ID_RE.search(raw)
    if conv and root:
        conv_s, root_s = conv.group(1).strip(), root.group(1).strip()
        if conv_s and root_s and conv_s != root_s:
            return True
    return bool(_PAYLOAD_ROLE_RE.search(raw))


def _match_role(raw: object, roles: dict) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    cleaned = raw.strip()
    for prefix in (AGY_ROLE_PREFIX, fwlib.PLUGIN_PREFIX):
        if cleaned.startswith(prefix):
            cand = cleaned[len(prefix):]
            return cand if cand in roles else None
    return cleaned if cleaned in roles else None


def resolve_role(
    cli_role: str | None = None,
    payload: dict | None = None,
    *,
    roles: dict | None = None,
    env: Mapping[str, str] | None = None,
) -> str | None:
    """Resolve active firstwright role from --role, FIRSTWRIGHT_ROLE, or payload agentType/agent_type."""
    role_table = roles if roles is not None else fwlib.load_roles()["roles"]
    env_map = env if env is not None else os.environ

    if isinstance(cli_role, str) and cli_role.strip():
        return _match_role(cli_role, role_table)

    env_role = env_map.get("FIRSTWRIGHT_ROLE")
    if isinstance(env_role, str) and env_role.strip():
        return _match_role(env_role, role_table)

    if isinstance(payload, dict):
        for key in ("agentType", "agent_type"):
            cand = payload.get(key)
            if isinstance(cand, str) and cand.strip():
                return _match_role(cand, role_table)

    return None


def _extract_cwd(payload: dict) -> str:
    raw = payload.get("cwd")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    ws = payload.get("workspacePaths")
    if isinstance(ws, list):
        for item in ws:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return ""


_PATH_KEYS = ("Path", "TargetFile", "AbsolutePath", "FilePath", "file_path", "target_file", "path")


def _extract_paths(args: dict) -> tuple[str, ...]:
    seen: list[str] = []
    for key in _PATH_KEYS:
        val = args.get(key)
        if isinstance(val, str) and (stripped := val.strip()) and stripped not in seen:
            seen.append(stripped)
    return tuple(seen)


def _resolve_shell_cwd(args: dict, session_cwd: str, env: Mapping[str, str]) -> str:
    raw = args.get("Cwd")
    if not (isinstance(raw, str) and raw.strip()):
        raw = args.get("cwd")
    if not (isinstance(raw, str) and raw.strip()):
        return session_cwd
    base = session_cwd or os.getcwd()
    return guard_core._expand(raw.strip(), base, env)


def normalize_event(
    payload: dict,
    role: str,
    *,
    env: Mapping[str, str] | None = None,
) -> guard_core.NormalizedEvent:
    tool_call = payload.get("toolCall") if isinstance(payload.get("toolCall"), dict) else {}
    tname = str(tool_call.get("name") or "").strip()
    args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}
    session_cwd = _extract_cwd(payload)
    ws_anchor = os.path.abspath(session_cwd) if session_cwd else os.getcwd()
    env_map = env if env is not None else os.environ
    sid = payload.get("conversationId") if isinstance(payload.get("conversationId"), str) else ""

    if tname in _SHELL_TOOLS:
        cmd = ""
        for key in ("CommandLine", "command"):
            val = args.get(key)
            if isinstance(val, str) and val:
                cmd = val
                break
        return guard_core.NormalizedEvent(
            tool_kind="shell",
            role=role,
            is_subagent=True,
            command=cmd,
            cwd=_resolve_shell_cwd(args, session_cwd, env_map),
            workspace=ws_anchor,
            host="antigravity",
            session_id=sid,
        )

    if tname in _EDIT_TOOLS:
        return guard_core.NormalizedEvent(
            tool_kind="edit",
            role=role,
            is_subagent=True,
            paths=_extract_paths(args),
            cwd=session_cwd,
            workspace=ws_anchor,
            host="antigravity",
            session_id=sid,
        )

    if tname in _WRITE_TOOLS:
        return guard_core.NormalizedEvent(
            tool_kind="write",
            role=role,
            is_subagent=True,
            paths=_extract_paths(args),
            cwd=session_cwd,
            workspace=ws_anchor,
            host="antigravity",
            session_id=sid,
        )

    return guard_core.NormalizedEvent(
        tool_kind="other",
        role=role,
        is_subagent=True,
        cwd=session_cwd,
        workspace=ws_anchor,
        host="antigravity",
        session_id=sid,
    )


def evaluate_payload(
    raw: str,
    *,
    cli_role: str | None = None,
    role_flag_seen: bool = False,
    env: Mapping[str, str] | None = None,
) -> tuple[bool, str]:
    """Pure evaluation returning (allowed, reason); never raises."""
    env_map = env if env is not None else os.environ
    has_cli_role = role_flag_seen or (isinstance(cli_role, str) and bool(cli_role.strip()))
    env_role_raw = env_map.get("FIRSTWRIGHT_ROLE")
    has_env_role = isinstance(env_role_raw, str) and bool(env_role_raw.strip())

    try:
        payload = json.loads(raw)
    except ValueError:
        if has_cli_role or has_env_role or _raw_looks_like_subagent(raw):
            return False, "firstwright guard: malformed Antigravity hook input."
        return True, ""

    if not isinstance(payload, dict):
        if has_cli_role or has_env_role:
            return False, "firstwright guard: malformed Antigravity hook input (expected JSON object)."
        return True, ""

    payload_role_raw = payload.get("agentType") or payload.get("agent_type")
    has_payload_role = isinstance(payload_role_raw, str) and bool(payload_role_raw.strip())
    if not has_cli_role and not has_env_role and not has_payload_role:
        return True, ""

    try:
        roles = fwlib.load_roles()["roles"]
        role = resolve_role(cli_role, payload, roles=roles, env=env_map)
        if not role:
            if has_cli_role:
                return False, f"firstwright guard: BLOCKED: unknown role {cli_role!r}."
            if has_env_role:
                return False, f"firstwright guard: BLOCKED: unknown FIRSTWRIGHT_ROLE {env_role_raw!r}."
            return True, ""

        tool_call = payload.get("toolCall")
        if not isinstance(tool_call, dict):
            return False, "firstwright guard: BLOCKED: missing or invalid toolCall."
        tname = tool_call.get("name")
        if not isinstance(tname, str) or not tname.strip():
            return False, "firstwright guard: BLOCKED: missing or empty toolCall.name."

        event = normalize_event(payload, role, env=env_map)
        if event.tool_kind == "shell" and not event.command.strip():
            return False, f"firstwright guard: BLOCKED: {role} cannot run shell tool with an empty command."
        if event.tool_kind in ("edit", "write") and not event.paths:
            return False, f"firstwright guard: BLOCKED: {role} cannot {event.tool_kind} file with no parseable target path."

        decision = guard_core.decide(event, roles=roles, env=env_map)
        if not decision.allowed:
            return False, f"firstwright guard: BLOCKED: {decision.reason}"
        return True, ""
    except Exception as exc:  # noqa: BLE001 - Antigravity fails open on non-zero exit, so emit explicit deny
        return False, f"firstwright guard error (failed closed): {exc}"


def _allow() -> None:
    print(json.dumps({"decision": "allow"}))


def _deny(reason: str) -> None:
    print(json.dumps({"decision": "deny", "reason": reason}))


def _parse_args(argv: list[str]) -> tuple[str | None, bool]:
    role_flag_seen = any(a == "--role" or a.startswith("--role=") for a in argv)
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--role", default=None)
    try:
        ns, _ = parser.parse_known_args(argv)
    except SystemExit:
        return None, role_flag_seen
    return ns.role, role_flag_seen


def main(argv: list[str] | None = None, stream=None) -> int:
    try:
        args = argv if argv is not None else sys.argv[1:]
        cli_role, role_flag_seen = _parse_args(args)
        raw = stream.read() if stream is not None else sys.stdin.buffer.read().decode("utf-8", "replace")
        allowed, reason = evaluate_payload(raw, cli_role=cli_role, role_flag_seen=role_flag_seen)
        if allowed:
            _allow()
        else:
            _deny(reason)
    except Exception as exc:  # noqa: BLE001 - always exit 0 with explicit deny JSON
        _deny(f"firstwright guard error (failed closed): {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
