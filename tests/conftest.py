"""Shared fixtures: run plugin scripts as real subprocesses in a sealed environment."""

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

os.environ["FIRSTWRIGHT_OPEN_REPORT"] = "no"  # no test opens a browser

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO_ROOT / "plugins" / "firstwright"
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"

# Variables passed through from the real environment; everything else is dropped
# so the user's own Claude Code settings never leak into a test.
_PASSTHROUGH = ("FIRSTWRIGHT_OPEN_REPORT", "PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL")


def fake_command(path, script):
    """Put a command at path that runs this script, by the interpreter in its first line.

    The command is a link to one shared program: macOS checks every new program file when it first
    runs, one at a time and for about 0.3 seconds each.
    """
    path.with_name(f"{path.name}.script").write_text(script, encoding="utf-8")
    path.unlink(missing_ok=True)
    path.symlink_to(Path(__file__).with_name("fake_command"))


@dataclass
class ScriptResult:
    code: int
    stdout: str
    stderr: str

    @property
    def json(self):
        """Parsed stdout JSON, or None when stdout is empty."""
        return json.loads(self.stdout) if self.stdout.strip() else None


@dataclass
class Sandbox:
    home: Path
    project: Path
    data: Path
    user_config: Path
    project_config: Path


@pytest.fixture
def sandbox(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    data = tmp_path / "plugin-data"
    for d in (home, project, data):
        d.mkdir()
    return Sandbox(
        home=home,
        project=project,
        data=data,
        user_config=home / ".config" / "firstwright",
        project_config=project / ".firstwright",
    )


@pytest.fixture
def run_script(sandbox):
    """Run a plugin script (name under scripts/, or an absolute path) with stdin JSON.

    `options` maps option keys to values and becomes CLAUDE_PLUGIN_OPTION_<KEY>.
    `env` adds or overrides variables; a value of None removes the variable.
    """

    def run(script, payload=None, *, options=None, env=None, stdin=None, cwd=None):
        path = Path(script)
        if not path.is_absolute():
            path = SCRIPTS_DIR / script
        full_env = {k: os.environ[k] for k in _PASSTHROUGH if k in os.environ}
        full_env.update(
            HOME=str(sandbox.home),
            USERPROFILE=str(sandbox.home),
            CLAUDE_PLUGIN_ROOT=str(PLUGIN_ROOT),
            CLAUDE_PLUGIN_DATA=str(sandbox.data),
            CLAUDE_PROJECT_DIR=str(sandbox.project),
        )
        for key, value in (options or {}).items():
            full_env[f"CLAUDE_PLUGIN_OPTION_{key.upper()}"] = str(value)
        for key, value in (env or {}).items():
            if value is None:
                full_env.pop(key, None)
            else:
                full_env[key] = value
        if stdin is None:
            stdin = json.dumps(payload if payload is not None else {})
        proc = subprocess.run(
            [sys.executable, str(path)],
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=full_env,
            cwd=cwd or sandbox.project,
            timeout=30,
            check=False,
        )
        return ScriptResult(proc.returncode, proc.stdout, proc.stderr)

    return run


@pytest.fixture
def probe(tmp_path, run_script):
    """Run a snippet that imports fwlib and prints JSON; returns the parsed output.

    The snippet runs as its own process, so it sees fwlib exactly as a hook would.
    """

    def run(body, payload=None, **kwargs):
        script = tmp_path / "probe.py"
        script.write_text(
            "import json, sys\n"
            f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
            "import fwlib\n" + body
        )
        result = run_script(script, payload, **kwargs)
        assert result.code == 0, result.stderr
        return result

    return run
