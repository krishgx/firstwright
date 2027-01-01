"""SubagentStart: tell a firstwright agent its skill slots, test settings, project memory, taste, and role addenda.

Silent for the main session and for agents firstwright does not own.
"""

import full_run
import fwlib
import settings
import slotlib
import testing


def slot_line(slot):
    name = slot["slot"]
    if slot["skill"] == slotlib.BUILTIN:
        line = f"- {name}: no skill; follow the guidance in your own agent file."
    else:
        line = (
            f"- {name}: load the `{slot['skill']}` skill first "
            f"(if it is not available, follow the guidance in your own agent file)."
        )
    if slot["extras"]:
        line += " Also load: " + ", ".join(f"`{e}`" for e in slot["extras"]) + "."
    return line


def build_context(role, installed=None):
    """The start context of a role. Without `installed` the slots are left out: they name Claude Code's skills."""
    parts = []
    slots = slotlib.resolve(role, installed) if installed else []
    if slots:
        lines = ["firstwright skill slots for this agent (load these before starting work):"]
        lines += [slot_line(s) for s in slots]
        lines += [w for s in slots for w in s["warnings"]]
        parts.append("\n".join(lines))
    if role in testing.ROLES:
        facts, facts_warns = fwlib.collect_test_facts()
        parts += [testing.for_helper(role, settings.test_settings()), *filter(None, [facts, testing.last_runs(full_run.times(fwlib.project_dir())), *facts_warns])]
        if role == "test-automator" and not facts and not facts_warns:
            parts.append("This project has no `.firstwright/testing.md` yet. Propose one in your report, as your testing skill says.")
    project_text, project_warns = fwlib.collect_project_memory()
    if project_text:
        parts.append(project_text)
    if project_warns:
        parts.append("\n".join(project_warns))
    taste_text, taste_warns = fwlib.collect_taste()
    if taste_text:
        parts.append(taste_text)
    if taste_warns:
        parts.append("\n".join(taste_warns))
    for scope, text in slotlib.role_addenda(role):
        parts.append(f"{scope.capitalize()} addendum for {role}:\n{text}")
    return "\n\n".join(parts)


def main():
    try:
        payload = fwlib.read_input()
        role = fwlib.role_for(payload)
        if not role:
            return 0
        installed = slotlib.Installed(payload.get("transcript_path"))
        text = build_context(role["name"], installed)
        if text:
            fwlib.emit_context("SubagentStart", text)
    except Exception:  # noqa: BLE001, S110 - never crash SubagentStart
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
