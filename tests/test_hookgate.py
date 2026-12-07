"""Version gate seam: a hook script started on a Python older than 3.10.

A cached launcher choice can still run an old Python (a shim manager picked another
version, or the cache is stale), so every hook script stops in scripts/hookgate.py before
any 3.10-only code: it deletes the cache and behaves like the launcher's no-Python path.
The tests run the real hook scripts as processes, under the current Python with
`sys.version_info` forced older, and under a real old Python when one is installed.
"""

import ast
import json
import os
import subprocess
import sys

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

HOOKS = json.loads((PLUGIN_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
HOOK_SCRIPTS = sorted({
    hook["command"].rsplit(" ", 1)[-1] for groups in HOOKS.values() for group in groups for hook in group["hooks"]
})
FAIL_CLOSED = {"guard.py", "agent_model.py"}

AGENT = json.dumps({
    "session_id": "s1", "hook_event_name": "PreToolUse", "agent_type": "firstwright:fullstack-developer",
    "tool_name": "Bash", "tool_input": {"command": "echo hi"},
}, indent=1)
OTHER_AGENT = json.dumps({"session_id": "s1", "agent_type": "Explore", "tool_name": "Bash"})
MAIN = json.dumps({
    "session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
    "tool_input": {"command": "echo '\"agent_type\": \"firstwright:x\"'"},
})
EMPTY_AGENT = json.dumps({"session_id": "s1", "agent_type": "", "tool_name": "Bash"})


def _old_system_python():
    """/usr/bin/python3 when it is older than 3.10 (macOS ships 3.9), else None."""
    exe = "/usr/bin/python3"
    if os.name == "nt" or not os.path.exists(exe):
        return None
    found = subprocess.run([exe, "-c", "import sys; print(sys.version_info < (3, 10))"],
                           capture_output=True, text=True, check=False)
    return exe if found.stdout.strip() == "True" else None


OLD_PYTHON = _old_system_python()


@pytest.fixture
def setup(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    data = tmp_path / "data"
    data.mkdir()
    cache = data / "python-choice"
    cache.write_text(f"/bin\n{tmp_path}\npython3\n", encoding="utf-8")
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR") if k in os.environ}
    env.update(HOME=str(home), USERPROFILE=str(home), CLAUDE_PLUGIN_ROOT=str(PLUGIN_ROOT),
               CLAUDE_PLUGIN_DATA=str(data), CLAUDE_PROJECT_DIR=str(tmp_path))
    wrapper = tmp_path / "as_python_3_9.py"
    wrapper.write_text(
        "import os, runpy, sys\n"
        "script = sys.argv[1]\n"
        "sys.argv = sys.argv[1:]\n"
        "sys.path.insert(0, os.path.dirname(script))\n"
        "sys.version_info = (3, 9, 6, 'final', 0)\n"
        "runpy.run_path(script, run_name='__main__')\n",
        encoding="utf-8",
    )

    def run(script, stdin, python=None, args=()):
        command = [python, str(SCRIPTS_DIR / script)] if python else [sys.executable, str(wrapper),
                                                                      str(SCRIPTS_DIR / script)]
        return subprocess.run([*command, *args], input=stdin, capture_output=True, encoding="utf-8",
                              env=env, cwd=tmp_path, timeout=60, check=False)

    run.cache = cache
    return run


def _blocks_with_one_line(proc, script):
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert len(proc.stderr.strip().splitlines()) == 1
    assert "Python 3.9" in proc.stderr and "3.10" in proc.stderr and script in proc.stderr
    assert "/firstwright:doctor" in proc.stderr


@pytest.mark.parametrize("payload", [AGENT, OTHER_AGENT])
@pytest.mark.parametrize("script", sorted(FAIL_CLOSED))
def test_an_old_python_blocks_any_agent_and_clears_the_cache(setup, script, payload):
    proc = setup(script, payload)
    _blocks_with_one_line(proc, script)
    assert not setup.cache.exists()


@pytest.mark.parametrize("payload", [MAIN, EMPTY_AGENT, ""])
@pytest.mark.parametrize("script", sorted(FAIL_CLOSED))
def test_an_old_python_lets_the_main_session_through_and_clears_the_cache(setup, script, payload):
    proc = setup(script, payload)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")
    assert not setup.cache.exists()


@pytest.mark.parametrize("script", sorted(set(HOOK_SCRIPTS) - FAIL_CLOSED))
def test_an_old_python_context_hook_passes_with_a_note(setup, script):
    proc = setup(script, AGENT)
    assert (proc.returncode, proc.stdout) == (0, "")
    assert "Python 3.9" in proc.stderr and "/firstwright:doctor" in proc.stderr
    assert not setup.cache.exists()


def test_scripts_that_are_not_hooks_are_not_gated(setup):
    proc = setup("doctor.py", "", args=["--help"])
    assert proc.returncode == 0 and "usage" in proc.stdout
    assert setup.cache.exists()


def test_the_gate_runs_without_a_data_folder(setup):
    setup.cache.unlink()
    setup.cache.parent.rmdir()
    _blocks_with_one_line(setup("guard.py", AGENT), "guard.py")


@pytest.mark.parametrize("script", ["hookgate.py", "fwlib.py", *HOOK_SCRIPTS])
def test_the_gate_path_parses_on_python_3_8(script):
    ast.parse((SCRIPTS_DIR / script).read_text(encoding="utf-8"), feature_version=(3, 8))


@pytest.mark.skipif(OLD_PYTHON is None, reason="no Python older than 3.10 at /usr/bin/python3")
@pytest.mark.parametrize("script", HOOK_SCRIPTS)
def test_a_real_old_python_hits_the_gate(setup, script):
    proc = setup(script, AGENT, python=OLD_PYTHON)
    if script in FAIL_CLOSED:
        assert proc.returncode == 2, proc.stderr
        assert len(proc.stderr.strip().splitlines()) == 1
    else:
        assert proc.returncode == 0, proc.stderr
    assert "/firstwright:doctor" in proc.stderr
    assert not setup.cache.exists()
    main = setup(script, MAIN, python=OLD_PYTHON)
    assert main.returncode == 0, main.stderr
