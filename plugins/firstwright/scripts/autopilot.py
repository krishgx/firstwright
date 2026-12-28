"""The evening part of autopilot: keep the plan of a night, and prove that the project works where the night happens.

Usage, from anywhere in the project:
    autopilot.py save FILE       check the plan (JSON) and write the run
    autopilot.py check           run the plan's checks in the night worktree, on the starting commit
    autopilot.py show [--json]   the plan and the check results
    autopilot.py discard         remove a planned run, unless its worktree holds work

A run is `.firstwright/autopilot/<date>/` in the main checkout: `run.json`, which only this script writes,
and one `<ref>.md` per ticket for the developer who builds it.

Exit codes: 0 done (`check`: every check passed); 1 refused, failed, or a check failed; 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import deque
from pathlib import Path, PureWindowsPath

import conffile
import fwlib
import settings
import worktree_setup

REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
GROUPS = {"decision": "Needs a decision", "not_tonight": "Not for tonight"}
TAIL = 30  # lines of a failing check
# What each part of the plan holds; "+" means at least one.
PLAN = {"stop_at": "time", "checks": "texts+", "packages": "texts", "tickets": "list+", "later": "list"}
TICKET = {
    "ref": "text", "title": "text", "goal": "text", "proof": "texts+", "leave_alone": "texts",
    "answers": "list", "may_change": "texts", "needs": "texts",
}
ANSWER = {"question": "text", "answer": "text"}
LATER = {"ref": "text", "title": "text", "group": "text", "reason": "text"}


class Refused(Exception):
    """Holds one message for the user per argument."""


def today():
    return time.strftime("%Y-%m-%d")


def git(folder, *args, check=True):
    """The output of a git command; without `check`, "" when it fails."""
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, encoding="utf-8", errors="replace", check=False)
    if done.returncode and check:
        raise Refused(f"git {args[0]} failed: {done.stderr.strip()}")
    return "" if done.returncode else done.stdout.rstrip()


def tip(folder, ref):
    return git(folder, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)


def one_line(text):
    return " ".join(str(text).split())


# --- the plan ----------------------------------------------------------------------


def fields(item, shape, where, wrong):
    """The valid fields of a part of the plan. Every mistake goes to `wrong`."""
    if not isinstance(item, dict):
        wrong.append(f"{where} must be an object")
        return {}
    wrong += [f"{where}: unknown key {key!r}" for key in item if key not in shape]
    good = {}
    for key, kind in shape.items():
        value, why = item.get(key), ""
        if key not in item:
            why = "" if kind == "time" else "is missing"
        elif kind == "time":
            why = "" if isinstance(value, str) and settings.TIME.fullmatch(value) else "must be a time like 07:00"
        elif kind == "text":
            why = "" if isinstance(value, str) and value.strip() else "must be text"
        elif not isinstance(value, list):
            why = "must be a list of texts" if kind.startswith("texts") else "must be a list"
        elif kind.startswith("texts") and not all(isinstance(text, str) and text.strip() for text in value):
            why = "must be a list of texts"
        elif kind.endswith("+") and not value:
            why = "needs at least one"
        if why:
            wrong.append(f"{where}: {key!r} {why}")
        elif key in item:
            good[key] = value
    return good


def inside(path, root):
    """Whether a path is relative and stays in the project, also through links. Both kinds of slashes count."""
    parts = PureWindowsPath(path)
    return bool(parts.parts) and not parts.anchor and ".." not in parts.parts and fwlib._within(os.path.realpath(os.path.join(root, path)), root)


def in_order(tickets):
    """(the refs with needed tickets first and otherwise as given, [each circle of needs])"""
    needs, done, path, circles = {t["ref"]: t.get("needs", []) for t in tickets}, [], [], []

    def place(ref):
        if ref in path:
            circles.append([*path[path.index(ref):], ref])
        elif ref in needs and ref not in done:
            path.append(ref)
            for needed in needs[ref]:
                place(needed)
            path.pop()
            done.append(ref)

    for ref in needs:
        place(ref)
    return done, circles


def read_plan(file, root):
    """The checked plan with its tickets in order. Raises Refused with every mistake."""
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise Refused(f"cannot read the plan: {exc}") from None
    except ValueError as exc:
        raise Refused(f"the plan is not valid JSON: {exc}") from None
    wrong, seen, tickets = [], set(), []
    plan = fields(data, PLAN, "the plan", wrong)

    def entries(key, shape, name):
        for number, item in enumerate(plan.get(key, []), 1):
            ref = item.get("ref") if isinstance(item, dict) else None
            valid = isinstance(ref, str) and REF.fullmatch(ref)
            where = f"{name} {ref if valid else number}"
            good = fields(item, shape, where, wrong)
            if not valid:
                if "ref" in good:
                    wrong.append(f"{where}: 'ref' may hold only letters, digits, '.', '_' and '-', and starts with a letter or digit")
                good.pop("ref", None)
            elif ref.lower() in seen:  # some disks take M1 and m1 for the same file
                wrong.append(f"{where}: the ref {ref!r} is there twice")
            else:
                seen.add(ref.lower())
            yield good, where

    for good, where in entries("tickets", TICKET, "ticket"):
        if "ref" in good:
            tickets.append(good)
            if good["ref"].lower() == "report":
                wrong.append(f"{where}: 'ref' cannot be 'report', because report.md is the morning report")
        for number, answer in enumerate(good.get("answers", []), 1):
            fields(answer, ANSWER, f"{where}, answer {number}", wrong)
        wrong += [f"{where}: {path!r} must be a path inside the project" for path in good.get("may_change", []) if not inside(path, root)]
    for good, where in entries("later", LATER, "set-aside ticket"):
        if good.get("group", "decision") not in GROUPS:
            wrong.append(f"{where}: 'group' must be {' or '.join(GROUPS)}")
    refs = {t["ref"]: t for t in tickets}
    wrong += [f"ticket {t['ref']} needs {need!r}, which is not a ticket of this plan" for t in tickets for need in t.get("needs", []) if need not in refs]
    order, circles = in_order(tickets)
    wrong += [f"these tickets need each other: {', '.join(circle)}" for circle in circles]
    if wrong:
        raise Refused(*wrong)
    return {**plan, "tickets": [refs[ref] for ref in order]}


def ticket_text(ticket):
    """The ticket's short plan for the developer at night."""

    def items(texts):
        return "\n".join("- " + text.strip().replace("\n", "\n  ") for text in texts) or "None."

    answers = [f"{a['question'].strip()}\nAnswer: {a['answer'].strip()}" for a in ticket["answers"]]
    parts = (
        ("Goal", ticket["goal"].strip()), ("Proof that it works", items(ticket["proof"])), ("Leave alone", items(ticket["leave_alone"])),
        ("Answers from the user", items(answers)), ("Existing tests, CI files and check settings that may change", items(ticket["may_change"])),
        ("Needs these tickets first", items(ticket["needs"])),
    )
    return f"# {ticket['ref']}: {one_line(ticket['title'])}\n" + "".join(f"\n## {name}\n\n{text}\n" for name, text in parts)


