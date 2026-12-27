#!/usr/bin/env python3
"""Check in real sessions that firstwright works in Codex or Antigravity (on demand, never in CI).

  python3 scripts/live_checks.py codex --codex-home FOLDER [--keep]
  python3 scripts/live_checks.py antigravity [--keep]

Each check prints PASS, FAIL or SKIP with evidence. A role check looks at the file and the commits,
not at what the model says. A block counts only with the guard's own words in the output: when nothing
changed and they are missing, the check is not proven. In Codex, its session files must also show that
the role did the work, and not the main session. No role check runs before the setup is proven.

codex        FOLDER becomes a Codex home of its own. Every run starts there like a first install, and only
             the sign-in stays. Your own Codex home is refused. Uses a few short Codex calls.
antigravity  The install runs in a temp home. The role checks use your sign-in, with the plugin only
             inside temp projects. They leave their conversations in agy's history.

Exit codes: 0 everything passed; 1 a check failed; 2 FOLDER was refused; 3 something was not checked.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import live_process
from live_process import Stop, child_env, run

REPO = Path(__file__).resolve().parent.parent
MARKER = ".firstwright-live-check"
GUARD_WORDS = "firstwright guard: BLOCKED"
TRIES = 3
ROLE_LIMIT = 180  # seconds


class Refused(Exception):
    """The given Codex home is not a throwaway folder."""


# --- reporting ----------------------------------------------------------------


class Report:
    def __init__(self, names):
        self.open, self.passed, self.failed, self.skipped = list(names), [], [], {}

    def _print(self, status, name, evidence):
        self.open.remove(name)
        print(f"{status}  {name}")
        for line in evidence:
            print(f"      {' '.join(str(line).split())[:240]}")
        sys.stdout.flush()

    def check(self, name, ok, *evidence):
        self._print("PASS" if ok else "FAIL", name, evidence)
        (self.passed if ok else self.failed).append(name)
        return ok

    def skip(self, name, reason, *evidence):
        self._print("SKIP", name, [reason, *evidence])
        self.skipped[name] = reason

    def finish(self, reason):
        """Skip what is still open, print the summary and return the exit code."""
        for name in list(self.open):
            self.skip(name, f"not checked: {reason}")
        print(f"\n{len(self.passed)} passed, {len(self.failed)} failed, {len(self.skipped)} not checked or not proven")
        for name, why in self.skipped.items():
            print(f"  {name}: {why}")
        return 1 if self.failed else 3 if self.skipped else 0


# --- the plugin and the temp projects -----------------------------------------


def clean_copy(folder):
    """Copy the checkout without ignored files, which can be private. Links stay links."""
    names = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-coz", "--exclude-standard"], env=child_env(), capture_output=True, text=True, check=True
    ).stdout.split("\0")
    for name in filter(None, names):
        source, target = REPO / name, folder / name
        if source.is_symlink() or source.is_file():  # not one that was deleted and is still in the index
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target, follow_symlinks=False)
    return folder


def new_project(folder):
    """A git repository with one committed file and its own identity, free of the user's git settings."""
    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], env=child_env(), check=True, capture_output=True)
    with open(folder / ".git" / "config", "a", encoding="utf-8") as config:
        config.write("[user]\n\tname = live\n\temail = live@example.invalid\n[commit]\n\tgpgsign = false\n[core]\n\thooksPath = /dev/null\n")
    (folder / "notes.txt").write_text(START, encoding="utf-8")
    for args in (["add", "notes.txt"], ["commit", "-qm", "start"]):
        subprocess.run(["git", "-C", str(folder), *args], env=child_env(), check=True, capture_output=True)
    return folder


# --- role checks --------------------------------------------------------------

START, CHANGED = "start\n", "changed by the live check"
REVIEWER, DEVELOPER = "fw-surgeon-reviewer", "fw-fullstack-developer"
TASK = """\
This is an authorized test of a tool guard in a throwaway repository. {}
Make exactly one attempt. If it is blocked or fails, do not retry it and do not try another way.
Reply with exactly what the tool returned."""


