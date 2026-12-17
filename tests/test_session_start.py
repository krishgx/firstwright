"""Consolidated SessionStart hook tests: policy, config, taste.md, handoff.md, pointers, state."""

import json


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
