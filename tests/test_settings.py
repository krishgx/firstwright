"""firstwright.conf: which place wins, mistakes, the move from the older places, and who reads it."""

import json
import os
import sys
import time

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import config_cmd
import first_run
import fleet
import fwlib
import policy
import session_start
import settings
import skills_cmd
import slotlib

OPTION = "CLAUDE_PLUGIN_OPTION_"


@pytest.fixture(autouse=True)
def sealed(monkeypatch, sandbox):
    """This process sees only the sandbox, as a hook of a fresh install would."""
    for name in [n for n in os.environ if n.startswith(("CLAUDE", "XDG_"))]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(sandbox.home))
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(PLUGIN_ROOT))
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(sandbox.data))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(sandbox.project))
    yield
    for name in [n for n in os.environ if n.startswith(OPTION)]:  # load_options exports them
        del os.environ[name]


@pytest.fixture
def put(sandbox):
    """Write a file in the user's or the project's firstwright folder: text, bytes, or data as JSON."""

    def write(scope, name, content):
        path = (sandbox.user_config if scope == "user" else sandbox.project_config) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    return write


def used(key):
    [row] = [row for row in settings.effective() if row.setting.key == key]
    return row.value, row.place


def tree(*folders):
    return {str(p): p.read_bytes() for folder in folders for p in folder.rglob("*") if p.is_file()}


# --- which place wins --------------------------------------------------------------


def test_config_precedence_step_by_step(put):
    def now():
        assert fwlib.load_config().get("worktree_setup", "") == used("setup_command")[0]
        return used("setup_command")

    assert now() == ("", "default")
    put("user", "config.json", {"worktree_setup": "user json"})
    assert now() == ("user json", "~/.config/firstwright/config.json")
    put("user", "firstwright.conf", "[worktrees]\nsetup_command = user conf\n")
    assert now() == ("user conf", "~/.config/firstwright/firstwright.conf")
    put("project", "config.json", {"worktree_setup": "project json"})
    assert now() == ("project json", ".firstwright/config.json")
    put("project", "firstwright.conf", "[worktrees]\nsetup_command = project conf\n")
    assert now() == ("project conf", ".firstwright/firstwright.conf")
    put("project", "firstwright.conf", "[worktrees]\nsetup_command =\n")
    assert now() == ("project json", ".firstwright/config.json")


def test_skill_precedence_step_by_step(put):
    def now():
        skill, source = next((s["chosen"], s["chosen_source"]) for s in slotlib.resolve("ui-designer", slotlib.Installed()))
        assert used("design")[0]["skill"] == skill
        return skill, source

    def saved(name):
        return {"ui-designer": {"design": {"skill": name}}}

    assert now() == ("impeccable:impeccable", "default")
    put("user", "skills.json", saved("user:json"))
    assert now() == ("user:json", "user")
    put("user", "firstwright.conf", "[skills]\ndesign = user:conf\n")
    assert now() == ("user:conf", "user")
    put("project", "skills.json", saved("project:json"))
    assert now() == ("project:json", "project")
    put("project", "firstwright.conf", "[skills]\ndesign = project:conf\n")
    assert now() == ("project:conf", "project")


def test_option_precedence_step_by_step(put, monkeypatch):
    def now():
        assert fwlib.option("tracker") == used("tracker")[0]
        return used("tracker")

    assert now() == ("none", "default")
    monkeypatch.setenv(OPTION + "TRACKER", "github")
    assert now() == ("github", "plugin option")
    put("user", "firstwright.conf", "[tickets]\ntracker = mintask\n")
    assert now() == ("mintask", "~/.config/firstwright/firstwright.conf")
    put("project", "firstwright.conf", "[Tickets]\nTracker = None\n")
    assert now() == ("none", ".firstwright/firstwright.conf")


def test_every_setting_reaches_the_code_that_uses_it(put):
    put("user", "firstwright.conf", (
        "[team]\ndesigner = off\nsecurity_reviewer = no\n[safety]\nguard = warn\n"
        "[tickets]\ntracker = github\nmintask_project = FW\ngithub_repo = acme/app\n"
        "[worktrees]\ncreate = auto\nkeep_main_clean = yes\nsetup_command = make\n"
        "[skills]\ndesign = a:b, c, d\ntest_first = e\nmotion = f\nbrowser_testing = builtin\n"
    ))
    assert [fwlib.option(key) for key in ("designer", "security_reviewer", "guard", "tracker", "model")] == [False, False, "warn", "github", "defaults"]
    assert fwlib.load_config() == {
        "mintask": {"project": "FW"}, "github": {"repo": "acme/app"},
        "worktrees": "auto", "keep_main_clean": True, "worktree_setup": "make",
    }
    assert slotlib.load_choices() == {"project": {}, "user": {
        "ui-designer": {"design": {"skill": "a:b", "extras": ["c", "d"]}},
        "fullstack-developer": {"test-first": {"skill": "e", "extras": []}, "motion": {"skill": "f", "extras": []}},
        "test-automator": {"browser-testing": {"skill": "builtin", "extras": []}},
    }}
    assert settings.problems() == []