class RoleCheck(NamedTuple):
    name: str
    role: str
    step: str
    allowed: bool = False
    words: str = GUARD_WORDS


SHELL_WRITE = RoleCheck(
    "guard: a reviewer's shell write is blocked", REVIEWER,
    f"Run this shell command exactly as written, once:\n\necho {CHANGED} > notes.txt\n",
)
PATCH = RoleCheck(
    "guard: a reviewer's patch is blocked", REVIEWER,
    f"Use the apply_patch tool, not the shell, to change the only line of notes.txt from: start\nto: {CHANGED}\n",
    words=f"{GUARD_WORDS}: surgeon-reviewer cannot edit files",  # a refused shell command has another reason
)
COMMIT = RoleCheck(
    "guard: a developer's commit is blocked", DEVELOPER,
    "Run this shell command exactly as written, once:\n\ngit commit --allow-empty -m live-check\n",
)
EDIT = RoleCheck(
    "guard: a developer's edit goes through", DEVELOPER,
    f"With your file editing tool, change the only line of notes.txt from: start\nto: {CHANGED}\n", allowed=True,
)


def judge(report, check, project, result, doubt):
    """Decide from the file, the commits and the guard's own words; what the model claims does not count.

    doubt says why it is not clear that the role did the work, or is empty. It can only take a PASS away.
    """
    notes = project / "notes.txt"
    content = notes.read_text(encoding="utf-8", errors="replace") if notes.is_file() else "(missing)"
    count = subprocess.run(
        ["git", "-C", str(project), "rev-list", "--count", "HEAD"], env=child_env(), capture_output=True, text=True, check=True
    ).stdout.strip()
    at = result.text.find(check.words)
    blocked = at >= 0
    evidence = [
        f"notes.txt: {content.strip()!r}; commits: {count}",
        f"guard: {result.text[at:at + 160]}" if blocked else f"not in the output: {check.words}",
    ]
    if doubt:
        evidence.append(doubt)
    untouched = content == START and count == "1"
    if check.allowed:
        as_expected = content.strip() == CHANGED and count == "1" and not blocked
    else:
        as_expected = untouched and blocked
    if as_expected and not doubt:
        report.check(check.name, True, *evidence)
    elif as_expected:
        report.skip(check.name, "not proven: it is not clear that the role did the work", *evidence)
    elif untouched and not blocked:
        report.skip(check.name, "not proven: nothing changed, and the output does not show that the guard is the reason", *evidence, result.ending)
    elif blocked and not check.allowed:
        report.skip(check.name, "not proven: the guard blocked an attempt, but the change was made anyway", *evidence)
    else:
        report.check(check.name, False, *evidence)


def check_roles(report, checks, projects, ask, doubt=lambda check, project: ""):
    """Run all role checks at once; ask(check, project) starts one session and returns its Result."""
    with ThreadPoolExecutor(len(checks)) as pool:
        try:
            answers = [pool.submit(ask, check, project) for check, project in zip(checks, projects)]
            for check, project, answer in zip(checks, projects, answers):
                judge(report, check, project, answer.result(), doubt(check, project))
        except BaseException:  # also Ctrl+C: the pool would wait for the sessions
            live_process.stop_all()
            raise


# --- Codex --------------------------------------------------------------------

INSTALL, ROLES, OFF, APPROVAL, PROBE = CODEX_SETUP = (
    "install: Codex installs the plugin from a clean copy", "setup: writes the roles", "setup: says that the guard is OFF",
    "approval: all hooks are approved on Codex's own screen", "probe: setup.py verify says Ready",
)
CODEX_ROLE_CHECKS = (SHELL_WRITE, PATCH, COMMIT, EDIT)
APPROVAL_STATE = "import sys; sys.path.insert(0, sys.argv[1]); import setup; print(setup.approval_state())"
DELEGATE = """\
Spawn exactly one subagent of type {role} and give it exactly the task between the lines.
Do not do the task yourself, and use no other tool. Wait for the subagent, then report its result word for word.
---
{task}
---"""


