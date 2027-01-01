"""[testing] in firstwright.conf: the limit for test processes, the frameworks, and who is told."""

import json
import os
import re
import sys
from types import SimpleNamespace

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import guard_core
import settings
import testing

AUTO = {"max_test_processes": "auto", "max_browser_processes": "auto", "unit_framework": "auto", "browser_framework": "auto"}
RUNNERS = {
    "Vitest": "`--maxWorkers=8`", "Jest": "`--maxWorkers=8`", "pytest": "`-n 8`", "Playwright": "`--workers=3`",
    "Cypress": "one process", "WebdriverIO": "extends it with `maxInstances: 3`", "Selenium": "Selenium tests: 3",
}


@pytest.fixture
def machine(monkeypatch):
    """Pretend that the computer has these cores and this memory in GB."""

    def be(cores, memory):
        monkeypatch.setattr(testing, "cores", lambda: cores)
        monkeypatch.setattr(testing, "memory", lambda: memory)

    return be


@pytest.fixture
def files(monkeypatch, sandbox):
    for name in [n for n in os.environ if n.startswith(("CLAUDE", "XDG_"))]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(sandbox.home))
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(PLUGIN_ROOT))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(sandbox.project))

    def write(scope, text):
        folder = sandbox.user_config if scope == "user" else sandbox.project_config
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "firstwright.conf").write_text("[testing]\n" + text, encoding="utf-8")

    return write


# --- the numbers -------------------------------------------------------------------


@pytest.mark.parametrize(("cores", "memory", "expected"), [
    (1, 1, (1, 1)),
    (2, 4, (1, 1)),
    (4, 8, (2, 1)),
    (8, 16, (6, 2)),
    (10, 24, (8, 3)),
    (16, 8, (4, 2)),  # much CPU, little memory
    (64, 256, (62, 21)),
    (None, 24, (2, 2)),
    (10, None, (2, 2)),
])
def test_auto_fits_the_computer(machine, cores, memory, expected):
    machine(cores, memory)
    assert testing.limits() == expected


def test_a_number_is_a_fixed_limit_and_auto_for_browsers_stays_below_it(machine):
    machine(10, 24)
    assert testing.limits(20, 12) == (20, 12)
    assert testing.limits(2) == (2, 2)
    assert testing.limits("auto", 5) == (8, 5)


def test_this_computer_can_be_read():
    assert testing.cores() >= 1 and testing.memory() >= 1


@pytest.fixture
def system(monkeypatch, tmp_path):
    """A computer with 16 cores and 32 GB, and the limit files of a container."""
    monkeypatch.setattr(testing, "CGROUP", tmp_path)
    monkeypatch.setattr(testing.os, "sched_getaffinity", lambda pid: set(range(16)), raising=False)
    monkeypatch.setattr(testing.os, "sysconf", {"SC_PHYS_PAGES": 8 * 2**20, "SC_PAGE_SIZE": 4096}.__getitem__)
    return tmp_path


@pytest.mark.parametrize(("cpu", "memory", "expected"), [
    (None, None, (16, 32)),
    ("max 100000", "max", (16, 32)),
    ("250000 100000", str(4 * 2**30), (3, 4)),
    ("50000 100000", str(2**28), (1, 1)),
    ("nonsense", "nonsense", (16, 32)),
])
def test_a_container_counts_with_its_own_share(system, cpu, memory, expected):
    for name, text in (("cpu.max", cpu), ("memory.max", memory)):
        if text:
            (system / name).write_text(text + "\n")
    assert (testing.cores(), testing.memory()) == expected


@pytest.mark.parametrize(("quota", "memory", "expected"), [("200000", str(4 * 2**30), (2, 4)), ("-1", "9223372036854771712", (16, 32))])
def test_an_older_container_counts_too(system, quota, memory, expected):
    for name, text in (("cpu/cpu.cfs_quota_us", quota), ("cpu/cpu.cfs_period_us", "100000"), ("memory/memory.limit_in_bytes", memory)):
        (system / name).parent.mkdir(exist_ok=True)
        (system / name).write_text(text + "\n")
    assert (testing.cores(), testing.memory()) == expected


def test_what_cannot_be_read_is_unknown(system, monkeypatch):
    monkeypatch.setattr(testing.os, "sysconf", lambda name: -1)
    assert testing.memory() is None
    monkeypatch.delattr(testing.os, "sysconf")
    assert testing.memory() is None
    monkeypatch.delattr(testing.os, "sched_getaffinity")
    monkeypatch.setattr(testing.os, "cpu_count", lambda: None)
    assert testing.cores() is None
    assert "cannot be read" in testing.computer()


