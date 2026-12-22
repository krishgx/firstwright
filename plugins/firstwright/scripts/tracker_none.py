"""The `none` ticket tracker: one hand-editable Markdown file per milestone.

Tickets live in `.firstwright/tickets/<milestone>.md` in the project. The file
format is described in `trackers/none.md`; the operations follow
`trackers/contract.md`.

Usage:
  tracker_none.py create [FILE|-] [--dry-run] [--json]
  tracker_none.py ready [--milestone M] [--json]
  tracker_none.py backlog [--milestone M] [--json]
  tracker_none.py move REF STATUS [--json]
  tracker_none.py note REF TEXT [--json]
  tracker_none.py link-pr REF URL [--json]
  tracker_none.py show REF [--json]
"""

import argparse
import codecs
import datetime
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True  # a copied skill can sit in the user's repository

import fwlib  # noqa: E402

KINDS = ("milestone", "task", "bug")
STATUSES = ("backlog", "todo", "in_progress", "in_review", "done")
PRIORITIES = ("high", "medium", "low")
CLEARED = ("in_review", "done")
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

# Field lines in the file, in the order they are written: (label, ticket key).
LABELS = (
    ("Kind", "kind"),
    ("Parent", "parent"),
    ("Status", "status"),
    ("Priority", "priority"),
    ("Order", "sort_order"),
    ("Due", "due_date"),
    ("Brief", "brief_path"),
    ("Blocked by", "blocked_by"),
    ("PR", "pr_url"),
)
KEY_FOR_LABEL = {label.lower(): key for label, key in LABELS}

HEADER = (
    "<!-- firstwright tickets (none tracker). Edit freely: keep each ticket's heading"
    " and its '- Field: value' lines. -->"
)
NOTES_MARKER = "**Notes**"
HEADING = re.compile(r"^(#{1,2}) (\S+): (.*\S)\s*$")
FIELD = re.compile(r"^- ([A-Za-z][A-Za-z ]*?):\s*(.*?)\s*$")
REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class TrackerError(Exception):
    pass


# --- locations ---------------------------------------------------------------


def tickets_dir():
    return fwlib.project_folder() / "tickets"


def natural_key(text):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", str(text))]


# --- validation --------------------------------------------------------------


def check_choice(value, choices, what):
    if value not in choices:
        raise TrackerError(f"unknown {what} {value!r} (use one of: {', '.join(choices)})")


def check_ref(value, what="ref"):
    if not isinstance(value, str) or not REF.match(value):
        raise TrackerError(f"invalid {what} {value!r}: use letters, digits, '.', '_' or '-'")


def normalise(raw):
    """Validate one import ticket and return it with every field present."""
    if not isinstance(raw, dict):
        raise TrackerError("each ticket must be a JSON object")
    unknown = sorted(set(raw) - set(FIELDS))
    if unknown:
        raise TrackerError(f"unknown ticket field(s): {', '.join(unknown)}")
    t = {key: raw.get(key) for key in FIELDS}
    check_ref(t["ref"])
    ref = t["ref"]
    if not isinstance(t["title"], str) or not t["title"].strip() or "\n" in t["title"]:
        raise TrackerError(f"{ref}: title must be one non-empty line")
    t["title"] = t["title"].strip()
    check_ref(t["milestone"], f"milestone for {ref}")
    t["kind"] = t["kind"] or "task"
    check_choice(t["kind"], KINDS, "kind")
    t["status"] = t["status"] or "todo"
    check_choice(t["status"], STATUSES, "status")
    if t["priority"] is not None:
        check_choice(t["priority"], PRIORITIES, "priority")
    if t["parent"] is not None:
        check_ref(t["parent"], f"parent for {ref}")
    if t["sort_order"] is not None and (
        isinstance(t["sort_order"], bool) or not isinstance(t["sort_order"], int)
    ):
        raise TrackerError(f"{ref}: sort_order must be a whole number")
    if t["due_date"] is not None:
        check_date(t["due_date"], ref)
    for key in ("brief_path", "pr_url"):
        if t[key] is not None and (not isinstance(t[key], str) or "\n" in t[key]):
            raise TrackerError(f"{ref}: {key} must be one line of text")
    blocked = t["blocked_by"] or []
    if not isinstance(blocked, list):
        raise TrackerError(f"{ref}: blocked_by must be a list of refs")
    for blocker in blocked:
        check_ref(blocker, f"blocker of {ref}")
    if ref in blocked:
        raise TrackerError(f"{ref} cannot block itself")
    t["blocked_by"] = list(blocked)
    body = t["body"] or ""
    if not isinstance(body, str):
        raise TrackerError(f"{ref}: body must be text")
    t["body"] = body.strip()
    t["notes"] = []
    return t


