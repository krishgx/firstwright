"""Doctor report, hook heartbeats, and what hooks may write (acceptance 14 and 15)."""

import json
import os
import sys
import time

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

HOOKS = json.loads((PLUGIN_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]


def hook_scripts():
    """[(event, matcher, script file name)] from hooks.json (`sh .../launch.sh <script>`)."""
    found = []
    for event, entries in HOOKS.items():
        for entry in entries:
            for hook in entry["hooks"]:
                found.append((event, entry.get("matcher"), hook["command"].rsplit(" ", 1)[-1]))
    return found


def doctor(run_script, tmp_path, *args, **kwargs):
    wrapper = tmp_path / "doctor_cli.py"
    wrapper.write_text(
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        f"sys.argv = [{str(SCRIPTS_DIR / 'doctor.py')!r}] + {list(args)!r}\n"
        f"runpy.run_path({str(SCRIPTS_DIR / 'doctor.py')!r}, run_name='__main__')\n"
    )
    result = run_script(wrapper, stdin="", **kwargs)
    assert result.code == 0, result.stderr
    assert result.stderr == ""
    return result.stdout


def test_fresh_machine(run_script, tmp_path):
    empty_path = tmp_path / "empty-bin"
    empty_path.mkdir()
    out = doctor(run_script, tmp_path, env={"CLAUDE_PLUGIN_DATA": None, "PATH": str(empty_path)})
    assert "version unknown" in out and "minimum 2.1.334" in out
    assert "plugin data folder is not set" in out
    assert "Policy: " in out and "hook limit 9,500: ok" in out
    assert "Addenda: none." in out
    assert "ui-designer design:" in out
    assert "cleanup: false (default)" in out
    assert "cleanup_days: 7 (default)" in out
    assert "Cleanup: off; would delete if turned on: 0 " in out


def test_reports_each_ignored_project_role_map_entry_in_one_line(run_script, sandbox, tmp_path):
    for folder, data in ((sandbox.user_config, {"helper": "ui-designer", "rev": "surgeon-reviewer"}),
                         (sandbox.project_config, {"helper": "fullstack-developer",
                                                   "rev": "fullstack-developer",
                                                   "my-dev": "fullstack-developer"})):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "roles.json").write_text(json.dumps(data))
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337")
    ignored = [line for line in out.splitlines() if "Role map:" in line]
    assert len(ignored) == 2
    assert any("helper" in line and "fullstack-developer" in line for line in ignored)
    assert any("rev" in line for line in ignored)
    assert not any("my-dev" in line for line in ignored)


def test_no_role_map_line_without_ignored_entries(run_script, sandbox, tmp_path):
    sandbox.project_config.mkdir(parents=True, exist_ok=True)
    (sandbox.project_config / "roles.json").write_text(json.dumps({"my-dev": "fullstack-developer"}))
    assert "Role map:" not in doctor(run_script, tmp_path, "--claude-version", "2.1.337")


def test_finds_the_default_data_folder_when_none_is_given(run_script, tmp_path):
    config = tmp_path / "claude-config"
    data = config / "plugins" / "data" / "firstwright-inline"
    session = {"hook_event_name": "SessionStart", "session_id": "S1", "source": "startup"}
    run_script("policy.py", session, options={"guard": "warn"}, env={"CLAUDE_PLUGIN_DATA": str(data)})
    env = {"CLAUDE_PLUGIN_DATA": None, "CLAUDE_CONFIG_DIR": str(config)}
    out = doctor(run_script, tmp_path, "--session", "S1", "--claude-version", "2.1.337", env=env)
    assert "policy (SessionStart): ok, fired this session" in out
    assert "guard: warn\n" in out
    out = doctor(run_script, tmp_path, "--data-dir", "${CLAUDE_PLUGIN_DATA}", "--session", "S1", env=env)
    assert "policy (SessionStart): ok, fired this session" in out


