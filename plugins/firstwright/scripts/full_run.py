"""Run a full test suite when it is its turn: one at a time on this computer. Also remembers how long it took.

Usage:
  full_run.py [--wait=MINUTES] COMMAND [ARGUMENT ...]

All projects, worktrees and sessions of this user share the turn. The system itself takes it back when
this program ends in any way, so a run that crashed or was killed never blocks the next one.

Exit codes: those of the command, and
  75   another full run was still going on after the wait; nothing ran
  127  the command was not found
"""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import signal
import statistics
import subprocess
import sys
import time
from pathlib import Path

import fwlib
import night_reviews

WAIT = 3  # minutes; the longest command of a helper gets 10, and the run itself needs the rest
BUSY = 75
INSIDE = "FIRSTWRIGHT_FULL_RUN"  # set for the command, so that a full run inside a full run does not wait for itself
KEPT = 5  # times per command
SLOWER, AT_LEAST = 1.25, 5  # a run is slower from 25% and 5 seconds on
BYTE = 1 << 30  # Windows locks a byte for reading too, so take one behind the text


def folder():
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "firstwright"


def say(text):
    print(f"firstwright: {text}", file=sys.stderr, flush=True)


def ago(seconds):
    return f"{round(seconds)} s" if seconds < 100 else f"{round(seconds / 60)} min"


# --- the turn ----------------------------------------------------------------------


def _lock(file):
    """Take the lock, or return False while another program has it. Raises OSError where locks do not work."""
    try:
        if os.name == "nt":
            import msvcrt

            file.seek(BYTE)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        return False
    return True


def _owner(file):
    """What the run that has the turn wrote about itself."""
    try:
        file.seek(0)
        owner = json.loads(file.read() or "{}")
        return f"`{' '.join(owner['command'].split())[:200]}` in {owner['folder']}, started {ago(time.time() - owner['time'])} ago"
    except (OSError, ValueError, KeyError, TypeError):
        return "one that has just started"


@contextlib.contextmanager
def turn(command, minutes=WAIT, every=60, pause=1):
    """Yields True when this run may start, and False when another one is still going on after these minutes."""
    if os.environ.get(INSIDE):
        yield True
        return
    try:
        folder().mkdir(parents=True, exist_ok=True)
        file = open(folder() / "full-run.lock", "a+", encoding="utf-8")  # noqa: SIM115 - closed below
    except OSError as exc:
        say(f"cannot see whether another full test run is going on ({exc.strerror}), so this one starts at once.")
        yield True
        return
    with file:
        end, told = time.monotonic() + minutes * 60, None
        try:
            while not (mine := _lock(file)) and time.monotonic() < end:
                if told is None or time.monotonic() - told >= every:
                    say(f"waiting, because only one full test run goes on at a time. Now: {_owner(file)}.")
                    told = time.monotonic()
                time.sleep(pause)
            if mine:
                file.seek(0)
                file.truncate()
                json.dump({"command": command, "folder": os.getcwd(), "time": time.time(), "pid": os.getpid()}, file)
                file.flush()
        except OSError as exc:
            say(f"this disk has no locks ({exc.strerror}), so the full test run starts at once.")
            mine = True
        yield mine


# --- the times ---------------------------------------------------------------------


def _times_file():
    return folder() / "test-times.json"


def _project(where=None):
    """Worktrees of a project share its times."""
    where = where or os.getcwd()
    return os.path.realpath(night_reviews.main_of(where) or where)


def times(where=None):
    """{command: [[when, seconds], ...]} of the full runs of this project that passed, the newest last."""
    found = fwlib._read_json(_times_file()).get(_project(where))
    return found if isinstance(found, dict) else {}


def remember(command, seconds):
    """Keep the time of a run that passed. Returns a sentence when it was clearly slower than before, or ""."""
    everything, project = fwlib._read_json(_times_file()), _project()
    mine = times()
    before = [entry[1] for entry in mine.get(command, [])][-3:]
    mine[command] = [*mine.get(command, []), [round(time.time()), round(seconds, 1)]][-KEPT:]
    with contextlib.suppress(OSError):
        fwlib.write_atomic(_times_file(), json.dumps({**everything, project: mine}, indent=1))
    usual = statistics.median(before) if before else seconds
    if seconds >= usual * SLOWER and seconds - usual >= AT_LEAST:
        return f"That is {round((seconds / usual - 1) * 100)}% slower than the {ago(usual)} of before. Find the cause."
    return ""


# --- the command -------------------------------------------------------------------


def run(argv):
    """The command's exit code. A signal to this program goes on to the command, and the turn ends with both."""
    try:
        child = subprocess.Popen(argv, env={**os.environ, INSIDE: "1"})
    except OSError as exc:
        say(f"cannot start {argv[0]}: {exc.strerror}.")
        return 127
    for name in ("SIGTERM", "SIGHUP", "SIGINT"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda number, _frame: child.send_signal(number))
    code = child.wait()
    return 128 - code if code < 0 else code


def main(argv=None):
    argv, minutes = list(sys.argv[1:] if argv is None else argv), WAIT
    if argv and argv[0].startswith("--wait="):
        try:
            minutes = max(0, float(argv.pop(0).partition("=")[2]))
        except ValueError:
            argv = []
    if argv[:1] == ["--"]:
        argv = argv[1:]
    if not argv or argv[0].startswith("-"):
        print("usage: full_run.py [--wait=MINUTES] COMMAND [ARGUMENT ...]", file=sys.stderr)
        return 2
    command = shlex.join(argv)
    with turn(command, minutes) as mine:
        if not mine:
            say(f"still waiting after {minutes:g} min, so nothing ran. Start this again later.")
            return BUSY
        start = time.monotonic()
        code = run(argv)
        seconds = time.monotonic() - start
    slower = "" if code else remember(command, seconds)
    say(f"the full run took {ago(seconds)} and ended with exit code {code}." + (f" {slower}" if slower else ""))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
