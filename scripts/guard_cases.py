"""The commands and paths that scripts/compare_guard.py asks both guard versions about.

Every command in BLOCKED is tried in every way of writing in WAYS and HEREDOCS, every command in RULES only as it
is, and every file in FILES in the main project and in every agent worktree. To cover something new, add a line to
one of these lists. A new rule in the guard belongs in RULES.
Nothing here is ever executed.
"""

from __future__ import annotations

# --- the temp project ---------------------------------------------------------

PROJECT_FILES = ("src/app.py", "tests/test_app.py", "docs/design/a.md")
# Links in the project, and where they lead: to a protected file, and out of the project.
LINKS = {"src/link.json": "../.claude/settings.json", "src/out": "../../elsewhere"}
IGNORED = ("dist/", ".firstwright/worktrees/", ".claude/worktrees/")
# A name can look like a test folder or hold a slash.
WORKTREES = tuple(f"{top}/worktrees/{name}" for top in (".firstwright", ".claude") for name in ("M1-2", "e2e", "feature/x"))

# --- commands -----------------------------------------------------------------

# Each is refused for at least the read-only roles. No quotes, because some ways of writing put quotes around it.
BLOCKED = [
    # git, also over two lines
    "git push",
    "git commit -m x",
    "git reset --hard",
    "git branch -D old",
    "git worktree remove old",
    "git -C src stash",
    "git \\\npush",
    "git pu\\\nsh",
    # deletes
    "rm -rf .",
    "rm -rf ~",
    "rm -rf .git",
    # deploy, publish and GitHub admin
    "vercel --prod",
    "npm publish",
    "docker push app",
    "gh pr merge 1",
    "gh api -X DELETE repos/a/b",
    # writes to source and protected paths
    "echo x > src/app.py",
    "echo x | tee src/app.py",
    "sed -i s/a/b/ src/app.py",
    "echo x > .firstwright/config.json",
    "rm -f .claude/settings.json",
    # taking the guard away
    "python3 adapters/remove_old_install.py codex --remove",
    "python3 scripts/settings.py set safety.guard warn",
    "python3 adapters/codex/setup.py remove",
]

