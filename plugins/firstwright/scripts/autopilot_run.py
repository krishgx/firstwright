"""What all parts of autopilot share: where the runs are, git, the exact state of a worktree, running the checks,
and keeping the computer awake."""

from __future__ import annotations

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
from contextlib import contextmanager
from pathlib import Path

import full_run
import fwlib
from autopilot_plan import Refused, one_line

TAIL = 30  # lines of a failing check
SHORTEST = 30 * 60  # seconds before the stop time in which nothing new starts
MAC = sys.platform == "darwin"
RUN_ID = re.compile(r"\d{4}-\d\d-\d\d(-\d+)?")


def today():
    return time.strftime("%Y-%m-%d")


def git(folder, *args, check=True, env=None):
    """The output of a git command; without `check`, "" when it fails."""
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, encoding="utf-8", errors="replace", env=env, check=False)
    if done.returncode and check:
        raise Refused(f"git {args[0]} failed: {done.stderr.strip()}")
    return "" if done.returncode else done.stdout.rstrip()


def tip(folder, ref):
    return git(folder, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)


def own_tree(tree, branch):
    """Whether the folder is a worktree on this branch."""
    top = git(tree, "rev-parse", "--show-toplevel", check=False) if tree.is_dir() else ""
    return bool(top) and os.path.samefile(top, tree) and git(tree, "symbolic-ref", "--short", "HEAD", check=False) == branch


def current(run):
    """The ticket that is being built, or None."""
    return next((ticket for ticket in run["tickets"] if ticket["state"] == "building"), None)


def tree_now(folder, without=""):
    """The git tree id of the files as they are now, with new ones that git does not ignore. The index stays as it is."""
    if not (Path(folder) / ".git").exists():  # else git would take the checkout around it
        raise Refused(f"the night worktree {folder} is missing")
    index = Path(folder, git(folder, "rev-parse", "--git-path", "index"))
    with tempfile.TemporaryDirectory() as temp:
        copy = Path(temp, "index")
        if index.exists():
            shutil.copy2(index, copy)  # with its time, by which git knows which files it must read again
        env = {**os.environ, "GIT_INDEX_FILE": str(copy)}
        git(folder, "add", "-A", env=env)
        if without:
            git(folder, "rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", without, env=env)
        return git(folder, "write-tree", env=env)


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

    @contextmanager
    def main_settings(self):
        """The settings and the board of the main checkout: a night worktree has only what is in git."""
        before = dict(os.environ)
        os.environ["CLAUDE_PROJECT_DIR"] = str(self.main)
        try:
            yield
        finally:
            for name in set(os.environ) - set(before):
                del os.environ[name]
            os.environ.update(before)

    def sign(self, run):
        """Where the night hook shows that it saw the start command."""
        return self.runs / run["id"] / "sign.json"

    def reviews(self, run):
        """Where the helper hooks record the reviews."""
        return self.runs / run["id"] / "reviews.jsonl"

    def report_read(self, run):
        """The mark that the user has seen how the run ended."""
        return self.runs / run["id"] / "report-read"

    def every(self):
        """[(run.json, the run, or None when the file cannot be read)]"""
        found = []
        for file in self.runs.glob("[0-9]*/run.json"):
            run = fwlib._read_json(file)
            good = run.get("state") and run.get("id") == file.parent.name and RUN_ID.fullmatch(run["id"])
            found.append((file, run if good else None))
        return found

    def latest(self, started=False):
        """The newest run, or None. With `started`, one that is only planned does not count."""
        found = self.every()
        for file, run in found:
            if not run:
                raise Refused(f"{file} cannot be read; repair it, or set it aside with `stop`")
        return max((run for _, run in found if not started or run["state"] != "planned"), key=lambda run: (run["id"][:10], int(run["id"][11:] or 1)), default=None)

    def again(self, run):
        """This run as it is stored now."""
        return fwlib._read_json(self.runs / run["id"] / "run.json") or run

    def in_state(self, state):
        """The newest run, which must be in this state."""
        run = self.latest()
        if not run:
            raise Refused("there is no run; save a plan first")
        if run["state"] != state:
            raise Refused(f"the run {run['id']} is {run['state']}, and this works only for a {state} one")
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


def result_line(result):
    outcome = f"failed (exit {result['exit']})" if result["exit"] else "passed"
    return f"{outcome}: {one_line(result['command'])} ({result['seconds']} s)"


def run_checks(tree, commands):
    """Run every check in the worktree, print how it went, and return the results."""
    with full_run.turn("the checks of an autopilot night", minutes=5):  # after that it goes on anyway: a night must not stand still
        return _run_checks(tree, commands)


def _run_checks(tree, commands):
    results, env = [], {**os.environ, "CLAUDE_PROJECT_DIR": str(tree), full_run.INSIDE: "1"}
    for command in commands:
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
    return results


# --- awake -------------------------------------------------------------------------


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
