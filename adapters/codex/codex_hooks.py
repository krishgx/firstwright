#!/usr/bin/env python3
"""OpenAI Codex SessionStart, SubagentStart, and SubagentStop hooks for firstwright.

- SessionStart: injects compact Codex policy (<= 2,500 tokens), taste.md (<= 1,500 chars),
  and .firstwright/handoff.md if present.
- SubagentStart / SubagentStop: translates Codex agent_type (`fw-<role>`) and calls
  core tracker_sync.py so Codex gets script-driven live tracker updates and bug-parent reopening.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

CORE_SCRIPTS = Path(__file__).resolve().parents[2] / "plugins" / "firstwright" / "scripts"
if str(CORE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(CORE_SCRIPTS))

import fwlib  # noqa: E402
import policy  # noqa: E402
import tracker_sync  # noqa: E402

CODEX_ROLE_PREFIX = "fw-"
TASTE_CAP = 1_500
CODEX_CONTEXT_CAP = 8_000  # ~2,000 tokens, safely under Codex's ~2,500-token SessionStart cap

_ADVISORY_SUPPORT_RE = re.compile(r"Support level: \*\*Advisory\*\*.*")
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
    roles = fwlib.load_roles()["roles"]
    return (fwlib.PLUGIN_PREFIX + name) if name in roles else None


def _read_trimmed(path: Path, cap: int | None = None) -> str:
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if cap is not None and len(text) > cap:
        return text[:cap].rstrip() + "\n...(truncated to cap)"
    return text


def build_session_context(cwd: str | None = None) -> str:
    base = Path(cwd) if cwd else Path.cwd()
    parts = [
        _ADVISORY_SUPPORT_RE.sub(
            lambda _m: _CODEX_SUPPORT_LINE,
            policy.assemble_advisory(),
        ).strip()
    ]
    taste = _read_trimmed(base / ".firstwright" / "taste.md", TASTE_CAP) or _read_trimmed(
        fwlib.user_config_dir() / "taste.md", TASTE_CAP
    )
    if taste:
        parts.append(f"## Taste preferences\n\n{taste}")
    handoff = _read_trimmed(base / ".firstwright" / "handoff.md", 2_000)
    if handoff:
        parts.append(f"## Project handoff (.firstwright/handoff.md)\n\n{handoff}")
    text = "\n\n".join(parts)
    if len(text) > CODEX_CONTEXT_CAP:
        text = text[:CODEX_CONTEXT_CAP].rstrip() + "\n...(truncated for Codex SessionStart limit)"
    return text


def handle_event(event_kind: str, payload: dict) -> dict | None:
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) and payload.get("cwd") else None
    if cwd:
        os.environ.setdefault("CLAUDE_PROJECT_DIR", cwd)

    if event_kind == "session-start":
        ctx = build_session_context(cwd)
        return {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": ctx,
            }
        }

    translated = dict(payload)
    if mapped := _translate_agent_type(payload.get("agent_type")):
        translated["agent_type"] = mapped

    if event_kind == "subagent-start":
        tracker_sync.on_subagent_start(translated)
        return None

    if event_kind == "subagent-stop":
        tracker_sync.on_subagent_stop(translated)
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
