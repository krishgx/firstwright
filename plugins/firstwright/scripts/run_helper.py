"""Run a helper that the active fleet preset sends to Codex or Antigravity, and print its report.

Usage:
  run_helper.py HELPER --brief FILE [--cwd FOLDER] [--minutes N] [--json]

The helper starts only when `outside.ready` says that its tool holds the role's limits. The preset,
the notes and the tickets are those of the current project, also when --cwd names a worktree.

Exit codes:
  0  the report follows one line about the run
  1  the run failed, was stopped, took too long or gave no report
  2  wrong call; nothing ran
  3  Claude does this job: start the role with Agent. Nothing ran.
"""

import argparse
import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

import fleet
import fwlib
import outside
import portable
import settings
import slots
import test_gate
import tracker_sync

MINUTES = 45
GRACE = 5  # seconds in which a stopped tool can end its own programs
SHOWN = 1_500  # characters of the tool's error output
PREFIX = "fw-"  # of the roles in both tools
SIGNALS = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, name)]


class Stop(Exception):
    """No report: the exit code, one line for the reader, and the tool's last words."""

    def __init__(self, code, reason, detail=""):
        super().__init__(reason)
        self.code, self.reason, self.detail = code, reason, detail


class Job(NamedTuple):
    role: str
    choice: fleet.Choice
    folder: Path  # where the helper works
    brief: str
    prompt: str  # with the brief in it
    seconds: float


@contextlib.contextmanager
def _on_signals(handler):
    before = {number: signal.signal(number, handler) for number in SIGNALS}
    try:
        yield
    finally:
        for number, old in before.items():
            signal.signal(number, old)


# --- what the helper gets ----------------------------------------------------------


def _use_project():
    """Hold on to the session's project, so that a later change of folder does not change the settings."""
    here = fwlib.project_dir().resolve()
    if not os.environ.get("CLAUDE_PROJECT_DIR"):
        top = Path(fwlib.git_root(here / "_") or here)
        # The shell can be in a subfolder of the project.
        around = [folder for folder in (here, *here.parents) if folder == top or top in folder.parents]
        here = next((folder for folder in around if (folder / ".firstwright").is_dir()), top)
    os.environ["CLAUDE_PROJECT_DIR"] = str(here)


def _check_notes(role):
    """The project's notes go to another provider, so a link must not bring in a file from outside the project."""
    folder, root = fwlib.project_folder(), os.path.realpath(fwlib.project_dir())
    for name in (fwlib.PROJECT_MEMORY_FILE, fwlib.TEST_FACTS_FILE, "taste.md", f"roles/{role}.md"):
        if os.path.commonpath([root, os.path.realpath(folder / name)]) != root:
            raise Stop(3, f"{folder / name} is a link that leads out of the project.")


def _prompt(role, tool, brief):
    opening = (
        f"firstwright started you as its helper `{PREFIX}{role}`. Nobody can answer questions while you work."
        " Your last message is your report to the main session, so put everything it needs there."
    )
    parts = [opening]
    if tool == "codex":  # in Antigravity the agent file brings them
        text = (fwlib.plugin_root() / "agents" / f"{role}.md").read_text(encoding="utf-8").split("\n---\n", 1)[1]
        parts.append("# Your role\n\n" + portable.portable_names(text.strip(), fwlib.load_roles()["roles"], PREFIX))
    if context := slots.build_context(role):
        parts.append("# firstwright start context (it names no skill slots)\n\n" + context)
    return "\n\n".join([*parts, "# Your brief\n\n" + brief])


# --- the tools ---------------------------------------------------------------------


def _agy_agent(role, top):
    """Put a private copy of the installed plugin under `top`. Returns the random name of its agent.

    A project can bring its own fw-<role> without a guard, and that one wins, so the plain name is never used.
    """
    copy, name = top / ".agents/plugins/firstwright", f"{PREFIX}{secrets.token_hex(8)}"
    shutil.copytree(
        outside.agy_copy(), copy, ignore_dangling_symlinks=True, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__")
    )
    (copy / "hooks.json").unlink(missing_ok=True)  # it adds text for a main session
    text = (copy / f"agents/{PREFIX}{role}.md").read_text(encoding="utf-8")
    head, line, body = text.partition("\n---\n")
    head, named = re.subn(rf"^name: {PREFIX}{role}$", f"name: {name}", head, flags=re.MULTILINE)
    head, main = re.subn(r"^mainAgent: (true|false)$", "mainAgent: true", head, flags=re.MULTILINE)
    if (named, main) != (1, 1) or not outside.has_guard(copy, role):
        raise outside.NotReady(f"Update firstwright in Antigravity, because its {PREFIX}{role} cannot be started directly.")
    (copy / f"agents/{name}.md").write_text(head + line + body, encoding="utf-8")
    return name


