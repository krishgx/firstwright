"""The night's rules for single shell commands that need no hook around them: packages, and the run's own checks."""

import sys

import pytest

from conftest import SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

from night_commands import Night, check_line

PACKAGES = ["requests", "https://github.com/apple/swift-log.git", "Serilog", "left-pad"]
CHECKS = ("npx eslint .", "pip install flask && pytest -q", "npm run deploy", "brew install x")


@pytest.fixture
def ask(tmp_path):
    """Why the command is refused, or ""."""
    (tmp_path / "web").mkdir()

    def call(command, checks=()):
        return check_line(command, Night(PACKAGES, str(tmp_path), str(tmp_path), lambda path: "" if str(path).startswith(str(tmp_path)) else "outside", checks))

    return call


@pytest.mark.parametrize("command", [
    "poetry install --with dev", "poetry install --without docs,dev", "poetry install --only main --sync", "poetry add --group dev requests", "poetry install --extras fast",
    "uv sync --only-group dev", "uv sync --no-group dev", "uv run --with requests pytest",
    "swift package add-dependency https://github.com/apple/swift-log --from 1.0.0", "swift package --package-path web add-dependency https://github.com/apple/swift-log.git --exact 1.0.0",
    "swift package resolve", "swift build", "dotnet add package Serilog", "dotnet add src/App.csproj package serilog --version 2.0.0", "dotnet package add Serilog@2.0.0 --project src/App.csproj",
    "dotnet add src/App.csproj reference ../b.csproj", "dotnet test", "pod install", "mix deps.get",
])
def test_ordinary_package_commands_run(ask, command):
    assert not ask(command)


@pytest.mark.parametrize(("command", "named"), [
    ("poetry add --group dev flask", "flask"), ("uv run --with flask pytest", "flask"), ("uv add flask", "flask"),
    ("swift package add-dependency https://github.com/apple/swift-nio --from 1.0.0", "swift-nio"), ("swift package --package-path web add-dependency mona.List --from 1.0.0", "mona.list"),
    ("dotnet add package Other", "other"), ("dotnet add src/App.csproj package -v 2.0.0 Other", "other"), ("dotnet package add Other --project src/App.csproj", "other"),
])
def test_a_package_that_is_not_approved_is_refused_by_name(ask, command, named):
    assert ask(command).startswith(f"{named} is not on the list")


@pytest.mark.parametrize("command", ["npx eslint .", "cd web && npx eslint .", "npx eslint . 2>&1 | tail -40", "pip install flask && pytest -q"])
def test_a_check_of_the_run_is_not_judged_by_the_package_rules(ask, command):
    assert ask(command)
    assert not ask(command, CHECKS)


@pytest.mark.parametrize("command", ["npx eslint . --fix", "npx eslint . && pip install django", "cd /elsewhere && npx eslint .", "npm run deploy", "brew install x"])
def test_everything_else_about_a_check_is_still_judged(ask, command):
    assert ask(command, CHECKS)
