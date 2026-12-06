"""The /firstwright:skills command: list and change the skill slots of each agent.

    skills_cmd.py list [--session ID | --transcript PATH] [--all]
    skills_cmd.py set ROLE SLOT SKILL --scope user|project [--extras a,b] [--session ID]
    skills_cmd.py reset ROLE SLOT --scope user|project

`set` and `reset` write `skills.json` in the user folder (~/.config/firstwright) or the
project folder (.firstwright); the project choice wins per slot.
"""

import argparse
import json
import re
import sys

import fwlib
import slotlib

MAX_CANDIDATES = 12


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


def cmd_list(args):
    installed = slotlib.Installed(find_transcript(args))
    names = installed.names()
    if installed.source == "transcript":
        print("Installed skills: read from this session's skill listing.")
    else:
        print(
            "Installed skills: read from skill folders and installed plugins "
            "(bundled and --plugin-dir skills are not visible here)."
        )
    print(f"Choices: user {slotlib.scope_file('user')}, project {slotlib.scope_file('project')} (project wins).")
    for role, spec in fwlib.load_roles()["roles"].items():
        state = "" if slotlib.role_enabled(role) else " (disabled)"
        slots = slotlib.resolve(role, installed)
        print()
        if not slots:
            print(f"{role}{state}: no slots")
            continue
        print(f"{role}{state}:")
        by_name = {s["name"]: s for s in spec.get("slots", [])}
        for slot in slots:
            print(f"  {slot['slot']}: {slot['skill']} ({describe_source(slot)})")
            if slot["extras"]:
                print(f"    extras: {', '.join(slot['extras'])}")
            cands = candidates(by_name[slot["slot"]], slot["chosen"], installed, names)
            print(f"    candidates: {', '.join(cands)}")
            for warning in slot["warnings"]:
                print(f"    warning: {warning}")
    if args.all:
        print()
        print("All installed skills: " + ", ".join(sorted(names)))
    return 0


def _validate(role, slot):
    roles = fwlib.load_roles()["roles"]
    if role not in roles:
        raise SystemExit(f"Unknown agent '{role}'. Choose one of: {', '.join(roles)}.")
    slot_names = [s["name"] for s in roles[role].get("slots", [])]
    if slot not in slot_names:
        listed = ", ".join(slot_names) if slot_names else "none"
        raise SystemExit(f"Agent '{role}' has no slot '{slot}'. Its slots: {listed}.")


def _save(scope, data):
    path = slotlib.scope_file(scope)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _report_effective(role, slot, installed):
    for resolved in slotlib.resolve(role, installed):
        if resolved["slot"] == slot:
            print(f"Now in effect: {role} {slot} = {resolved['skill']} ({describe_source(resolved)}).")
            for warning in resolved["warnings"]:
                print(f"warning: {warning}")


def cmd_set(args):
    _validate(args.role, args.slot)
    skill = args.skill.strip()
    if not skill or re.search(r"\s", skill):
        raise SystemExit("A skill name must be one word, e.g. 'impeccable:impeccable' or 'builtin'.")
    data = slotlib.load_choices()[args.scope]
    entry = data.setdefault(args.role, {}).setdefault(args.slot, {})
    if not isinstance(entry, dict):
        entry = data[args.role][args.slot] = {}
    entry["skill"] = skill
    if args.extras is not None:
        entry["extras"] = [e.strip() for e in args.extras.split(",") if e.strip()]
    path = _save(args.scope, data)
    print(f"Saved {args.role} {args.slot} = {skill} in {path}.")
    _report_effective(args.role, args.slot, slotlib.Installed(find_transcript(args)))
    return 0


def cmd_reset(args):
    _validate(args.role, args.slot)
    data = slotlib.load_choices()[args.scope]
    role_entry = data.get(args.role)
    if isinstance(role_entry, dict) and args.slot in role_entry:
        del role_entry[args.slot]
        if not role_entry:
            del data[args.role]
        path = _save(args.scope, data)
        print(f"Removed the {args.scope} choice for {args.role} {args.slot} from {path}.")
    else:
        print(f"No {args.scope} choice for {args.role} {args.slot}; nothing changed.")
    _report_effective(args.role, args.slot, slotlib.Installed(find_transcript(args)))
    return 0


def parser():
    top = argparse.ArgumentParser(prog="skills_cmd.py", description="List and change firstwright skill slots.")
    sub = top.add_subparsers(dest="command", required=True)

    def session_args(p):
        p.add_argument("--session", help="Session id, to read this session's skill listing.")
        p.add_argument("--transcript", help="Transcript path (overrides --session).")

    p_list = sub.add_parser("list", help="Show every agent's slots and current choices.")
    session_args(p_list)
    p_list.add_argument("--all", action="store_true", help="Also print every installed skill.")
    p_list.set_defaults(run=cmd_list)

    p_set = sub.add_parser("set", help="Choose the skill for one slot.")
    p_set.add_argument("role")
    p_set.add_argument("slot")
    p_set.add_argument("skill")
    p_set.add_argument("--scope", choices=["user", "project"], required=True)
    p_set.add_argument("--extras", help="Comma-separated extra skills (empty string clears them).")
    session_args(p_set)
    p_set.set_defaults(run=cmd_set)

    p_reset = sub.add_parser("reset", help="Remove a slot choice at one scope.")
    p_reset.add_argument("role")
    p_reset.add_argument("slot")
    p_reset.add_argument("--scope", choices=["user", "project"], required=True)
    session_args(p_reset)
    p_reset.set_defaults(run=cmd_reset)
    return top


def main(argv=None):
    args = parser().parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