def _command(job, private):
    """(the command, its stdin as text) for the helper's tool. Everything it needs goes into the private folder."""
    model, effort, tool = job.choice
    if tool == "codex":
        own_effort = ["-c", f'model_reasoning_effort="{effort}"'] if effort else []
        return [
            "codex", "exec", "--skip-git-repo-check", "--no-subagents", "-c", 'approval_policy="never"', *own_effort,
            "-m", model, "-s", "workspace-write", "-C", str(job.folder), "-o", str(private / "run/report"), "-",
        ], job.prompt
    name = _agy_agent(job.role, private / "agent")
    task = private / "agent/task.md"
    task.write_text(job.prompt, encoding="utf-8")
    return [
        "agy", "--add-dir", str(private / "agent"), "--agent", name, "--model", model, "--output-format", "json",
        # Its own limit is shorter than ours, so it is moved behind ours.
        "--print-timeout", f"{int(job.seconds) + 60}s",
        # Every user of this computer can read a command line, so the task itself is in a file.
        "-p", f"Read the whole file {task} first. It holds your task from firstwright. Then do that task.",
    ], ""


def _signal_group(proc, number):
    try:
        os.killpg(proc.pid, number)
    except (ProcessLookupError, PermissionError):
        pass  # macOS reports a group that has already exited as a permission error


def _run(command, stdin, job, private, stopped):
    """(exit code, stdout, stderr). Nothing of the tool's process group outlives this call."""
    # These stay here: some are keys to this session or to the user's Claude account, and firstwright's hooks in
    # the tool must look at their own folders.
    env = {key: value for key, value in os.environ.items() if not key.startswith(("CLAUDE", "ANTHROPIC_"))}
    env["FIRSTWRIGHT_AGY_USER_DIR"] = str(private)  # a protected folder for the guard, so a helper cannot change its own copy
    env["FIRSTWRIGHT_ROLE"] = job.role
    paths = [private / "run" / name for name in ("stdin", "stdout", "stderr")]
    paths[0].write_text(stdin, encoding="utf-8")
    with open(paths[0], "rb") as given, open(paths[1], "wb") as out, open(paths[2], "wb") as err:
        end = time.monotonic() + job.seconds
        try:
            proc = subprocess.Popen(command, cwd=job.folder, env=env, stdin=given, stdout=out, stderr=err, start_new_session=True)
        except (OSError, ValueError) as exc:  # not found, or a brief that does not fit into a command line
            raise Stop(1, f"{command[0]} could not be started ({exc}).") from None
        try:
            while proc.poll() is None and not stopped and time.monotonic() < end:
                time.sleep(0.1)
            late = proc.poll() is None
        finally:
            if proc.poll() is None:
                _signal_group(proc, signal.SIGTERM)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    proc.wait(GRACE)
            _signal_group(proc, signal.SIGKILL)
            proc.wait()
    said, errors = (path.read_text(encoding="utf-8", errors="replace") for path in paths[1:])
    if stopped:
        raise Stop(1, "the helper was stopped.", errors)
    if late:
        raise Stop(1, f"the helper reached its time limit of {job.seconds / 60:g} minutes.", errors)
    return proc.returncode, said, errors


def _codex_report(_said, errors, private):
    path = private / "run/report"
    tokens = re.search(r"tokens used:?\s*([\d,]+)\s*\Z", errors)
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else "", int(tokens[1].replace(",", "")) if tokens else None


def _agy_report(said, errors, _private):
    try:
        answer = json.loads(said)
        report = answer.get("response") or ""
        usage = answer.get("usage") or {}
        counts = [usage.get("total_tokens")] if usage.get("total_tokens") else [usage.get("input_tokens"), usage.get("output_tokens")]
        tokens = sum(count for count in counts if isinstance(count, int)) or None
        if not isinstance(report, str):
            raise TypeError
    except (AttributeError, TypeError, ValueError):
        raise Stop(1, "the answer of antigravity could not be read.", errors or said) from None
    status = str(answer.get("status") or "")
    if answer.get("error") or re.search(r"error|fail|cancel|timeout|timed|abort", status, re.IGNORECASE):
        raise Stop(1, f"antigravity said: {' '.join(str(answer.get('error') or status).split())[:300]}", errors)
    return report, tokens


REPORTS = {"codex": _codex_report, "antigravity": _agy_report}


def _work(job, stopped):
    """(report, tokens or None) of the helper, with its ticket moved as for a subagent."""
    tool = job.choice.provider
    folder = tempfile.TemporaryDirectory(prefix="firstwright-")  # only this user can open it
    try:
        private = Path(folder.name)
        (private / "run").mkdir()
        try:
            command, stdin = _command(job, private)
        except outside.NotReady as exc:
            raise Stop(3, str(exc)) from None
        except (OSError, shutil.Error) as exc:
            raise Stop(3, f"{tool} could not be prepared ({type(exc).__name__}).") from None
        ticket = {
            "agent_type": f"{fwlib.PLUGIN_PREFIX}{job.role}", "agent_id": f"helper-{secrets.token_hex(8)}",
            "prompt": job.brief, "cwd": str(job.folder),
        }
        tracker_sync.on_subagent_start(ticket)
        test_gate.record(ticket, "start")
        report = ""
        try:
            code, said, errors = _run(command, stdin, job, private, stopped)
            if code:
                raise Stop(1, f"{tool} ended with exit code {code}.", errors.strip() or said)
            report, tokens = REPORTS[tool](said, errors, private)
            if not report.strip():
                report = ""
                raise Stop(1, f"{tool} gave no report.", errors)
            return report, tokens
        finally:
            ended = {**ticket, "last_assistant_message": report or "STATUS: failed"}
            test_gate.record(ended, "stop")
            tracker_sync.on_subagent_stop(ended)
    finally:
        with contextlib.suppress(OSError):
            folder.cleanup()