def test_default_data_folder_id_comes_from_the_install(tmp_path):
    import subprocess

    config = tmp_path / "cfg"
    cached = config / "plugins" / "cache" / "my.market" / "firstwright" / "1.0.0"
    elsewhere = tmp_path / "elsewhere" / "fw"
    listed = tmp_path / "listed" / "fw"
    for folder in (cached, elsewhere, listed):
        folder.mkdir(parents=True)
    for name in ("firstwright-my-market", "firstwright-inline", "firstwright-other_mk-1"):
        (config / "plugins" / "data" / name).mkdir(parents=True)
    (config / "plugins" / "installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {"firstwright@other_mk-1": [{"installPath": str(listed)}]}}))
    script = tmp_path / "probe.py"
    script.write_text(
        "import json, sys\n"
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        "import doctor\n"
        "print(json.dumps([str(doctor.default_data_dir(r, sys.argv[1])) for r in sys.argv[2:]]))\n"
    )
    result = subprocess.run([sys.executable, str(script), str(config), str(cached), str(elsewhere), str(listed)],
                            capture_output=True, text=True, check=True)
    data = config / "plugins" / "data"
    assert json.loads(result.stdout) == [
        str(data / "firstwright-my-market"), str(data / "firstwright-inline"), str(data / "firstwright-other_mk-1"),
    ]


def test_plugin_folder_check_compares_the_session_with_the_installed_copy(tmp_path):
    import subprocess

    config = tmp_path / "cfg"
    live = tmp_path / "live"
    in_place = live / "plugins" / "fw"
    cached = config / "plugins" / "cache" / "gh" / "firstwright" / "2.0.0"
    old = tmp_path / "old-working-copy" / "fw"
    for folder in (in_place / ".claude-plugin", live / ".claude-plugin", cached, old):
        folder.mkdir(parents=True, exist_ok=True)
    (in_place / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "firstwright"}))
    (live / ".claude-plugin" / "marketplace.json").write_text(json.dumps(
        {"name": "local", "plugins": [{"name": "firstwright", "source": "./plugins/fw"}]}))
    (config / "plugins" / "known_marketplaces.json").write_text(json.dumps({
        "local": {"source": {"source": "directory", "path": str(live)}, "installLocation": str(live)},
        "gh": {"source": {"source": "github", "repo": "x/y"}}}))

    def install(market, path):
        (config / "plugins" / "installed_plugins.json").write_text(json.dumps(
            {"version": 2, "plugins": {f"firstwright@{market}": [{"installPath": str(path)}]}}))

    script = tmp_path / "probe.py"
    script.write_text(
        "import json, sys\n"
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        "import doctor\n"
        "print(json.dumps(doctor.section_plugin_folder(sys.argv[2], sys.argv[1], sys.argv[3])))\n"
    )

    def check_folder(root, data="firstwright-local"):
        out = subprocess.run([sys.executable, str(script), str(config), str(root), str(config / data)],
                             capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    install("local", config / "plugins" / "cache" / "local" / "firstwright" / "2.0.0")
    lines, status = check_folder(in_place)  # a folder marketplace runs the plugin in place
    assert status == "ok", lines
    lines, status = check_folder(old)  # a session started before the install moved
    assert status == "warn"
    assert str(old) in lines[0] and str(in_place) in lines[0]
    assert "restart Claude Code" in " ".join(lines)
    install("gh", cached)
    assert check_folder(cached)[1] == "ok"
    assert check_folder(old)[1] == "warn"
    lines, status = check_folder(old, data="firstwright-inline")
    assert status == "info" and "--plugin-dir" in lines[0]


def test_options_say_where_to_change_them(run_script, tmp_path):
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337")
    assert "/plugin, Installed tab, firstwright, Configure" in out
    assert "/plugin configure firstwright@firstwright" in out
    assert "/config" in out


def test_version_check(run_script, tmp_path):
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337 (Claude Code)")
    assert "Claude Code: 2.1.337, minimum 2.1.334: ok." in out
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.300 (Claude Code)")
    assert "2.1.300, minimum 2.1.334: too old" in out


def test_hook_activity_and_options_come_from_heartbeats(run_script, tmp_path):
    session = {"hook_event_name": "SessionStart", "session_id": "S1", "source": "startup"}
    run_script("policy.py", session, options={"cleanup": "true", "guard": "warn"})
    run_script("guard.py", {"hook_event_name": "PreToolUse", "session_id": "OLD",
                            "tool_name": "Bash", "tool_input": {"command": "ls"}})
    out = doctor(run_script, tmp_path, "--session", "S1", "--claude-version", "2.1.337")
    assert "policy (SessionStart): ok, fired this session" in out
    assert "guard (PreToolUse Bash|Edit|Write|MultiEdit|NotebookEdit): last ran" in out
    assert "not yet this session" in out
    assert "slots (SubagentStart): never ran" in out
    assert "cleanup: true\n" in out
    assert "guard: warn\n" in out
    assert "model: defaults (default)" in out
    assert "Cleanup: on;" in out


def test_reports_config_problems(run_script, sandbox, tmp_path):
    sandbox.user_config.mkdir(parents=True)
    (sandbox.user_config / "skills.json").write_text(
        json.dumps({"ui-designer": {"design": {"skill": "firstwright:no-such-skill"}}})
    )
    sandbox.project_config.mkdir()
    (sandbox.project_config / "policy.md").write_text("Project rule.\n")
    sub = sandbox.home / ".claude" / "projects" / "-p" / "s" / "subagents"
    sub.mkdir(parents=True)
    meta = sub / "agent-a1.meta.json"
    meta.write_text(json.dumps({"agentType": "firstwright:test-automator", "finished": True}))
    old = time.time() - 30 * 86_400
    os.utime(meta, (old, old))

    out = doctor(run_script, tmp_path, options={"cleanup_days": "zero"})
    assert "warning: firstwright: ui-designer slot 'design'" in out
    assert "Addenda: project 13 characters" in out
    assert "cleanup_days: 7 (default; the saved value 'zero' is not valid)" in out
    assert "would delete if turned on: 1 finished" in out
    assert meta.exists()


def test_reports_guard_command_additions(run_script, sandbox, tmp_path):
    assert "Guard command additions: none." in doctor(run_script, tmp_path)
    sandbox.user_config.mkdir(parents=True)
    (sandbox.user_config / "guard.json").write_text(json.dumps({"allow": {"exec": ["dc", "arch"]}}))
    sandbox.project_config.mkdir()
    (sandbox.project_config / "guard.json").write_text("{nope")
    out = doctor(run_script, tmp_path)
    assert "Guard command additions: user (exec: arch, dc). Ignored " in out
    assert "guard.json is not valid JSON." in out


def test_missing_python_is_a_loud_warning_with_the_fix(run_script, tmp_path):
    empty_path = tmp_path / "empty-bin"
    empty_path.mkdir()
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": str(empty_path)})
    assert "Python for hooks: WARNING: no Python 3.10 or newer found" in out
    assert "  Tried: `python3` (not on the PATH), `python` (not on the PATH), `py -3` (not on the PATH)." in out
    assert "no firstwright hook can run" in out and "firstwright agents are blocked" in out
    assert "python.org" in out and "Git for Windows" in out
    assert "mklink" not in out and "python3.cmd" not in out  # no hand-made python3.exe any more


def _fake_python(path, body=None):
    """A stand-in that runs the real interpreter (dropping `py`'s -3), or runs `body`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "#!/bin/sh\n" + (body or f'[ "$1" = "-3" ] && shift\nexec "{sys.executable}" "$@"\n'),
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell stand-ins for python3")
def test_python_the_launcher_picks_is_reported_with_what_it_skipped(run_script, tmp_path):
    have = ".".join(str(n) for n in sys.version_info[:3])
    store = _fake_python(tmp_path / "Microsoft" / "WindowsApps" / "python3", STORE_STUB)
    old = _fake_python(tmp_path / "old" / "python", "echo 'Python 3.9.18'\n")
    py = _fake_python(tmp_path / "good" / "py")
    path = os.pathsep.join(str(p.parent) for p in (store, old, py))
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": path})
    assert f"Python for hooks: the launcher picks `py -3`, Python {have} at {py}: ok." in out
    assert (
        f"  Skipped: `python3` (did not run at {store}), "
        f"`python` (Python 3.9.18 at {old}; needs 3.10 or newer)."
    ) in out
    assert "Store stub" not in out

    store_python = _fake_python(tmp_path / "Store" / "WindowsApps" / "python3")
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": str(store_python.parent)})
    assert f"Python for hooks: the launcher picks `python3`, Python {have} at {store_python}: ok." in out

    python3 = _fake_python(tmp_path / "first" / "python3")
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337",
                 env={"PATH": os.pathsep.join([str(python3.parent), path])})
    assert f"Python for hooks: the launcher picks `python3`, Python {have} at {python3}: ok." in out
    assert "Skipped" not in out

    stub = _fake_python(tmp_path / "stub" / "python3", "exit 9009\n")  # what the Store stub does
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": str(stub.parent)})
    assert "Python for hooks: WARNING: no Python 3.10 or newer found" in out
    assert f"`python3` (did not run at {stub})" in out
    assert "App execution aliases" not in out


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell stand-ins for python3")
def test_the_launchers_cached_choice_is_reported_and_a_stale_one_deleted(run_script, sandbox, tmp_path):
    py = _fake_python(tmp_path / "good" / "py")
    env = {"PATH": str(py.parent)}
    cache = sandbox.data / "python-choice"
    sandbox.data.mkdir(parents=True, exist_ok=True)

    cache.write_text(f"{py.parent}\n{tmp_path}\npy -3\n", encoding="utf-8")
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env=env)
    assert f"  Cached choice: `py -3` (saved in {tmp_path}): agrees." in out
    assert cache.exists()
    assert (
        f"  If hooks block every call, delete {cache} from your own terminal (not through Claude Code),"
        " then try again." in out
    )

    cache.write_text(f"{py.parent}\n{tmp_path}\npython3\n", encoding="utf-8")
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env=env)
    assert (
        f"  Cached choice: `python3` (saved in {tmp_path}), but this check picks `py -3`:"
        " deleted it, so the next hook call looks again." in out
    )
    assert not cache.exists()

    cache.write_text(f"{py.parent}\n{tmp_path}\npython3\n", encoding="utf-8")
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": str(tmp_path / "none")})
    assert "but this check finds no usable Python: deleted it" in out
    assert not cache.exists()

    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env=env)
    assert "  Cached choice: none." in out


STORE_STUB = (
    "echo 'Python was not found; run without arguments to install from the Microsoft Store.'\n"
    "exit 9009\n"
)
# The launcher's rule, mirrored by test_launcher.VERSION_ANSWERS: output starts with
# `Python <major>.<minor>`, minor followed by `.` or the end, and is 3.10 or newer.
VERSION_ANSWERS = {
    "Python 3.12.1": "3.12.1", "Python 3.12": "3.12", "Python 3.13.0rc1": "3.13.0",
    "Python 3.12.1\r": "3.12.1", "Python 3.10.0 (extra)": "3.10.0",
    "3.12.1": None, "python 3.12.1": None, "Python 3": None, "Python 310": None,
    "Python 3.12rc1": None, "PyPy Python 3.12.1": None, "": None,
}


@pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell stand-ins for python3")
@pytest.mark.parametrize("answer,have", VERSION_ANSWERS.items())
def test_python_version_is_read_like_the_launcher(run_script, tmp_path, answer, have):
    shell = "printf '%s\\n' '" + answer.replace("\r", "'\"$(printf '\\r')\"'") + "'\n"
    stub = _fake_python(tmp_path / "bin" / "python3", shell)
    out = doctor(run_script, tmp_path, "--claude-version", "2.1.337", env={"PATH": str(stub.parent)})
    if have:
        assert f"the launcher picks `python3`, Python {have} at {stub}: ok." in out
    else:
        assert f"`python3` (did not run at {stub})" in out


# --- acceptance 15 -----------------------------------------------------------


def _snapshot(root, skip):
    state = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if os.path.join(folder, d) not in skip and d != "__pycache__"]
        for name in files:
            path = os.path.join(folder, name)
            st = os.lstat(path)
            state[path] = (st.st_size, st.st_mtime_ns)
    return state


def _payload(event, matcher, project):
    base = {"session_id": "S", "hook_event_name": event, "cwd": str(project),
            "transcript_path": str(project / "missing.jsonl")}
    if event == "SessionStart":
        return dict(base, source="startup")
    if event == "SubagentStart":
        return dict(base, agent_id="a1", agent_type="firstwright:ui-designer")
    if matcher == "Agent":
        return dict(base, tool_name="Agent",
                    tool_input={"subagent_type": "firstwright:test-automator", "prompt": "x"})
    return dict(base, agent_type="firstwright:fullstack-developer", tool_name="Bash",
                tool_input={"command": "ls"})


def test_hooks_write_only_to_data_dir_temp_and_project_folder(run_script, sandbox, tmp_path):
    (sandbox.home / ".claude" / "projects").mkdir(parents=True)
    sandbox.project_config.mkdir()
    allowed = {str(sandbox.data), str(sandbox.project_config)}
    watched = [tmp_path, PLUGIN_ROOT]
    before = {str(r): _snapshot(r, allowed) for r in watched}

    scripts = hook_scripts()
    for options in ({}, {"cleanup": "true", "model": "session", "guard": "warn"}):
        for event, matcher, script in scripts:
            payload = _payload(event, matcher, sandbox.project)
            result = run_script(script, payload, options=options)
            assert result.code == 0, (script, result.stderr)

    after = {str(r): _snapshot(r, allowed) for r in watched}
    probe_files = {str(tmp_path / "probe.py")}
    for root, now in after.items():
        changed = {p for p in set(before[root]) | set(now)
                   if before[root].get(p) != now.get(p) and p not in probe_files}
        assert not changed, changed

    beats = {p.stem for p in (sandbox.data / "heartbeat").glob("*.json")}
    assert beats == {s[:-3] for _, _, s in scripts}


# --- M2: hand-installed setup, tracker, eject drift, automatic checks ------


def doctor_json(run_script, tmp_path, *args, **kwargs):
    return json.loads(doctor(run_script, tmp_path, "--json", *args, **kwargs))


def check(report, check_id):
    [found] = [c for c in report["checks"] if c["id"] == check_id]
    return found


def _tree(root):
    """Every path under root with its bytes or link target, to prove nothing was written."""
    state = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in dirs + files:
            path = os.path.join(folder, name)
            if os.path.islink(path):
                state[path] = ("link", os.readlink(path))
            elif os.path.isfile(path):
                st = os.stat(path)
                with open(path, "rb") as handle:
                    state[path] = (handle.read(), st.st_mode, st.st_mtime_ns)
            else:
                state[path] = ("dir", os.stat(path).st_mode)
    return state


@pytest.mark.parametrize("custom_config", [False, True])
@pytest.mark.skipif(os.name == "nt", reason="the hand-installed setup only existed on macOS")
def test_lists_every_hand_installed_piece_and_writes_nothing(run_script, sandbox, tmp_path, custom_config):
    from oldsetup_fixture import ALL_PIECE_IDS, plant_old_setup

    config = sandbox.home / "claude-config" if custom_config else sandbox.home / ".claude"
    plant_old_setup(sandbox.home, config)
    env = {"CLAUDE_CONFIG_DIR": str(config)} if custom_config else {}
    before = _tree(sandbox.home)

    report = doctor_json(run_script, tmp_path, env=env)
    text = doctor(run_script, tmp_path, env=env)

    assert _tree(sandbox.home) == before
    old = check(report, "old_setup")
    assert old["status"] == "warn"
    assert sorted(p["id"] for p in old["pieces"]) == sorted(ALL_PIECE_IDS)
    by_id = {p["id"]: p for p in old["pieces"]}
    link = by_id["skill-link:make-tickets"]
    assert link["remove"] == {"action": "unlink", "path": str(config / "skills" / "make-tickets")}
    assert by_id["claude-md-policy-import"]["remove"]["lines"] == [
        "<!-- agentfw:policy import, managed by agentfw -->", "@~/.claude/orchestration/POLICY.md"]
    assert by_id["panel-settings"]["remove"]["keys"] == [
        ["enabledPlugins", "agentfw@krish-mods"], ["extraKnownMarketplaces", "krish-mods"]]
    assert by_id["launchd-job"]["remove"] == {
        "action": "launchd_unload_then_delete", "label": "local.agentfw.cleanup",
        "path": str(sandbox.home / "Library" / "LaunchAgents" / "local.agentfw.cleanup.plist")}
    assert "/firstwright:migrate" in text
    assert text.count("  - ") >= len(ALL_PIECE_IDS)
    for path in ("my-helper.md", "docs-writer.md", "prototype", "stageshow", "caveman", "mintask-setup"):
        assert path not in json.dumps(old["pieces"])


def test_clean_home_reports_no_hand_installed_setup(run_script, sandbox, tmp_path):
    from oldsetup_fixture import plant_leave_alone

    plant_leave_alone(sandbox.home)
    (sandbox.home / ".claude" / "agents" / "surgeon-reviewer.md").write_text(
        "---\nname: surgeon-reviewer\n---\nMy own reviewer.\n")
    report = doctor_json(run_script, tmp_path)
    old = check(report, "old_setup")
    assert old == {"id": "old_setup", "status": "ok", "lines": old["lines"], "pieces": []}
    assert "Hand-installed setup: none found." in doctor(run_script, tmp_path)


def _plant_mintask_addon(sandbox, enabled):
    root = sandbox.home / "plugins-cache" / "firstwright-mintask"
    (root / "skills" / "tracker").mkdir(parents=True, exist_ok=True)
    (root / "skills" / "tracker" / "SKILL.md").write_text("---\nname: tracker\n---\n")
    claude = sandbox.home / ".claude"
    (claude / "plugins").mkdir(parents=True, exist_ok=True)
    key = "firstwright-mintask@market"
    (claude / "plugins" / "installed_plugins.json").write_text(json.dumps(
        {"version": 2, "plugins": {key: [{"scope": "user", "installPath": str(root)}]}}))
    (claude / "settings.json").write_text(json.dumps({"enabledPlugins": {key: enabled}}))


def test_reports_missing_tracker_addon_and_invalid_options(run_script, sandbox, tmp_path):
    _plant_mintask_addon(sandbox, enabled=False)
    report = doctor_json(run_script, tmp_path, options={"tracker": "mintask"})
    tracker = check(report, "tracker")
    assert tracker["status"] == "warn"
    assert tracker["lines"][0].startswith("Tracker warning:") and "firstwright-mintask:tracker" in tracker["lines"][0]
    assert "Next step" in tracker["lines"][1]

    _plant_mintask_addon(sandbox, enabled=True)
    assert check(doctor_json(run_script, tmp_path, options={"tracker": "mintask"}), "tracker")["status"] == "ok"

    out = doctor(run_script, tmp_path, options={"tracker": "jira", "guard": "loud"})
    assert "option 'tracker' has the invalid value 'jira'" in out
    assert "option 'guard' has the invalid value 'loud'" in out
    options = check(doctor_json(run_script, tmp_path, options={"guard": "loud"}), "options")
    assert options["status"] == "warn"


def test_reports_drift_of_an_ejected_agent(run_script, sandbox, tmp_path):
    import shutil

    root = tmp_path / "plugin-copy"
    shutil.copytree(PLUGIN_ROOT, root, ignore=shutil.ignore_patterns("__pycache__"))
    env = {"CLAUDE_PLUGIN_ROOT": str(root)}
    launcher = tmp_path / "launch_eject.py"
    launcher.write_text(
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        "sys.argv = ['eject.py', 'fullstack-developer', 'my-dev']\n"
        f"runpy.run_path({str(SCRIPTS_DIR / 'eject.py')!r}, run_name='__main__')\n"
    )
    assert run_script(launcher, stdin="", env=env).code == 0
    version = json.loads((root / ".claude-plugin" / "plugin.json").read_text())["version"]

    drift = check(doctor_json(run_script, tmp_path, env=env), "eject_drift")
    assert drift["status"] == "ok" and drift["agents"][0]["drifted"] is False

    agent = root / "agents" / "fullstack-developer.md"
    agent.write_text(agent.read_text() + "\nA new rule.\n")
    manifest = root / ".claude-plugin" / "plugin.json"
    manifest.write_text(manifest.read_text().replace(f'"{version}"', '"9.9.9"'))
    drift = check(doctor_json(run_script, tmp_path, env=env), "eject_drift")
    assert drift["status"] == "warn"
    assert drift["agents"] == [{"name": "my-dev", "agent": "fullstack-developer", "scope": "project",
                                "recorded_version": version, "current_version": "9.9.9",
                                "drifted": True, "path": drift["agents"][0]["path"]}]
    out = doctor(run_script, tmp_path, env=env)
    assert f"'my-dev' (project, from fullstack-developer in plugin {version})" in out
    assert "now 9.9.9" in out


def test_warns_when_the_project_has_no_automatic_checks(run_script, sandbox, tmp_path):
    report = doctor_json(run_script, tmp_path)
    auto = check(report, "automatic_checks")
    assert auto["status"] == "warn" and auto["found"] == []
    assert "no CI workflow or git hook" in doctor(run_script, tmp_path)

    hooks = sandbox.project / ".git" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "pre-commit.sample").write_text("#!/bin/sh\nnpm test\n")
    (sandbox.project / ".github" / "workflows").mkdir(parents=True)
    (sandbox.project / ".github" / "workflows" / "release.yml").write_text("steps:\n  - run: ./publish\n")
    assert check(doctor_json(run_script, tmp_path), "automatic_checks")["status"] == "warn"

    (sandbox.project / ".github" / "workflows" / "ci.yml").write_text(
        "jobs:\n  test:\n    steps:\n      - uses: actions/checkout@v4\n      - run: python -m pytest -q\n")
    auto = check(doctor_json(run_script, tmp_path), "automatic_checks")
    assert auto["status"] == "ok" and auto["found"] == [".github/workflows/ci.yml"]


def test_a_git_hook_or_hook_manager_counts_as_automatic_checks(run_script, sandbox, tmp_path):
    hooks = sandbox.project / ".git" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "pre-push").write_text("#!/bin/sh\nruff check .\n")
    (sandbox.project / "lefthook.yml").write_text("pre-commit:\n  commands:\n    lint:\n      run: eslint .\n")
    auto = check(doctor_json(run_script, tmp_path), "automatic_checks")
    assert auto["status"] == "ok" and auto["found"] == [".git/hooks/pre-push", "lefthook.yml"]


def test_json_lists_every_check(run_script, tmp_path):
    report = doctor_json(run_script, tmp_path, "--claude-version", "2.1.337")
    assert report["plugin_version"]
    assert [c["id"] for c in report["checks"]] == [
        "claude_version", "plugin_folder", "python", "hooks", "policy", "slots", "options", "tracker",
        "eject_drift", "automatic_checks", "old_setup", "cleanup"]
    for item in report["checks"]:
        assert item["status"] in {"ok", "warn", "info"} and item["lines"]
    assert check(report, "claude_version")["status"] == "ok"
