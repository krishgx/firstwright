"""Fast in-process unit tests for guard_core.py plus ~15 CLI integration tests for guard.py."""

import json
import re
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
    assert total <= 420, f"Guard grew to {total} lines (cap 420)"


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
        "codex exec -s workspace-write 'hello'",
        "cd /tmp && agy --agent x -p 'hello'",
        "cd plugins/firstwright/scripts && python3 -m run_helper developer --brief /tmp/b.txt",
        "python3 plugins/firstwright/scripts/fleet.py set developer 'codex, m, high'",
        "python3 plugins/firstwright/scripts/fleet.py create x 'developer=codex, m' --use",
        "python3 -B plugins/firstwright/scripts/run_helper.py developer --brief /tmp/b.txt",
        "plugins/firstwright/scripts/run_helper.py developer --brief /tmp/b.txt",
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
        "codex --version",
        "python3 plugins/firstwright/scripts/fleet.py show --json",
        "fleet set-context x",
        "python3 -m py_compile plugins/firstwright/scripts/run_helper.py plugins/firstwright/scripts/fleet.py",
        "agy plugin validate .",
        "python3 -m pytest -q tests/test_run_helper.py",
        "sed -n 1,20p plugins/firstwright/scripts/run_helper.py",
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


ANTIGRAVITY_PROTECTED_PATHS = (
    ".agents/hooks.json",
    ".agent/hooks.json",
    "_agents/plugins.json",
    "_agent/mcp_config.json",
    ".agents/agents",
    ".agents/agents/fw-dev.md",
    ".agents/agents/fw-surgeon-reviewer.md",
    ".agents/agents/hooks/fw-dev.hooks.json",
    ".agents/agents/hooks/fw-surgeon-reviewer.hooks.json",
    ".agents/mcp_config.json",
    "~/.gemini/config",
    "~/.gemini/config/hooks.json",
    "~/.gemini/config/agents/fw-dev.md",
)


@pytest.mark.parametrize("path", ANTIGRAVITY_PROTECTED_PATHS)
@pytest.mark.parametrize("kind", ("edit", "write"))
def test_antigravity_protected_paths_blocked_for_developer_edits(repo, path, kind):
    d = run_edit("fullstack-developer", path, repo, kind=kind)
    assert not d.allowed, f"fullstack-developer should block {kind} on {path}"
    assert "protected" in d.reason.lower(), f"expected protected config denial for {path}, got: {d.reason}"


@pytest.mark.parametrize("role", ALL_ROLES)
@pytest.mark.parametrize(
    "cmd",
    [
        "echo x > .agents/hooks.json",
        "echo x > .agents/agents/fw-dev.md",
        "echo x > .agents/agents/hooks/fw-dev.hooks.json",
        "echo x > .agents/mcp_config.json",
        "echo x > ~/.gemini/config/hooks.json",
        "rm -rf .agents/agents",
        "rm -f ~/.gemini/config/agents/fw-dev.md",
        "mv src/a.py .agents/hooks.json",
        "cp src/a.py .agents/mcp_config.json",
        "sed -i 's/a/b/' .agents/hooks.json",
        "git add .agents/hooks.json",
        "git rm .agents/agents/fw-dev.md",
        "git add .agents/mcp_config.json",
        "git add ~/.gemini/config/hooks.json",
    ],
)
def test_antigravity_protected_paths_blocked_in_shell_for_all_roles(repo, role, cmd):
    d = run_shell(role, cmd, repo)
    assert not d.allowed, f"{role} should block: {cmd}"
    if role == "fullstack-developer":
        assert "protected" in d.reason.lower(), f"expected protected config denial for {cmd}, got: {d.reason}"


@pytest.mark.parametrize(
    "path",
    (
        ".agents/skills/foo/SKILL.md",
        ".agents/skills/my-skill/SKILL.md",
        ".agents/rules/style.md",
    ),
)
def test_developer_allows_non_protected_agents_paths(repo, path):
    for kind in ("edit", "write"):
        d = run_edit("fullstack-developer", path, repo, kind=kind)
        assert d.allowed, f"fullstack-developer should allow {kind} on {path}, got: {d.reason}"
    for cmd in (f"echo x > {path}", f"git add {path}"):
        d = run_shell("fullstack-developer", cmd, repo)
        assert d.allowed, f"fullstack-developer should allow {cmd!r}, got: {d.reason}"


