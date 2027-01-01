"""How many test processes may run at once on this computer, and what the agents are told about tests.

The numbers and frameworks come from [testing] in firstwright.conf; `auto` is worked out here. The
caller passes the settings in, so that settings.py can use this module too.
"""

from __future__ import annotations

import math
import os
import time
from pathlib import Path
from typing import NamedTuple

AUTO = "auto"
UNKNOWN = 2  # the limit when the CPU cores or the memory cannot be read
CGROUP = Path("/sys/fs/cgroup")  # where a Linux container finds its own share, in version 2 or 1 of these files
ROLES = ("fullstack-developer", "test-automator")  # the ones that run test suites


class Limits(NamedTuple):
    tests: int
    browser: int


def _share(*names):
    """The numbers in these limit files of the container; [] without a limit."""
    try:
        return [int(word) for name in names for word in (CGROUP / name).read_text(encoding="ascii").split()]
    except (OSError, ValueError):  # "max" means no limit
        return []


def cores():
    """The CPU cores that this process may use, or None."""
    try:
        count = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):  # only Linux has it
        count = os.cpu_count()
    quota = _share("cpu.max") or _share("cpu/cpu.cfs_quota_us", "cpu/cpu.cfs_period_us")  # -1 means no limit
    if count and len(quota) == 2 and min(quota) > 0:
        count = min(count, math.ceil(quota[0] / quota[1]))
    return count or None


def _windows_memory():
    import ctypes

    status = (ctypes.c_ulonglong * 8)(64)  # MEMORYSTATUSEX: its own size comes first, the whole memory second
    return status[1] if ctypes.windll.kernel32.GlobalMemoryStatusEx(status) else 0


def memory():
    """The computer's memory in whole GB, or None."""
    try:
        if os.name == "nt":
            size = _windows_memory()
        else:
            pages, page = os.sysconf("SC_PHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
            size = pages * page if min(pages, page) > 0 else 0  # -1 means unknown
    except (AttributeError, OSError, ValueError):
        return None
    size = min([size, *_share("memory.max"), *_share("memory/memory.limit_in_bytes")])
    return max(1, round(size / 2**30)) if size > 0 else None


def limits(tests=AUTO, browser=AUTO):
    """The limits for these two settings. `auto` leaves room for the editor, the agents and a dev server."""
    cpu, ram = cores(), memory()
    known = cpu and ram
    if tests == AUTO:
        tests = max(1, min(cpu - 2, ram // 2)) if known else UNKNOWN
    if browser == AUTO:  # each process has a browser of its own
        browser = min(tests, max(1, min(cpu // 3, ram // 4)) if known else UNKNOWN)
    return Limits(tests, browser)


def computer():
    """What `auto` is based on, for people."""
    cpu, ram = cores(), memory()
    if not (cpu and ram):
        return "the CPU cores or the memory of this computer cannot be read"
    return f"{cpu} CPU core{'' if cpu == 1 else 's'} and {ram} GB of memory"


def _chosen(values):
    """The frameworks that the user chose, as text; "" for none."""
    kinds = {"unit": values["unit_framework"], "browser": values["browser_framework"]}
    return " and ".join(f"{name} for {kind} tests" for kind, name in kinds.items() if name != AUTO)


def for_helper(role, values):
    """What a helper that runs tests is told at its start; "" for the others. `values` is {key: value} of [testing]."""
    if role not in ROLES:
        return ""
    tests, browser = limits(values["max_test_processes"], values["max_browser_processes"])
    limit = (
        f"- At most {tests} test process{'' if tests == 1 else 'es'} at once, and at most {browser} in browser tests."
        " A lower number in the brief or the project wins. Put the limit in every test command, in the runner's own form:"
        f" `--maxWorkers={tests}` (Vitest, Jest; Vitest 1 and 2 also need `--minWorkers=1`), `-n {tests}` (pytest, only with pytest-xdist),"
        f" `--workers={browser}` (Playwright). Cypress runs as one process. WebdriverIO has no option for it: when `maxInstances` in its config is above {browser}, leave that file as it is, run a temporary `wdio.limit.conf` beside it that extends it with `maxInstances: {browser}`, and delete that one afterwards."
        f" Selenium tests: {browser}, in the form of the runner that starts them. Any other runner: its own option."
    )
    together = (
        "- The limit counts everything together. Run one test command at a time. When a tool such as Turborepo starts several runners,"
        f" let it start one at a time: `turbo run test --concurrency=1 -- --maxWorkers={tests}`."
    )
    scripts = Path(__file__).parent.as_posix()
    full = (
        f"- Start every full suite with `python3 \"{scripts}/full_run.py\"` before its command, because only one runs at a time on this computer."
        " It can wait 3 minutes, so give it a timeout of 10. Run a suite of more than 5 minutes in the background, with `--wait=60` before the command. Exit code 75 means that nothing ran, so start it again. Single test files go without it."
        f" `check_port.py` is in the same folder."
    )
    lines = ["firstwright test settings for this agent:", limit, together, full]
    if chosen := _chosen(values):
        lines.append(
            f"- The user's choice for a new test setup: {chosen}, when it fits the project's language. It is no approval to install anything:"
            " report the setup commands as a question for the user. When the project already uses another framework for that kind of test,"
            " keep it, report the difference, and add no second one."
        )
    return "\n".join(lines)


def last_runs(times):
    """The newest full runs that passed, from full_run.py's {command: [[when, seconds], ...]}; "" without any."""
    newest = sorted(((entries[-1], command) for command, entries in times.items() if entries), reverse=True)[:3]
    rows = [f"- `{command}`: {seconds:g} s on {time.strftime('%Y-%m-%d', time.localtime(when))}" for (when, seconds), command in newest]
    return "\n".join(["Last full test runs of this project that passed:", *rows]) if rows else ""


def for_session(values):
    """What the main session is told at its start."""
    tests, browser = limits(values["max_test_processes"], values["max_browser_processes"])
    line = f"Test limit: {tests} process{'' if tests == 1 else 'es'}, {browser} for browsers; divide it between parallel briefs."
    chosen = _chosen(values)
    return f"{line}\nThe user's choice for a new test setup: {chosen}, when it fits the language; a project keeps what it already uses. Ask before anything is installed." if chosen else line
