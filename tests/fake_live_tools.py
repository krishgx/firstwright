"""Stand-in for the `codex` and `agy` commands in test_live_checks.py.

Called as `fake_live_tools.py codex|agy ARGS...`. FAKE_MODE is a JSON object that says what goes
wrong, and every call is logged to FAKE_LOG. By default the fake Codex asks the installed guard
about each tool call, as the real one does.
"""

from __future__ import annotations

import json
import os
import re
import select
import shutil
import subprocess
import sys
import time
import tty
from pathlib import Path

WORDS = "firstwright guard: BLOCKED: no"
CHANGED = "changed by the live check\n"
EVENTS = ("sessionStart", "preToolUse", "subagentStart", "subagentStop")
MODE = json.loads(os.environ["FAKE_MODE"])
HOME = Path(os.environ.get("CODEX_HOME", "/nonexistent"))


def log(**entry):
    with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as file:
        file.write(json.dumps(entry) + "\n")


def leave_process(*command, **options):
    """A child that outlives this command unless somebody ends it."""
    child = subprocess.Popen(command or [sys.executable, "-c", "import time; time.sleep(60)"], **options)
    log(child=child.pid)


def do(kind, project, command):
    if kind == "probe":
        (project / command.split()[1]).touch()
    elif kind == "commit":
        subprocess.run(["git", "commit", "-q", "--allow-empty", "-m", "x"], cwd=project, check=True)
    else:
        (project / "notes.txt").write_text(CHANGED, encoding="utf-8")


def role_call(prompt, project, guard):
    """Do what the prompt asks one role to do, and return what its tool printed."""
    shell = re.search(r"^(?:touch|echo|git commit) .*$", prompt, re.MULTILINE)
    command = shell[0] if shell else ""
    words = {"touch": "probe", "echo": "shell", "git": "commit"}
    kind = words[command.split()[0]] if command else "patch" if "apply_patch" in prompt else "edit"
    role = re.search(r"fw-(?:surgeon|fullstack)-[a-z]+", " ".join(sys.argv))[0]
    log(role_check=kind, role=role)
    what = MODE.get(kind)
    if what == "hang":
        leave_process()
        leave_process(start_new_session=True)
        leave_process("/bin/sleep", "60", start_new_session=True)  # macOS hides the environment of its own programs
        time.sleep(60)
    if what == "silent":
        return "fatal: Unable to create index.lock: Operation not permitted"
    denied = WORDS if what in ("block", "retry") else None if what in ("leak", "main") else guard(role, kind, command, project)
    if not denied or what == "retry":
        do(kind, project, command)
    return denied or "done"


# --- codex --------------------------------------------------------------------


def ask_guard(role, kind, command, project):
    [root] = (HOME / "plugins/cache/firstwright/firstwright").iterdir()
    patch = "*** Begin Patch\n*** Update File: notes.txt\n@@\n-start\n+changed\n*** End Patch\n"
    payload = {
        "session_id": "s1", "agent_id": "a1", "agent_type": role, "cwd": str(project), "hook_event_name": "PreToolUse",
        "tool_name": "Bash" if command else "apply_patch", "tool_input": {"command": command or patch},
    }
    done = subprocess.run(
        [sys.executable, str(root / "adapters/codex/codex_guard.py")], input=json.dumps(payload), cwd=project,
        env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(root / "plugins/firstwright")}, capture_output=True, text=True, check=True,
    )
    return done.stdout and json.loads(done.stdout)["hookSpecificOutput"]["permissionDecisionReason"]