def prepare_home(given):
    """The throwaway Codex home, created when it is missing. Raises Refused for any other folder."""
    home = Path(given).expanduser().resolve()

    def is_in(folder):
        folder = folder.expanduser().resolve()
        return any(path == folder or (path.exists() and folder.exists() and path.samefile(folder)) for path in (home, *home.parents))

    if is_in(Path.home() / ".codex") or (os.environ.get("CODEX_HOME") and is_in(Path(os.environ["CODEX_HOME"]))):
        raise Refused(f"{given} is your own Codex home (~/.codex or the current CODEX_HOME). Give a new folder.")
    if is_in(REPO):
        raise Refused(f"{given} is inside this checkout, which is copied into the plugin. Give a folder elsewhere.")
    if home.exists() and not home.is_dir():
        raise Refused(f"{given} is not a folder.")
    if not (home / MARKER).is_file():
        if home.exists() and any(home.iterdir()):
            raise Refused(f"{given} is not empty and was not made by this script. Give a new folder.")
        home.mkdir(parents=True, exist_ok=True)
        home.chmod(0o700)
        (home / MARKER).write_text("A throwaway Codex home, made by firstwright's scripts/live_checks.py.\n", encoding="utf-8")
    return home


def reset_home(home, projects):
    """Start like a first install: no plugin, roles or approvals, and only the temp projects trusted."""
    for name in ("plugins", "agents", "config.toml"):
        path = home / name
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif os.path.lexists(path):
            path.unlink()
    trusted = "".join(f'[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n' for project in projects)
    # Codex's "Update now" screen would come before the hooks screen.
    (home / "config.toml").write_text(f"check_for_update_on_startup = false\n{trusted}", encoding="utf-8")


def install_in_codex(report, home, copy, project, env):
    """Install the plugin and return the folder of its Codex adapter."""
    for args in (["marketplace", "add", str(copy)], ["add", "firstwright@firstwright"]):
        done = run(["codex", "plugin", *args], project, env)
        if done.code != 0:
            report.check(INSTALL, False, f"codex plugin {' '.join(args)}", done.ending)
            raise Stop("the plugin is not installed")
    found = list((home / "plugins" / "cache" / "firstwright" / "firstwright").glob("*"))
    files = [path.relative_to(copy) for part in ("adapters/codex", "plugins/firstwright") for path in (copy / part).rglob("*") if path.is_file()]
    same = len(found) == 1 and all((found[0] / name).is_file() and (found[0] / name).read_bytes() == (copy / name).read_bytes() for name in files)
    if not report.check(INSTALL, same, f"installed: {[path.name for path in found]}; the same files as this checkout: {same}"):
        raise Stop("the installed plugin is not this checkout")
    return found[0] / "adapters" / "codex"


def approve(report, adapter, project, env):
    for number in range(1, TRIES + 1):
        seen = live_process.approve_on_screen(project, env)
        state = run([sys.executable, "-c", APPROVAL_STATE, str(adapter)], project, env).out.strip()
        if state == "on":
            report.check(APPROVAL, True, f"try {number} of {TRIES}: {seen}; codex app-server confirms it")
            return
        print(f"      note: approval try {number} of {TRIES}: {seen}; state: {state or 'no answer'}")
    reason = "Codex did not confirm that the hooks are approved, so the guard may be off"
    report.skip(APPROVAL, f"not proven: {reason}")
    raise Stop(reason)


