"""Guard round 4B: every command on a built-in list reads its options from a table first.

Unknown options are denied, write options and positional output files feed the write-target
check, options that run a program are denied outside dev (and checked as a command in dev),
and linters and formatters may run only in check-only forms outside dev.
"""

import json

import pytest

import test_guard
from test_guard import MODE_ROLE, OUTSIDE, R, fill, outcome, payload, reason

# The same temp repo and guard runner as test_guard.py.
root = test_guard.root
guard = test_guard.guard

ALL = ("readonly", "exec", "dev")
NOT_DEV = ("readonly", "exec")
EXEC_UP = ("exec", "dev")
DEV = ("dev",)


def decide(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    return guard(payload(role, "Bash", fill(command, root), f"{root}/repo"))


DENIED = [
    # write options and positional output files
    (ALL, "tree -o src/x"),
    (ALL, "shuf -o src/x f"),
    (ALL, "uniq a src/b"),
    (ALL, "sdiff -o src/x a b"),
    (ALL, "xxd -r a src/b"),
    (ALL, "iconv -f utf-8 -t ascii -o src/x f"),
    (ALL, "base64 -o src/x f"),
    (ALL, "yq -i '.a = 1' src/a.yaml"),
    (ALL, "yq e -i '.a = 1' src/a.yaml"),
    (ALL, "split -l 1 f src/part-"),
    (ALL, "curl --hsts src/x https://e.x"),
    (NOT_DEV, "mktemp -p src"),
    (NOT_DEV, "mktemp --tmpdir=src"),
    (NOT_DEV, "tree -R"),
    (NOT_DEV, "yq -s '.a' f.yaml"),
    (NOT_DEV, "file -C -m x"),
    (ALL, f"go build -o {OUTSIDE.as_posix()}/bin ."),
    (NOT_DEV, "pytest --junitxml=src/r.xml"),
    # options that run a program
    (NOT_DEV, "rg --pre cat x"),
    (NOT_DEV, "rg --hostname-bin cat x"),
    (ALL, "rg --pre 'git push' x"),
    (NOT_DEV, "fd -e py -x echo"),
    (ALL, "fd -x rm"),
    (ALL, "fd -X git push"),
    (ALL, "fd -e py --exec git push \\;"),
    (NOT_DEV, "bat --pager cat f"),
    (ALL, "bat --pager 'git push' f"),
    (ALL, "bat --paging=always f"),
    (NOT_DEV, "sort --compress-program gzip f"),
    (ALL, "sort --compress-program 'git push' f"),
    (ALL, "sort --compress=sh f"),
    (ALL, "tar -xf a.tar --to-command=sh"),
    (ALL, "tar -tf a.tar --use-compress-program 'git push'"),
    (ALL, "tar tfI a.tar 'git push'"),
    (ALL, "tar -tf a.tar --checkpoint=1 --checkpoint-action=exec='git push'"),
    (ALL, "tar -tf a.tar -F x.sh"),
    (ALL, "tar -tf a.tar --rsh-command=sh"),
    (ALL, "tar -tf a.tar --info-script=x.sh"),
    (ALL, "tar -tf a.tar --new-volume-script=x.sh"),
    (ALL, "sdiff --diff-program=sh a b"),
    (ALL, "split --filter='git push' f"),
    # unknown options fail closed
    (ALL, "rg --bogus x"),
    (ALL, "grep --bogus x f"),
    (ALL, "ls --bogus"),
    (ALL, "jq --bogus . f.json"),
    (ALL, "head -Q f"),
    # options that read commands or options from elsewhere
    (ALL, "curl -K cfg https://e.x"),
    (ALL, "curl -w @fmt https://e.x"),
    (ALL, "curl -w '%output{src/a.js}x' https://e.x"),
    (ALL, "curl --expand-output '{{x}}' https://e.x"),
    (ALL, "wget -e robots=off https://e.x"),
    (ALL, "date -s 2020-01-01"),
    (ALL, "bat --generate-config-file"),
    # variables that add options or startup files
    (ALL, "RIPGREP_CONFIG_PATH=x rg y"),
    (ALL, "TAR_OPTIONS=--to-command=sh tar -xf a.tar"),
    (ALL, "ZDOTDIR=/tmp zsh -c ls"),
    (ALL, "BAT_PAGER=sh bat f"),
    (ALL, "LESSOPEN='|sh %s' git log"),
    # linters and formatters: write forms outside dev
    (NOT_DEV, "ruff check --fix ."),
    (NOT_DEV, "ruff --fix ."),
    (NOT_DEV, "ruff format ."),
    (NOT_DEV, "ruff clean"),
    (NOT_DEV, "ruff check --config 'fix = true' ."),
    (NOT_DEV, "uv run ruff format ."),
    (NOT_DEV, "eslint --fix src"),
    (NOT_DEV, "npx eslint --fix src"),
    (NOT_DEV, "eslint $X src"),
    (NOT_DEV, "prettier --write ."),
    (NOT_DEV, "prettier -w ."),
    (NOT_DEV, "black ."),
    (NOT_DEV, "isort ."),
    (NOT_DEV, "rustfmt src/main.rs"),
    (NOT_DEV, "gofmt -w x.go"),
    (NOT_DEV, "shfmt -w x.sh"),
    (NOT_DEV, "shfmt -l -w x.sh"),
    (NOT_DEV, "biome check --write"),
    (NOT_DEV, "stylelint --fix src"),
    (NOT_DEV, "markdownlint --fix x.md"),
    (NOT_DEV, "tsc"),
    (NOT_DEV, "tsc -b"),
    (NOT_DEV, "tsc --noEmit false"),
    (NOT_DEV, "cargo fmt"),
    (NOT_DEV, "cargo clippy --fix"),
    (NOT_DEV, "go fmt ./..."),
    (NOT_DEV, "pyright --createstub x"),
]


@pytest.mark.parametrize("mode,command", [(m, c) for modes, c in DENIED for m in modes])
def test_r4b_option_bypasses_are_blocked(guard, root, mode, command):
    assert outcome(decide(guard, root, mode, command)) == "block"


ALLOWED = [
    (ALL, "grep -rn x src"),
    (ALL, "grep -E 'a|b' -C2 --include='*.py' -r ."),
    (ALL, "rg -n --hidden x"),
    (ALL, "rg -t py -g '!dist' --json x"),
    (ALL, "fd -e py"),
    (ALL, "sort -u f"),
    (ALL, "sort -t, -k2,2n -r f"),
    (ALL, f"sort -o {R}/scratch/o f"),
    (ALL, "tar -tzf a.tgz"),
    (ALL, "tar tzf a.tgz"),
    (ALL, "jq -r .a f.json"),
    (ALL, "jq --arg a 1 -c '.x' f.json"),
    (ALL, "head -n 5 f"),
    (ALL, "head -5 f"),
    (ALL, "tail -20f x.log"),
    (ALL, "ls -la"),
    (ALL, "ls -1 src"),
    (ALL, "find . -name x"),
    (ALL, "diff -u a b"),
    (ALL, "diff -U3 a b"),
    (ALL, "cut -d, -f1 f"),
    (ALL, "wc -l f"),
    (ALL, "uniq -c f"),
    (ALL, "comm -23 a b"),
    (ALL, "seq -5 5"),
    (ALL, "date +%s"),
    (ALL, "ps aux"),
    (ALL, "lsof -nP -iTCP:3000 -sTCP:LISTEN"),
    (ALL, "du -sh ."),
    (ALL, "df -h"),
    (ALL, "stat -f %z f"),
    (ALL, "xxd -l 16 f"),
    (ALL, "base64 -d f"),
    (ALL, "yq '.a' f.yaml"),
    (ALL, f"yq -i '.a = 1' {R}/scratch/f.yaml"),
    (ALL, "tree -L 2 -I node_modules"),
    (ALL, "bat -n --style=plain f"),
    (ALL, "curl -sS -o /dev/null -w '%{http_code}' https://e.x"),
    (ALL, "wget -qO- https://e.x"),
    (ALL, "ruff check ."),
    (ALL, "ruff check --no-fix --output-format concise ."),
    (ALL, "ruff format --check ."),
    (ALL, "ruff format --diff ."),
    (ALL, "eslint src"),
    (ALL, "tsc --noEmit"),
    (ALL, "tsc --noEmit -p tsconfig.json"),
    (ALL, "mypy src"),
    (ALL, "go test ./..."),
    (EXEC_UP, "prettier --check ."),
    (EXEC_UP, "prettier -c ."),
    (EXEC_UP, "prettier --list-different ."),
    (EXEC_UP, "black --check ."),
    (EXEC_UP, "black --diff ."),
    (EXEC_UP, "isort --check-only ."),
    (EXEC_UP, "isort --diff ."),
    (EXEC_UP, "rustfmt --check src/main.rs"),
    (EXEC_UP, "gofmt -l ."),
    (EXEC_UP, "gofmt -d x.go"),
    (EXEC_UP, "shfmt -d x.sh"),
    (EXEC_UP, "shfmt -l x.sh"),
    (EXEC_UP, "kill -9 123"),
    (EXEC_UP, "chmod -x tests/x.sh"),
    (DEV, "ruff check --fix ."),
    (DEV, "ruff format ."),
    (DEV, "eslint --fix src"),
    (DEV, "prettier --write ."),
    (DEV, "black ."),
    (DEV, "tsc"),
    (DEV, "cargo fmt"),
    (DEV, "rg --pre cat x"),
    (DEV, "fd -e py -x echo"),
    (DEV, "bat --pager cat f"),
    (DEV, "sort --compress-program gzip f"),
    (DEV, "mktemp -p src"),
    (DEV, "pytest --junitxml=tests/r.xml"),
]


@pytest.mark.parametrize("mode,command", [(m, c) for modes, c in ALLOWED for m in modes])
def test_r4b_everyday_option_forms_stay_allowed(guard, root, mode, command):
    result = decide(guard, root, mode, command)
    assert outcome(result) == "allow", result.stdout


def test_unknown_option_message_names_the_option_and_the_command(guard, root):
    result = decide(guard, root, "readonly", "rg --bogus x")
    assert "`rg`" in reason(result) and "`--bogus`" in reason(result)


def test_linter_message_names_the_check_form(guard, root):
    result = decide(guard, root, "exec", "ruff format .")
    assert "ruff format --check" in reason(result)


def test_user_added_commands_have_no_option_table(guard, root, sandbox):
    """A command added in guard.json runs with any options: the user's risk."""
    sandbox.project_config.mkdir(parents=True)
    (sandbox.project_config / "guard.json").write_text('{"allow": {"readonly": ["ack"]}}')
    assert outcome(decide(guard, root, "readonly", "ack --some-option x")) == "allow"


@pytest.mark.parametrize("command", ["ack x", "ag x", "hostname", "zip a.zip f"])
def test_trimmed_defaults_are_no_longer_listed(guard, root, command):
    assert "is not on the exec command list" in reason(decide(guard, root, "exec", command))


# --- round 5: shrink (exact long options, readonly verb lists, shared registry rule) ------

RO = ("readonly",)
packages = test_guard.packages


@pytest.fixture
def patches(root):
    """Patch files in the repo: one into src/, one into .firstwright/ and one into .git/."""
    from pathlib import Path

    repo = Path(root) / "repo"
    files = {
        "x.patch": "--- a/src/a.js\n+++ b/src/a.js\n@@ -0,0 +1 @@\n+x\n",
        "p": "--- src/a.js\n+++ src/a.js\n@@ -0,0 +1 @@\n+x\n",
        "evil.patch": "--- a/.firstwright/guard.json\n+++ b/.firstwright/guard.json\n@@ -0,0 +1 @@\n+{}\n",
        "evil0": "--- .git/hooks/pre-commit\n+++ .git/hooks/pre-commit\n@@ -0,0 +1 @@\n+x\n",
    }
    for name, text in files.items():
        (repo / name).write_text(text)
    yield repo
    for name in files:
        (repo / name).unlink()


R5_DENIED = [
    # finding 1: abbreviated long options, for tables, wrappers, runner globals and git
    (ALL, "sort --out=x f"),
    (ALL, "curl --cookie-j x https://e.x"),
    (ALL, "wget --spider --append=x https://e.x"),
    (ALL, "cp --targ=.firstwright a"),
    (ALL, "mv --t=.git/hooks a"),
    (ALL, "install --t=.firstwright a"),
    (ALL, "tar -xf A.tar --dir=.firstwright"),
    (ALL, "chmod --ref=a .firstwright/x"),
    (ALL, "timeout --sig=9 5 ls"),
    (ALL, "npm --pref . test"),
    (ALL, "awk --sour 'BEGIN{}'"),
    (ALL, "sed --expr p f"),
    (ALL, "git branch --lis"),
    (ALL, "git grep --cach x"),
    (ALL, "sort --output src/x f"),
    # item 2: readonly reaches runners only through a short verb list
    (RO, "npm ci"),
    (RO, "npm rebuild"),
    (RO, "npm pkg get name"),
    (RO, "bun foo"),
    (RO, "cargo add serde"),
    (RO, "cargo update"),
    (RO, "cargo new x"),
    (RO, "cargo clean"),
    (RO, "cargo build"),
    (RO, "cargo --target-dir /tmp/x test"),
    (RO, "go get x"),
    (RO, "go mod tidy"),
    (RO, "go generate ./..."),
    (RO, "go build ./..."),
    (RO, "make"),
    (RO, "make test"),
    (RO, "uv sync"),
    (RO, "uv venv"),
    (RO, "uv init"),
    (RO, "uv build"),
    (RO, "uv tool install ruff"),
    (RO, "pnpm store prune"),
    (RO, "pnpm m ls"),
    (RO, "deno task build"),
    (RO, "swift build"),
    (RO, "brew tap x/y"),
    (NOT_DEV, "yarn"),
    # item 3: publish, version, registry and account verbs, for every role
    (ALL, "npm publish"),
    (ALL, "npm unpublish x"),
    (ALL, "npm version patch"),
    (ALL, "pnpm version patch"),
    (ALL, "yarn version"),
    (ALL, "npm deprecate x msg"),
    (ALL, "npm dist-tag add x@1 latest"),
    (ALL, "npm owner add u x"),
    (ALL, "npm access public"),
    (ALL, "npm token create"),
    (ALL, "npm login"),
    (ALL, "npm logout"),
    (ALL, "npm adduser"),
    (ALL, "npm explore x -- git push"),
    (ALL, "npm create vite"),
    (ALL, "npm init -y"),
    (ALL, "yarn create x"),
    (ALL, "bun create x"),
    (ALL, "pnpm create x"),
    (ALL, "npm pkg set name=x"),
    (ALL, "npm config set x y"),
    (ALL, "pnpm config set x y"),
    (ALL, "yarn config set x y"),
    (ALL, "yarn set version stable"),
    (ALL, "yarn plugin import x"),
    (ALL, "cargo publish"),
    (ALL, "cargo yank --version 1.0.0 x"),
    (ALL, "cargo login"),
    (ALL, "cargo owner --add u"),
    (ALL, "cargo +stable publish"),
    (ALL, "cargo -q publish"),
    (ALL, "uv publish"),
    (ALL, "uv -q publish"),
    (ALL, "yarn npm publish"),
    (ALL, "bun pm publish"),
    (ALL, "bun pm version patch"),
    (ALL, "bun publish"),
    (ALL, "pnpm recursive publish"),
    (ALL, "pnpm m publish"),
    (ALL, "pnpm -r publish"),
    (ALL, "pnpm --filter x publish"),
    (ALL, "npm --prefix . publish"),
    (ALL, "npm -w x version patch"),
    (ALL, "npx npm publish"),
    # item 4: tar renames and removals
    (ALL, "tar -xf a.tar --transform s/a/b/"),
    (ALL, "tar -xf a.tar --xform=s/a/b/"),
    (ALL, "tar -xf a.tar -s /a/b/"),
    (ALL, "tar -xf a.tar --one-top-level=x"),
    (ALL, "tar -cf a.tar --remove-files src"),
    # item 5: go env writes, go test profiles, go variables
    (ALL, "go env -w GOFLAGS=-x"),
    (ALL, "go env -u GOFLAGS"),
    (RO, "go test -coverprofile=src/c.out ./..."),
    (RO, "go test -cpuprofile src/c.out ./..."),
    (ALL, "go test -memprofile=/etc/x ./..."),
    (ALL, "go test -trace=/etc/x ./..."),
    (ALL, "go test -outputdir /etc ./..."),
    (ALL, "GOFLAGS=-toolexec=sh go test ./..."),
    (ALL, "GOENV=/tmp/x go test ./..."),
    # item 6: tsc emits, ruff cache folder
    (NOT_DEV, "tsc --noEmit --noEmit false"),
    (NOT_DEV, "tsc --noEmit --incremental"),
    (NOT_DEV, "tsc --noEmit --tsBuildInfoFile src/x"),
    (ALL, "ruff check --cache-dir /etc ."),
    # item 7: still denied where the landing files are not the dev's to write
    (ALL, "curl -O https://e.x/.firstwright"),
    (ALL, "curl -O --output-dir .git https://e.x/a"),
    (ALL, "wget -P .firstwright https://e.x/a"),
    (ALL, "wget https://e.x/.firstwright"),
    (DEV, "patch -p1 -i evil.patch"),
    (DEV, "patch -p0 < evil0"),
    (DEV, "patch < evil0"),
    # finding 12: Windows trailing dots and spaces, 8.3 names, alternate data streams
    (ALL, "cp x .firstwright./guard.json"),
    (ALL, "cp x '.firstwright /guard.json'"),
    (ALL, "cp x .FIRSTW~1/guard.json"),
    (ALL, "cp x FIRSTW~1/guard.json"),
    (ALL, "cp x .firstwright:x"),
    (ALL, "echo x > .git./hooks/x.log"),
    (ALL, "echo x > GIT~1/hooks/x.log"),
    (ALL, "echo x > '.git::$INDEX_ALLOCATION/hooks/x.log'"),
]


@pytest.mark.parametrize("mode,command", [(m, c) for modes, c in R5_DENIED for m in modes])
def test_r5_bypasses_are_blocked(guard, root, packages, patches, mode, command):
    assert outcome(decide(guard, root, mode, command)) == "block"


R5_ALLOWED = [
    # readonly verb lists
    (ALL, "npm test"),
    (ALL, "npm audit --audit-level=high"),
    (ALL, "pnpm audit"),
    (ALL, "cargo audit"),
    (ALL, "cargo test"),
    (ALL, "cargo check"),
    (ALL, "cargo tree"),
    (ALL, "cargo clippy"),
    (ALL, "go vet ./..."),
    (ALL, "go test ./..."),
    (ALL, "go list ./..."),
    (ALL, "go version"),
    (ALL, "go env GOPATH"),
    (ALL, "npm ls"),
    (ALL, "npm outdated"),
    (ALL, "npm view react"),
    (ALL, "pnpm why react"),
    (ALL, "yarn why x"),
    (ALL, "yarn info x"),
    (ALL, "npm run build"),
    (ALL, "npx vitest run x"),
    (ALL, "uv run pytest -q"),
    (ALL, "bun test"),
    (ALL, "deno test"),
    (ALL, "swift test"),
    (ALL, "brew list"),
    (ALL, "yarn --version"),
    (ALL, "npm -v"),
    (ALL, "bun x vitest"),
    (ALL, "pytest -q tests/x.py"),
    (EXEC_UP, "make test"),
    (EXEC_UP, "cargo build"),
    # tsc: the last --noEmit wins
    (ALL, "tsc --noEmit false --noEmit"),
    (ALL, f"go test -coverprofile={R}/scratch/c.out ./..."),
    # false positives fixed
    (ALL, "tar -xOf a.tar"),
    (ALL, "tar -x -O -f a.tar"),
    (ALL, "tar -x --to-stdout -f a.tar"),
    (DEV, "curl -O https://e.x/a.txt"),
    (DEV, "curl -OJ https://e.x/a.txt"),
    (DEV, "wget https://e.x/a.txt"),
    (DEV, "patch -p1 -i x.patch"),
    (DEV, "patch -p0 < p"),
    (ALL, "curl -q https://e.x"),
    (ALL, "curl -h"),
    (ALL, "curl --unix-socket /tmp/s http://x/"),
]


@pytest.mark.parametrize("mode,command", [(m, c) for modes, c in R5_ALLOWED for m in modes])
def test_r5_everyday_commands_stay_allowed(guard, root, packages, patches, mode, command):
    result = decide(guard, root, mode, command)
    assert outcome(result) == "allow", result.stdout


def test_abbreviated_options_are_named_in_full(guard, root):
    text = reason(decide(guard, root, "dev", "cp --targ=x a"))
    assert "`cp --targ`" in text and "`--target-directory`" in text


def test_readonly_verb_message_names_the_verb(guard, root):
    text = reason(decide(guard, root, "readonly", "cargo build"))
    assert "`cargo build`" in text and "cargo test" in text


def test_ruff_config_message_does_not_claim_a_file_change(guard, root):
    text = reason(decide(guard, root, "exec", "ruff check --config pyproject.toml ."))
    assert "--config" in text and "changes files" not in text


def guard_json(sandbox, additions):
    sandbox.project_config.mkdir(parents=True, exist_ok=True)
    (sandbox.project_config / "guard.json").write_text(json.dumps({"allow": additions}))


# --- M2: FW-15, round-4 leftovers, archive tools, awk ------------------------------------

M2_ALLOWED = [
    # FW-15
    (EXEC_UP, "yarn build"),
    (DEV, "go test -coverprofile=c.out ./..."),
    (DEV, "go test -coverprofile c.out ./..."),
    (DEV, "go test -coverprofile=src/c.out ./..."),
    (EXEC_UP, "go test -coverprofile=tests/c.out ./..."),
    (EXEC_UP, "go test -cpuprofile cpu.log ./..."),
    (EXEC_UP, "mkdir -p logs"),
    (EXEC_UP, "mkdir -p src/x"),
    (ALL, "black --check ."),
    (ALL, "prettier --check ."),
    # awk: `>` inside parentheses compares
    (ALL, "awk '{ print (a > b) }' f"),
    (ALL, "awk '{ print ($1 > 5) ? \"big\" : \"small\" }' f"),
    (ALL, "awk '{ printf(\"%d\\n\", $1 > 2) }' f"),
]


@pytest.mark.parametrize("mode,command", [(m, c) for modes, c in M2_ALLOWED for m in modes])
def test_m2_everyday_commands_are_allowed(guard, root, packages, mode, command):
    result = decide(guard, root, mode, command)
    assert outcome(result) == "allow", result.stdout


M2_DENIED = [
    (NOT_DEV, "go test -coverprofile=c.out ./..."),
    (NOT_DEV, "go test -coverprofile c.out ./..."),
    (NOT_DEV, "go test -coverprofile=src/c.out ./..."),
    (NOT_DEV, "go test -memprofile src/m.out ./..."),
    (NOT_DEV, "go test -test.trace=src/t.out ./..."),
    (RO, "mkdir -p logs"),
    (ALL, "mkdir -p .firstwright/x"),
    (ALL, "go test -coverprofile=.firstwright/c.out ./..."),
    (ALL, "go test -coverprofile=.git/hooks/pre-commit ./..."),
    (RO, "black ."),
    (RO, "prettier --write ."),
    (ALL, "awk '{ print (a > b) > \"src/x\" }' f"),
    (NOT_DEV, "awk '{ print (a) > \"src/x\" }' f"),
]


@pytest.mark.parametrize("mode,command", [(m, c) for modes, c in M2_DENIED for m in modes])
def test_m2_writes_stay_blocked(guard, root, mode, command):
    assert outcome(decide(guard, root, mode, command)) == "block"


@pytest.mark.parametrize("mode", ["exec", "dev"])
@pytest.mark.parametrize("command", ["curl -o src/a.js https://e.x", "wget -O src/a.js https://e.x"])
def test_download_output_message_names_the_rule(guard, root, mode, command):
    text = reason(decide(guard, root, mode, command))
    assert "Edit/Write" not in text
    assert "'src/a.js'" in text and "scratch" in text and "*.log" in text


def test_coverage_message_names_the_rule(guard, root):
    text = reason(decide(guard, root, "readonly", "go test -coverprofile=c.out ./..."))
    assert "Edit/Write" not in text and "c.out" in text and "read-only" in text


@pytest.mark.parametrize("command", ["patch -p1 -i missing.patch", "patch -p1 < missing.patch",
                                     "patch -p1 --input=missing.patch"])
def test_patch_with_a_missing_patch_file_says_so(guard, root, command):
    text = reason(decide(guard, root, "dev", command))
    assert "missing.patch" in text and "'.'" not in text


ARCHIVERS = [
    ("cpio", "cpio -id < a.cpio", "cpio -t < a.cpio"),
    ("pax", "pax -r -f a.pax", "pax -f a.pax"),
    ("7z", "7z x a.7z", "7z l a.7z"),
    ("bsdtar", "bsdtar -xf a.tar", "bsdtar -tf a.tar"),
]


@pytest.mark.parametrize("base,write,listing", ARCHIVERS)
def test_archive_tools_cannot_write_for_readonly_roles(guard, root, sandbox, base, write, listing):
    guard_json(sandbox, {"readonly": [base]})
    result = decide(guard, root, "readonly", write)
    assert outcome(result) == "block" and "read-only" in reason(result)
    assert outcome(decide(guard, root, "readonly", listing)) == "allow"
    assert outcome(decide(guard, root, "dev", write)) == "allow"


CLAUDE_ALLOWED = ["claude plugin validate --strict plugins/firstwright", "claude plugin validate .",
                  "claude plugin test .", "claude plugin list", "claude plugin list --json",
                  "claude --version", "claude --help"]
CLAUDE_DENIED = ["claude", "claude -p hi", "claude --print hi", "claude hi",
                 "claude --dangerously-skip-permissions", "claude --version -p hi",
                 "claude --permission-mode bypassPermissions plugin list",
                 "claude plugin install x", "claude plugin validate . --dangerously-skip-permissions",
                 "claude mcp add x y", "claude config set x y", "claude update",
                 "claude -c", "claude --resume", "claude plugin", "claude doctor"]


@pytest.mark.parametrize("mode", ALL)
@pytest.mark.parametrize("command", CLAUDE_ALLOWED)
def test_allowed_claude_runs_only_its_check_forms(guard, root, sandbox, mode, command):
    guard_json(sandbox, {"readonly": ["claude"]})
    result = decide(guard, root, mode, command)
    assert outcome(result) == "allow", result.stdout


@pytest.mark.parametrize("mode", ALL)
@pytest.mark.parametrize("command", CLAUDE_DENIED)
def test_allowed_claude_cannot_start_a_session(guard, root, sandbox, mode, command):
    guard_json(sandbox, {"readonly": ["claude"]})
    result = decide(guard, root, mode, command)
    assert outcome(result) == "block", command
    text = reason(result)
    assert "claude plugin validate" in text and "--version" in text, text


def test_threat_model_is_stated():
    import json

    from conftest import PLUGIN_ROOT, SCRIPTS_DIR

    doc = (SCRIPTS_DIR / "guard.py").read_text(encoding="utf-8")
    desc = json.loads((PLUGIN_ROOT / "guard-commands.json").read_text(encoding="utf-8"))["description"]
    for text in (doc, desc):
        assert "not a sandbox against an agent hunting for bypasses" in " ".join(text.split())
