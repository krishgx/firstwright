"""The night's limits for helpers, the questions that nobody can answer at night, and settings that lead to other computers."""
# ruff: noqa: F811 - the fixtures come from the other night tests

import io
import json
import subprocess
import sys
import time

import pytest

from conftest import SCRIPTS_DIR
from test_night_hook import ID, SCRIPT, repo, run, tree  # noqa: F401

sys.path.insert(0, str(SCRIPTS_DIR))

import guard
import night_ask
import night_data
import night_hook
import night_reviews
import session_start

DEVELOPER = "firstwright:fullstack-developer"


@pytest.fixture(autouse=True)
def answers(repo, run):
    """The hook of the skill answers in the session s1, as during a night."""
    (run() / "session.json").write_text(json.dumps({"session": "s1", "time": time.time()}), encoding="utf-8")


@pytest.fixture
def helper(tree, capsys):
    """What the guard says to a helper, or ""."""

    def call(command, *, session="s1", agent=DEVELOPER):
        payload = {
            "hook_event_name": "PreToolUse", "session_id": session, "permission_mode": "auto", "tool_name": "Bash", "tool_input": {"command": command},
            "cwd": str(tree), "agent_type": agent, "agent_id": "a1",
        }
        assert guard.main(io.StringIO(json.dumps(payload))) == 0
        out = capsys.readouterr().out
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else ""

    return call


ONLY_AT_NIGHT = [
    "npm run deploy", "ssh server uptime", "curl -X POST https://example.com -d a=1", "aws s3 rm s3://b --recursive", "npm install unknown-package",
    "psql postgres://u:p@db.example.com/x -c 'drop table t'", "sudo rm x", "shutdown -h now", "pkill node",
]


@pytest.mark.parametrize("command", ONLY_AT_NIGHT)
def test_a_helper_has_the_limits_of_the_night(run, helper, command):
    assert helper(command).startswith("autopilot: ")
    run(session="s2")
    assert not helper(command), "a night of another session"


def test_the_limits_of_a_helper_end_with_those_of_the_session(run, helper):
    folder = run(state="ended")
    assert helper("npm run deploy")
    (folder / "user.json").write_text(json.dumps({"time": time.time(), "over": True}), encoding="utf-8")
    assert not helper("npm run deploy")


@pytest.mark.parametrize("state", ["running", "ended"])
def test_opening_the_session_again_ends_the_limits(run, helper, question, monkeypatch, repo, state):
    """The hooks of the skill are gone then, so nothing would ever lift them."""
    run(state=state)
    assert helper("npm run deploy") and question()
    monkeypatch.setattr(session_start.fwlib, "project_dir", lambda: str(repo))
    session_start.night_report({"source": "resume", "session_id": "s1"})
    assert not helper("npm run deploy") and question() is None


def test_a_run_that_cannot_be_read_stops_only_its_own_session(run, helper):
    (run() / "run.json").write_text("{broken", encoding="utf-8")
    assert "cannot be read" in helper("ls")
    assert not helper("ls", session="day")


def test_the_limits_hold_when_the_guard_only_warns(helper, monkeypatch):
    monkeypatch.setattr(guard.fwlib, "option", lambda name: "warn")
    for command in ("git push", "ssh server"):
        assert helper(command).startswith("autopilot: ")


