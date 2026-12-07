"""Policy and addenda SessionStart hooks, run as real processes."""

import json
import shutil

import pytest

from conftest import PLUGIN_ROOT

POLICY_BUDGET = 8_500
HOOK_LIMIT = 9_500
SOURCES = ("startup", "resume", "clear", "compact")
PERSONAL = ("eza", "krish", "/Users/", "mt ready", "CLAUDE.md", "reporting format", "agentfw")


def payload(source="startup"):
    return {"session_id": "s1", "hook_event_name": "SessionStart", "source": source}


def context(result):
    assert result.code == 0, result.stderr
    out = result.json["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart"
    return out["additionalContext"]


def assert_within_budget(text):
    assert len(text) <= POLICY_BUDGET, f"policy is {len(text)} characters, budget {POLICY_BUDGET}"


# --- policy ----------------------------------------------------------------------


def test_default_policy_fits_the_budget(run_script):
    assert_within_budget(context(run_script("policy.py", payload())))


def test_budget_check_fails_at_9000_characters():
    with pytest.raises(AssertionError):
        assert_within_budget("x" * 9_000)


@pytest.mark.parametrize("source", SOURCES)
def test_policy_is_injected_in_full_on_every_source(run_script, source):
    text = context(run_script("policy.py", payload(source)))
    assert text == context(run_script("policy.py", payload("startup")))
    assert "orchestrator" in text and "Hard limits" in text


@pytest.mark.parametrize("stdin", ["", "not json", "[]"])
def test_policy_is_injected_even_with_unreadable_input(run_script, stdin):
    assert "Hard limits" in context(run_script("policy.py", stdin=stdin))


def test_policy_has_no_personal_content(run_script):
    text = context(run_script("policy.py", payload()))
    for word in PERSONAL:
        assert word.lower() not in text.lower(), word


def test_policy_uses_scoped_names_and_merge_worktree_skill(run_script):
    text = context(run_script("policy.py", payload()))
    assert "firstwright:merge-worktree" in text
    for agent in ("fullstack-developer", "surgeon-reviewer", "test-automator", "ui-designer", "security-reviewer"):
        assert f"`firstwright:{agent}`" in text
    for skill in ("grill", "grill-docs", "make-spec", "make-tickets", "test-first", "retro", "handoff"):
        assert f"firstwright:{skill}" in text
    assert "{{" not in text and "{if " not in text


def test_policy_names_the_none_tracker(run_script):
    text = context(run_script("policy.py", payload()))
    tracker_lines = [line for line in text.splitlines() if "Tickets:" in line]
    assert len(tracker_lines) == 1
    assert ".firstwright/tickets/" in tracker_lines[0]
    assert "firstwright:make-tickets" in tracker_lines[0]


MINTASK_SKILL = "`firstwright-mintask:tracker`"


def install_tracker_addon(sandbox, skills=("tracker",), enabled=True):
    """Plant firstwright-mintask in the static plugin files the slot check reads."""
    root = sandbox.home / "plugins-cache" / "firstwright-mintask"
    for skill in skills:
        write(root / "skills" / skill / "SKILL.md", f"---\nname: {skill}\n---\n")
    claude = sandbox.home / ".claude"
    key = "firstwright-mintask@market"
    write(
        claude / "plugins" / "installed_plugins.json",
        json.dumps({"version": 2, "plugins": {key: [{"scope": "user", "installPath": str(root)}]}}),
    )
    write(claude / "settings.json", json.dumps({"enabledPlugins": {key: enabled}}))


def tracker_lines(text):
    lines = [line.removeprefix("- ") for line in text.splitlines()]
    return [line for line in lines if "Tickets:" in line or "Tracker warning:" in line]


@pytest.mark.parametrize("installed", ["present", "unknown"])
def test_mintask_tracker_loads_its_skill_when_not_ruled_out(run_script, sandbox, installed):
    if installed == "present":
        install_tracker_addon(sandbox)
    result = run_script("policy.py", payload(), options={"tracker": "mintask"})
    [line] = tracker_lines(context(result))
    assert "mintask" in line and MINTASK_SKILL in line and "firstwright:make-tickets" in line
    assert "systemMessage" not in result.json


@pytest.mark.parametrize("setup", ["disabled", "skill missing"])
def test_missing_tracker_addon_warns_and_falls_back_to_none(run_script, sandbox, setup):
    if setup == "disabled":
        install_tracker_addon(sandbox, enabled=False)
    else:
        install_tracker_addon(sandbox, skills=("other",))
    result = run_script("policy.py", payload(), options={"tracker": "mintask"})
    warning, line = tracker_lines(context(result))
    assert warning.startswith("Tracker warning:") and MINTASK_SKILL in warning and "none" in warning
    assert ".firstwright/tickets/" in line and MINTASK_SKILL not in line
    assert "\n" not in result.json["systemMessage"] and MINTASK_SKILL in result.json["systemMessage"]


def stale_listing(tmp_path, names):
    """A transcript whose only skill listing came from an earlier run."""
    path = tmp_path / "session.jsonl"
    attachment = {"type": "skill_listing", "names": names, "isInitial": True}
    path.write_text(json.dumps({"type": "attachment", "attachment": attachment}) + "\n")
    return str(path)


@pytest.mark.parametrize(("source", "warns"), [("resume", False), ("compact", True)])
def test_resume_ignores_the_previous_runs_skill_listing(run_script, sandbox, tmp_path, source, warns):
    # On resume the hook runs before this run's listing is written, so the transcript's
    # listing is the old run's; at compact it is current and still trusted.
    install_tracker_addon(sandbox)
    body = payload(source) | {"transcript_path": stale_listing(tmp_path, ["firstwright:grill"])}
    result = run_script("policy.py", body, options={"tracker": "mintask"})
    [*_, line] = tracker_lines(context(result))
    assert (MINTASK_SKILL not in line) is warns
    assert ("systemMessage" in result.json) is warns


CORE_RULES = (
    "two briefs: build, then a fresh browser check and fix",
    "orchestrator owns long-running servers",
    "project instruction file",
    "share one server",
    "looping server",
    "free ports (checked on 127.0.0.1)",
    "migration number ranges",
    "Real-device checks come right after the build",
    "against the spec or the running app",
    "states the threat model",
    "only verify the named findings",
    "at most five acceptance items",
    "three in a fix brief",
    "a real-session run (smoke, screenshots) is its own brief",
    "ask that agent for its report before briefing anyone else",
    "status question gets an answer and options and changes nothing",
    "list the PR checks and name missing lint, typecheck or tests",
    "one worktree per developer only when the user wants the main checkout untouched",
    "`prototype` skill",
    "about 30 tool calls",
)
CLAUDE_RULES = (
    "absolute paths to git-ignored instruction files",
    "Scratchpad scripts cannot import project packages",
)


@pytest.mark.parametrize("phrase", CORE_RULES + CLAUDE_RULES)
def test_policy_carries_each_rule(run_script, phrase):
    assert phrase in context(run_script("policy.py", payload()))


def test_developer_brief_size_matches_the_agent_file(run_script):
    text = context(run_script("policy.py", payload()))
    assert "25 turns" not in text
    agent = (PLUGIN_ROOT / "agents" / "fullstack-developer.md").read_text(encoding="utf-8")
    assert "about 30 tool calls" in agent


def test_designer_off_drops_the_designer(run_script):
    text = context(run_script("policy.py", payload(), options={"designer": "false"}))
    assert "ui-designer" not in text
    assert "designer" not in text.lower()
    assert "`firstwright:security-reviewer`" in text


def test_security_reviewer_off_drops_the_security_reviewer(run_script):
    text = context(run_script("policy.py", payload(), options={"security_reviewer": "false"}))
    assert "security-reviewer" not in text
    assert "security reviewer" not in text.lower()
    assert "`firstwright:ui-designer`" in text


def test_session_model_option_shows_in_the_role_table(run_script):
    text = context(run_script("policy.py", payload(), options={"model": "session"}))
    row = next(line for line in text.splitlines() if "`firstwright:test-automator`" in line)
    assert "session model" in row and "sonnet" not in row


def bloated_plugin(tmp_path, extra):
    root = tmp_path / "plugin"
    shutil.copytree(PLUGIN_ROOT, root)
    core = root / "policy" / "core.md"
    core.write_text(core.read_text(encoding="utf-8") + extra, encoding="utf-8")
    return root


def test_over_limit_policy_warns_instead_of_truncating(run_script, tmp_path):
    root = bloated_plugin(tmp_path, "\nfiller sentence.\n" * 600)
    result = run_script(root / "scripts" / "policy.py", payload(), env={"CLAUDE_PLUGIN_ROOT": str(root)})
    text = context(result)
    assert len(text) < 1_000
    assert "filler" not in text
    assert str(HOOK_LIMIT) in text.replace(",", "")
    assert "not loaded" in result.json["systemMessage"]


def test_policy_just_under_the_limit_is_injected(run_script, tmp_path):
    base = len(context(run_script("policy.py", payload())))
    room = HOOK_LIMIT - base - 1
    root = bloated_plugin(tmp_path, "y" * room)
    result = run_script(root / "scripts" / "policy.py", payload(), env={"CLAUDE_PLUGIN_ROOT": str(root)})
    assert len(context(result)) <= HOOK_LIMIT
    assert "systemMessage" not in result.json


# --- addenda ---------------------------------------------------------------------


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("source", SOURCES)
def test_addenda_silent_when_none_exist(run_script, source):
    result = run_script("addenda.py", payload(source))
    assert result.code == 0 and result.stdout == ""


def test_addenda_silent_when_files_are_blank(run_script, sandbox):
    write(sandbox.user_config / "policy.md", "  \n")
    write(sandbox.project_config / "policy.md", "\n")
    result = run_script("addenda.py", payload())
    assert result.code == 0 and result.stdout == ""


@pytest.mark.parametrize("source", SOURCES)
def test_addenda_user_then_project_with_project_winning(run_script, sandbox, source):
    write(sandbox.user_config / "policy.md", "USER-RULE: prefer pnpm.")
    write(sandbox.project_config / "policy.md", "PROJECT-RULE: use npm here.")
    text = context(run_script("addenda.py", payload(source)))
    assert text.index("USER-RULE") < text.index("PROJECT-RULE")
    assert "project addendum wins" in text.lower()


def test_addenda_honour_xdg_config_home(run_script, tmp_path):
    write(tmp_path / "xdg" / "firstwright" / "policy.md", "XDG-RULE")
    text = context(run_script("addenda.py", payload(), env={"XDG_CONFIG_HOME": str(tmp_path / "xdg")}))
    assert "XDG-RULE" in text


def test_addenda_single_file(run_script, sandbox):
    write(sandbox.project_config / "policy.md", "PROJECT-ONLY")
    text = context(run_script("addenda.py", payload()))
    assert "PROJECT-ONLY" in text and "User addendum" not in text


def test_addenda_over_cap_keep_project_and_skip_user(run_script, sandbox):
    write(sandbox.user_config / "policy.md", "USER " + "u" * 3_000)
    write(sandbox.project_config / "policy.md", "PROJECT " + "p" * 2_000)
    result = run_script("addenda.py", payload())
    text = context(result)
    assert "PROJECT" in text and "uuuu" not in text
    assert "user addendum was skipped" in text.lower()
    assert "user addendum was skipped" in result.json["systemMessage"].lower()


def test_addenda_oversized_project_is_skipped_whole(run_script, sandbox):
    write(sandbox.user_config / "policy.md", "USER-SMALL")
    write(sandbox.project_config / "policy.md", "p" * 5_000)
    result = run_script("addenda.py", payload())
    text = context(result)
    assert "USER-SMALL" in text and "pppp" not in text
    assert "project addendum was skipped" in result.json["systemMessage"].lower()


def test_addenda_output_stays_under_the_hook_limit(run_script, sandbox):
    write(sandbox.user_config / "policy.md", "u" * 1_999)
    write(sandbox.project_config / "policy.md", "p" * 1_999)
    assert len(context(run_script("addenda.py", payload()))) < HOOK_LIMIT