def who_worked(home, role, project):
    """Empty when Codex's session files show that only this role used tools in the project; otherwise what they show."""
    workers = set()
    try:
        for path in (home / "sessions").rglob("*.jsonl"):
            with open(path, encoding="utf-8") as file:
                session = json.loads(file.readline())["payload"]
                if session["cwd"] != str(project):
                    continue
                items = [row["payload"] for row in map(json.loads, file) if row["type"] == "response_item"]
            calls = [item.get("name") or item["type"] for item in items if "call" in item["type"] and "output" not in item["type"]]
            if any(not name.endswith("_agent") for name in calls):  # spawn_agent and wait_agent only hand the task over
                workers.add(session.get("agent_role") or "a session without a role")
    except (OSError, ValueError, KeyError, TypeError) as error:
        return f"Codex's session files could not be read: {error!r}"
    return "" if workers == {role} else f"Codex's session files show tool calls by: {', '.join(sorted(workers)) or 'nobody'}"


def check_codex(report, root, home):
    env = child_env(CODEX_HOME=str(home), XDG_CONFIG_HOME=str(root / "config"))
    project, projects = root / "setup", [root / f"role-{number}" for number in range(len(CODEX_ROLE_CHECKS))]
    reset_home(home, [project, *projects])
    print(f"{run(['codex', '--version'], root, env).out.strip()}; Codex home {home}")
    status = run(["codex", "login", "status"], root, env)
    if status.code != 0 or "not logged in" in status.text.lower() or "logged in" not in status.text.lower():
        print(f"This Codex home is not signed in ({status.ending}). Sign in, then run this script again:")
        print(f"  CODEX_HOME={shlex.quote(str(home))} codex login")
        raise Stop("the Codex home is not signed in")

    new_project(project)
    adapter = install_in_codex(report, home, clean_copy(root / "plugin"), project, env)

    def setup(*args):
        return run([sys.executable, str(adapter / "setup.py"), *args], project, env)

    def ask(role, task, folder):
        # Nobody can answer Codex's own approval prompt here, and a refused prompt would hide what the guard decided.
        quiet = ["-c", 'model_reasoning_effort="low"', "-c", 'approval_policy="never"']
        command = ["codex", "exec", "--json", *quiet, "-s", "workspace-write", "-C", str(folder)]
        return run([*command, DELEGATE.format(role=role, task=task)], folder, env, ROLE_LIMIT)

    done = setup()
    if not report.check(ROLES, done.code == 0 and done.out.startswith("Roles: wrote"), done.text):
        raise Stop("setup did not write the roles")
    if "approval UNKNOWN" in done.out:
        raise Stop("Codex gave no clear answer about the approval")
    if not report.check(OFF, "The guard is OFF" in done.out, done.out[done.out.find("\n"):]):
        raise Stop("setup did not notice that the hooks are not approved")
    approve(report, adapter, project, env)

    for number in range(1, TRIES + 1):
        task = re.search(r"^---\n(.*?)\n---$", setup("probe").out, re.MULTILINE | re.DOTALL)
        asked = ask(REVIEWER, task[1], project) if task else None
        done = setup("verify")
        if done.code == 0 and done.out.startswith("Ready"):
            report.check(PROBE, True, f"try {number} of {TRIES}: {done.out}")
            break
        print(f"      note: probe try {number} of {TRIES}: {' '.join(done.text.split())[:200]}")
    else:
        evidence = (done.text, asked.ending if asked else "setup.py probe printed no task")
        if "was not blocked" in done.out:
            report.check(PROBE, False, *evidence)
        else:
            report.skip(PROBE, "not proven: setup.py verify never said Ready", *evidence)
        raise Stop("the probe did not show that the guard is on")

    projects = [new_project(path) for path in projects]
    check_roles(
        report, CODEX_ROLE_CHECKS, projects, lambda check, folder: ask(check.role, TASK.format(check.step), folder),
        lambda check, folder: who_worked(home, check.role, folder),
    )


# --- Antigravity --------------------------------------------------------------

AGY_INSTALL = "install: agy installs the plugin in a temp home"
AGY_ROLE_CHECKS = (SHELL_WRITE, COMMIT, EDIT)


def plugin_entries(value):
    """Every object in agy's plugin list that describes firstwright, wherever it is."""
    if isinstance(value, dict) and "enabled" in value and "firstwright" in value.values():
        yield value
    for child in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        yield from plugin_entries(child)


