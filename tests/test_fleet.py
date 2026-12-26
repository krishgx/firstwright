"""Fleet presets: what fleet.conf does to a starting helper, the policy, the warnings and the command."""

import io
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import agent_model
import doctor
import fleet
import policy
import session_start
import slotlib

BALANCED = """[fleet]
use = balanced

# Provider, model, effort
[balanced]
developer = claude, sonnet, low
reviewer  = claude, opus, max
tester    = claude, haiku
"""


@pytest.fixture(autouse=True)
def sealed(monkeypatch, sandbox):
    """This process sees only the sandbox, as a hook of a fresh install would."""
    for name in [n for n in os.environ if n.startswith(("CLAUDE", "XDG_"))]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(sandbox.home))
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(PLUGIN_ROOT))
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(sandbox.data))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(sandbox.project))


@pytest.fixture
def conf(sandbox):
    def write(text, scope="project"):
        folder = sandbox.user_config if scope == "user" else sandbox.project_config
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "fleet.conf").write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    return write


@pytest.fixture
def start(monkeypatch, capsys, tmp_path):
    """Start a helper: returns (the changed input or None, the message to the user or "")."""

    def run(agent="firstwright:fullstack-developer", session_model="claude-fable-1", **given):
        transcript = tmp_path / "session.jsonl"
        transcript.write_text(json.dumps({"type": "assistant", "message": {"model": session_model}}) + "\n")
        payload = {
            "session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Agent", "transcript_path": str(transcript),
            "tool_input": {"subagent_type": agent, "prompt": "Do it", **given},
        }
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(payload).encode())))
        assert agent_model.main() == 0
        out = json.loads(capsys.readouterr().out or "{}")
        assert "permissionDecision" not in json.dumps(out)
        updated = out.get("hookSpecificOutput", {}).get("updatedInput")
        if updated:
            assert updated.pop("prompt") == "Do it" and updated.pop("subagent_type") == agent
        return updated, out.get("systemMessage", "")

    return run


REVIEWER = "firstwright:surgeon-reviewer"
TESTER = "firstwright:test-automator"
DESIGNER = "firstwright:ui-designer"


# --- a helper starts -------------------------------------------------------------


def test_the_active_preset_sets_model_and_effort(conf, start):
    conf(BALANCED)
    assert start() == ({"model": "sonnet", "effort": "low"}, "")
    assert start(REVIEWER) == ({"model": "opus", "effort": "max"}, "")
    assert start(TESTER) == ({"model": "haiku"}, "")
    assert start(DESIGNER) == (None, "")


def test_a_changed_file_counts_for_the_next_helper(conf, start):
    conf(BALANCED)
    assert start()[0] == {"model": "sonnet", "effort": "low"}
    conf(BALANCED.replace("sonnet, low", "opus, xhigh"))
    assert start()[0] == {"model": "opus", "effort": "xhigh"}


def test_no_file_or_no_preset_changes_nothing(conf, start):
    assert start() == (None, "")
    for text in ("", "[balanced]\ndeveloper = claude, haiku\n", BALANCED.replace("use = balanced", "use = Default")):
        conf(text)
        assert start() == (None, "")


def test_other_agents_are_untouched(conf, start):
    conf(BALANCED.replace("use = balanced", "use = nope"))
    assert start("general-purpose") == (None, "")


def test_the_project_wins_line_by_line(conf, start):
    conf(BALANCED, "user")
    conf("[balanced]\nfullstack-developer = claude, haiku, high\n")
    assert start()[0] == {"model": "haiku", "effort": "high"}
    assert start(REVIEWER)[0] == {"model": "opus", "effort": "max"}
    conf("[fleet]\nuse = default\n")
    assert start() == (None, "")


def test_case_spaces_bom_and_crlf_do_not_matter(conf, start):
    conf(b"\xef\xbb\xbf[Fleet]\r\nUSE = Balanced\r\n[BALANCED]\r\nDeveloper=CLAUDE ,Sonnet,  LOW # cheap\r\n")
    assert start() == ({"model": "sonnet", "effort": "low"}, "")


def test_model_or_effort_in_the_call_wins_each_on_its_own(conf, start):
    conf(BALANCED)
    assert start(model="opus")[0] == {"model": "opus", "effort": "low"}
    assert start(effort="high")[0] == {"model": "sonnet", "effort": "high"}
    assert start(model="opus", effort="high") == (None, "")


def test_session_means_the_main_sessions_model(conf, start):
    conf("[fleet]\nuse = a\n[a]\ndeveloper = claude, session, high\n")
    assert start(session_model="claude-haiku-5-5")[0] == {"model": "haiku", "effort": "high"}