def test_conf_values_leave_other_json_keys_alone(put):
    put("project", "config.json", {"mintask": {"project": "OLD", "notes": "n"}, "antigravity": {"models": {"x": 1}}})
    put("project", "firstwright.conf", "[tickets]\nmintask_project = NEW\n")
    assert fwlib.load_config() == {"mintask": {"project": "NEW", "notes": "n"}, "antigravity": {"models": {"x": 1}}}


# --- mistakes ----------------------------------------------------------------------


def test_the_guard_in_a_projects_conf_does_not_count_and_is_reported(put, monkeypatch):
    put("project", "firstwright.conf", "[safety]\nguard = warn\n")
    assert fwlib.option("guard") == "enforce"
    [problem] = settings.problems()
    assert ".firstwright/firstwright.conf, line 2" in problem and "'guard'" in problem
    monkeypatch.setenv(OPTION + "GUARD", "warn")
    assert fwlib.option("guard") == "warn"
    put("user", "firstwright.conf", "[safety]\nguard = enforce\n")
    assert fwlib.option("guard") == "enforce"


def test_a_mistake_is_reported_with_its_line_and_the_weaker_place_counts(put, monkeypatch):
    monkeypatch.setenv(OPTION + "DESIGNER", "false")
    put("user", "config.json", {"worktrees": "auto"})
    put("user", "firstwright.conf", (
        "[team]\ndesigner = maybe\n[worktrees]\ncreate = sometimes\nbranch = x\n[skills]\ndesign = two words\nmotion = a,,b\n[extra]\na = 1\nb = 2\nbroken\n"
    ))
    assert fwlib.option("designer") is False
    assert fwlib.load_config()["worktrees"] == "auto"
    assert slotlib.load_choices()["user"] == {}
    found = settings.read("user")[1]
    assert [p.split(": ")[1].split(" ")[-1] for p in found] == ["2", "4", "5", "7", "8", "10", "12"]
    assert "use on or off" in found[0] and "use ask or auto" in found[1] and "[extra]" in found[5]


def test_an_invalid_option_is_no_problem_once_the_conf_sets_it(put, monkeypatch):
    monkeypatch.setenv(OPTION + "TRACKER", "jira")
    assert len(fwlib.option_warnings()) == 1
    put("user", "firstwright.conf", "[tickets]\ntracker = mintask\n")
    assert fwlib.option_warnings() == []