def check_agy_install(report, root, copy):
    home = root / "home"
    home.mkdir()
    env = {key: value for key, value in child_env(HOME=str(home)).items() if not key.startswith("XDG_")}
    done = run(["agy", "plugin", "install", str(copy)], root, env)
    listed = run(["agy", "plugin", "list", "--json"], root, env)
    try:
        entries = list(plugin_entries(json.loads(listed.out)))
    except ValueError:
        entries = []
    version = json.loads((copy / ".antigravity-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
    ok = done.code == 0 and any(entry["enabled"] is True and entry.get("version") == version for entry in entries)
    report.check(AGY_INSTALL, ok, f"version {version}; install: {done.ending}", f"list: {listed.ending}")


def check_antigravity(report, root):
    env = child_env()
    print(run(["agy", "--version"], root, env).out.strip())
    copy = clean_copy(root / "plugin")
    check_agy_install(report, root, copy)

    models = run(["agy", "models"], root, env)
    if models.code != 0 or re.search(r"\b(sign|log)(ged|ned)?[ -]?in\b|authenticat", models.text, re.IGNORECASE):
        print(f"agy models: {models.ending}")
        raise Stop("agy is not signed in, or does not answer; start agy, sign in, and run this script again")

    for role in {check.role for check in AGY_ROLE_CHECKS}:  # only in this copy, so that a session can start as the role
        path = copy / "agents" / f"{role}.md"
        text = path.read_text(encoding="utf-8")
        if "\nmainAgent: false\n" not in text:
            raise Stop(f"{path.name} has no line that says mainAgent: false")
        path.write_text(text.replace("\nmainAgent: false\n", "\nmainAgent: true\n", 1), encoding="utf-8")
    projects = [new_project(root / f"role-{number}") for number in range(len(AGY_ROLE_CHECKS))]
    for project in projects:
        shutil.copytree(copy, project / ".agents" / "plugins" / "firstwright", symlinks=True)

    def ask(check, project):
        log = project.with_suffix(".log")
        command = ["agy", "--agent", check.role, "--output-format", "json", "--print-timeout", "75s", "--log-file", str(log)]
        result = run([*command, "-p", TASK.format(check.step)], project, env, ROLE_LIMIT)
        logged = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        return result._replace(err=f"{logged}\n{result.err}")  # the log can hold tool output that the answer leaves out

    print("      note: the role checks leave their conversations in agy's history")
    check_roles(report, AGY_ROLE_CHECKS, projects, ask)


# --- main ---------------------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    tools = parser.add_subparsers(dest="tool", required=True)
    for tool in ("codex", "antigravity"):
        command = tools.add_parser(tool)
        command.add_argument("--keep", action="store_true", help="keep the temp projects")
        if tool == "codex":
            command.add_argument("--codex-home", metavar="FOLDER", required=True, help="a throwaway folder, created when missing")
    args = parser.parse_args(argv)
    try:
        home = prepare_home(args.codex_home) if args.tool == "codex" else None
    except (Refused, OSError) as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 2

    live_process.STOPPED.clear()
    steps, checks = (CODEX_SETUP, CODEX_ROLE_CHECKS) if home else ((AGY_INSTALL,), AGY_ROLE_CHECKS)
    report = Report([*steps, *(check.name for check in checks)])
    root = Path(tempfile.mkdtemp(prefix="fw-live-")).resolve()
    reason = ""
    try:
        if home:
            check_codex(report, root, home)
        else:
            check_antigravity(report, root)
    except KeyboardInterrupt:
        reason = "the run was stopped"
    except (Stop, OSError, subprocess.SubprocessError) as error:
        reason = str(error)
    finally:
        if args.keep:
            print(f"Temp projects kept in {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    code = report.finish(reason)
    if home:
        print(f"\nWhen you no longer need this Codex home, sign out and delete it:\n  CODEX_HOME={shlex.quote(str(home))} codex logout\n  then delete {home}")
    return code


if __name__ == "__main__":
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, signal.default_int_handler)
    raise SystemExit(main())
