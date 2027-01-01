"""What the reviewers and the tester said at night: the plugin's helper hooks record it, `autopilot.py finish` reads it.

`reviews.jsonl` in the run's folder gets one line when a reviewer starts and one each time it stops, with the
exact state of the night worktree at that moment. So the session cannot claim a review that did not happen.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import fwlib

GOOD = {"surgeon-reviewer": "SHIP", "security-reviewer": "PASS", "test-automator": "PASS"}  # the only verdict of each that lets a ticket pass


def verdict(report):
    """What the last line that starts with `VERDICT:` says, or ""."""
    marks = " \t*_`#>"  # some write it in bold or as a heading
    lines = [line.strip(marks) for line in report.splitlines()] if isinstance(report, str) else []
    return next((line[len("VERDICT:"):].strip(marks) for line in reversed(lines) if line.startswith("VERDICT:")), "")


def main_of(folder):
    """The main checkout of a folder's project, or None. Reads files instead of asking git, which can be slow."""
    root = fwlib.git_root(Path(folder) / "_")
    link = Path(root, ".git") if root else None
    if not link or link.is_dir():
        return root and Path(root)
    try:
        own = Path(root, link.read_text(encoding="utf-8").partition("gitdir:")[2].strip())
        shared = Path(os.path.realpath(own / (own / "commondir").read_text(encoding="utf-8").strip()))
    except (OSError, UnicodeError):
        shared = Path()
    if shared.name == ".git":
        return shared.parent
    place = fwlib.handoff_place(root)
    return place and place[0]


def runs_exist(folder):
    main = main_of(folder)
    return bool(main) and Path(main, ".firstwright", "autopilot").is_dir()


def record(payload, event):
    """Note that a reviewer of this session's run starts or stops. Never raises: without the line, `finish` refuses."""
    try:
        role = fwlib.agent_role(payload.get("agent_type"))
        folder = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd")
        if role not in GOOD or not folder or not runs_exist(folder):
            return
        import autopilot_run  # only a project with runs needs it

        project = autopilot_run.Project(folder)
        run = project.latest()
        if not run or run["state"] != "running" or run["session"] != payload["session_id"]:
            return
        line = {"event": event, "agent": payload["agent_id"], "role": role, "time": time.time(), "tree": None}
        if event == "stop":
            line["verdict"] = verdict(payload.get("last_assistant_message"))
        try:
            line["tree"] = autopilot_run.tree_now(project.tree(run["id"]))
        except (autopilot_run.Refused, OSError):
            pass  # the line still counts, so an earlier stop of this reviewer does not
        with open(project.reviews(run), "a", encoding="utf-8") as file:
            file.write(json.dumps(line) + "\n")
    except Exception:  # noqa: BLE001, S110 - a helper hook never fails because of the night
        pass


def found_something(review):
    """Whether a reviewer sent the ticket back. A tester that could not test, because a tool is missing, found nothing."""
    return bool(review["verdict"]) and review["verdict"] != GOOD[review["role"]] and not blocked(review)


def blocked(review):
    return review["role"] == "test-automator" and review["verdict"].startswith("BLOCKED")


def cannot_test(reviews, tree):
    """Whether the newest tester of this state was blocked, and no tester of it found something."""
    here = [r for r in reviews if r["role"] == "test-automator" and r["start"] == r["end"] == tree]
    return bool(here) and blocked(here[-1]) and not any(map(found_something, here))


def lines(file):
    """The lines of a `.jsonl` file of the night, without those that cannot be read."""
    found = []
    for text in file.read_text(encoding="utf-8", errors="replace").splitlines() if file.exists() else ():
        try:
            line = json.loads(text)
        except ValueError:
            continue
        if isinstance(line, dict) and isinstance(line.get("time"), (int, float)):
            found.append(line)
    return found


def read(file, since):
    """The complete reviews that started at or after this time, the one that stopped last at the end."""
    found = {}
    for line in lines(file):
        try:
            earlier = found.pop(line["agent"], None)
            if line["event"] == "start":
                found[line["agent"]] = {"role": line["role"], "time": line["time"], "start": line["tree"]}
            elif earlier:
                found[line["agent"]] = {**earlier, "end": line["tree"], "verdict": line["verdict"]}
        except (KeyError, TypeError):
            continue
    return [review for review in found.values() if "end" in review and review["time"] >= since]


def objection(role, reviews, tree, needed=True):
    """Why the reviews of this role do not let this state of the code pass, or "". Once the role looked at the ticket, it is needed."""
    name, good = f"firstwright:{role}", GOOD[role]
    own = [review for review in reviews if review["role"] == role]
    here = [review for review in own if review["start"] == review["end"] == tree]
    if here:
        said = here[-1]["verdict"]
        if said == good:
            return ""
        if not said:
            return f"the last review by {name} has no line that starts with `VERDICT:`. Start a new review"
        return f"{name} says {said!r}, and only {good!r} counts. Fix what it found, then start a new review"
    if own:
        return f"the code changed during or after the last review by {name}, so nobody reviewed it as it is now. Start a new review and change nothing until `finish`"
    if not needed:
        return ""
    return f"there is no review of this ticket by {name}. Start one, and change nothing until `finish`"