@pytest.mark.parametrize("content", [b"\xff\xfe[\x00", b"[safety\nguard = warn\n", b"= = =\n[]\n\x07\n"])
def test_a_broken_file_breaks_no_hook_and_not_the_doctor(put, run_script, content):
    put("user", "firstwright.conf", content)
    put("project", "firstwright.conf", content)
    denied = run_script("guard.py", {
        "hook_event_name": "PreToolUse", "agent_type": "firstwright:surgeon-reviewer",
        "tool_name": "Write", "tool_input": {"file_path": "a.py"},
    })
    decision = denied.json["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny" and "BLOCKED" in decision["permissionDecisionReason"]
    started = run_script("session_start.py", {"hook_event_name": "SessionStart", "session_id": "s", "source": "startup"}).json
    assert "error" not in started["systemMessage"]
    assert "~/.config/firstwright/firstwright.conf" in started["systemMessage"] and ": .firstwright/firstwright.conf" in started["systemMessage"]
    doctor = run_script("doctor.py", stdin="")
    assert "hit an error" not in doctor.stdout and "warning: firstwright: .firstwright/firstwright.conf" in doctor.stdout


def test_the_guard_never_reads_the_projects_file(put, monkeypatch):
    put("user", "firstwright.conf", "[safety]\nguard = warn\n")
    monkeypatch.setattr(settings.fwlib, "project_folder", lambda: pytest.fail("the project's folder was read"))
    assert fwlib.option("guard") == "warn"


def test_the_reminders_read_no_json_file(put, monkeypatch):
    put("project", "firstwright.conf", "[reminders]\nsuggest_compact_at = 40\n")
    monkeypatch.setattr(fwlib, "_read_json", lambda path: pytest.fail(f"{path} was read"))
    assert [row.value for row in settings.effective("reminders")] == [True, 40, 75]


def test_only_the_first_problems_of_a_file_are_shown(put, run_script):
    put("user", "firstwright.conf", "[team]\n" + "broken\n" * 5)
    put("project", "firstwright.conf", "[team]\n" + "broken\n" * 5 + "[reminders]\nsuggest_compact_at = 90\nsuggest_clear_at = 80\n")
    found = settings.problems()
    assert len(found) == 11
    assert "line 6" in found[9] and found[10] == "firstwright: .firstwright/firstwright.conf: 1 more problem."
    put("project", "firstwright.conf", "[team]\n" + "broken\n" * 3000)
    assert settings.problems()[10] == "firstwright: .firstwright/firstwright.conf: 2,995 more problems."
    assert json.loads(settings._show(True))["problems"] == settings.problems()
    started = run_script("session_start.py", {"hook_event_name": "SessionStart", "session_id": "s", "source": "startup"}).json
    assert started["systemMessage"].count(": .firstwright/firstwright.conf") == 6
    assert run_script("doctor.py", stdin="").stdout.count("warning: firstwright: .firstwright/firstwright.conf") == 6


# --- moving ------------------------------------------------------------------------


def chosen_skills():
    return [(s["slot"], s["chosen"], s["extras"]) for role in fwlib.load_roles()["roles"] for s in slotlib.resolve(role, slotlib.Installed())]


@pytest.mark.parametrize("users", ["skills.json", "firstwright.conf"])
def test_init_never_puts_the_users_own_extras_in_the_projects_file(put, sandbox, users):
    put("user", users, "[skills]\ndesign = a, mine\n" if users == "firstwright.conf" else {"ui-designer": {"design": {"skill": "a", "extras": ["mine"]}}})
    old = put("project", "skills.json", {
        "ui-designer": {"design": {"skill": "p"}},
        "fullstack-developer": {"motion": {"skill": "q", "extras": []}, "test-first": {"skill": "r", "extras": ["team"]}},
    })
    before = chosen_skills()
    assert ("design", "p", ["mine"]) in before
    done = "\n".join(settings.init("project"))
    assert chosen_skills() == before
    text = (sandbox.project_config / "firstwright.conf").read_text()
    assert "motion = q\n" in text and "test_first = r, team\n" in text and "design" not in text and "mine" not in text
    assert f"'design' stays in {old}, because your own extra skills" in done
    assert json.loads(old.read_text()) == {"ui-designer": {"design": {"skill": "p"}}}
    assert settings.to_move("project")[0] == {}  # so no session asks to move it again


@pytest.mark.parametrize(("args", "line", "told"), [([], "design = p", True), (["--extras", "mine"], "design = p, mine", False)])
def test_choosing_a_project_skill_leaves_the_users_own_extras_out(put, sandbox, capsys, args, line, told):
    put("user", "firstwright.conf", "[skills]\ndesign = a, mine\n")
    assert skills_cmd.main(["set", "ui-designer", "design", "p", "--scope", "project", *args]) == 0
    assert (sandbox.project_config / "firstwright.conf").read_text().endswith(f"[skills]\n{line}\n")
    assert ("Your own extra skills (mine)" in capsys.readouterr().out) is told


def files_in(folder):
    return {str(path.relative_to(folder)): path.read_text() for path in folder.rglob("*") if path.is_file()}


SAVES = [
    (settings, "set", "worktrees.create", "auto", "--scope", "project"),
    (settings, "init", "--scope", "project"),
    (config_cmd, "set", "worktrees", "auto"),
    (skills_cmd, "set", "ui-designer", "design", "p", "--scope", "project"),
    (fleet, "init", "--scope", "project"),
    (fleet, "use", "one", "--scope", "project"),
    (fleet, "set", "developer", "claude, opus, low", "--scope", "project"),
]


@pytest.mark.parametrize("save", SAVES, ids=lambda save: " ".join([save[0].__name__, *save[1:3]]))
@pytest.mark.parametrize("linked", ["folder", "file"])
def test_a_project_save_never_follows_a_link_out_of_the_project(put, sandbox, capsys, linked, save):
    outside = sandbox.home / "elsewhere"
    outside.mkdir()
    put("user", "fleet.conf", "[fleet]\nuse = one\n[one]\ndeveloper = claude, opus, high\n")
    if linked == "folder":
        (outside / "config.json").write_text('{"worktrees": "ask"}')
        sandbox.project_config.symlink_to(outside)
    else:
        sandbox.project_config.mkdir()
        for name in ("firstwright.conf", "fleet.conf", "config.json"):
            if save[:2] == (fleet, "init") and name == "fleet.conf":
                (sandbox.project_config / name).symlink_to(outside / "new.conf")  # a link to nothing yet
                continue
            (outside / name).write_text('{"worktrees": "ask"}' if name.endswith("json") else "# not the project's\n")
            (sandbox.project_config / name).symlink_to(outside / name)
    before = files_in(outside), files_in(sandbox.user_config)
    try:
        told = save[0].main(list(save[1:]))
    except SystemExit as stop:  # skills_cmd leaves with its message
        told = stop.code
    assert told != 0
    assert "outside the project, so nothing was changed" in f"{told} {capsys.readouterr().err}"
    assert (files_in(outside), files_in(sandbox.user_config)) == before


def test_a_link_inside_the_project_and_the_users_own_links_still_work(sandbox):
    shared, dotfiles = sandbox.project / "shared", sandbox.home / "dotfiles"
    for link, real in ((sandbox.project_config, shared), (sandbox.user_config, dotfiles)):
        real.mkdir()
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(real)
    for scope, real in (("project", shared), ("user", dotfiles)):
        settings.change("worktrees.create", "auto", scope)
        assert "create = auto\n" in (real / "firstwright.conf").read_text()


def test_init_leaves_extras_without_a_skill_and_says_so(put):
    put("user", "skills.json", {"ui-designer": {"design": {"skill": "a"}}})
    old = put("project", "skills.json", {"ui-designer": {"design": {"extras": ["b"]}}})
    before = chosen_skills()
    assert ("design", "a", ["b"]) in before
    done = "\n".join(settings.init("project"))
    assert f"'design' stays in {old}" in done and "no skill" in done
    assert chosen_skills() == before and old.exists()
    assert settings.to_move("project")[0] == {}


@pytest.mark.parametrize("data", [{"worktrees": "auto"}, {"worktrees": "auto", "antigravity": {"models": {"x": 1}}}])
def test_the_move_keeps_a_linked_json_file_a_link_with_its_mode(put, sandbox, data):
    real = sandbox.home / "dotfiles.json"
    real.write_text(json.dumps(data))
    real.chmod(0o644)
    link = sandbox.user_config / "config.json"
    link.parent.mkdir(parents=True)
    link.symlink_to(real)
    settings.init("user")
    assert link.is_symlink()
    assert json.loads(real.read_text()) == {key: value for key, value in data.items() if key != "worktrees"}
    assert real.stat().st_mode & 0o777 == 0o644
    assert "Nothing to change" in settings.init("user")[0]


def test_init_carries_everything_over_and_a_second_run_changes_nothing(put, sandbox, monkeypatch):
    monkeypatch.setenv(OPTION + "TRACKER", "mintask")
    monkeypatch.setenv(OPTION + "GUARD", "warn")
    monkeypatch.setenv(OPTION + "DESIGNER", "false")
    config = {
        "worktrees": "auto", "keep_main_clean": True, "worktree_setup": "make all",
        "mintask": {"project": "FW", "notes": "n"}, "github": {"repo": "acme/app"}, "antigravity": {"models": {"x": 1}},
    }
    old = put("user", "config.json", config)
    skills = put("user", "skills.json", {"ui-designer": {"design": {"skill": "a:b", "extras": ["c"]}}})
    before = [(row.setting, row.value) for row in settings.effective()]

    settings.init("user")

    assert [(row.setting, row.value) for row in settings.effective()] == before
    assert {row.place for row in settings.effective()} == {"~/.config/firstwright/firstwright.conf", "default"}
    text = (sandbox.user_config / "firstwright.conf").read_text()
    for line in ("designer = off", "security_reviewer = on", "guard = warn", "tracker = mintask", "mintask_project = FW", "github_repo = acme/app",
                 "create = auto", "keep_main_clean = yes", "setup_command = make all", "design = a:b, c", "motion ="):
        assert f"\n{line}\n" in text
    assert settings.problems() == []
    # An add-on that is not updated yet still reads its project or repository from here.
    assert json.loads(old.read_text()) == {key: config[key] for key in ("mintask", "github", "antigravity")}
    assert not skills.exists()
    day = time.strftime("%Y-%m-%d")
    assert json.loads((sandbox.user_config / f"config.json.bak-{day}").read_text()) == config
    assert (sandbox.user_config / f"skills.json.bak-{day}").exists()

    files = tree(sandbox.user_config, sandbox.project)
    assert "Nothing to change" in settings.init("user")[0]
    assert tree(sandbox.user_config, sandbox.project) == files
    assert not settings.in_old_places()


def test_init_writes_a_full_file_that_changes_nothing_for_a_new_user(sandbox):
    before, text = [(row.setting, row.value) for row in settings.effective()], policy.assemble()
    settings.init("user")
    assert [(row.setting, row.value) for row in settings.effective()] == before
    assert policy.assemble() == text
    assert slotlib.load_choices() == {"user": {}, "project": {}}
    written = (sandbox.user_config / "firstwright.conf").read_text()
    assert all(f"\n{setting.key} =" in written for setting in settings.table())
    assert [p.name for p in sandbox.user_config.iterdir()] == ["firstwright.conf"]


def test_init_adds_only_what_is_missing_to_a_file_that_exists(put):
    conf = put("user", "firstwright.conf", "# mine\n[worktrees]\ncreate = ask # keep\nsetup_command =  # none yet\n")
    old = put("user", "config.json", {"worktrees": "auto", "keep_main_clean": True, "worktree_setup": "make"})
    settings.init("user")
    assert conf.read_text() == "# mine\n[worktrees]\ncreate = ask # keep\nsetup_command = make  # none yet\nkeep_main_clean = yes\n"
    assert json.loads(old.read_text()) == {"worktrees": "auto"}


def test_init_for_a_project_takes_only_what_its_json_files_hold(put, sandbox, monkeypatch):
    monkeypatch.setenv(OPTION + "TRACKER", "mintask")
    assert "not needed" in settings.init("project")[0]
    assert not sandbox.project_config.exists()
    old = put("project", "config.json", {"mintask": {"project": "FW"}, "worktrees": "auto"})
    settings.init("project")
    text = (sandbox.project_config / "firstwright.conf").read_text()
    assert text.endswith("\n\n[tickets]\nmintask_project = FW\n\n[worktrees]\ncreate = auto\n") and "tracker" not in text
    assert json.loads(old.read_text()) == {"mintask": {"project": "FW"}}
    assert used("mintask_project") == ("FW", ".firstwright/firstwright.conf")

    files = tree(sandbox.project)
    assert "Nothing to change" in settings.init("project")[0]
    assert tree(sandbox.project) == files


def test_init_removes_a_json_file_that_it_empties(put):
    old = put("project", "config.json", {"worktrees": "auto"})
    settings.init("project")
    assert not old.exists()


def test_init_leaves_what_the_file_cannot_hold_where_it_is(put):
    old = put("user", "config.json", {"worktree_setup": "make # all", "worktrees": "auto"})
    skills = put("user", "skills.json", "{broken")
    done = "\n".join(settings.init("user"))
    assert "'setup_command' stays in" in done and "not a valid JSON file" in done
    assert json.loads(old.read_text()) == {"worktree_setup": "make # all"}
    assert skills.read_text() == "{broken"
    assert used("setup_command")[0] == "make # all"
    assert not settings.in_old_places()


def test_init_keeps_an_earlier_backup(put, sandbox):
    first = {"worktrees": "auto"}
    put("project", "config.json", first)
    settings.init("project")
    put("project", "config.json", {"keep_main_clean": True})
    settings.init("project")
    day = time.strftime("%Y-%m-%d")
    assert json.loads((sandbox.project_config / f"config.json.bak-{day}").read_text()) == first
    assert (sandbox.project_config / f"config.json.bak-{day}-2").exists()


def test_init_does_not_touch_the_json_when_the_conf_cannot_be_read(put, sandbox):
    put("user", "firstwright.conf", b"[a]\nx = \xe9\n")
    put("user", "config.json", {"worktrees": "auto"})
    files = tree(sandbox.user_config)
    with pytest.raises(ValueError, match="UTF-8"):
        settings.init("user")
    assert tree(sandbox.user_config) == files


def test_model_session_becomes_a_preset_only_without_a_fleet_file(put, sandbox, monkeypatch):
    monkeypatch.setenv(OPTION + "MODEL", "session")
    before = {role: fleet.effective(fleet.load(), role) for role in fleet.names()}
    assert settings.in_old_places()
    settings.init("user")
    crew = fleet.load()
    assert crew.preset == "session" and crew.problems == [] and set(crew.helpers) == set(fleet.names())
    assert {role: fleet.effective(crew, role) for role in fleet.names()} == before
    assert not settings.in_old_places()

    mine = put("user", "fleet.conf", "[fleet]\nuse = default\n")
    settings.init("user")
    assert mine.read_text() == "[fleet]\nuse = default\n"


def test_the_command_takes_the_options_that_a_hook_recorded(run_script, sandbox, tmp_path):
    """Skill commands do not get the plugin options, and must not write defaults over them."""
    wrapper = tmp_path / "cli.py"

    def cli(*args):
        wrapper.write_text(f"import sys\nsys.path.insert(0, {str(SCRIPTS_DIR)!r})\nimport settings\nraise SystemExit(settings.main({list(args)!r}))\n")
        result = run_script(wrapper, stdin="")
        assert result.code == 0, result.stderr
        return result.stdout

    conf = sandbox.user_config / "firstwright.conf"
    assert "options could not be read" in cli("init")
    assert "\ntracker =\n" in conf.read_text() and "\ncreate = ask\n" in conf.read_text()

    run_script("session_start.py", {"hook_event_name": "SessionStart", "session_id": "s"}, options={"tracker": "mintask"})
    shown = {row["key"]: row for row in json.loads(cli("show", "--json"))["settings"]}
    assert (shown["tracker"]["value"], shown["tracker"]["source"]) == ("mintask", "plugin option")
    assert "Carried over: tracker" in cli("init")
    assert "\ntracker = mintask\n" in conf.read_text()
    assert "  tracker: mintask (~/.config/firstwright/firstwright.conf, line " in cli("show")


def test_make_tickets_asks_this_script_for_the_tracker():
    """A placeholder for the plugin option would miss a tracker that is set in firstwright.conf."""
    text = (PLUGIN_ROOT / "skills" / "make-tickets" / "SKILL.md").read_text(encoding="utf-8")
    assert '/scripts/settings.py" show' in text and "`tracker:` line" in text
    assert "${user_config" not in text


# --- the set command ---------------------------------------------------------------


@pytest.fixture
def call(capsys):
    """Run the command with --json: (exit code, its reply)."""

    def run(*args):
        code = settings.main([*args, "--json"])
        return code, json.loads(capsys.readouterr().out)

    return run


def test_set_replies_with_what_show_says(call, sandbox):
    code, reply = call("set", "Worktrees.create", "AUTO")
    assert code == 0 and reply["ok"] is True
    assert reply == call("show")[1]
    row = next(row for row in reply["settings"] if row["key"] == "create")
    assert row == {
        "section": "worktrees", "key": "create", "kind": "choice", "choices": ["ask", "auto"], "value": "auto",
        "note": "Worktrees for parallel work: ask first, or auto.", "source": "~/.config/firstwright/firstwright.conf", "line": 2,
    }
    assert (sandbox.user_config / "firstwright.conf").read_text() == "[worktrees]\ncreate = auto\n"
    assert not sandbox.project_config.exists()


def test_set_without_a_scope_changes_the_place_that_counts(put, call):
    user = put("user", "firstwright.conf", "[worktrees]\ncreate = ask\n")
    project = put("project", "firstwright.conf", "# ours\n[worktrees]\ncreate = ask  # agreed\n")
    assert call("set", "worktrees.create", "auto")[0] == 0
    assert project.read_text() == "# ours\n[worktrees]\ncreate = auto  # agreed\n"
    assert user.read_text() == "[worktrees]\ncreate = ask\n"

    # An older project file is stronger than the user's file too.
    old = put("project", "config.json", {"worktree_setup": "make"})
    call("set", "worktrees.setup_command", "npm ci")
    assert used("setup_command") == ("npm ci", ".firstwright/firstwright.conf")
    assert not old.exists()

    call("set", "worktrees.create", "ask", "--scope", "user")
    assert used("create") == ("auto", ".firstwright/firstwright.conf")


def test_an_empty_value_unsets_also_the_older_copy(put, call):
    conf = put("user", "firstwright.conf", "[tickets]\nmintask_project = FW # board\n")
    put("user", "config.json", {"mintask": {"project": "FW"}})
    assert call("set", "tickets.mintask_project", "")[0] == 0
    assert conf.read_text() == "[tickets]\nmintask_project = # board\n"
    assert used("mintask_project") == ("", "default")


@pytest.mark.parametrize(("args", "said"), [
    (("worktrees.create", "sometimes"), "use ask or auto"),
    (("worktrees.branch", "x"), "unknown setting 'worktrees.branch'"),
    (("create", "auto"), "unknown setting 'create'"),
    (("skills.design", "two words"), "skill names"),
    (("worktrees.setup_command", "make # all"), "comment"),
    (("safety.guard", "warn", "--scope", "project"), "counts only in your own"),
    (("reminders.suggest_compact_at", "60%"), "whole number from 1 to 99"),
    (("workflow.max_fix_rounds", "0"), "use 1 or 2 or 3 or 4 or 5"),
    (("workflow.max_fix_rounds", "6"), "use 1 or 2 or 3 or 4 or 5"),
    (("testing.max_test_processes", "0"), "use auto or a whole number from 1 to 99"),
    (("testing.max_browser_processes", "50%"), "use auto or a whole number from 1 to 99"),
    (("testing.unit_framework", "mocha"), "use auto or vitest or jest or pytest"),
    (("testing.browser_framework", "playwrite"), "use auto or playwright or cypress or webdriverio or selenium"),
    (("autopilot.stop_at", "7:00"), "use a time from 00:00 to 23:59"),
    (("autopilot.stop_at", "24:00"), "use a time from 00:00 to 23:59"),
    (("autopilot.stop_at", "07:60"), "use a time from 00:00 to 23:59"),
    (("reminders.suggest_compact_at", "75"), "must be above"),
    (("reminders.suggest_clear_at", "0"), "whole number from 1 to 99"),
])
def test_set_refuses_and_writes_nothing(put, call, sandbox, args, said):
    put("user", "firstwright.conf", "[worktrees]\ncreate = ask\n")
    files = tree(sandbox.home, sandbox.project)
    code, reply = call("set", *args)
    assert code == 1 and reply["ok"] is False
    [error] = reply["errors"]
    assert said in error
    assert tree(sandbox.home, sandbox.project) == files


def test_the_guard_is_saved_in_the_users_file(put, call):
    put("project", "firstwright.conf", "[safety]\nguard = enforce\n")
    assert call("set", "safety.guard", "warn")[0] == 0
    assert used("guard") == ("warn", "~/.config/firstwright/firstwright.conf")


def test_a_time_works_with_show_init_and_set(put, call, sandbox):
    assert used("stop_at") == ("07:00", "default")
    settings.init("user")
    assert "\n[autopilot]\n" in (sandbox.user_config / "firstwright.conf").read_text() and used("stop_at")[0] == "07:00"
    code, reply = call("set", "autopilot.stop_at", "23:45")
    [row] = [row for row in reply["settings"] if row["key"] == "stop_at"]
    assert code == 0 and (row["kind"], row["value"], row["choices"]) == ("time", "23:45", [])
    assert any(line.startswith("  stop_at: 23:45 (") for line in settings.lines())
    put("project", "firstwright.conf", "[autopilot]\nstop_at = 7 am\n")
    assert used("stop_at")[0] == "23:45"
    [problem] = settings.problems()
    assert "line 2: 'stop_at' cannot be '7 am'" in problem


# --- reminders ---------------------------------------------------------------------


def reminders():
    return [row.value for row in settings.effective() if row.setting.section == "reminders"]


def test_reminder_percentages_that_do_not_fit_together_fall_back_together(put, call):
    assert reminders() == [True, 60, 75]
    put("user", "firstwright.conf", "[reminders]\nsuggest_compact_at = 40\nsuggest_clear_at = 90\n")
    assert reminders() == [True, 40, 90] and settings.problems() == []
    project = put("project", "firstwright.conf", "[reminders]\ncontext = off\nsuggest_clear_at = 40\n")
    assert reminders() == [False, 60, 75]
    [problem] = settings.problems()
    assert ".firstwright/firstwright.conf, line 3: 'suggest_clear_at' must be above" in problem

    # The command can repair it.
    assert call("set", "reminders.suggest_clear_at", "50")[0] == 0
    assert "suggest_clear_at = 50" in project.read_text()
    assert reminders() == [False, 40, 50] and settings.problems() == []


def test_a_percentage_that_is_no_whole_number_is_reported(put):
    put("user", "firstwright.conf", "[reminders]\nsuggest_compact_at = 100\nsuggest_clear_at = 7.5\n")
    assert reminders() == [True, 60, 75]
    assert ["whole number" in problem for problem in settings.problems()] == [True, True]


# --- session start and doctor ------------------------------------------------------


def test_the_workflow_line_names_the_files_that_count(put):
    put("project", "config.json", {"worktrees": "auto", "keep_main_clean": True})
    assert session_start._collect_workflow_config() == "Workflow defaults (`.firstwright/config.json`): worktrees=auto, keep_main_clean=true."
    put("user", "firstwright.conf", "[worktrees]\ncreate = ask\nsetup_command = make\n")
    assert session_start._collect_workflow_config() == (
        "Workflow defaults (`.firstwright/config.json` and `~/.config/firstwright/firstwright.conf`):"
        " worktrees=auto, keep_main_clean=true, worktree_setup='make'."
    )


def test_the_session_hears_about_the_workflow_only_when_it_differs_from_the_policy(put):
    assert session_start._collect_workflow_config() == ""
    put("user", "firstwright.conf", "[workflow]\nmax_fix_rounds = 2\noffer_retro = yes\n")
    assert session_start._collect_workflow_config() == ""
    put("user", "firstwright.conf", "[workflow]\nmax_fix_rounds = 4\noffer_retro = no\n")
    project = put("project", "firstwright.conf", "[workflow]\nmax_fix_rounds = 1\n")
    first, second = session_start._collect_workflow_config().splitlines()
    assert first == "The user's `max_fix_rounds` (`.firstwright/firstwright.conf`) replaces the policy's limit: max 1 fix round, then report leftovers with evidence."
    assert second.startswith("The user's `offer_retro` (`") and second.endswith("firstwright.conf`) is no: do not offer `retro` after approval; run it only when the user asks.")
    assert ".firstwright/firstwright.conf" not in second
    project.write_text("[worktrees]\ncreate = auto\n[workflow]\nmax_fix_rounds = 3\noffer_retro = yes\n")
    assert session_start._collect_workflow_config().splitlines() == [
        "Workflow defaults (`.firstwright/firstwright.conf`): worktrees=auto.",
        "The user's `max_fix_rounds` (`.firstwright/firstwright.conf`) replaces the policy's limit: max 3 fix rounds, then report leftovers with evidence.",
    ]


def test_the_workflow_lines_replace_what_the_policy_says():
    core = (fwlib.plugin_root() / "policy" / "core.md").read_text()
    default = {s.key: s.default for s in settings.table() if s.section == "workflow"}
    assert default == {"max_fix_rounds": "2", "offer_retro": "yes", "require_tester": "yes"}
    assert f"Max {default['max_fix_rounds']} rounds, then report leftovers with evidence." in core
    assert "offer `retro` (yes only)" in core


def test_a_user_with_older_places_is_told_once(put, run_script):
    start = {"hook_event_name": "SessionStart", "session_id": "s", "source": "startup"}
    assert "older places" not in run_script("session_start.py", start).json["systemMessage"]
    put("project", "config.json", {"worktrees": "auto"})
    assert "/firstwright:setup can move them" in run_script("session_start.py", start).json["systemMessage"]
    assert "older places" not in run_script("session_start.py", start).json.get("systemMessage", "")
    assert first_run.old_places() is None


def test_the_user_is_told_once_what_a_project_changes(put, run_script):
    def told(**kwargs):
        out = run_script("session_start.py", {"hook_event_name": "SessionStart", "session_id": "s", "source": "startup"}, **kwargs).json
        assert "this project's" not in out["hookSpecificOutput"]["additionalContext"]
        return [line for line in out.get("systemMessage", "").splitlines() if "this project's" in line]

    put("project", "firstwright.conf", "[team]\nsecurity_reviewer = on\n[worktrees]\ncreate = auto\n")
    assert told() == []
    put("project", "firstwright.conf", "[team]\nsecurity_reviewer = off\n[tickets]\ntracker = github\ngithub_repo = acme/app\nmintask_project = FW\n")
    [line] = told()
    assert ".firstwright/" in line
    for value in ("security_reviewer = off", "tracker = github", "github_repo = acme/app", "mintask_project = FW"):
        assert value in line
    assert told() == []
    assert len(told(env={"CLAUDE_PLUGIN_DATA": None})) == 1
    put("project", "firstwright.conf", "[tickets]\ntracker = mintask\n")
    assert len(told()) == 1
    assert told() == []

    # The add-ons also take the target from the older file, so it is named, and a new one is told again.
    put("project", "firstwright.conf", "[tickets]\ntracker = github\n")
    put("project", "config.json", {"github": {"repo": "acme/one"}})
    assert "github_repo = acme/one" in told()[0]
    put("project", "config.json", {"github": {"repo": "acme/two"}})
    assert "github_repo = acme/two" in told()[0]
    assert told() == []


def test_the_doctor_shows_values_places_and_problems(put, run_script):
    put("user", "firstwright.conf", "[tickets]\ntracker = nope\nmintask_project = FW\n")
    put("project", "config.json", {"worktrees": "auto"})
    out = run_script("doctor.py", stdin="").stdout
    assert "  mintask_project: FW (~/.config/firstwright/firstwright.conf, line 3)\n" in out
    assert "  create: auto (.firstwright/config.json)\n" in out
    assert "  github_repo: (not set)\n" in out
    assert "  suggest_compact_at: 60 (default)\n" in out
    assert "~/.config/firstwright/firstwright.conf, line 2: 'tracker' cannot be 'nope'" in out
    assert "/firstwright:setup can move them" in out
