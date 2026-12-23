"""Processes for live_checks.py: start one, end it with everything it started, and drive Codex's start screen."""

from __future__ import annotations

import contextlib
import fcntl
import os
import pty
import re
import select
import signal
import struct
import subprocess
import tempfile
import termios
import threading
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import NamedTuple

# Seconds.
COMMAND_LIMIT = 120
SCREEN_WAIT, SETTLE, QUIET, KEY_WAIT, SAVE_WAIT = 40, 3, 0.7, 3, 3


class Stop(Exception):
    """The remaining checks cannot run; the message says why."""


# --- starting and ending ------------------------------------------------------

RUNNING = {}  # mark: process
LOCK = threading.Lock()
STOPPED = threading.Event()


class Result(NamedTuple):
    code: int | None  # None after the time limit
    out: str
    err: str

    @property
    def text(self):
        return f"{self.out}\n{self.err}"

    @property
    def ending(self):
        return f"{'time limit reached' if self.code is None else f'exit code {self.code}'}: {self.text.strip()[-200:] or 'no output'}"


def child_env(**extra):
    """The user's environment without what another agent session or a git hook left in it."""
    left_out = ("CLAUDE", "CODEX_", "FIRSTWRIGHT_", "GIT_", "PLUGIN_ROOT")
    return {**{key: value for key, value in os.environ.items() if not key.startswith(left_out)}, **extra}


def marked(mark):
    """Processes with this mark in their environment, also those that left the process group."""
    if os.path.exists("/proc/self/environ"):
        found = []
        for path in Path("/proc").glob("[0-9]*/environ"):
            with contextlib.suppress(OSError):  # it ended, or belongs to another user
                if mark.encode() in path.read_bytes():
                    found.append(int(path.parent.name))
        return found
    rows = subprocess.run(["ps", "axeww", "-o", "pid=,command="], capture_output=True, text=True, errors="replace", check=False)
    return [int(row.split()[0]) for row in rows.stdout.splitlines() if mark in row]


def with_descendants(pids):
    """These processes and all below them. macOS hides the environment of its own programs, like /bin/sleep, so no mark shows."""
    rows = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, check=False).stdout.splitlines()
    pairs, found = [tuple(map(int, row.split())) for row in rows], list(pids)
    for parent in found:  # grows while it runs
        found += [pid for pid, above in pairs if above == parent and pid not in found]
    return found


def kill(pids):
    for pid in pids:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)


def kill_tree(proc):
    # Before the first kill, because a process whose parent ended is no longer below it.
    below = with_descendants([proc.pid])[1:] if proc.returncode is None else []
    with contextlib.suppress(ProcessLookupError, PermissionError):  # macOS gives the second for an ended group
        os.killpg(proc.pid, signal.SIGKILL)
    kill(below)


def stop_all():
    """End what runs now, in any thread, and let nothing new start."""
    with LOCK:
        STOPPED.set()
        for proc in list(RUNNING.values()):
            kill_tree(proc)


@contextlib.contextmanager
def stops_held_back():
    """Ctrl+C and the other stop signals wait until the end of the block. They reach only the main thread."""
    held, before = [], {}
    try:
        if threading.current_thread() is threading.main_thread():
            for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                if callable(signal.getsignal(number)):  # an ignored signal stays ignored
                    before[number] = signal.signal(number, lambda number, _: held.append(number))
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)
        for number in held[:1]:
            before[number](number, None)


@contextlib.contextmanager
def started(command, env, **options):
    """A process in a group of its own. At the end it and everything it started are ended.

    One case is not found: a program of macOS itself, in a group of its own, whose parent has already ended.
    """
    mark = uuid.uuid4().hex
    try:
        with stops_held_back(), LOCK:  # so that a stop cannot lose a process that is just starting
            if STOPPED.is_set():
                raise Stop("the run was stopped")
            RUNNING[mark] = subprocess.Popen(command, env={**env, "FIRSTWRIGHT_LIVE_CHECK": mark}, start_new_session=True, **options)
        yield RUNNING[mark]
    finally:
        if mark in RUNNING:
            end(mark)


