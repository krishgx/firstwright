"""The /firstwright:skills command: list and change the skill slots of each agent.

    skills_cmd.py list [--session ID | --transcript PATH] [--all] [--json]
    skills_cmd.py set ROLE SLOT SKILL --scope user|project [--extras a,b] [--session ID] [--json]
    skills_cmd.py reset ROLE SLOT --scope user|project [--json]

`set` and `reset` write [skills] in `firstwright.conf`, in the user folder (~/.config/firstwright)
or the project folder (.firstwright); the project choice wins per slot.
With `--json` every command prints one JSON object with `ok`; failures print
`{"ok": false, "errors": [...]}` and exit non-zero.
"""

import argparse
import json
import re
import sys

import fwlib
import settings
import slotlib

MAX_CANDIDATES = 12


class CommandError(Exception):
    pass


def find_transcript(args):
    if args.transcript:
        return args.transcript
    session = args.session or ""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", session):
        return None
    matches = sorted((slotlib.claude_config_dir() / "projects").glob(f"*/{session}.jsonl"))
    return str(matches[0]) if matches else None


def candidates(slot, current, installed, names):
    words = [w for w in re.split(r"[^a-z0-9]+", slot["name"].lower()) if len(w) >= 4]
    found = {n for n in names if any(w in n.rpartition(":")[2].lower() for w in words)}
    for name in (slot["default"], slot.get("fallback"), current):
        if name and name != slotlib.BUILTIN and installed.status(name) is True:
            found.add(name)
    return sorted(found)[:MAX_CANDIDATES] + [slotlib.BUILTIN]


def describe_source(slot):
    if slot["skill"] == slot["chosen"]:
        return slot["chosen_source"]
    return (
        f"{slot['source']}; {slot['chosen_source']} choice '{slot['chosen']}' is not installed"
    )


def listing(args):
    """Every agent's resolved slots, as data (shared by the text and JSON output)."""
    installed = slotlib.Installed(find_transcript(args))
    names = installed.names()
    agents = []
    for role, spec in fwlib.load_roles()["roles"].items():
        by_name = {s["name"]: s for s in spec.get("slots", [])}
        slots = []
        for slot in slotlib.resolve(role, installed):
            slots.append(
                {
                    **slot,
                    "describe": describe_source(slot),
                    "candidates": candidates(by_name[slot["slot"]], slot["chosen"], installed, names),
                }
            )
        agents.append({"role": role, "enabled": slotlib.role_enabled(role), "slots": slots})
    data = {
        "ok": True,
        "installed_source": installed.source,
        "files": {scope: str(settings.path_for(scope)) for scope in ("user", "project")},
        "agents": agents,
    }
    if args.all:
        data["all_installed"] = sorted(names)
    return data


def cmd_list(args):
    data = listing(args)
    if args.json:
        print(json.dumps(data))
        return 0
    if data["installed_source"] == "transcript":
        print("Installed skills: read from this session's skill listing.")
    else:
        print(
            "Installed skills: read from skill folders and installed plugins "
            "(bundled and --plugin-dir skills are not visible here)."
        )
    print(f"Choices: user {data['files']['user']}, project {data['files']['project']} (project wins).")
    for agent in data["agents"]:
        role, state = agent["role"], "" if agent["enabled"] else " (disabled)"
        print()
        if not agent["slots"]:
            print(f"{role}{state}: no slots")
            continue
        print(f"{role}{state}:")
        for slot in agent["slots"]:
            print(f"  {slot['slot']}: {slot['skill']} ({slot['describe']})")
            if slot["extras"]:
                print(f"    extras: {', '.join(slot['extras'])}")
            print(f"    candidates: {', '.join(slot['candidates'])}")
            for warning in slot["warnings"]:
                print(f"    warning: {warning}")
    if args.all:
        print()
        print("All installed skills: " + ", ".join(data["all_installed"]))
    return 0


def _validate(role, slot):
    roles = fwlib.load_roles()["roles"]
    if role not in roles:
        raise CommandError(f"Unknown agent '{role}'. Choose one of: {', '.join(roles)}.")
    slot_names = [s["name"] for s in roles[role].get("slots", [])]
    if slot not in slot_names:
        listed = ", ".join(slot_names) if slot_names else "none"
        raise CommandError(f"Agent '{role}' has no slot '{slot}'. Its slots: {listed}.")


def _save(args, choice):
    """Save the slot's choice, or unset it with None; True when that changed anything."""
    setting = settings.find(slotlib.SKILLS_FILE, args.role, args.slot)
    try:
        return settings.save(args.scope, setting, settings.text_of(setting, choice) if choice else "")
    except (OSError, ValueError) as exc:
        raise CommandError(str(exc)) from None