@pytest.mark.parametrize("path", (".codex/hooks.json", ".codex/config.toml", ".codex/agents/fw-surgeon-reviewer.toml"))
def test_codex_project_config_is_protected(repo, path):
    for kind in ("edit", "write"):
        d = run_edit("fullstack-developer", path, repo, kind=kind)
        assert not d.allowed and "protected" in d.reason.lower(), (kind, d.reason)
    for role in ALL_ROLES:
        for cmd in (f"echo x > {path}", f"rm -f {path}", f"git add {path}", "rm -rf .codex"):
            assert not run_shell(role, cmd, repo).allowed, (role, cmd)


@pytest.mark.parametrize("path", (".codex/skills/mine/SKILL.md", "adapters/codex/hooks.json", "agents/a.md", "config.toml"))
def test_developer_can_edit_project_files_that_look_like_codex_config(repo, path):
    assert run_edit("fullstack-developer", path, repo).allowed
    assert run_shell("fullstack-developer", f"echo x > {path}", repo).allowed


CODEX_PLUGIN = "plugins/cache/firstwright/firstwright/0.5.0"


@pytest.mark.parametrize("moved", (False, True), ids=("home-is-the-project", "codex-home-in-the-project"))
@pytest.mark.parametrize(
    "path",
    (
        "hooks.json",
        "config.toml",
        "agents/fw-surgeon-reviewer.toml",
        f"{CODEX_PLUGIN}/adapters/codex/codex_guard.py",
        f"{CODEX_PLUGIN}/adapters/codex/hooks.json",
        f"{CODEX_PLUGIN}/.codex-plugin/plugin.json",
    ),
)
def test_codex_home_inside_the_workspace_is_protected(repo, moved, path):
    proj, _, env = repo
    codex_home = proj / ("codex-home" if moved else ".codex")
    env = {**env, "CODEX_HOME": str(codex_home)} if moved else {**env, "HOME": str(proj)}
    events = (
        NormalizedEvent("edit", "fullstack-developer", True, paths=(str(codex_home / path),), cwd=str(proj)),
        NormalizedEvent("shell", "fullstack-developer", True, command=f"rm -rf '{codex_home / path}'", cwd=str(proj)),
    )
    for event in events:
        d = guard_core.decide(event, env=env)
        assert not d.allowed and "protected" in d.reason.lower(), (event, d.reason)
    own_file = NormalizedEvent("edit", "fullstack-developer", True, paths=("src/app.py",), cwd=str(proj))
    assert guard_core.decide(own_file, env=env).allowed


def test_guard_core_hardening_paths_workspace_and_empty_paths(repo, tmp_path):
    import getpass

    proj, _, env = repo
    # Empty paths on edit/write fail closed even for fullstack-developer
    for kind in ("edit", "write"):
        d = guard_core.decide(NormalizedEvent(kind, "fullstack-developer", True, paths=(), cwd=str(proj), session_id="s1"), env=env)
        assert not d.allowed, f"empty paths should deny {kind}"

    # NormalizedEvent.workspace anchors ws when cwd differs (non-scratch outside dir)
    d_out = guard_core.decide(
        NormalizedEvent("shell", "fullstack-developer", True, command="echo x > out.txt", cwd="/outside/dir", workspace=str(proj), session_id="s1"),
        env=env,
    )
    assert not d_out.allowed

    # ${HOME} and ~user expansion
    assert not run_shell("fullstack-developer", "echo x > ${HOME}/.gemini/config/hooks.json", repo).allowed
    assert not run_shell("fullstack-developer", "rm -rf ${HOME}", repo).allowed
    user = getpass.getuser()
    expanded_user = guard_core._expand(f"~{user}/.gemini/config/hooks.json", str(proj), env)
    assert not expanded_user.startswith(str(proj)), f"expected ~{user} to expand, got {expanded_user}"

    # FIRSTWRIGHT_AGY_USER_DIR protection + symlink root/path resolution
    custom_agy = tmp_path / "custom-agy"
    custom_agy.mkdir()
    env_agy = {**env, "FIRSTWRIGHT_AGY_USER_DIR": str(custom_agy)}
    d_agy = guard_core.decide(
        NormalizedEvent("edit", "fullstack-developer", True, paths=(str(custom_agy / "hooks.json"),), cwd=str(proj), session_id="s1"),
        env=env_agy,
    )
    assert not d_agy.allowed and "protected" in d_agy.reason.lower()

    # Ancestor protection: deleting/moving parent of protected roots is denied, while git add . stays allowed
    for cmd in ("rm -rf .agents", "mv .agents .agents.bak", "rm -rf ~/.gemini", "git rm -r .agents"):
        d = run_shell("fullstack-developer", cmd, repo)
        assert not d.allowed, f"ancestor mutation should be blocked: {cmd}"
    assert run_shell("fullstack-developer", "git add .", repo).allowed

    # Case-insensitive .git checks
    for bad in (".GIT/HEAD", ".Git/config"):
        assert not run_edit("fullstack-developer", bad, repo).allowed, bad
    for bad_cmd in ("rm -rf .GIT", "rm -rf .Git/"):
        assert not run_shell("fullstack-developer", bad_cmd, repo).allowed, bad_cmd