def end(mark):
    """End the process with this mark and everything it started."""
    kill_tree(RUNNING[mark])
    RUNNING[mark].wait()
    for _ in range(20):  # again, in case one of them just started another
        pids = marked(mark)
        if not pids:
            break
        kill(with_descendants(pids))
        time.sleep(0.05)
    del RUNNING[mark]


def run(command, cwd, env, limit=None):
    # Files instead of pipes, because a process that is left behind can keep a pipe open.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with started(command, env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err) as proc:
            try:
                code = proc.wait(limit or COMMAND_LIMIT)
            except subprocess.TimeoutExpired:
                code = None
        texts = []
        for file in (out, err):
            file.seek(0)
            texts.append(file.read().decode("utf-8", "replace"))
    return Result(code, *texts)


# --- Codex's own approval screen ----------------------------------------------

# What Codex asks a terminal, and an answer: cursor position, device, text color, background color.
ANSWERS = {
    b"\x1b[6n": b"\x1b[1;1R", b"\x1b[c": b"\x1b[?62;c",
    b"\x1b]10;?": b"\x1b]10;rgb:ffff/ffff/ffff\x1b\\", b"\x1b]11;?": b"\x1b]11;rgb:0000/0000/0000\x1b\\",
}
TERMINAL_CODES = re.compile(rb"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[()].|\x1b.")


class Screen:
    """The terminal that Codex's start screen runs in."""

    def __init__(self, terminal):
        self.terminal, self.raw, self.answered, self.changed = terminal, b"", Counter(), time.monotonic()

    def wait(self, limit, done):
        """Read and answer until done() is true; False when the limit is reached or Codex ended."""
        end = time.monotonic() + limit
        while not done():
            if time.monotonic() > end:
                return False
            if select.select([self.terminal], [], [], 0.05)[0]:
                try:
                    data = os.read(self.terminal, 65536)
                except OSError:  # Linux: the other side is closed
                    data = b""
                if not data:
                    return done()
                self.raw += data
                self.changed = time.monotonic()
                for question, answer in ANSWERS.items():
                    while self.raw.count(question) > self.answered[question]:
                        os.write(self.terminal, answer)
                        self.answered[question] += 1
        return True

    def text(self):
        return TERMINAL_CODES.sub(b" ", self.raw).decode("utf-8", "replace")

    def shows(self, words):
        # Without spaces, because Codex can move the cursor instead of printing one.
        return "".join(words.split()) in "".join(self.text().split())

    def is_quiet(self):
        return time.monotonic() - self.changed > QUIET


def approve_on_screen(project, env):
    """Pick "Trust all and continue". Returns what happened; only approval_state shows whether it worked."""
    terminal, codex_side = pty.openpty()
    try:
        fcntl.ioctl(codex_side, termios.TIOCSWINSZ, struct.pack("HHHH", 48, 150, 0, 0))
        with started(
            ["codex", "-C", str(project), "-s", "workspace-write"], {**env, "TERM": "xterm-256color"}, cwd=project,
            stdin=codex_side, stdout=codex_side, stderr=codex_side, preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
        ):
            os.close(codex_side)
            codex_side = None
            screen = Screen(terminal)
            if not screen.wait(SCREEN_WAIT, lambda: screen.shows("Hooks need review")):
                return f"the hooks screen did not appear; last text: {' '.join(screen.text().split())[-160:]}"
            screen.wait(SETTLE, screen.is_quiet)  # a key that comes too early is lost
            before = len(screen.raw)
            os.write(terminal, b"\x1b[B")
            if not screen.wait(KEY_WAIT, lambda: len(screen.raw) > before):
                return "the hooks screen did not react to the arrow key"
            screen.wait(SETTLE, screen.is_quiet)
            os.write(terminal, b"\r")
            screen.wait(SAVE_WAIT, lambda: False)
            return "the second choice was picked on the hooks screen"
    except OSError as error:
        return f"the screen closed: {error}"
    finally:
        os.close(terminal)
        if codex_side is not None:
            os.close(codex_side)