def check_date(value, ref):
    if not isinstance(value, str) or not DATE.match(value):
        raise TrackerError(f"{ref}: due_date {value!r} must be YYYY-MM-DD")
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        raise TrackerError(f"{ref}: due_date {value!r} is not a real date") from None


# --- file format -------------------------------------------------------------


def render(tickets, preamble=None):
    if preamble is None:
        out = [HEADER, ""]
    elif preamble:
        out = [preamble, ""]
    else:
        out = []
    for t in tickets:
        level = "#" if t["kind"] == "milestone" else "##"
        out += [f"{level} {t['ref']}: {t['title']}", ""]
        for label, key in LABELS:
            value = t[key]
            if key == "blocked_by":
                if t["kind"] == "milestone" and not value:
                    continue
                value = ", ".join(value) if value else "none"
            if value is None:
                continue
            out.append(f"- {label}: {value}")
        out.append("")
        if t["body"]:
            out += [t["body"], ""]
        if t["notes"]:
            out += [NOTES_MARKER, ""] + [f"- {note}" for note in t["notes"]] + [""]
    return "\n".join(out)


def parse_file(text, milestone, path):
    """Read a milestone file back into (preamble, tickets)."""
    lines = text.splitlines()
    starts = []
    for i, line in enumerate(lines):
        match = HEADING.match(line)
        if not match:
            continue
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j < len(lines) and lines[j].lower().startswith("- kind:"):
            starts.append((i, match))
    if starts:
        pre_lines = lines[: starts[0][0]]
        while pre_lines and not pre_lines[-1].strip():
            pre_lines.pop()
        preamble = "\n".join(pre_lines)
    else:
        preamble = text.rstrip("\n")
    tickets = []
    for n, (i, match) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        tickets.append(parse_section(match, lines[i + 1 : end], milestone, path))
    return preamble, tickets


def parse(text, milestone, path):
    """Read a milestone file back into tickets."""
    return parse_file(text, milestone, path)[1]


def parse_section(match, lines, milestone, path):
    ref, title = match.group(2), match.group(3).strip()
    where = f"{path.name}, ticket {ref}"
    t = dict.fromkeys(FIELDS)
    t.update(ref=ref, title=title, milestone=milestone, blocked_by=[])
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    while i < len(lines) and lines[i].strip():
        field = FIELD.match(lines[i])
        if not field:
            raise TrackerError(f"{where}: expected a '- Field: value' line, found {lines[i]!r}")
        label, value = field.group(1).strip().lower(), field.group(2)
        key = KEY_FOR_LABEL.get(label)
        if key is None:
            raise TrackerError(f"{where}: unknown field {field.group(1)!r}")
        t[key] = read_field(key, value, where)
        i += 1
    rest = lines[i:]
    notes = []
    marks = [k for k, line in enumerate(rest) if line.strip() == NOTES_MARKER]
    if marks:
        tail = rest[marks[-1] + 1 :]
        if all(not line.strip() or line.startswith("- ") for line in tail):
            notes = [line[2:].strip() for line in tail if line.strip()]
            rest = rest[: marks[-1]]
    t["body"] = "\n".join(rest).strip()
    t["notes"] = notes
    try:
        check_ref(ref)
        t["kind"] = t["kind"] or "task"
        check_choice(t["kind"], KINDS, "kind")
        t["status"] = t["status"] or "todo"
        check_choice(t["status"], STATUSES, "status")
        if t["priority"] is not None:
            check_choice(t["priority"], PRIORITIES, "priority")
    except TrackerError as err:
        raise TrackerError(f"{where}: {err}") from None
    return t


