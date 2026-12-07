"""First run (SessionStart): a notice once per plugin version, plus missing-skill warnings."""

import json

import pytest

from conftest import PLUGIN_ROOT

VERSION = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]
PAYLOAD = {"hook_event_name": "SessionStart", "session_id": "S", "source": "startup"}


def run(run_script, **kwargs):
    return run_script("first_run.py", PAYLOAD, **kwargs)


def test_notice_shows_once_per_version(run_script, sandbox):
    first = run(run_script)
    assert first.code == 0
    out = first.json
    assert "/firstwright:setup" in out["systemMessage"]
    assert VERSION in out["hookSpecificOutput"]["additionalContext"]
    assert (sandbox.data / "version.stamp").read_text().strip() == VERSION

    second = run(run_script)
    assert second.code == 0 and second.stdout == ""


def test_notice_shows_again_after_upgrade(run_script, sandbox):
    (sandbox.data / "version.stamp").write_text("0.0.1\n")
    result = run(run_script)
    assert f"updated from 0.0.1 to {VERSION}" in result.json["systemMessage"]
    assert run(run_script).stdout == ""


def test_silent_without_data_dir(run_script):
    result = run(run_script, env={"CLAUDE_PLUGIN_DATA": None})
    assert result.code == 0 and result.stdout == ""


def test_missing_skill_warning_every_session(run_script, sandbox):
    sandbox.user_config.mkdir(parents=True)
    (sandbox.user_config / "skills.json").write_text(
        json.dumps({"ui-designer": {"design": {"skill": "firstwright:no-such-skill"}}})
    )
    run(run_script)  # consumes the one-time notice
    result = run(run_script)
    lines = result.json["systemMessage"].splitlines()
    assert len(lines) == 1
    assert "firstwright:no-such-skill" in lines[0] and "not installed" in lines[0]


def test_invalid_option_values_warn_one_line_each_and_fall_back(run_script, probe):
    options = {"tracker": "jira", "cleanup_days": "0", "cleanup": "maybe"}
    run(run_script, options=options)  # consumes the one-time notice
    lines = run(run_script, options=options).json["systemMessage"].splitlines()
    assert len(lines) == 3
    tracker = next(line for line in lines if "tracker" in line)
    assert "'jira'" in tracker and "'none'" in tracker and "mintask" in tracker
    assert any("cleanup_days" in line and "'0'" in line for line in lines)
    assert any("'cleanup'" in line and "'maybe'" in line for line in lines)
    used = probe("print(json.dumps([fwlib.option('tracker'), fwlib.option('cleanup_days')]))", options=options)
    assert json.loads(used.stdout) == ["none", 7]


def test_tracker_accepts_none_and_mintask_without_a_warning(run_script, probe):
    run(run_script)  # consumes the one-time notice
    for value in ("none", "mintask"):
        assert run(run_script, options={"tracker": value}).stdout == ""
        used = probe("print(json.dumps(fwlib.option('tracker')))", options={"tracker": value})
        assert json.loads(used.stdout) == value


@pytest.mark.parametrize(("source", "warns"), [("resume", False), ("compact", True)])
def test_resume_ignores_the_previous_runs_skill_listing(run_script, sandbox, tmp_path, source, warns):
    skill = sandbox.home / ".claude" / "skills" / "my-design" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: my-design\n---\n")
    sandbox.user_config.mkdir(parents=True)
    (sandbox.user_config / "skills.json").write_text(
        json.dumps({"ui-designer": {"design": {"skill": "my-design"}}})
    )
    transcript = tmp_path / "session.jsonl"
    attachment = {"type": "skill_listing", "names": ["firstwright:grill"], "isInitial": True}
    transcript.write_text(json.dumps({"type": "attachment", "attachment": attachment}) + "\n")
    body = PAYLOAD | {"source": source, "transcript_path": str(transcript)}
    run_script("first_run.py", body)  # consumes the one-time notice
    result = run_script("first_run.py", body)
    assert ("my-design" in result.stdout) is warns
