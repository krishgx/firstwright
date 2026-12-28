"""Autopilot's run: keep the plan of a night, prove that the project works where the night happens, start and stop.

Usage, from anywhere in the project:
    autopilot.py save FILE              check the plan (JSON) and write the run
    autopilot.py check                  run the plan's checks in the night worktree, on the starting commit
    autopilot.py show [--json]          the plan and the check results
    autopilot.py discard                remove a planned run, unless its worktree holds work
    autopilot.py start                  start the planned run; only in its worktree, and only when night_hook.py answers
    autopilot.py stop [--reason TEXT]   stop the running one, from any session; deletes nothing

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
import signal
import subprocess
import sys
import tempfile
import time
from collections import deque
from pathlib import Path

import conffile
import fleet
import fwlib
import settings
import worktree_setup
from autopilot_plan import GROUPS, Refused, one_line, read_plan, ticket_text

TAIL = 30  # lines of a failing check
RUN_ID = re.compile(r"\d{4}-\d\d-\d\d(-\d+)?")
PLAN_AGE, SIGN_AGE, SHORTEST = 24 * 3600, 60, 30 * 60  # seconds
MAC = sys.platform == "darwin"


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


class Project:
    """The checkout that the command runs in, and the main checkout, which keeps the runs."""

    def __init__(self, folder=None):
        self.root = fwlib.git_root(Path(folder or Path.cwd()) / "_")
        place = fwlib.handoff_place(self.root) if self.root else None
        if not place:
            raise Refused("this folder is not in a git repository, and autopilot needs one")
        self.main = place[0]
        self.runs = self.main / ".firstwright" / "autopilot"
        self.trees = self.main / ".claude" / "worktrees"  # Claude Code enters a worktree there without asking

    def tree(self, run_id):
        return self.trees / f"night-{run_id}"

    def sign(self, run):
        """Where the night hook shows that it saw the start command."""
        return self.runs / run["id"] / "sign.json"

    def every(self):
        """[(run.json, the run, or None when the file cannot be read)]"""
        found = []
        for file in self.runs.glob("[0-9]*/run.json"):
            run = fwlib._read_json(file)
            good = run.get("state") and run.get("id") == file.parent.name and RUN_ID.fullmatch(run["id"])
            found.append((file, run if good else None))
        return found

    def latest(self):
        """The newest run, or None."""
        found = self.every()
        for file, run in found:
            if not run:
                raise Refused(f"{file} cannot be read; repair it, or set it aside with `stop`")
        return max((run for _, run in found), key=lambda run: (run["id"][:10], int(run["id"][11:] or 1)), default=None)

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
        "id": run_id, "state": "planned", "saved": time.time(), "base": base, "branch": f"night/{run_id}",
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
    run["worktree"] = {"path": str(tree), "base": run["base"], "ready": False}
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


# --- start and stop ----------------------------------------------------------------


def next_time(clock, now):
    """When the clock shows this time next, in seconds since 1970."""
    day, (hour, minute) = time.localtime(now), map(int, clock.split(":"))
    ends = [time.mktime((day.tm_year, day.tm_mon, day.tm_mday + later, hour, minute, 0, 0, 0, -1)) for later in (0, 1)]
    return next(end for end in ends if end > now)


def take_sign(project, run, now):
    """What is wrong with the sign that the night hook left for this command, or "". A sign counts once."""
    file, session = project.sign(run), os.environ.get("CLAUDE_CODE_SESSION_ID")
    sign = fwlib._read_json(file)
    file.unlink(missing_ok=True)
    when = sign.get("time")
    if not session or sign.get("session") != session or not isinstance(when, (int, float)) or not 0 <= now - when <= SIGN_AGE:
        return "the night hook did not answer, so nothing would guard the night. The user calls /firstwright:autopilot again in this session"
    if (mode := sign.get("mode")) != "auto":
        return f"the session is in the permission mode {mode!r}, and the night needs auto mode. The user switches it (shift+tab), never the session"
    return ""


def why_not(project, run, now, ends):
    """Every reason why this run cannot start now."""
    tree, base, checked = project.tree(run["id"]), run["base"], run["checked"]
    if not checked or checked["commit"] != base or any(result["exit"] for result in checked["results"]):
        yield "the checks have not passed on the starting commit; run `check`"
    if now - run.get("saved", 0) > PLAN_AGE:
        yield "the plan is more than 24 hours old; go through it with the user and save it again"
    if project.root != os.path.realpath(tree):
        yield f"this command does not run in the night worktree; enter {tree} first"
    if not own_tree(tree, run["branch"]):
        yield f"{tree} is not on the branch {run['branch']}"
    elif tip(tree, "HEAD") != base:
        yield f"{tree} is not at the commit {base[:10]} that this plan starts from"
    elif changed := git(tree, "status", "--porcelain", "--untracked-files=normal"):
        yield f"{tree} has changes: {changed}"
    if ends - now < SHORTEST:
        yield f"the stop time {run['stop_at']} is less than 30 minutes away"
    settings.load_options(session=os.environ.get("CLAUDE_CODE_SESSION_ID"))  # only hooks get the plugin options
    if fwlib.option("guard") != "enforce":
        yield "the setting `guard` is not `enforce`, so helpers would only be warned. The user sets it to `enforce`, never the session"
    if wrong := take_sign(project, run, now):
        yield wrong


def caffeinate(seconds):
    return ["caffeinate", "-i", "-t", str(seconds)]


def launch(command):
    """The pid of a new process that outlives this one."""
    return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True).pid


def output_of(*command):
    try:
        return subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=5, check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def on_battery():
    return "Battery Power" in output_of("pmset", "-g", "batt")


def command_of(pid):
    return output_of("ps", "-p", str(pid), "-o", "args=").split()


def keep_awake(seconds):
    """What `let_sleep` needs, or None when this system cannot be kept awake."""
    if not MAC:
        return None
    try:
        return {"pid": launch(caffeinate(seconds)), "seconds": seconds}
    except OSError:
        return None


def let_sleep(awake):
    """End this run's own caffeinate. Its pid can belong to another process by now, so the whole command must match."""
    now = command_of(awake["pid"]) if awake else []
    if not now or [os.path.basename(now[0]), *now[1:]] != caffeinate(awake["seconds"]):
        return False
    try:
        os.kill(awake["pid"], signal.SIGTERM)
    except ProcessLookupError:
        return False
    return True


