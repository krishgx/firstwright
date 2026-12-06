"""The Agent-tool model hook: firstwright agents follow the session model when `model` is "session"."""

import json

import pytest

INPUT = {"subagent_type": "firstwright:fullstack-developer", "description": "Build", "prompt": "Do it"}


def assistant(model, sidechain=False):
    return {"type": "assistant", "isSidechain": sidechain, "message": {"model": model, "content": []}}


@pytest.fixture
def transcript(tmp_path):
    def make(*records, padding=0):
        path = tmp_path / "session.jsonl"
        lines = [json.dumps(r) for r in records]
        lines += [json.dumps({"type": "user", "message": {"content": "x" * 200}})] * padding
        path.write_text("\n".join(lines) + "\n")
        return str(path)

    return make


@pytest.fixture
def hook(run_script):
    def run(tool_input=INPUT, transcript_path=None, mode="session", **extra):
        payload = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": tool_input, **extra}
        if transcript_path:
            payload["transcript_path"] = transcript_path
        options = {"model": mode} if mode else None
        result = run_script("agent_model.py", payload, options=options)
        assert result.code == 0, result.stderr
        return result.json

    return run


def test_session_mode_sets_the_session_alias(hook, transcript):
    out = hook(transcript_path=transcript(assistant("claude-opus-5-5"), assistant("claude-haiku-5-5")))
    specific = out["hookSpecificOutput"]
    assert specific == {"hookEventName": "PreToolUse", "updatedInput": dict(INPUT, model="haiku")}
    assert "permissionDecision" not in json.dumps(out)


@pytest.mark.parametrize("model, alias", [("claude-sonnet-5-5", "sonnet"), ("claude-fable-1", "fable"), ("claude-opus-5-5[1m]", "opus")])
def test_aliases(hook, transcript, model, alias):
    assert hook(transcript_path=transcript(assistant(model)))["hookSpecificOutput"]["updatedInput"]["model"] == alias


def test_overrides_a_model_already_in_the_input(hook, transcript):
    out = hook(dict(INPUT, model="opus"), transcript(assistant("claude-haiku-5-5")))
    assert out["hookSpecificOutput"]["updatedInput"]["model"] == "haiku"


def test_defaults_mode_and_unset_option_do_nothing(hook, transcript):
    path = transcript(assistant("claude-haiku-5-5"))
    assert hook(transcript_path=path, mode="defaults") is None
    assert hook(transcript_path=path, mode=None) is None


def test_other_agents_untouched(hook, transcript):
    path = transcript(assistant("claude-haiku-5-5"))
    assert hook(dict(INPUT, subagent_type="general-purpose"), path) is None
    assert hook({"description": "x", "prompt": "y"}, path) is None


def test_first_agent_call_uses_the_model_attachment(hook, transcript):
    # The first Agent call of a session can run before its assistant message is written.
    model = {"type": "attachment", "isSidechain": False,
             "attachment": {"type": "model", "identity": {"modelId": "claude-haiku-5-5"}}}
    path = transcript({"type": "user", "message": {"content": "go"}}, model)
    assert hook(transcript_path=path)["hookSpecificOutput"]["updatedInput"]["model"] == "haiku"


def test_skips_sidechain_and_synthetic_messages(hook, transcript):
    path = transcript(assistant("claude-haiku-5-5"), assistant("claude-opus-5-5", sidechain=True), assistant("<synthetic>"))
    assert hook(transcript_path=path)["hookSpecificOutput"]["updatedInput"]["model"] == "haiku"


def test_reads_back_through_a_long_transcript(hook, transcript):
    path = transcript(assistant("claude-sonnet-5-5"), padding=2000)
    assert hook(transcript_path=path)["hookSpecificOutput"]["updatedInput"]["model"] == "sonnet"


@pytest.mark.parametrize("records", [(), ({"type": "user"},), (assistant("mystery-model"),)])
def test_unknown_model_leaves_input_unchanged(hook, transcript, records):
    assert hook(transcript_path=transcript(*records)) is None


def test_missing_transcript_and_malformed_input(hook, run_script, tmp_path):
    assert hook(transcript_path=str(tmp_path / "nope.jsonl")) is None
    assert hook() is None
    result = run_script("agent_model.py", stdin="{", options={"model": "session"})
    assert result.code == 0 and result.stdout == ""


# --- fallback: the model recorded at SessionStart ------------------------------


@pytest.fixture
def session_start(run_script):
    """Fire a real SessionStart hook script, which records the session model."""

    def start(session_id="s1", model="claude-haiku-5-5", source="startup"):
        payload = {"session_id": session_id, "hook_event_name": "SessionStart", "source": source}
        if model is not None:
            payload["model"] = model
        assert run_script("policy.py", payload).code == 0

    return start


def test_first_agent_call_before_the_transcript_is_written_uses_the_start_model(hook, session_start, tmp_path):
    session_start(model="claude-haiku-5-5")
    out = hook(transcript_path=str(tmp_path / "not-yet-written.jsonl"))
    assert out["hookSpecificOutput"]["updatedInput"] == dict(INPUT, model="haiku")


def test_start_model_fallback_with_an_empty_transcript(hook, session_start, transcript):
    session_start(model="claude-sonnet-5-5")
    assert hook(transcript_path=transcript())["hookSpecificOutput"]["updatedInput"]["model"] == "sonnet"


def test_transcript_model_wins_over_the_start_model(hook, session_start, transcript):
    # A `/model` switch shows in the transcript, not in the SessionStart record.
    session_start(model="claude-opus-5-5")
    path = transcript(assistant("claude-haiku-5-5"))
    assert hook(transcript_path=path)["hookSpecificOutput"]["updatedInput"]["model"] == "haiku"


def test_start_model_of_another_session_is_not_used(hook, session_start, tmp_path):
    session_start(session_id="other", model="claude-haiku-5-5")
    assert hook(transcript_path=str(tmp_path / "nope.jsonl")) is None


def test_start_without_a_model_keeps_the_earlier_record(hook, session_start, tmp_path):
    session_start(model="claude-haiku-5-5")
    session_start(model=None, source="resume")
    out = hook(transcript_path=str(tmp_path / "nope.jsonl"))
    assert out["hookSpecificOutput"]["updatedInput"]["model"] == "haiku"


def test_compact_start_updates_the_record(hook, session_start, tmp_path):
    session_start(model="claude-opus-5-5")
    session_start(model="claude-haiku-5-5", source="compact")
    out = hook(transcript_path=str(tmp_path / "nope.jsonl"))
    assert out["hookSpecificOutput"]["updatedInput"]["model"] == "haiku"


def test_unsafe_session_id_is_not_recorded(hook, session_start, sandbox, tmp_path):
    session_start(session_id="../escape", model="claude-haiku-5-5")
    assert not (sandbox.data / "escape.json").exists()
    assert not list((sandbox.data).glob("**/*escape*"))
    assert hook(transcript_path=str(tmp_path / "nope.jsonl"), session_id="../escape") is None


def test_defaults_mode_ignores_the_start_model(hook, session_start, tmp_path):
    session_start(model="claude-haiku-5-5")
    assert hook(transcript_path=str(tmp_path / "nope.jsonl"), mode="defaults") is None
