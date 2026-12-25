"""SessionStart: a one-time notice after install or upgrade, plus invalid-option and
missing-skill warnings.

The notice shows once per plugin version: the version last seen is kept in the plugin
data folder (`version.stamp`) and compared with plugin.json. Skill-slot warnings come
from slotlib and show one line each. Silent when there is nothing to say.
"""

import hashlib
import json
import os

import fwlib
import settings
import slotlib

STAMP = "version.stamp"
OLD_PLACES_STAMP = "old-places.stamp"
PROJECT_STAMPS = "project-settings"  # a folder


def plugin_version():
    manifest = fwlib.plugin_root() / ".claude-plugin" / "plugin.json"
    try:
        return str(json.loads(manifest.read_text(encoding="utf-8")).get("version", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def _read_stamp(path):
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def notice():
    """The install or upgrade line, or None when this version was already announced."""
    data = fwlib.data_dir()
    version = plugin_version()
    if data is None or not version:
        return None
    stamp = data / STAMP
    seen = _read_stamp(stamp)
    if seen == version:
        return None
    try:
        fwlib.write_atomic(stamp, version + "\n")
    except OSError:
        pass
    if seen:
        return (
            f"firstwright was updated from {seen} to {version}."
            " Run /firstwright:setup to review the options, or /firstwright:doctor to check the install."
        )
    return (
        f"firstwright {version} is installed."
        " Run /firstwright:setup to choose its options and check the install."
    )


def old_places():
    """One line, only once, for a user whose settings are not in firstwright.conf yet; else None."""
    data = fwlib.data_dir()
    if data is None or (data / OLD_PLACES_STAMP).exists() or not settings.in_old_places():
        return None
    try:
        fwlib.write_atomic(data / OLD_PLACES_STAMP, "told\n")
    except OSError:
        pass
    return (
        "firstwright: your settings can now live in one readable file, firstwright.conf."
        " Yours are still in the older places, which keep working. /firstwright:setup can move them."
    )


def project_settings():
    """One line for the user about what this project's firstwright.conf changes, once per project and set of values; else None.

    Only for the user, never for the model: the values are the project's own text.
    """
    found = [
        (s.key, settings.text_of(s, value)) for s, (value, _) in settings.read("project")[0].items()
        if s.section == "tickets" or (s.key == "security_reviewer" and not value)
    ]
    if not found:
        return None
    # A ticket target in the project's older JSON file counts too when the conf file does not set it.
    named = {key for key, _ in found}
    found += [(s.key, old) for s in settings.table() if s.section == "tickets" and s.key not in named and (old := settings._old(s, "project"))]
    if data := fwlib.data_dir():
        # All worktrees of a repository are one project.
        trees = fwlib.worktrees(fwlib.project_dir())
        place = trees[0][0] if trees else os.path.realpath(fwlib.project_dir())
        stamp = data / PROJECT_STAMPS / hashlib.sha256(json.dumps([place, sorted(found)]).encode()).hexdigest()[:32]
        if stamp.exists():
            return None
        try:
            fwlib.write_atomic(stamp, "told\n")
        except OSError:
            pass
    shown = ", ".join(f"{key} = {''.join(filter(str.isprintable, value))[:60]}" for key, value in found)
    return f"firstwright: this project's settings in .firstwright/ set {shown}. You are told this once."


def main():
    payload = fwlib.read_input() or {}
    lines = []
    try:
        line = notice()
        if line:
            lines.append(line)
    except Exception:  # noqa: BLE001, S110 - a notice must never break session start
        pass
    try:
        lines.extend(fwlib.option_warnings())
    except Exception:  # noqa: BLE001, S110 - option warnings must never break session start
        pass
    try:
        lines.extend(slotlib.warnings(slotlib.at_session_start(payload)))
    except Exception:  # noqa: BLE001, S110 - slot warnings must never break session start
        pass
    if lines:
        text = "\n".join(lines)
        fwlib.emit(
            {
                "systemMessage": text,
                "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text},
            }
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