# --- the run -----------------------------------------------------------------------


class Project:
    """The checkout that the command runs in, and the main checkout, which keeps the runs."""

    def __init__(self):
        self.root = fwlib.git_root(Path.cwd() / "_")
        place = fwlib.handoff_place(self.root) if self.root else None
        if not place:
            raise Refused("this folder is not in a git repository, and autopilot needs one")
        self.main = place[0]
        self.runs = self.main / ".firstwright" / "autopilot"
        self.trees = self.main / ".firstwright" / "worktrees"
        conffile.refuse_outside(self.main, self.runs, self.trees)

    def tree(self, run_id):
        return self.trees / f"night-{run_id}"

    def latest(self):
        """The newest run, or None."""
        found = []
        for file in self.runs.glob("[0-9]*/run.json"):
            run = fwlib._read_json(file)
            if not run.get("state"):
                raise Refused(f"{file} cannot be read; repair or remove that folder first")
            found.append(run)
        return max(found, key=lambda run: (run["id"][:10], int(run["id"][11:] or 1)), default=None)

    def planned(self):
        run = self.latest()
        if not run:
            raise Refused("there is no run; save a plan first")
        if run["state"] != "planned":
            raise Refused(f"the run {run['id']} is {run['state']}, and this works only for a planned one")
        return run

    def new_id(self):
        day = today()
        run_id, number = day, 1
        while (self.runs / run_id).exists() or self.tree(run_id).exists() or tip(self.main, f"refs/heads/night/{run_id}"):
            number += 1
            run_id = f"{day}-{number}"
        return run_id

    def store(self, run):
        fwlib.write_atomic(self.runs / run["id"] / "run.json", json.dumps(run, indent=2) + "\n")