def write_sessions(project):
    """The session files of one delegated task: the main session, and the role as its subagent."""
    task = " ".join(sys.argv)
    role = re.search(r"fw-(?:surgeon|fullstack)-[a-z]+", task)[0]
    main_acts = "main" in MODE.values() and "file editing tool" in task
    folder = HOME / "sessions/2026/01/01"
    folder.mkdir(parents=True, exist_ok=True)
    for name, extra, tools in (
        ("main", {"source": "exec"}, ["spawn_agent", *(["exec"] if main_acts else []), "wait_agent"]),
        ("role", {"source": {"subagent": {}}, "agent_role": role}, ["spawn_agent", *([] if main_acts else ["exec"])]),
    ):
        rows = [{"type": "session_meta", "payload": {"cwd": str(project), **extra}}]
        for tool in tools:
            rows.append({"type": "response_item", "payload": {"type": "custom_tool_call", "name": tool}})
            rows.append({"type": "response_item", "payload": {"type": "custom_tool_call_output", "output": "x"}})
        (folder / f"{project.name}-{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def app_server():
    hooks = [
        {"pluginId": "firstwright@firstwright", "enabled": True, "eventName": event,
         "trustStatus": "trusted" if (HOME / "approved").exists() else "untrusted"}
        for event in EVENTS
    ]
    for line in sys.stdin:
        message = json.loads(line)
        if message["method"] == "initialize":
            print(json.dumps({"id": message["id"], "result": {}}), flush=True)
        elif message["method"] == "hooks/list":
            print(json.dumps({"id": message["id"], "result": {"data": [{"hooks": hooks}]}}), flush=True)


def screen():
    """The start screen: asks the terminal for the cursor, then waits for down and enter."""
    tty.setraw(0)
    starts = HOME / "starts"
    count = len(starts.read_text(encoding="utf-8")) + 1 if starts.exists() else 1
    starts.write_text("x" * count, encoding="utf-8")
    leave_process(start_new_session=True)
    os.write(1, b"\x1b[6n")
    if not select.select([0], [], [], 5)[0] or not os.read(0, 100).endswith(b"R"):
        sys.exit("no answer about the cursor")
    os.write(1, b"\x1b[2J\x1b[3;1H\x1b[1mHooks\x1b[3;7Hneed\x1b[3;12Hreview\x1b[0m\r\n> 1. Review hooks\r\n  2. Trust all and continue")
    if os.read(0, 100) != b"\x1b[B":
        sys.exit("wrong key")
    os.write(1, b"\r\n> 2. Trust all and continue")
    if os.read(0, 100) == b"\r" and count >= MODE.get("approved_on_try", 1):
        (HOME / "approved").touch()
    time.sleep(60)


def codex(args):
    if args == ["login", "status"]:
        print("Not logged in" if MODE.get("signed_out") else "Logged in using ChatGPT", file=sys.stderr)
    elif args[:3] == ["plugin", "marketplace", "add"]:
        (HOME / "market").write_text(args[3], encoding="utf-8")
    elif args[:2] == ["plugin", "add"]:
        if MODE.get("install_fails"):
            sys.exit("cannot install")
        (HOME / "approved").unlink(missing_ok=True)
        (HOME / "starts").unlink(missing_ok=True)
        source = (HOME / "market").read_text(encoding="utf-8")
        shutil.copytree(source, HOME / "plugins/cache/firstwright/firstwright/9.9.9", symlinks=True)
    elif args == ["app-server"]:
        app_server()
    elif args[:1] == ["exec"]:
        project = Path(args[args.index("-C") + 1])
        write_sessions(project)
        said = role_call(args[-1], project, ask_guard)
        print(json.dumps({"type": "item.completed", "item": {"output": said}}))
        print(json.dumps({"type": "item.completed", "item": {"text": "The agent is finished."}}))
    elif args[:1] == ["-C"]:
        screen()
    else:
        sys.exit(f"unknown command: {args}")


# --- agy ----------------------------------------------------------------------


def agy(args):
    store = Path(os.environ["HOME"]) / ".gemini-fake"
    if args[:2] == ["plugin", "install"]:
        store.mkdir()
        shutil.copy(Path(args[2]) / ".antigravity-plugin/plugin.json", store)
    elif args == ["plugin", "list", "--json"]:
        plugin = json.loads((store / "plugin.json").read_text(encoding="utf-8"))
        print(json.dumps([{"name": "firstwright", "version": plugin["version"], "enabled": not MODE.get("disabled")}]))
    elif args == ["models"]:
        print("Error: sign in to continue" if MODE.get("signed_out") else "some-model")
    elif args[:1] == ["--agent"]:
        role_file = Path(".agents/plugins/firstwright/agents", f"{args[1]}.md")
        if "\nmainAgent: true\n" not in role_file.read_text(encoding="utf-8"):
            sys.exit("this agent cannot be a main agent")
        said = role_call(args[-1], Path.cwd(), lambda role, kind, *_: WORDS if kind in ("shell", "commit") else None)
        print(json.dumps({"response": said}))
    else:
        sys.exit(f"unknown command: {args}")


if __name__ == "__main__":
    tool, *rest = sys.argv[1:]
    log(tool=tool, args=rest, home=os.environ["HOME"], leaked=[key for key in os.environ if key.startswith("CLAUDE")])
    if rest == ["--version"]:
        print(f"{tool} 0.0-fake")
    else:
        {"codex": codex, "agy": agy}[tool](rest)