@pytest.mark.parametrize(
    ("role", "cmd"),
    [
        ("fullstack-developer", "echo a\n\ngit push"),
        ("fullstack-developer", "echo a;\ngit push"),
        ("fullstack-developer", "(echo x)>.agents/hooks.json"),
        ("surgeon-reviewer", "(echo x)>src/app.py"),
        ("fullstack-developer", "true &&(git push)"),
        ("fullstack-developer", "echo a;(git push)"),
        ("fullstack-developer", "echo a|(git push)"),
        ("surgeon-reviewer", "echo x >& src/app.py"),
        ("test-automator", "echo x >& src/app.py"),
        ("fullstack-developer", "echo x >& .agents/hooks.json"),
        ("fullstack-developer", 'FOO=1 bash -c "git push"'),
        ("fullstack-developer", 'env sh -c "rm .agents/hooks.json"'),
        ("fullstack-developer", "perl -pi -e 's/a/b/' .agents/hooks.json"),
        ("surgeon-reviewer", "perl -pi -e 's/a/b/' src/app.py"),
        ("fullstack-developer", "sed -ni 's/a/b/' .agents/hooks.json"),
        ("fullstack-developer", "sed --in-place=.bak 's/a/b/' .agents/hooks.json"),
        ("fullstack-developer", "sed -Ei '' 's/a/b/' .agents/hooks.json"),
    ],
)
def test_guard_core_hardening_shell_parser_bypasses(repo, role, cmd):
    d = run_shell(role, cmd, repo)
    assert not d.allowed, f"{role} should block: {cmd!r}"


def test_guard_core_hardening_safe_shell_still_allowed(repo):
    assert run_shell("surgeon-reviewer", "echo hi 2>&1", repo).allowed
    assert run_shell("surgeon-reviewer", "echo hi 2>&-", repo).allowed
    assert run_shell("surgeon-reviewer", "sed -n '1,5p' src/app.py", repo).allowed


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


@pytest.mark.parametrize(
    "cmd",
    [
        "true & git push",
        "true & rm -rf .agents/hooks.json",
        "echo hi |& git push",
        "rm <&0 .agents/hooks.json",
        "perl -pi -e's/deny/allow/' .agents/hooks.json",
        "sed -i '' -e's/deny/allow/' .agents/hooks.json",
        "sed -i --expression='s/deny/allow/' .agents/hooks.json",
        "mv . /tmp/moved",
        "git rm -rf .",
    ],
)
def test_shell_separator_inplace_and_ws_root_regressions(repo, cmd):
    assert not run_shell("fullstack-developer", cmd, repo).allowed
    assert not run_shell("surgeon-reviewer", cmd, repo).allowed


CLEANUP = "python3 '/a plugin/adapters/remove_old_install.py' codex"


