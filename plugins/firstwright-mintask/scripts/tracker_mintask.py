"""The mintask ticket tracker: the firstwright tracker contract on a mintask board.

Every operation runs the mintask CLI with --json and maps its replies back to the
contract's ticket shape (refs, not mintask keys; notes as dated strings). A ticket
made on the board has no ref, so its board key (like FW-96) stands in for one. The
project key is `mintask_project` under `[tickets]` in firstwright.conf, where the
project's `.firstwright/` wins over the user's `~/.config/firstwright/` (or
`$XDG_CONFIG_HOME/firstwright/`). In each folder the older `mintask.project` in
config.json counts when the conf file does not set the key.

Usage:
  tracker_mintask.py create [FILE|-] [--dry-run] [--json]
  tracker_mintask.py ready [--milestone M] [--json]
  tracker_mintask.py backlog [--milestone M] [--json]
  tracker_mintask.py move REF STATUS [--json]
  tracker_mintask.py note REF TEXT [--json]
  tracker_mintask.py link-pr REF URL [--json]
  tracker_mintask.py show REF [--json]
  tracker_mintask.py project
  tracker_mintask.py set-project KEY
"""

import argparse
import codecs
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import conffile

STATUSES = ("backlog", "todo", "in_progress", "in_review", "done")
FIELDS = (
    "ref",
    "kind",
    "title",
    "milestone",
    "parent",
    "sort_order",
    "status",
    "priority",
    "due_date",
    "brief_path",
    "blocked_by",
    "body",
    "pr_url",
)
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")  # always fullmatch
PROJECT_KEY = re.compile(r"[A-Z]{2,6}")  # mintask: 2 to 6 letters; always fullmatch
CONF_FILE = "firstwright.conf"
CONF_KEY = ("tickets", "mintask_project")
CONF_HEAD = f"# firstwright settings for this project. They win over your own ~/.config/firstwright/{CONF_FILE}.\n"
OLD_FILE = "config.json"  # the older place: {"mintask": {"project": KEY}}
MT_TIMEOUT = 120


class TrackerError(Exception):
    pass


def natural_key(text):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", str(text))]


# --- config (same files and precedence as the core plugin's settings.py) -----


def project_folder():
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    return (Path(env) if env else Path.cwd()) / ".firstwright"


def user_config_dir():
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "firstwright"


def read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def configured():
    """The first project key that is set, or None. A file that cannot be read sets nothing."""
    section, key = CONF_KEY
    for folder in (project_folder(), user_config_dir()):
        entry = conffile.read(folder / CONF_FILE)[0].get(section, {}).get(key)
        old = read_json(folder / OLD_FILE).get("mintask")
        for value in (entry and entry.value, old.get("project") if isinstance(old, dict) else None):
            if isinstance(value, str) and value.strip():
                return value
    return None


def save_configured(value):
    """Save the key in the project's conf file, drop the older copy of it, and return the conf file's path."""
    path, old_path = project_folder() / CONF_FILE, project_folder() / OLD_FILE
    try:
        text = old_path.read_text(encoding="utf-8") if old_path.exists() else ""
        data = json.loads(text) if text.strip() else {}
    except (OSError, ValueError) as err:
        raise TrackerError(f"{old_path} is not readable JSON ({err}); fix it by hand first") from None
    if not isinstance(data, dict):
        raise TrackerError(f"{old_path} does not hold a JSON object; fix it by hand first")
    old = data.get("mintask")
    try:
        conffile.refuse_outside(project_folder().parent, path, old_path)
        conffile.save(path, {CONF_KEY: value}, CONF_HEAD)
        if isinstance(old, dict) and "project" in old:
            del old["project"]
            if not old:
                del data["mintask"]
            if data:
                conffile.write_atomic(old_path, (json.dumps(data, indent=2) + "\n").encode("utf-8"))
            else:
                old_path.unlink()
    except (OSError, ValueError) as err:
        raise TrackerError(str(err)) from None
    return path