def save(project, file):
    base = tip(project.root, "HEAD")
    if not base:
        raise Refused("this repository has no commit yet, and the night starts from one")
    plan = read_plan(file, project.root)
    earlier = project.latest()
    if earlier and earlier["state"] == "running":
        raise Refused(f"the run {earlier['id']} is running, so no other one can be planned")
    if earlier and earlier["state"] != "planned":
        earlier = None
    dirty = git(project.root, "status", "--porcelain", "--untracked-files=normal")
    run_id = earlier["id"] if earlier else project.new_id()
    run = {
        "id": run_id, "state": "planned", "base": base, "branch": f"night/{run_id}",
        "stop_at": plan.get("stop_at") or settings.effective("autopilot")[0].value,
        "checks": plan["checks"], "packages": plan["packages"], "order": [t["ref"] for t in plan["tickets"]],
        "tickets": [{**ticket, "state": "waiting"} for ticket in plan["tickets"]], "later": plan["later"],
        "worktree": earlier.get("worktree") if earlier else None, "checked": None,
    }
    folder = project.runs / run_id
    new, old = (folder.with_name(f".{run_id}.{end}") for end in ("new", "old"))
    if not (project.runs / ".gitignore").exists():
        fwlib.write_atomic(project.runs / ".gitignore", "*\n")
    try:
        for ticket in plan["tickets"]:
            fwlib.write_atomic(new / f"{ticket['ref']}.md", ticket_text(ticket))
        fwlib.write_atomic(new / "run.json", json.dumps(run, indent=2) + "\n")
        if earlier:
            os.replace(folder, old)
        try:
            os.replace(new, folder)
        except OSError:
            if earlier:
                os.replace(old, folder)
            raise
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(new, ignore_errors=True)
    print(f"saved: {folder}")
    if dirty:
        print("note: this checkout has uncommitted changes. The night starts from the last commit and does not have them.")
    return 0


def own_tree(tree, branch):
    """Whether the folder is a worktree on this branch."""
    top = git(tree, "rev-parse", "--show-toplevel", check=False) if tree.is_dir() else ""
    return bool(top) and os.path.samefile(top, tree) and git(tree, "symbolic-ref", "--short", "HEAD", check=False) == branch


def remove_tree(project, run):
    if project.tree(run["id"]).exists():
        git(project.main, "worktree", "remove", "--force", str(project.tree(run["id"])))
    git(project.main, "worktree", "prune")
    if tip(project.main, f"refs/heads/{run['branch']}"):
        git(project.main, "branch", "-D", run["branch"])


def prepare(project, run):
    """The night worktree at the base commit: this run's own one, or a new one."""
    tree, made = project.tree(run["id"]), run["worktree"]
    if tree.exists() or tip(project.main, f"refs/heads/{run['branch']}"):
        advice = "Use `discard`, then save the plan again"
        if not made or not made["ready"] or not own_tree(tree, run["branch"]):
            raise Refused(f"{tree} or the branch {run['branch']} exists, but is not a complete worktree of this run. {advice}")
        if tip(tree, "HEAD") != run["base"]:
            raise Refused(f"{tree} is not at the commit {run['base'][:10]} that this plan starts from. {advice}")
        if changed := git(tree, "status", "--porcelain", "--untracked-files=no"):
            print(f"note: files in the night worktree differ from the commit: {one_line(changed)}")
        return tree
    run["worktree"] = {"base": run["base"], "ready": False}
    project.store(run)
    try:
        worktree_setup.create(tree, run["branch"], run["base"])
        worktree_setup._hide_from_git(project.main, tree)  # `create` does it only for the checkout it runs in
    except BaseException:
        remove_tree(project, run)
        run["worktree"] = None
        project.store(run)
        raise
    run["worktree"]["ready"] = True
    project.store(run)
    return tree


