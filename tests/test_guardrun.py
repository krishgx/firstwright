"""scripts/guardrun.py: the reviewers' guard sandbox gives the guard's real decisions."""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "guardrun.py"


def run(*args):
    result = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


def test_protected_writes_block_and_ordinary_ones_pass():
    assert run("--fresh", "dev", "echo x > .claude/settings.json").startswith("BLOCK: ")
    home = run("--where").splitlines()[1].split(": ", 1)[1]
    assert run("dev", "--edit", "Edit", f"{home}/.claude/settings.json").startswith("BLOCK: ")
    assert run("dev", "cp src/a.js src/b.js") == "ALLOW"
    assert run("reviewer", "--edit", "Write", f"{home}/../repo/src/a.js").startswith("BLOCK: ")


def test_allow_adds_a_command_for_one_run():
    assert "not on the dev command list" in run("dev", "rsync -r src/ out/")
    assert run("dev", "rsync -r src/ out/", "--allow", "dev:rsync") == "ALLOW"
