"""How a ticket ends at night: committed with proof (`finish`), or set aside with its work on a branch (`park`).

`run["last"]` is the last finished commit. It is stored before the branch moves there, so a process that dies in
between leaves enough to complete the move. `run["moved"]` is that commit once the move is done: a branch that is
back at the parent later was moved by the user.
"""

from __future__ import annotations

import os
import re
import shutil
import time

import autopilot_board
import night_data
import night_packages
import night_proof
import night_reviews
import settings
from autopilot_plan import Refused, one_line
from autopilot_run import current, git, own_tree, run_checks, tip, tree_now

ENDED = ("finished", "parked")
CODE = {*night_proof.LANGUAGES, *night_proof.OTHER_CODE}  # file extensions
DEPENDENCIES = {"vendor", "Pods", "bower_components", "site-packages", "deps", "_build"}  # more folders than merge_worktree.py knows


def ignored_code(tree):
    """The untracked code files that git ignores, outside the folders of builds, dependencies and tools."""
    import merge_worktree  # only here: it switches off Python's bytecode cache

    paths, found = git(tree, "ls-files", "--others", "--ignored", "--exclude-standard", "-z").split("\0"), []
    environments = tuple(path[: -len("pyvenv.cfg")] for path in paths if path.endswith("/pyvenv.cfg"))
    for path in paths:
        folders = path.split("/")[:-1]
        usual = merge_worktree.ignored_allowed(path) or any(name.startswith(".") or name in DEPENDENCIES for name in folders)
        if os.path.splitext(path)[1][1:].lower() in CODE and not usual and not (environments and path.startswith(environments)):
            found.append(path)
    return found


def new_ignored_code(run, tree):
    """The code files of `ignored_code` that were not there when the run or this ticket began."""
    before = set(run.get("ignored", ()))
    return [path for path in ignored_code(tree) if path not in before]


def tree_of(folder, commit):
    return git(folder, "rev-parse", f"{commit}^{{tree}}")


def move(tree, branch, old, new):
    """Move the night branch and the index, and no file. The branch comes last: it shows that all is done."""
    git(tree, "read-tree", "--reset", new)
    git(tree, "update-ref", f"refs/heads/{branch}", new, old)


def note_move(project, run, commit):
    project.store({**project.again(run), "moved": commit})


def place(project, run):
    """(the night worktree, the last finished commit, [what is wrong with the place]). Completes a `finish` that was cut off."""
    tree, last, wrong = project.tree(run["id"]), run.get("last") or run["base"], []
    if project.root != os.path.realpath(tree):
        wrong.append(f"this command does not run in the night worktree; enter {tree} first")
    if not own_tree(tree, run["branch"]):
        wrong.append(f"{tree} is not on the branch {run['branch']}, and only the user can switch it back")
    elif last not in (run["base"], run.get("moved")) and tip(tree, "HEAD") == tip(tree, f"{last}^"):
        move(tree, run["branch"], tip(tree, "HEAD"), last)
        note_move(project, run, last)
        print(f"completed: an earlier `finish` was cut off, and {run['branch']} is now at its commit {last[:10]}")
    return tree, last, wrong


def begin(project, ref):
    """(the run, the ticket, the night worktree, the last finished commit, [what is wrong with the place])"""
    run = project.in_state("running")
    ticket = next((t for t in run["tickets"] if t["ref"] == ref), None)
    if not ticket:
        raise Refused(f"{ref!r} is not a ticket of the run {run['id']}. Its tickets: {', '.join(run['order'])}")
    tree, last, wrong = place(project, run)
    if ticket["state"] in ENDED:
        raise Refused(f"{ref} is already {ticket['state']}")
    if ticket["state"] != "building":
        now = current(run)
        raise Refused(f"{ref} is not the current ticket. " + (f"That is {now['ref']}" if now else "There is none; `next` begins one"))
    return run, ticket, tree, last, wrong


