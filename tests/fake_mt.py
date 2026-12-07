"""A fake `mt` (mintask CLI 0.1.0) for tests: records every call and replies like mt --json.

State lives in the JSON file named by FAKE_MT_STATE; each call is appended as one
JSON line to FAKE_MT_LOG (`{"argv": [...], "import": <parsed file or null>}`).
FAKE_MT_FAIL set to any value makes every call fail the way a logged-out mt does.
"""

import json
import os
import re
import sys
from pathlib import Path

STATE = Path(os.environ["FAKE_MT_STATE"])
LOG = Path(os.environ["FAKE_MT_LOG"])
CLEARED = ("in_review", "done")
STATUSES = ("backlog", "todo", "in_progress", "in_review", "done")


def fail(message):
    sys.stderr.write(f"mt: {message}\n")
    sys.exit(1)


def load():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"projects": {}}


def save(state):
    STATE.write_text(json.dumps(state))


def project(state, key):
    return state["projects"].setdefault(key, {"next": 1, "tickets": []})


def find(state, ident):
    match = re.match(r"^([A-Z][A-Z0-9]*)(?::(.+)|-(\d+))$", ident)
    if not match:
        fail(f"invalid ticket id {ident}")
    key, ref, number = match.groups()
    for t in project(state, key)["tickets"]:
        if (ref is not None and t["ref"] == ref) or (number and t["number"] == int(number)):
            return key, t
    fail(f"ticket {ident} not found")


def by_ref(state, key, ref):
    return next((t for t in project(state, key)["tickets"] if t["ref"] == ref), None)


def dto(state, key, t):
    def key_of(ref):
        other = by_ref(state, key, ref)
        return f"{key}-{other['number']}" if other else None

    return {
        "id": f"uuid-{t['number']}",
        "key": f"{key}-{t['number']}",
        "project": key,
        "number": t["number"],
        "ref": t["ref"],
        "kind": t["kind"],
        "title": t["title"],
        "body": t["body"],
        "status": t["status"],
        "priority": t["priority"],
        "due_date": t["due_date"],
        "milestone": t["milestone"],
        "parent": key_of(t["parent"]) if t["parent"] else None,
        "blocked_by": [key_of(ref) for ref in t["blocked_by"]],
        "brief_path": t["brief_path"],
        "pr_url": t["pr_url"],
        "model": None,
        "sort_order": t["sort_order"],
        "created_at": "2026-12-01T09:00:00.000Z",
        "note_count": len(t["notes"]),
    }


def cmd_import(state, args):
    path = args[0]
    plan = json.loads(Path(path).read_text())
    dry = "--dry-run" in args
    key = plan.get("project")
    if not key:
        fail("project is required")
    results = []
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    for raw in plan["tickets"]:
        existing = by_ref(state, key, raw["ref"])
        action = "updated" if existing else "created"
        counts[action] += 1
        number = existing["number"] if existing else None
        if not dry:
            p = project(state, key)
            row = existing or {"number": p["next"], "notes": [], "pr_url": None}
            if not existing:
                p["next"] += 1
                p["tickets"].append(row)
            row.update(
                ref=raw["ref"],
                kind=raw.get("kind") or "task",
                title=raw["title"],
                body=raw.get("body") or "",
                status=raw.get("status") or "backlog",
                priority=raw.get("priority"),
                due_date=raw.get("due_date"),
                milestone=raw.get("milestone"),
                parent=raw.get("parent"),
                blocked_by=raw.get("blocked_by") or [],
                brief_path=raw.get("brief_path"),
                sort_order=raw.get("sort_order"),
            )
            number = row["number"]
        results.append({"ref": raw["ref"], "key": f"{key}-{number}" if number else None, "action": action})
    if not dry:
        save(state)
    return {"dry_run": dry, **counts, "results": results}


def option(args, name):
    return args[args.index(name) + 1] if name in args else None


def cmd_ready(state, args):
    key = option(args, "--project")
    if not key:
        fail("--project is required")
    milestone = option(args, "--milestone")
    out = []
    for t in project(state, key)["tickets"]:
        if t["kind"] == "milestone" or t["status"] != "todo":
            continue
        if milestone and t["milestone"] != milestone:
            continue
        if all(by_ref(state, key, ref)["status"] in CLEARED for ref in t["blocked_by"]):
            out.append(dto(state, key, t))
    return {"tickets": out}


def cmd_list(state, args):
    key = option(args, "--project")
    return {"tickets": [dto(state, key, t) for t in project(state, key)["tickets"]]}


def cmd_show(state, args):
    key, t = find(state, args[0])
    parent = by_ref(state, key, t["parent"]) if t["parent"] else None
    return {
        "ticket": dto(state, key, t),
        "parent": dto(state, key, parent) if parent else None,
        "blockers": [dto(state, key, by_ref(state, key, ref)) for ref in t["blocked_by"]],
        "blocks": [],
        "children": [],
        "notes": t["notes"],
    }


def cmd_move(state, args):
    key, t = find(state, args[0])
    if args[1] not in STATUSES:
        fail(f"unknown status {args[1]}")
    t["status"] = args[1]
    save(state)
    return {"ticket": dto(state, key, t)}


def cmd_note(state, args):
    _, t = find(state, args[0])
    note = {
        "id": f"n{len(t['notes']) + 1}",
        "author": "cli-agent",
        "text": args[1],
        "model": None,
        "created_at": f"2026-12-0{len(t['notes']) + 2}T10:00:00.000Z",
    }
    t["notes"].append(note)
    save(state)
    return {"note": note}


def cmd_link(state, args):
    key, t = find(state, args[0])
    t["pr_url"] = option(args, "--pr")
    save(state)
    return {"ticket": dto(state, key, t)}


COMMANDS = {
    "import": cmd_import,
    "ready": cmd_ready,
    "list": cmd_list,
    "show": cmd_show,
    "move": cmd_move,
    "note": cmd_note,
    "link": cmd_link,
}


def main():
    argv = sys.argv[1:]
    record = {"argv": argv, "import": None}
    if argv and argv[0] == "import":
        try:
            record["import"] = json.loads(Path(argv[1]).read_text())
        except (OSError, ValueError, IndexError):
            pass
    with LOG.open("a") as handle:
        handle.write(json.dumps(record) + "\n")
    if os.environ.get("FAKE_MT_FAIL"):
        fail("no API key for https://mintask.example (run mt login --server https://mintask.example, or set MINTASK_API_KEY)")
    end = argv.index("--") if "--" in argv else len(argv)  # like mt: after `--`, only positionals
    if "--json" not in argv[:end]:
        fail("the fake only speaks --json")
    args = [a for a in argv[1:end] if a != "--json"] + argv[end + 1:]
    state = load()
    print(json.dumps(COMMANDS[argv[0]](state, args), indent=2))


if __name__ == "__main__":
    main()