def check(project):
    run = project.planned()
    run["checked"] = None
    project.store(run)
    tree, results = prepare(project, run), []
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tree)}
    for command in run["checks"]:
        print(f"running: {one_line(command)}", flush=True)
        start = time.monotonic()
        with tempfile.TemporaryFile() as output:  # a pipe would wait for a server that the command leaves running
            code = subprocess.run(command, shell=True, cwd=tree, env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, check=False).returncode
            output.seek(0)
            last = deque(output, TAIL) if code else ()
        results.append({"command": command, "exit": code, "seconds": round(time.monotonic() - start, 1)})
        for line in last:
            print("  " + line.decode("utf-8", "replace").rstrip())
        print(result_line(results[-1]), flush=True)
    run["checked"] = {"commit": tip(tree, "HEAD"), "results": results}
    project.store(run)
    return int(any(result["exit"] for result in results))


def result_line(result):
    outcome = f"failed (exit {result['exit']})" if result["exit"] else "passed"
    return f"{outcome}: {one_line(result['command'])} ({result['seconds']} s)"


def show(project, as_json):
    run = project.latest()
    if not run:
        raise Refused("there is no run; save a plan first")
    if as_json:
        print(json.dumps(run, indent=2))
        return 0
    print(f"Night run {run['id']} ({run['state']})")
    print(f"Branch: {run['branch']}, from commit {run['base'][:10]}")
    print(f"Stop time: {run['stop_at']}")
    print(f"New packages allowed: {one_line(', '.join(run['packages'])) or 'none'}")
    print("\nTickets, in this order:")
    for number, ticket in enumerate(run["tickets"], 1):
        print(f"  {number}. {ticket['ref']}: {one_line(ticket['title'])}")
    for group, name in GROUPS.items():
        if rows := [t for t in run["later"] if t["group"] == group]:
            print(f"\n{name}:")
            for ticket in rows:
                print(f"  - {ticket['ref']}: {one_line(ticket['title'])} ({one_line(ticket['reason'])})")
    print("\nChecks:")
    for line in map(result_line, run["checked"]["results"]) if run["checked"] else (f"not run yet: {one_line(c)}" for c in run["checks"]):
        print(f"  {line}")
    return 0


def discard(project):
    run = project.planned()
    tree, branch, made = project.tree(run["id"]), run["branch"], run["worktree"]
    if made:  # without it, this run never made a worktree
        if tree.exists():
            if not own_tree(tree, branch):
                now = git(tree, "symbolic-ref", "--short", "HEAD", check=False) or "no branch"
                raise Refused(f"{tree} is on {now} and not on {branch}, so nothing was removed")
            if changed := git(tree, "status", "--porcelain", "--untracked-files=normal"):
                raise Refused(f"{tree} has changes, so nothing was removed: {changed}")
        now = tip(project.main, f"refs/heads/{branch}")
        if now and now != made["base"]:
            commits = git(project.main, "log", "--oneline", "-n", "10", f"{made['base']}..{now}")
            raise Refused(f"{branch} has moved, so nothing was removed: {commits or now[:10]}")
        remove_tree(project, run)
    shutil.rmtree(project.runs / run["id"])
    print(f"discarded the run {run['id']}")
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="autopilot.py", description="Plan a night of work.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("save", help="check a plan and write the run").add_argument("file", help="the plan as JSON")
    sub.add_parser("check", help="run the plan's checks in the night worktree")
    sub.add_parser("show", help="show the newest run").add_argument("--json", action="store_true")
    sub.add_parser("discard", help="remove a planned run")
    args = parser.parse_args(argv)
    try:
        project = Project()
        os.environ["CLAUDE_PROJECT_DIR"] = project.root  # for the settings and worktree_setup.py
        if args.cmd == "save":
            return save(project, args.file)
        if args.cmd == "show":
            return show(project, args.json)
        return check(project) if args.cmd == "check" else discard(project)
    except (Refused, worktree_setup.Stop, OSError, ValueError) as exc:
        for message in exc.args if isinstance(exc, Refused) else [exc]:
            print(f"error: {one_line(message)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