def project_key():
    key = configured()
    if key is None:
        raise TrackerError(
            "no mintask project key is set: ask the user for their board's project key,"
            " then run `tracker_mintask.py set-project KEY`"
        )
    return check_project_key(key)


def check_project_key(raw):
    key = raw.strip().upper()
    if not PROJECT_KEY.fullmatch(key):
        raise TrackerError(
            f"invalid mintask project key {raw!r}: use 2 to 6 letters;"
            " fix it with `tracker_mintask.py set-project KEY`"
        )
    return key


# --- running mt --------------------------------------------------------------


def mt(*args, text=None):
    """Run mt with --json and return its parsed reply; any failure raises TrackerError.

    `text` (free text) goes after `--`, so mt never reads it as a flag.
    """
    tail = ("--", text) if text is not None else ()
    exe = shutil.which("mt")
    if exe is None:
        raise TrackerError(
            "the mintask CLI `mt` was not found on PATH: install it and log in, then try again"
        )
    try:
        proc = subprocess.run(
            [exe, *args, "--json", *tail],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=MT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        raise TrackerError(f"could not run mt: {err}") from None
    if proc.returncode != 0:
        message = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        raise TrackerError(f"mt {args[0]} failed: {message}")
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise TrackerError(f"mt {args[0]} gave a reply that is not JSON") from None


def is_board_key(key, ref):
    """True for this project's own ticket keys, like FW-96."""
    return re.fullmatch(rf"{key}-[0-9]+", ref) is not None


def ticket_id(key, ref):
    """The id mt takes. Tickets made on the board have no ref, so `public` shows their board key."""
    check_ref(ref)
    return ref if is_board_key(key, ref) else f"{key}:{ref}"


def check_ref(value, what="ref"):
    if not isinstance(value, str) or not REF.fullmatch(value):
        raise TrackerError(
            f"invalid {what} {value!r}: start with a letter or digit, then use letters, digits, '.', '_' or '-'"
        )


def check_option_value(value, what):
    """Refuse an option value mt would read as a flag of its own."""
    if value.startswith("-"):
        raise TrackerError(f"invalid {what} {value!r}: it cannot start with '-'")


# --- mapping mt replies to the contract shape ----------------------------------


def dated(note):
    stamp = note.get("created_at") or ""
    try:
        when = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        day = when.astimezone().date().isoformat()
    except ValueError:
        day = stamp[:10] or "undated"
    return f"{day}: {' '.join(str(note.get('text') or '').split())}"


def public(t, refs, notes=()):
    """A mt ticket as the contract's ticket; `refs` maps mt keys to refs."""
    out = {key: t.get(key) for key in FIELDS}
    out["ref"] = t.get("ref") or t.get("key")
    out["parent"] = refs.get(t["parent"], t["parent"]) if t.get("parent") else None
    out["blocked_by"] = [refs.get(key, key) for key in t.get("blocked_by") or []]
    out["body"] = t.get("body") or ""
    out["notes"] = [dated(n) for n in notes]
    return out


def ref_map(tickets):
    return {t["key"]: t.get("ref") or t["key"] for t in tickets if t.get("key")}


def fetch(key, ref):
    data = mt("show", ticket_id(key, ref))
    t = data.get("ticket") or {}
    linked = [t, data.get("parent") or {}] + list(data.get("blockers") or [])
    return public(t, ref_map(linked), data.get("notes") or [])


def text_line(t):
    return f"{t['ref']}  {t['title']}" + (f"  [{t['priority']}]" if t.get("priority") else "")


# --- operations --------------------------------------------------------------


def read_import(source):
    try:
        text = sys.stdin.read() if source in (None, "-") else Path(source).read_text(encoding="utf-8")
    except OSError as err:
        raise TrackerError(f"cannot read {source}: {err.strerror}") from None
    try:
        data = json.loads(text)
    except ValueError as err:
        raise TrackerError(f"the import is not valid JSON: {err}") from None
    if isinstance(data, list):
        data = {"tickets": data}
    if not isinstance(data, dict) or not isinstance(data.get("tickets"), list) or not data["tickets"]:
        raise TrackerError('the import needs a non-empty "tickets" list')
    return data


def prepare(data, key):
    named = data.get("project")
    if named and str(named).upper() != key:
        raise TrackerError(f"the import names project {named}, but this project's mintask key is {key}")
    tickets, seen = [], set()
    for raw in data["tickets"]:
        if not isinstance(raw, dict):
            raise TrackerError("each ticket must be a JSON object")
        unknown = sorted(set(raw) - set(FIELDS))
        if unknown:
            raise TrackerError(f"unknown ticket field(s): {', '.join(unknown)}")
        check_ref(raw.get("ref"))
        if is_board_key(key, raw["ref"]):
            raise TrackerError(f"invalid ref {raw['ref']!r}: it reads as a {key} board key; pick another ref")
        if raw["ref"] in seen:
            raise TrackerError(f"ticket {raw['ref']} appears twice in the import")
        seen.add(raw["ref"])
        status = raw.get("status") or "todo"
        if status not in STATUSES:
            raise TrackerError(f"unknown status {status!r} (use one of: {', '.join(STATUSES)})")
        tickets.append({k: v for k, v in raw.items() if v is not None} | {"status": status})
    milestones = {t.get("milestone") for t in tickets}
    if len(milestones) != 1 or None in milestones:
        raise TrackerError("one milestone per import, and every ticket names it")
    return milestones.pop(), {"project": key, "tickets": tickets}


def op_create(args):
    key = project_key()
    milestone, plan = prepare(read_import(args.file), key)
    fd, tmp = tempfile.mkstemp(prefix="firstwright-mintask-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(plan, handle)
        check = mt("import", tmp, "--dry-run")
        existing = [r for r in check.get("results") or [] if r.get("action") != "created"]
        if existing:
            names = "; ".join(
                f"ticket {r.get('ref')} ({r.get('key')}) already exists on the {key} board"
                for r in existing
            )
            raise TrackerError(f"{names}; pick new refs, nothing was created")
        if not args.dry_run:
            mt("import", tmp)
    finally:
        Path(tmp).unlink(missing_ok=True)
    refs = [t["ref"] for t in plan["tickets"]]
    stored = f"mintask project {key}"
    result = {"milestone": milestone, "stored": stored, "created": refs, "dry_run": args.dry_run}
    verb = "would create" if args.dry_run else "created"
    return result, "\n".join([f"{verb} {ref}" for ref in refs] + [f"{verb} in {stored}"])


def op_ready(args):
    if args.milestone:
        check_option_value(args.milestone, "milestone")
    key = project_key()
    extra = ("--milestone", args.milestone) if args.milestone else ()
    tickets = mt("ready", "--project", key, *extra).get("tickets") or []
    refs = ref_map(tickets)
    linked = {k for t in tickets for k in [t.get("parent"), *(t.get("blocked_by") or [])] if k}
    if linked - set(refs):
        refs = ref_map(mt("list", "--project", key).get("tickets") or [])
    ready = [public(t, refs) for t in tickets]
    ready.sort(
        key=lambda t: (
            natural_key(t["milestone"] or ""),
            t["sort_order"] is None,
            t["sort_order"] or 0,
            natural_key(t["ref"]),
        )
    )
    return ready, "\n".join(text_line(t) for t in ready) or "no tickets are ready"


def op_backlog(args):
    if args.milestone:
        check_option_value(args.milestone, "milestone")
    key = project_key()
    tickets = mt("list", "--project", key).get("tickets") or []
    refs = ref_map(tickets)
    items = [
        public(t, refs)
        for t in tickets
        if t.get("status") == "backlog"
        and (not args.milestone or t.get("milestone") == args.milestone)
    ]
    items.sort(
        key=lambda t: (
            natural_key(t["milestone"] or ""),
            t["sort_order"] is None,
            t["sort_order"] or 0,
            natural_key(t["ref"]),
        )
    )
    return items, "\n".join(text_line(t) for t in items) or "no tickets in backlog"


def op_move(args):
    if args.status not in STATUSES:
        raise TrackerError(f"unknown status {args.status!r} (use one of: {', '.join(STATUSES)})")
    key = project_key()
    mt("move", ticket_id(key, args.ref), args.status)
    t = fetch(key, args.ref)
    return t, f"{t['ref']} is now {t['status']}"


def op_note(args):
    text = " ".join(args.text.split())
    if not text:
        raise TrackerError("the note is empty")
    key = project_key()
    mt("note", ticket_id(key, args.ref), text=text)
    t = fetch(key, args.ref)
    return t, f"noted on {t['ref']}"


def op_link_pr(args):
    url = args.url.strip()
    if not url or any(c.isspace() for c in url):
        raise TrackerError(f"invalid pull request URL {args.url!r}")
    check_option_value(url, "pull request URL")
    key = project_key()
    mt("link", ticket_id(key, args.ref), "--pr", url)
    t = fetch(key, args.ref)
    return t, f"{t['ref']} linked to {url}"


def op_show(args):
    t = fetch(project_key(), args.ref)
    lines = [f"{t['ref']}: {t['title']}"]
    lines += [f"- {k}: {t[k]}" for k in FIELDS[1:] if k not in ("title", "body") and t[k] not in (None, [])]
    if t["body"]:
        lines += ["", t["body"]]
    if t["notes"]:
        lines += ["", "Notes:"] + [f"- {n}" for n in t["notes"]]
    return t, "\n".join(lines)


def op_project(args):
    key = project_key()
    return {"project": key}, key


def op_set_project(args):
    key = check_project_key(args.key)
    path = save_configured(key)
    return {"project": key, "path": str(path)}, f"saved mintask project {key} in {path}"


# --- command line ------------------------------------------------------------


def parser():
    p = argparse.ArgumentParser(prog="tracker_mintask.py", description="The mintask ticket tracker.")
    sub = p.add_subparsers(dest="command", required=True)

    def command(name, func, help_text):
        c = sub.add_parser(name, help=help_text)
        c.add_argument("--json", action="store_true", help="print JSON")
        c.set_defaults(func=func)
        return c

    c = command("create", op_create, "create a milestone and its slices from import JSON")
    c.add_argument("file", nargs="?", default="-", help="import JSON file, or - for stdin")
    c.add_argument("--dry-run", action="store_true", help="check and report without writing")
    c = command("ready", op_ready, "list tickets whose blockers are all in review or done")
    c.add_argument("--milestone", help="only this milestone")
    c = command("backlog", op_backlog, "list tickets currently in backlog")
    c.add_argument("--milestone", help="only this milestone")
    c = command("move", op_move, "set a ticket's status")
    c.add_argument("ref")
    c.add_argument("status")
    c = command("note", op_note, "add a dated note to a ticket")
    c.add_argument("ref")
    c.add_argument("text")
    c = command("link-pr", op_link_pr, "link a pull request to a ticket")
    c.add_argument("ref")
    c.add_argument("url")
    c = command("show", op_show, "print one ticket")
    c.add_argument("ref")
    command("project", op_project, "print this project's mintask project key")
    c = command("set-project", op_set_project, "save the mintask project key in .firstwright/firstwright.conf")
    c.add_argument("key")
    return p


def utf8_stdio():
    """Read and write UTF-8 whatever the console code page (Windows); a no-op where it already is."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None) or "ascii"
        if codecs.lookup(encoding).name != "utf-8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


def main(argv=None):
    utf8_stdio()
    args = parser().parse_args(argv)
    try:
        result, text = args.func(args)
    except TrackerError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2) if args.json else text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
