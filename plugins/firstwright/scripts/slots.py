"""SubagentStart: tell a firstwright agent which skills fill its slots, plus its role addenda.

Silent for the main session and for agents firstwright does not own.
"""

import fwlib
import slotlib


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


def build_context(role, installed):
    parts = []
    slots = slotlib.resolve(role, installed)
    if slots:
        lines = ["firstwright skill slots for this agent (load these before starting work):"]
        lines += [slot_line(s) for s in slots]
        lines += [w for s in slots for w in s["warnings"]]
        parts.append("\n".join(lines))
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