def _effective(role, slot, args):
    for resolved in slotlib.resolve(role, slotlib.Installed(find_transcript(args))):
        if resolved["slot"] == slot:
            return {**resolved, "describe": describe_source(resolved)}
    return None


def _finish(args, result, message):
    """Print a set/reset result as JSON, or as the message plus the slot now in effect."""
    effective = _effective(args.role, args.slot, args)
    if args.json:
        print(json.dumps({"ok": True, **result, "effective": effective}))
        return 0
    print(message)
    if effective:
        print(f"Now in effect: {args.role} {args.slot} = {effective['skill']} ({effective['describe']}).")
        for warning in effective["warnings"]:
            print(f"warning: {warning}")
    return 0


def cmd_set(args):
    _validate(args.role, args.slot)
    skill = args.skill.strip()
    left_out = []
    if args.extras is None:  # keep the ones that count now, because the saved line says everything
        extras, source = slotlib.extras_for(slotlib.load_choices(), args.role, args.slot, args.scope)
        if args.scope == "project" and source == "user":  # a team may share the project's file
            left_out, (extras, _) = extras, slotlib.extras_for({}, args.role, args.slot)
    else:
        extras = [e.strip() for e in args.extras.split(",") if e.strip()]
    if not skill or any(re.search(r"[\s,]", name) for name in (skill, *extras)):
        raise CommandError("A skill name must be one word, e.g. 'impeccable:impeccable' or 'builtin'.")
    path = settings.path_for(args.scope)
    _save(args, {"skill": skill, "extras": extras})
    result = {"action": "set", "role": args.role, "slot": args.slot, "scope": args.scope,
              "skill": skill, "path": str(path), "changed": True, "left_out": left_out}
    note = f" Your own extra skills ({', '.join(left_out)}) do not count for it in this project; --extras adds them." if left_out else ""
    return _finish(args, result, f"Saved {args.role} {args.slot} = {skill} in {path}.{note}")


def cmd_reset(args):
    _validate(args.role, args.slot)
    path = settings.path_for(args.scope)
    changed = _save(args, None)
    if changed:
        message = f"Removed the {args.scope} choice for {args.role} {args.slot} from {path}."
    else:
        message = f"No {args.scope} choice for {args.role} {args.slot}; nothing changed."
    result = {"action": "reset", "role": args.role, "slot": args.slot, "scope": args.scope,
              "path": str(path), "changed": changed}
    return _finish(args, result, message)


class Parser(argparse.ArgumentParser):
    """Reports usage errors as JSON too when --json is among the arguments."""

    json_mode = False

    def error(self, message):
        if Parser.json_mode:
            print(json.dumps({"ok": False, "errors": [message]}))
            sys.exit(2)
        super().error(message)


def parser():
    top = Parser(prog="skills_cmd.py", description="List and change firstwright skill slots.")
    sub = top.add_subparsers(dest="command", required=True, parser_class=Parser)

    def common_args(p):
        p.add_argument("--session", help="Session id, to read this session's skill listing.")
        p.add_argument("--transcript", help="Transcript path (overrides --session).")
        p.add_argument("--json", action="store_true", help="Print one JSON object instead of text.")

    p_list = sub.add_parser("list", help="Show every agent's slots and current choices.")
    common_args(p_list)
    p_list.add_argument("--all", action="store_true", help="Also print every installed skill.")
    p_list.set_defaults(run=cmd_list)

    p_set = sub.add_parser("set", help="Choose the skill for one slot.")
    p_set.add_argument("role")
    p_set.add_argument("slot")
    p_set.add_argument("skill")
    p_set.add_argument("--scope", choices=["user", "project"], required=True)
    p_set.add_argument("--extras", help="Comma-separated extra skills (empty string clears them).")
    common_args(p_set)
    p_set.set_defaults(run=cmd_set)

    p_reset = sub.add_parser("reset", help="Remove a slot choice at one scope.")
    p_reset.add_argument("role")
    p_reset.add_argument("slot")
    p_reset.add_argument("--scope", choices=["user", "project"], required=True)
    common_args(p_reset)
    p_reset.set_defaults(run=cmd_reset)
    return top


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    Parser.json_mode = "--json" in argv
    args = parser().parse_args(argv)
    try:
        return args.run(args)
    except CommandError as exc:
        if args.json:
            print(json.dumps({"ok": False, "errors": [str(exc)]}))
            return 1
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    sys.exit(main())
