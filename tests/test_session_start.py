"""Consolidated SessionStart hook tests: policy, config, taste.md, handoff.md, pointers, state."""

import json
import sys

import pytest

from conftest import SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import session_start
from session_start import Section


def _start(run_script, source="startup", session_id="s1", **kwargs):
    payload = {"hook_event_name": "SessionStart", "session_id": session_id, "source": source}
    res = run_script("session_start.py", payload, **kwargs)
    assert res.code == 0, res.stderr
    return res.json


def test_session_start_loads_policy_config_taste_handoff_and_addenda(run_script, sandbox):
    sandbox.user_config.mkdir(parents=True)
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "config.json").write_text(
        json.dumps({"worktrees": "auto", "keep_main_clean": True, "worktree_setup": "uv sync --frozen"})
    )
    (sandbox.project_config / "project.md").write_text("Bookmind: bookmark manager across web and extension.")
    (sandbox.user_config / "taste.md").write_text("Prefer concise PR summaries.")
    (sandbox.project_config / "taste.md").write_text("Prefer pytest fixtures over unittest classes.")
    (sandbox.project_config / "handoff.md").write_text("Next: start M5-3 on main.")
    (sandbox.project_config / "policy.md").write_text("Always run ruff.")

    out = _start(run_script)
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert "firstwright" in ctx
    assert "worktrees=auto" in ctx and "keep_main_clean=true" in ctx
    assert "worktree_setup='uv sync --frozen'" in ctx
    assert "Bookmind: bookmark manager across web and extension." in ctx
    assert "Prefer concise PR summaries." in ctx
    assert "Prefer pytest fixtures over unittest classes." in ctx
    assert "Next: start M5-3 on main." in ctx
    assert "Always run ruff." in ctx
    assert (sandbox.data / "heartbeat" / "session_start.json").is_file()


def test_session_start_enforces_taste_cap(run_script, sandbox):
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "taste.md").write_text("x" * 1_600)
    out = _start(run_script)
    assert "1,500-char cap" in out["systemMessage"]
    assert ("x" * 100) not in out["hookSpecificOutput"]["additionalContext"]


def test_session_start_enforces_project_memory_cap(run_script, sandbox):
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "project.md").write_text("p" * 2_100)
    out = _start(run_script)
    assert "2,000-char cap" in out["systemMessage"]
    assert ("p" * 100) not in out["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("before", ["[1, 2, 3]", '{"mine": true}', None])
def test_session_start_writes_nothing_through_a_link_out_of_the_project(run_script, sandbox, tmp_path, before):
    outside = tmp_path / "outside"
    outside.mkdir()
    if before:
        (outside / "state.json").write_text(before)
    sandbox.project_config.symlink_to(outside)
    out = _start(run_script, source="startup", session_id="s1")
    assert out["hookSpecificOutput"]["additionalContext"]  # the session starts as usual
    assert [p.read_text() for p in outside.iterdir()] == ([before] if before else [])


def test_session_start_tracks_session_counter_and_post_compact_pointers(run_script, sandbox):
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "handoff.md").write_text("Handoff body.")
    _start(run_script, source="startup", session_id="s1")
    state = json.loads((sandbox.project_config / "state.json").read_text())
    assert state["sessions"] == 1

    # Compact does not double-count the same session and injects recovery pointers.
    state["active_tickets"] = ["M5-2"]
    (sandbox.project_config / "state.json").write_text(json.dumps(state))
    out = _start(run_script, source="compact", session_id="s1")
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert "post-compact recovery" in ctx
    assert "M5-2" in ctx
    assert "Handoff body." in ctx
    assert json.loads((sandbox.project_config / "state.json").read_text())["sessions"] == 1

    # Next fresh session increments the counter.
    _start(run_script, source="startup", session_id="s2")
    assert json.loads((sandbox.project_config / "state.json").read_text())["sessions"] == 2


def _handoff_context(run_script, sandbox, note, **files):
    sandbox.project_config.mkdir(parents=True, exist_ok=True)
    (sandbox.project_config / "handoff.md").write_text(note, encoding="utf-8")
    for name, body in files.items():
        (sandbox.project_config / f"{name}.md").write_text(body, encoding="utf-8")
    return _start(run_script)["hookSpecificOutput"]["additionalContext"]


def _assert_pointer_only(ctx, sandbox):
    assert str(sandbox.project_config / "handoff.md") in ctx
    assert "read the whole file and catch up" in ctx
    assert "NOTE-START" not in ctx and "NOTE-END" not in ctx
    assert len(ctx) <= 9_500


def test_handoff_within_the_limits_loads_whole(run_script, sandbox):
    note = "NOTE-START " + "n" * 1_500 + " NOTE-END"
    ctx = _handoff_context(run_script, sandbox, note)
    assert note in ctx
    assert "catch up" not in ctx


def test_handoff_over_its_own_limit_becomes_a_pointer_not_a_cut_note(run_script, sandbox):
    ctx = _handoff_context(run_script, sandbox, "NOTE-START " + "n" * 2_600 + " NOTE-END")
    _assert_pointer_only(ctx, sandbox)


def test_handoff_without_room_left_becomes_a_pointer_and_keeps_the_rules(run_script, sandbox):
    ctx = _handoff_context(
        run_script,
        sandbox,
        "NOTE-START " + "n" * 2_300 + " NOTE-END",
        project="Project facts. " + "p" * 1_700,
        taste="Taste rule. " + "t" * 300,
        policy="Project addendum. " + "a" * 500,
    )
    _assert_pointer_only(ctx, sandbox)
    for kept in ("Project facts.", "Taste rule.", "Project addendum."):
        assert kept in ctx


