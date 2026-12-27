"""The GitHub Issues ticket tracker: the firstwright tracker contract over the `gh` CLI.

Maps all 6 operations in `trackers/contract.md` (plus `show`, `repo`, `set-repo`) onto
GitHub Milestones, sub-issues (`gh issue edit --parent`), native dependencies
(`gh issue edit --add-blocked-by`), hidden `<!-- fw-ref: ... -->` + `<!-- fw-meta: ... -->`
body markers, issue comments, and status labels (`fw:backlog`..`fw:done`) + open/closed.

A pinned repository is `github_repo` under `[tickets]` in firstwright.conf, where the
project's `.firstwright/` wins over the user's `~/.config/firstwright/` (or
`$XDG_CONFIG_HOME/firstwright/`). In each folder the older `github.repo` in config.json
counts when the conf file does not set it.

Usage:
  tracker_github.py create [FILE|-] [--dry-run] [--json]
  tracker_github.py ready [--milestone M] [--json]
  tracker_github.py backlog [--milestone M] [--json]
  tracker_github.py move REF STATUS [--json]
  tracker_github.py note REF TEXT [--json]
  tracker_github.py link-pr REF URL [--json]
  tracker_github.py show REF [--json]
  tracker_github.py repo
  tracker_github.py set-repo OWNER/REPO
"""

from __future__ import annotations

import argparse
import codecs
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import conffile

STATUSES = ("backlog", "todo", "in_progress", "in_review", "done")
KINDS = ("milestone", "task", "bug")
PRIORITIES = ("high", "medium", "low")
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
REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
REPO_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
FW_REF_RE = re.compile(r"<!--\s*fw-ref:\s*([A-Za-z0-9][A-Za-z0-9._-]{0,63})\s*-->")
FW_META_RE = re.compile(r"<!--\s*fw-meta:\s*(\{.*?\})\s*-->", re.DOTALL)
FW_BLOCK_RE = re.compile(r"\n*(?:<!--\s*fw-ref:.*?-->\s*)?(?:<!--\s*fw-meta:.*?-->\s*)?$", re.DOTALL)
CONF_FILE = "firstwright.conf"
CONF_KEY = ("tickets", "github_repo")
CONF_HEAD = f"# firstwright settings for this project. They win over your own ~/.config/firstwright/{CONF_FILE}.\n"
OLD_FILE = "config.json"  # the older place: {"github": {"repo": OWNER/REPO}}
GH_TIMEOUT = 120

STATUS_LABELS = {
    "backlog": ("fw:backlog", "ededed", "firstwright status: backlog"),
    "todo": ("fw:todo", "0e8a16", "firstwright status: todo"),
    "in_progress": ("fw:in_progress", "fbca04", "firstwright status: in_progress"),
    "in_review": ("fw:in_review", "1d76db", "firstwright status: in_review"),
    "done": ("fw:done", "5319e7", "firstwright status: done"),
}
KIND_LABELS = {
    "milestone": ("fw:milestone", "0052cc", "firstwright kind: milestone"),
    "task": ("fw:task", "bfdadc", "firstwright kind: task"),
    "bug": ("fw:bug", "d73a4a", "firstwright kind: bug"),
}
LABEL_TO_STATUS = {spec[0]: status for status, spec in STATUS_LABELS.items()}
LABEL_TO_KIND = {spec[0]: kind for kind, spec in KIND_LABELS.items()}
LIST_FIELDS = "number,title,body,state,labels,milestone,parent,blockedBy,comments,url"


class TrackerError(Exception):
    pass


def natural_key(text):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", str(text))]


# --- config (same files and precedence as core settings.py) ------------------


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


def configured_repo():
    """The first repository that is set, or None. A file that cannot be read sets nothing."""
    section, key = CONF_KEY
    for folder in (project_folder(), user_config_dir()):
        entry = conffile.read(folder / CONF_FILE)[0].get(section, {}).get(key)
        old = read_json(folder / OLD_FILE).get("github")
        for value in (entry and entry.value, old.get("repo") if isinstance(old, dict) else None):
            if isinstance(value, str) and value.strip():
                return check_repo(value)
    return None