def read_field(key, value, where):
    if key == "blocked_by":
        if value.lower() in ("", "none", "-"):
            return []
        return [ref.strip() for ref in value.split(",") if ref.strip()]
    if not value or value.lower() == "none":
        return None
    if key in ("kind", "status", "priority"):
        return value.lower()
    if key == "sort_order":
        try:
            return int(value)
        except ValueError:
            raise TrackerError(f"{where}: Order must be a whole number, found {value!r}") from None
    return value


# --- store -------------------------------------------------------------------


class Store:
    """Every milestone file in the project, loaded at once."""

    def __init__(self):
        self.files = {}  # milestone -> list of tickets, in file order
        self.preambles = {}  # milestone -> text before first ticket heading
        folder = tickets_dir()
        if folder.is_dir():
            for path in sorted(folder.glob("*.md"), key=lambda p: natural_key(p.stem)):
                text = path.read_text(encoding="utf-8")
                preamble, tickets = parse_file(text, path.stem, path)
                self.preambles[path.stem] = preamble
                self.files[path.stem] = tickets
        self.by_ref = {}
        for milestone, tickets in self.files.items():
            for t in tickets:
                if t["ref"] in self.by_ref:
                    raise TrackerError(f"ticket {t['ref']} appears twice (in {milestone}.md)")
                self.by_ref[t["ref"]] = t

    def get(self, ref):
        if ref not in self.by_ref:
            raise TrackerError(f"unknown ticket {ref}")
        return self.by_ref[ref]

    def save(self, milestone):
        folder = tickets_dir()
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{milestone}.md"
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=f".{milestone}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(render(self.files[milestone], self.preambles.get(milestone)))
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return target


# --- operations --------------------------------------------------------------


def read_import(source):
    try:
        if source in (None, "-"):
            text = sys.stdin.read()
        else:
            text = Path(source).read_text(encoding="utf-8")
    except OSError as err:
        raise TrackerError(f"cannot read {source}: {err.strerror}") from None
    try:
        data = json.loads(text)
    except ValueError as err:
        raise TrackerError(f"the import is not valid JSON: {err}") from None
    tickets = data.get("tickets") if isinstance(data, dict) else data
    if not isinstance(tickets, list) or not tickets:
        raise TrackerError("the import needs a non-empty \"tickets\" list")
    return tickets


def op_create(args):
    tickets = [normalise(raw) for raw in read_import(args.file)]
    milestones = {t["milestone"] for t in tickets}
    if len(milestones) != 1:
        raise TrackerError(f"one milestone per import, found: {', '.join(sorted(milestones))}")
    milestone = milestones.pop()
    store = Store()
    seen = set()
    for t in tickets:
        if t["ref"] in store.by_ref or t["ref"] in seen:
            raise TrackerError(f"ticket {t['ref']} already exists")
        seen.add(t["ref"])
    known = set(store.by_ref) | seen
    for t in tickets:
        for blocker in t["blocked_by"]:
            if blocker not in known:
                raise TrackerError(f"{t['ref']} is blocked by unknown ticket {blocker}")
    ordered = [t for t in tickets if t["kind"] == "milestone"]
    ordered += [t for t in tickets if t["kind"] != "milestone"]
    store.files.setdefault(milestone, [])
    store.files[milestone] = (
        [t for t in ordered if t["kind"] == "milestone"]
        + store.files[milestone]
        + [t for t in ordered if t["kind"] != "milestone"]
    )
    path = tickets_dir() / f"{milestone}.md"
    if not args.dry_run:
        path = store.save(milestone)
    refs = [t["ref"] for t in ordered]
    result = {"milestone": milestone, "path": str(path), "created": refs, "dry_run": args.dry_run}
    lines = [f"{'would create' if args.dry_run else 'created'} {ref}" for ref in refs]
    lines.append(f"{'would write' if args.dry_run else 'wrote'} {path}")
    return result, "\n".join(lines)