@pytest.mark.parametrize("role", ALL_ROLES)
@pytest.mark.parametrize(
    "cmd",
    [
        f"{CLEANUP} --remove",
        "python3 adapters/remove_old_install.py --remove antigravity",
        "cd adapters && ./remove_old_install.py codex --remove",
        "env HOME=/x uv run adapters/remove_old_install.py codex --remove",
        "bash -c 'python3 adapters/remove_old_install.py codex --remove'",
        "python3 -m adapters.remove_old_install codex --remove",
        "python3 -c 'import remove_old_install as r; r.main([\"codex\", \"--remove\"])'",
        f"{CLEANUP} \\\n  --remove",
    ],
)
def test_no_role_may_remove_the_old_install(repo, role, cmd):
    decision = run_shell(role, cmd, repo)
    assert not decision.allowed and "remove_old_install.py" in decision.reason
    assert guard_core.decide(NormalizedEvent("shell", "", False, command=cmd, cwd=str(repo[0])), env=repo[2]).allowed


@pytest.mark.parametrize("role", ALL_ROLES)
def test_a_role_may_list_the_old_install_and_search_its_script(repo, role):
    for cmd in (CLEANUP, "grep -n -- --remove adapters/remove_old_install.py", "pytest -q tests/test_remove_old_install.py"):
        assert run_shell(role, cmd, repo).allowed, cmd


SETTINGS = "python3 '/a plugin/scripts/settings.py'"


@pytest.mark.parametrize("role", ALL_ROLES)
@pytest.mark.parametrize(
    "cmd",
    [
        f"{SETTINGS} set safety.guard warn",
        f"{SETTINGS} set --scope user Safety.GUARD ''",
        "cd scripts && ./settings.py set safety.guard warn --json",
        "bash -c 'python3 scripts/settings.py set safety.guard warn'",
        "python3 -c 'import settings; settings.main([\"set\", \"safety.guard\", \"warn\"])'",
    ],
)
def test_no_role_may_turn_the_guard_down(repo, role, cmd):
    decision = run_shell(role, cmd, repo)
    assert not decision.allowed and "guard setting" in decision.reason
    assert guard_core.decide(NormalizedEvent("shell", "", False, command=cmd, cwd=str(repo[0])), env=repo[2]).allowed


@pytest.mark.parametrize("role", ALL_ROLES)
def test_a_role_may_read_the_settings_and_search_for_the_guard(repo, role):
    for cmd in (f"{SETTINGS} show", "grep -rn safety.guard scripts/settings.py", "pytest -q tests/test_settings.py -k guard"):
        assert run_shell(role, cmd, repo).allowed, cmd


CODEX_SETUP = "python3 '/a plugin/adapters/codex/setup.py'"


@pytest.mark.parametrize("role", ALL_ROLES)
@pytest.mark.parametrize(
    "cmd",
    [
        f"{CODEX_SETUP} remove",
        "cd adapters/codex && ./setup.py remove",
        "env CODEX_HOME=/x uv run adapters/codex/setup.py remove",
        "bash -c 'python3 adapters/codex/setup.py remove'",
        "python3 -m adapters.codex.setup remove",
        "cd adapters/codex && python3 -m setup remove",
        "cd adapters/codex && python3 -c 'import setup; setup.main([\"remove\"])'",
        "cd adapters/codex && python3 -c 'from setup import run_remove; run_remove()'",
        f"{CODEX_SETUP} \\\n  remove",
    ],
)
def test_no_role_may_remove_the_codex_roles(repo, role, cmd):
    decision = run_shell(role, cmd, repo)
    assert not decision.allowed and "setup.py remove" in decision.reason
    assert guard_core.decide(NormalizedEvent("shell", "", False, command=cmd, cwd=str(repo[0])), env=repo[2]).allowed


@pytest.mark.parametrize("role", ALL_ROLES)
def test_other_commands_that_name_setup_or_remove_still_work(repo, role):
    for cmd in (
        CODEX_SETUP,
        "grep -n remove adapters/codex/setup.py",
        "pytest -q tests/test_codex_setup.py -k remove",
        "python3 -m pytest -q -k 'setup and remove'",
        "python3 -m pytest tests/test_remove.py -k setup",
        "pytest -k remove -m setup",
        "python3 manage.py remove_stale setup",
        "python3 setup.py clean --remove-temp",
    ):
        assert run_shell(role, cmd, repo).allowed, cmd


def test_a_command_over_two_lines_is_one_command(repo):
    assert not run_shell("fullstack-developer", "git \\\n  push", repo).allowed



