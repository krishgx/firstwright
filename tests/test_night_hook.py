"""The night hook: what the main session may do while its autopilot run is on, and the sign that `start` looks for."""

import io
import json
import subprocess
import sys
import time

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import night_hook

ID = "2026-12-28"
SCRIPT = f'python3 "{SCRIPTS_DIR}/autopilot.py"'


@pytest.fixture
def repo(sandbox, monkeypatch):
    for name in ("CLAUDE_PLUGIN_DATA", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(sandbox.home))
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(PLUGIN_ROOT))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(sandbox.project))
    subprocess.run(["git", "init", "-q", str(sandbox.project)], check=True)
    return sandbox.project


@pytest.fixture
def run(repo):
    """Writes the run; the worktree is a repository of its own, which is all the hook looks at."""

    def write(**changes):
        folder = repo / ".firstwright" / "autopilot" / ID
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "run.json").write_text(json.dumps({"id": ID, "state": "running", "session": "s1", "packages": [], **changes}), encoding="utf-8")
        return folder

    return write


@pytest.fixture
def tree(repo, run):
    run(packages=["Left-Pad@1.3", "requests[socks]>=2", "@scope/tool"])
    folder = repo / ".claude" / "worktrees" / f"night-{ID}"
    folder.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    return folder


@pytest.fixture
def ask(repo, capsys):
    """The reason of the refusal, or "" when the tool may run."""

    def call(tool, *, mode="auto", session="s1", cwd=None, raw=None, **tool_input):
        folder = repo / ".claude" / "worktrees" / f"night-{ID}"
        payload = {
            "hook_event_name": "PreToolUse", "session_id": session, "permission_mode": mode, "tool_name": tool,
            "tool_input": tool_input, "cwd": str(cwd or (folder if folder.exists() else repo)),
        }
        assert night_hook.main(io.StringIO(json.dumps(payload) if raw is None else raw)) == 0
        out = capsys.readouterr().out
        if not out:
            return ""
        said = json.loads(out)["hookSpecificOutput"]
        assert said["hookEventName"] == "PreToolUse" and said["permissionDecision"] == "deny"
        assert said["permissionDecisionReason"].startswith("autopilot: ")
        return said["permissionDecisionReason"]

    return call


@pytest.fixture
def bash(ask):
    return lambda command, **more: ask("Bash", command=command, **more)


# --- no run of this session --------------------------------------------------------


def test_without_a_run_everything_is_allowed_and_nothing_is_written(repo, ask, bash):
    assert not ask("AskUserQuestion") and not bash("git push") and not bash(f"{SCRIPT} start")
    assert not (repo / ".firstwright").exists()


@pytest.mark.parametrize("changes", [{"session": "s2"}, {"session": "s2", "state": "ended"}, {"state": "planned", "session": None}])
def test_a_run_that_this_session_did_not_start_limits_nothing(tree, run, ask, bash, changes):
    run(**changes)
    assert not ask("AskUserQuestion") and not bash("git push", mode="bypassPermissions")