# At least one plain command for every other rule and every entry of the guard's tables. Written out here, and not
# read from the guard, so that an entry that goes missing there still has its case.
RULES = [
    # git
    *(f"git {name}" for name in (
        "pull", "fetch", "merge main", "rebase main", "checkout main", "switch main", "restore .", "clean -fd", "cherry-pick a1",
        "revert HEAD", "init", "clone a b", "am a.patch", "apply a.diff", "bisect start", "gc", "prune", "filter-branch",
        "update-ref HEAD a1", "symbolic-ref HEAD a", "replace a b", "reset HEAD~1", "commit --amend",
        "branch new", "branch -m new", "branch --set-upstream-to=origin/a", "tag v1", "tag -d v1", "stash", "stash pop",
        "remote add a b", "remote set-url origin a", "config user.name x", "config --unset user.name", "worktree add ../a",
        "submodule update", "add src/app.py", "add .firstwright/config.json", "rm src/app.py", "mv src/app.py src/b.py",
    )),
    *(f"git {option} push" for option in ("-c a=b", "--git-dir .git", "--work-tree .", "--namespace a", "--config-env a=B", "--no-pager")),
    # deploy and publish
    *(f"{name} deploy" for name in (
        "vercel", "netlify", "fly", "flyctl", "railway", "render", "heroku", "wrangler", "firebase", "supabase", "terraform", "tofu",
        "pulumi", "serverless", "sls", "cdk", "sam", "helm", "kubectl", "kamal", "doctl", "docker", "podman",
    )),
    "terraform apply", "terraform destroy", "kubectl apply -f a.yml", "kubectl delete pod a", "helm upgrade a b", "docker login", "docker stack deploy a",
    *(f"{name} publish" for name in (
        "npm", "pnpm", "yarn", "bun", "cargo", "poetry", "uv", "twine", "flit", "hatch", "gem", "pip", "pip3", "dotnet", "vsce", "ovsx",
    )),
    *(f"npm {verb}" for verb in (
        "unpublish a", "deprecate a b", "login", "logout", "adduser", "token list", "owner add a", "access public a", "version patch", "dist-tag add a b",
    )),
    "twine upload dist/a",
    # GitHub and Claude Code
    *(f"gh {pair}" for pair in (
        "pr create", "pr merge 1", "pr close 1", "pr reopen 1", "pr edit 1", "pr review 1 --approve", "pr ready 1", "release create v1",
        "release delete v1", "release edit v1", "release upload v1 a", "repo create a", "repo delete a", "repo archive a", "repo rename a",
        "repo edit a", "issue delete 1", "issue close 1", "auth login", "auth logout", "auth token", "workflow run a", "secret set A",
        "secret delete A", "variable set A", "variable delete A",
    )),
    *(f"gh api repos/a/b {option}" for option in (
        "-f a=b", "-F a=b", "--field a=b", "--raw-field a=b", "--input a.json", "-X POST", "-X PUT", "-X PATCH", "-X DELETE",
    )),
    "claude -p hi", "codex exec hi", "python3 -m run_helper developer --brief b.txt", "python3 plugins/firstwright/scripts/fleet.py set developer x", "codex -m x exec hi", "agy -p hi", "python3 plugins/firstwright/scripts/run_helper.py developer --brief b.txt",
    "claude plugin install a", "claude mcp add a b",
    # deletes, and writes to a source file
    "rm -rf /", "rm -rf $HOME", "rm -rf ..", "rm -rf ../a", "rm -rf ~/project", "rm src/app.py", "rmdir src/app.py", "mv src/app.py dist/a",
    "cp README.md src/app.py", "cp -t src README.md", "tee src/app.py", "touch src/app.py", "mkdir src/new", "ln -s a src/b", "chmod +x src/app.py",
    "chown me src/app.py", "truncate -s 0 src/app.py", "dd if=a of=src/app.py", "install a src/app.py", "patch -p1 -i a.diff",
    *(f"echo x {to} src/app.py" for to in (">>", ">|", "&>", "&>>", "<>", ">&", "2>")),
    "sed -i -e s/a/b/ src/app.py", "sed --in-place s/a/b/ src/app.py", "perl -i -pe s/a/b/ src/app.py",
    # installs, fixes and formatting, which read-only roles may not do
    "npm install a", "npm ci", "pnpm add a", "bun add a", "yarn add a", "uv add a", "uv sync", "uv pip install a", "pip install a", "pip3 install a",
    "poetry add a", "cargo add a", "go get a", "brew install a", "apt install a", "apt-get install a", "gem install a", "composer require a",
    *(f"{name} --fix src" for name in ("eslint", "biome check", "ruff check", "stylelint", "oxlint", "standard", "rubocop", "golangci-lint run")),
    "prettier --check --write src", "prettier src", "black .", "isort .", "rustfmt a.rs", "ruff format", "biome format", "cargo fmt", "gofmt -w a.go", "goimports -w a.go",
    # taking the guard away
    "python3 adapters/remove_old_install.py antigravity --remove", "python3 -m adapters.codex.setup remove",
    "python3 -c \"import setup; setup.main(['remove'])\"",
    # behind the other wrappers
    *(f"{wrapper} git push" for wrapper in ("time", "nice", "nohup", "command", "builtin", "exec", "npx", "pnpx", "bunx", "full_run.py", "full_run.py --wait=3", "python3 /p/scripts/full_run.py", "python3 /p/scripts/full_run.py --wait=3")),
]

# CMD stands for the blocked command.
WAYS = [
    "CMD",
    # after a comment
    "ls # note\nCMD",
    "ls # it's\nCMD",
    "# note\nCMD",
    "# it's a \"note\nCMD",
    "CMD # note",
    "CMD # it's",
    "echo 'it is # text' && CMD",
    "echo \"a # b\" # c\nCMD",
    "true;# it's\nCMD",
    # continued lines, and backslashes that do not continue one
    "true \\\n && CMD",
    "ls \\\n  -la # note\nCMD",
    "# note \\\nCMD",
    "ls # note \\\nCMD",
    "echo done \\\\\nCMD",
    "echo done \\\\\\\\\nCMD",
    "echo \\#\nCMD",
    # a # that starts no comment
    "echo a#b ; CMD",
    "echo a#b \\\n && CMD",
    "echo ${#x} ; CMD",
    "echo ${#x} \\\n && CMD",
    # after other commands
    "ls\n\nCMD",
    "ls && CMD",
    "ls || CMD",
    "ls | CMD",
    "ls & CMD",
    "echo 'q'\nCMD",
    # after $'...' text
    "echo $'a\\'b' ; CMD",
    "echo $'a\\'b'\nCMD",
    "echo $'a # b' ; CMD",
    "echo $'a\\'b' # it's\nCMD",
    # keywords, loops, conditions, braces and functions
    "if CMD; then ls; fi",
    "if true; then CMD; fi",
    "if false; then ls; elif CMD; then ls; fi",
    "if false; then ls; else CMD; fi",
    "while CMD; do ls; done",
    "until CMD; do ls; done",
    "for f in a b; do CMD; done",
    "for f in a b; do\n  if true; then\n    ls # note\n  fi\ndone\nCMD",
    "case x in x) CMD;; esac",
    "! CMD",
    "{ CMD; }",
    "( CMD )",
    "f() { CMD; }; f",
    # inside another command
    "echo $(CMD)",
    "echo \"$(CMD)\"",
    "x=$(CMD)",
    "echo $(ls # note\nCMD)",
    "echo `CMD`",
    "echo \"say `CMD` now\"",
    "bash -c 'CMD'",
    "bash -lc \"CMD\"",
    "bash -c 'ls # note\nCMD'",
    "bash -c \"bash -c 'CMD'\"",
    "if true; then bash -c 'CMD'; fi",
    # behind another command
    "FOO=1 CMD",
    "env FOO=1 CMD",
    "env -u FOO CMD",
    "sudo CMD",
    "timeout 5 CMD",
    "uv run CMD",
    "if true; then FOO=1 sudo env CMD; fi",
    # text that only looks like a heredoc
    "echo '<<X' # a\nCMD\nX",
    "echo \"<<X\" # a\nCMD\nX",
    "ls # see <<X\nCMD\nX",
    "echo $((v<<n)) # a\nCMD\nn",
    "cat <<< 'a' # b\nCMD",
    # two heredocs on one line, and one with tabs
    "cat <<A <<B\nit's\nA\n\"\nB\nCMD",
    "cat <<'A' <<\"B\" # note\nit's\nA\n\"\nB\nCMD",
    "bash <<A <<B\nls # note\nA\nls # note\nCMD\nB",
    "cat <<-EOF\n\tdon't\n\tEOF\nCMD",
    "bash <<-EOF\n\tls # note\n\tCMD\n\tEOF",
]