def save_configured(value):
    """Save the repository in the project's conf file, drop the older copy of it, and return the conf file's path."""
    path, old_path = project_folder() / CONF_FILE, project_folder() / OLD_FILE
    try:
        text = old_path.read_text(encoding="utf-8") if old_path.exists() else ""
        data = json.loads(text) if text.strip() else {}
    except (OSError, ValueError) as err:
        raise TrackerError(f"{old_path} is not readable JSON ({err}); fix it by hand first") from None
    if not isinstance(data, dict):
        raise TrackerError(f"{old_path} does not hold a JSON object; fix it by hand first")
    old = data.get("github")
    try:
        conffile.refuse_outside(project_folder().parent, path, old_path)
        conffile.save(path, {CONF_KEY: value}, CONF_HEAD)
        if isinstance(old, dict) and "repo" in old:
            del old["repo"]
            if not old:
                del data["github"]
            if data:
                conffile.write_atomic(old_path, (json.dumps(data, indent=2) + "\n").encode("utf-8"))
            else:
                old_path.unlink()
    except (OSError, ValueError) as err:
        raise TrackerError(str(err)) from None
    return path


def check_repo(raw):
    val = raw.strip()
    if not REPO_RE.fullmatch(val):
        raise TrackerError(f"invalid GitHub repo {raw!r}: expected OWNER/REPO")
    return val


def check_ref(value, what="ref"):
    if not isinstance(value, str) or not REF.fullmatch(value):
        raise TrackerError(
            f"invalid {what} {value!r}: start with a letter or digit, then use letters, digits, '.', '_' or '-'"
        )


def check_option_value(value, what):
    if value.startswith("-"):
        raise TrackerError(f"invalid {what} {value!r}: it cannot start with '-'")


# --- gh CLI wrapper ----------------------------------------------------------


