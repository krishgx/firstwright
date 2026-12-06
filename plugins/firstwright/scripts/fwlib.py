"""Shared stdlib helper for every firstwright hook script.

Scripts live next to this file, so `import fwlib` works without path setup
(Python puts the running script's folder on sys.path).
"""

import json
import os
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

PLUGIN_PREFIX = "firstwright:"
CONFIG_FILE = "config.json"

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


# --- locations ---------------------------------------------------------------


def plugin_root():
    """The plugin folder: CLAUDE_PLUGIN_ROOT, else derived from this file."""
    env = os.environ.get("CLAUDE_PLUGIN_ROOT")
    return Path(env) if env else Path(__file__).resolve().parent.parent


def data_dir():
    """The plugin's persistent data folder (CLAUDE_PLUGIN_DATA), or None when unset."""
    env = os.environ.get("CLAUDE_PLUGIN_DATA")
    return Path(env) if env else None


def project_dir():
    """The project folder: CLAUDE_PROJECT_DIR, else the current directory."""
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    return Path(env) if env else Path.cwd()


def user_config_dir():
    """The user's firstwright config folder, honouring XDG_CONFIG_HOME."""
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "firstwright"


def project_folder():
    """The project's firstwright folder (`.firstwright/`)."""
    return project_dir() / ".firstwright"


# --- role table and options --------------------------------------------------


@lru_cache(maxsize=None)
def load_roles():
    """The role table (roles.json), the single source of truth for roles and option defaults."""
    return json.loads((plugin_root() / "roles.json").read_text(encoding="utf-8"))


def _parse_option(raw, spec):
    kind = spec.get("type", "string")
    value = raw.strip()
    if kind == "boolean":
        lowered = value.lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        raise ValueError(raw)
    if kind == "number":
        number = float(value)
        number = int(number) if number.is_integer() else number
        if "min" in spec and number < spec["min"]:
            raise ValueError(raw)
        return number
    if "choices" in spec and value not in spec["choices"]:
        raise ValueError(raw)
    return value


def option(key):
    """A userConfig option from CLAUDE_PLUGIN_OPTION_<KEY>, else the role-table default.

    Claude Code exports an option only when a value is saved, so the default always
    comes from roles.json. Invalid values fall back to the default.
    """
    spec = load_roles()["options"][key]
    raw = os.environ.get(f"CLAUDE_PLUGIN_OPTION_{key.upper()}")
    if raw is None:
        return spec["default"]
    try:
        return _parse_option(raw, spec)
    except ValueError:
        return spec["default"]


def is_main_session(payload):
    """True when the hook input comes from the main session (no `agent_type` key)."""
    return isinstance(payload, dict) and "agent_type" not in payload


def role_for(payload):
    """The firstwright role for the hook input, with its `name`, or None.

    None means the main session or an agent firstwright does not own.
    """
    if not isinstance(payload, dict):
        return None
    agent_type = payload.get("agent_type")
    if not isinstance(agent_type, str) or not agent_type.startswith(PLUGIN_PREFIX):
        return None
    name = agent_type[len(PLUGIN_PREFIX):]
    role = load_roles()["roles"].get(name)
    return dict(role, name=name) if role else None


# --- config ------------------------------------------------------------------


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _merge(base, override):
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(name=CONFIG_FILE):
    """User config merged with project config (project wins); missing or malformed files count as empty."""
    return _merge(_read_json(user_config_dir() / name), _read_json(project_folder() / name))


# --- scratch paths -----------------------------------------------------------


def _within(path, root):
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # different drives on Windows
        return False


def scratch_roots():
    """System temp folders, as given and with links resolved."""
    temp = tempfile.gettempdir()
    return sorted({os.path.abspath(temp), os.path.realpath(temp)})


def is_session_scratchpad(path, session_id):
    """True when the path is inside this session's scratchpad.

    Claude Code puts it at `<temp>/claude-<uid>/<project>/<session_id>/scratchpad`
    (or `<temp>/claude/...`), whatever the temp root is on this OS.
    """
    if not session_id:
        return False
    parts = Path(path).parts
    for i in range(2, len(parts) - 1):
        top = parts[i - 2]
        if (
            parts[i] == session_id
            and parts[i + 1] == "scratchpad"
            and (top == "claude" or top.startswith("claude-"))
        ):
            return True
    return False


def is_scratch_path(path, payload=None):
    """True when the path is under the system temp folder or this session's scratchpad."""
    expanded = os.path.expanduser(str(path))
    candidates = {os.path.abspath(expanded), os.path.realpath(expanded)}
    session_id = payload.get("session_id") if isinstance(payload, dict) else None
    return any(
        is_session_scratchpad(p, session_id) or any(_within(p, r) for r in scratch_roots())
        for p in candidates
    )


# --- hook I/O ----------------------------------------------------------------


def read_input(stream=None):
    """The hook input as a dict, or None when stdin is empty, malformed or not an object."""
    try:
        data = json.loads((stream or sys.stdin).read())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def emit(obj):
    """Write one JSON object to stdout for Claude Code."""
    sys.stdout.write(json.dumps(obj))
    sys.stdout.flush()


def emit_context(event, text):
    """Add text to the model's context for SessionStart, SubagentStart and similar events."""
    emit({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}})


def emit_decision(decision, reason):
    """A PreToolUse permission decision: "allow", "deny" or "ask"."""
    emit(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        }
    )


def emit_updated_input(updated):
    """A PreToolUse rewrite of the tool input, with no permission decision."""
    emit({"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": updated}})