def test_the_main_checkout_is_found_without_git(tmp_path, monkeypatch):
    main = tmp_path / "main"
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    subprocess.run(["git", "-C", str(main), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", str(tmp_path / "tree")], check=True)
    monkeypatch.setattr(night_reviews.fwlib, "handoff_place", lambda root: None)
    for folder in (main, tmp_path / "tree"):
        assert night_reviews.main_of(folder).samefile(main)
    assert night_reviews.main_of(tmp_path) is None


@pytest.mark.parametrize("command", ["npm test", "npm install", "npm install left-pad", "curl http://localhost:3000/x -d a=1", "git status", "kill 4711"])
def test_a_helper_can_still_build(helper, command):
    assert not helper(command)


@pytest.mark.parametrize("words", ["finish M1-1", "park M1-1 --question x", "next", "stop", "report"])
def test_only_the_main_session_moves_the_night(helper, words):
    assert "only the main session" in helper(f"{SCRIPT} {words}")


def test_a_reviewer_keeps_its_own_limits_too(helper):
    assert "firstwright guard" in helper("npm install", agent="firstwright:surgeon-reviewer")
    assert helper("ssh server", agent="firstwright:surgeon-reviewer").startswith("autopilot: ")


def test_a_check_that_fails_or_hangs_refuses(helper, monkeypatch):
    monkeypatch.setattr(night_hook, "at_night", lambda *_: 1 / 0)
    assert "failed closed" in helper("ls")
    if hasattr(night_hook.signal, "SIGALRM"):
        monkeypatch.setattr(night_hook, "SLOWEST", 1)
        monkeypatch.setattr(night_hook, "at_night", lambda *_: time.sleep(5))
        started = time.monotonic()
        assert "took too long" in helper("ls") and time.monotonic() - started < 4


# --- questions that would wait for the user ------------------------------------------


@pytest.fixture
def question(tree, capsys, monkeypatch):
    """What `PermissionRequest` answers, or None when Claude Code asks as always."""

    def call(session="s1", **more):
        payload = {"hook_event_name": "PermissionRequest", "session_id": session, "cwd": str(tree), "tool_name": "Bash", "tool_input": {"command": "ls"}, **more}
        monkeypatch.setattr(night_ask.fwlib, "read_input", lambda: payload)
        assert night_ask.main() == 0
        out = capsys.readouterr().out
        return json.loads(out)["hookSpecificOutput"]["decision"] if out else None

    return call


@pytest.mark.parametrize("more", [{}, {"agent_type": DEVELOPER, "agent_id": "a1"}])
def test_a_question_is_refused_at_night(question, more):
    said = question(**more)
    assert said["behavior"] == "deny" and "nobody can answer at night" in said["message"]


def test_by_day_claude_code_asks(run, question):
    assert question("s2") is None
    folder = run(state="ended")
    assert question()["behavior"] == "deny"
    (folder / "user.json").write_text("{}", encoding="utf-8")
    assert question() is None
    (folder / "run.json").write_text("broken", encoding="utf-8")
    assert question() is None


# --- data on other computers -----------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "value", "place"),
    [
        ("DATABASE_URL", "postgres://u:p@db.example.com:5432/x", "db.example.com"),
        ("DATABASE_URL", '"postgresql+asyncpg://u:p%40@w@db.example.com/x?ssl=1"', "db.example.com"),
        ("MONGO_URL", "mongodb://u:p@localhost:1,b.example.com:2/x", "b.example.com"),
        ("DB_HOST", "10.0.0.5", "10.0.0.5"),
        ("PGHOST", "db.example.com:5432", "db.example.com"),
        ("SUPABASE_URL", "https://abc.supabase.co", "abc.supabase.co"),
        ("STRIPE_KEY", "sk_live_123", "a live payment account"),
        ("DB_HOST", '"db.example.com" # production', "db.example.com"),
        ("DB_HOST", "db.example.com # production", "db.example.com"),
        ("DATABASE_URL", "postgres://app:Zm9v/YmFy@db.example.com/app", "db.example.com"),
        ("DATABASE_URL", "mysql://john.doe:Se.cr#et@db.example.com/app", "db.example.com"),
        ("DATABASE_URL", "jdbc:postgresql://db.example.com/app", "db.example.com"),
        ("DATABASE_URL", "prisma+postgres://accelerate.prisma-data.net/?api_key=x", "accelerate.prisma-data.net"),
        ("ConnectionString", "Server=tcp:db.example.com,1433;Database=x", "db.example.com"),
        ("DB_HOST", "::1", ""),
        ("DATABASE_URL", "postgres://localhost/x?user=a@b.example.com", ""),
        ("DATABASE_URL", "postgres://$HOST/x", ""),
        ("DATABASE_URL", "postgres://u:p@localhost:5432/x", ""),
        ("DATABASE_URL", "postgres://u:p@db:5432/x", ""),
        ("DATABASE_URL", "postgres://u:p@[::1]:5432/x", ""),
        ("DATABASE_URL", "sqlite:///data/app.db", ""),
        ("DB_HOST", "/tmp", ""),
        ("STRIPE_KEY", "sk_test_123", ""),
        ("API_URL", "https://example.com", ""),
        ("SMTP_HOST", "mail.example.com", ""),
    ],
)
def test_where_a_setting_leads(name, value, place):
    assert night_data.leads_to(name, value) == place


@pytest.fixture
def no_settings(monkeypatch):
    """The environment of the computer that runs the tests may have some."""
    for name in list(night_data.os.environ):
        if night_data.leads_to(name, night_data.os.environ[name]):
            monkeypatch.delenv(name)


REMOTE = "DATABASE_URL=postgres://user:secret@db.example.com/x\n"


def test_the_settings_of_a_project_are_named_without_their_value(tmp_path, monkeypatch, no_settings):
    for name in (".env", ".env.example", "node_modules/a/.env", "apps/web/.env.local", ".envrc"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("# note\nexport " + REMOTE, encoding="utf-8")
    monkeypatch.setenv("REDIS_URL", "rediss://x:secret@cache.example.com")
    found = night_data.elsewhere(tmp_path)
    assert {what for what, _ in found} == {"DATABASE_URL in .env", "DATABASE_URL in .envrc", "DATABASE_URL in apps/web/.env.local", "REDIS_URL in the environment"}
    assert "secret" not in str(night_data.wrong({}, tmp_path, "Ask.")) and "user" not in str(found)
    allowed = night_data.elsewhere(tmp_path, ["DATABASE_URL in .env", "REDIS_URL in the environment"])
    assert {what for what, _ in allowed} == {"DATABASE_URL in .envrc", "DATABASE_URL in apps/web/.env.local"}, "one yes is for one place"


def test_a_python_tool_finds_the_settings_of_the_main_checkout(tmp_path, no_settings):
    tree = tmp_path / ".claude" / "worktrees" / "night"
    tree.mkdir(parents=True)
    (tmp_path / ".git").mkdir()
    (tmp_path / ".env").write_text(REMOTE, encoding="utf-8")
    assert not night_data.elsewhere(tree)
    (tree / "pyproject.toml").write_text("", encoding="utf-8")
    assert "Python tools find it" in night_data.elsewhere(tree)[0][0]
    (tree / ".env").write_text("DEBUG=1\n", encoding="utf-8")
    assert not night_data.elsewhere(tree)
    (tree / ".env").unlink()
    (tmp_path / ".env").unlink()
    (tmp_path / ".env").mkdir()  # some keep the environment of Python there
    assert not night_data.elsewhere(tree)


@pytest.mark.skipif(sys.platform == "win32", reason="links need rights on Windows")
def test_a_link_to_nothing_is_no_setting(tmp_path, no_settings):
    (tmp_path / ".env").symlink_to(tmp_path / "gone")
    assert not night_data.elsewhere(tmp_path)
