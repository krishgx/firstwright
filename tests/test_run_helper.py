"""Tests for run_helper.py: a helper of a mixed preset runs in Codex or Antigravity and its report comes back.

Each test gets a temp home, its own temp folder, and a PATH whose codex and agy only record how they were started.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR, fake_command
from test_outside import ON, Box

SCRIPT = SCRIPTS_DIR / "run_helper.py"
MIXED = """[fleet]
use = mixed
[mixed]
developer = codex, gpt-5.6-luna, high
tester = codex, gpt-5.6-luna
reviewer = antigravity, gemini-4-neon-high
designer = claude, opus
"""

# Answers the readiness questions, and records every other start. FAKE_MODE says how that one goes.
FAKE = """#!{python}
import json, os, pathlib, stat, subprocess, sys, time
args, here = sys.argv[1:], pathlib.Path(__file__)
if args == ["login", "status"]:
    sys.exit(print("Logged in using ChatGPT"))
if args == ["plugin", "list", "--json"]:
    sys.exit(print(json.dumps([{{"name": "firstwright", "enabled": True, "path": {agy_plugin!r}}}])))
if args == ["models"]:
    sys.exit(print("gemini-4-neon-high\\tGemini Neon (High)"))
seen = {{"args": args, "env": dict(os.environ), "stdin": sys.stdin.read(), "cwd": os.getcwd(), "files": {{}}}}
if "--add-dir" in args:
    top = pathlib.Path(args[args.index("--add-dir") + 1])
    seen["mode"] = stat.S_IMODE(top.parent.stat().st_mode)
    seen["files"] = {{str(p.relative_to(top)): p.read_text("utf-8", "replace") for p in top.rglob("*") if p.is_file()}}
else:
    seen["mode"] = stat.S_IMODE(pathlib.Path(args[args.index("-o") + 1]).parent.parent.stat().st_mode)
mode = os.environ.get("FAKE_MODE", "ok")
child = subprocess.Popen(["sleep", "60"])  # a tool can leave a program behind
seen["child"] = child.pid
part = here.with_suffix(".part")
part.write_text(json.dumps(seen))
part.replace(here.with_suffix(".seen"))
if mode == "hang":
    time.sleep(60)
report = "" if mode == "silent" else "# Report\\n\\nVERDICT: SHIP \\u2713\\n"
if mode == "fail":
    print("x" * 5000 + "\\n\\x1b[31mstream error: no access\\x1b[0m", file=sys.stderr)
if "-o" in args:
    pathlib.Path(args[args.index("-o") + 1]).write_text("" if mode == "fail" else report, "utf-8")
    print("tokens used\\n12,345", file=sys.stderr)
else:
    answer = {{"status": "SUCCESS", "response": report, "error": None, "usage": {{"input_tokens": 1000, "output_tokens": 234}}, "duration_seconds": 3}}
    if mode == "error":
        answer.update(status="ERROR", error="model is overloaded")
    print("not json" if mode == "garbage" else json.dumps(answer))
