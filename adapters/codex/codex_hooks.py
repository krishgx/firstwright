#!/usr/bin/env python3
"""OpenAI Codex SessionStart, SubagentStart, and SubagentStop hooks for firstwright.

- SessionStart: injects compact Codex policy (<= 2,500 tokens), .firstwright/project.md
  (<= 2,000 chars), taste.md (<= 1,500 chars), and the handoff note (whole when it
  fits in 2,000 chars and the space left, else a pointer to the file). As the plugin's
  hook it also updates the role files that setup wrote (role_refresh.py).
- SubagentStart / SubagentStop: translates Codex agent_type (`fw-<role>`), calls core
  tracker_sync.py, and injects compact project memory, taste, and role addenda on
  SubagentStart when present.
"""

from __future__ import annotations

import contextlib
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

CODEX_ROLE_PREFIX = "fw-"
PROJECT_MEMORY_CAP = fwlib.PROJECT_MEMORY_CAP
TASTE_CAP = fwlib.TASTE_CAP
HANDOFF_CAP = 2_000
CODEX_CONTEXT_CAP = 8_000  # ~2,000 tokens, safely under Codex's ~2,500-token SessionStart cap

_CODEX_SUPPORT_LINE = (
    "Support level: **Full (OpenAI Codex adapter)**: `codex_guard.py` enforces role limits on `fw-*` subagents "
    "(`fw-fullstack-developer`, `fw-surgeon-reviewer`, `fw-test-automator`, `fw-ui-designer`, `fw-security-reviewer`)."
)


def _translate_agent_type(raw: object) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    name = raw.strip()
    if name.startswith(CODEX_ROLE_PREFIX):
        return fwlib.PLUGIN_PREFIX + name[len(CODEX_ROLE_PREFIX):]
    if name.startswith(fwlib.PLUGIN_PREFIX):
        return name
    return None  # a bare role name is the user's own agent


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


def build_subagent_context(cwd: str | None = None, role: object = None) -> str:
    base = Path(cwd) if cwd else Path.cwd()
    parts: list[str] = []
    project_mem = _read_trimmed(base / ".firstwright" / fwlib.PROJECT_MEMORY_FILE, PROJECT_MEMORY_CAP)
    if project_mem:
        parts.append(f"## Project memory (.firstwright/project.md)\n\n{project_mem}")
    taste = _collect_trimmed_taste(base)
    if taste:
        parts.append(f"## Taste preferences\n\n{taste}")
    mapped = _translate_agent_type(role)
    if mapped:
        role_key = mapped[len(fwlib.PLUGIN_PREFIX):]
        for scope, folder in (("user", fwlib.user_config_dir()), ("project", base / ".firstwright")):
            addendum = _read_trimmed(folder / "roles" / f"{role_key}.md")
            if addendum:
                parts.append(f"{scope.capitalize()} addendum for {role_key}:\n{addendum}")
    if not parts:
        return ""
    text = "\n\n".join(parts)
    if len(text) > CODEX_CONTEXT_CAP:
        suffix = "\n...(truncated for Codex SubagentStart limit)"
        text = text[: max(0, CODEX_CONTEXT_CAP - len(suffix))].rstrip() + suffix
    return text


def build_session_context(cwd: str | None = None) -> str:
    base = Path(cwd) if cwd else Path.cwd()
    parts = [policy.assemble_advisory(_CODEX_SUPPORT_LINE).strip()]
    project_mem = _read_trimmed(base / ".firstwright" / fwlib.PROJECT_MEMORY_FILE, PROJECT_MEMORY_CAP)
    if project_mem:
        parts.append(f"## Project memory (.firstwright/project.md)\n\n{project_mem}")
    taste = _collect_trimmed_taste(base)
    if taste:
        parts.append(f"## Taste preferences\n\n{taste}")
    text = "\n\n".join(parts)
    whole, pointer = fwlib.collect_handoff("## Project handoff\n", HANDOFF_CAP, base)
    note = whole if whole and len(text) + 2 + len(whole) <= CODEX_CONTEXT_CAP else pointer
    limit = CODEX_CONTEXT_CAP - (len(note) + 2 if note else 0)
    if len(text) > limit:
        suffix = "\n...(truncated for Codex SessionStart limit)"
        text = text[: max(0, limit - len(suffix))].rstrip() + suffix
    return f"{text}\n\n{note}" if note else text


def _refresh_roles() -> str:
    """Update the plugin's role files and return what to tell the user."""
    if not os.environ.get("PLUGIN_ROOT"):
        return ""  # Codex sets it only for plugin hooks; the script installer writes its own roles
    # A failed refresh must never cost the policy.
    with contextlib.suppress(Exception):
        import role_refresh

        return role_refresh.refresh()
    return ""


def handle_event(event_kind: str, payload: dict) -> dict | None:
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) and payload.get("cwd") else None
    if cwd:
        os.environ.setdefault("CLAUDE_PROJECT_DIR", cwd)

    if event_kind == "session-start":
        if os.environ.get("FIRSTWRIGHT_ROLE", "").strip():
            return None  # one helper, started by run_helper.py with its own instructions; the policy is for a main session
        ctx = build_session_context(cwd)
        out = {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": ctx,
            }
        }
        if message := _refresh_roles():
            out["systemMessage"] = message
        return out

    translated = dict(payload)
    if mapped := _translate_agent_type(payload.get("agent_type")):
        translated["agent_type"] = mapped

    if event_kind == "subagent-start":
        tracker_sync.on_subagent_start(translated, add_ons=False)
        if mapped:
            sub_ctx = build_subagent_context(cwd, role=mapped)
            if sub_ctx:
                return {
                    "hookSpecificOutput": {
                        "hookEventName": "SubagentStart",
                        "additionalContext": sub_ctx,
                    }
                }
        return None

    if event_kind == "subagent-stop":
        tracker_sync.on_subagent_stop(translated, add_ons=False)
        return None

    return None


def main(argv: list[str] | None = None, stream=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    kind = args[0] if args else "session-start"
    raw = stream.read() if stream is not None else sys.stdin.buffer.read().decode("utf-8", "replace")
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    try:
        out = handle_event(kind, payload)
        if out:
            print(json.dumps(out))
    except Exception:  # noqa: BLE001, S110 - lifecycle hooks fail open cleanly
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