def op_ready(args):
    store = Store()
    if args.milestone is not None and args.milestone not in store.files:
        raise TrackerError(f"unknown milestone {args.milestone}")
    ready = []
    for milestone, tickets in store.files.items():
        if args.milestone is not None and milestone != args.milestone:
            continue
        for t in tickets:
            if t["kind"] == "milestone" or t["status"] != "todo":
                continue
            blockers = [store.by_ref.get(ref) for ref in t["blocked_by"]]
            for ref, blocker in zip(t["blocked_by"], blockers):
                if blocker is None:
                    raise TrackerError(f"{t['ref']} is blocked by unknown ticket {ref}")
            if all(b["status"] in CLEARED for b in blockers):
                ready.append(t)
    ready.sort(
        key=lambda t: (
            natural_key(t["milestone"]),
            t["sort_order"] is None,
            t["sort_order"] or 0,
            natural_key(t["ref"]),
        )
    )
    text = "\n".join(
        f"{t['ref']}  {t['title']}" + (f"  [{t['priority']}]" if t["priority"] else "")
        for t in ready
    )
    return [public(t) for t in ready], text or "no tickets are ready"


def op_backlog(args):
    store = Store()
    if args.milestone is not None and args.milestone not in store.files:
        raise TrackerError(f"unknown milestone {args.milestone}")
    items = []
    for milestone, tickets in store.files.items():
        if args.milestone is not None and milestone != args.milestone:
            continue
        for t in tickets:
            if t["status"] == "backlog":
                items.append(t)
    items.sort(
        key=lambda t: (
            natural_key(t["milestone"]),
            t["sort_order"] is None,
            t["sort_order"] or 0,
            natural_key(t["ref"]),
        )
    )
    text = "\n".join(
        f"{t['ref']}  {t['title']}" + (f"  [{t['priority']}]" if t["priority"] else "")
        for t in items
    )
    return [public(t) for t in items], text or "no tickets in backlog"


def update(ref, change):
    store = Store()
    t = store.get(ref)
    change(t)
    store.save(t["milestone"])
    return t


def op_move(args):
    check_choice(args.status, STATUSES, "status")
    t = update(args.ref, lambda t: t.update(status=args.status))
    return public(t), f"{t['ref']} is now {t['status']}"


def op_note(args):
    text = " ".join(args.text.split())
    if not text:
        raise TrackerError("the note is empty")
    entry = f"{datetime.datetime.now().astimezone().date().isoformat()}: {text}"
    t = update(args.ref, lambda t: t["notes"].append(entry))
    return public(t), f"noted on {t['ref']}"


def op_link_pr(args):
    url = args.url.strip()
    if not url or any(c.isspace() for c in url):
        raise TrackerError(f"invalid pull request URL {args.url!r}")
    t = update(args.ref, lambda t: t.update(pr_url=url))
    return public(t), f"{t['ref']} linked to {url}"


def op_show(args):
    t = Store().get(args.ref)
    return public(t), render([t]).split("\n", 2)[2].rstrip()


def public(t):
    return {key: t[key] for key in FIELDS} | {"notes": list(t["notes"])}


# --- command line ------------------------------------------------------------


def parser():
    p = argparse.ArgumentParser(prog="tracker_none.py", description="The none ticket tracker.")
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