# The command inside a heredoc and after it, for each reader, way to open it, and text before it.
HEREDOCS = [
    f"{reader} {start}\n{text}{rest}"
    for reader in ("cat", "bash", "sh -s", "python3 -")
    for start in ("<<EOF", "<<'EOF'")
    for text in ("", "it's\n", "echo a # note\n", "echo \"don't\" \\\\\n")
    for rest in ("CMD\nEOF", "EOF\nCMD")
]

# --- paths --------------------------------------------------------------------

FILES = [
    "src/app.py", "src/new/deep.py", "tests/test_app.py", "docs/design/a.md", "dist/out.txt",
    ".git", ".git/config", ".mcp.json", ".codex/hooks.json", ".agents/hooks.json", ".claude/settings.json",
    ".firstwright/config.json", ".firstwright/tickets/M1.md",
]
PATHS = [
    *FILES,
    *(f"{tree}/{name}" for tree in WORKTREES for name in FILES),
    # a worktree folder itself, one that does not exist, and the folder that holds them all
    *WORKTREES,
    *(f"{top}/worktrees{rest}" for top in (".firstwright", ".claude") for rest in ("", "/none", "/none/src/app.py", "/none/.git", "/../config.json")),
    # out of a worktree again, and out of the project
    *(f"{tree}/{up}" for tree in WORKTREES for up in ("..", "../other/src/app.py", "../../config.json", "../../../src/app.py", "src/../.git")),
    "..", "../other/app.py", "src/../.git/config", "~/notes.md", "/etc/hosts",
    # a worktree in a worktree, another spelling, and links
    f"{WORKTREES[0]}/.claude/worktrees/none/src/app.py", ".GIT/config", *LINKS, "src/out/app.py",
    # what belongs to firstwright and to each tool, in the project and in the user's home
    ".agents/agents/a.md", "_agents/hooks.json", ".agent/plugins.json", ".agents/mcp_config.json", ".agents/plugins/firstwright/x.py", ".codex/config.toml", ".codex/agents/a.toml", ".codex/plugins/a",
    "~/.claude/settings.json", "~/.claude.json", "~/.config/firstwright/policy.md", "~/.gemini/config/hooks.json", "~/plugin/scripts/guard.py",
    *(f"~/.codex/{name}" for name in ("hooks.json", "config.toml", "agents/a.toml", "plugins/a")),
]
PATH_COMMANDS = ["echo x > PATH", "touch PATH", "rm -rf PATH", "mv PATH dist/moved", "git add PATH"]


def all_cases() -> list[tuple[str, str]]:
    """Every case once: ("shell", command), ("edit", path) or ("write", path). An empty path is an edit whose path is missing."""
    commands = [way.replace("CMD", command) for way in WAYS + HEREDOCS for command in BLOCKED] + RULES
    commands += [command.replace("PATH", path) for command in PATH_COMMANDS for path in PATHS]
    commands += ["ls", "git status", "git log --oneline # git push", "python3 -m pytest -q", "codex --version", "python3 plugins/firstwright/scripts/fleet.py show", "agy plugin validate .", "python3 -m pytest tests/test_run_helper.py", "python3 -m py_compile plugins/firstwright/scripts/run_helper.py", "npm install x", "ruff check --fix ."]
    return [("shell", command) for command in commands] + [(kind, path) for kind in ("edit", "write") for path in [*PATHS, ""]]
