#!/usr/bin/env python3
"""Google Antigravity SessionStart, PreToolUse(invoke_subagent), and Stop hooks for firstwright.

- session-start (SessionStart): injects compact Antigravity policy, .firstwright/project.md
  (<= 2,000 chars), taste.md (<= 1,500 chars), and the handoff note (whole when it
  fits in 2,000 chars and the space left, else a pointer to the file) into root
  conversations; for subagent sessions (conversationId != rootConversationId), suppresses
  orchestrator policy/handoff and injects only project memory, taste, and any matching role
  addenda (returning {} when none exist).
- subagent-start (root PreToolUse on invoke_subagent): translates fw-* / firstwright:* / <role>
  and calls core tracker_sync.on_subagent_start; always emits {"decision": "allow"}.
- subagent-stop (per-agent Stop with --role <role>): reads lastUserInput / transcriptPath JSONL,
  records completion or CAP STOP notes via tracker_sync.on_subagent_stop; always emits {}.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

CORE_SCRIPTS = Path(__file__).resolve().parents[2] / "plugins" / "firstwright" / "scripts"
if str(CORE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CORE_SCRIPTS))

import fwlib  # noqa: E402
import policy  # noqa: E402
import tracker_sync  # noqa: E402

AGY_ROLE_PREFIX = "fw-"
PROJECT_MEMORY_CAP = fwlib.PROJECT_MEMORY_CAP
TASTE_CAP = fwlib.TASTE_CAP
HANDOFF_CAP = 2_000
AGY_CONTEXT_CAP = 12_000

CAP_TERMINATION_REASONS = frozenset(
    {
        "MAX_INVOCATIONS",
        "MAX_FORCED_INVOCATIONS",
        "MAX_TOKEN_BUDGET_EXCEEDED",
    }
)
_TEXT_KEYS = (
    "text",
    "modifiedResponse",
    "response",
    "userResponse",
    "content",
    "message",
    "items",
)
_ASSISTANT_ROLES = frozenset({"assistant", "model", "planner", "planner_response", "plannerresponse"})
_USER_ROLES = frozenset({"user", "human", "user_input", "userinput", "prompt"})

_AGY_SUPPORT_LINE = (
    "Support level: **Full (Google Antigravity adapter)**: per-agent hooks run `agy_guard.py` "
    "to enforce role limits on `fw-*` subagents (`fw-fullstack-developer`, `fw-surgeon-reviewer`, "
    "`fw-test-automator`, `fw-ui-designer`, `fw-security-reviewer`)."
)


def _extract_cwd(payload: dict) -> str | None:
    raw = payload.get("cwd")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    ws = payload.get("workspacePaths")
    if isinstance(ws, list):
        for item in ws:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return None


def _is_subagent_session(payload: dict) -> bool:
    conv = payload.get("conversationId")
    root = payload.get("rootConversationId")
    if isinstance(conv, str) and isinstance(root, str):
        conv_s, root_s = conv.strip(), root.strip()
        return bool(conv_s and root_s and conv_s != root_s)
    return False


def _read_trimmed(path: Path, cap: int | None = None) -> str:
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if cap is not None and len(text) > cap:
        suffix = "\n...(truncated to cap)"
        return text[: max(0, cap - len(suffix))].rstrip() + suffix
    return text


def _collect_trimmed_taste(base: Path) -> str:
    return _read_trimmed(base / ".firstwright" / "taste.md", TASTE_CAP) or _read_trimmed(
        fwlib.user_config_dir() / "taste.md", TASTE_CAP
    )


def _role_name(raw: object) -> str | None:
    mapped = _translate_agent_type(raw)
    if not mapped:
        return None
    return mapped[len(fwlib.PLUGIN_PREFIX) :]


def build_subagent_context(cwd: str | None = None, role: object = None) -> str:
    base = Path(cwd) if cwd else fwlib.project_dir()
    parts: list[str] = []
    project_mem = _read_trimmed(base / ".firstwright" / fwlib.PROJECT_MEMORY_FILE, PROJECT_MEMORY_CAP)
    if project_mem:
        parts.append(f"## Project memory (.firstwright/project.md)\n\n{project_mem}")
    taste = _collect_trimmed_taste(base)
    if taste:
        parts.append(f"## Taste preferences\n\n{taste}")
    role_key = _role_name(role)
    if role_key:
        for scope, folder in (("user", fwlib.user_config_dir()), ("project", base / ".firstwright")):
            addendum = _read_trimmed(folder / "roles" / f"{role_key}.md")
            if addendum:
                parts.append(f"{scope.capitalize()} addendum for {role_key}:\n{addendum}")
    if not parts:
        return ""
    text = "\n\n".join(parts)
    if len(text) > AGY_CONTEXT_CAP:
        suffix = "\n...(truncated for Antigravity SessionStart limit)"
        text = text[: max(0, AGY_CONTEXT_CAP - len(suffix))].rstrip() + suffix
    return text


def build_session_context(cwd: str | None = None) -> str:
    base = Path(cwd) if cwd else fwlib.project_dir()
    parts = [policy.assemble_advisory(_AGY_SUPPORT_LINE).strip()]
    project_mem = _read_trimmed(base / ".firstwright" / fwlib.PROJECT_MEMORY_FILE, PROJECT_MEMORY_CAP)
    if project_mem:
        parts.append(f"## Project memory (.firstwright/project.md)\n\n{project_mem}")
    taste = _collect_trimmed_taste(base)
    if taste:
        parts.append(f"## Taste preferences\n\n{taste}")
    text = "\n\n".join(parts)
    whole, pointer = fwlib.collect_handoff("## Project handoff\n", HANDOFF_CAP, base)
    note = whole if whole and len(text) + 2 + len(whole) <= AGY_CONTEXT_CAP else pointer
    limit = AGY_CONTEXT_CAP - (len(note) + 2 if note else 0)
    if len(text) > limit:
        suffix = "\n...(truncated for Antigravity SessionStart limit)"
        text = text[: max(0, limit - len(suffix))].rstrip() + suffix
    return f"{text}\n\n{note}" if note else text


def _translate_agent_type(raw: object) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    name = raw.strip()
    if name.startswith(AGY_ROLE_PREFIX):
        role = name[len(AGY_ROLE_PREFIX) :]
    elif name.startswith(fwlib.PLUGIN_PREFIX):
        role = name[len(fwlib.PLUGIN_PREFIX) :]
    else:
        role = name
    roles = fwlib.load_roles()["roles"]
    return (fwlib.PLUGIN_PREFIX + role) if role in roles else None


def _extract_subagent_entries(payload: dict) -> list[dict]:
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        return []
    args = tool_call.get("args")
    if not isinstance(args, dict):
        return []
    entries: list[dict] = []
    subagents = args.get("Subagents")
    if isinstance(subagents, list):
        for item in subagents:
            if isinstance(item, dict):
                entries.append(item)
    if "TypeName" in args:
        entries.append(args)
    return entries


def _handle_subagent_start(payload: dict, cwd: str | None) -> dict:
    for entry in _extract_subagent_entries(payload):
        mapped = _translate_agent_type(entry.get("TypeName"))
        if not mapped:
            continue
        prompt = entry.get("Prompt") if isinstance(entry.get("Prompt"), str) else ""
        role_desc = entry.get("Role") if isinstance(entry.get("Role"), str) else ""
        try:
            tracker_sync.on_subagent_start(
                {
                    "agent_type": mapped,
                    "prompt": prompt,
                    "description": role_desc,
                    "cwd": cwd or "",
                },
                add_ons=False,
            )
        except Exception:  # noqa: BLE001, S110 - never block invoke_subagent
            pass
    return {"decision": "allow"}


def _extract_text(obj: object) -> str:
    if isinstance(obj, str):
        return obj.strip()
    if isinstance(obj, list):
        parts = [_extract_text(item) for item in obj]
        return "\n".join(p for p in parts if p)
    if isinstance(obj, dict):
        if obj.get("type") in {"tool_use", "tool_result"}:
            return ""
        parts = [_extract_text(obj[k]) for k in _TEXT_KEYS if k in obj]
        return "\n".join(p for p in parts if p)
    return ""


def _classify_record(rec: dict) -> tuple[str, str]:
    if "plannerResponse" in rec:
        return "assistant", _extract_text(rec["plannerResponse"])
    if "assistantMessage" in rec:
        return "assistant", _extract_text(rec["assistantMessage"])
    if "userInput" in rec:
        return "user", _extract_text(rec["userInput"])
    if "systemMessage" in rec:
        return "other", ""

    role = str(rec.get("role") or rec.get("type") or rec.get("kind") or "").lower()
    if role in _ASSISTANT_ROLES:
        return "assistant", _extract_text(rec.get("message", rec))
    if role in _USER_ROLES:
        return "user", _extract_text(rec.get("message", rec))

    msg = rec.get("message")
    if isinstance(msg, dict):
        msg_role = str(msg.get("role") or "").lower()
        if msg_role in _ASSISTANT_ROLES:
            return "assistant", _extract_text(msg)
        if msg_role in _USER_ROLES:
            return "user", _extract_text(msg)
    return "other", ""


def _read_transcript(path_value: object) -> tuple[str | None, str | None]:
    if not isinstance(path_value, str) or not path_value.strip():
        return None, None
    path = Path(path_value.strip())
    if not path.is_file():
        return None, None
    first_user_ref: str | None = None
    last_assistant: str | None = None
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                line = raw.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                kind, text = _classify_record(rec)
                if not text:
                    continue
                if kind == "user":
                    if first_user_ref is None:
                        first_user_ref = tracker_sync.extract_ref(text)
                elif kind == "assistant":
                    last_assistant = text
    except OSError:
        return None, None
    ref = first_user_ref or (tracker_sync.extract_ref(last_assistant) if last_assistant else None)
    return ref, last_assistant


def _handle_subagent_stop(payload: dict, role: str | None, cwd: str | None) -> dict:
    if payload.get("fullyIdle") is False:
        return {}
    termination_reason = payload.get("terminationReason")
    if termination_reason == "USER_CANCELED":
        return {}

    mapped_role = _translate_agent_type(role)
    if role is not None and not mapped_role:
        return {}
    if not mapped_role:
        mapped_role = _translate_agent_type(
            payload.get("role") or payload.get("agentType") or payload.get("agent_type")
        )

    last_user_input = payload.get("lastUserInput")
    user_text = last_user_input if isinstance(last_user_input, str) else ""
    ref = tracker_sync.extract_ref(user_text)

    raw_last_msg = payload.get("lastAssistantMessage")
    if not (isinstance(raw_last_msg, str) and raw_last_msg.strip()):
        raw_last_msg = payload.get("last_assistant_message")
    last_assistant_msg = raw_last_msg if isinstance(raw_last_msg, str) and raw_last_msg.strip() else ""

    if not (ref and last_assistant_msg):
        transcript_ref, transcript_assistant = _read_transcript(payload.get("transcriptPath"))
        if not ref:
            ref = transcript_ref
        if not last_assistant_msg and transcript_assistant:
            last_assistant_msg = transcript_assistant

    hit_max_turns = isinstance(termination_reason, str) and termination_reason in CAP_TERMINATION_REASONS
    stop_payload = {
        "agent_type": mapped_role,
        "prompt": f"ticket {ref}" if ref else user_text,
        "last_assistant_message": last_assistant_msg,
        "hit_max_turns": hit_max_turns,
        "stop_reason": termination_reason if isinstance(termination_reason, str) else "",
        "cwd": cwd or "",
    }
    try:
        tracker_sync.on_subagent_stop(stop_payload, add_ons=False)
    except Exception:  # noqa: BLE001, S110 - lifecycle hooks always fail open cleanly
        pass
    return {}


def _default_output(event_kind: str) -> dict:
    return {"decision": "allow"} if event_kind == "subagent-start" else {}


def handle_event(event_kind: str, payload: dict, role: str | None = None) -> dict:
    cwd = _extract_cwd(payload)
    prev_project_dir = os.environ.get("CLAUDE_PROJECT_DIR")
    if cwd:
        os.environ["CLAUDE_PROJECT_DIR"] = cwd
    try:
        if event_kind == "session-start":
            if os.environ.get("FIRSTWRIGHT_ROLE", "").strip():
                return {}  # one helper, started by run_helper.py with its own instructions; the policy is for a main session
            if _is_subagent_session(payload):
                sub_role = role or payload.get("role") or payload.get("agentType") or payload.get("agent_type")
                sub_ctx = build_subagent_context(cwd, role=sub_role)
                if not sub_ctx:
                    return {}
                return {"injectSteps": [{"systemMessage": {"systemMessage": sub_ctx}}]}
            ctx = build_session_context(cwd)
            return {"injectSteps": [{"systemMessage": {"systemMessage": ctx}}]}

        if event_kind == "subagent-start":
            return _handle_subagent_start(payload, cwd)

        if event_kind == "subagent-stop":
            return _handle_subagent_stop(payload, role, cwd)

        return _default_output(event_kind)
    finally:
        if cwd:
            if prev_project_dir is None:
                os.environ.pop("CLAUDE_PROJECT_DIR", None)
            else:
                os.environ["CLAUDE_PROJECT_DIR"] = prev_project_dir


def _parse_args(argv: list[str]) -> tuple[str, str | None]:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("event", nargs="?", default="session-start")
    parser.add_argument("--role", default=None)
    try:
        ns, _ = parser.parse_known_args(argv)
    except SystemExit:
        return (argv[0] if argv else "session-start"), None
    return str(ns.event or "session-start"), ns.role


def main(argv: list[str] | None = None, stream=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    kind, role = _parse_args(args)
    try:
        raw = stream.read() if stream is not None else sys.stdin.buffer.read().decode("utf-8", "replace")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            print(json.dumps(_default_output(kind)))
            return 0
        out = handle_event(kind, payload, role=role)
        print(json.dumps(out))
    except Exception:  # noqa: BLE001 - lifecycle hooks always fail open cleanly
        print(json.dumps(_default_output(kind)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