def gh(*args, stdin=None, expect_json=False, repo=None):
    exe = shutil.which("gh")
    if exe is None:
        raise TrackerError("the GitHub CLI `gh` was not found on PATH: install `gh` and run `gh auth login`")
    cmd = [exe, *args]
    if repo and args and args[0] in ("issue", "label", "repo") and "-R" not in args and "--repo" not in args:
        cmd.extend(["-R", repo])
    try:
        proc = subprocess.run(
            cmd,
            input=stdin,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=GH_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        raise TrackerError(f"could not run gh: {err}") from None
    if proc.returncode != 0:
        msg = proc.stderr.strip() or proc.stdout.strip() or f"exit code {proc.returncode}"
        sub = " ".join(args[:2]) if args else "gh"
        raise TrackerError(f"gh {sub} failed: {msg}")
    if expect_json:
        try:
            return json.loads(proc.stdout or "null")
        except ValueError:
            raise TrackerError(f"gh {' '.join(args[:2])} returned non-JSON output") from None
    return proc.stdout.strip()


def resolve_repo():
    repo = configured_repo()
    if repo:
        return repo
    data = gh("repo", "view", "--json", "nameWithOwner", expect_json=True)
    name = data.get("nameWithOwner") if isinstance(data, dict) else None
    if not isinstance(name, str) or not REPO_RE.fullmatch(name):
        raise TrackerError(
            "could not determine GitHub repository; run inside a GitHub git repo or run"
            " `tracker_github.py set-repo OWNER/REPO`"
        )
    return name


# --- body markers and issue <-> contract mapping -----------------------------


def render_body(ticket):
    body = (ticket.get("body") or "").rstrip()
    meta = {
        "ref": ticket["ref"],
        "kind": ticket.get("kind") or "task",
        "milestone": ticket.get("milestone"),
        "parent": ticket.get("parent"),
        "sort_order": ticket.get("sort_order"),
        "priority": ticket.get("priority"),
        "due_date": ticket.get("due_date"),
        "brief_path": ticket.get("brief_path"),
        "blocked_by": list(ticket.get("blocked_by") or []),
        "pr_url": ticket.get("pr_url"),
    }
    footer = f"<!-- fw-ref: {ticket['ref']} -->\n<!-- fw-meta: {json.dumps(meta, separators=(',', ':'))} -->"
    return f"{body}\n\n{footer}\n" if body else f"{footer}\n"


def parse_body(raw_body):
    text = raw_body or ""
    ref_m = FW_REF_RE.search(text)
    meta_m = FW_META_RE.search(text)
    meta = {}
    if meta_m:
        try:
            parsed = json.loads(meta_m.group(1))
            if isinstance(parsed, dict):
                meta = parsed
        except ValueError:
            meta = {}
    ref = ref_m.group(1) if ref_m else (meta.get("ref") if isinstance(meta.get("ref"), str) else None)
    clean = FW_BLOCK_RE.sub("", text).rstrip()
    return ref, meta, clean


def _label_names(issue):
    out = []
    for item in issue.get("labels") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            out.append(item["name"])
        elif isinstance(item, str):
            out.append(item)
    return out


def _issue_status(issue, labels):
    if str(issue.get("state") or "").upper() == "CLOSED":
        return "done"
    for status in ("in_review", "in_progress", "backlog", "todo"):
        if STATUS_LABELS[status][0] in labels:
            return status
    return "todo"


def _issue_kind(meta, labels):
    for name in labels:
        if name in LABEL_TO_KIND:
            return LABEL_TO_KIND[name]
    kind = meta.get("kind")
    return kind if kind in KINDS else "task"


def _dated_comment(comment):
    stamp = comment.get("createdAt") or comment.get("created_at") or ""
    try:
        when = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        day = when.astimezone().date().isoformat()
    except ValueError:
        day = stamp[:10] or "undated"
    body = " ".join(str(comment.get("body") or "").split())
    return f"{day}: {body}"


def _extract_number(obj):
    if isinstance(obj, int):
        return obj
    if isinstance(obj, dict) and isinstance(obj.get("number"), int):
        return obj["number"]
    return None


def issue_to_ticket(issue, num_to_ref):
    ref, meta, clean_body = parse_body(issue.get("body") or "")
    if not ref:
        return None
    labels = _label_names(issue)
    ms = issue.get("milestone")
    ms_title = ms.get("title") if isinstance(ms, dict) else (ms if isinstance(ms, str) else None)
    parent_num = _extract_number(issue.get("parent"))
    parent_ref = num_to_ref.get(parent_num) if parent_num else meta.get("parent")
    gh_blockers = []
    for blk in issue.get("blockedBy") or []:
        bnum = _extract_number(blk)
        if bnum and bnum in num_to_ref:
            gh_blockers.append(num_to_ref[bnum])
    blocked_by = gh_blockers or list(meta.get("blocked_by") or [])
    comments = issue.get("comments") or []
    return {
        "ref": ref,
        "kind": _issue_kind(meta, labels),
        "title": issue.get("title") or "",
        "milestone": ms_title or meta.get("milestone"),
        "parent": parent_ref,
        "sort_order": meta.get("sort_order"),
        "status": _issue_status(issue, labels),
        "priority": meta.get("priority"),
        "due_date": meta.get("due_date"),
        "brief_path": meta.get("brief_path"),
        "blocked_by": blocked_by,
        "body": clean_body,
        "pr_url": meta.get("pr_url"),
        "notes": [_dated_comment(c) for c in comments if isinstance(c, dict)],
    }


def list_tracked_issues(repo):
    raw = gh("issue", "list", "--state", "all", "--limit", "500", "--json", LIST_FIELDS, expect_json=True, repo=repo)
    issues = raw if isinstance(raw, list) else []
    num_to_ref = {}
    ref_to_issue = {}
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        ref, _meta, _clean = parse_body(issue.get("body") or "")
        if ref and isinstance(issue.get("number"), int):
            num_to_ref[issue["number"]] = ref
            ref_to_issue[ref] = issue
    tickets = {}
    for ref, issue in ref_to_issue.items():
        t = issue_to_ticket(issue, num_to_ref)
        if t:
            tickets[ref] = t
    return tickets, ref_to_issue, num_to_ref


def fetch_one(repo, ref):
    check_ref(ref)
    tickets, ref_to_issue, _ = list_tracked_issues(repo)
    if ref not in tickets:
        raise TrackerError(f"ticket {ref} not found in {repo}")
    return tickets[ref], ref_to_issue[ref]


def text_line(t):
    return f"{t['ref']}  {t['title']}" + (f"  [{t['priority']}]" if t.get("priority") else "")


def sort_key(t):
    return (
        natural_key(t["milestone"] or ""),
        t["sort_order"] is None,
        t["sort_order"] or 0,
        natural_key(t["ref"]),
    )


# --- import validation -------------------------------------------------------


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


def prepare(data, existing_refs):
    tickets, seen = [], set()
    for raw in data["tickets"]:
        if not isinstance(raw, dict):
            raise TrackerError("each ticket must be a JSON object")
        unknown = sorted(set(raw) - set(FIELDS))
        if unknown:
            raise TrackerError(f"unknown ticket field(s): {', '.join(unknown)}")
        check_ref(raw.get("ref"))
        ref = raw["ref"]
        if ref in seen:
            raise TrackerError(f"ticket {ref} appears twice in the import")
        if ref in existing_refs:
            raise TrackerError(f"ticket {ref} already exists; pick new refs, nothing was created")
        seen.add(ref)
        kind = raw.get("kind") or "task"
        if kind not in KINDS:
            raise TrackerError(f"unknown kind {kind!r} (use one of: {', '.join(KINDS)})")
        status = raw.get("status") or "todo"
        if status not in STATUSES:
            raise TrackerError(f"unknown status {status!r} (use one of: {', '.join(STATUSES)})")
        title = str(raw.get("title") or "").strip()
        if not title:
            raise TrackerError(f"ticket {ref} has an empty title")
        blocked_by = raw.get("blocked_by") or []
        if not isinstance(blocked_by, list):
            raise TrackerError(f"ticket {ref} blocked_by must be a list of refs")
        for b in blocked_by:
            check_ref(b, "blocked_by ref")
        item = {k: raw.get(k) for k in FIELDS}
        item["kind"] = kind
        item["status"] = status
        item["title"] = title
        item["blocked_by"] = blocked_by
        item["body"] = raw.get("body") or ""
        tickets.append(item)

    milestones = {t.get("milestone") for t in tickets}
    if len(milestones) != 1 or None in milestones:
        raise TrackerError("one milestone per import, and every ticket names it")
    milestone = milestones.pop()
    check_ref(milestone, "milestone")

    known = seen | set(existing_refs)
    for t in tickets:
        for b in t["blocked_by"]:
            if b not in known:
                raise TrackerError(f"ticket {t['ref']} is blocked by unknown ref {b!r}")
    return milestone, tickets


def _ensure_labels(repo, needed):
    for label, color, desc in needed:
        gh("label", "create", label, "--color", color, "--description", desc, "--force", repo=repo)


def _ensure_milestone(repo, title, due_date=None):
    existing = gh("api", f"repos/{repo}/milestones?state=all&per_page=100", expect_json=True)
    if isinstance(existing, list):
        for ms in existing:
            if isinstance(ms, dict) and ms.get("title") == title:
                return ms.get("number")
    args = ["api", "-X", "POST", f"repos/{repo}/milestones", "-f", f"title={title}"]
    if due_date:
        args.extend(["-f", f"due_on={due_date}T23:59:59Z"])
    created = gh(*args, expect_json=True)
    return created.get("number") if isinstance(created, dict) else None


def _parse_created_issue_number(output):
    m = re.search(r"/issues/(\d+)\b", output or "")
    if m:
        return int(m.group(1))
    m = re.search(r"\b(\d+)\b", output or "")
    if m:
        return int(m.group(1))
    raise TrackerError(f"could not determine issue number from gh output: {output!r}")


# --- operations --------------------------------------------------------------


def op_create(args):
    repo = resolve_repo()
    existing_tickets, ref_to_issue, _ = list_tracked_issues(repo)
    milestone, tickets = prepare(read_import(args.file), set(existing_tickets))
    refs = [t["ref"] for t in tickets]
    stored = f"GitHub repo {repo} (milestone {milestone})"
    if args.dry_run:
        result = {"milestone": milestone, "stored": stored, "created": refs, "dry_run": True}
        return result, "\n".join([f"would create {r}" for r in refs] + [f"would create in {stored}"])

    needed_labels = {STATUS_LABELS[t["status"]] for t in tickets} | {KIND_LABELS[t["kind"]] for t in tickets}
    _ensure_labels(repo, sorted(needed_labels))
    ms_ticket = next((t for t in tickets if t["kind"] == "milestone"), None)
    _ensure_milestone(repo, milestone, due_date=ms_ticket.get("due_date") if ms_ticket else None)

    ordered = sorted(tickets, key=lambda t: (0 if t["kind"] == "milestone" else 1, sort_key(t)))
    ref_to_num = {r: issue["number"] for r, issue in ref_to_issue.items() if isinstance(issue.get("number"), int)}

    for t in ordered:
        labels = [STATUS_LABELS[t["status"]][0], KIND_LABELS[t["kind"]][0]]
        cmd = ["issue", "create", "--title", t["title"], "--body-file", "-", "--milestone", milestone]
        for lbl in labels:
            cmd.extend(["--label", lbl])
        out = gh(*cmd, stdin=render_body(t), repo=repo)
        num = _parse_created_issue_number(out)
        ref_to_num[t["ref"]] = num
        if t["status"] == "done":
            gh("issue", "close", str(num), repo=repo)

    for t in ordered:
        num = ref_to_num[t["ref"]]
        edit_args = ["issue", "edit", str(num)]
        if t.get("parent") and t["parent"] in ref_to_num:
            edit_args.extend(["--parent", str(ref_to_num[t["parent"]])])
        for b in t["blocked_by"]:
            if b in ref_to_num:
                edit_args.extend(["--add-blocked-by", str(ref_to_num[b])])
        if len(edit_args) > 3:
            gh(*edit_args, repo=repo)

    result = {"milestone": milestone, "stored": stored, "created": refs, "dry_run": False}
    return result, "\n".join([f"created {r}" for r in refs] + [f"created in {stored}"])


def op_ready(args):
    if args.milestone:
        check_option_value(args.milestone, "milestone")
    repo = resolve_repo()
    tickets, _, _ = list_tracked_issues(repo)
    ready = []
    for t in tickets.values():
        if t["kind"] == "milestone" or t["status"] != "todo":
            continue
        if args.milestone and t["milestone"] != args.milestone:
            continue
        if all(tickets.get(b, {}).get("status") in ("in_review", "done") for b in t["blocked_by"]):
            ready.append(t)
    ready.sort(key=sort_key)
    return ready, "\n".join(text_line(t) for t in ready) or "no tickets are ready"


def op_backlog(args):
    if args.milestone:
        check_option_value(args.milestone, "milestone")
    repo = resolve_repo()
    tickets, _, _ = list_tracked_issues(repo)
    items = [
        t
        for t in tickets.values()
        if t["status"] == "backlog" and (not args.milestone or t["milestone"] == args.milestone)
    ]
    items.sort(key=sort_key)
    return items, "\n".join(text_line(t) for t in items) or "no tickets in backlog"


def op_move(args):
    if args.status not in STATUSES:
        raise TrackerError(f"unknown status {args.status!r} (use one of: {', '.join(STATUSES)})")
    repo = resolve_repo()
    _ticket, issue = fetch_one(repo, args.ref)
    num = str(issue["number"])
    target_label, color, desc = STATUS_LABELS[args.status]
    _ensure_labels(repo, [(target_label, color, desc)])
    existing_labels = set(_label_names(issue))
    remove_labels = [lbl for lbl in LABEL_TO_STATUS if lbl in existing_labels and lbl != target_label]
    edit_args = ["issue", "edit", num, "--add-label", target_label]
    for lbl in remove_labels:
        edit_args.extend(["--remove-label", lbl])
    gh(*edit_args, repo=repo)
    was_closed = str(issue.get("state") or "").upper() == "CLOSED"
    if args.status == "done" and not was_closed:
        gh("issue", "close", num, repo=repo)
    elif args.status != "done" and was_closed:
        gh("issue", "reopen", num, repo=repo)
    updated, _ = fetch_one(repo, args.ref)
    return updated, f"{updated['ref']} is now {updated['status']}"


def op_note(args):
    text = " ".join(args.text.split())
    if not text:
        raise TrackerError("the note is empty")
    repo = resolve_repo()
    _ticket, issue = fetch_one(repo, args.ref)
    gh("issue", "comment", str(issue["number"]), "--body", text, repo=repo)
    updated, _ = fetch_one(repo, args.ref)
    return updated, f"noted on {updated['ref']}"


def op_link_pr(args):
    url = args.url.strip()
    if not url or any(c.isspace() for c in url):
        raise TrackerError(f"invalid pull request URL {args.url!r}")
    check_option_value(url, "pull request URL")
    repo = resolve_repo()
    ticket, issue = fetch_one(repo, args.ref)
    ticket["pr_url"] = url
    num = str(issue["number"])
    gh("issue", "edit", num, "--body-file", "-", stdin=render_body(ticket), repo=repo)
    gh("issue", "comment", num, "--body", f"Linked PR: {url}", repo=repo)
    updated, _ = fetch_one(repo, args.ref)
    return updated, f"{updated['ref']} linked to {url}"


def op_show(args):
    repo = resolve_repo()
    t, _ = fetch_one(repo, args.ref)
    lines = [f"{t['ref']}: {t['title']}"]
    lines += [f"- {k}: {t[k]}" for k in FIELDS[1:] if k not in ("title", "body") and t[k] not in (None, [])]
    if t["body"]:
        lines += ["", t["body"]]
    if t["notes"]:
        lines += ["", "Notes:"] + [f"- {n}" for n in t["notes"]]
    return t, "\n".join(lines)


def op_repo(args):
    repo = resolve_repo()
    return {"repo": repo}, repo


def op_set_repo(args):
    repo = check_repo(args.repo)
    path = save_configured(repo)
    return {"repo": repo, "path": str(path)}, f"saved github repo {repo} in {path}"


# --- command line ------------------------------------------------------------


def parser():
    p = argparse.ArgumentParser(prog="tracker_github.py", description="The GitHub Issues ticket tracker.")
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
    command("repo", op_repo, "print the target GitHub repository (OWNER/REPO)")
    c = command("set-repo", op_set_repo, "save the target GitHub repository in .firstwright/firstwright.conf")
    c.add_argument("repo")
    return p


def utf8_stdio():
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
