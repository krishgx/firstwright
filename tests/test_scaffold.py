"""Scaffold checks: hook registration, role table and the shared helper's behaviour."""

import json
import re
import tempfile
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT, SCRIPTS_DIR

HOOKS = json.loads((PLUGIN_ROOT / "hooks" / "hooks.json").read_text())["hooks"]
ROLES = json.loads((PLUGIN_ROOT / "roles.json").read_text())
MANIFEST = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text())
MARKETPLACE = json.loads((REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text())
REPOSITORY = "https://github.com/krishgx/firstwright"
ADDONS = ("firstwright-mintask", "firstwright-github", "firstwright-panel")


def plugin_manifest(name):
    return json.loads((REPO_ROOT / "plugins" / name / ".claude-plugin" / "plugin.json").read_text())

AGENTS = {
    "fullstack-developer",
    "surgeon-reviewer",
    "test-automator",
    "ui-designer",
    "security-reviewer",
}
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")

SAMPLE_PAYLOADS = {
    "SessionStart": {"session_id": "s1", "hook_event_name": "SessionStart", "source": "startup"},
    "SubagentStart": {
        "session_id": "s1",
        "hook_event_name": "SubagentStart",
        "agent_id": "a1",
        "agent_type": "firstwright:fullstack-developer",
    },
    "PermissionRequest": {"session_id": "s1", "hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "ls"}},
    "SubagentStop": {
        "session_id": "s1",
        "hook_event_name": "SubagentStop",
        "agent_id": "a1",
        "agent_type": "firstwright:fullstack-developer",
    },
    "PreToolUse": {
        "session_id": "s1",
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "tool_input": {"command": "echo hi"},
    },
}


def registered_hooks():
    for event, groups in HOOKS.items():
        for group in groups:
            for hook in group["hooks"]:
                yield event, group.get("matcher"), hook


HOOK_PREFIX = 'python3 "${CLAUDE_PLUGIN_ROOT}/scripts/'


def hook_script(hook):
    """The Python script a hook runs directly under scripts/."""
    name = hook["command"][len(HOOK_PREFIX):].rstrip('"')
    return str(PLUGIN_ROOT / "scripts" / name)


# --- marketplace and manifests -----------------------------------------------


def test_marketplace_lists_core_and_all_addons_from_local_folders():
    sources = {p["name"]: p["source"] for p in MARKETPLACE["plugins"]}
    assert sources == {
        "firstwright": "./plugins/firstwright",
        "firstwright-mintask": "./plugins/firstwright-mintask",
        "firstwright-github": "./plugins/firstwright-github",
        "firstwright-panel": "./plugins/firstwright-panel",
    }


def test_manifest_versions():
    for name in ("firstwright", *ADDONS):
        version = plugin_manifest(name)["version"]
        assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"{name}: bad version {version!r}"


@pytest.mark.parametrize("name", ("firstwright", *ADDONS))
def test_every_manifest_names_itself_and_carries_repository(name):
    manifest = plugin_manifest(name)
    assert manifest["name"] == name
    assert manifest["repository"] == REPOSITORY
    assert manifest["license"] == "MIT"
    assert manifest["author"] == MANIFEST["author"]


@pytest.mark.parametrize("addon", ADDONS)
def test_addons_depend_on_core_by_bare_name(addon):
    assert plugin_manifest(addon)["dependencies"] == ["firstwright"]


def test_core_has_no_dependencies_and_tracker_mentions_mintask():
    assert "dependencies" not in MANIFEST
    assert "mintask" in MANIFEST["userConfig"]["tracker"]["description"]


# --- hook registration -------------------------------------------------------


def test_hooks_json_registers_every_planned_script():
    found = {(event, matcher, Path(hook_script(h)).name) for event, matcher, h in registered_hooks()}
    edit_matcher = "Bash|Edit|Write|MultiEdit|NotebookEdit"
    assert found == {
        ("SessionStart", None, "session_start.py"),
        ("SubagentStart", None, "subagent_start.py"),
        ("SubagentStop", None, "subagent_stop.py"),
        ("PreToolUse", edit_matcher, "guard.py"),
        ("PreToolUse", "Agent", "agent_model.py"),
        ("PreToolUse", "Bash|Edit|Write|MultiEdit", "gate_hook.py"),
        ("PermissionRequest", None, "night_ask.py"),
    }


@pytest.mark.parametrize("event,matcher,hook", list(registered_hooks()))
def test_every_hook_runs_python3_directly_without_user_config(event, matcher, hook):
    assert hook["type"] == "command"
    assert hook["command"].startswith(HOOK_PREFIX) and hook["command"].endswith('.py"')
    assert isinstance(hook.get("timeout"), int) and hook["timeout"] > 0
    assert "args" not in hook
    assert "user_config" not in json.dumps(hook)


@pytest.mark.parametrize("event,matcher,hook", list(registered_hooks()))
def test_every_hook_script_runs_and_exits_zero(run_script, event, matcher, hook):
    result = run_script(hook_script(hook), SAMPLE_PAYLOADS[event])
    assert result.code == 0, result.stderr
    assert result.stderr == ""


# --- role table --------------------------------------------------------------


def test_role_table_covers_all_five_agents_with_scoped_names():
    assert set(ROLES["roles"]) == AGENTS
    for name, role in ROLES["roles"].items():
        assert role["agent"] == f"firstwright:{name}"
        assert role["model"] in {"opus", "sonnet"}


def test_role_table_guard_modes():
    modes = {name: role["guard"] for name, role in ROLES["roles"].items()}
    assert modes["fullstack-developer"]["Bash"] == "dev"
    assert modes["test-automator"] == dict(Bash="exec", **dict.fromkeys(EDIT_TOOLS, "testfiles"))
    assert modes["ui-designer"] == dict(Bash="readonly", **dict.fromkeys(EDIT_TOOLS, "designdocs"))
    for reviewer in ("surgeon-reviewer", "security-reviewer"):
        assert modes[reviewer] == dict(Bash="readonly", **dict.fromkeys(EDIT_TOOLS, "deny"))


def test_role_table_optional_roles_point_at_manifest_options():
    optional = {n: r["optional"] for n, r in ROLES["roles"].items() if r.get("optional")}
    assert optional == {"ui-designer": "designer", "security-reviewer": "security_reviewer"}
    for key in optional.values():
        assert key in MANIFEST["userConfig"]


def test_role_table_skill_slots():
    slots = {
        name: {s["name"]: s for s in role["slots"]} for name, role in ROLES["roles"].items()
    }
    assert slots["fullstack-developer"]["test-first"]["default"] == "firstwright:test-first"
    assert slots["fullstack-developer"]["motion"]["default"] == "builtin"
    assert slots["test-automator"]["browser-testing"]["default"] == "builtin"
    assert slots["ui-designer"]["design"]["default"] == "impeccable:impeccable"
    assert slots["ui-designer"]["design"]["fallback"] == "builtin"
    assert slots["surgeon-reviewer"] == {} and slots["security-reviewer"] == {}


def test_option_defaults_match_manifest():
    defaults = {k: v["default"] for k, v in ROLES["options"].items()}
    assert defaults == {k: v["default"] for k, v in MANIFEST["userConfig"].items()}


# --- helper: options ---------------------------------------------------------

OPTIONS_PROBE = "print(json.dumps({k: fwlib.option(k) for k in fwlib.load_roles()['options']}))\n"


def test_options_fall_back_to_role_table_defaults(probe):
    assert probe(OPTIONS_PROBE).json == {
        "tracker": "none",
        "designer": True,
        "security_reviewer": True,
        "model": "defaults",
        "guard": "enforce",
    }


def test_options_read_from_env_and_reject_invalid_values(probe):
    options = {
        "designer": "false",
        "security_reviewer": "false",
        "guard": "warn",
        "model": "bogus",
    }
    out = probe(OPTIONS_PROBE, options=options).json
    assert out["designer"] is False
    assert out["security_reviewer"] is False
    assert out["guard"] == "warn"
    assert out["model"] == "defaults"


# --- helper: config ----------------------------------------------------------

CONFIG_PROBE = "print(json.dumps(fwlib.load_config()))\n"


def test_project_config_wins_over_user_config(probe, sandbox):
    sandbox.user_config.mkdir(parents=True)
    sandbox.project_config.mkdir()
    (sandbox.user_config / "config.json").write_text(
        json.dumps({"a": 1, "nested": {"x": "user", "y": "user"}})
    )
    (sandbox.project_config / "config.json").write_text(json.dumps({"nested": {"x": "project"}}))
    assert probe(CONFIG_PROBE).json == {"a": 1, "nested": {"x": "project", "y": "user"}}


def test_config_respects_xdg_config_home(probe, sandbox, tmp_path):
    xdg = tmp_path / "xdg"
    (xdg / "firstwright").mkdir(parents=True)
    (xdg / "firstwright" / "config.json").write_text('{"from": "xdg"}')
    assert probe(CONFIG_PROBE, env={"XDG_CONFIG_HOME": str(xdg)}).json == {"from": "xdg"}


def test_missing_and_malformed_config_are_ignored(probe, sandbox):
    assert probe(CONFIG_PROBE).json == {}
    sandbox.project_config.mkdir()
    (sandbox.project_config / "config.json").write_text("{not json")
    assert probe(CONFIG_PROBE).json == {}


# --- helper: role lookup -----------------------------------------------------

ROLE_PROBE = "r = fwlib.role_for(fwlib.read_input())\nprint(json.dumps(r and r['name']))\n"


def test_role_lookup_by_agent_type(probe):
    assert probe(ROLE_PROBE, {"tool_name": "Bash"}).json is None
    dev = {"agent_type": "firstwright:fullstack-developer", "agent_id": "a1"}
    assert probe(ROLE_PROBE, dev).json == "fullstack-developer"
    assert probe(ROLE_PROBE, {"agent_type": "Explore", "agent_id": "a2"}).json is None
    assert probe(ROLE_PROBE, {"agent_type": "other:fullstack-developer"}).json is None


def test_main_session_is_missing_agent_type(probe):
    body = "print(json.dumps(fwlib.is_main_session(fwlib.read_input())))\n"
    assert probe(body, {"tool_name": "Bash"}).json is True
    assert probe(body, {"agent_type": "Explore"}).json is False


# --- helper: scratch paths ---------------------------------------------------


def test_scratch_detection(probe, sandbox):
    session = "0c4a5d64-1111-2222-3333-444455556666"
    temp = tempfile.gettempdir()
    scratchpad = Path("/anywhere/claude-501/-Users-x-proj") / session / "scratchpad" / "f.txt"
    paths = {
        "temp": str(Path(temp) / "x.log"),
        "scratchpad": str(scratchpad),
        "other_session": str(scratchpad).replace(session, "ffffffff-0000"),
        # Not the sandbox project: pytest puts that inside the system temp folder.
        "project": str(REPO_ROOT / "src" / "a.py"),
    }
    body = (
        "p = fwlib.read_input()\n"
        f"paths = {paths!r}\n"
        "print(json.dumps({k: fwlib.is_scratch_path(v, p) for k, v in paths.items()}))\n"
    )
    # A scratchpad look-alike outside the temp folder is not scratch (hardening, 2026-12-06).
    assert probe(body, {"session_id": session}).json == {
        "temp": True,
        "scratchpad": False,
        "other_session": False,
        "project": False,
    }


def test_helper_has_no_hard_coded_tmp_prefixes():
    source = (SCRIPTS_DIR / "fwlib.py").read_text()
    assert not re.search(r"['\"]/(private/)?tmp", source)
    assert "/var/folders" not in source


# --- helper: paths -----------------------------------------------------------


def test_paths_come_from_env_with_fallbacks(probe, sandbox):
    body = (
        "print(json.dumps([str(fwlib.plugin_root()), str(fwlib.data_dir()),"
        " str(fwlib.project_dir()), str(fwlib.project_folder())]))\n"
    )
    assert probe(body).json == [
        str(PLUGIN_ROOT),
        str(sandbox.data),
        str(sandbox.project),
        str(sandbox.project / ".firstwright"),
    ]
    unset = {"CLAUDE_PLUGIN_ROOT": None, "CLAUDE_PROJECT_DIR": None}
    root, _, project, _ = probe(body, env=unset, cwd=sandbox.home).json
    assert Path(root).resolve() == PLUGIN_ROOT.resolve()
    assert Path(project).resolve() == sandbox.home.resolve()


# --- helper: hook I/O --------------------------------------------------------


def test_read_input_returns_none_for_malformed_stdin(probe):
    body = "print(json.dumps(fwlib.read_input()))\n"
    assert probe(body, stdin="{oops").json is None
    assert probe(body, stdin="").json is None
    assert probe(body, stdin="[1]").json is None


def test_emit_context(probe):
    out = probe("fwlib.emit_context('SessionStart', 'hello')\n").json
    assert out == {
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "hello"}
    }


def test_emit_decision(probe):
    out = probe("fwlib.emit_decision('deny', 'nope')\n").json
    assert out == {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "nope",
        }
    }


def test_emit_updated_input(probe):
    out = probe("fwlib.emit_updated_input({'model': 'haiku'})\n").json
    assert out == {
        "hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": {"model": "haiku"}}
    }
