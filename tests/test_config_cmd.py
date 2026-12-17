"""Tests for config_cmd.py workflow defaults (worktrees, keep_main_clean)."""

import json
import subprocess
import sys

from conftest import PLUGIN_ROOT, SCRIPTS_DIR


def _run(sandbox, *args):
    env = {
        "HOME": str(sandbox.home),
        "XDG_CONFIG_HOME": str(sandbox.home / ".config"),
        "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT),
        "CLAUDE_PROJECT_DIR": str(sandbox.project),
    }
    return subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "config_cmd.py"), *args],
        capture_output=True, text=True, env=env, cwd=sandbox.project, check=False,
    )


def test_config_cmd_defaults_and_round_trip(sandbox):
    r = _run(sandbox, "get", "--json")
    assert r.returncode == 0
    assert json.loads(r.stdout)["worktrees"] == "ask"
    assert json.loads(r.stdout)["keep_main_clean"] is False
    assert json.loads(r.stdout)["worktree_setup"] == ""

    # Preserve unrelated keys like mintask.project when updating workflow defaults.
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "config.json").write_text(json.dumps({"mintask": {"project": "FW"}}))
    r2 = _run(sandbox, "set", "worktrees", "auto", "--scope", "project", "--json")
    assert r2.returncode == 0 and json.loads(r2.stdout)["worktrees"] == "auto"
    r3 = _run(sandbox, "set", "keep_main_clean", "true", "--scope", "project", "--json")
    assert r3.returncode == 0 and json.loads(r3.stdout)["keep_main_clean"] is True
    r4 = _run(sandbox, "set", "worktree_setup", "pnpm install --offline", "--scope", "project", "--json")
    assert r4.returncode == 0 and json.loads(r4.stdout)["worktree_setup"] == "pnpm install --offline"
    saved = json.loads((sandbox.project_config / "config.json").read_text())
    assert saved == {
        "mintask": {"project": "FW"},
        "worktrees": "auto",
        "keep_main_clean": True,
        "worktree_setup": "pnpm install --offline",
    }

    # Setting worktree_setup to empty string clears it cleanly.
    r5 = _run(sandbox, "set", "worktree_setup", "", "--scope", "project", "--json")
    assert r5.returncode == 0 and json.loads(r5.stdout)["worktree_setup"] == ""
    assert "worktree_setup" not in json.loads((sandbox.project_config / "config.json").read_text())


def test_config_cmd_rejects_invalid_values(sandbox):
    r = _run(sandbox, "set", "worktrees", "bogus", "--json")
    assert r.returncode == 1 and json.loads(r.stdout)["ok"] is False
    r2 = _run(sandbox, "set", "worktree_setup", "echo a\necho b", "--json")
    assert r2.returncode == 1 and json.loads(r2.stdout)["ok"] is False
