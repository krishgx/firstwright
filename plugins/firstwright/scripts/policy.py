"""SessionStart: inject the assembled firstwright policy on every source.

The policy is `policy/core.md` (tool-neutral) plus `policy/claude.md` (Claude Code
appendix). Placeholders and option-gated lines are filled from roles.json and the
plugin options:

- `{{role_names}}`, `{{roles}}`: the active roles; a role whose `optional` option is off is dropped.
- `{{tracker}}`: one line naming the active ticket tracker.
- A line starting with `{if <option>}` is kept (without the prefix) only when that option is on.

If the assembled text would pass HOOK_LIMIT characters, a short warning is injected
instead, so Claude Code never truncates the policy silently.
"""

import re

import fwlib

HOOK_LIMIT = 9_500
PARTS = ("core.md", "claude.md")
_CONDITION = re.compile(r"^\{if (\w+)\}")

TRACKER_LINES = {
    "none": (
        "Tickets: no tracker is set, so `firstwright:make-tickets` writes one Markdown file"
        " per milestone in `.firstwright/tickets/` and lists the ready frontier."
    ),
}


def _policy_dir():
    return fwlib.plugin_root() / "policy"


def _role_text():
    """Row text per role key from policy/roles.md: (short name, does, edits, turn cap)."""
    rows = {}
    for line in (_policy_dir() / "roles.md").read_text(encoding="utf-8").splitlines():
        if not line.startswith("- "):
            continue
        cells = [cell.strip() for cell in line[2:].split("|")]
        if len(cells) == 5:
            rows[cells[0]] = cells[1:]
    return rows


def active_roles():
    """(key, role) pairs from roles.json, minus optional roles whose option is off."""
    return [
        (key, role)
        for key, role in fwlib.load_roles()["roles"].items()
        if not role.get("optional") or fwlib.option(role["optional"])
    ]


def _role_table(roles, text):
    session_model = fwlib.option("model") == "session"
    rows = []
    for key, role in roles:
        label, does, edits, cap = text.get(key, [key, "", "", ""])
        model = "session model" if session_model else role["model"]
        rows.append(f"| {label} | `{role['agent']}` ({model}) | {does} | {edits} | {cap} |")
    return "\n".join(rows)


def _join_names(names):
    return names[0] if len(names) < 2 else ", ".join(names[:-1]) + " and " + names[-1]


def _tracker_line():
    tracker = fwlib.option("tracker")
    return TRACKER_LINES.get(
        tracker, f"Tickets: tracked in {tracker} through `firstwright:make-tickets`."
    )


def _apply_conditions(text):
    kept = []
    for line in text.splitlines():
        match = _CONDITION.match(line)
        if match:
            if not fwlib.option(match.group(1)):
                continue
            kept.append(line[match.end():])
        else:
            kept.append(line)
    return "\n".join(kept)


def assemble():
    """The full policy text for the current options."""
    roles = active_roles()
    text = _role_text()
    raw = "\n\n".join(
        (_policy_dir() / part).read_text(encoding="utf-8").strip() for part in PARTS
    )
    return (
        _apply_conditions(raw)
        .replace("{{role_names}}", _join_names([text.get(k, [k])[0] for k, _ in roles]))
        .replace("{{roles}}", _role_table(roles, text))
        .replace("{{tracker}}", _tracker_line())
    )


def _warn(message):
    fwlib.emit(
        {
            "systemMessage": message,
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": message},
        }
    )


def main():
    fwlib.read_input()
    try:
        policy = assemble()
    except Exception as exc:  # noqa: BLE001 - a broken install must not crash session start
        _warn(f"firstwright: the orchestration policy was not loaded ({exc}). Run /firstwright:doctor.")
        return 0
    if len(policy) > HOOK_LIMIT:
        _warn(
            f"firstwright: the orchestration policy was not loaded because it is {len(policy):,}"
            f" characters, over the {HOOK_LIMIT:,}-character hook limit, and would be cut off."
            " Run /firstwright:doctor."
        )
        return 0
    fwlib.emit_context("SessionStart", policy)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
