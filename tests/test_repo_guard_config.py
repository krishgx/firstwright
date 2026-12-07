"""This repo's own `.firstwright/guard.json` lets the tester run `claude plugin validate`.

The guard runs as a real hook process with this repo as the project; the same call in a
project without the file is blocked, so the file (not a default) is what allows it.
"""

import json
import shutil
import subprocess

import pytest

from conftest import REPO_ROOT, SCRIPTS_DIR
from test_guard import outcome, payload, reason

GUARD = SCRIPTS_DIR / "guard.py"
VALIDATE = "claude plugin validate --strict plugins/firstwright"


@pytest.fixture
def bare_repo(tmp_path):
    """A git repo with the plugin folder name but no guard.json."""
    repo = tmp_path / "repo"
    (repo / "plugins" / "firstwright").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    return repo


def test_repo_guard_config_is_the_documented_shape():
    data = json.loads((REPO_ROOT / ".firstwright" / "guard.json").read_text(encoding="utf-8"))
    assert data == {"allow": {"exec": ["claude"]}}


def test_tester_may_run_plugin_validate_in_this_repo(run_script):
    repo = str(REPO_ROOT)
    result = run_script(GUARD, payload("test-automator", "Bash", VALIDATE, repo), cwd=repo,
                        env={"CLAUDE_PROJECT_DIR": repo})
    assert outcome(result) == "allow", result.stdout


@pytest.mark.parametrize("command", ["claude -p hi", "claude", "claude --dangerously-skip-permissions"])
def test_tester_cannot_start_a_claude_session_in_this_repo(run_script, command):
    repo = str(REPO_ROOT)
    result = run_script(GUARD, payload("test-automator", "Bash", command, repo), cwd=repo,
                        env={"CLAUDE_PROJECT_DIR": repo})
    assert outcome(result) == "block"
    assert "claude plugin validate" in reason(result)


def test_tester_is_blocked_without_the_file(run_script, bare_repo):
    repo = str(bare_repo)
    result = run_script(GUARD, payload("test-automator", "Bash", VALIDATE, repo), cwd=repo,
                        env={"CLAUDE_PROJECT_DIR": repo})
    assert outcome(result) == "block"
    assert "claude" in reason(result)


def test_copying_the_file_allows_it_there_too(run_script, bare_repo):
    (bare_repo / ".firstwright").mkdir()
    shutil.copy(REPO_ROOT / ".firstwright" / "guard.json", bare_repo / ".firstwright")
    repo = str(bare_repo)
    result = run_script(GUARD, payload("test-automator", "Bash", VALIDATE, repo), cwd=repo,
                        env={"CLAUDE_PROJECT_DIR": repo})
    assert outcome(result) == "allow", result.stdout