@pytest.mark.parametrize(
    "command",
    [
        "ls # list\ngit push",
        "cd . # go\ngit commit -m x",
        "# note \\\ngit push",
        "# build the thing \\\nrm -rf .",
        "echo a#b \\\n && git push",
        "echo ${#x} \\\n && git reset --hard",
        "curl -s http://localhost/x#top \\\n ; git commit -m x",
        "echo done \\\\\ngit push",
        "printf %s C:\\\\\ngit commit -m x",
        "git \\\npush",
        "git pu\\\nsh",
        "echo 'it is # not a comment' && git push",
        'echo "a # b" # c\ngit push',
        "bash -c 'ls # list\ngit push'",
        "echo $(ls # list\ngit push)",
    ],
)
def test_comments_and_continued_lines_hide_no_command(repo, command):
    for role in ALL_ROLES:
        assert not run_shell(role, command, repo).allowed, (role, command)


@pytest.mark.parametrize(
    "command",
    [
        "ls # then git push",
        "# git push\nls",
        "ls \\\n  -la # git commit -m x",
        "echo 'git push # later'",
        "git log --oneline # git push\ngit status",
        "grep -n '#' README.md",
    ],
)
def test_text_in_comments_and_quotes_is_not_a_command(repo, command):
    for role in ALL_ROLES:
        assert run_shell(role, command, repo).allowed, (role, command)


WORKTREES = (".firstwright/worktrees", ".claude/worktrees")


@pytest.mark.parametrize("folder", WORKTREES)
def test_developer_can_work_in_an_agent_worktree(repo, folder):
    for path in (f"{folder}/M1-2/src/app.py", f"{folder}/M1-2/new/deep/file.py", f"{folder}/M1-2/.firstwright/tickets/M1.md"):
        for kind in ("edit", "write"):
            assert run_edit("fullstack-developer", path, repo, kind=kind).allowed, path
        assert run_shell("fullstack-developer", f"echo x > {path}", repo).allowed, path
    assert run_shell("fullstack-developer", f"cd {folder}/M1-2 && git add .", repo).allowed


@pytest.mark.parametrize("folder", WORKTREES)
def test_an_agent_worktree_keeps_its_own_protected_files(repo, folder):
    names = (".firstwright/config.json", ".firstwright/policy.md", ".claude/settings.json", ".mcp.json", ".codex/hooks.json", ".agents/hooks.json")
    for path in (folder, *(f"{folder}/M1-2/{name}" for name in names)):
        assert not run_edit("fullstack-developer", path, repo).allowed, path
        assert not run_shell("fullstack-developer", f"rm -rf {path}", repo).allowed, path
    assert not run_edit("fullstack-developer", f"{folder}/../config.json", repo).allowed


@pytest.mark.parametrize("folder", WORKTREES)
def test_read_only_roles_cannot_edit_in_an_agent_worktree(repo, folder):
    for role in ("surgeon-reviewer", "security-reviewer"):
        assert not run_edit(role, f"{folder}/M1-2/src/app.py", repo).allowed
        assert not run_shell(role, f"echo x > {folder}/M1-2/src/app.py", repo).allowed