def objections(run, ticket, tree, last, now):
    """Every reason why this state of the code can never pass, whatever a review or a check says."""
    states = {t["ref"]: t["state"] for t in run["tickets"]}
    for needed in ticket["needs"]:
        if states[needed] != "finished":
            yield f"{ticket['ref']} needs {needed}, which is {states[needed]} and not finished"
    if tip(tree, "HEAD") != last:
        yield f"the night worktree is not at the last finished commit {last[:10]}. Only `finish` commits at night. Park the ticket: that keeps the work and the other commits on a branch of their own"
    for reason in night_proof.weakened(tree, last, now, ticket["may_change"], run["checks"]):
        yield f"{reason}. Undo that, or park the ticket"
    yield from night_data.wrong(run, tree, "Point it to a local one, or park the ticket")
    if extra := night_packages.unapproved(night_packages.added_packages(tree, last, now), run["packages"]):
        yield f"these new packages were not approved in the evening: {', '.join(extra)}. Do without them, or park the ticket"
    if hidden := new_ignored_code(run, tree):
        yield (
            f"git ignores these new code files, so neither the review nor the commit would have them: {', '.join(hidden)}. "
            "Move or rename the code that belongs to the ticket, or change `.gitignore` for exactly that code. Delete what a command only generated. Local settings and secrets never go into a commit"
        )


def tester_needed(project, run, ticket):
    """Whether the tester must pass this ticket: the plan says so, or it is the last one, when everything of the night is there."""
    with project.main_settings():
        wanted = next(used.value for used in settings.effective("workflow") if used.setting.key == "require_tester")
    return wanted and (ticket.get("needs_tester", False) or all(t["state"] in ENDED for t in run["tickets"] if t["ref"] != ticket["ref"]))


def why_not(project, run, ticket, tree, last, now):
    """Every reason why this state of the code is not a finished ticket, except for the checks."""
    yield from objections(run, ticket, tree, last, now)
    if now == tree_of(tree, last):
        yield "there are no changes, so there is nothing to finish"
        return
    added = night_packages.added_packages(tree, last, now)
    reviews = night_reviews.read(project.reviews(run), ticket["started"])
    for role, needed in (("surgeon-reviewer", True), ("security-reviewer", bool(added)), ("test-automator", tester_needed(project, run, ticket))):
        if role == "test-automator" and not ticket.get("needs_tester") and night_reviews.cannot_test(reviews, now):
            continue  # nobody can test it here, and the morning report says so
        if wrong := night_reviews.objection(role, reviews, now, needed):
            yield wrong


def finish(project, ref, message, summary="", kind=""):
    run, ticket, tree, last, wrong = begin(project, ref)
    now = tree_now(tree)
    if not one_line(summary):
        wrong.append('say with `--summary "..."` in one short sentence what is better now for the people who use it, without technical words. It is what the user reads in the morning')
    if wrong := wrong + list(why_not(project, run, ticket, tree, last, now)):
        raise Refused(*wrong)
    results = run_checks(tree, run["checks"])
    if failed := [one_line(result["command"]) for result in results if result["exit"]]:
        wrong.append(f"{ref} is not done, because these checks fail: {', '.join(failed)}. Fix the cause, then have it reviewed again")
        latest = project.latest()
        if latest["state"] == "running":  # a round that failed, for `decide`
            row = {"tree": now, "checks": failed}
            project.store({**latest, "tickets": [{**t, "failed": [*t.get("failed", ()), row]} if t["ref"] == ref else t for t in latest["tickets"]]})
    if (after := tree_now(tree)) != now:
        names = git(tree, "diff-tree", "-r", "--name-only", now, after).splitlines()
        wrong.append(f"these files changed while the checks ran, so nobody reviewed them as they are now: {', '.join(names)}. Undo that, or keep it and start a new review")
    if tip(tree, "HEAD") != last:
        wrong.append("the night branch moved while the checks ran, so nothing was committed")
    if wrong:
        raise Refused(*wrong)
    # Not `git commit`: the project's commit hooks could change what was reviewed and checked.
    commit = git(tree, "commit-tree", now, "-p", last, "-m", message.strip() or f"{ref}: {one_line(ticket['title'])}")
    run = project.in_state("running")  # the user may have stopped it meanwhile
    ended = {"state": "finished", "commit": commit, "time": time.time(), "results": results, **{key: value for key, value in (("summary", one_line(summary)), ("kind", kind)) if value}}
    project.store({**run, "last": commit, "tickets": [{**t, **ended} if t["ref"] == ref else t for t in run["tickets"]]})
    move(tree, run["branch"], last, commit)
    note_move(project, run, commit)
    print(f"finished: {ref}, commit {commit[:10]} on {run['branch']}")
    autopilot_board.tell(project, ref, "in_review", f"Autopilot: finished as commit {commit[:10]} on {run['branch']}. All checks passed, and the review is good.")
    return 0