def test_handoff_never_pushes_out_later_sections(run_script, sandbox):
    ctx = _handoff_context(
        run_script,
        sandbox,
        "NOTE-START " + "n" * 2_300 + " NOTE-END",
        policy="Project addendum. " + "a" * 1_900,
    )
    assert "Project addendum." in ctx
    _assert_pointer_only(ctx, sandbox)


def test_handoff_pointer_never_pushes_out_the_policy():
    pointer = "P" * 250
    for size in (5_500, 9_200, 9_400, 9_498):
        ctx, _ = session_start._fit_sections([Section("the policy", "L" * size), Section("handoff.md", "", pointer), Section("the warnings", "w" * 50)])
        assert "L" * size in ctx
        assert (pointer in ctx) is (size <= 9_200)
        assert len(ctx) <= 9_500


def _files(sandbox, user_policy="", **files):
    sandbox.project_config.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        (sandbox.project_config / f"{name}.md").write_text(body, encoding="utf-8")
    if user_policy:
        sandbox.user_config.mkdir(parents=True, exist_ok=True)
        (sandbox.user_config / "policy.md").write_text(user_policy, encoding="utf-8")


def _start_context(run_script):
    out = _start(run_script)
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert len(ctx) <= 9_500
    return ctx, out.get("systemMessage", "")


def test_the_users_rules_load_when_the_notes_are_long(run_script, sandbox):
    """Every file is within its own limit here, and the rules used to be dropped without a message."""
    _files(sandbox, project="Fact. " + "p" * 1_894, taste="Taste. " + "t" * 1_393, policy="My rule. " + "r" * 591)
    ctx, message = _start_context(run_script)
    assert "My rule. " + "r" * 591 in ctx
    for name, start in (("project.md", "Fact. "), ("taste.md", "Taste. ")):
        loaded = start in ctx
        assert loaded or str(sandbox.project_config / name) in ctx
        assert (name in message.split("Shorten")[0]) is not loaded
    assert "Fact. " not in ctx or "Taste. " not in ctx  # there is not enough room for both
    assert "characters in total to load everything" in message


def test_every_file_at_its_limit_is_loaded_or_named(run_script, sandbox):
    _files(sandbox, user_policy="Mine. " + "u" * 1_994, project="p" * 2_000, taste="t" * 1_500, policy="r" * 2_000, handoff="h" * 2_400)
    ctx, message = _start_context(run_script)
    for path in (sandbox.user_config / "policy.md", *(sandbox.project_config / f"{name}.md" for name in ("policy", "project", "taste", "handoff"))):
        assert path.read_text(encoding="utf-8") in ctx or str(path) in ctx, path
    assert "win over the firstwright policy" in ctx
    assert "policy.md" in message


def test_files_that_fit_cause_no_message(run_script, sandbox):
    _start(run_script)  # the first start announces the install
    _files(sandbox, project="Fact.", taste="Taste.", policy="My rule.")
    ctx, message = _start_context(run_script)
    assert all(text in ctx for text in ("Fact.", "Taste.", "My rule."))
    assert "room" not in message and "Not loaded here" not in ctx


def test_the_rules_come_first_when_there_is_room_for_one():
    sections = [Section("the policy", "L" * 7_000), Section("project.md", "p" * 2_000, "P"), Section("taste.md", "t" * 1_400, "T"), Section("policy.md", "r" * 2_000, "R")]
    ctx, notes = session_start._fit_sections(sections)
    assert ctx == "\n\n".join(["L" * 7_000, "P", "T", "r" * 2_000])
    [note] = notes
    assert "project.md and taste.md" in note and "policy.md and" not in note


def test_a_section_with_no_room_at_all_is_named():
    ctx, notes = session_start._fit_sections([Section("the policy", "L" * 9_400), Section("the workflow defaults", "c" * 200), Section("policy.md", "r" * 500, "R" * 300)])
    assert ctx == "L" * 9_400
    assert "policy.md" in " ".join(notes) and "the workflow defaults" in " ".join(notes)


def test_project_memory_is_pointed_to_when_the_rules_need_its_room(run_script, sandbox):
    _files(sandbox, project="Fact. " + "p" * 1_994, policy="My rule. " + "r" * 2_400)
    ctx, message = _start_context(run_script)
    assert "My rule. " in ctx and "Fact. " not in ctx
    assert str(sandbox.project_config / "project.md") in ctx and "project.md" in message.split("Shorten")[0]


def test_a_handoff_note_without_room_stays_silent(run_script, sandbox):
    _start(run_script)  # the first start announces the install
    _files(sandbox, project="p" * 1_900, handoff="NOTE-START " + "h" * 2_400)
    ctx, message = _start_context(run_script)
    _assert_pointer_only(ctx, sandbox)
    assert "room" not in message


def test_a_file_over_its_own_limit_is_not_pointed_to(run_script, sandbox):
    """It was skipped, and the user was told so. The session must not be sent there after all."""
    sandbox.user_config.mkdir(parents=True)
    (sandbox.user_config / "taste.md").write_text("u" * 1_400, encoding="utf-8")
    _files(sandbox, project="p" * 2_000, taste="t" * 1_400, policy="r" * 1_200)
    ctx, message = _start_context(run_script)
    assert "user taste.md" in message and "skipped" in message
    assert str(sandbox.project_config / "taste.md") in ctx
    assert str(sandbox.user_config / "taste.md") not in ctx


def test_the_limit_is_exact_and_the_user_hears_how_much_to_cut():
    for extra in (0, 1):
        sections = [Section("the policy", "L" * 7_000), Section("project.md", "p" * (2_498 + extra), "P")]
        ctx, notes = session_start._fit_sections(sections)
        assert len(ctx) == (7_003 if extra else 9_500)
        assert bool(notes) is bool(extra)
    assert "by about 1 characters" in notes[0]
