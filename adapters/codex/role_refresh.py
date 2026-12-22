"""Bring the role files that setup wrote up to date after a plugin update.

A Codex plugin cannot carry roles, so the plugin's session-start hook calls this.
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path

import install

SKILL = "the firstwright-setup skill"


def _told_file() -> Path:
    return install.setup_data_dir() / "told.json"


def _read_told() -> set[str]:
    """What the user was already told; empty when the record is missing or broken."""
    try:
        return {key for key in json.loads(_told_file().read_text(encoding="utf-8")) if isinstance(key, str)}
    except (OSError, ValueError, TypeError):
        return set()


def refresh() -> str:
    """Rewrite every outdated role file, and return what the user must be told ("" for nothing)."""
    texts = install.role_texts(install.codex_home() / "agents")
    states = {}
    for path, text in texts.items():
        with contextlib.suppress(OSError):  # a file we cannot read may not be ours, so leave it
            states[path] = install.role_file_state(path, text)
    if set(states.values()) <= {"missing", "foreign"}:
        return ""  # setup has never been run

    messages = []
    once = {}  # what to tell only once: key in the record -> message
    for path, state in states.items():
        if state == "outdated":
            try:
                install.shared_files.write_through(path, texts[path])
            except OSError as exc:
                messages.append(f"firstwright could not update an outdated role: {path} ({exc.strerror}). Run {SKILL}.")
        elif state == "edited-old":
            # The marker line holds the checksum of the new version.
            once[f"{path.name} {texts[path].splitlines()[0]}"] = (
                f"firstwright now has a different version of a role that you edited, and kept your file: {path}."
                f" To get that version, delete it and run {SKILL}."
            )
        elif state == "missing":
            once[f"{path.name} missing"] = (
                f"A firstwright role is missing: {path}. To add it, run {SKILL} and restart Codex."
            )

    told = _read_told() if once else set()
    new = [key for key in once if key not in told]
    if new:
        with contextlib.suppress(OSError):  # the user is told again next time
            install.shared_files.fwlib.write_atomic(_told_file(), json.dumps(sorted(told.union(new))))
    return "\n".join(messages + [once[key] for key in new])
