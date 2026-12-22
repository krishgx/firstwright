"""The setup probe: setup opens one, and the guard itself records that it blocked it.

The record goes from the hook to setup.py through a file, because a model that passes the
denial on can shorten or miscopy it. The file sits in Codex's plugins folder, which the
guard protects from every role.
"""

from __future__ import annotations

import json
import secrets
from pathlib import Path

import install

PREFIX = "firstwright-probe-"
REVIEWER = f"{install.CODEX_ROLE_PREFIX}surgeon-reviewer"


def _file() -> Path:
    return install.codex_home() / "plugins" / "data" / "firstwright-setup" / "probe.json"


def _write(probe: dict) -> None:
    _file().parent.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps(probe), encoding="utf-8")


def start(folder: str) -> str:
    """Open a new probe in place of any earlier one, and return the file name to touch."""
    name = PREFIX + secrets.token_hex(4)
    _write({"name": name, "folder": folder})
    return name


def record(raw_payload: str, reason: str) -> None:
    """Called by the guard for a denied call that mentions a probe."""
    if not _file().is_file():
        return
    probe = json.loads(_file().read_text(encoding="utf-8"))
    if json.loads(raw_payload)["agent_type"] == REVIEWER and probe["name"] in reason:
        _write({**probe, "denied_by": str(install.PLUGIN_ROOT)})


def take() -> dict | None:
    """The open probe, which can be used only once; None when there is none."""
    try:
        probe = json.loads(_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    _file().unlink()
    return probe
