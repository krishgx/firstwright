"""SessionStart: inject the user's and the project's policy addenda.

Reads `policy.md` from the user folder (`~/.config/firstwright/`) and then from the
project folder (`.firstwright/`). The project addendum wins over the user addendum,
and both win over the firstwright policy where they conflict.

ADDENDA_CAP bounds the two addenda together. It is well under Claude Code's
10,000-character hook limit, and since SessionStart text is re-injected on every
resume, addenda are meant to be short overrides, not a second policy. Each file is
kept whole or skipped whole (never cut mid-rule); the project file is placed first,
so it is the one kept when both do not fit. Silent when neither file has content.
"""

import fwlib

ADDENDA_CAP = 4_000
FILENAME = "policy.md"


def _read(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def collect():
    """Return (context_text, system_warning) for user + project policy.md addenda."""
    user = _read(fwlib.user_config_dir() / FILENAME)
    project = _read(fwlib.project_folder() / FILENAME)
    if not user and not project:
        return "", ""

    kept, skipped, room = {}, [], ADDENDA_CAP
    for name, body in (("project", project), ("user", user)):
        if not body:
            continue
        if len(body) <= room:
            kept[name] = body
            room -= len(body)
        else:
            skipped.append(
                f"The {name} addendum was skipped: it is {len(body):,} characters and the"
                f" addenda cap is {ADDENDA_CAP:,} for both files together."
            )

    lines = ["# firstwright policy addenda"]
    if kept:
        lines.append(
            "These add to the firstwright policy and win over it where they conflict;"
            " the project addendum wins over the user addendum."
        )
    if "user" in kept:
        lines += ["", "## User addendum", kept["user"]]
    if "project" in kept:
        lines += ["", "## Project addendum", kept["project"]]
    if skipped:
        lines += [""] + skipped
    return "\n".join(lines), ("firstwright: " + " ".join(skipped)) if skipped else ""


def main():
    fwlib.read_input()
    text, warning = collect()
    if not text:
        return 0
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
    if warning:
        out["systemMessage"] = warning
    fwlib.emit(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