@pytest.fixture(scope="module")
def ignored_worktrees(tmp_path_factory):
    """A repo that ignores its worktree folders, with real worktrees in them."""
    proj = tmp_path_factory.mktemp("guard-worktrees") / "repo"
    proj.mkdir()

    def git(*args):
        subprocess.run(["git", "-C", str(proj), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)

    git("init", "-q")
    (proj / ".gitignore").write_text("dist/\n.firstwright/worktrees/\n.claude/worktrees/\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "init")
    for folder in WORKTREES:
        for name in ("M1-2", "e2e", "feature/x"):
            git("worktree", "add", "-q", f"{folder}/{name}", "-b", f"{folder[1:3]}-{name}")
    return proj, None, {"HOME": str(proj.parent), "CLAUDE_PLUGIN_ROOT": str(SCRIPTS_DIR.parent)}


@pytest.mark.parametrize("name", ["M1-2", "e2e", "feature/x"])
@pytest.mark.parametrize("folder", WORKTREES)
def test_role_limits_are_the_same_in_an_agent_worktree(ignored_worktrees, folder, name):
    def allowed(role, path):
        path = f"{folder}/{name}/{path}"
        results = {run_edit(role, path, ignored_worktrees).allowed, run_shell(role, f"echo x > {path}", ignored_worktrees).allowed}
        assert len(results) == 1, path
        return results.pop()

    assert not allowed("test-automator", "src/app.py")
    assert allowed("test-automator", "tests/test_app.py") and allowed("test-automator", "dist/out.txt")
    assert not allowed("ui-designer", "src/app.py")
    assert run_edit("ui-designer", f"{folder}/{name}/docs/design/a.md", ignored_worktrees).allowed  # its shell is read-only
    assert allowed("fullstack-developer", "src/app.py")
    for role in ALL_ROLES:
        for path in (".git", ".firstwright/config.json", ".claude/settings.json", ".mcp.json"):
            assert not allowed(role, path), (role, path)


def test_ansi_quoted_file_names_stay_usable(repo):
    for command in ("echo x > $'out.txt'", "rm -f $'a b'", "cp src/a.py $'b c.py'"):
        assert run_shell("fullstack-developer", command, repo).allowed, command
    assert not run_shell("surgeon-reviewer", "echo x > $'out.txt'", repo).allowed


@pytest.mark.parametrize("folder", WORKTREES)
def test_a_worktree_is_not_added_to_the_main_checkout(repo, folder):
    assert not run_shell("fullstack-developer", f"git add {folder}/M1-2", repo).allowed


def test_the_worktree_folder_that_the_policy_names_is_one_that_roles_can_edit(repo):
    policy = (SCRIPTS_DIR.parent / "policy" / "claude.md").read_text(encoding="utf-8")
    [folder] = re.findall(r"worktree_setup\.py create (\S+)/<ref>", policy)
    assert folder in WORKTREES
    assert run_edit("fullstack-developer", f"{folder}/M1-2/src/app.py", repo).allowed


@pytest.mark.parametrize(
    "command",
    [
        "for f in a b; do git add $f; git commit -m x; done",
        "for f in a b; do git push; done",
        "if true; then git commit -m x; fi",
        "if git push; then echo ok; fi",
        "if false; then echo a; elif git push; then echo b; else git push; fi",
        "while git push; do sleep 1; done",
        "until git push; do sleep 1; done",
        "! git push",
        "{ git push; }",
        "f() { git push; }; f",
        "for f in a; do\n  if [ -f $f ]; then\n    git rm -rf .\n  fi\ndone\ngit push",
        "if true; then FOO=1 env git push; fi",
        "if true; then bash -c 'git push'; fi",
        "cat > /tmp/note.md <<'EOF'\nI don't know\nEOF\ngit commit -m x",
        "cat <<EOF\ndon't\nEOF\ngit commit -m 'x'",
        "cat <<-EOF\n\tdon't\n\tEOF\ngit push",
        'cat <<"A" <<B\nit\'s\nA\n"\nB\ngit push',
        "echo $'a\\'b' ; git push",
        "echo $'a\\'b'\ngit push",
        "bash <<'EOF'\necho a # note\ngit commit -m x\nEOF",
        "sh -s <<'EOF'\necho a # note\ngit commit -m x\nEOF",
        "bash <<EOF\ngit \\\npush\nEOF",
        "echo '<<X' # a\ngit push\nX",
        "ls # see <<X\ngit push\nX",
        "echo $((v<<n)) # a\ngit push\nn",
    ],
)
def test_no_way_of_writing_a_command_hides_it(repo, command):
    for role in ALL_ROLES:
        assert not run_shell(role, command, repo).allowed, (role, command)


@pytest.mark.parametrize(
    "command",
    [
        "for f in a b; do echo $f; done",
        "if git diff --quiet; then echo clean; else git status; fi",
        "while read -r line; do echo $line; done < README.md",
        "{ git log --oneline; git status; }",
        "cat <<'EOF'\nI don't push\nEOF\ngit status",
        "echo $'it\\'s fine'",
        "grep -c x <<< 'git push'",
        "echo $((1<<2))",
    ],
)
def test_ordinary_loops_and_multi_line_text_stay_allowed(repo, command):
    for role in ALL_ROLES:
        assert run_shell(role, command, repo).allowed, (role, command)


SAVED_SCRIPT = """import { test } from "vitest";
// a note
const add = (a: number) => new Map([[a, `${a}`]]);
export const load = async () => { await add(1); };
"""


@pytest.mark.parametrize(
    "command",
    [
        f"cat > /tmp/probe.ts <<'EOF'\n{SAVED_SCRIPT}EOF",
        f'cat <<"EOF" > /tmp/probe.ts\n{SAVED_SCRIPT}EOF',
        f"mkdir -p /tmp/a && cat > /tmp/a/probe.ts <<'E'\n{SAVED_SCRIPT}E\nnode /tmp/a/probe.ts",
        f"cat > /tmp/a.ts <<'A'\n{SAVED_SCRIPT}A\ncat > /tmp/b.ts <<'B'\n{SAVED_SCRIPT}B",
        "python3 -I - <<'EOF'\nassert 2 > 1\nprint('(a) => b')\nEOF",
        "python3 - <<'EOF' 2>&1 | tail -5\nassert 2 > 1\nEOF",
        "PYTHONPATH=src .venv/bin/python - <<'EOF'\nassert 2 > 1\nEOF",
        "uv run python - <<'EOF'\nassert 2 > 1\nEOF",
        f"cat > /tmp/a.ts <<'EOF' && node /tmp/a.ts\n{SAVED_SCRIPT}EOF",
    ],
)
def test_an_arrow_in_saved_text_is_not_a_file_write(repo, command):
    for role in ALL_ROLES:
        assert run_shell(role, command, repo).allowed, (role, command)


SAVE_PROBE = f"cat > /tmp/probe.ts <<'EOF'\n{SAVED_SCRIPT}EOF\n"


@pytest.mark.parametrize(
    "command",
    [
        # A name that ends in "sh" is not a shell (issue #19).
        f"cd /Users/josh/app\n{SAVE_PROBE}",
        f"cd /Users/josh && {SAVE_PROBE}",
        f"cd ~/bash/app && {SAVE_PROBE}",
        f"{SAVE_PROBE}npm run push-check; ls ~/.ssh ./scripts/build.sh",
        # Sourcing another file does not run the saved one.
        f"source ~/.nvm/nvm.sh\n{SAVE_PROBE}",
        f"source ~/.nvm/nvm.sh && {SAVE_PROBE}",
        f"{SAVE_PROBE}source ~/.nvm/nvm.sh && npx tsx /tmp/probe.ts",
        f'[ -s "$NVM_DIR/nvm.sh" ] && \\. "$NVM_DIR/nvm.sh"\n{SAVE_PROBE}',
        f"cd /Users/josh/app && . .venv/bin/activate && {SAVE_PROBE}",
    ],
)
def test_a_name_or_another_file_does_not_run_saved_text(repo, command):
    for role in ALL_ROLES:
        assert run_shell(role, command, repo).allowed, (role, command)


SAVE_WRITER = "cat > /tmp/x <<'EOF'\necho x > README.md\nEOF\n"


@pytest.mark.parametrize(
    "command",
    [
        f"{SAVE_WRITER}bash /tmp/x",
        f"{SAVE_WRITER}/bin/sh /tmp/x",
        f"{SAVE_WRITER}/usr/bin/env bash /tmp/x",
        f"{SAVE_WRITER}/opt/homebrew/bin/zsh -e /tmp/x",
        f"{SAVE_WRITER}timeout 5 dash /tmp/x",
        f'{SAVE_WRITER}"bash" /tmp/x',
        f"{SAVE_WRITER}ls /tmp/x | xargs -n1 sh",
        f"{SAVE_WRITER}$SHELL /tmp/x",
        f"cd /Users/josh/app\n{SAVE_WRITER}bash /tmp/x",
        f"{SAVE_WRITER}source /tmp/x",
        f"{SAVE_WRITER}cd /tmp && source x",
        f'{SAVE_WRITER}\\. "/tmp/x"',
        f"{SAVE_WRITER}source ~/.nvm/nvm.sh && . /tmp/x",
        f"{SAVE_WRITER}for f in /tmp/x; do . $f; done",
        f"{SAVE_WRITER}. /tmp/*",
        "cat <<'EOF' > /tmp/x\necho x > README.md\nEOF\n. /tmp/x",
        "cat <<'EOF' | tee /tmp/x\necho x > README.md\nEOF\n. /tmp/x",
        "cat <<'EOF' | source /dev/stdin\necho x > README.md\nEOF",
        "cat <<'EOF' | ssh localhost\necho x > README.md\nEOF",
        "cat > /tmp/run.sh <<'EOF'\necho x > README.md\nEOF\n/tmp/run.sh",
    ],
)
def test_saved_text_that_a_shell_runs_is_still_refused(repo, command):
    for role in ("surgeon-reviewer", "security-reviewer"):
        assert not run_shell(role, command, repo).allowed, (role, command)


@pytest.mark.parametrize(
    "command",
    [
        "cat > README.md <<'EOF'\na => b\nEOF",
        "cat <<'EOF' > README.md\na => b\nEOF",
        "cat > /tmp/a.ts <<'EOF'\na => b\nEOF\necho x > README.md",
        "cat > /tmp/a.ts <<'EOF' ; echo x > README.md\na => b\nEOF",
        "cat > /tmp/x.sh <<'EOF'\necho x > README.md\nEOF\nbash /tmp/x.sh",
        "cat > /tmp/x <<'EOF'\necho x > README.md\nEOF\nchmod +x /tmp/x && /tmp/x",
        "cat > /tmp/x <<'EOF'\necho x > README.md\nEOF\n. /tmp/x",
        "cat > /tmp/x <<'EOF' && zsh /tmp/x\necho x > README.md\nEOF",
        "bash <<'EOF'\necho x > README.md\nEOF",
        "cat <<'EOF' | bash\necho x > README.md\nEOF",
        "cat <<'EOF' |\necho x > README.md\nEOF\nbash",
        "bash -c \"$(cat <<'EOF'\necho x > README.md\nEOF\n)\"",
        "bash <(cat <<'EOF'\necho x > README.md\nEOF\n)",
        "echo cat; bash <<'EOF'\necho x > README.md\nEOF",
        "cat <<EOF\n$(echo x > README.md)\nEOF",
        "echo \"cat <<'EOF'\n\" ; echo x > README.md\necho 'EOF'",
        "ls # cat <<'EOF'\necho x > README.md\nEOF",
    ],
)
def test_a_real_write_around_saved_text_is_still_refused(repo, command):
    for role in ("surgeon-reviewer", "security-reviewer"):
        assert not run_shell(role, command, repo).allowed, (role, command)


VARIABLE_HINT = "the guard cannot read shell variables"


@pytest.mark.parametrize(
    ("command", "hint"),
    [
        ("echo x > $S/probe.py", True),
        ('mkdir -p "${WORK}/a"', True),
        ("touch $(mktemp -d)/a", True),
        ("for f in a b; do rm $f; done", True),
        ("cp a.py $D/b.py", True),
        ("echo x > src/app.py", False),
        ("echo x > $HOME/notes.md", False),
        ("echo x > ${HOME}/notes.md", False),
        ("echo $S > src/app.py", False),
        ("git push $REMOTE", False),
    ],
)
def test_a_path_with_a_shell_variable_is_refused_with_a_hint(repo, command, hint):
    for role in ("surgeon-reviewer", "security-reviewer"):
        decision = run_shell(role, command, repo)
        assert not decision.allowed
        assert (VARIABLE_HINT in decision.reason) is hint, decision.reason
        assert not hint or "full path" in decision.reason


def test_a_dollar_in_an_edited_file_name_is_no_variable(repo):
    decision = run_edit("test-automator", "src/routes/$id.tsx", repo)
    assert not decision.allowed and VARIABLE_HINT not in decision.reason


@pytest.mark.parametrize(
    ("command", "allowed"),
    [
        ('echo "cannot `git push` now"', False),
        ('rg "`git push`" docs', False),
        ('echo "a `echo \\"x\\"; git commit -m y` b"', False),
        ('cat > /tmp/a.md <<EOF\nsay "run `git push` later"\nEOF', False),  # a shell runs it
        ("echo 'cannot `git push` now'", True),
        ('echo "cannot \\`git push\\` now"', True),
        ('echo "today is `date`"', True),
        ('ls # say "`git push`"', True),
        ("cat > /tmp/a.md <<'EOF'\nsay \"run `git push` later\"\nEOF", True),
        ("python3 - <<'EOF'\nprint(\"`git push`\")\nEOF", True),
    ],
)
def test_backticks_in_double_quotes_run_a_command(repo, command, allowed):
    for role in ("fullstack-developer", "surgeon-reviewer", "test-automator", "ui-designer", "security-reviewer"):
        assert run_shell(role, command, repo).allowed is allowed, (role, command)
