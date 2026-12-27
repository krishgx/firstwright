"""Tests for slim 5-check doctor.py (<= 200 lines, CLAUDE_CODE_SESSION_ID fallback, zero transcript scan)."""

import json
import re
import subprocess

from conftest import SCRIPTS_DIR

DOCTOR = SCRIPTS_DIR / "doctor.py"


def run_doctor(run_script, tmp_path, *args, **kwargs):
    wrapper = tmp_path / "doctor_cli.py"
    wrapper.write_text(
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        f"sys.argv = [{str(DOCTOR)!r}] + {list(args)!r}\n"
        f"runpy.run_path({str(DOCTOR)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    result = run_script(wrapper, stdin="", **kwargs)
    assert result.code == 0, result.stderr
    assert result.stderr == ""
    return result.stdout


def test_doctor_stays_under_200_lines():
    lines = DOCTOR.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= 200, f"doctor.py is {len(lines)} lines (budget <= 200)"


def test_doctor_has_exactly_five_core_checks_in_json(run_script, tmp_path):
    out = run_doctor(run_script, tmp_path, "--claude-version", "2.1.337", "--json")
    data = json.loads(out)
    assert "plugin_version" in data
    assert [c["id"] for c in data["checks"]] == ["claude_version", "python", "hooks", "policy", "options"]
    for c in data["checks"]:
        assert c["status"] in ("ok", "warn", "info")
        assert isinstance(c["lines"], list) and c["lines"]


def test_claude_version_check(run_script, tmp_path):
    ok = run_doctor(run_script, tmp_path, "--claude-version", "2.1.337 (Claude Code)")
    assert "Claude Code: 2.1.337, minimum 2.1.334: ok." in ok
    old = run_doctor(run_script, tmp_path, "--claude-version", "2.1.300")
    assert "2.1.300, minimum 2.1.334: too old" in old


def test_python_check_reports_missing_python3(run_script, tmp_path):
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    out = run_doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": str(empty)})
    assert "Python for hooks: WARNING: `python3` not found" in out


def test_session_defaults_to_claude_code_session_id(run_script, tmp_path):
    session = {"hook_event_name": "SessionStart", "session_id": "ENV-S1", "source": "startup"}
    run_script("session_start.py", session, options={"guard": "warn"})
    out = run_doctor(
        run_script,
        tmp_path,
        "--claude-version",
        "2.1.337",
        env={"CLAUDE_CODE_SESSION_ID": "ENV-S1"},
    )
    assert "session_start (SessionStart): ok, fired this session" in out
    assert "guard: warn (plugin option)\n" in out


def test_a_session_that_starts_later_does_not_make_the_doctor_warn_in_this_one(run_script, tmp_path):
    for sid in ("S1", "S2"):
        run_script("session_start.py", {"hook_event_name": "SessionStart", "session_id": sid, "source": "startup", "model": "opus"})
    for sid, status in (("S1", "ok"), ("S2", "ok"), ("S3", "warn")):
        out = run_doctor(run_script, tmp_path, "--claude-version", "2.1.337", "--session", sid, "--json")
        hooks = next(c for c in json.loads(out)["checks"] if c["id"] == "hooks")
        assert (hooks["status"], "fired this session" in hooks["lines"][1]) == (status, status == "ok"), sid


def test_policy_taste_addenda_and_slot_warnings(run_script, sandbox, tmp_path):
    sandbox.user_config.mkdir(parents=True)
    (sandbox.user_config / "skills.json").write_text(
        json.dumps({"ui-designer": {"design": {"skill": "firstwright:no-such-skill"}}}),
        encoding="utf-8",
    )
    sandbox.project_config.mkdir()
    (sandbox.project_config / "policy.md").write_text("Project rule.\n", encoding="utf-8")
    (sandbox.project_config / "taste.md").write_text("x" * 1_600, encoding="utf-8")
    (sandbox.project_config / "project.md").write_text("p" * 2_100, encoding="utf-8")

    out = run_doctor(run_script, tmp_path, "--claude-version", "2.1.337", options={"guard": "bogus"})
    assert "Addenda: project 13 chars." in out
    assert "Taste (project): 1,600 chars, over 1,500-char cap." in out
    assert "Project memory: 2,100 chars, over 2,000-char cap." in out
    assert "warning: firstwright: ui-designer slot 'design'" in out
    assert "invalid value 'bogus'" in out


def test_doctor_says_that_built_in_guidance_stands_in_for_a_default_skill_that_is_not_installed(run_script, tmp_path):
    transcript = tmp_path / "session.jsonl"
    line = "design: 'impeccable:impeccable' is not installed, so the agent's built-in guidance is used."
    for names, told in ((["firstwright:grill"], True), (["firstwright:grill", "impeccable:impeccable"], False)):
        listing = {"type": "skill_listing", "isInitial": True, "names": names}
        transcript.write_text(json.dumps({"attachment": listing}) + "\n", encoding="utf-8")
        out = run_doctor(run_script, tmp_path, "--claude-version", "2.1.337", "--transcript", str(transcript))
        assert "Skill slots: ok." in out
        assert (line in out) is told


def test_tracker_check_uses_the_saved_option_when_the_skill_command_has_no_option_env(run_script, sandbox, tmp_path):
    claude = sandbox.home / ".claude"
    (claude / "plugins").mkdir(parents=True)
    addon = "firstwright-mintask@firstwright"
    (claude / "settings.json").write_text(json.dumps({"enabledPlugins": {addon: False}}), encoding="utf-8")
    (claude / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {addon: [{"scope": "user", "installPath": str(tmp_path / "addon")}]}}),
        encoding="utf-8",
    )
    # Hooks get the options in their environment; the doctor's shell command does not.
    session = {"hook_event_name": "SessionStart", "session_id": "S1", "source": "startup"}
    run_script("session_start.py", session, options={"tracker": "mintask"})

    out = run_doctor(run_script, tmp_path, "--claude-version", "2.1.337", "--session", "S1", "--json")
    checks = {c["id"]: c for c in json.loads(out)["checks"]}
    assert "  tracker: mintask (plugin option)" in checks["options"]["lines"]
    assert any(line.startswith("Tracker warning: the tracker option is `mintask`") for line in checks["policy"]["lines"])
    assert checks["policy"]["status"] == "warn"