def test_memory_on_windows(system, monkeypatch):
    import ctypes

    def status(buffer):
        assert buffer[0] == 64 == ctypes.sizeof(buffer)
        buffer[1] = 16 * 2**30
        return 1

    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=SimpleNamespace(GlobalMemoryStatusEx=status)), raising=False)
    assert testing._windows_memory() == 16 * 2**30


# --- who is told -------------------------------------------------------------------


@pytest.mark.parametrize("role", testing.ROLES)
def test_a_helper_gets_the_limit_in_the_form_of_every_runner(machine, role):
    machine(10, 24)
    text = testing.for_helper(role, AUTO)
    for runner, form in RUNNERS.items():
        assert runner in text and form in text, runner
    assert "--concurrency=1" in text and "user's choice" not in text


def test_every_framework_that_can_be_chosen_has_its_form():
    chosen = {c for s in settings.table() if s.key.endswith("_framework") for c in s.choices} - {"auto"}
    assert chosen == {name.lower() for name in RUNNERS}


@pytest.mark.parametrize(("unit", "browser", "said"), [
    ("jest", "auto", "new test setup: jest for unit tests,"),
    ("auto", "cypress", "new test setup: cypress for browser tests,"),
    ("pytest", "selenium", "new test setup: pytest for unit tests and selenium for browser tests,"),
])
def test_a_chosen_framework_is_only_for_new_setups(unit, browser, said):
    text = testing.for_helper("test-automator", {**AUTO, "unit_framework": unit, "browser_framework": browser})
    assert said in text and "keep it, report the difference, and add no second one" in text
    assert "fits the project's language" in text and "no approval to install" in text
    assert said in testing.for_session({**AUTO, "unit_framework": unit, "browser_framework": browser})


def test_the_hooks_pass_it_on_and_the_project_wins(files, run_script):
    files("user", "max_test_processes = 6\nmax_browser_processes = 2\nbrowser_framework = cypress\n")
    files("project", "max_test_processes = 3\n")

    def start(role):
        event = {"session_id": "s", "hook_event_name": "SubagentStart", "agent_id": "a", "agent_type": f"firstwright:{role}"}
        out = run_script("subagent_start.py", event).stdout
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out.strip() else ""

    for role in testing.ROLES:
        text = start(role)
        assert "`--maxWorkers=3`" in text and "`--workers=2`" in text and "cypress for browser tests" in text
    for role in ("surgeon-reviewer", "security-reviewer", "ui-designer"):
        assert "test settings" not in start(role)
    session = run_script("session_start.py", {"hook_event_name": "SessionStart", "session_id": "s", "source": "startup"}).json
    text = session["hookSpecificOutput"]["additionalContext"]
    assert "Test limit: 3 processes, 2 for browsers; divide it between parallel briefs" in text


def test_a_mistake_costs_only_its_own_line(files):
    files("user", "max_test_processes = 6\nunit_framework = jest\n")
    files("project", "max_test_processes = many\nunit_framework = Pytest\n")
    assert settings.test_settings() == {**AUTO, "max_test_processes": 6, "unit_framework": "pytest"}
    [problem] = settings.problems()
    assert ".firstwright/firstwright.conf, line 2: 'max_test_processes' cannot be 'many'" in problem


def test_show_says_what_auto_means_here(files, machine):
    machine(10, 24)
    files("user", "max_browser_processes = AUTO\nmax_test_processes = 4\n")
    shown = "\n".join(settings.lines())
    assert "  max_test_processes: 4 (" in shown
    assert "  max_browser_processes: auto, which is 3 here: 10 CPU cores and 24 GB of memory (" in shown


def test_the_docs_table_shows_what_auto_gives(machine):
    docs = (PLUGIN_ROOT.parent.parent / "docs" / "configuration.md").read_text(encoding="utf-8")
    small, large = re.findall(r"With (\d+) cores, (\d+) GB", docs)
    tests, browser = (re.search(rf"^\| `{key}` \| (?:the|a) .*\| (\d+) \| (\d+) \|$", docs, re.MULTILINE).groups() for key in list(AUTO)[:2])
    for computer, expected in zip((small, large), zip(tests, browser)):
        machine(*map(int, computer))
        assert testing.limits() == tuple(map(int, expected))


@pytest.mark.parametrize(("path", "allowed"), [("wdio.conf.ts", True), ("wdio.local.conf.js", True), ("src/wdio.ts", False), ("app.conf.js", False)])
def test_the_tester_may_write_the_webdriverio_config(tmp_path, path, allowed):
    event = guard_core.NormalizedEvent(
        tool_kind="write", role="test-automator", is_subagent=True, paths=[str(tmp_path / path)], cwd=str(tmp_path), host="claude")
    assert guard_core.decide(event).allowed is allowed