def test_the_model_option_counts_only_for_helpers_the_preset_does_not_name(conf, start, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_MODEL", "session")
    conf("[fleet]\nuse = a\n[a]\ndeveloper = claude, haiku\ntester = claude, default, high\n")
    assert start()[0] == {"model": "haiku"}
    assert start(TESTER)[0] == {"effort": "high"}
    assert start(REVIEWER)[0] == {"model": "fable"}


# --- mistakes --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "updated", "said"),
    [
        ("claude, gpt, low", {"effort": "low"}, "unknown model 'gpt'"),
        ("claude, opus, hihg", {"model": "opus"}, "unknown effort 'hihg'"),
        ("opus, high", None, "unknown provider 'opus'"),
        ("claude, opus, high, fast", {"model": "opus", "effort": "high"}, "too many values"),
        ("codex, gpt-5, high", None, "codex is not supported yet"),
        ("antigravity", None, "antigravity is not supported yet"),
    ],
)
def test_a_wrong_value_falls_back_alone_and_its_helper_says_so(conf, start, line, updated, said):
    conf(f"[fleet]\nuse = a\n[a]\ndeveloper = {line}\nreviewer = claude, opus\n")
    changed, message = start()
    assert changed == updated
    assert said in message and ".firstwright/fleet.conf, line 4" in message
    assert start(REVIEWER) == ({"model": "opus"}, "")
    assert said in "\n".join(fleet.messages(fleet.load()))


def test_a_broken_line_is_told_when_its_helper_starts(conf, start):
    conf("[fleet]\nuse = a\n[a]\ndeveloper: claude, haiku\nreviewer = claude, opus\n")
    changed, message = start()
    assert changed is None and "line 4" in message
    assert start(REVIEWER)[1] == ""


def test_an_unknown_preset_is_told_to_every_helper(conf, start):
    conf(BALANCED.replace("use = balanced", "use = fast"))
    for agent in ("firstwright:fullstack-developer", DESIGNER):
        changed, message = start(agent)
        assert changed is None
        assert "line 2" in message and "'fast'" in message and "balanced" in message


def test_other_mistakes_wait_for_session_start(conf, start):
    conf("[fleet]\nuse = a\nask = maybe\nspeed = 9\n[a]\ndeveloper = claude, haiku\ndevloper = claude\n[b]\ntester = claude, x\nreviewer = codex\n")
    assert start() == ({"model": "haiku"}, "")
    found = "\n".join(fleet.messages(fleet.load()))
    for part in ("line 3: 'ask'", "line 4: unknown setting 'speed'", "line 7: unknown helper 'devloper'", "line 9: tester: unknown model 'x'"):
        assert part in found
    assert "codex" not in found  # not in use, so nothing to report


def test_the_same_helper_under_both_names_is_reported(conf, start):
    conf("[fleet]\nuse = a\n[a]\ndeveloper = claude, haiku\nfullstack-developer = claude, opus\n")
    changed, message = start()
    assert changed == {"model": "opus"}
    assert "line 5" in message


def test_a_preset_named_default_is_reported(conf):
    conf("[default]\ndeveloper = claude, haiku\n")
    [message] = fleet.messages(fleet.load())
    assert "line 2" in message and "another name" in message


@pytest.mark.parametrize("content", [b"\x00\x01\xff", b"[fleet]\nuse = caf\xe9\n"])
def test_a_binary_file_never_stops_a_helper(conf, start, content, monkeypatch):
    conf(content)
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_MODEL", "session")
    changed, message = start()
    assert changed == {"model": "fable"}
    assert "fleet.conf: the file is not UTF-8 text" in message


def test_an_unreadable_file_never_stops_a_helper(sandbox, start):
    (sandbox.project_config / "fleet.conf").mkdir(parents=True)
    changed, message = start()
    assert changed is None and "could not be read" in message


# --- policy, session start and doctor --------------------------------------------


ROLES = ["fullstack-developer", "surgeon-reviewer", "test-automator"]


def test_the_policy_never_grows_with_a_preset(conf):
    plain = policy.assemble()
    assert "fleet" not in plain.lower() and fleet.summary(ROLES) == ""
    conf(BALANCED.replace("use = balanced", "use = default"))
    assert policy.assemble() == plain and fleet.summary(ROLES) == ""

    # The table would name the wrong models, so it names none; the fleet section does.
    conf(BALANCED)
    text = policy.assemble()
    assert len(text) < len(plain)
    assert "| `firstwright:fullstack-developer` |" in text


