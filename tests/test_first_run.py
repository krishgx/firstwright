"""First run (SessionStart): a notice once per plugin version, plus missing-skill warnings."""

import json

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
