"""Cleanup (SessionStart): opt-in, once a day, only finished firstwright-agent transcripts."""

import json
import os
import time

import pytest

from conftest import SCRIPTS_DIR

DAY = 86_400


def _age(path, days):
    """Backdate a regular file (callers never pass a symlink).

    Windows has no lutime, so follow_symlinks=False is passed only where supported.
    """
    assert not os.path.islink(path)
    t = time.time() - days * DAY
    if os.utime in os.supports_follow_symlinks:
        os.utime(path, (t, t), follow_symlinks=False)
    else:
        os.utime(path, (t, t))


def make_agent(root, agent_id, *, agent_type="firstwright:fullstack-developer", finished=True,
               days=30, project="-proj", session="sess-1"):
    """A subagent transcript pair under <root>/projects/<project>/<session>/subagents."""
    folder = root / "projects" / project / session / "subagents"
    folder.mkdir(parents=True, exist_ok=True)
    meta = {"agentType": agent_type}
    if finished is not None:
        meta["finished"] = finished
    files = [folder / f"agent-{agent_id}.meta.json", folder / f"agent-{agent_id}.jsonl"]
    files[0].write_text(json.dumps(meta))
    files[1].write_text("{}\n")
    for f in files:
        _age(f, days)
    return files


@pytest.fixture
def claude_dir(sandbox):
    return sandbox.home / ".claude"


def run_cleanup(run_script, **kwargs):
    return run_script("cleanup.py", {"hook_event_name": "SessionStart", "session_id": "S"}, **kwargs)


ON = {"cleanup": "true"}


def test_does_nothing_when_off(run_script, sandbox, claude_dir):
    files = make_agent(claude_dir, "a1")
    result = run_cleanup(run_script)
    assert result.code == 0 and result.stdout == ""
    assert all(f.exists() for f in files)
    assert not (sandbox.data / "cleanup.stamp").exists()


def test_deletes_old_finished_firstwright_transcripts_and_says_so(run_script, claude_dir):
    files = make_agent(claude_dir, "a1")
    result = run_cleanup(run_script, options=ON)
    assert result.code == 0
    assert not any(f.exists() for f in files)
    assert not files[0].parent.exists()  # empty subagents/ removed
    text = result.json["hookSpecificOutput"]["additionalContext"]
    assert "deleted 2 files from 1" in text


def test_keeps_everything_that_is_not_a_finished_old_firstwright_agent(run_script, claude_dir):
    session = claude_dir / "projects" / "-proj" / "sess-1"
    keep = []
    keep += make_agent(claude_dir, "young", days=2)
    keep += make_agent(claude_dir, "running", finished=False)
    keep += make_agent(claude_dir, "nofinish", finished=None)
    keep += make_agent(claude_dir, "other", agent_type="impeccable:documenter")
    keep += make_agent(claude_dir, "builtin", agent_type="general-purpose")
    gone = make_agent(claude_dir, "old")
    main = claude_dir / "projects" / "-proj" / "sess-1.jsonl"
    main.write_text("{}\n")
    _age(main, 60)
    stray = session / "agent-stray.meta.json"  # not under subagents/
    stray.write_text(json.dumps({"agentType": "firstwright:x", "finished": True}))
    _age(stray, 60)
    keep += [main, stray]

    run_cleanup(run_script, options={**ON, "cleanup_days": "7"})
    assert all(f.exists() for f in keep), [str(f) for f in keep if not f.exists()]
    assert not any(f.exists() for f in gone)


def test_cutoff_follows_cleanup_days(run_script, claude_dir):
    files = make_agent(claude_dir, "a1", days=10)
    run_cleanup(run_script, options={**ON, "cleanup_days": "14"})
    assert all(f.exists() for f in files)


def test_newest_file_of_an_agent_decides_its_age(run_script, claude_dir):
    files = make_agent(claude_dir, "a1", days=30)
    _age(files[1], 1)
    run_cleanup(run_script, options=ON)
    assert all(f.exists() for f in files)


def test_runs_at_most_once_a_day(run_script, sandbox, claude_dir):
    run_cleanup(run_script, options=ON)
    later = make_agent(claude_dir, "b1")
    second = run_cleanup(run_script, options=ON)
    assert second.stdout == ""
    assert all(f.exists() for f in later)

    _age(sandbox.data / "cleanup.stamp", 2)
    run_cleanup(run_script, options=ON)
    assert not any(f.exists() for f in later)


def test_never_follows_symlinks(run_script, tmp_path, claude_dir):
    outside = tmp_path / "outside"
    linked_session = make_agent(outside, "x1")  # outside/projects/-proj/sess-1/subagents
    project = claude_dir / "projects" / "-proj"
    project.mkdir(parents=True)
    try:
        (project / "linked-session").symlink_to(outside / "projects" / "-proj" / "sess-1",
                                               target_is_directory=True)
        real = make_agent(claude_dir, "y1")
        target = tmp_path / "target.jsonl"
        target.write_text("keep me\n")
        _age(target, 60)
        link = real[0].parent / "agent-y1.extra.jsonl"
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks not available")

    run_cleanup(run_script, options=ON)
    assert all(f.exists() for f in linked_session)
    assert target.read_text() == "keep me\n"
    assert link.is_symlink()
    assert not any(f.exists() for f in real)


def test_respects_claude_config_dir(run_script, tmp_path, claude_dir):
    custom = tmp_path / "custom-config"
    elsewhere = make_agent(custom, "c1")
    home_copy = make_agent(claude_dir, "h1")
    run_cleanup(run_script, options=ON, env={"CLAUDE_CONFIG_DIR": str(custom)})
    assert not any(f.exists() for f in elsewhere)
    assert all(f.exists() for f in home_copy)


def test_silent_without_data_dir(run_script, claude_dir):
    files = make_agent(claude_dir, "a1")
    result = run_cleanup(run_script, options=ON, env={"CLAUDE_PLUGIN_DATA": None})
    assert result.code == 0 and result.stdout == ""
    assert all(f.exists() for f in files)


def test_dry_run_lists_and_keeps(run_script, tmp_path, claude_dir):
    files = make_agent(claude_dir, "a1")
    wrapper = tmp_path / "dry.py"
    wrapper.write_text(
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        f"sys.argv = [{str(SCRIPTS_DIR / 'cleanup.py')!r}, '--dry-run', '--days', '7']\n"
        f"runpy.run_path({str(SCRIPTS_DIR / 'cleanup.py')!r}, run_name='__main__')\n"
    )
    result = run_script(wrapper, stdin="")
    assert result.code == 0, result.stderr
    assert "1 finished firstwright agent transcripts (2 files)" in result.stdout
    assert str(files[0]) in result.stdout
    assert all(f.exists() for f in files)
