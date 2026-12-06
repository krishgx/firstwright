"""SessionStart: a one-time notice after install or upgrade, plus invalid-option and
missing-skill warnings.

The notice shows once per plugin version: the version last seen is kept in the plugin
data folder (`version.stamp`) and compared with plugin.json. Skill-slot warnings come
from slotlib and show one line each. Silent when there is nothing to say.
"""

import json

import fwlib
import slotlib

STAMP = "version.stamp"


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
        lines.extend(slotlib.warnings(slotlib.Installed(payload.get("transcript_path"))))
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