# --- the command -------------------------------------------------------------------


def _start(args, facts):
    """Check the call and the tool, then run the helper. Fills `facts` for the answer; raises Stop."""
    if os.environ.get("FIRSTWRIGHT_ROLE", "").strip():
        raise Stop(2, "a helper cannot start another helper.")
    short = fleet.names()
    name = args.helper.strip().lower().removeprefix(PREFIX).removeprefix(fwlib.PLUGIN_PREFIX)
    role = fleet.role_names().get(name)
    if not role:
        raise Stop(2, f"unknown helper '{args.helper[:40]}' (use {', '.join(short.values())}).")
    if not 0 < args.minutes <= 24 * 60:
        raise Stop(2, "--minutes must be more than 0 and at most 1440.")
    try:
        brief = Path(args.brief).read_text(encoding="utf-8", errors="replace").replace("\0", "")
    except OSError as exc:
        raise Stop(2, f"the brief {args.brief} could not be read ({exc.strerror}).") from None
    if not brief.strip():
        raise Stop(2, f"the brief {args.brief} is empty.")
    folder = Path(args.cwd).resolve() if args.cwd else None
    if folder and not folder.is_dir():
        raise Stop(2, f"there is no folder {folder}.")
    _use_project()
    folder = folder or fwlib.project_dir()

    facts["role"] = role
    crew = fleet.load()
    choice = fleet.outside(crew, role)
    if not choice:
        raise Stop(3, f"the {short[role]} belongs to Claude in {f'preset {crew.preset!r}' if crew.preset else 'this project, where no preset is active'}.")
    _check_notes(role)
    facts.update(tool=choice.provider, model=choice.model, effort=choice.effort or None)
    os.chdir(folder)  # a project can switch hooks off, and the check sees that only from inside
    ok, reason = outside.ready(choice.provider, role)
    if not ok:
        raise Stop(3, reason)
    with contextlib.suppress(Exception):  # only the tracker needs the plugin options
        settings.load_options(session=os.environ.get("CLAUDE_CODE_SESSION_ID"))
    job = Job(role, choice, folder, brief, _prompt(role, choice.provider, brief), args.minutes * 60)

    stopped = []
    began = time.monotonic()
    # From here a signal is only noted, so nothing can cut the cleaning up short.
    with _on_signals(lambda number, _frame: stopped.append(number)):
        report, tokens = _work(job, stopped)
    facts.update(seconds=round(time.monotonic() - began), tokens=tokens, report=report)


def _last_lines(text):
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text).strip()
    if len(text) <= SHOWN:
        return text
    end = text[-SHOWN:]
    return end.partition("\n")[2] or end


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run a helper in the tool that the active fleet preset gives it, and print its report.")
    parser.add_argument("helper", help="developer, reviewer, tester, designer, security, or the full role name")
    parser.add_argument("--brief", required=True, metavar="FILE", help="the file with the helper's task")
    parser.add_argument("--cwd", metavar="FOLDER", help="where the helper works, such as a worktree (default: the project)")
    parser.add_argument("--minutes", type=float, default=MINUTES, help=f"time limit (default {MINUTES})")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # a report must not get lost over a character that the terminal cannot show
        stream.reconfigure(encoding="utf-8", errors="replace")
    facts = {}
    try:
        with _on_signals(signal.default_int_handler):
            _start(args, facts)
        code, reason, detail = 0, "", ""
    except KeyboardInterrupt:
        code, reason, detail = 1, "the helper was stopped before it started.", ""
    except Stop as stop:
        code, reason, detail = stop.code, stop.reason, _last_lines(stop.detail)
        if code == 3:
            reason += f" Start `{fwlib.PLUGIN_PREFIX}{facts['role']}` with Agent instead."
    if args.json:
        print(json.dumps({"ok": not code, "exit": code, **facts, **({"reason": reason, "detail": detail} if code else {})}, indent=2))
    elif code:
        print(f"firstwright: {reason}" + (f"\n{detail}" if detail else ""), file=sys.stderr)
    else:
        minutes, seconds = divmod(facts["seconds"], 60)
        about = [
            facts["tool"], facts["model"], facts["effort"] and f"{facts['effort']} effort",
            f"{minutes}m {seconds}s", facts["tokens"] and f"{facts['tokens']:,} tokens",
        ]
        print(f"firstwright: {fleet.names()[facts['role']]} ran in {', '.join(filter(None, about))}. The helper's report:")
        sys.stdout.write(facts["report"] if facts["report"].endswith("\n") else facts["report"] + "\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
