"""Consolidated SessionStart hook tests: policy, config, taste.md, handoff.md, pointers, state."""

import json
import sys

from conftest import SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import session_start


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
        ctx = session_start._fit_sections(["L" * size], ("", pointer), ["w" * 50])
        assert "L" * size in ctx
        assert (pointer in ctx) is (size <= 9_200)
        assert len(ctx) <= 9_500