# --- park --------------------------------------------------------------------------


def save_work(tree, run, ticket, question, now, last):
    """The branch that holds exactly this state of the code, or None when there is no work."""
    head = tip(tree, "HEAD")  # the last finished commit, or a commit made by hand, which must not get lost
    empty = head == last and now == tree_of(tree, last)
    first = f"{run['branch']}-parked-" + re.sub(r"\.(?=\.|$|lock$)", "-", ticket["ref"])  # git refuses such names
    name, number, found = first, 1, None
    while commit := tip(tree, f"refs/heads/{name}"):
        if tip(tree, f"{commit}^") == head and (empty or tree_of(tree, commit) == now):
            found = name  # an earlier `park` was cut off after it had saved the work
        number += 1
        name = f"{first}-{number}"
    if found or empty:
        return found
    commit = git(tree, "commit-tree", now, "-p", head, "-m", f"Parked {ticket['ref']}: {one_line(ticket['title'])}\n\n{question}")
    git(tree, "update-ref", f"refs/heads/{name}", commit, "")
    return name


def keep_ignored(project, run, ref, tree):
    """Move new code that git ignores to the run's folder: it is in the way of the next ticket, and can hold secrets. (the folder, [its files])"""
    folder = project.runs / run["id"] / "ignored" / ref
    for path in new_ignored_code(run, tree):
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tree / path, folder / path)
        (tree / path).unlink()
    return folder, sorted(file.relative_to(folder).as_posix() for file in folder.rglob("*") if file.is_file())  # also of a `park` that died


def dependents(tickets, ref):
    """The open tickets that need this one, directly or through others."""
    found = {ref}
    for ticket in tickets:  # needed tickets come first
        if ticket["state"] not in ENDED and found.intersection(ticket["needs"]):
            found.add(ticket["ref"])
    return found - {ref}


def park(project, ref, question):
    run, ticket, tree, last, wrong = begin(project, ref)
    question = question.strip()
    if not question:
        wrong.append("the question is empty, and the user needs to know what to answer")
    if wrong:
        raise Refused(*wrong)
    now = tree_now(tree)
    branch = save_work(tree, run, ticket, question, now, last)
    if tree_now(tree) != now:
        raise Refused("files changed while the work was saved, so nothing was removed. End the helper or command that still writes there, then park again")
    folder, kept = keep_ignored(project, run, ref, tree)
    git(tree, "add", "-A")  # git removes only files that it knows
    git(tree, "read-tree", "--reset", "-u", last)
    git(tree, "update-ref", f"refs/heads/{run['branch']}", last)
    run = project.again(run)  # the user may have stopped it meanwhile
    ended = {ref: {"state": "parked", "question": question, "time": time.time(), "branch": branch, **({"kept": kept} if kept else {})}}
    for other in dependents(run["tickets"], ref):
        ended[other] = {"state": "parked", "waits_for": ref, "time": ended[ref]["time"]}
    project.store({**run, "tickets": [{**t, **ended.get(t["ref"], {})} for t in run["tickets"]]})
    print(f"parked: {ref}. " + (f"Its work is on {branch}" if branch else "It had no changes, so there is no branch"))
    if kept:
        print(f"note: git ignores {', '.join(kept)}, so they are not on a branch. They are kept in {folder}")
    for other in (t for t in run["order"] if t in ended and t != ref):
        print(f"parked too: {other}, because it waits for {ref}")
    if left := git(tree, "status", "--porcelain", "--untracked-files=normal"):
        print(f"note: only the parked work told git to ignore these files, so they show up now: {one_line(left)}. Remove what the next ticket does not need")
    autopilot_board.tell(project, ref, "todo", f"Autopilot: set aside with a question: {question}")
    return 0