def test_doctor_does_not_scan_claude_projects_folder(run_script, sandbox, tmp_path):
    projects = sandbox.home / ".claude" / "projects"
    projects.mkdir(parents=True)
    # A huge unreadable directory should not be touched by doctor.py at all.
    out = run_doctor(run_script, tmp_path, "--claude-version", "2.1.337", "--json")
    data = json.loads(out)
    assert "cleanup" not in [c["id"] for c in data["checks"]]
    assert "old_setup" not in [c["id"] for c in data["checks"]]


def test_doctor_runs_cleanly_on_stock_python39_if_present(tmp_path):
    stock = "/usr/bin/python3"
    ver = subprocess.run([stock, "-c", "import sys; print(sys.version_info[:2])"], capture_output=True, text=True, check=False)
    if ver.returncode != 0:
        return
    proc = subprocess.run([stock, str(DOCTOR), "--claude-version", "2.1.337", "--json"], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert len(data["checks"]) == 5


def test_doctor_says_when_the_files_no_longer_fit_together(run_script, tmp_path, sandbox):
    sandbox.project_config.mkdir(parents=True, exist_ok=True)
    (sandbox.project_config / "policy.md").write_text("r" * 600, encoding="utf-8")
    out = run_doctor(run_script, tmp_path, "--claude-version", "2.1.337")
    assert "of 9,500 chars: ok." in out

    (sandbox.project_config / "project.md").write_text("p" * 1_900, encoding="utf-8")
    (sandbox.project_config / "taste.md").write_text("t" * 1_400, encoding="utf-8")
    data = json.loads(run_doctor(run_script, tmp_path, "--claude-version", "2.1.337", "--json"))
    [check] = [check for check in data["checks"] if check["id"] == "policy"]
    assert check["status"] == "warn"
    assert any("not enough room" in line and "taste.md" in line for line in check["lines"])
    [total] = [line for line in check["lines"] if line.startswith("Session start: ")]
    needed, over = (int(number.replace(",", "")) for number in re.findall(r"needs ([\d,]+) of 9,500 chars, ([\d,]+) too many", total)[0])
    assert needed - over == 9_500


def test_doctor_counts_the_warnings_that_every_session_shows(run_script, tmp_path, sandbox):
    """They take room too. Without them the doctor said ok, and the next session was short of room."""
    sandbox.project_config.mkdir(parents=True, exist_ok=True)
    sandbox.user_config.mkdir(parents=True, exist_ok=True)
    (sandbox.user_config / "taste.md").write_text("u" * 1_600, encoding="utf-8")
    (sandbox.project_config / "project.md").write_text("p" * 2_000, encoding="utf-8")
    run_script("session_start.py", {"session_id": "s0", "source": "startup"})  # announces the install
    for size in range(1_700, 2_100, 20):
        (sandbox.project_config / "policy.md").write_text("r" * size, encoding="utf-8")
        message = run_script("session_start.py", {"session_id": "s1", "source": "startup"}).json.get("systemMessage", "")
        doctor = run_doctor(run_script, tmp_path, "--claude-version", "2.1.337")
        assert ("not enough room" in message) is ("too many" in doctor), size
