"""SessionStart: inject the assembled firstwright policy on every source.

The policy is `policy/core.md` (tool-neutral) plus `policy/claude.md` (Claude Code
appendix). Placeholders and option-gated lines are filled from roles.json and the
plugin options:

- `{{role_names}}`, `{{roles}}`: the active roles; a role whose `optional` option is off is dropped.
- `{{tracker}}`: one line naming the active ticket tracker. A tracker other than `none`
  is found through its add-on skill `firstwright-<tracker>:tracker` (ADR 0001); when the
  slot check's sources positively rule that skill out, a one-line warning precedes the
  `none` line and is also shown to the user. If they cannot rule it out, the option is trusted.
- A line starting with `{if <option>}` is kept (without the prefix) only when that option is on.

If the assembled text would pass HOOK_LIMIT characters, a short warning is injected
instead, so Claude Code never truncates the policy silently.
"""

import re

import fleet
import fwlib
import portable
import slotlib

HOOK_LIMIT = 9_500
PARTS = ("core.md", "claude.md")
_CONDITION = re.compile(r"^\{if (\w+)\}")

NONE_LINE = (
    "Tickets: no tracker is set, so `firstwright:make-tickets` writes one Markdown file"
    " per milestone in `.firstwright/tickets/` and lists the ready frontier."
)

ADVISORY_TRACKER_LINE = (
    "Tickets: `make-tickets` writes one Markdown file per milestone in"
    " `.firstwright/tickets/` and lists the ready frontier."
)

# Changes to core.md for every tool but Claude Code: no script is named, because it may not be there.
_NO_SCRIPTS = (
    (
        ("Bootstrap created worktrees with `worktree_setup.py` (copies `.worktreeinclude` and runs"
        " configured `worktree_setup`)."),
        ("In a new worktree, first copy in the files that `.worktreeinclude` lists, then run the"
        " `worktree_setup` command from the config, if set."),
    ),
    (
        "Run `check_port.py` (`127.0.0.1` + `::1`) before servers or port tests;",
        "Check that the port is free on `127.0.0.1` and `::1` before servers or port tests;",
    ),
)
# And for tools without firstwright's hooks: nothing enforces the limits or loads the notes.
_NO_HOOKS = (
    ("guard enforces role limits.", "keep each one within its limits in the table below."),
    (
        "both auto-load into orchestrator and subagents.",
        "read both at session start, and give each subagent what it needs from them.",
    ),
)

ADVISORY_SUPPORT = (
    "Support level: **Advisory** (instructions and skills only; no runtime role guard unless paired"
    " with a Full adapter such as Claude Code, Codex, or Antigravity)."
)

ADVISORY_APPENDIX = """## Advisory mode (portable)

| Role | Does | Edits | Turn cap |
|---|---|---|---|
{{advisory_roles}}

- Structured decisions (approvals, PR merge, `worktrees: ask`, retro, `taste.md`): present 2 to 4 numbered options in plain text (recommended first) and wait for the user's choice.
- Workflow skills live in `.agents/skills/` (installable across tools with `npx skills add krishgx/firstwright`).
- {{support}}"""


def tracker_skill(tracker):
    return f"firstwright-{tracker}:tracker"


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
    """The table rows. An active fleet preset has its own section at session start, which tells the models."""
    preset, session_model = fleet.load().preset, fwlib.option("model") == "session"
    rows = []
    for key, role in roles:
        label, does, edits, cap = text.get(key, [key, "", "", ""])
        model = "" if preset else " (session model)" if session_model else f" ({role['model']})"
        rows.append(f"| {label} | `{role['agent']}`{model} | {does} | {edits} | {cap} |")
    return "\n".join(rows)


def _join_names(names):
    return names[0] if len(names) < 2 else ", ".join(names[:-1]) + " and " + names[-1]


def tracker_warning(installed):
    """One line when the chosen tracker's add-on skill is positively missing, else None."""
    tracker = fwlib.option("tracker")
    skill = tracker_skill(tracker)
    if tracker == "none" or installed.status(skill) is not False:
        return None
    return (
        f"Tracker warning: the tracker option is `{tracker}` but its add-on skill `{skill}`"
        " is not installed, so tickets fall back to `none`."
    )


def _tracker_text(installed):
    tracker = fwlib.option("tracker")
    if tracker == "none":
        return NONE_LINE
    warning = tracker_warning(installed)
    if warning:
        return f"{warning}\n- {NONE_LINE}"
    return (
        f"Tickets: tracked in {tracker}; `firstwright:make-tickets` loads the"
        f" `{tracker_skill(tracker)}` skill for its commands."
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


def assemble(installed=None):
    """The full policy text for the current options.

    `installed` is a slotlib.Installed; by default the static sources are used.
    """
    installed = slotlib.Installed() if installed is None else installed
    roles = active_roles()
    text = _role_text()
    raw = "\n\n".join(
        (_policy_dir() / part).read_text(encoding="utf-8").strip() for part in PARTS
    )
    return (
        _apply_conditions(raw)
        .replace("{{role_names}}", _join_names([text.get(k, [k])[0] for k, _ in roles]))
        .replace("{{roles}}", _role_table(roles, text))
        .replace("{{tracker}}", _tracker_text(installed))
    )


def _advisory_role_table(roles, text):
    rows = []
    for key, _role in roles:
        label, does, edits, cap = text.get(key, [key, "", "", ""])
        rows.append(f"| {label} | {does} | {edits} | {cap} |")
    return "\n".join(rows)


def assemble_advisory(guarded_support=""):
    """Tool-neutral policy with numbered-list prompt fallback; the default is the text of AGENTS.md.

    guarded_support is the "Support level" line of a tool whose hooks run the guard.
    """
    roles = list(fwlib.load_roles()["roles"].items())
    text = _role_text()
    core = (_policy_dir() / "core.md").read_text(encoding="utf-8").strip()
    lines = []
    for line in core.splitlines():
        match = _CONDITION.match(line)
        lines.append(line[match.end():] if match else line)
    core = portable.replace_each("\n".join(lines), _NO_SCRIPTS if guarded_support else _NO_SCRIPTS + _NO_HOOKS)
    body = f"{core}\n\n{ADVISORY_APPENDIX}"
    return (
        body.replace("{{support}}", guarded_support or ADVISORY_SUPPORT)
        .replace("{{role_names}}", _join_names([text.get(k, [k])[0] for k, _ in roles]))
        .replace("{{tracker}}", ADVISORY_TRACKER_LINE)
        .replace("{{advisory_roles}}", _advisory_role_table(roles, text))
    ) + "\n"


def _warn(message):
    fwlib.emit(
        {
            "systemMessage": message,
            "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": message},
        }
    )


def main():
    payload = fwlib.read_input() or {}
    try:
        installed = slotlib.at_session_start(payload)
        policy = assemble(installed)
        warning = tracker_warning(installed)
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
    if warning:
        fwlib.emit(
            {
                "systemMessage": f"firstwright: {warning}",
                "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": policy},
            }
        )
        return 0
    fwlib.emit_context("SessionStart", policy)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