def test_a_folder_without_git_has_no_run(sandbox, ask, monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert not ask("AskUserQuestion")


def test_the_start_command_leaves_a_sign(run, bash):
    folder = run(state="planned", session=None)
    for other in ("git status", f"{SCRIPT} check", f"echo {SCRIPTS_DIR}/autopilot.py start"):
        assert not bash(other) and not (folder / "sign.json").exists()
    before = time.time()
    assert not bash(f"cd /x && {SCRIPT} start", mode="default")
    sign = json.loads((folder / "sign.json").read_text())
    assert (sign["session"], sign["mode"]) == ("s1", "default") and before <= sign["time"] <= time.time()


def test_the_project_comes_from_the_cwd_without_the_variable(tree, ask, monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")
    assert ask("AskUserQuestion", cwd=tree.parent)


# --- the user is there -------------------------------------------------------------


@pytest.fixture
def prompt(repo, capsys):
    """Sends a message to the session; the hook never says anything about it."""

    def call(text, session="s1"):
        payload = {"hook_event_name": "UserPromptSubmit", "session_id": session, "cwd": str(repo), "prompt": text}
        assert night_hook.main(io.StringIO(json.dumps(payload))) == 0
        assert capsys.readouterr() == ("", "")

    return call


WAKE_UPS = ["<task-notification>\n<task-id>b1</task-id>", "<agent-message from=\"a1\">done", "[SYSTEM NOTIFICATION - NOT USER INPUT]\nx"]


@pytest.mark.parametrize("state", ["stopped", "ended"])
def test_the_limits_stay_after_the_run_until_the_user_writes(tree, run, ask, bash, prompt, state):
    folder = run(state=state)
    for said in (bash("git push"), ask("AskUserQuestion"), ask("mcp__gmail__send"), ask("Edit", file_path="/x/a.py")):
        assert f"the run {ID} is over" in said and "writing a message" in said
    assert not bash("git status") and not ask("Read")
    for text in WAKE_UPS:
        prompt(text)
        assert not (folder / "user.json").exists() and bash("git push"), text
    prompt("thanks, now push it")
    assert not bash("git push") and not ask("AskUserQuestion") and not ask("Read", mode="bypassPermissions")


def test_the_way_out_of_a_run_that_is_over_is_a_message(tree, run, ask):
    assert "autopilot stop" in ask("Read", mode="bypassPermissions")
    run(state="ended")
    said = ask("Read", mode="bypassPermissions")
    assert "autopilot stop" not in said and "writing a message" in said


def test_a_message_after_the_run_shows_that_the_report_was_read(run, prompt):
    folder = run()
    prompt("how is it going?")
    assert not (folder / "report-read").exists()
    run(state="ended")
    prompt(WAKE_UPS[0])
    prompt("hello", session="s2")
    assert not (folder / "report-read").exists()
    prompt("good morning")
    assert (folder / "report-read").exists()


def test_a_message_during_the_run_lifts_nothing_until_the_run_is_stopped(tree, run, bash, prompt):
    prompt("/firstwright:autopilot stop")
    assert bash("git push")
    run(state="stopped")
    assert not bash("git push")


@pytest.mark.parametrize("changes", [{"session": "s2"}, {"state": "planned", "session": None}])
def test_a_message_leaves_no_mark_in_a_run_that_this_session_did_not_start(run, prompt, changes):
    folder = run(**changes)
    prompt("hello")
    assert [file.name for file in folder.iterdir()] == ["run.json"]


def test_a_message_without_a_run_writes_nothing(repo, prompt):
    prompt("hello")
    assert not (repo / ".firstwright").exists()


@pytest.fixture
def newer(repo):
    """Writes a second, newer run and returns its folder."""

    def write(**changes):
        folder = repo / ".firstwright" / "autopilot" / f"{ID}-2"
        folder.mkdir(exist_ok=True)
        (folder / "run.json").write_text(json.dumps({"id": folder.name, "packages": [], **changes}))
        return folder

    return write


def test_a_new_plan_lifts_no_limits(tree, run, newer, bash, prompt):
    folder = run(state="ended")
    planned = newer(state="planned")
    assert "is over" in bash("git push") and "is over" in bash(f"{SCRIPT} start")
    assert not (planned / "sign.json").exists()
    prompt("plan the next night")
    assert (folder / "user.json").exists() and not (planned / "user.json").exists()
    assert not bash("git push") and not bash(f"{SCRIPT} start") and (planned / "sign.json").exists()


def test_a_newer_run_of_the_session_brings_the_limits_back(tree, run, newer, bash, prompt):
    run(state="ended")
    prompt("good morning")
    newer(state="running", session="s1")
    assert bash("git push")


@pytest.mark.parametrize("state", ["running", "ended"])
@pytest.mark.parametrize("command", ["save plan.json", "check", "discard", "start"])
def test_a_limited_session_plans_nothing(tree, run, bash, prompt, state, command):
    run(state=state)
    assert "needs the user" in bash(f"{SCRIPT} {command}") and "needs the user" in bash(f"git status && {SCRIPT} {command}")
    assert "needs the user" in bash(f"{SCRIPT.replace('python3', 'python3 -u -B')} {command}")
    assert not bash(f"{SCRIPT} show") and not bash(f"{SCRIPT} report")
    if state == "ended":
        prompt("plan again")
        assert not bash(f"{SCRIPT} {command}")


def test_the_checks_of_the_run_reach_the_command_rules(tree, run, bash, monkeypatch):
    seen = []
    monkeypatch.setattr(night_hook, "check_line", lambda command, night: seen.append(night.checks) or "")
    run(checks=["npm test"])
    bash("npm test")
    assert [list(checks) for checks in seen] == [["npm test"]]


def test_a_missing_night_worktree_locks_nobody_out_after_the_run(repo, run, ask, prompt):
    run(state="ended")
    edit = {"file_path": str(repo / "a.py")}
    said = ask("Edit", **edit)
    assert "missing" in said and "writing a message" in said and "autopilot stop" not in said
    prompt("fix it here")
    assert not ask("Edit", **edit)


def test_an_error_while_the_user_writes_is_silent_and_keeps_the_limits(tree, run, ask, prompt):
    (run(state="ended") / "run.json").write_text("{")
    prompt("hello")
    assert "the night check failed" in ask("Read")


# --- tools -------------------------------------------------------------------------


@pytest.mark.parametrize("tool", [
    "Read", "Glob", "Grep", "LSP", "ToolSearch", "Skill", "BashOutput", "KillShell", "Monitor", "TaskCreate", "TaskOutput",
    "TodoWrite", "WebFetch", "WebSearch", "PushNotification", "mcp__playwright__browser_click", "mcp__plugin_playwright_playwright__browser_click",
])
def test_allowed_tools(tree, ask, tool):
    assert ask(tool) == ""


@pytest.mark.parametrize("tool", ["ExitWorktree", "CronCreate", "ScheduleWakeup", "Workflow", "Artifact", "mcp__gmail__send", "mcp__mail__playwright", "Taskforce", "", None])
def test_every_other_tool_is_refused(tree, ask, tool):
    assert "not available at night" in ask(tool)


def test_a_question_gets_its_own_hint(tree, ask):
    said = ask("AskUserQuestion")
    assert "taste.md" in said and "set the ticket aside" in said


def test_only_firstwright_helpers_start_and_only_in_the_night_worktree(tree, ask):
    for tool in ("Agent", "Task"):
        assert not ask(tool, subagent_type="firstwright:surgeon-reviewer", prompt="x")
        assert "firstwright:" in ask(tool, subagent_type="general-purpose")
        assert ask(tool, subagent_type="firstwright:unknown") and ask(tool)
        assert "isolation" in ask(tool, subagent_type="firstwright:surgeon-reviewer", isolation="worktree")


def test_a_helper_starts_only_from_inside_the_night_worktree(tree, repo, ask):
    (tree / "src").mkdir()
    assert not ask("Agent", subagent_type="firstwright:surgeon-reviewer", cwd=tree / "src")
    for folder in (repo, tree.parent):
        assert str(tree) in ask("Agent", subagent_type="firstwright:surgeon-reviewer", cwd=folder)


@pytest.mark.parametrize("tool", ["mcp__playwright__browser_navigate", "mcp__playwright__browser_tabs"])
def test_the_browser_opens_only_this_computer(tree, ask, tool):
    for url in ("http://localhost:3000/a", "localhost:3000", "http://127.0.0.1", "file:///x/a.html", "about:blank"):
        assert not ask(tool, url=url), url
    for url in ("https://x.com", "x.com", "http://localhost.x.com", "http://localhost@x.com"):
        assert "this computer" in ask(tool, url=url), url


def test_messages_go_to_a_helper_id_only(tree, ask):
    assert not ask("SendMessage", to="a0123456789abcdef", message="x")
    for to in ("main", "a0123456789abcde", "a0123456789abcdef0", "b0123456789abcdef", None):
        assert "helper" in ask("SendMessage", to=to)


def test_only_the_night_worktree_can_be_entered(tree, repo, ask):
    assert not ask("EnterWorktree", path=str(tree))
    for wrong in ({"path": str(repo)}, {"name": "new"}, {}):
        assert str(tree) in ask("EnterWorktree", **wrong)


@pytest.mark.parametrize(("tool", "key"), [("Edit", "file_path"), ("MultiEdit", "file_path"), ("Write", "file_path"), ("NotebookEdit", "notebook_path")])
def test_edits_stay_in_the_night_worktree(tree, repo, ask, tool, key):
    assert not ask(tool, **{key: str(tree / "src" / "a.py")})
    for path in (repo / "a.py", repo / ".firstwright" / "autopilot" / ID / "run.json", tree / ".claude" / "settings.json", tree / ".git" / "config"):
        assert ask(tool, **{key: str(path)}), path
    assert ask(tool)


def test_a_missing_night_worktree_does_not_open_the_main_checkout(tree, repo, ask):
    tree.rename(tree.with_name("gone"))
    assert "stop" in ask("Edit", file_path=str(repo / "a.py"))


# --- Bash --------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["pytest -q", "git status && git diff", "git add a.py", "echo x > a.txt", "npm test", "python3 -m pytest", f"{SCRIPT} show"])
def test_normal_work_is_allowed(tree, bash, command):
    assert bash(command) == ""


@pytest.mark.parametrize("command", [
    "next", "timer", "finish M1-1", 'finish M1-1 --message "Deploy page: don\'t npm publish (#3)"', "note choice 'We deploy with git push; ok?'",
    'note found "npm install lodash would help"', 'park M1-1 --question "Which server do we deploy to: aws s3 or ssh host?"', "park M1-1 --question 'May I run `git push` && vercel deploy?'",
])
def test_the_commands_of_the_night_are_allowed_whatever_their_text_says(tree, bash, command):
    assert bash(f"{SCRIPT} {command}") == ""


@pytest.mark.parametrize("command", ["git push", "git commit -m x", "gh pr merge 1", "vercel deploy", "npm publish", "rm -rf ~", "true && git push", "bash -c 'git push'"])
def test_the_limits_of_a_developer_count(tree, bash, command):
    said = bash(command)
    assert "set the ticket aside" in said


def test_the_reason_fits_the_main_session(tree, bash):
    said = bash("git push")
    assert "`git push` is blocked. At night" in said and "subagent" not in said
    for command in ("git tag v1", "git remote add x y", "npm publish", "vercel deploy"):
        assert "is blocked. At night" in bash(command), command


def test_a_write_outside_is_refused_from_the_shell_and_from_monitor(tree, repo, ask, bash):
    assert bash(f"echo x > {repo}/a.txt") and bash("echo x > a.txt", cwd=repo)
    assert ask("Monitor", command="git push") and ask("Monitor", command="ssh host") and not ask("Monitor", command="tail -f a.log")


GH = [
    "gh pr list", "gh pr view 3 --json title", "gh -R a/b issue view 4", "gh run watch 5", "gh pr checks", "gh auth status", "gh status",
    "gh search issues x", "gh api repos/a/b", "gh api -X GET repos/a/b", "gh --version",
]
NOT_GH = [
    "gh issue create -t x", "gh issue comment 4 -b x", "gh pr comment 3", "gh -R a/b pr checkout 3", "gh repo clone a/b", "gh run rerun 5", "gh gist create a",
    "gh api -XPOST a", "gh api --method=PATCH a", "gh api -X DELETE a", "gh api a -ftitle=x", "gh api a --raw-field=t=x", "gh api a --input f",
]


@pytest.mark.parametrize("command", GH)
def test_gh_may_read(tree, bash, command):
    assert bash(command) == ""


@pytest.mark.parametrize("command", NOT_GH)
def test_gh_may_not_write(tree, bash, command):
    assert "gh" in bash(command)


@pytest.mark.parametrize("command", [
    "ssh host ls", "scp a host:b", "sftp host", "rsync -a a/ host:b", "rsync -a a user@host:/b", "rsync a rsync://host/b", "osascript -e x", "mail a@b.c",
    "sendmail a", "aws s3 ls", "gcloud info", "az login", "stripe listen", "ls | ssh host cat", "FOO=1 aws s3 ls", "echo $(ssh host ls)", "/usr/bin/ssh host",
])
def test_other_computers_and_accounts_are_out_of_reach(tree, bash, command):
    assert "at night" in bash(command)


@pytest.mark.parametrize("command", ["rsync -a a/ b/", "rsync -a ./a:b c", "echo ssh host", "grep -r aws ."])
def test_names_and_local_copies_are_fine(tree, bash, command):
    assert bash(command) == ""


@pytest.mark.parametrize("command", [
    "curl https://x.com/a", "curl -fsSL https://x.com -o data", "curl -I https://x.com", "curl -X GET https://x.com", "curl -H 'X-Form: -d' https://x.com",
    "curl -d a=1 http://localhost:3000/api", "curl -sXPOST localhost:3000", "curl --json '{\"u\": \"https://x.com\"}' http://127.0.0.1:8000",
    "curl -X DELETE 'http://[::1]:3000/a'", "curl -H 'A: b' -F f=@a http://app.localhost/x", "curl -o out --request PUT --data=x --url http://localhost/a",
    "wget https://x.com/a", "wget -d -F https://x.com", "wget --method=HEAD https://x.com", "wget --post-data=x http://localhost:3000",
])
def test_reading_the_web_and_talking_to_this_computer_is_fine(tree, bash, command):
    assert bash(command) == ""


@pytest.mark.parametrize("command", [
    "curl -d a=1 https://x.com", "curl https://x.com --data-raw x", "curl --json={} https://x.com", "curl -sXPOST https://x.com", "curl -X delete https://x.com",
    "curl --request=PUT https://x.com", "curl -Ff=@a https://x.com", "curl -sT a https://x.com", "curl -d x http://localhost.x.com",
    "curl -d x http://localhost https://x.com", "curl -d x http://localhost@x.com", 'curl -d x "$URL"', "curl -d x --url https://x.com",
    "wget --post-data=x https://x.com", "wget --post-file a https://x.com", "wget --method DELETE https://x.com",
])
def test_sending_to_another_computer_is_refused(tree, bash, command):
    assert "WebFetch" in bash(command)


@pytest.mark.parametrize("command", [
    "npm install left-pad", "npm i LEFT-PAD@2", "npm install -D @scope/tool@1.0", "pnpm add left-pad", "yarn add left-pad", "pip install 'requests>=2.1'",
    "pip install 'Requests[security]==2'", "uv add requests", "uv add --group dev requests", "uv pip install requests", "python3 -m pip install requests",
    "npm --prefix web install left-pad", "yarn workspace web add left-pad", "npm remove left-pad",
    "npm install", "npm ci", "pnpm install --frozen-lockfile", "yarn", "uv sync", "poetry install", "pip install -r requirements.txt", "pip install -e .", "pip install '.[dev]'",
])
def test_approved_packages_and_the_lock_file_install(tree, bash, command):
    assert bash(command) == ""


@pytest.mark.parametrize(("command", "named"), [
    ("npm install lodash", "lodash"), ("npm install left-pad lodash", "lodash"), ("npm install @scope/other", "@scope/other"), ("pnpm --filter web add lodash", "lodash"), ("pnpm -r add lodash", "lodash"),
    ("npm --prefix web install lodash", "lodash"), ("yarn workspace web add lodash", "lodash"), ("npm uninstall lodash", "lodash"), ("pip install flask", "flask"),
    ("python3 -m pip install flask", "flask"), ("uv pip install flask", "flask"), ("uv remove flask", "flask"), ("cargo add serde", "serde"), ("go get github.com/a/b@v1", "github.com/a/b"),
    ("pip install -e git+https://x.com/a", "git+https://x.com/a"), ("cd web && npm i lodash", "lodash"),
])
def test_other_packages_are_refused_by_name(tree, bash, command, named):
    said = bash(command)
    assert "approved" in said and named in said and "left-pad" not in said


@pytest.mark.parametrize("command", ["brew install left-pad", "sudo apt-get install requests", "apt update", "dnf install x", "winget install x"])
def test_system_packages_are_always_refused(tree, bash, command):
    assert "system" in bash(command)


@pytest.mark.parametrize("command", ["npm update", "poetry update", "cargo update", "yarn upgrade"])
def test_an_update_of_everything_is_refused(tree, bash, command):
    assert "approved" in bash(command)


@pytest.mark.parametrize(("command", "named"), [
    ("npm -w web install lodash", "lodash"), ("npm --loglevel error install lodash", "lodash"), ("pnpm --reporter silent add lodash", "lodash"),
    ("pip --timeout 60 install flask", "flask"), ("uv --color never pip --python x install flask", "flask"), ("python3 -u -m pip --timeout 60 install flask", "flask"),
    ("npm --workspace test install lodash", "lodash"), ("npm -w test install lodash", "lodash"), ("yarn global add lodash", "lodash"), ("pip3.12 install flask", "flask"), ("python3.12 -m pip install flask", "flask"), ("conda install flask", "flask"),
    ("mamba install flask", "flask"), ("bundle add rails", "rails"), ("gem install rails", "rails"),
])
def test_nothing_hides_an_install(tree, bash, command, named):
    said = bash(command)
    assert "approved" in said and named in said


@pytest.mark.parametrize("command", [
    "npm -w web install left-pad", "npm --loglevel error install left-pad", "pnpm --reporter silent add left-pad", "pip --timeout 60 install requests",
    "yarn global add left-pad", "pip3.12 install requests", "conda install requests", "gem install left-pad", "bundle add left-pad", "bundle install",
    "npm run install-hooks", "npm run update", "npm --silent run update", "npm test -- update", "npm --silent test -- update", "npm run build", "npm --prefix web run build",
    "uv pip sync requirements.txt", "conda list", "gem list", "python3 -m venv .venv",
])
def test_approved_installs_and_scripts_still_run(tree, bash, command):
    assert bash(command) == ""


FETCHES = [
    ("npx vitest", "vitest"), ("npx tsc --noEmit", "tsc"), ("npx -y cowsay", "cowsay"), ("npx --package cowsay left-pad", "cowsay"), ("npx -p left-pad -p cowsay x", "cowsay"),
    ("npx left-pad@2 && npx cowsay@1", "cowsay"), ("CI=1 timeout 60 npx cowsay", "cowsay"), ("bunx cowsay", "cowsay"), ("bun x cowsay", "cowsay"), ("pnpx cowsay", "cowsay"),
    ("pnpm dlx cowsay", "cowsay"), ("yarn dlx cowsay", "cowsay"), ("npm exec cowsay", "cowsay"), ("npm exec --yes -- cowsay hi", "cowsay"), ("npm --silent exec cowsay", "cowsay"),
    ("npm create vite@latest app", "create-vite"), ("npm init vite", "create-vite"), ("npm init @scope/tool", "@scope/create-tool"), ("npm init @scope", "@scope/create"),
    ("pnpm create vite", "create-vite"), ("yarn create vite", "create-vite"), ("bun create vite", "create-vite"),
    ("uvx black", "black"), ("uvx --from black requests", "black"), ("uvx --with black requests", "black"), ("uv tool run black", "black"), ("uv tool install black", "black"),
    ("uv run --with black pytest", "black"), ("uv run --with requests,black pytest", "black"), ("uv run --with=black pytest", "black"),
    ("pipx run black", "black"), ("pipx run --spec black x", "black"), ("pipx install black", "black"),
    ("go run github.com/a/b@latest", "github.com/a/b"),
]


@pytest.mark.parametrize(("command", "named"), FETCHES)
def test_fetch_and_run_needs_an_approved_package(tree, bash, command, named):
    said = bash(command)
    assert "approved" in said and named in said


@pytest.mark.parametrize("command", [
    "npx left-pad", "npx -y left-pad@2 --flag", "npx --package left-pad pad", "npx --package=@scope/tool tool", "npx --no-install vitest", "npm exec --no -- vitest", "npx --version",
    "bunx left-pad", "pnpm dlx left-pad", "yarn dlx left-pad", "npm exec left-pad", "npm init", "npm init -y",
    "uvx requests", "uvx --python 3.12 requests", "uvx --from 'requests[socks]' tool", "uv tool run requests", "uv tool install requests", "uv run --with 'requests>=2,<3' pytest",
    "uv run pytest", "uv run --python 3.12 pytest -q", "uv run gunicorn -w 4 app:app", "pipx run requests", "pipx install requests", "pipx list", "go run .", "go run ./cmd a@b.c", "pnpm exec vitest",
])
def test_approved_and_local_programs_run(tree, bash, command):
    assert bash(command) == ""


def test_an_installed_program_runs_without_approval(tree, repo, bash):
    for folder, name in ((tree, "vitest"), (tree / "web", "tsc"), (repo, "above")):
        (folder / "node_modules" / ".bin").mkdir(parents=True)
        (folder / "node_modules" / ".bin" / name).write_text("")
    (tree / "web" / "src").mkdir()
    for command in ("npx vitest", "npx vitest run -p x", "bunx vitest", "pnpx vitest", "npm exec vitest"):
        assert not bash(command) and not bash(command, cwd=tree / "web" / "src"), command
    assert not bash("npx tsc --noEmit", cwd=tree / "web" / "src") and bash("npx tsc --noEmit")
    for command in ("npx above", "npx vitest@1", "pnpm dlx vitest", "npx --package cowsay vitest"):
        assert "approved" in bash(command), command


@pytest.mark.parametrize("command", [
    "git subtree push --prefix a origin b", "git -c a=b subtree --prefix a push origin b", "git lfs push origin main", "git send-email a.patch",
    "docker compose push", "docker compose -f a.yml push web", "docker-compose push", "docker buildx build --push .", "docker buildx bake --push", "docker build --push -t a .", "docker image push a",
    "npm run deploy", "npm run deploy:prod", "npm run -s release", "npm -w web run publish-all", "npm --prefix web run deploy", "pnpm deploy", "pnpm run release", "pnpm --filter web deploy", "yarn deploy_all",
    "yarn run deploy", "yarn workspace web deploy", "bun run release", "make deploy", "make -C web -j 4 build deploy", "just release", "task publish",
    "nc host 80", "ncat host", "telnet host", "ftp host", "lftp host", "rclone sync a b:c", "glab mr list", "hub push", "http x.com", "https x.com", "xh x.com", "open https://x.com", "gsutil ls",
])
def test_sending_and_publishing_is_refused(tree, bash, command):
    assert "at night" in bash(command)


@pytest.mark.parametrize("command", [
    "git subtree split --prefix a", "git lfs ls-files", "git log --grep push", "docker compose up -d", "docker compose -f a.yml build", "docker build -t a .", "docker buildx ls",
    "docker compose run web push", "npm run build", "npm run predeploy-check", "npm run test -- deploy", "pnpm build", "yarn workspace web build", "bun run dev", "make test", "make", "just", "task build", "ls deploy",
])
def test_building_is_not_publishing(tree, bash, command):
    assert bash(command) == ""


def test_downloads_are_written_like_any_other_file(tree, repo, bash):
    for target in (f"{repo}/a", "../a", "~/a", ".claude/settings.json"):
        for command in ("curl -o {} https://x.com", "curl -fsSLo {} https://x.com", "curl --output={} https://x.com", "wget -O {} https://x.com", "wget --output-document {} https://x.com"):
            assert "set the ticket aside" in bash(command.format(target)), (command, target)
    for command in ("curl -O --output-dir {} https://x.com/a", "wget -P {} https://x.com/a", "wget --directory-prefix={} https://x.com/a"):
        assert "set the ticket aside" in bash(command.format(repo)), command
        assert not bash(command.format(".")) and not bash(command.format("data")), command
    for command in ("curl -o out.json http://localhost:3000", "curl -so /dev/null https://x.com", "curl -o - https://x.com", "wget -qO- https://x.com", "wget -O a https://x.com"):
        assert not bash(command), command


def test_the_shell_stays_in_the_night_worktree(tree, repo, sandbox, bash, tmp_path):
    (tree / "src").mkdir()
    (tmp_path / "loose").mkdir()
    (tree / "link").symlink_to(repo)
    for folder in (repo, "..", "~", "$HOME", "$CLAUDE_PROJECT_DIR", "src/../..", "link", sandbox.home):
        for command in (f"cd {folder} && ls", f"pushd {folder}", f"git -C {folder} status"):
            assert "full path" in bash(command), command
    assert "full path" in bash("cd") and "full path" in bash("(cd -P .. && ls)") and "full path" in bash("git -C src -C ../.. status")
    for command in ("cd src && ls", "cd .", f"cd {tree}", "cd -- src", "cd src && cd -", f"cd {tmp_path}/loose", "pushd src && popd", "git -C . status", "git -C src -C .. log", f"git -C {tmp_path}/loose status"):
        assert not bash(command), command
    assert not bash("cd ..", cwd=tree / "src") and bash("cd ..", cwd=tree)


def test_a_cd_counts_for_the_commands_after_it(tree, bash):
    (tree / "web/node_modules/.bin").mkdir(parents=True)
    (tree / "web/node_modules/.bin/vitest").touch()
    for command in ("cd web && npm test && cd ..", "cd web && npx vitest", "cd web && git -C .. status", "cd web && curl -o ../out.json https://x.com", "cd web && cd - && ls"):
        assert not bash(command), command
    for command in ("cd web && cd ../..", "cd web && cd .. && npx vitest", "cd web && git -C ../.. status", "cd web && curl -o ../../out.json https://x.com"):
        assert bash(command), command


def test_backticks_in_double_quotes_run_so_they_are_checked(tree, bash):
    for command in ('echo "no `git push` now"', f'{SCRIPT} stop --reason "cannot `git push` now"', 'echo "it\'s `npx cowsay`"', 'echo "a `ls` b `npm run deploy`"'):
        assert bash(command), command
    for command in ("echo 'no `git push` now'", 'echo "no \\`git push\\` now"', 'echo "here: `git log --oneline -1`"', f'{SCRIPT} stop --reason "on `date`"'):
        assert not bash(command), command


def test_code_in_a_heredoc_is_not_taken_for_a_program(tree, bash):
    for line in ('print(open("a.txt").read())', 'data = json.load(open("a.json"))', "http = 1", "task = publish(1)"):
        assert not bash(f"python3 - <<'EOF'\n{line}\nEOF"), line
    assert bash("open mailto:a@b.com") and bash("http x.com")


def test_a_comment_or_heredoc_does_not_repeat_a_cd(tree, bash):
    (tree / "src").mkdir()
    for command in ("cd .. && ls  # back to the root", "cd .. && python3 - <<'EOF'\nprint(1)\nEOF"):
        assert not bash(command, cwd=tree / "src"), command
    assert bash("cd .. && cd .. && ls  # too far", cwd=tree / "src")


# --- the way out -------------------------------------------------------------------


STOPS = [f"{SCRIPT} stop", f'{SCRIPT} stop --reason "done; the user is back"']


@pytest.mark.parametrize("more", ["> a.txt", "--reason `ls`", '--reason "$(ls)"', "<(ls)", ">(ls)", "&& ls", "; git push"])
def test_only_a_stop_on_its_own_skips_the_checks(tree, bash, more):
    assert "bypassPermissions" in bash(f"{SCRIPT} stop {more}", mode="bypassPermissions")


def test_the_way_out_is_for_the_user(tree, ask):
    assert "the user ends the run with `/firstwright:autopilot stop`" in ask("Read", mode="bypassPermissions")
    assert "the user ends the run with `/firstwright:autopilot stop`" in ask("Read", raw="{")


@pytest.mark.parametrize("mode", ["auto", "bypassPermissions"])
@pytest.mark.parametrize("command", STOPS)
def test_stop_is_always_allowed(tree, run, bash, command, mode):
    assert bash(command, mode=mode) == ""
    (run() / "run.json").write_text("{")
    assert bash(command, mode=mode) == ""


def test_the_mode_without_checks_refuses_everything_else(tree, ask, bash):
    for said in (ask("Read", mode="bypassPermissions"), bash(f"{SCRIPT} stop && git push", mode="bypassPermissions"), bash("ls", mode="bypassPermissions")):
        assert "bypassPermissions" in said and "/firstwright:autopilot stop" in said


def test_an_error_refuses_and_names_the_way_out(tree, run, ask, bash):
    (run() / "run.json").write_text("{broken")
    for said in (ask("Read"), bash("ls"), bash(f"{SCRIPT} stop; git push"), ask("Read", raw="{"), ask("Read", raw="[]")):
        assert "/firstwright:autopilot stop" in said
    (run(session="s1", packages=7))
    assert "/firstwright:autopilot stop" in bash("npm i lodash")


def test_a_whole_night_with_the_real_scripts(repo, run_script, tmp_path, monkeypatch):
    """Plan, check, start, a refusal and stop, each as its own process, in a real worktree."""
    for command in (("config", "user.name", "t"), ("config", "user.email", "t@t"), ("commit", "-q", "--allow-empty", "-m", "start")):
        subprocess.run(["git", "-C", str(repo), *command], check=True)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    ticket = {"ref": "a", "title": "t", "goal": "g", "proof": ["p"], "leave_alone": [], "answers": [], "may_change": [], "needs": []}
    later = time.strftime("%H:%M", time.localtime(time.time() + 7200))
    (tmp_path / "plan.json").write_text(json.dumps({"stop_at": later, "checks": ["git status"], "packages": [], "tickets": [ticket], "later": []}))

    def script(*args, cwd=repo):
        done = subprocess.run([sys.executable, str(SCRIPTS_DIR / "autopilot.py"), *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=False)
        return done.returncode, done.stdout + done.stderr

    def hook(tool, cwd, **tool_input):
        done = run_script("night_hook.py", {"session_id": "s1", "permission_mode": "auto", "cwd": str(cwd), "tool_name": tool, "tool_input": tool_input})
        assert (done.code, done.stderr) == (0, "")
        return done.stdout

    assert script("save", str(tmp_path / "plan.json"))[0] == 0 and script("check")[0] == 0
    night = json.loads(script("show", "--json")[1])["worktree"]["path"]
    code, said = script("start", cwd=night)
    assert code == 1 and "night hook" in said and said.count("error: ") == 1
    assert hook("Bash", night, command=f"{SCRIPT} start") == ""
    code, said = script("start", cwd=night)
    assert code == 0, said
    try:
        assert '"deny"' in hook("AskUserQuestion", night) and '"deny"' in hook("Write", night, file_path=str(repo / "a.txt"))
        assert hook("Write", night, file_path=f"{night}/a.txt") == ""
    finally:
        assert script("stop")[0] == 0
    assert '"deny"' in hook("AskUserQuestion", night)
    said = run_script("night_hook.py", {"hook_event_name": "UserPromptSubmit", "session_id": "s1", "cwd": str(night), "prompt": "good morning"})
    assert (said.code, said.stdout, said.stderr) == (0, "", "")
    assert hook("AskUserQuestion", night) == ""