def start(project):
    run, now = project.planned(), time.time()
    ends = next_time(run["stop_at"], now)
    if reasons := list(why_not(project, run, now, ends)):
        raise Refused(*reasons)
    awake = keep_awake(int(ends - now))
    try:
        project.store({**run, "state": "running", "session": os.environ["CLAUDE_CODE_SESSION_ID"], "started": now, "ends": ends, "awake": awake})
    except BaseException:
        let_sleep(awake)
        raise
    print(f"started: the run {run['id']}, until {run['stop_at']}")
    if not awake:
        print("warning: this computer cannot be kept awake from here, so the user turns off its sleep for the night")
    elif on_battery():
        print("warning: this Mac runs on battery. Plug it in, and leave the lid open")
    os.environ["CLAUDE_PROJECT_DIR"] = str(project.main)  # a fleet.conf that is not in git is only there
    crew = fleet.load()
    if elsewhere := [name for role, name in fleet.names().items() if fleet.outside(crew, role)]:
        print(f"warning: the fleet preset {crew.preset} gives {', '.join(elsewhere)} to another tool. At night the built-in Claude helper is used")
    return 0


def stop(project, reason):
    broken = [file for file, run in project.every() if not run]
    for file in broken:
        aside = file.with_name(f"run.broken-{time.time_ns()}.json")
        os.replace(file, aside)
        print(f"set aside: {aside}, because it cannot be read. If that run kept this computer awake, that ends by itself at its stop time")
    run = project.latest()
    if not run or run["state"] != "running":
        if broken:
            return 0
        raise Refused(f"nothing to stop: the run {run['id']} is {run['state']}" if run else "nothing to stop: there is no run")
    project.store({**run, "state": "stopped", "stopped": time.time(), "reason": reason})
    let_sleep(run.get("awake"))
    print(f"stopped: the run {run['id']}. Its work stays on {run.get('branch')}")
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
    sub.add_parser("start", help="start the planned run")
    sub.add_parser("stop", help="stop the running one").add_argument("--reason", default="", help="why, for the report")
    args = parser.parse_args(argv)
    try:
        project = Project()
        conffile.refuse_outside(project.main, project.runs, project.trees)
        os.environ["CLAUDE_PROJECT_DIR"] = project.root  # for the settings and worktree_setup.py
        if args.cmd == "start":
            return start(project)
        if args.cmd == "stop":
            return stop(project, args.reason)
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