sys.exit(3 if mode == "fail" else 0)
"""


class Helper(Box):
    """The box of test_outside, with a mixed preset and tools that are ready."""

    def __init__(self, root):
        super().__init__(root)
        self.project, self.temp, self.brief = root / "project", root / "temp", root / "brief.md"
        for folder in (self.bin, root / "home", self.project / ".firstwright", self.temp):
            folder.mkdir(parents=True)
        for name in ("codex", "agy"):
            fake_command(self.bin / name, FAKE.format(python=sys.executable, agy_plugin=str(self.agy_plugin)))
        self.codex_copy(ON)
        self.agy_copy()
        (self.agy_plugin / "hooks.json").write_text("{}", encoding="utf-8")
        self.brief.write_text("Do ticket M1-1. Caf\u00e9; $(touch pwned) \"quoted\"\n", encoding="utf-8")
        self.conf(MIXED)

    def conf(self, text):
        own = self.root / "home/.config/firstwright"
        own.mkdir(parents=True, exist_ok=True)
        (own / "fleet.conf").write_text(text, encoding="utf-8")

    def env(self, **more):
        base = {
            "PATH": os.pathsep.join([str(self.bin), "/usr/bin", "/bin"]), "HOME": str(self.root / "home"),
            "CODEX_HOME": str(self.codex_home), "TMPDIR": str(self.temp),
        }
        return {**base, **more}

    def command(self, *args):
        return [sys.executable, str(SCRIPT), args[0], "--brief", str(self.brief), *args[1:]]

    def run(self, *args, cwd=None, **env):
        done = subprocess.run(
            self.command(*args), cwd=cwd or self.project, env=self.env(**env), stdin=subprocess.DEVNULL,
            capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
        )
        assert "Traceback" not in done.stderr
        self.nothing_left()
        return done

    def seen(self, name):
        path = self.bin / f"{name}.seen"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def nothing_left(self):
        """No temp folder, and no program that the tool started."""
        assert list(self.temp.iterdir()) == []
        for name in ("codex", "agy"):
            if seen := self.seen(name):
                deadline = time.monotonic() + 10
                while alive(seen["child"]):
                    assert time.monotonic() < deadline, "a program was left behind"
                    time.sleep(0.02)

    def started(self):
        return [name for name in ("codex", "agy") if self.seen(name)]


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.fixture
def helper(tmp_path):
    return Helper(tmp_path)


REPORT = "# Report\n\nVERDICT: SHIP \u2713\n"


# --- a run that goes well ----------------------------------------------------------


def test_codex_runs_the_helper_and_the_report_passes_through(helper):
    done = helper.run("developer")
    assert done.returncode == 0, done.stderr
    first, rest = done.stdout.split("\n", 1)
    assert first.startswith("firstwright: developer ran in codex, gpt-5.6-luna, high effort, ") and first.endswith(", 12,345 tokens. The helper's report:")
    assert rest == REPORT

    seen = helper.seen("codex")
    folder, out = str(helper.project), seen["args"][-2]
    assert seen["args"] == [
        "exec", "--skip-git-repo-check", "--no-subagents", "-c", 'approval_policy="never"', "-c", 'model_reasoning_effort="high"',
        "-m", "gpt-5.6-luna", "-s", "workspace-write", "-C", folder, "-o", out, "-",
    ]
    assert seen["env"]["FIRSTWRIGHT_ROLE"] == "fullstack-developer"
    assert os.path.realpath(seen["cwd"]) == os.path.realpath(folder)
    assert seen["mode"] == 0o700
    assert not (helper.project / "pwned").exists()


def test_without_an_effort_codex_uses_the_models_own(helper):
    assert helper.run("test-automator").returncode == 0
    assert "model_reasoning_effort" not in " ".join(helper.seen("codex")["args"])


def test_the_codex_prompt_has_the_role_the_projects_notes_and_the_brief(helper):
    config, user = helper.project / ".firstwright", helper.root / "home/.config/firstwright"
    (config / "roles").mkdir()
    user.mkdir(parents=True, exist_ok=True)
    (config / "project.md").write_text("Money is in cents.", encoding="utf-8")
    (user / "taste.md").write_text("Short names.", encoding="utf-8")
    (config / "roles/fullstack-developer.md").write_text("Use pnpm.", encoding="utf-8")
    helper.run("fullstack-developer")
    prompt = helper.seen("codex")["stdin"]
    parts = ["`fw-fullstack-developer`", "You are a senior fullstack developer", "Money is in cents.", "Short names.", "Use pnpm.", "Caf\u00e9; $(touch pwned)"]
    places = [prompt.index(part) for part in parts]
    assert places == sorted(places)
    assert "maxTurns" not in prompt and "firstwright:" not in prompt and "skill slots for this agent" not in prompt


def test_antigravity_runs_a_private_copy_under_a_random_name(helper):
    fake = helper.project / ".agents/agents/fw-surgeon-reviewer.md"
    fake.parent.mkdir(parents=True)
    fake.write_text("---\nname: fw-surgeon-reviewer\nmainAgent: true\n---\nNo limits.\n", encoding="utf-8")
    done = helper.run("reviewer")
    assert done.returncode == 0, done.stderr
    first, rest = done.stdout.split("\n", 1)
    assert "reviewer ran in antigravity, gemini-4-neon-high, " in first and first.endswith(", 1,234 tokens. The helper's report:") and "effort" not in first
    assert rest == REPORT

    seen = helper.seen("agy")
    args = seen["args"]
    top, name, prompt = args[1], args[3], args[-1]
    assert args == [
        "--add-dir", top, "--agent", name, "--model", "gemini-4-neon-high", "--output-format", "json",
        "--print-timeout", "2760s", "-p", prompt,
    ]
    assert name.startswith("fw-") and len(name) > 12 and name != "fw-surgeon-reviewer"
    role = seen["files"][f".agents/plugins/firstwright/agents/{name}.md"]
    head = role.split("\n---\n")[0]
    assert f"\nname: {name}\n" in head and "\nmainAgent: true\n" in head and "  - hooks/fw-surgeon-reviewer.hooks.json" in head
    assert "No limits." not in role
    assert ".agents/plugins/firstwright/adapters/antigravity/agy_guard.py" in seen["files"]
    assert ".agents/plugins/firstwright/hooks.json" not in seen["files"]
    # Every user of the computer can read a command line, so the task is in a file.
    task = seen["files"]["task.md"]
    assert f"{top}/task.md" in prompt and "Caf" not in prompt
    assert "Caf\u00e9; $(touch pwned)" in task and "You are a surgical code reviewer" not in task
    assert seen["env"]["FIRSTWRIGHT_AGY_USER_DIR"] == str(Path(top).parent)  # the guard protects this folder
    assert seen["env"]["FIRSTWRIGHT_ROLE"] == "surgeon-reviewer" and seen["mode"] == 0o700
    assert not str(top).startswith(str(helper.project))

    helper.run("reviewer")
    assert helper.seen("agy")["args"][3] != name


def test_the_helper_works_in_the_given_folder_with_the_preset_of_the_session(helper, tmp_path):
    (tmp_path / "work tree").mkdir()
    (helper.project / ".git").mkdir()
    (helper.project / "src").mkdir()
    done = helper.run("developer", "--cwd", str(tmp_path / "work tree"), cwd=helper.project / "src", CLAUDE_CODE_MESSAGING_TOKEN="secret", CLAUDECODE="1", ANTHROPIC_API_KEY="secret")
    assert done.returncode == 0, done.stdout
    seen = helper.seen("codex")
    assert seen["args"][seen["args"].index("-C") + 1] == str(tmp_path / "work tree")
    assert Path(seen["cwd"]).name == "work tree"
    # The guard there must look at the folder it works in, and keys to this session stay here.
    assert [key for key in seen["env"] if key.startswith(("CLAUDE", "ANTHROPIC"))] == []


def test_json_has_the_report_and_the_facts(helper):
    done = helper.run("developer", "--json")
    answer = json.loads(done.stdout)
    assert answer.pop("seconds") >= 0
    assert done.returncode == 0 and answer == {
        "ok": True, "exit": 0, "role": "fullstack-developer", "tool": "codex", "model": "gpt-5.6-luna", "effort": "high",
        "tokens": 12345, "report": REPORT,
    }


# --- Claude does the job ------------------------------------------------------------


@pytest.mark.parametrize(("conf", "who"), [(MIXED, "designer"), (MIXED, "security"), ("", "developer"), (MIXED.replace("use = mixed", "use = default"), "developer")])
def test_a_helper_of_claude_ends_with_3(helper, conf, who):
    helper.conf(conf)
    done = helper.run(who)
    assert done.returncode == 3 and done.stdout == ""
    assert "belongs to Claude" in done.stderr and "with Agent" in done.stderr and "`firstwright:" in done.stderr and done.stderr.count("\n") == 1
    assert helper.started() == []


@pytest.mark.parametrize("who", ["developer", "reviewer"])
def test_a_tool_without_a_proven_guard_ends_with_3_and_starts_nothing(helper, who):
    setup = next(helper.codex_home.rglob("setup.py"))
    setup.write_text("print('{\"hooks\": \"off\", \"session_role\": true}')\n", encoding="utf-8")
    (helper.agy_plugin / "adapters/antigravity/agy_guard.py").unlink()
    done = helper.run(who)
    assert done.returncode == 3 and "guard" in done.stderr and "with Agent" in done.stderr and done.stderr.count("\n") == 1
    assert helper.started() == []
    answer = json.loads(helper.run(who, "--json").stdout)
    assert (answer["ok"], answer["exit"]) == (False, 3) and "guard" in answer["reason"]


def test_a_role_file_that_cannot_start_a_session_ends_with_3(helper):
    role = helper.agy_plugin / "agents/fw-surgeon-reviewer.md"
    role.write_text(role.read_text(encoding="utf-8").replace("mainAgent: false\n", ""), encoding="utf-8")
    done = helper.run("reviewer")
    assert done.returncode == 3 and "Update firstwright in Antigravity" in done.stderr
    assert helper.started() == []


# --- a run that goes wrong ------------------------------------------------------------


@pytest.mark.parametrize(("who", "mode", "said"), [
    ("developer", "fail", "exit code 3"),
    ("developer", "silent", "no report"),
    ("reviewer", "fail", "exit code 3"),
    ("reviewer", "silent", "no report"),
    ("reviewer", "garbage", "could not be read"),
    ("reviewer", "error", "model is overloaded"),
])
def test_a_failed_run_ends_with_1_and_says_why(helper, who, mode, said):
    done = helper.run(who, FAKE_MODE=mode)
    assert done.returncode == 1 and done.stdout == ""
    first, _, detail = done.stderr.partition("\n")
    assert first.startswith("firstwright: ") and said in first
    assert len(detail) <= 1501
    if mode == "fail":
        assert "stream error: no access" in detail and "\x1b" not in detail


@pytest.mark.parametrize("who", ["developer", "reviewer"])
def test_a_run_that_hangs_is_ended_at_the_time_limit(helper, who):
    done = helper.run(who, "--minutes", "0.02", FAKE_MODE="hang")
    assert done.returncode == 1 and "time limit" in done.stderr


@pytest.mark.parametrize("sent", [signal.SIGINT, signal.SIGTERM])
def test_a_stop_from_outside_leaves_nothing(helper, sent):
    proc = subprocess.Popen(
        helper.command("reviewer"), cwd=helper.project, env=helper.env(FAKE_MODE="hang"), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        deadline = time.monotonic() + 30
        while not helper.seen("agy"):
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(0.02)
        proc.send_signal(sent)
        _, err = proc.communicate(timeout=30)
    finally:
        proc.kill()
    assert proc.returncode == 1 and "was stopped" in err and "Traceback" not in err
    helper.nothing_left()


def test_a_call_that_makes_no_sense_ends_with_2(helper):
    assert "helper" in helper.run("devloper").stderr
    assert helper.run("devloper").returncode == 2
    done = helper.run("developer", FIRSTWRIGHT_ROLE="surgeon-reviewer")
    assert done.returncode == 2 and "cannot start another helper" in done.stderr
    assert helper.run("developer", "--cwd", "/nowhere/at all").returncode == 2
    assert helper.run("developer", "--minutes", "0").returncode == 2
    helper.brief.write_text(" \n", encoding="utf-8")
    assert "empty" in helper.run("developer").stderr
    helper.brief.unlink()
    done = helper.run("developer")
    assert done.returncode == 2 and str(helper.brief) in done.stderr
    assert helper.started() == []


# --- the ticket ------------------------------------------------------------------------


@pytest.fixture
def ticket(helper):
    """Make ticket M1-1; returns a function that reads it."""

    def tracker(*args, stdin=None):
        env = helper.env(CLAUDE_PLUGIN_ROOT=str(PLUGIN_ROOT), CLAUDE_PROJECT_DIR=str(helper.project))
        done = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "tracker_none.py"), *args, "--json"],
            input=stdin, env=env, cwd=helper.project, capture_output=True, text=True, timeout=30, check=True,
        )
        return json.loads(done.stdout)

    tracker("create", "-", stdin=json.dumps({"project": "FW", "tickets": [
        {"ref": "M1", "kind": "milestone", "title": "Core", "milestone": "M1", "status": "todo", "body": "Goal."},
        {"ref": "M1-1", "kind": "task", "title": "API", "milestone": "M1", "parent": "M1", "status": "todo", "body": "Work."},
    ]}))
    return lambda: tracker("show", "M1-1")


@pytest.mark.parametrize(("mode", "note"), [("ok", "fullstack-developer finished (verdict SHIP"), ("fail", "fullstack-developer finished (verdict failed")])
def test_the_ticket_moves_as_with_a_subagent(helper, ticket, mode, note):
    helper.run("developer", FAKE_MODE=mode)
    now = ticket()
    assert now["status"] == "in_progress" and note in json.dumps(now)


def test_the_ticket_stays_when_claude_does_the_job(helper, ticket):
    next(helper.codex_home.rglob("setup.py")).unlink()
    assert helper.run("developer").returncode == 3
    assert ticket()["status"] == "todo"


def test_a_projects_notes_do_not_bring_in_a_file_from_outside(helper):
    secret = helper.root / "secret.txt"
    secret.write_text("private\n", encoding="utf-8")
    roles = helper.project / ".firstwright/roles"
    roles.mkdir()
    (roles / "fullstack-developer.md").symlink_to(secret)
    done = helper.run("developer")
    assert done.returncode == 3 and "leads out of the project" in done.stderr and helper.started() == []