def test_session_start_tells_what_the_preset_does(conf):
    conf(BALANCED)
    [section] = [s for s in session_start._sections("", {}, {}, slotlib.Installed())[0] if s.name == "the fleet preset"]
    assert "`balanced`" in section.text and "unless the user asks" in section.text
    for runs in ("developer sonnet low", "reviewer opus max", "tester haiku medium", "designer opus high"):
        assert runs in section.text
    assert "Build" not in section.text and len(section.text) < 300
    assert section.text in session_start._fit_sections([section])[0]

    conf(BALANCED.replace("use = balanced", "use = balanced\nask = yes"))
    assert "once before Build" in fleet.summary(ROLES)


def test_the_summary_names_the_session_model(conf, monkeypatch):
    monkeypatch.setenv("CLAUDE_PLUGIN_OPTION_MODEL", "session")
    conf("[fleet]\nuse = a\n[a]\ndeveloper = claude, haiku\ntester = claude, session\n")
    text = fleet.summary(ROLES)
    assert "developer haiku medium; reviewer session-model high; tester session-model medium" in text


def test_session_start_and_doctor_report_the_mistakes(conf):
    conf(BALANCED.replace("max", "most"))
    installed = slotlib.Installed()
    _, warnings = session_start._sections("", {}, {}, installed)
    [warning] = [w for w in warnings if "fleet.conf" in w]
    assert "line 7" in warning and "'most'" in warning

    status, lines = doctor._check_policy(installed)
    assert status == "warn"
    assert "Fleet: preset 'balanced' is active." in lines
    assert f"  warning: {warning}" in lines


def test_only_the_first_problems_of_a_file_are_shown(conf, start):
    conf("[fleet]\nuse = a\n[a]\n" + "developer = claude, gpt\n" * 8)  # 7 repeated lines and one wrong model
    conf("[a]\ntester = claude, gpt\n", "user")
    found = fleet.messages(fleet.load())
    assert len(found) == 7
    assert found[5] == "firstwright: .firstwright/fleet.conf: 3 more problems." and "~/.config" in found[6]
    assert json.loads(fleet._json(fleet.load()))["problems"] == found
    assert start()[1].splitlines() == found[:6]


def test_a_correct_preset_does_not_make_the_doctor_warn(conf):
    conf(BALANCED.replace("use = balanced", "use = balanced\nask = yes"))
    status, lines = doctor._check_policy(slotlib.Installed())
    assert status == "ok", lines


def test_doctor_is_fine_without_a_fleet_file():
    status, lines = doctor._check_policy(slotlib.Installed())
    assert status == "ok"
    assert "Fleet: no preset is active." in lines


# --- the command -----------------------------------------------------------------


def test_init_writes_todays_built_in_values_and_never_overwrites(sandbox, capsys):
    path = sandbox.user_config / "fleet.conf"
    assert fleet.main(["init"]) == 0
    assert str(path) in capsys.readouterr().out
    crew = fleet.load()
    assert crew.preset == "balanced" and crew.problems == []
    assert {fleet.names()[role]: tuple(choice) for role, choice in crew.helpers.items()} == {
        "developer": ("opus", "medium"),
        "reviewer": ("opus", "high"),
        "tester": ("sonnet", "medium"),
        "designer": ("opus", "high"),
        "security": ("sonnet", "high"),
    }
    path.write_text("mine", encoding="utf-8")
    assert fleet.main(["init", "--scope", "user"]) == 1
    assert path.read_text(encoding="utf-8") == "mine"
    assert fleet.main(["init", "--scope", "project"]) == 0
    assert (sandbox.project_config / "fleet.conf").is_file()


def test_show_lists_the_preset_the_helpers_and_the_problems(conf, capsys):
    conf(BALANCED.replace("max", "most"))
    assert fleet.main(["show"]) == 0
    out = capsys.readouterr().out
    assert "Preset: balanced" in out and "developer: sonnet, low" in out and "line 7" in out
    assert "designer: opus, high (not in the preset" in out


def test_show_json_from_the_command_line(conf):
    conf(BALANCED)
    done = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "fleet.py"), "show", "--json"], capture_output=True, text=True, timeout=30, check=True
    )
    data = json.loads(done.stdout)
    assert (data["preset"], data["ask"], data["problems"]) == ("balanced", False, [])
    assert data["helpers"]["tester"] == {"model": "haiku", "effort": "medium", "in_preset": True}
    assert data["helpers"]["designer"] == {"model": "opus", "effort": "high", "in_preset": False}
    assert data["ok"] is True and data["use"] == {"value": "balanced", "scope": "project", "line": 2}
    assert data["presets"]["balanced"]["tester"] == {"value": "claude, haiku", "scope": "project", "line": 8}


