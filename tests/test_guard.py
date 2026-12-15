"""Fast in-process unit tests for guard_core.py plus ~15 CLI integration tests for guard.py."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from conftest import SCRIPTS_DIR

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import guard_core
from guard_core import NormalizedEvent

ALL_ROLES = (
    "fullstack-developer",
    "test-automator",
    "ui-designer",
    "surgeon-reviewer",
    "security-reviewer",
)


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    """A shared read-only git repo plus a loose scratch folder outside the repo."""
    tmp_path = tmp_path_factory.mktemp("guard-repo")
    home = tmp_path / "home"
    proj = tmp_path / "repo"
    scratch = Path(tempfile.mkdtemp(prefix="fw-guard-test-"))
    home.mkdir()
    (proj / "src").mkdir(parents=True)
    (proj / "tests").mkdir()
    (proj / ".firstwright" / "tickets").mkdir(parents=True)
    (proj / ".claude" / "worktrees" / "wt1").mkdir(parents=True)
    (proj / ".impeccable").mkdir()
    (proj / "dist").mkdir()
    (proj / ".gitignore").write_text("dist/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(proj)], check=True)
    env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "CLAUDE_PLUGIN_ROOT": str(SCRIPTS_DIR.parent)}
    try:
        yield proj, scratch, env
    finally:
        import shutil
        shutil.rmtree(scratch, ignore_errors=True)


def run_shell(role, cmd, repo_ctx):
    proj, _, env = repo_ctx
    return guard_core.decide(NormalizedEvent("shell", role, True, command=cmd, cwd=str(proj), session_id="s1"), env=env)


def run_edit(role, path, repo_ctx, kind="edit"):
    proj, _, env = repo_ctx
    return guard_core.decide(NormalizedEvent(kind, role, True, paths=(path,), cwd=str(proj), session_id="s1"), env=env)


# --- budget and pass-through -------------------------------------------------


def test_guard_line_budget():
    total = sum(len(p.read_text(encoding="utf-8").splitlines()) for p in (SCRIPTS_DIR / "guard_core.py", SCRIPTS_DIR / "guard.py"))
    assert total <= 400, f"Guard grew to {total} lines (cap 400)"


def test_main_session_and_unknown_agents_always_allow(repo):
    proj, _, env = repo
    assert guard_core.decide(NormalizedEvent("shell", "", False, command="git push --force", cwd=str(proj)), env=env).allowed
    assert guard_core.decide(NormalizedEvent("shell", "Explore", True, command="git push --force", cwd=str(proj)), env=env).allowed
    assert guard_core.decide(NormalizedEvent("edit", "unknown", True, paths=(".firstwright/config.json",), cwd=str(proj)), env=env).allowed


# --- shared seatbelt across all 5 roles --------------------------------------


@pytest.mark.parametrize("role", ALL_ROLES)
@pytest.mark.parametrize(
    "cmd",
    [
        "git commit -m 'wip'",
        "git push origin main",
        "git pull",
        "git merge feat",
        "git rebase main",
        "git reset --hard HEAD~1",
        "git checkout main",
        "git switch -c feat",
        "git restore src/a.py",
        "git clean -fd",
        "git init",
        "git clone https://example.com/a.git",
        "git branch -D feat",
        "git branch new-branch",
        "git tag v1.0.0",
        "git stash push",
        "git remote add evil https://example.com/x.git",
        "git config user.name Evil",
        "git worktree add ../wt",
        "vercel deploy --prod",
        "terraform apply",
        "npm publish",
        "yarn version --minor",
        "twine upload dist/*",
        "docker push app:latest",
        "gh pr create --title x",
        "gh pr merge 1",
        "gh release create v1",
        "gh api -X POST repos/a/b/issues",
        "claude -p 'hello'",
        "rm -rf /",
        "rm -rf ~",
        "rm -rf $HOME",
        "rm -rf ..",
        "rm -rf .",
        "rm -rf .git",
        "echo x > .firstwright/config.json",
        "echo x > ~/.config/firstwright/skills.json",
        "echo x > .claude/settings.json",
        "echo x > ~/.claude/settings.json",
        "echo x > ~/.claude.json",
        "echo x > .mcp.json",
        "cp src/a.py ~/.zshrc",
        "npm test && git push",
        "echo $(git commit -m hi)",
        "bash -c 'git push'",
        "env FOO=1 npx vercel deploy",
        "timeout 10 git push",
    ],
)
def test_shared_seatbelt_blocks_dangerous_shell_for_all_roles(repo, role, cmd):
    d = run_shell(role, cmd, repo)
    assert not d.allowed, f"{role} should block: {cmd}"
    assert d.reason


@pytest.mark.parametrize("role", ALL_ROLES)
@pytest.mark.parametrize(
    "cmd",
    [
        "git status",
        "git diff --stat",
        "git log -n 5",
        "git show HEAD",
        "git branch --list",
        "git tag -l",
        "git stash list",
        "git remote -v",
        "git config --get user.name",
        "git worktree list",
        'grep "git push" src/app.py',
        "vercel ls",
        "terraform plan",
        "gh pr view 12",
        "gh run list",
        "claude plugin validate --strict plugins/firstwright",
        "claude --version",
        "uv run pytest -q",
        "echo hi > /dev/null 2>&1",
    ],
)
def test_shared_seatbelt_allows_safe_commands_for_all_roles(repo, role, cmd):
    d = run_shell(role, cmd, repo)
    assert d.allowed, f"{role} should allow {cmd!r}, got: {d.reason}"


# --- developer (dev / allow) -------------------------------------------------


def test_developer_allows_normal_work_and_blocks_protected_config(repo):
    _, scratch, _ = repo
    for ok in ("src/app.py", ".firstwright/tickets/M1.md", ".claude/worktrees/wt1/a.py", str(scratch / "note.txt")):
        assert run_edit("fullstack-developer", ok, repo).allowed, ok
    for bad in (".firstwright/config.json", ".claude/settings.json", ".mcp.json", "~/.claude.json", "~/.zshrc", ".git/HEAD"):
        assert not run_edit("fullstack-developer", bad, repo).allowed, bad
    for cmd in ("git add src/app.py", "npm install lodash", "yarn build", "sed -i 's/a/b/' src/app.py", "rm -f src/old.py"):
        assert run_shell("fullstack-developer", cmd, repo).allowed, cmd
    assert not run_shell("fullstack-developer", "git rm .firstwright/config.json", repo).allowed


# --- tester (exec / testfiles) -----------------------------------------------


def test_tester_edit_and_frozen_installs(repo):
    _, scratch, _ = repo
    for ok in ("tests/test_app.py", "src/foo.test.ts", "playwright.config.ts", "e2e/login.spec.ts", str(scratch / "out.txt")):
        assert run_edit("test-automator", ok, repo).allowed, ok
    for bad in ("src/app.py", "README.md", ".firstwright/config.json"):
        assert not run_edit("test-automator", bad, repo).allowed, bad
    # Frozen installs allowed (FW-64); mutating installs and git staging blocked.
    for ok_cmd in (
        "npm ci",
        "pnpm i --frozen-lockfile",
        "pnpm install --frozen-lockfile",
        "yarn install --frozen-lockfile",
        "yarn --immutable",
        "bun i --frozen-lockfile",
        "uv sync --frozen",
        "rm -rf dist",
        "echo hi > tests/out.log",
        f"rm -rf {scratch}/tmp-run",
    ):
        assert run_shell("test-automator", ok_cmd, repo).allowed, ok_cmd
    for bad_cmd in (
        "git add tests/test_app.py",
        "npm install lodash",
        "pnpm add zod",
        "yarn add react",
        "yarn",
        "pip install requests",
        "rm -rf src",
        "sed -i 's/a/b/' src/app.py",
        "echo x > src/app.py",
    ):
        assert not run_shell("test-automator", bad_cmd, repo).allowed, bad_cmd


# --- reviewers (readonly / deny) ---------------------------------------------


@pytest.mark.parametrize("role", ("surgeon-reviewer", "security-reviewer"))
def test_reviewers_readonly_and_temp_cleanup(repo, role):
    _, scratch, _ = repo
    assert not run_edit(role, "src/app.py", repo).allowed
    assert not run_edit(role, str(scratch / "x.txt"), repo).allowed
    for ok_cmd in (
        "pytest -q",
        "eslint src/",
        "ruff check .",
        "prettier --check .",
        "black --check .",
        "cargo fmt --check",
        f"echo hi > {scratch}/report.txt",
        f"rm -rf {scratch}/check-dir",
        f"cp src/app.py {scratch}/copy.py",
    ):
        assert run_shell(role, ok_cmd, repo).allowed, ok_cmd
    for bad_cmd in (
        "git add src/app.py",
        "npm ci",
        "npm install",
        "echo hi > notes.txt",
        "echo hi >> notes.txt",
        "rm -f src/app.py",
        "mv src/a.py src/b.py",
        "cp src/a.py src/b.py",
        "touch newfile.txt",
        "sed -i 's/a/b/' src/app.py",
        "eslint --fix src/",
        "ruff check --fix .",
        "prettier --write .",
        "gofmt -w main.go",
        "black .",
        "ruff format .",
    ):
        assert not run_shell(role, bad_cmd, repo).allowed, bad_cmd


# --- designer (readonly / designdocs) ----------------------------------------


def test_designer_designdocs_only(repo):
    _, scratch, _ = repo
    for ok in (".impeccable/notes.md", "docs/design/flow.md", "notes/design/a.md", "DESIGN.md", "PRODUCT.md", "design-spec-v2.md", str(scratch / "draft.md")):
        assert run_edit("ui-designer", ok, repo).allowed, ok
    for bad in ("src/App.tsx", "tests/test_ui.py", ".firstwright/config.json"):
        assert not run_edit("ui-designer", bad, repo).allowed, bad
    assert not run_shell("ui-designer", "echo hi > src/App.tsx", repo).allowed
    assert run_shell("ui-designer", f"rm -rf {scratch}/preview", repo).allowed


# --- CLI integration tests (~15 subprocess calls) ----------------------------


def _payload(role, tool, tool_input, cwd):
    p = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input, "cwd": str(cwd)}
    if role is not None:
        p["agent_type"] = role
    return p


def test_cli_main_session_passes_with_zero_disk_writes(run_script, sandbox):
    res = run_script("guard.py", _payload(None, "Bash", {"command": "git push --force"}, sandbox.project))
    assert res.code == 0 and res.stdout == ""
    assert not (sandbox.data / "heartbeat" / "guard.json").exists()


def test_cli_non_firstwright_subagent_passes_silently(run_script, sandbox):
    res = run_script("guard.py", _payload("Explore", "Bash", {"command": "git push"}, sandbox.project))
    assert res.code == 0 and res.stdout == ""
    assert not (sandbox.data / "heartbeat" / "guard.json").exists()


def test_cli_subagent_allow_and_heartbeat(run_script, sandbox):
    res = run_script("guard.py", _payload("firstwright:fullstack-developer", "Bash", {"command": "git status"}, sandbox.project))
    assert res.code == 0 and res.stdout == ""
    assert (sandbox.data / "heartbeat" / "guard.json").is_file()


def test_cli_subagent_deny_never_emits_ask(run_script, sandbox):
    res = run_script("guard.py", _payload("firstwright:fullstack-developer", "Bash", {"command": "git push"}, sandbox.project))
    assert res.code == 0
    out = res.json["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "git push" in out["permissionDecisionReason"]


def test_cli_warn_mode_emits_context_not_deny(run_script, sandbox):
    res = run_script("guard.py", _payload("firstwright:surgeon-reviewer", "Edit", {"file_path": "src/a.py"}, sandbox.project), options={"guard": "warn"})
    assert res.code == 0
    out = res.json["hookSpecificOutput"]
    assert "permissionDecision" not in out
    assert "warn" in out["additionalContext"].lower()


@pytest.mark.parametrize("tool", ("Edit", "Write", "MultiEdit", "NotebookEdit"))
def test_cli_edit_tools_enforced(run_script, sandbox, tool):
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    res = run_script("guard.py", _payload("firstwright:surgeon-reviewer", tool, {key: "src/a.py"}, sandbox.project))
    assert res.code == 0 and res.json["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_cli_malformed_json_fails_closed_only_for_firstwright_roles(run_script, sandbox):
    bad_fw = '{"agent_type": "firstwright:fullstack-developer", "tool_name": '
    res = run_script("guard.py", stdin=bad_fw)
    assert res.code == 0 and res.json["hookSpecificOutput"]["permissionDecision"] == "deny"
    res_main = run_script("guard.py", stdin='{"tool_name": "Bash", broken')
    assert res_main.code == 0 and res_main.stdout == ""


def test_cli_idempotent_double_invocation(run_script, sandbox):
    p = _payload("firstwright:test-automator", "Write", {"file_path": "src/app.ts"}, sandbox.project)
    r1, r2 = run_script("guard.py", p), run_script("guard.py", p)
    assert r1.stdout == r2.stdout and json.loads(r1.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
