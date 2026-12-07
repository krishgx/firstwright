"""The /firstwright:eject command: copy a firstwright agent to an agents folder under a new name.

    eject.py AGENT NEW_NAME [--user] [--dry-run] [--json]

Copies `agents/AGENT.md` to `.claude/agents/NEW_NAME.md` in the project (default) or
the user's Claude folder (`--user`) with its `name` set to NEW_NAME, then registers the
copy in the matching firstwright folder (`.firstwright/` or `~/.config/firstwright/`):
`roles.json` maps NEW_NAME to the agent's role, `ejected.json` records the source hash
and plugin version for doctor's drift check, and `policy.md` gains one line telling the
orchestrator to use NEW_NAME. Every check runs before any write; an existing agent file
is never overwritten. `--dry-run` lists the planned writes and changes nothing.
"""

import argparse
import hashlib
import json
import re
import sys

import fwlib
import slotlib

EJECTED_FILE = "ejected.json"
POLICY_FILE = "policy.md"
_AGENT = re.compile(r"[A-Za-z0-9_-]+")
_NEW_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_NAME_LINE = re.compile(r"^name:.*$", re.MULTILINE)


class EjectError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    """Reports usage errors as JSON too when --json is on the command line."""

    def error(self, message):
        if "--json" in sys.argv[1:]:
            print(json.dumps({"ok": False, "dry_run": False, "writes": [], "errors": [message]}))
            sys.exit(2)
        super().error(message)


def _load_map(path):
    """A JSON object file as a dict; {} when missing; EjectError when unreadable."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EjectError(f"{path} is not valid JSON ({exc}); fix or remove it first") from exc
    if not isinstance(data, dict):
        raise EjectError(f"{path} is not a JSON object; fix or remove it first")
    return data


def _to_lf(text):
    """The text with CRLF and lone CR line endings turned into LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _rename(text, new_name, source):
    """The agent file text with its frontmatter `name` set to new_name."""
    if not text.startswith("---\n"):
        raise EjectError(f"{source} has no frontmatter")
    end = text.find("\n---", 4)
    if end < 0:
        raise EjectError(f"{source} has an unclosed frontmatter")
    head, count = _NAME_LINE.subn(f"name: {new_name}", text[:end], count=1)
    if count != 1:
        raise EjectError(f"{source} has no name in its frontmatter")
    return head + text[end:]


def _dump(data):
    return json.dumps(data, indent=2, sort_keys=True) + "\n"


def plan(agent, new_name, user):
    """The checked writes for one eject: (role, scope, [(path, action, text)])."""
    agent = agent.removeprefix(fwlib.PLUGIN_PREFIX)
    if not _AGENT.fullmatch(agent):
        raise EjectError(f"'{agent}' is not a valid agent name")
    roles = fwlib.load_roles()["roles"]
    source = fwlib.plugin_root() / "agents" / f"{agent}.md"
    if agent not in roles or not source.is_file():
        raise EjectError(f"no firstwright agent '{agent}'; choose one of: {', '.join(sorted(roles))}")
    if new_name.startswith(fwlib.PLUGIN_PREFIX):
        raise EjectError(f"the new name must not start with '{fwlib.PLUGIN_PREFIX}'")
    if not _NEW_NAME.fullmatch(new_name):
        raise EjectError(
            f"'{new_name}' is not a valid agent name: use letters, digits, '-' and '_' "
            "(up to 64, starting with a letter or digit)"
        )

    if user:
        scope, agents_dir, config = "user", slotlib.claude_config_dir() / "agents", fwlib.user_config_dir()
    else:
        scope, agents_dir, config = "project", fwlib.project_dir() / ".claude" / "agents", fwlib.project_folder()
    target = agents_dir / f"{new_name}.md"
    if target.exists() or target.is_symlink():
        raise EjectError(f"{target} already exists; choose another name or remove it first")

    role_path = config / fwlib.ROLE_MAP_FILE
    role_map = _load_map(role_path)
    if role_map.get(new_name, agent) != agent:
        raise EjectError(
            f"{role_path} already maps '{new_name}' to '{role_map[new_name]}'; choose another name"
        )
    ejected_path = config / EJECTED_FILE
    ejected = _load_map(ejected_path)

    raw = source.read_bytes()
    manifest = _load_map(fwlib.plugin_root() / ".claude-plugin" / "plugin.json")
    role_map[new_name] = agent
    ejected[new_name] = {
        "agent": agent,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "plugin_version": manifest.get("version"),
        "path": str(target),
    }

    policy_path = config / POLICY_FILE
    try:
        policy = policy_path.read_text(encoding="utf-8") if policy_path.exists() else ""
    except (OSError, UnicodeDecodeError) as exc:
        raise EjectError(f"cannot read {policy_path} ({exc})") from exc
    line = (
        f"- Use the agent `{new_name}` instead of `{fwlib.PLUGIN_PREFIX}{agent}`: "
        f"it is an ejected copy with the same role ({agent}).\n"
    )
    writes = [
        (target, "create", _rename(_to_lf(raw.decode("utf-8")), new_name, source)),
        (role_path, "update" if role_path.exists() else "create", _dump(role_map)),
        (ejected_path, "update" if ejected_path.exists() else "create", _dump(ejected)),
    ]
    if line not in policy:
        sep = "\n" if policy and not policy.endswith("\n") else ""
        writes.append((policy_path, "append" if policy else "create", policy + sep + line))
    return agent, scope, writes


def apply(writes):
    """Register the copy first, then create the agent file exclusively (never overwriting).

    Registering first means a failure part-way never leaves an agent file the guard
    does not cover; a role map entry alone can only add restrictions.
    """
    (target, _, text), rest = writes[0], writes[1:]
    for path, _, content in rest:
        fwlib.write_atomic(path, content)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except FileExistsError as exc:
        raise EjectError(f"{target} already exists; choose another name or remove it first") from exc


def main(argv=None):
    parser = Parser(prog="eject.py", description="Copy a firstwright agent under a new name.")
    parser.add_argument("agent", help="firstwright agent to copy, e.g. fullstack-developer")
    parser.add_argument("new_name", help="name of the copy")
    parser.add_argument("--user", action="store_true", help="eject to ~/.claude/agents")
    parser.add_argument("--dry-run", action="store_true", help="list the writes, change nothing")
    parser.add_argument("--json", action="store_true", help="print a JSON result")
    args = parser.parse_args(argv)

    result = {"ok": False, "dry_run": args.dry_run, "agent": None, "new_name": args.new_name,
              "role": None, "scope": "user" if args.user else "project", "writes": [], "errors": []}
    try:
        agent, scope, writes = plan(args.agent, args.new_name, args.user)
        result.update(agent=agent, role=agent, scope=scope,
                      writes=[{"path": str(p), "action": a} for p, a, _ in writes])
        if not args.dry_run:
            apply(writes)
        result["ok"] = True
    except (EjectError, OSError) as exc:
        result["errors"].append(str(exc))

    if args.json:
        print(json.dumps(result))
    elif not result["ok"]:
        print(f"eject failed: {result['errors'][0]}", file=sys.stderr)
    else:
        verb = "Would write" if args.dry_run else "Wrote"
        for w in result["writes"]:
            print(f"{verb} ({w['action']}): {w['path']}")
        if not args.dry_run:
            print(f"Ejected {fwlib.PLUGIN_PREFIX}{agent} as '{args.new_name}' ({scope}); "
                  "it keeps the guard, skill slots and addenda of its role.")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