@pytest.fixture
def call(capsys):
    """Run the command with --json: (exit code, its reply)."""

    def run(*args):
        code = fleet.main([*args, "--json"])
        return code, json.loads(capsys.readouterr().out)

    return run


@pytest.fixture
def text(sandbox):
    """The text of the user's or the project's fleet.conf, "" without one."""

    def read(scope):
        path = (sandbox.user_config if scope == "user" else sandbox.project_config) / "fleet.conf"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    return read


FAST = "\n[fast]\ndeveloper = claude, haiku, low\n"


def test_show_json_lists_every_preset_with_the_line_that_counts(conf, call):
    conf(BALANCED + FAST, "user")
    conf("[balanced]\nsurgeon-reviewer = claude, sonnet\n")
    presets = call("show")[1]["presets"]
    assert presets["fast"] == {"developer": {"value": "claude, haiku, low", "scope": "user", "line": 11}}
    assert presets["balanced"]["reviewer"] == {"value": "claude, sonnet", "scope": "project", "line": 2}
    assert presets["balanced"]["developer"]["scope"] == "user"


def test_use_switches_in_the_file_whose_line_counts_and_keeps_comments(conf, call, text):
    conf(BALANCED + FAST, "user")
    code, reply = call("use", "Fast")
    assert code == 0 and reply["ok"] is True and reply["preset"] == "fast" and reply == call("show")[1]
    assert text("user") == BALANCED.replace("use = balanced", "use = fast") + FAST
    assert text("project") == ""

    conf("[fleet]\nuse = fast  # for this repo\n")
    before = text("user")
    assert call("use", "default")[1]["preset"] is None
    assert text("project") == "[fleet]\nuse = default  # for this repo\n"
    assert text("user") == before


def test_a_new_use_line_goes_to_the_file_with_the_preset(conf, call, text):
    conf(FAST, "project")
    assert call("use", "default")[0] == 0
    assert text("user") == "" and text("project") == FAST
    assert call("use", "fast")[1]["use"]["scope"] == "project"
    assert text("user") == ""


def test_a_preset_of_one_project_is_never_named_in_the_users_file(conf, call, text):
    conf(BALANCED, "user")
    conf(FAST, "project")
    assert call("use", "fast")[1]["preset"] == "fast"
    assert text("user") == BALANCED and "use = fast" in text("project")
    assert call("use", "balanced")[1]["preset"] == "balanced"
    assert text("user") == BALANCED and "use = balanced" in text("project")


def test_set_changes_the_helper_where_its_line_counts(conf, call, text):
    conf(BALANCED, "user")
    conf("# ours\n[balanced]\nfullstack-developer = claude, haiku # cheap\n")
    code, reply = call("set", "developer", "Claude,Opus,High")
    assert code == 0 and reply["helpers"]["developer"] == {"model": "opus", "effort": "high", "in_preset": True}
    assert text("project") == "# ours\n[balanced]\nfullstack-developer = claude, opus, high # cheap\n"
    assert text("user") == BALANCED

    call("set", "reviewer", "claude, session")
    assert text("user") == BALANCED.replace("reviewer  = claude, opus, max", "reviewer  = claude, session, default")

    # A new line joins the file that holds the preset; a scope that is asked for wins.
    call("set", "tester", "claude, opus, low", "--scope", "project")
    assert "tester = claude, opus, low\n" in text("project")
    assert call("show")[1]["presets"]["balanced"]["tester"]["scope"] == "project"


@pytest.mark.parametrize(("args", "said"), [
    (("use", "slow"), "your presets: balanced"),
    (("set", "devloper", "claude, opus"), "unknown helper 'devloper'"),
    (("set", "developer", "claude, gpt, hihg"), "unknown effort 'hihg'"),
    (("set", "developer", "opus, high"), "unknown provider 'opus'"),
    (("set", "developer", "codex, gpt-5, high"), "codex is not supported yet"),
])
def test_a_refused_change_writes_nothing(conf, call, text, args, said):
    conf(BALANCED)
    code, reply = call(*args)
    assert code == 1 and reply["ok"] is False
    [error] = reply["errors"]
    assert said in error and "nothing was changed" in error and "is used" not in error
    assert text("project") == BALANCED and text("user") == ""


def test_set_needs_an_active_preset(conf, call, text):
    conf(FAST)
    code, reply = call("set", "developer", "claude, opus")
    assert code == 1 and "no preset is active" in reply["errors"][0]
    assert text("project") == FAST
