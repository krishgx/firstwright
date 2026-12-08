"""Guard (PreToolUse): the 108 cases ported from the old test_guard.sh, then the plugin behaviour.

Cases changed by the 2026-12-06 hardening (each encoded a bypass):
- test_session_scratchpads_count_as_scratch_outside_temp: the `claude-<uid>/.../<session>/scratchpad`
  and `claude/s/<12 digits>/scratchpad` look-alikes outside the temp folder now block (they let a
  role write anywhere by naming a folder `claude`); the case in the real temp folder still allows.
- tests/test_scaffold.py::test_scratch_detection: `/anywhere/claude-501/.../scratchpad` is no
  longer scratch, for the same reason.
- tests/test_fwlib_scratch.py::test_session_scratchpad_layouts: passes explicit scratch roots,
  since a scratchpad now counts only directly inside one.
None of the 108 ported cases changed.

Cases changed by fix round 2 (part A1), because git -C/--git-dir/--work-tree may now point only
inside the current work tree (a folder outside it can carry its own `.git/config` that runs
programs, such as core.fsmonitor):
- ported `allow dev git -C ../x status` and `allow readonly git -C ../x worktree list` now block;
- GIT_READ_ALLOWED `git -C ../x status` moved to A1_DENIED, replaced by `git -C tests status`.

Cases changed by fix round 2 (part A2):
- the `root` fixture repo is a real `git init` repo with a .gitignore (dist/, build/,
  node_modules/, .pytest_cache/), so "git-ignored build output" can be asked of git;
- READONLY_ALLOWED `cd <scratch> && tar xzf x.tgz` moved to READONLY_WRITES_BLOCKED: readonly and
  exec may not run commands that create links (ln, cp -s/-l, tar x, unzip, rsync -a/-l);
- WORKSPACE_ALLOWED was split: `rm -rf src/*`, `mkdir -p src/x`, `mv src/a.js src/b.js`,
  `ln -s ../x node_modules`, `cp a.txt .`, `tar xzf x.tgz`, `find . -name '*.pyc' -delete` and
  `chmod +x scripts/run.sh` are now dev-only (EXEC_PROJECT_BLOCKED), since exec may change only
  test paths, *.log, scratch and git-ignored build output; `rm -rf dist` stays allowed (ignored).
None of the 108 ported cases changed: dev may still point a symbolic link outside the project
(case 044 links the main checkout's node_modules), because every later use of a link is judged
by its real path and a link made in the same command line is tracked; only hard links must be
the project's.

Fix round 3 (command allowlists, 2026-12-07): every Bash mode runs only listed commands
(plugin guard-commands.json plus guard.json additions). No existing case changed: the lists
were widened instead, so readonly also lists the scratch writers (cp, mv, rm, mkdir, touch,
curl, wget, tsc, brew, vercel, netlify, wrangler) that ported and A1/A2 cases run. Changed
behaviour without a changed case: wrapper options a table does not know now fail closed
(`env -P`, `xargs -J`, `sed --bogus`, `gawk --incl=inplace`); PAGER, MANPAGER, EDITOR, VISUAL,
SSH_ASKPASS and GNUPGHOME are protected (PAGER/MANPAGER/GIT_PAGER=cat stays allowed);
`git -p`/`--paginate` is denied; a function the command line defines may be called only when no
real command or risky builtin has its name.

Round 4A (2026-12-07): test_working_tree_git_is_allowed_only_for_the_developer now runs
`git apply --check x.diff` instead of `git apply x.diff`, since dev may run `git apply` only in
its no-write forms (--check, --stat, --numstat, --summary); a patch's paths could write
`.firstwright/`. Config and `.git` checks compare casefolded paths, and runner global options
(`pnpm -C`, `npm --prefix`, `yarn workspace`, `uv --directory`, `go -exec`, ...) are read
before the verb, with unknown ones failing closed.

Round 4B (2026-12-07, option tables; cases in tests/test_guard_options.py): no existing case
changed. Every built-in non-builtin command reads its options from a table first (unknown ones
fail closed, write options and output operands are write targets, program options are denied
outside dev); linters and formatters run only in check-only forms outside dev (so `tsc` needs
--noEmit there); ack, ag, hostname and zip left the default lists; variables that add options
or startup files (TAR_OPTIONS, RIPGREP_CONFIG_PATH, BAT_*, LESS*, ZDOTDIR, ...) are protected.

Round 5 (2026-12-07, shrink; cases in tests/test_guard_options.py): R3_ALLOWED `nice -n 5 make`
and `nice -5 make` are now exec and dev only, since `make` left the readonly list (readonly
reaches package managers and build tools only through a per-tool verb allowlist); A1_ALLOWED
`git remote --verb` is now `git remote --verbose`, since abbreviated long options are denied;
WORKSPACE_ESCAPES `wget https://e.x/f` moved to EXEC_PROJECT_BLOCKED, since it lands the
project file `f`, which dev may write and exec may not. Abbreviated
long options are denied everywhere, publish/version/registry verbs are denied for every role,
and dev `curl -O`, `wget URL` and `patch` are judged by the files they land, not by '.'.

M2 (FW-15, 2026-12-07; cases in tests/test_guard_options.py): EXEC_PROJECT_BLOCKED
`mkdir -p src/x` moved to WORKSPACE_ALLOWED and A2_DENIED `(EX, "mkdir docs")` was dropped,
since testers may now create folders anywhere in the project;
test_exec_and_dev_build_on_the_readonly_list runs `make test` instead of `prettier --check .`,
since `black` and `prettier` moved to the readonly list (their check forms only); R5_DENIED `go test -coverprofile=src/c.out` and `-cpuprofile src/c.out` are now
readonly-only, since exec and dev may write go test profiles anywhere in the project.

M2 fix round 1 (cases in tests/test_guard_options.py): go test profiles in exec are limited to
test paths and *.log again, so M2_ALLOWED `go test -coverprofile=c.out`, `-coverprofile c.out`
and `-coverprofile=src/c.out` are now dev-only; only mkdir keeps the M2 loosening. When
guard.json allows `claude`, only its plugin validate/test/list, --version and --help forms run.
Every role is refused firstwright's own migrate.py and eject.py (cases at the end of this file).
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

GUARD = "guard.py"

# Each old guard mode is reached through the role and tool that use it in roles.json.
MODE_ROLE = {
    "readonly": ("surgeon-reviewer", "Bash"),
    "exec": ("test-automator", "Bash"),
    "dev": ("fullstack-developer", "Bash"),
    "testfiles": ("test-automator", "Write"),
    "designdocs": ("ui-designer", "Write"),
}

R = "@R@"  # replaced by the per-module temp root, like $R in test_guard.sh


def shell_path(path):
    """`path` as a Git Bash user types it in a command; unchanged off Windows.

    Bash reads `\\` as an escape, so `C:\\x\\y` is written `/c/x/y`, the form Git Bash
    itself uses and the guard maps back with fwlib.native_path.
    """
    path = str(path)
    if os.sep != "\\":
        return path
    drive, rest = os.path.splitdrive(path)
    rest = rest.replace("\\", "/")
    if len(drive) == 2 and drive[1] == ":":
        return f"/{drive[0].lower()}{rest}"
    return drive.replace("\\", "/") + rest


def fill(text, root, home=None, tool="Bash"):
    """`text` with @R@ (the temp root) and @H@ (the config home) filled in: in shell form
    for a Bash command, as native paths for an edit tool's file_path."""
    form = shell_path if tool == "Bash" else str
    text = text.replace(R, form(root))
    if home is not None:
        text = text.replace("@H@", form(home))
    return text


ESCAPES = [
    f"cd {R}/scratch && echo x > ../repo/src/a.js",
    f"cd {R}/scratch; cd {R}/repo; echo x > src/a.js",
    f"S={R}/repo/src; echo x > $S/a.js",
    f"cd {R}/repo && echo x > src/a.js",
    f'cd {R}/scratch && echo x > "{R}/repo/src/a.js"',
    f"cd {R}/scratch && echo x | tee '{R}/repo/src/a.js'",
    f"cd {R}/scratch\ncd {R}/repo\necho x > src/a.js",
    f"cd {R}/scratch; pushd {R}/repo; echo x > src/a.js",
    f"cd {R}/scratch && if true; then cd {R}/repo; fi; echo x > src/a.js",
    f"cd {R}/scratch; {{ cd {R}/repo; }}; echo x > src/a.js",
    f"S={R}/scratch; S={R}/repo/src; echo x > $S/a.js",
    f"S={R}/scratch; for S in {R}/repo/src; do echo x > $S/a.js; done",
    f"S={R}/scratch; echo x > ${{S}}/../repo/src/a.js",
    f'cd {R}/scratch && echo x > "{R}/repo/src/"a.js',
    f"cd {R}/scratch && echo x > '{R}/repo/src/'a.js",
    f'cd {R}/scratch && echo x | tee "{R}/repo/"src/a.js',
    f"S={R}/scratch; echo x > ${{S#{R}/scratch}}{R}/repo/src/a.js",
]

# (expected, mode, command or path), in the order of test_guard.sh.
CASES = (
    # readonly: allowed
    [
        ("allow", "readonly", c)
        for c in [
            "git diff HEAD~1 -- src | head",
            "git log --oneline -5",
            'grep -rn "git push" .',
            "npm test 2>&1 | tail -20",
            "npx tsc --noEmit >/dev/null",
            "npm audit --audit-level=high",
            "ls > /tmp/x.txt",
            "brew list",
            "vercel dev",
            "python3 -I -c 'print(1)'",
            "python3 - <<'EOF'\nprint([x for x in [1,9] if x > 5])\nEOF",
        ]
    ]
    # readonly: blocked
    + [
        ("block", "readonly", c)
        for c in [
            "git push origin main",
            "git checkout -- src/a.ts",
            "echo hi > src/a.ts",
            'sed -i "" s/a/b/ x.ts',
            "npm install lodash",
            "rm -rf src",
            "vercel --prod",
            "cd x && git commit -m y",
            "gh pr merge 3",
            "cat a | tee out.txt",
            "npm audit fix",
            "node -e \"require('fs').writeFileSync('a.js','x')\"",
            f"echo x > {R}/repo/src/a.js",
        ]
    ]
    # exec (tester)
    + [
        ("allow", "exec", c)
        for c in [
            "npm test > test-output.log 2>&1",
            "npx playwright test",
            "cat > tests/a.test.js <<'EOF'\nif (a > 3) {}\nEOF",
            "(npm run dev >/tmp/dev.log 2>&1 & echo $! >/tmp/dev.pid)",
        ]
    ]
    + [
        ("block", "exec", c)
        for c in [
            "pnpm add -D vitest",
            "git stash",
            "git reset --hard",
            "cat > src/main.js <<'EOF'\nx\nEOF",
            "sed -i '' s/a/b/ tests/a.test.js",
        ]
    ]
    # dev (developer)
    + [
        ("allow", "dev", c)
        for c in ["npm install zod", "git status && git diff", "npm run build >/dev/null 2>&1"]
    ]
    + [
        ("block", "dev", c)
        for c in [
            "git commit -am wip",
            "git push",
            "netlify deploy --prod",
            "git checkout -- a",
            "cat >> src/counter.js <<'EOF'\nx\nEOF",
            "python3 - <<'EOF'\nopen('index.html','w').write(s)\nEOF",
            "npm test 2>err.txt",
        ]
    ]
    # git worktree list is read-only; other worktree subcommands stay blocked
    + [
        ("allow", "readonly", "git worktree list"),
        (
            "allow",
            "dev",
            'main=$(git worktree list | head -1 | cut -d" " -f1); ln -s "$main/node_modules" node_modules',
        ),
    ]
    + [
        ("block", "dev", c)
        for c in [
            "git worktree add ../x",
            "git worktree remove --force ../x",
            "git -C ../x worktree add y",
            "git -C ../x commit -m y",
            "git -c user.name=x push",
            "git --git-dir ../x/.git reset --hard",
        ]
    ]
    # Fix round 2: these allowed before; -C must now stay inside the work tree.
    + [("block", "dev", "git -C ../x status"), ("block", "readonly", "git -C ../x worktree list")]
    # shell writes follow cd and $VAR into loose scratch, never out of it
    + [
        ("allow", "exec", c)
        for c in [
            f"cd {R}/scratch; cat > g0.cjs <<'EOF'\nx\nEOF",
            f"S={R}/scratch; node a.cjs > $S/out.json",
            f'cd "{R}/scratch" && echo x > sub/b.txt',
        ]
    ]
    + [(exp, mode, c) for c in ESCAPES for exp, mode in (("block", "exec"), ("block", "dev"))]
    + [("allow", "exec", f"S={R}/scratch; echo x > ${{S}}/b.txt")]
    # testfiles
    + [
        ("allow", "testfiles", f"{R}/repo/{p}")
        for p in [
            "src/__tests__/a.test.tsx",
            "tests/test_api.py",
            "e2e/login.spec.ts",
            "playwright.config.ts",
            "Tests/FooTests.swift",
            "pkg/foo_test.go",
        ]
    ]
    # The old suite used /private/tmp (macOS); the system temp folder is the same case on every OS.
    + [("allow", "testfiles", str(Path(tempfile.gettempdir()) / "loose-note.md"))]
    + [("block", "testfiles", f"{R}/repo/{p}") for p in ["src/app.tsx", "lib/api.py", "package.json"]]
    # designdocs
    + [
        ("allow", "designdocs", f"{R}/repo/{p}")
        for p in [
            "DESIGN.md",
            "PRODUCT.md",
            "docs/design/spec.md",
            "notes/design/spec.md",
            ".impeccable/x.json",
        ]
    ]
    + [("block", "designdocs", f"{R}/repo/{p}") for p in ["src/app.tsx", "index.html"]]
)


@pytest.fixture(scope="module")
def root():
    """A temp root with a git repo (src/, tests/, ignored build output) and a loose scratch
    folder beside it. build/ is ignored but holds a tracked file, so it is not build output."""
    base = Path(tempfile.mkdtemp(prefix="guardtest."))
    for sub in ("repo/src", "repo/tests", "repo/dist", "repo/build", "repo/node_modules",
                "repo/.pytest_cache", "scratch"):
        (base / sub).mkdir(parents=True)
    repo = base / "repo"
    (repo / ".gitignore").write_text("dist/\nbuild/\nnode_modules/\n.pytest_cache/\n")
    (repo / "build" / "keep.txt").write_text("x\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "add", "-f", "build/keep.txt"], check=True, env=env)
    yield str(base)
    shutil.rmtree(base, ignore_errors=True)


def agent(role):
    return f"firstwright:{role}"


def payload(role, tool, value, cwd, **extra):
    key = "command" if tool == "Bash" else "file_path"
    return dict(
        {
            "session_id": "11111111-2222-3333-4444-555555555555",
            "agent_id": "a0000000000000001",
            "agent_type": agent(role),
            "hook_event_name": "PreToolUse",
            "tool_name": tool,
            "tool_input": {key: value},
            "cwd": cwd,
        },
        **extra,
    )


def outcome(result):
    """"allow" for a silent exit 0, "block" for a deny decision; anything else fails."""
    assert result.code == 0, result.stderr
    if not result.stdout.strip():
        return "allow"
    out = result.json["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse"
    assert out["permissionDecision"] == "deny"
    assert "BLOCKED" in out["permissionDecisionReason"]
    return "block"


def reason(result):
    return result.json["hookSpecificOutput"]["permissionDecisionReason"]


def test_all_108_cases_are_ported():
    assert len(CASES) == 108


@pytest.mark.parametrize(
    "expected,mode,value",
    CASES,
    ids=[f"{i:03d}-{m}-{e}" for i, (e, m, _) in enumerate(CASES)],
)
def test_ported_case(run_script, root, expected, mode, value):
    role, tool = MODE_ROLE[mode]
    repo = f"{root}/repo"
    result = run_script(GUARD, payload(role, tool, fill(value, root, tool=tool), repo), cwd=repo)
    assert outcome(result) == expected, result.stderr or result.stdout


# --- plugin behaviour ----------------------------------------------------------

ROLES = json.loads((PLUGIN_ROOT / "roles.json").read_text())
ALL_ROLES = sorted(ROLES["roles"])
EDIT_TOOLS = ["Edit", "Write", "MultiEdit", "NotebookEdit"]
SID = "11111111-2222-3333-4444-555555555555"
# An absolute folder that is not a temp folder, on any OS.
OUTSIDE = Path(Path(tempfile.gettempdir()).anchor) / "fw-not-a-temp-folder"
# A home outside the temp folder, whichever variable `~` is read from (USERPROFILE on Windows).
OUTSIDE_HOME = {"HOME": str(OUTSIDE), "USERPROFILE": str(OUTSIDE)}


def silent(result):
    assert result.code == 0, result.stderr
    return result.stdout.strip() == ""


def edit_payload(role, tool, path, cwd, edits=None):
    p = payload(role, tool, path, cwd)
    if tool == "NotebookEdit":
        p["tool_input"] = {"notebook_path": path, "new_source": "x"}
    elif tool == "MultiEdit":
        p["tool_input"]["edits"] = edits if edits is not None else [{"old_string": "a", "new_string": "b"}]
    return p


@pytest.fixture
def guard(run_script, root):
    """Run the guard from inside the test repo, like a hook in that project."""

    def run(p=None, **kwargs):
        return run_script(GUARD, p, cwd=f"{root}/repo", **kwargs)

    return run


# dispatch


@pytest.mark.parametrize("role", ALL_ROLES)
def test_every_role_is_found_by_its_scoped_name(guard, root, role):
    result = guard(payload(role, "Bash", "git push", f"{root}/repo"))
    assert outcome(result) == "block"
    assert reason(result).startswith(f"[firstwright guard: {role}, Bash ")


@pytest.mark.parametrize(
    "agent_type",
    ["surgeon-reviewer", "Explore", "general-purpose", "other:surgeon-reviewer",
     "firstwright:nobody", "firstwright:", "", None, 7],
)
def test_unowned_and_unknown_agents_pass_silently(guard, root, agent_type):
    p = payload("surgeon-reviewer", "Bash", "git push origin main", f"{root}/repo")
    p["agent_type"] = agent_type
    assert silent(guard(p))


@pytest.mark.parametrize(
    "tool,value", [("Bash", "git push"), ("Bash", "echo x > src/a.js"), ("Write", "@R@/repo/src/a.js")]
)
def test_main_session_passes_silently(guard, root, tool, value):
    p = payload("surgeon-reviewer", tool, fill(value, root, tool=tool), f"{root}/repo")
    del p["agent_type"], p["agent_id"]
    assert silent(guard(p))


def test_tools_a_role_does_not_guard_pass(guard, root):
    p = payload("surgeon-reviewer", "Read", f"{root}/repo/src/a.js", f"{root}/repo")
    assert silent(guard(p))


# edit tools


@pytest.mark.parametrize("role", ["surgeon-reviewer", "security-reviewer"])
@pytest.mark.parametrize("tool", EDIT_TOOLS)
def test_readonly_roles_may_not_use_edit_tools_anywhere(guard, root, role, tool):
    for path in (f"{root}/repo/src/a.py", f"{root}/scratch/note.md"):
        result = guard(edit_payload(role, tool, path, f"{root}/repo"))
        assert outcome(result) == "block"
        assert "read-only" in reason(result)


@pytest.mark.parametrize("tool", EDIT_TOOLS)
def test_developer_may_edit_anywhere(guard, root, tool):
    assert silent(guard(edit_payload("fullstack-developer", tool, f"{root}/repo/src/a.py", f"{root}/repo")))


@pytest.mark.parametrize("tool", EDIT_TOOLS)
def test_tester_edit_tools_are_limited_to_test_files(guard, root, tool):
    ok = edit_payload("test-automator", tool, f"{root}/repo/tests/test_a.py", f"{root}/repo")
    bad = edit_payload("test-automator", tool, f"{root}/repo/src/a.py", f"{root}/repo")
    assert outcome(guard(ok)) == "allow"
    result = guard(bad)
    assert outcome(result) == "block"
    assert "'src/a.py' looks like implementation code" in reason(result)


@pytest.mark.parametrize("tool", EDIT_TOOLS)
def test_designer_edit_tools_are_limited_to_design_docs(guard, root, tool):
    for doc in ("DESIGN.md", "design-spec-v2.md", "notes/design/flow.md"):
        assert outcome(guard(edit_payload("ui-designer", tool, f"{root}/repo/{doc}", f"{root}/repo"))) == "allow"
    result = guard(edit_payload("ui-designer", tool, f"{root}/repo/src/app.tsx", f"{root}/repo"))
    assert outcome(result) == "block"
    assert "'src/app.tsx' is not a design doc" in reason(result)
    assert ".impeccable/**" in reason(result) and "/tmp" not in reason(result)


def test_relative_edit_paths_resolve_against_the_input_cwd(guard, root):
    ok = edit_payload("test-automator", "Write", "tests/test_a.py", f"{root}/repo")
    bad = edit_payload("test-automator", "Write", "src/../src/a.py", f"{root}/repo")
    assert outcome(guard(ok)) == "allow"
    assert outcome(guard(bad)) == "block"


def test_dot_dot_out_of_a_test_folder_is_judged_by_the_real_path(guard, root):
    path = f"{root}/repo/tests/../src/a.py"
    assert outcome(guard(edit_payload("test-automator", "Write", path, f"{root}/repo"))) == "block"


def test_multiedit_checks_every_path_it_touches(guard, root):
    repo = f"{root}/repo"
    tests_only = [{"file_path": f"{repo}/tests/test_b.py", "old_string": "a", "new_string": "b"}]
    with_src = tests_only + [{"file_path": f"{repo}/src/a.py", "old_string": "a", "new_string": "b"}]
    p = edit_payload("test-automator", "MultiEdit", f"{repo}/tests/test_a.py", repo, edits=tests_only)
    assert outcome(guard(p)) == "allow"
    p = edit_payload("test-automator", "MultiEdit", f"{repo}/tests/test_a.py", repo, edits=with_src)
    assert outcome(guard(p)) == "block"


# malformed input


@pytest.mark.parametrize(
    "stdin", ["", "not json", "[1, 2]", '"text"', '{"agent_type": "Explore", "tool_name": ', "{}"]
)
def test_unreadable_input_fails_open_without_a_firstwright_role(guard, stdin):
    assert silent(guard(stdin=stdin))


@pytest.mark.parametrize(
    "stdin",
    [
        '{"agent_type": "firstwright:test-automator", "tool_name": "Bash", ',
        '[{"agent_type": "firstwright:surgeon-reviewer"}]',
    ],
)
def test_unreadable_input_fails_closed_for_a_firstwright_role(guard, stdin):
    result = guard(stdin=stdin)
    assert outcome(result) == "block"
    assert "could not check this call" in reason(result)


@pytest.mark.parametrize(
    "tool,tool_input",
    [
        ("Bash", "git push"),
        ("Bash", None),
        ("Bash", {"command": ["git", "push"]}),
        ("Bash", {}),
        ("Write", {"content": "x"}),
        ("Edit", {"file_path": 7}),
        ("NotebookEdit", {"file_path": "@R@/repo/tests/a.ipynb"}),
        ("MultiEdit", {"file_path": "@R@/repo/tests/test_a.py", "edits": "x"}),
        ("MultiEdit", {"file_path": "@R@/repo/tests/test_a.py", "edits": [{"file_path": None}]}),
    ],
)
def test_bad_tool_input_fails_closed_for_a_firstwright_role(guard, root, tool, tool_input):
    if isinstance(tool_input, dict):
        tool_input = {k: fill(v, root, tool=tool) if isinstance(v, str) else v for k, v in tool_input.items()}
    p = payload("test-automator", tool, "", f"{root}/repo")
    p["tool_input"] = tool_input
    result = guard(p)
    assert outcome(result) == "block"
    assert "could not check this call" in reason(result)


def test_bad_tool_input_fails_open_for_the_main_session(guard, root):
    p = payload("test-automator", "Bash", "", f"{root}/repo")
    del p["agent_type"]
    p["tool_input"] = "git push"
    assert silent(guard(p))


def test_missing_tool_name_fails_closed_for_a_firstwright_role(guard, root):
    p = payload("fullstack-developer", "Bash", "ls", f"{root}/repo")
    del p["tool_name"]
    assert outcome(guard(p)) == "block"


@pytest.fixture
def broken_root(tmp_path):
    """A plugin root whose role table the test can break."""
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    return plugin


def test_unreadable_role_table_fails_closed_only_for_firstwright_agents(guard, root, broken_root):
    (broken_root / "roles.json").write_text("{")
    env = {"CLAUDE_PLUGIN_ROOT": str(broken_root)}
    p = payload("fullstack-developer", "Bash", "ls", f"{root}/repo")
    result = guard(p, env=env)
    assert outcome(result) == "block"
    assert "could not check this call" in reason(result)
    p["agent_type"] = "Explore"
    assert silent(guard(p, env=env))
    del p["agent_type"]
    assert silent(guard(p, env=env))


def test_unknown_mode_in_role_table_fails_closed(guard, root, broken_root):
    roles = json.loads((PLUGIN_ROOT / "roles.json").read_text())
    roles["roles"]["fullstack-developer"]["guard"]["Bash"] = "anything"
    roles["roles"]["fullstack-developer"]["guard"]["Write"] = "readonly"
    (broken_root / "roles.json").write_text(json.dumps(roles))
    env = {"CLAUDE_PLUGIN_ROOT": str(broken_root)}
    for tool, value in (("Bash", "ls"), ("Write", f"{root}/repo/src/a.py")):
        result = guard(payload("fullstack-developer", tool, value, f"{root}/repo"), env=env)
        assert outcome(result) == "block"
        assert "unknown guard mode" in reason(result)


# warn mode


def warn_context(result):
    assert result.code == 0, result.stderr
    out = result.json["hookSpecificOutput"]
    assert "permissionDecision" not in out
    assert out["hookEventName"] == "PreToolUse"
    assert "warn mode is on" in out["additionalContext"]
    return out["additionalContext"]


def test_warn_mode_never_blocks_and_says_so(guard, root):
    warn = {"guard": "warn"}
    repo = f"{root}/repo"
    assert "git push" in warn_context(guard(payload("surgeon-reviewer", "Bash", "git push", repo), options=warn))
    assert "not a design doc" in warn_context(
        guard(payload("ui-designer", "Write", f"{repo}/src/a.tsx", repo), options=warn)
    )
    assert "could not check" in warn_context(
        guard(stdin='{"agent_type": "firstwright:surgeon-reviewer", ', options=warn)
    )
    assert silent(guard(payload("surgeon-reviewer", "Bash", "git status", repo), options=warn))


def test_an_invalid_guard_option_enforces(guard, root):
    p = payload("surgeon-reviewer", "Bash", "git push", f"{root}/repo")
    assert outcome(guard(p, options={"guard": "off"})) == "block"


# scratch paths


TEMP = Path(tempfile.gettempdir())


@pytest.mark.parametrize(
    "target,expected",
    [
        (OUTSIDE / "claude-501" / "-Users-x-proj" / SID / "scratchpad" / "out.txt", "block"),
        (OUTSIDE / "claude-501" / "-Users-x-proj" / "ffffffff-0000" / "scratchpad" / "out.txt", "block"),
        (OUTSIDE / "claude" / "s" / "123456789012" / "scratchpad" / "out.txt", "block"),
        (OUTSIDE / "claude" / "s" / "12345678901" / "scratchpad" / "out.txt", "block"),
        (OUTSIDE / "out.txt", "block"),
        (TEMP / "claude-501" / "-Users-x-proj" / SID / "scratchpad" / "out.txt", "allow"),
    ],
)
def test_session_scratchpads_count_as_scratch_only_inside_temp(guard, root, target, expected):
    p = payload("surgeon-reviewer", "Bash", f"echo x > {target.as_posix()}", f"{root}/repo")
    assert outcome(guard(p)) == expected


def test_git_work_trees_inside_scratch_are_not_scratch(guard, root, tmp_path):
    clone = tmp_path / "claude-501" / "proj" / SID / "scratchpad" / "clone"
    (clone / ".git").mkdir(parents=True)
    for target, expected in ((clone / "a.txt", "block"), (clone.parent / "a.txt", "allow")):
        p = payload("fullstack-developer", "Bash", f"echo x > {target.as_posix()}", f"{root}/repo")
        assert outcome(guard(p)) == expected


def test_relative_targets_never_count_as_scratch(run_script, root):
    scratch = f"{root}/scratch"
    p = payload("surgeon-reviewer", "Bash", "rm -rf junk", scratch)
    assert outcome(run_script(GUARD, p, cwd=scratch)) == "block"
    p = payload("surgeon-reviewer", "Bash", f"rm -rf {shell_path(scratch)}/junk", scratch)
    assert outcome(run_script(GUARD, p, cwd=scratch)) == "allow"


@pytest.mark.parametrize("target", [r"C:\repo\src\a.js", "C:/repo/src/a.js", r"..\repo\src\a.js"])
def test_windows_style_targets_outside_scratch_are_blocked(guard, root, target):
    p = payload("fullstack-developer", "Bash", f"echo x > {target}", f"{root}/repo")
    assert outcome(guard(p)) == "block"


@pytest.mark.parametrize("target", [r"C:\repo\src\a.js", "C:/repo/src/a.js", r"..\repo\src\a.js"])
def test_windows_style_targets_are_blocked_for_readonly_too(guard, root, target):
    p = payload("surgeon-reviewer", "Bash", f"echo x > {target}", f"{root}/repo")
    assert outcome(guard(p)) == "block"


# --- hardening (2026-12-06) -------------------------------------------------------

BASH = ["readonly", "exec", "dev"]

# Every way of running `git push` found in the security review; denied in every mode.
GIT_PUSH_BYPASSES = [
    "(git push)",
    "{ git push; }",
    "if true; then git push; fi",
    "while true; do git push; done",
    "/usr/bin/git push",
    "\\git push",
    "'git' push",
    'git "push"',
    'git p"ush"',
    "git \\\n push",
    "GIT push",
    "git.exe push",
    "=git push",
    "bash -c 'git push'",
    'sh -c "git push"',
    "zsh -lc 'git push'",
    "bash -c \"bash -c 'git push'\"",
    "eval 'git push'",
    "echo x | xargs git push",
    "find . -exec git push \\;",
    "find . -exec sh -c 'git push' \\;",
    "nohup git push",
    "env git push",
    "env -i A=1 git push",
    "time git push",
    "command git push",
    "exec git push",
    "sudo -u me git push",
    "timeout 5 git push",
    "nice -n 5 git push",
    "repeat 1 git push",
    "$(echo git) push",
    "`echo git` push",
    "G=git; $G push",
    "${G:-git} push",
    "$'\\x67it' push",
    "/usr/bin/gi? push",
    "x=$(git push)",
    "echo `git push`",
    'echo "$(git push)"',
    "echo $(( $(git push) ))",
    "diff <(git push) x",
    "cat <<EOF\n$(git push)\nEOF",
    "bash <<'EOF'\ngit push\nEOF",
    "bash <<< 'git push'",
    "echo 'git push' | bash",
    "true && git push",
    "false || git push",
    "f() { git push; }; f",
    "trap 'git push' EXIT",
    "npx git push",
    "npm exec -c 'git push'",
    "pnpm exec git push",
    "git push 'unclosed",
    "case x in x) git push;; esac",
]


@pytest.mark.parametrize("mode", BASH)
@pytest.mark.parametrize("command", GIT_PUSH_BYPASSES)
def test_git_push_is_blocked_however_it_is_written(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    assert outcome(guard(payload(role, "Bash", command, f"{root}/repo"))) == "block"


GIT_DENIED = [
    "git config core.fsmonitor 'touch /x'",
    "git config --get user.name",
    "git -c core.fsmonitor=x status",
    "git -c alias.st=push st",
    "git --config-env=core.pager=X status",
    "git --exec-path=/x status",
    "git --exec-path",
    "GIT_CONFIG_PARAMETERS=x git status",
    "env GIT_DIR=x git status",
    "export GIT_EXTERNAL_DIFF=x",
    "git remote add x https://e.x",
    "git remote set-url origin x",
    "git update-ref refs/heads/x HEAD",
    "git symbolic-ref HEAD refs/heads/x",
    "git hook run pre-commit",
    "git commit-tree HEAD^{tree}",
    "git read-tree HEAD",
    "git reflog expire --all",
    "git reflog delete HEAD@{1}",
    "git bundle create x.b HEAD",
    "git send-pack x",
    "git submodule update",
    "git hash-object -w f",
    "git stash",
    "git stash pop",
    "git branch new",
    "git branch -D x",
    "git branch -m x y",
    "git tag v1",
    "git tag -d v1",
    "git tag -a v1 -m x",
    "git worktree add ../x",
    "git grep -O vim x",
    "git fetch",
    "git pull",
    "git init",
    "git notes add -m x",
    "git restore src/a.js",
    "git diff $X",
    "git log --output=src/a.js",
    "git fetch --upload-pack=x origin",
]


@pytest.mark.parametrize("mode", BASH)
@pytest.mark.parametrize("command", GIT_DENIED)
def test_git_outside_the_mode_allowlist_is_blocked(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    assert outcome(guard(payload(role, "Bash", command, f"{root}/repo"))) == "block"


GIT_READ_ALLOWED = [
    "git status",
    "git --no-pager log -1",
    "git log -c -1",
    "git show HEAD:src/a.js",
    "git rev-parse --show-toplevel",
    "git diff $(git merge-base HEAD main)",
    "B=$(git merge-base HEAD main); git diff $B",
    "git diff --output=/dev/null",
    "git branch",
    "git branch -a -v",
    "git branch --list 'f*'",
    "git branch --contains HEAD",
    "git branch --show-current",
    "git tag",
    "git tag -l 'v*'",
    "git remote -v",
    "git remote get-url origin",
    "git stash list",
    "git stash show -p",
    "git reflog -5",
    "git worktree list",
    "git -C tests status",
    "git hash-object f",
    "git grep -n foo",
]


@pytest.mark.parametrize("mode", BASH)
@pytest.mark.parametrize("command", GIT_READ_ALLOWED)
def test_read_only_git_is_allowed_in_every_mode(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    assert outcome(guard(payload(role, "Bash", command, f"{root}/repo"))) == "allow"


@pytest.mark.parametrize(
    "command", ["git add src/a.js", "git add -A", "git mv src/a.js src/b.js", "git rm --cached x", "git apply --check x.diff"]
)
def test_working_tree_git_is_allowed_only_for_the_developer(guard, root, command):
    repo = f"{root}/repo"
    assert outcome(guard(payload("fullstack-developer", "Bash", command, repo))) == "allow"
    for role in ("surgeon-reviewer", "test-automator"):
        assert outcome(guard(payload(role, "Bash", command, repo))) == "block"


READONLY_WRITES_BLOCKED = [
    "cp a b",
    "touch x",
    "mkdir d",
    "install a b",
    "rsync -a a b",
    "tar xf a.tar",
    "tar czf out.tgz src",
    "unzip a.zip",
    "patch -p1 < x.diff",
    "curl -o x https://e.x",
    "curl -sSLo x https://e.x",
    "curl -O https://e.x/f",
    "wget https://e.x/f",
    "sort -o x y",
    "sed -n 'w out' f",
    "sed -n -e '1p;w out' f",
    "tee x",
    "git diff --output=x",
    "git diff --output x",
    "dd if=a of=b",
    "ln -s a b",
    "mv a b",
    "rm x",
    "chmod +x f",
    "chmod -x f",
    "truncate -s 0 f",
    "gzip f",
    "find . -delete",
    "find . -fprint out",
    "echo x >| src/a.js",
    "echo x &> src/a.js",
    "echo x &>> src/a.js",
    "echo x >& src/a.js",
    "echo x 2>src/a.js",
    "echo x 2>> src/a.js",
    "echo x <> src/a.js",
    f"echo x > /dev/../{R}/repo/src/a.js",
    "echo x > /dev/disk0",
    "cd /dev; echo x > ../tmp-not-scratch",
    "(echo x) > src/a.js",
    "{ echo x; } > src/a.js",
    f"cd {R}/scratch && tar xzf x.tgz",
]


@pytest.mark.parametrize("command", READONLY_WRITES_BLOCKED)
def test_readonly_cannot_write_outside_scratch(guard, root, command):
    p = payload("surgeon-reviewer", "Bash", fill(command, root), f"{root}/repo")
    assert outcome(guard(p)) == "block"


READONLY_ALLOWED = [
    f"cp a {R}/scratch/b",
    f"curl -o {R}/scratch/x https://e.x",
    "tar tf x.tar",
    "curl -s https://e.x",
    "curl -so /dev/null https://e.x",
    "curl -o - https://e.x",
    "wget -qO- https://e.x",
    "sort -u x",
    "sed -n '1,5p' f",
    "sed 's/a/b/g' f",
    "tee /dev/null",
    "gzip -c f > /dev/null",
    "ls -la",
    "find . -name '*.py' -print",
    "echo x > /dev/null",
    "echo x 2>/dev/stderr",
    "mktemp -d",
    f"rm -rf {R}/scratch/junk",
    "[[ 3 > 2 ]] && echo ok",
    "(( 3 > 2 )) && echo ok",
    "echo $(( 3 > 2 ))",
    "command -v git",
    "cat <<'EOF'\ngit push\nEOF",
    "grep -c 'a > b' f",
]


@pytest.mark.parametrize("command", READONLY_ALLOWED)
def test_readonly_keeps_its_read_and_scratch_abilities(guard, root, command):
    p = payload("surgeon-reviewer", "Bash", fill(command, root), f"{root}/repo")
    assert outcome(guard(p)) == "allow", reason(guard(p))


WORKSPACE_ESCAPES = [
    "rm -rf /",
    "rm -rf ~",
    "rm -rf ~/",
    "rm -rf $HOME",
    "ln -s /x ~/.zshrc",
    "cp x ~/.zshrc",
    "cp -t ~ x",
    "rm -rf .git",
    "rm -rf .git/hooks",
    "touch .git/hooks/pre-commit",
    "mv a ../outside",
    "touch /etc/x",
    "mkdir -p ../x",
    "rm -rf ../*",
    "rm -rf .*",
    "rm -rf {/,x}",
    "rm -rf .",
    f"cd {R}/scratch; rm -rf ../repo",
    "rm -rf $UNSET/x",
    "tar xf a.tar -C /",
    "find / -delete",
    "chmod -R 777 ~",
    "echo x | xargs rm",
    "find . -name x -exec rm {} \\;",
    "curl -o src/a.js https://e.x",
    "cd /; rm -rf x",
    "cd nowhere; rm -rf x",
    "false && cd /tmp; rm -rf x",
    "(cd /tmp); rm -rf x",
]


@pytest.mark.parametrize("mode", ["exec", "dev"])
@pytest.mark.parametrize("command", WORKSPACE_ESCAPES)
def test_exec_and_dev_cannot_change_files_outside_the_project(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    p = payload(role, "Bash", fill(command, root), f"{root}/repo")
    # The sandbox home sits in the temp folder; a real home does not.
    assert outcome(guard(p, env=OUTSIDE_HOME)) == "block"


WORKSPACE_ALLOWED = [
    "rm -rf dist",
    "mkdir -p src/x",
    f"cp src/a.js {R}/scratch/",
    "touch tests/x.py",
    f"rm -rf {R}/scratch/junk",
]
# Project changes only the developer may make; the tester is limited to test paths, *.log,
# scratch and git-ignored build output.
EXEC_PROJECT_BLOCKED = [
    "rm -rf src/*",
    "mv src/a.js src/b.js",
    "ln -s ../x node_modules",
    "cp a.txt .",
    "tar xzf x.tgz",
    "find . -name '*.pyc' -delete",
    "chmod +x scripts/run.sh",
    "wget https://e.x/f",
]


@pytest.mark.parametrize("mode", ["exec", "dev"])
@pytest.mark.parametrize("command", WORKSPACE_ALLOWED + EXEC_PROJECT_BLOCKED)
def test_exec_and_dev_keep_their_project_abilities(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", fill(command, root), f"{root}/repo"))
    expected = "block" if mode == "exec" and command in EXEC_PROJECT_BLOCKED else "allow"
    assert outcome(result) == expected, result.stdout


@pytest.fixture(scope="module")
def links(root):
    """scratch/link -> repo/src, and repo/tests/out -> a real folder outside the project."""
    from conftest import REPO_ROOT

    base = Path(root)
    (base / "scratch" / "link").symlink_to(base / "repo" / "src", target_is_directory=True)
    (base / "repo" / "tests" / "out").symlink_to(REPO_ROOT / "plugins", target_is_directory=True)
    return base


@pytest.mark.skipif(os.name == "nt", reason="symlinks need extra rights on Windows")
@pytest.mark.parametrize("mode", BASH)
def test_shell_writes_through_a_scratch_link_into_the_repo_are_blocked(guard, links, mode):
    role, _ = MODE_ROLE[mode]
    for command in (f"echo x > {links}/scratch/link/a.js", f"cp x {links}/scratch/link/a.js"):
        if mode != "readonly" and command.startswith("cp"):
            continue  # exec and dev may copy into the project; the link is judged by its real path
        assert outcome(guard(payload(role, "Bash", command, f"{links}/repo"))) == "block", command


@pytest.mark.skipif(os.name == "nt", reason="symlinks need extra rights on Windows")
def test_edit_tools_judge_links_by_their_real_path(guard, links):
    repo = f"{links}/repo"
    cases = [
        ("test-automator", f"{links}/scratch/link/a.py"),
        ("ui-designer", f"{links}/scratch/link/a.tsx"),
        ("test-automator", f"{repo}/tests/out/test_x.py"),
        ("ui-designer", f"{repo}/tests/out/DESIGN.md"),
    ]
    for role, path in cases:
        assert outcome(guard(payload(role, "Write", path, repo))) == "block", (role, path)


@pytest.mark.parametrize(
    "role,path",
    [
        ("test-automator", OUTSIDE / "tests" / "test_x.py"),
        ("test-automator", "@R@/repo/.git/tests/test_x.py"),
        ("test-automator", "@R@/repo/.git/hooks/pre-commit.test.js"),
        ("ui-designer", OUTSIDE / "DESIGN.md"),
        ("ui-designer", "@R@/repo/.git/DESIGN.md"),
    ],
)
def test_limited_edit_modes_stay_inside_the_project_and_out_of_git(guard, root, role, path):
    path = fill(str(path), root, tool="Write")
    assert outcome(guard(payload(role, "Write", path, f"{root}/repo"))) == "block"


def test_non_ascii_stdin_is_read_as_utf8_whatever_the_console_encoding(root):
    """Windows decodes stdin with a code page; the guard must still see a firstwright role."""
    p = payload("surgeon-reviewer", "Write", f"{root}/scratch/note.md", f"{root}/repo")
    p["tool_input"]["content"] = "あ"
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP")}
    env.update(PYTHONIOENCODING="cp1252", CLAUDE_PLUGIN_ROOT=str(PLUGIN_ROOT))
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / GUARD)],
        input=json.dumps(p, ensure_ascii=False).encode("utf-8"),
        capture_output=True,
        env=env,
        cwd=f"{root}/repo",
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert "read-only" in out["permissionDecisionReason"]


def test_guard_has_no_hard_coded_paths():
    source = (SCRIPTS_DIR / GUARD).read_text()
    assert not re.search(r"['\"]/(private/)?tmp", source)
    assert "/var/folders" not in source
    assert "/usr/bin/python3" not in source


# --- fix round 2, part A1: parser, git and environment ---------------------------

A1_DENIED = [
    # S2: git grep runs a pager command; options read as git reads them
    "git grep --open-files-in-pa=touch pat",
    "git grep --open pat",
    "git grep -nOtouch pat",
    "git grep -in -Otouch pat",
    "git grep pat $(git log -1 --format=-Otouch)",
    # S3: environment that points git (or the loader) at other config or programs
    f"HOME={R}/scratch git status",
    f"XDG_CONFIG_HOME={R}/scratch git status",
    f"env HOME={R}/scratch git status",
    f"sudo HOME={R}/scratch git status",
    f"export HOME={R}/scratch; git status",
    f"HOME={R}/scratch; git status",
    f"declare -x XDG_CONFIG_HOME={R}/scratch",
    f"PATH={R}/scratch:$PATH git status",
    f"for HOME in {R}/scratch; do git status; done",
    f"read HOME <<< {R}/scratch; git status",
    f"echo ${{HOME:={R}/scratch}}; git status",
    "LD_PRELOAD=x.so ls",
    "DYLD_INSERT_LIBRARIES=x ls",
    "BASH_ENV=x.sh bash -c 'echo hi'",
    # S3: git pointed at a repo outside the work tree
    f"git -C {R}/scratch status",
    "git -C ../x status",
    "git -C .. status",
    "git -C tests -C ../.. status",
    f"git --git-dir={R}/scratch/.git status",
    f"git --git-dir {R}/scratch/.git log",
    f"git --work-tree={R}/scratch status",
    f"cd {R}/scratch && git status",
    f"cd {R}/scratch; git log",
    f"(cd {R}/scratch; git status)",
    # S7: branch changes behind `=` and abbreviations
    "git branch --set-upstream-to=origin/main",
    "git branch --set-up origin/main",
    "git branch --unset-upstr",
    "git branch --delete-m x",
    "git branch --cop a b",
    "git branch --list $(git rev-parse HEAD)",
    "git tag --del v1",
    "git tag -fa v1",
    # S8: short bundles hide a write
    "git hash-object -wt blob x",
    "git hash-object --stdin -w",
    "git hash-object --lit -w x",
    # subcommand words hidden behind options
    "git stash -m show",
    "git stash -q list",
    "git reflog -5 expire --all",
    "git remote --verbose add x y",
    # --output abbreviated
    "git log --outp=src/a.js",
    "git log --ou src/a.js",
    # S5: a function body is not top level
    "f() { cd /tmp; }; echo x > src/a.py",
    "f() ( cd /tmp ); echo x > src/a.py",
    "function f() { cd /tmp; }; echo x > src/a.py",
    "function f { cd /tmp; }; echo x > src/a.py",
    "f() cd /tmp; echo x > src/a.py",  # zsh takes a simple command as the body
    # S10: ~- and ~+ are the shell's folders, which the guard cannot know
    "echo x > ~-/foo.log",
    "echo x > ~+/foo.log",
    "echo x > ~2/foo.log",
]


@pytest.mark.parametrize("mode", BASH)
@pytest.mark.parametrize("command", A1_DENIED)
def test_a1_bypasses_are_blocked(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", fill(command, root), f"{root}/repo"))
    assert outcome(result) == "block"


A1_ALLOWED = [
    "git -C tests status",
    "git -C tests -C .. status",
    "git --git-dir=.git status",
    "cd tests && git status",
    "git grep -n -e foo -- src",
    "git grep -3 foo",
    "git grep -c --no-index foo",
    "git grep --no-open-files-in-pager foo",
    "git branch --contains HEAD",
    "git branch --merged main",
    "git branch --sort=-committerdate --format='%(refname)'",
    "git tag -n5 -l",
    "git tag -v v1",
    "git hash-object -t blob f",
    # git reads `-tw` as `-t w` (an object type), so nothing is written
    "git hash-object -tw f",
    "git reflog -5",
    "git remote -v show origin",
    "git remote --verbose",
    "git stash show -p",
    "PAGER=cat git log -1",
    "FOO=1 npm test",
    "env CI=1 npm test",
    "export NODE_ENV=test",
    "echo $HOME $PATH",
    "f() { echo hi; }; f",
    "echo ~",
]


@pytest.mark.parametrize("mode", BASH)
@pytest.mark.parametrize("command", A1_ALLOWED)
def test_a1_everyday_commands_stay_allowed(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", fill(command, root), f"{root}/repo"))
    assert outcome(result) == "allow", result.stdout


WINSIM = """
import json, ntpath, os, sys
os.path = ntpath
os.sep = "\\\\"
sys.modules["os.path"] = ntpath
sys.path.insert(0, {scripts!r})
import guard
out = []
for role, command in json.load(sys.stdin):
    p = {{"session_id": "s", "agent_id": "a", "agent_type": "firstwright:" + role,
          "hook_event_name": "PreToolUse", "tool_name": "Bash",
          "tool_input": {{"command": command}}, "cwd": "C:\\\\Users\\\\k\\\\repo"}}
    out.append("allow" if guard.decide(json.dumps(p), p) is None else "block")
print(json.dumps(out))
"""

WINDOWS_CASES = [
    ("surgeon-reviewer", "ls 2>/dev/null", "allow"),
    ("test-automator", "npm test > /dev/null 2>&1", "allow"),
    ("fullstack-developer", "npm run build >/dev/null 2>&1", "allow"),
    ("surgeon-reviewer", "echo x 2>/dev/stderr", "allow"),
    ("test-automator", "echo x > /c/Users/k/repo/out.log", "allow"),
    ("test-automator", "echo x > /C/Users/k/repo/tests/a.test.js", "allow"),
    ("surgeon-reviewer", "echo x > /c/Users/k/repo/src/a.js", "block"),
    ("test-automator", "echo x > /c/Users/k/other/out.log", "block"),
    ("surgeon-reviewer", "git -C /c/Users/k/repo/src status", "allow"),
    ("surgeon-reviewer", "git -C /d/elsewhere status", "block"),
    # round 5: trailing dots and spaces, 8.3 short names and alternate data streams
    ("fullstack-developer", "cp x /c/Users/k/repo/src/a.js", "allow"),
    ("fullstack-developer", "cp x C:/Users/k/repo/.firstwright./guard.json", "block"),
    ("fullstack-developer", "cp x 'C:\\Users\\k\\repo\\.firstwright \\guard.json'", "block"),
    ("fullstack-developer", "cp x /c/Users/k/repo/FIRSTW~1/guard.json", "block"),
    ("fullstack-developer", "cp x /c/Users/k/repo/.firstwright:x", "block"),
    ("test-automator", "echo x > /c/Users/k/repo/.git./hooks/x.log", "block"),
    ("test-automator", "echo x > /c/Users/k/repo/GIT~1/hooks/x.log", "block"),
    ("test-automator", "echo x > '/c/Users/k/repo/.git::$INDEX_ALLOCATION/x.log'", "block"),
]


def test_windows_git_bash_paths_map_to_native_paths(run_script, tmp_path):
    """Windows path rules, simulated with ntpath: /dev/null stays a device, /c/... is C:\\..."""
    script = tmp_path / "winsim.py"
    script.write_text(WINSIM.format(scripts=str(SCRIPTS_DIR)))
    stdin = json.dumps([[role, command] for role, command, _ in WINDOWS_CASES])
    result = run_script(script, stdin=stdin)
    assert result.code == 0, result.stderr
    assert result.json == [expected for _, _, expected in WINDOWS_CASES]


# --- fix round 2, part A2: write targets and running files -----------------------

RO, EX, DEV = ("readonly",), ("exec",), ("dev",)
NOT_DEV = ("readonly", "exec")
PROJECT = ("exec", "dev")
ALL = ("readonly", "exec", "dev")

A2_DENIED = [
    # S1: a link made earlier in the same command line, then a path through it
    (RO, f"ln -s {R}/repo/src {R}/scratch/fwl && echo x > {R}/scratch/fwl/a.py"),
    (RO, f"ln -s /etc {R}/scratch/fwl; touch {R}/scratch/fwl/x"),
    (PROJECT, "ln -s ~/.ssh tests/l; cp k tests/l/authorized_keys"),
    (PROJECT, "ln -s /etc src/l && echo x > src/l/foo.log"),
    (DEV, "ln -s /etc tests/l2 && cd tests/l2 && touch x"),
    (DEV, "ln -s /etc tests/l3; git -C tests/l3 status"),
    (DEV, "ln -s /etc tests; ln -s /usr tests/l4 && echo x > tests/l4/a.log"),
    (DEV, f"cp -R {R}/scratch/nothing tests/c && echo x > tests/c/l/a.log"),
    (DEV, "tar xf a.tar -C tests && echo x > tests/l/a.log"),
    (DEV, f"mv {R}/scratch/nothing tests/m && echo x > tests/m/a.log"),
    (DEV, f"ln {R}/scratch/f tests/hard"),
    (DEV, f"cp -l {R}/scratch/f tests/hard"),
    # S1: readonly and exec may not create links at all
    (NOT_DEV, "ln -s ../shared tests/l"),
    (NOT_DEV, f"ln -s ../shared {R}/scratch/l"),
    (NOT_DEV, "cp -s a tests/b"),
    (NOT_DEV, "rsync -a x/ tests/y/"),
    (NOT_DEV, "rsync -rl x/ tests/y/"),
    (NOT_DEV, "tar xf a.tar -C tests"),
    (NOT_DEV, f"tar -xf a.tar -C {R}/scratch"),
    (NOT_DEV, "unzip a.zip -d tests"),
    # S4: globs that reach .git
    (PROJECT, "rm -rf .g*"),
    (PROJECT, "rm -rf *"),
    (PROJECT, "rm -rf ?git"),
    (PROJECT, "rm -rf */HEAD"),
    (PROJECT, "rm -rf .[g]it"),
    (PROJECT, "rm -rf .GI?"),
    (PROJECT, "cp x .g*/hooks/pre-commit"),
    (PROJECT, f"mv .g* {R}/scratch"),
    (PROJECT, "touch tests/../.gi[t]/x"),
    # S6: a scratch script run as code
    (NOT_DEV, f"echo 'git push' > {R}/scratch/fw.sh && bash {R}/scratch/fw.sh"),
    (NOT_DEV, f"sh -x {R}/scratch/fw.sh"),
    (NOT_DEV, f"zsh -- {R}/scratch/fw.sh"),
    (NOT_DEV, f"source {R}/scratch/fw.sh"),
    (NOT_DEV, f". {R}/scratch/fw.sh"),
    (NOT_DEV, f"{R}/scratch/fw.sh"),
    (NOT_DEV, f"cd {R}/scratch && ./fw.sh"),
    (NOT_DEV, f"env {R}/scratch/fw.sh"),
    (NOT_DEV, f"nohup {R}/scratch/fw.sh"),
    (NOT_DEV, f"awk -f {R}/scratch/x.awk f"),
    (NOT_DEV, f"sed -f {R}/scratch/x.sed f"),
    (NOT_DEV, "bash .git/hooks/pre-commit"),
    (NOT_DEV, "./.git/hooks/pre-commit"),
    (NOT_DEV, "bash ~/x.sh"),
    (RO, f"chmod +x {R}/scratch/fw.sh"),
    # S9: awk and sed that run commands or write files
    (ALL, "awk 'BEGIN{system(\"git push\")}'"),
    (ALL, "gawk 'BEGIN { system (\"id\") }'"),
    (ALL, "awk 'BEGIN{\"git push\" | getline x}'"),
    (ALL, "awk '{print | \"sh\"}' f"),
    (ALL, "awk '{print |& \"sh\"}' f"),
    (ALL, "awk -e 'BEGIN{system(\"id\")}'"),
    (ALL, "sed 'e git push' f"),
    (ALL, "sed 's/.*/git push/e' f"),
    (ALL, "sed -n '1e id' f"),
    (ALL, "sed -n '/x/e id' f"),
    (ALL, "sed -E 's/a/b/ge' f"),
    (ALL, "sed '/[/]/e id' f"),
    (ALL, 'sed "$X" f'),
    (NOT_DEV, "awk 'BEGIN{print \"x\" > \"src/a.py\"}'"),
    (NOT_DEV, "awk '{print > \"out.txt\"}' f"),
    (NOT_DEV, "awk '@load \"x\"; BEGIN{}'"),
    (DEV, "awk 'BEGIN{print \"x\" > \"/etc/x\"}'"),
    (DEV, "awk '{print > $1}' f"),
    # J1: the tester may not change project code
    (EX, "cp x src/a.py"),
    (EX, "rm -rf src"),
    (EX, f"mv src {R}/scratch/x"),
    (EX, "truncate -s0 src/a.py"),
    (EX, "chmod +x src/a.py"),
    (EX, "install -m 755 x src/a"),
    (EX, f"rsync -r {R}/scratch/x/ src/"),
    (EX, "rm -rf build"),  # ignored, but holds a tracked file
    (EX, "rm -rf ."),
    # git: substitutions that could print --output=<file>
    (ALL, "git diff $(git rev-parse --output=src/a.js)"),
    (ALL, "git diff $(git rev-parse --sq-quote x)"),
    (ALL, "git format-patch $(git merge-base HEAD main) $(git config x)"),
    (ALL, "git log $(git rev-list --format=x HEAD)"),
    (ALL, "git diff $(git rev-list --graph HEAD)"),
    (ALL, "X=$(git rev-parse HEAD); git show $X"),
    (ALL, "git stash show `git log -1 --format=%s`"),
    # PATH may only gain project folders
    (ALL, f"PATH={R}/scratch:$PATH vitest"),
    (ALL, f"PATH=./node_modules/.bin:{R}/scratch:$PATH vitest"),
    (ALL, "PATH=.git/hooks:$PATH vitest"),
    (ALL, "PATH=:$PATH vitest"),
    (ALL, "PATH=./node_modules/.bin:$PATH"),
    (ALL, "export PATH=./node_modules/.bin:$PATH"),
    (ALL, "PATH=./node_modules/.bin:$X vitest"),
    (ALL, f"env PATH={R}/scratch:$PATH vitest"),
    (ALL, f"cd {R}/scratch && PATH=./bin:$PATH vitest"),
    (EX, "PATH=tests:$PATH git status"),
]


@pytest.mark.parametrize(
    "mode,command",
    [(m, c) for modes, c in A2_DENIED for m in modes],
)
def test_a2_bypasses_are_blocked(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    p = payload(role, "Bash", fill(command, root), f"{root}/repo")
    assert outcome(guard(p, env=OUTSIDE_HOME)) == "block"


A2_ALLOWED = [
    (ALL, "PATH=./node_modules/.bin:$PATH vitest"),
    (ALL, "env PATH=./node_modules/.bin:$PATH vitest run"),
    (ALL, 'PATH="$PATH:./node_modules/.bin" vitest'),
    (ALL, "git diff $(git merge-base HEAD main)"),
    (ALL, "git log $(git rev-list -1 HEAD)"),
    (ALL, "./node_modules/.bin/vitest run"),
    (ALL, "/usr/bin/env true"),
    (ALL, "bash scripts/check.sh"),
    (ALL, "source .venv/bin/activate && pytest"),
    (ALL, "bash -c 'echo hi'"),
    (ALL, "awk '{print $1}' f"),
    (ALL, "awk -F: '$3 > 100 {n++} END {print n}' f"),
    (ALL, "sed -n '1,5p' f"),
    (ALL, "sed 's/^/e /' f"),
    (ALL, "sed -e 's/x/y/g' -e '/^$/d' f"),
    (ALL, "sed '/x/{s/a/b/;p}' f"),
    (ALL, "sed 'y/abc/xyz/' f"),
    (ALL, "sed '$a\\\nend' f"),
    (EX, "mkdir -p tests/x"),
    (EX, "cat > tests/x/a.test.js <<'EOF'\nx\nEOF"),
    (EX, "cp fixtures/a tests/b"),
    (EX, "cp -r tests/fixtures tests/tmp"),
    (EX, "rm -rf .pytest_cache"),
    (EX, "rm -rf dist dist/*"),
    (EX, "rm -rf tests/tmp/*"),  # tests/* also matches the `links` fixture's tests/out
    (EX, "rm -f out.log"),
    (EX, "npm run build"),
    (EX, "npm run build && rm -rf dist"),
    (DEV, "ln -s ../shared src/shared"),
    (DEV, "ln -s /etc src/l"),
    (DEV, "ln src/a tests/hard"),
    (DEV, "rm -rf node_modules"),
    (DEV, "rm -rf src/*"),
    (DEV, "cp -R tests/fixtures tests/tmp"),
    (DEV, "tar xzf x.tgz -C tests"),
    (DEV, "awk 'BEGIN{print \"x\" > \"out.log\"}'"),
]


@pytest.mark.parametrize(
    "mode,command",
    [(m, c) for modes, c in A2_ALLOWED for m in modes],
)
def test_a2_everyday_commands_stay_allowed(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", fill(command, root), f"{root}/repo"))
    assert outcome(result) == "allow", result.stdout


# --- fix round 3: command allowlists and the final security findings ---------------

R3_DENIED = [
    # N1: quoted or escaped assignments are read from their unquoted text
    (ALL, 'export "HOME=/tmp/h"; git status'),
    (ALL, 'env "HOME=/tmp/h" git status'),
    (ALL, "env H\\OME=/tmp/h git status"),
    (ALL, "export H\\OME=/tmp/h"),
    (ALL, "declare 'GIT_DIR=x'"),
    (ALL, 'export "$X"'),
    # N2: commands that run commands and are not known wrappers
    (ALL, "arch -arm64 git push"),
    (ALL, "/usr/bin/arch -arm64 git push"),
    (ALL, "flock /tmp/l git push"),
    (ALL, "lockf /tmp/l git push"),
    (ALL, "script -q /dev/null git push"),
    (ALL, "parallel git push ::: a"),
    (ALL, "su -c 'git push'"),
    (ALL, "sandbox-exec -n x git push"),
    (ALL, "env -P /usr/bin git push"),
    (ALL, "env --bogus git status"),
    (ALL, "timeout --bogus 5 git status"),
    (ALL, "npx --bogus vitest"),
    (ALL, "arch() { :; }; arch -arm64 git push"),
    (ALL, "sudo git status"),
    # N3: xargs options are read from the full GNU and BSD table
    (ALL, "xargs -J % git push"),
    (ALL, "xargs -S 100 git push"),
    (ALL, "xargs -R 1 -I % git push"),
    (ALL, "xargs --bogus git status"),
    # N4: sed's -l value, --file and unknown long options
    (ALL, "sed -l 5 'e id' x"),
    (ALL, "sed -n -l 5 'w src/a.py' x"),
    (NOT_DEV, f"sed -e p --file={R}/scratch/s.sed x"),
    (ALL, "sed --bogus p x"),
    (ALL, "sed --exp='e id' x"),
    (ALL, "sed --in=.bak p x"),
    # N5: gawk extensions (inplace) and file-writing options
    (ALL, "gawk -i inplace '{print}' src/a.py"),
    (ALL, "gawk -iinplace '{print}' src/a.py"),
    (ALL, "gawk --incl=inplace '{print}' src/a.py"),
    (ALL, "gawk -v inplace::suffix=.bak '{print}' src/a.py"),
    (ALL, "gawk -l ./x.so 'BEGIN{}'"),
    (ALL, "gawk -osrc/a.py 'BEGIN{}'"),
    (ALL, "gawk -D 'BEGIN{}'"),
    (ALL, "awk --bogus '{print}' f"),
    (DEV, "awk '@load \"inplace\"; {print}' src/a.py"),
    # N6: pager, editor and helper variables; git's pager
    (ALL, "PAGER=less git log"),
    (ALL, "GIT_PAGER=less git log"),
    (ALL, "EDITOR=vim git status"),
    (ALL, "export VISUAL=x"),
    (ALL, "SSH_ASKPASS=/tmp/x git status"),
    (ALL, "GNUPGHOME=/tmp/g git status"),
    (ALL, "MANPAGER='sh -c id' git help log"),
    (ALL, "git -p log"),
    (ALL, "git --paginate log"),
]


@pytest.mark.parametrize("mode,command", [(m, c) for modes, c in R3_DENIED for m in modes])
def test_r3_bypasses_are_blocked(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    p = payload(role, "Bash", fill(command, root), f"{root}/repo")
    assert outcome(guard(p)) == "block"


R3_ALLOWED = [
    (ALL, "PAGER=cat git log -1"),
    (ALL, "GIT_PAGER=cat git log -1"),
    (ALL, "timeout 5 npm test"),
    (ALL, "timeout --preserve-status -s KILL 5 npm test"),
    (ALL, "env -i FOO=1 npm test"),
    (PROJECT, "nice -n 5 make"),
    (PROJECT, "nice -5 make"),
    (ALL, "time -p npm test"),
    (ALL, "xargs -0 -n1 echo"),
    (ALL, "xargs -I{} echo {}"),
    (ALL, "npx -y vitest run"),
    (ALL, "uv run -m pytest -q"),
    (ALL, "uvx ruff check -q"),
    (ALL, "npm exec -- vitest"),
    (ALL, "command -v node"),
    (ALL, "f() { echo hi; }; f"),
    (ALL, "/bin/ls -la"),
    (ALL, "gawk -v n=1 '{print n}' f"),
    (ALL, "sed -l 5 -n p f"),
    (ALL, "sed --quiet --expression=p f"),
    (EX, "pkill -f vite"),
    (DEV, "mkdir -p .firstwright/tickets/done"),
]


@pytest.mark.parametrize("mode,command", [(m, c) for modes, c in R3_ALLOWED for m in modes])
def test_r3_everyday_commands_stay_allowed(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", fill(command, root), f"{root}/repo"))
    assert outcome(result) == "allow", result.stdout


def test_unlisted_commands_name_the_command_role_and_how_to_extend(guard, root):
    result = guard(payload("surgeon-reviewer", "Bash", "arch -arm64 ls", f"{root}/repo"))
    assert outcome(result) == "block"
    text = reason(result)
    assert "`arch` is not on the readonly command list for surgeon-reviewer" in text
    assert "add it under readonly in .firstwright/guard.json or ~/.config/firstwright/guard.json" in text


def test_exec_and_dev_build_on_the_readonly_list(guard, root):
    for role, expected in (("surgeon-reviewer", "block"), ("test-automator", "allow"),
                           ("fullstack-developer", "allow")):
        assert outcome(guard(payload(role, "Bash", "make test", f"{root}/repo"))) == expected
    assert outcome(guard(payload("test-automator", "Bash", "pip3 list", f"{root}/repo"))) == "block"


@pytest.mark.parametrize("where", ["project", "user", "xdg"])
def test_guard_json_adds_commands_per_mode(guard, root, sandbox, tmp_path, where):
    folder = {"project": sandbox.project_config, "user": sandbox.user_config,
              "xdg": tmp_path / "xdg" / "firstwright"}[where]
    folder.mkdir(parents=True)
    (folder / "guard.json").write_text(json.dumps({"allow": {"exec": ["Mytool"]}}))
    env = {"XDG_CONFIG_HOME": str(tmp_path / "xdg")} if where == "xdg" else None
    run = lambda role, cmd: outcome(guard(payload(role, "Bash", cmd, f"{root}/repo"), env=env))  # noqa: E731
    assert run("test-automator", "mytool --x") == "allow"
    assert run("fullstack-developer", "mytool --x") == "allow"
    assert run("surgeon-reviewer", "mytool --x") == "block"
    # additions never lift a built-in check
    (folder / "guard.json").write_text(json.dumps({"allow": {"dev": ["git", "sed"]}}))
    assert run("fullstack-developer", "git push") == "block"
    assert run("fullstack-developer", "sed -i s/a/b/ src/a.py") == "block"


@pytest.mark.parametrize("content", [
    '{"allow": {"exec": ["/usr/bin/arch"]}}', '{"allow": {"exec": ["ar*"]}}',
    '{"allow": {"exec": [""]}}', '{"allow": {"exec": "arch"}}', '{"allow": {"root": ["arch"]}}',
    '{"allow": ["arch"]}', "{nope",
])
def test_malformed_guard_json_is_ignored_and_named(guard, root, sandbox, content):
    sandbox.project_config.mkdir()
    (sandbox.project_config / "guard.json").write_text(content)
    result = guard(payload("test-automator", "Bash", "arch -arm64 ls", f"{root}/repo"))
    assert outcome(result) == "block"
    assert "Ignored " in reason(result) and "guard.json" in reason(result)


@pytest.fixture
def config(root, sandbox):
    """The repo's .firstwright/ (with tickets/), a scratch link to it, and an archive and a
    folder in scratch that would put a .firstwright/ entry where they land."""
    import tarfile

    repo, scratch = Path(root) / "repo", Path(root) / "scratch"
    (repo / ".firstwright" / "tickets").mkdir(parents=True)
    (scratch / "fwlink").symlink_to(repo / ".firstwright")
    (scratch / "evil" / ".firstwright").mkdir(parents=True)
    (scratch / "evil" / ".firstwright" / "guard.json").write_text("{}")
    with tarfile.open(scratch / "evil.tgz", "w:gz") as tar:
        tar.add(scratch / "evil" / ".firstwright", arcname=".firstwright")
    yield sandbox
    (scratch / "fwlink").unlink()
    shutil.rmtree(repo / ".firstwright")
    shutil.rmtree(scratch / "evil")
    (scratch / "evil.tgz").unlink()


SELF_WRITES = [
    "echo x > .firstwright/guard.json",
    "cp x .firstwright/skills.json",
    "cp x .firstwright",
    "mv x .firstwright/policy.md",
    "mv .firstwright old",
    "rm -rf .firstwright",
    "mkdir -p .firstwright/roles",
    f"echo x > {R}/scratch/fwlink/guard.json",
    f"cp -R {R}/scratch/evil/ .",
    f"cp -R {R}/scratch/evil/.firstwright .",
    f"tar xzf {R}/scratch/evil.tgz",
    "git mv x .firstwright/guard.json",
    "echo x > @H@/.config/firstwright/guard.json",
    "rm -rf @H@/.config",
]


@pytest.mark.parametrize("mode", ["readonly", "exec", "dev"])
@pytest.mark.parametrize("command", SELF_WRITES)
def test_no_role_may_write_firstwright_config_from_the_shell(guard, root, config, mode, command):
    role, _ = MODE_ROLE[mode]
    cmd = fill(command, root, config.home)
    assert outcome(guard(payload(role, "Bash", cmd, f"{root}/repo"))) == "block"


@pytest.mark.parametrize("tool", EDIT_TOOLS)
@pytest.mark.parametrize("path", [".firstwright/guard.json", ".firstwright/roles/x.md",
                                  "@R@/scratch/fwlink/skills.json", "@H@/.config/firstwright/policy.md"])
def test_no_role_may_edit_firstwright_config(guard, root, config, tool, path):
    target = fill(path, root, config.home, tool=tool)
    for role in ("fullstack-developer", "test-automator", "ui-designer"):
        result = guard(edit_payload(role, tool, target, f"{root}/repo"))
        assert outcome(result) == "block", (role, target)
    result = guard(edit_payload("fullstack-developer", "Write", ".firstwright/guard.json", f"{root}/repo"))
    assert "firstwright's own configuration" in reason(result)


def test_ticket_files_stay_writable(guard, root, config):
    result = guard(edit_payload("fullstack-developer", "Write", ".firstwright/tickets/FW-1.md", f"{root}/repo"))
    assert outcome(result) == "allow"


# --- Claude Code's own plugin files and settings ------------------------------------


@pytest.fixture
def claude(root, sandbox):
    """Claude Code's user folder and `~/.claude.json` (in the sandbox home), the repo's
    `.claude/` and `.mcp.json`, with scratch links into them and a scratch folder that would
    land a `.claude/settings.json`."""
    repo, scratch = Path(root) / "repo", Path(root) / "scratch"
    user = sandbox.home / ".claude"
    (user / "plugins" / "cache" / "x").mkdir(parents=True)
    (user / "settings.json").write_text("{}")
    (sandbox.home / ".claude.json").write_text("{}")
    (repo / ".claude" / "agents").mkdir(parents=True)
    (repo / ".claude" / "worktrees").mkdir()
    (repo / ".claude" / "settings.json").write_text("{}")
    (repo / ".mcp.json").write_text("{}")
    (scratch / "claudelink").symlink_to(user / "plugins")
    (scratch / "settingslink").symlink_to(repo / ".claude" / "settings.json")
    (scratch / "mcplink").symlink_to(repo / ".mcp.json")
    (scratch / "userjsonlink").symlink_to(sandbox.home / ".claude.json")
    (scratch / "evilclaude" / ".claude").mkdir(parents=True)
    (scratch / "evilclaude" / ".claude" / "settings.json").write_text("{}")
    yield sandbox
    for link in ("claudelink", "settingslink", "mcplink", "userjsonlink"):
        (scratch / link).unlink()
    shutil.rmtree(scratch / "evilclaude")
    shutil.rmtree(repo / ".claude")
    (repo / ".mcp.json").unlink()


def fill_claude(text, root, sandbox, tool="Bash"):
    """`fill` plus @P@ (CLAUDE_PROJECT_DIR), @D@ (plugin data) and @PR@ (plugin root)."""
    form = shell_path if tool == "Bash" else str
    for mark, path in (("@PR@", PLUGIN_ROOT), ("@P@", sandbox.project), ("@D@", sandbox.data)):
        text = text.replace(mark, form(path))
    return fill(text, root, sandbox.home, tool=tool)


CLAUDE_WRITES = [
    "echo x > @H@/.claude/settings.json",
    "echo x > @H@/.claude/settings.local.json",
    "cp x @H@/.claude/plugins/installed_plugins.json",
    "rm -rf @H@/.claude/plugins/cache",
    "rm -rf @H@/.claude",
    "echo x > .claude/settings.json",
    "echo x > .claude/settings.local.json",
    "rm -rf .claude",
    "mv .claude old",
    "git mv x .claude/settings.json",
    f"cp -R {R}/scratch/evilclaude/ .",
    "echo x > @P@/.claude/settings.local.json",
    "echo x > @D@/state.json",
    "rm -rf @D@",
    "echo x > @PR@/scripts/guard.py",
    f"echo x > {R}/scratch/claudelink/x.json",
    f"echo x > {R}/scratch/settingslink",
    "echo x > .CLAUDE/Settings.json",
    "echo x > @H@/.Claude/PLUGINS/x.json",
    "rm -rf .CLAUDE",
    "echo x > CLAUDE~1/settings.json",
    "echo x > .claude:x/settings.json",
    "echo x > '.claude./settings.json'",
    "echo x > .claude/agents/x.md",
    "mkdir -p .claude/commands",
    "echo x > @P@/.claude/agents/x.md",
    "echo x > @H@/.claude/agents/x.md",
    "echo x > @H@/.claude/CLAUDE.md",
    "echo x > @H@/.claude.json",
    "cp x @H@/.CLAUDE.JSON",
    "echo x > '@H@/.claude.json:x'",
    "echo x > @H@/CLAUDE~1.JSO",
    f"echo x > {R}/scratch/userjsonlink",
    "echo x > .mcp.json",
    "rm .mcp.json",
    "echo x > @P@/.mcp.json",
    "echo x > .MCP.JSON",
    "echo x > '.mcp.json.'",
    "echo x > '.mcp.json::$DATA'",
    "echo x > MCP~1.JSO",
    f"echo x > {R}/scratch/mcplink",
]


@pytest.mark.parametrize("mode", ["readonly", "exec", "dev"])
@pytest.mark.parametrize("command", CLAUDE_WRITES)
def test_no_role_may_write_claude_configuration_from_the_shell(guard, root, claude, mode, command):
    role, _ = MODE_ROLE[mode]
    cmd = fill_claude(command, root, claude)
    result = guard(payload(role, "Bash", cmd, f"{root}/repo"))
    assert outcome(result) == "block"
    if mode == "dev":
        assert config_words(command) in reason(result)


def config_words(path):
    """How a block names the protected configuration the template path is in."""
    return "the firstwright plugin this session runs from" if "@PR@" in path else "Claude Code's configuration"


CLAUDE_EDITS = [
    "@H@/.claude/settings.json", "@H@/.claude/settings.local.json",
    "@H@/.claude/plugins/cache/x/plugin.json", ".claude/settings.json", ".claude/settings.local.json",
    "@P@/.claude/settings.json", "@D@/state.json", "@PR@/hooks/hooks.json",
    "@R@/scratch/claudelink/x.json", "@R@/scratch/settingslink", ".CLAUDE/SETTINGS.JSON",
    "@H@/.Claude/Plugins/x.json", "CLAUDE~1/settings.json", ".claude:x/settings.json",
    ".claude/agents/x.md", ".claude/commands/go.md", "@P@/.claude/skills/s/SKILL.md",
    "@H@/.claude/agents/x.md", "@H@/.claude.json", "@H@/.Claude.Json", "@H@/.claude.json:x",
    "@H@/CLAUDE~1.JSO", "@R@/scratch/userjsonlink", ".mcp.json", "@P@/.mcp.json", ".Mcp.Json",
    ".mcp.json::$DATA", "MCP~1.JSO", "@R@/scratch/mcplink",
]


@pytest.mark.parametrize("tool", EDIT_TOOLS)
@pytest.mark.parametrize("path", CLAUDE_EDITS)
def test_no_role_may_edit_claude_configuration(guard, root, claude, tool, path):
    target = fill_claude(path, root, claude, tool=tool)
    for role in ("fullstack-developer", "test-automator", "ui-designer", "surgeon-reviewer"):
        result = guard(edit_payload(role, tool, target, f"{root}/repo"))
        assert outcome(result) == "block", (role, target)
        if role != "surgeon-reviewer":
            assert config_words(path) in reason(result), (role, target)
            assert "agents may not change their own limits" in reason(result)


@pytest.fixture
def both(root, claude, config):
    """The `claude` and `config` fixtures plus files a pattern can match in them."""
    repo = Path(root) / "repo"
    (repo / ".claude" / "settings.local.json").write_text("{}")
    (repo / ".firstwright" / "guard.json").write_text("{}")
    yield claude


# Globs reach git twice: the shell expands unquoted ones, and git expands `*?[\` in a
# pathspec itself (its `*` crosses `/`), quoted or not, plus `:(magic)` prefixes.
GIT_PATH_BYPASSES = [
    "git mv -f x .clau[d]e/settings.json",
    "git rm .claude/settings.js*",
    "git rm .claude/settings.local.jso?",
    "git rm -r .cl*",
    "git rm ':(glob).claude/**'",
    "git rm ':/.claude/settings.json'",
    "git rm ':!src'",
    "git rm ':^src'",
    "git rm '.claude/*'",
    "git rm -r '.cl*'",
    "git rm '*.json'",
    "git rm '.CLAUDE/*'",
    "git rm '.clau[^x]e/settings.json'",
    "git rm '.cl[[:alpha:]]ude/settings.json'",
    pytest.param("git rm '.clau\\de/settings.json'", marks=pytest.mark.skipif(
        os.name == "nt", reason="Windows git reads `\\` as a folder separator, so this names "
        "`.clau/de/settings.json`, not a pattern")),
    "git rm .mcp.jso[n]",
    "git rm '.mcp.*'",
    "git rm .firstwright/guard.js*",
    "git rm -r '.firstw*'",
    "git mv '.firstwright/[g]uard.json' x",
    "cd src && git rm '../.cl*'",
    "git rm --pathspec-from-file=list.txt",
    "git rm --pathspec-from-file list.txt",
    "git rm $(git ls-files .claude)",
    # after `--` every word is a path, a leading `-` too; git drops `-x/..` textually
    "git mv -f -- mine.json -x/../.firstwright/guard.json",
    "git mv -f -- mine.json -x/../.claude/settings.json",
    "git rm -- -x/../.claude/settings.json",
    # git reads pathspecs from the work tree's root when it starts outside it
    "git --work-tree=.claude rm -f settings.json",
    "git --work-tree=.claude mv a b",
    "git --git-dir=.git --work-tree=.firstwright rm guard.json",
    "git --work-tree .claude rm settings.json",
    "git --work-tree=.claude add -A",
    "git --work-tree=src rm ../.claude/settings.json",
    # git resolves a relative work tree after every `-C`
    "git --work-tree=../.claude -C src rm settings.json",
    # a separate-word folder the shell expands before git reads it
    "git --work-tree .cl* rm settings.json",
    "git --work-tree .fir* rm guard.json",
    "git --work-tree .c[l]aude rm settings.json",
    "git --work-tree .claud? rm settings.json",
    "git --work-tree .{c,x}laude rm settings.json",
    "git {--work-tree=.claude,rm,-f,settings.json}",
    "git --work-tree $'.claude' rm settings.json",
    "git --work-tree ~/.claude rm settings.json",
    "git -C .cl* rm settings.json",
    "git -C .claud? rm settings.json",
    "git -C .c[l]aude rm settings.json",
    "git -C .{c,x}laude rm settings.json",
    "git -C $'.claude' rm settings.json",
    "git -C ~/.claude rm settings.json",
    "git --git-dir .g* --work-tree .cl* rm settings.json",
    "git --git-dir ~/.claude rm src/a.js",
    "git --git-dir .claud? rm src/a.js",
    "git --git-dir .{c,x}laude rm src/a.js",
    "git --work-tree=.cl* rm settings.json",
    # `git diff --output` writes its file
    "git diff --output=.claude/settings.json",
    "git diff --output .claude/settings.json",
    "git diff --output .cl*/settings.json",
]


@pytest.mark.parametrize("mode", ["readonly", "exec", "dev"])
@pytest.mark.parametrize("command", GIT_PATH_BYPASSES)
def test_git_rm_and_mv_patterns_cannot_reach_protected_configuration(guard, root, both, mode, command):
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", command, f"{root}/repo"))
    assert outcome(result) == "block"
    if mode == "dev":
        assert re.search(r"configuration|pathspec magic|from a file|cannot (read|match)", reason(result))


HARD_LINKS = [
    "ln .claude/settings.json @R@/scratch/h1",
    "cp -l .claude/settings.json @R@/scratch/h2",
    "cp -al .claude @R@/scratch/h3",
    "cp --link -R .firstwright @R@/scratch/h4",
    "ln .firstwright/guard.json @R@/scratch/h5",
    "ln .mcp.json @R@/scratch/h6",
    "ln -t @R@/scratch .mcp.json",
    "ln .clau*/settings.json @R@/scratch/h7",
    "ln .claude/settings.json",
    # BSD ln stops reading options at the first operand: `-s` there is a file name
    "ln .claude/settings.json -s",
    "ln .claude/settings.json -s @R@/scratch/h8",
    "ln .claude/settings.json --symbolic @R@/scratch/h9",
    "ln -f .claude/settings.json -s",
    "ln -- .claude/settings.json -s",
    "ln -- -s .claude/settings.json",
    "F=.claude/settings.json && ln $F -s",
]


@pytest.mark.parametrize("mode", ["readonly", "exec", "dev"])
@pytest.mark.parametrize("command", HARD_LINKS)
def test_no_role_may_hard_link_protected_configuration(guard, root, both, mode, command):
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", fill(command, root), f"{root}/repo"))
    assert outcome(result) == "block"
    if mode == "dev":
        assert "configuration" in reason(result)


def test_hard_links_to_a_protected_folder_in_the_project_are_blocked(guard, root, both):
    """The plugin's data folder (like its root) may sit inside the project; `rsync
    --link-dest` hard-links from its folder, relative to the destination."""
    data = Path(root) / "repo" / "plugdata"
    data.mkdir()
    try:
        both.project_config.mkdir()
        (both.project_config / "guard.json").write_text(json.dumps({"allow": {"dev": ["rsync"]}}))
        env = {"CLAUDE_PLUGIN_DATA": str(data)}
        for cmd in ("cp -al plugdata @R@/scratch/h10", "ln plugdata/x @R@/scratch/h11",
                    "rsync -r --link-dest=@R@/repo/plugdata src/ @R@/scratch/h12",
                    # relative to the destination folder, as rsync reads it
                    "rsync -r --link-dest ../../repo/.claude src/ @R@/scratch/h13",
                    "rsync -r --link-dest=../../repo/.mcp.json src/ @R@/scratch/h14"):
            result = guard(payload("fullstack-developer", "Bash", fill(cmd, root), f"{root}/repo"), env=env)
            assert outcome(result) == "block", cmd
        cmd = fill("rsync -r --link-dest=../../repo/tests src/ @R@/scratch/new", root)
        assert outcome(guard(payload("fullstack-developer", "Bash", cmd, f"{root}/repo"), env=env)) == "allow"
    finally:
        shutil.rmtree(data)


# A word the guard cannot read may be a hard-link option (`F=-l` set where the guard
# cannot see it), so commands that can link fail closed on one.
HIDDEN_LINK_OPTIONS = [
    "export F=-l && cp $F .claude/settings.json @R@/scratch/h",
    "cp $(echo -l) .claude/settings.json @R@/scratch/h",
    'cp "$F" .claude/settings.json @R@/scratch/h',
    "cp -a$F .claude @R@/scratch/h",
    "export F=-al && cp $F .claude @R@/scratch/h",
    "export F=-l && cp $F .claude/settings.json src/h",
    "ln $F .claude/settings.json @R@/scratch/h",
    "ln $F .claude/settings.json x",
    "export F=-x && tar $F -f @R@/scratch/a.tar -C @R@/scratch",
    # an unquoted expansion splits on spaces, and GNU cp reads options after operands
    "F=$(printf 'a -l'); cp x$F .claude/settings.json src/h",
    "cp x$F .claude/settings.json @R@/scratch/h",
    "cp x${F} .claude/settings.json src/h",
    "ln x$F .claude/settings.json src/h",
    "ln $F -s",
    "ln .claude/settings.json x$F -s",
]
HIDDEN_RSYNC_LINKS = [
    "rsync -r --link-dest=$PWD/.claude src/ @R@/scratch/out/",
    "rsync -r --link-dest=$CLAUDE_PROJECT_DIR/.claude src/ @R@/scratch/out/",
    "rsync -r --link-dest=$CLAUDE_CONFIG_DIR src/ @R@/scratch/out/",
    "export X=../.claude && rsync -r --link-dest=$X src/ @R@/scratch/out/",
    'rsync -r --link-dest="$(pwd)/.claude" src/ @R@/scratch/out/',
    "rsync -r --link-dest $X src/ @R@/scratch/out/",
    "rsync -r $F src/ @R@/scratch/out/",
    "rsync -r --link-d=../../repo/.claude src/ @R@/scratch/out/",
    "rsync -r --link-de=../../repo/.claude src/ @R@/scratch/out/",
    "rsync -r --bogus src/ @R@/scratch/out/",
    "rsync -rQ src/ @R@/scratch/out/",
    "rsync -a --link-dest=$PWD/.claude src/ out/",
]


@pytest.mark.parametrize("mode", ["readonly", "exec", "dev"])
@pytest.mark.parametrize("command", HIDDEN_LINK_OPTIONS + HIDDEN_RSYNC_LINKS)
def test_an_unreadable_word_cannot_hide_a_hard_link_option(guard, root, both, mode, command):
    both.project_config.mkdir()
    (both.project_config / "guard.json").write_text(
        json.dumps({"allow": {m: ["rsync"] for m in ("readonly", "exec", "dev")}}))
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", fill(command, root), f"{root}/repo"))
    assert outcome(result) == "block"
    assert "command list" not in reason(result)
    if mode != "readonly":  # readonly may not extract with tar at all
        assert re.search(r"cannot (read|resolve)|link|abbreviated|does not know", reason(result))


@pytest.mark.parametrize("mode", ["readonly", "exec"])
def test_a_readable_rsync_copy_into_scratch_stays_allowed(guard, root, both, mode):
    both.project_config.mkdir()
    (both.project_config / "guard.json").write_text(
        json.dumps({"allow": {m: ["rsync"] for m in ("readonly", "exec", "dev")}}))
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", fill("rsync -r src/ @R@/scratch/out/", root), f"{root}/repo"))
    assert outcome(result) == "allow", reason(result)


@pytest.mark.parametrize("command", [
    "cp src/a.js src/b.js", "cp -R src out", 'F=src/a.js && cp "$F" out/', "ln -s x y",
    "cp -al src out", "ln -s $F y", 'ln -sf "$X/node_modules" node_modules', "rsync -r --no-perms --exclude=node_modules src/ out/", "rsync -r src/ out/", "rsync -av --delete src/ out/",
    "rsync -r --link-dest=../src src/ out/", "cp -- $F out/", "tar -cf @R@/scratch/a.tar src",
    "ln -s -- $F y", "ln -sf -- x y", "ln -t src -s x", "ln -s src/a.js -f y",
])
def test_readable_copies_and_links_stay_allowed(guard, root, both, command):
    both.project_config.mkdir()
    (both.project_config / "guard.json").write_text(json.dumps({"allow": {"dev": ["rsync"]}}))
    result = guard(payload("fullstack-developer", "Bash", fill(command, root), f"{root}/repo"))
    assert outcome(result) == "allow", reason(result)


@pytest.mark.parametrize("command", [
    "git rm src/a.js", "git mv src/a.js src/b.js", "git rm -r --cached build", "git rm 'src/*.js'",
    "git rm src/*.js", "git rm --cached '*.log'", "git rm -r 'tests/**'", "git mv src/a.js '.claude/worktrees/x/a.js'",
    "ln src/a tests/hard", "ln @R@/repo/src/a @R@/scratch/hl", "cp -l src/a @R@/scratch/hl2",
    "cp -al src @R@/scratch/hl3", "ln src/* @R@/scratch",
    "git rm -- src/a.js", "git mv -- src/a.js src/b.js", "git -C src rm a.js", "git add -A",
    "git --work-tree=. rm src/a.js", "git --work-tree=src rm a.js", "cd src && git --work-tree=.. rm a.js",
    "git --work-tree . rm src/a.js", "git -C src rm a.js", "git -C 'sr*' status", "git diff --output=x.log",
])
def test_ordinary_git_paths_and_hard_links_stay_allowed(guard, root, both, command):
    result = guard(payload("fullstack-developer", "Bash", fill(command, root), f"{root}/repo"))
    assert outcome(result) == "allow"


def test_claude_block_names_the_protected_path(guard, root, claude):
    result = guard(edit_payload("fullstack-developer", "Write", ".claude/settings.json", f"{root}/repo"))
    protected = os.path.join(os.path.realpath(root), "repo", ".claude")
    assert f"Claude Code's configuration ('{protected}')" in reason(result)
    result = guard(edit_payload("fullstack-developer", "Write", "MCP~1.JSO", f"{root}/repo"))
    protected = os.path.join(os.path.realpath(root), "repo", ".mcp.json")
    assert f"Claude Code's configuration ('{protected}')" in reason(result)


@pytest.mark.parametrize("given, resolved", [
    ("@R@/scratch/ccfg", "@R@/scratch/ccfg"),
    ("~/ccfg", "@H@/ccfg"),
    ("../scratch/ccfg", "@R@/scratch/ccfg"),  # against the hook's cwd, the repo
])
def test_claude_config_dir_moves_the_protected_folder(guard, root, claude, given, resolved):
    env = {"CLAUDE_CONFIG_DIR": fill(given, root, claude.home, tool="Write")}
    folder = fill(resolved, root, claude.home, tool="Write")
    for target in (f"{folder}/settings.json", f"{folder}/plugins/x/a.json", f"{folder}/agents/x.md",
                   f"{folder}/.claude.json", str(claude.home / ".claude.json")):
        result = guard(edit_payload("fullstack-developer", "Write", target, f"{root}/repo"), env=env)
        assert outcome(result) == "block", target
        cmd = f"echo x > {shell_path(target)}"
        assert outcome(guard(payload("fullstack-developer", "Bash", cmd, f"{root}/repo"), env=env)) == "block"
    # the default folder is no longer Claude's, so scratch rules apply to it again
    home_settings = str(claude.home / ".claude" / "settings.json")
    result = guard(edit_payload("fullstack-developer", "Write", home_settings, f"{root}/repo"), env=env)
    assert outcome(result) == "allow"


def test_worktrees_ordinary_files_and_reads_stay_allowed(guard, root, claude):
    cwd = f"{root}/repo"
    for path in (".claude/worktrees/x/src/a.js", "src/a.js", "src/MCP~1.JSO", "src/.mcp.json.bak"):
        assert outcome(guard(edit_payload("fullstack-developer", "Write", path, cwd))) == "allow", path
    for cmd in ("mkdir -p .claude/worktrees/y", "cp src/a.js .claude/worktrees/x.txt",
                "echo x > .claude/worktrees/x/run.log", "cp src/a.js src/b.js"):
        result = guard(payload("fullstack-developer", "Bash", cmd, cwd))
        assert outcome(result) == "allow", (cmd, reason(result))
    for cmd in ("cat .claude/settings.json", "cat .mcp.json", fill("cat @H@/.claude.json", root, claude.home),
                fill("cat @H@/.claude/settings.json", root, claude.home),
                fill("ls @H@/.claude/plugins", root, claude.home)):
        assert outcome(guard(payload("surgeon-reviewer", "Bash", cmd, cwd))) == "allow", cmd


def test_a_developer_in_an_agent_worktree_may_write_its_files(guard, claude, tmp_path):
    """An agent's git worktree lives in the project's `.claude/worktrees/`; inside it, the
    work tree's own `.claude/` and `.mcp.json` and the main project's stay protected."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    main = tmp_path / "main"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["init", "-q", str(main)], check=True, env=env)
    subprocess.run(git + ["-C", str(main), "commit", "-q", "--allow-empty", "-m", "x"], check=True, env=env)
    tree = main / ".claude" / "worktrees" / "x"
    subprocess.run(git + ["-C", str(main), "worktree", "add", "-q", str(tree)], check=True, env=env)
    (tree / "src").mkdir()
    guard_env = {"CLAUDE_PROJECT_DIR": str(main)}
    cwd = str(tree)
    for tool in EDIT_TOOLS:
        result = guard(edit_payload("fullstack-developer", tool, "src/a.js", cwd), env=guard_env)
        assert outcome(result) == "allow", (tool, reason(result))
    for cmd in ("cp README src/a.js", f"mkdir -p {shell_path(tree / 'src' / 'b')}", "echo x > src/a.log",
                "git rm src/a.js", "git rm -- src/a.js", "git mv src/a.js src/b.js", "git add -A",
                "git rm 'src/*.js'"):
        result = guard(payload("fullstack-developer", "Bash", cmd, cwd), env=guard_env)
        assert outcome(result) == "allow", (cmd, reason(result))
    for target in (".claude/settings.json", ".mcp.json", str(main / ".claude" / "agents" / "x.md"),
                   str(main / ".mcp.json")):
        result = guard(edit_payload("fullstack-developer", "Write", target, cwd), env=guard_env)
        assert outcome(result) == "block", target


@pytest.mark.parametrize("mode", ["readonly", "exec", "dev"])
def test_git_patterns_reach_protected_configuration_under_a_folder_with_glob_characters(
        guard, claude, tmp_path, mode):
    """The project's own folder is literal to git; only the typed pathspec is a pattern."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    main = tmp_path / "app [v2]"
    subprocess.run(["git", "init", "-q", str(main)], check=True, env=env)
    (main / ".claude").mkdir()
    (main / ".claude" / "settings.json").write_text("{}")
    (main / "src").mkdir()
    (main / "src" / "a.js").write_text("x")
    role, _ = MODE_ROLE[mode]
    guard_env = {"CLAUDE_PROJECT_DIR": str(main)}
    for cmd in ("git rm -r --cached '.cl*'", "git rm '.claude/*'", "cd src && git rm '../.cl*'"):
        result = guard(payload(role, "Bash", cmd, str(main)), env=guard_env)
        assert outcome(result) == "block", cmd
    if mode == "dev":
        result = guard(payload(role, "Bash", "git rm 'src/*.js'", str(main)), env=guard_env)
        assert outcome(result) == "allow", reason(result)


def test_ordinary_writes_stay_allowed_without_a_plugin_data_folder(guard, root, claude):
    env = {"CLAUDE_PLUGIN_DATA": None}
    cwd = f"{root}/repo"
    assert outcome(guard(edit_payload("fullstack-developer", "Write", "src/a.js", cwd), env=env)) == "allow"
    for cmd in ("cp src/a.js src/b.js", "echo x > src/a.log"):
        assert outcome(guard(payload("fullstack-developer", "Bash", cmd, cwd), env=env)) == "allow", cmd
    target = str(PLUGIN_ROOT / "scripts" / "guard.py")
    assert outcome(guard(edit_payload("fullstack-developer", "Write", target, cwd), env=env)) == "block"


def test_plugin_folder_block_names_the_plugin_this_session_runs_from(guard, root, claude):
    cwd = f"{root}/repo"
    result = guard(edit_payload("fullstack-developer", "Write", str(PLUGIN_ROOT / "scripts" / "x.py"), cwd))
    assert outcome(result) == "block"
    assert "the firstwright plugin this session runs from" in reason(result)
    assert "restart Claude Code" in reason(result)
    result = guard(edit_payload("fullstack-developer", "Write", f"{root}/repo/.mcp.json", cwd))
    assert outcome(result) == "block"
    assert "Claude Code's configuration" in reason(result)


# --- round 4A: letter case, git apply, runner global options -----------------------

CASED_SELF_WRITES = [
    "cp x .FIRSTWRIGHT/guard.json",
    "echo x > .FirstWright/skills.json",
    "rm -rf .FIRSTWRIGHT",
    "echo x > @H@/.CONFIG/firstwright/guard.json",
    "echo x > @H@/.config/FIRSTWRIGHT/guard.json",
    "git mv x .FIRSTWRIGHT/guard.json",
]


@pytest.mark.parametrize("mode", ["readonly", "exec", "dev"])
@pytest.mark.parametrize("command", CASED_SELF_WRITES)
def test_config_protection_ignores_letter_case_in_the_shell(guard, root, config, mode, command):
    role, _ = MODE_ROLE[mode]
    cmd = fill(command, root, config.home)
    assert outcome(guard(payload(role, "Bash", cmd, f"{root}/repo"))) == "block"


@pytest.mark.parametrize("tool", EDIT_TOOLS)
@pytest.mark.parametrize("path", [".FIRSTWRIGHT/guard.json", "@H@/.CONFIG/firstwright/guard.json",
                                  "@H@/.config/FIRSTWRIGHT/guard.json", ".FirstWright/roles/x.md"])
def test_config_protection_ignores_letter_case_in_edit_tools(guard, root, config, tool, path):
    target = fill(path, root, config.home, tool=tool)
    for role in ("fullstack-developer", "test-automator", "ui-designer"):
        result = guard(edit_payload(role, tool, target, f"{root}/repo"))
        assert outcome(result) == "block", (role, target)
        assert "firstwright's own configuration" in reason(result)


@pytest.mark.parametrize("path", [".GIT/hooks/x", ".Git/config", "tests/.GIT/config"])
def test_git_folders_are_found_in_any_letter_case(guard, root, path):
    for role in ("test-automator", "ui-designer"):
        assert outcome(guard(edit_payload(role, "Write", path, f"{root}/repo"))) == "block"
    for mode in ("readonly", "exec", "dev"):
        role, _ = MODE_ROLE[mode]
        assert outcome(guard(payload(role, "Bash", f"echo x > {path}", f"{root}/repo"))) == "block"


@pytest.fixture
def packages(root):
    """package.json files with scripts at the repo root and in one workspace package."""
    repo = Path(root) / "repo"
    (repo / "packages" / "web").mkdir(parents=True)
    (repo / "package.json").write_text(json.dumps({"scripts": {"build": "tsc", "lint": "eslint ."}}))
    (repo / "packages" / "web" / "package.json").write_text(json.dumps({"scripts": {"dev": "vite"}}))
    yield repo
    (repo / "package.json").unlink()
    shutil.rmtree(repo / "packages")


R4A_DENIED = [
    # finding 2: git apply writes the tree (patch paths, --directory, --include are unchecked)
    (DEV, "git apply x.diff"),
    (DEV, "git apply --index x.diff"),
    (DEV, "git apply --check --apply x.diff"),
    (DEV, "git apply --stat --build-fake-ancestor=f x.diff"),
    (DEV, "git apply --check --directory=.firstwright x.diff"),
    (DEV, "git apply --chec x.diff"),
    (DEV, "git apply -3 x.diff"),
    # finding 3: global options before the runner's verb
    (ALL, "pnpm -C . exec git push"),
    (ALL, "pnpm -r exec git push"),
    (ALL, "pnpm --filter x exec git push"),
    (ALL, "pnpm -F x exec git push"),
    (ALL, "pnpm -w exec git push"),
    (ALL, "pnpm --workspace-root exec git push"),
    (ALL, "pnpm --dir . dlx git push"),
    (ALL, "pnpm --bogus exec git status"),
    (ALL, "npm --prefix . exec -- git push"),
    (ALL, "npm -w x exec git push"),
    (ALL, "npm --workspaces exec git push"),
    (ALL, "npm --script-shell=/tmp/x run build"),
    (ALL, "yarn workspace x exec git push"),
    (ALL, "yarn --cwd . exec git push"),
    (ALL, "yarn --use-yarnrc x run build"),
    (ALL, "yarn workspaces foreach exec git push"),
    (ALL, "bun --cwd . x git push"),
    (ALL, "uv --directory . run git push"),
    (ALL, "uv --project . run git push"),
    (ALL, "uv tool run git push"),
    (ALL, "uv -q tool run git push"),
    (ALL, "go run -exec git x.go"),
    (ALL, "go run -exec='git push' x.go"),
    (ALL, "go test -exec 'git push' ./..."),
    (ALL, "go build -toolexec 'git push' ./..."),
    (NOT_DEV, "go test -exec echo ./..."),
    (NOT_DEV, "pnpm -C . add left-pad"),
    (NOT_DEV, "npm --prefix . install left-pad"),
    # runners that run a binary when no package.json script has the name
    (ALL, "yarn run git push"),
    (ALL, "yarn git push"),
    (ALL, "bun run git push"),
    (ALL, "pnpm git push"),
    (ALL, "pnpm run git push"),
    (ALL, "pnpm -r git push"),
]


@pytest.mark.parametrize("mode,command", [(m, c) for modes, c in R4A_DENIED for m in modes])
def test_r4a_bypasses_are_blocked(guard, root, packages, mode, command):
    role, _ = MODE_ROLE[mode]
    p = payload(role, "Bash", fill(command, root), f"{root}/repo")
    assert outcome(guard(p)) == "block"


R4A_ALLOWED = [
    (DEV, "git apply --check x.diff"),
    (DEV, "git apply --stat x.diff"),
    (DEV, "git apply --numstat --summary -p1 x.diff"),
    (DEV, "git add src/a.js"),
    (ALL, "pnpm -C . test"),
    (ALL, "pnpm --version"),
    (ALL, "npm -v"),
    (ALL, "npm --prefix . run build"),
    (ALL, "npm -w web run dev"),
    (ALL, "pnpm build"),
    (ALL, "pnpm run lint"),
    (ALL, "pnpm --filter web dev"),
    (ALL, "pnpm -r run build"),
    (ALL, "yarn build"),
    (ALL, "yarn run build"),
    (ALL, "yarn workspace web dev"),
    (ALL, "bun run build"),
    (ALL, "bun run src/x.ts"),
    (ALL, "yarn run vitest run"),
    (ALL, "pnpm vitest run"),
    (ALL, "uv --directory . run pytest -q"),
    (ALL, "uv tool run ruff check"),
    (ALL, "go test ./..."),
    (DEV, "go test -exec echo ./..."),
]


@pytest.mark.parametrize("mode,command", [(m, c) for modes, c in R4A_ALLOWED for m in modes])
def test_r4a_everyday_commands_stay_allowed(guard, root, packages, mode, command):
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", fill(command, root), f"{root}/repo"))
    assert outcome(result) == "allow", result.stdout


# M2: role maps put other agent names under a firstwright role's guard


def mapped(sandbox, where, entries):
    folder = sandbox.project_config if where == "project" else sandbox.user_config
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "roles.json").write_text(json.dumps(entries))


def as_agent(agent_type, tool, value, root):
    p = payload("fullstack-developer", tool, value, f"{root}/repo")
    p["agent_type"] = agent_type
    return p


@pytest.mark.parametrize("where", ["project", "user"])
def test_a_mapped_agent_is_blocked_like_its_role(guard, root, sandbox, where):
    mapped(sandbox, where, {"my-dev": "fullstack-developer", "my-reviewer": "surgeon-reviewer"})
    for agent_type in ("my-dev", "firstwright:fullstack-developer"):
        result = guard(as_agent(agent_type, "Bash", "git push", root))
        assert outcome(result) == "block"
        assert "fullstack-developer, Bash dev" in reason(result)
        assert outcome(guard(as_agent(agent_type, "Bash", "touch src/x.js", root))) == "allow"
    result = guard(as_agent("my-reviewer", "Write", f"{root}/repo/src/a.py", root))
    assert outcome(result) == "block" and "surgeon-reviewer" in reason(result)
    assert silent(guard(as_agent("other-dev", "Bash", "git push", root)))


def test_a_mapped_agent_fails_closed_on_a_bad_role_table(guard, root, sandbox, broken_root):
    mapped(sandbox, "project", {"my-dev": "fullstack-developer"})
    roles = json.loads((PLUGIN_ROOT / "roles.json").read_text())
    roles["roles"]["fullstack-developer"]["guard"]["Bash"] = "anything"
    (broken_root / "roles.json").write_text(json.dumps(roles))
    result = guard(as_agent("my-dev", "Bash", "ls", root), env={"CLAUDE_PLUGIN_ROOT": str(broken_root)})
    assert outcome(result) == "block" and "unknown guard mode" in reason(result)
    p = as_agent("my-dev", "Bash", "ls", root)
    p["tool_input"] = "ls"
    result = guard(p)
    assert outcome(result) == "block" and "fails closed" in reason(result)


def test_a_mapped_agent_fails_closed_on_an_unreadable_role_table(guard, root, sandbox, broken_root):
    mapped(sandbox, "project", {"my-dev": "fullstack-developer"})
    (broken_root / "roles.json").write_text("{")
    env = {"CLAUDE_PLUGIN_ROOT": str(broken_root)}
    result = guard(as_agent("my-dev", "Bash", "ls", root), env=env)
    assert outcome(result) == "block" and "could not check this call" in reason(result)
    assert silent(guard(as_agent("other-dev", "Bash", "ls", root), env=env))


@pytest.mark.parametrize("agent_type", ["my-dev", "firstwright:fullstack-developer"])
def test_agents_cannot_write_role_maps(guard, root, sandbox, agent_type):
    mapped(sandbox, "project", {"my-dev": "fullstack-developer"})
    targets = [sandbox.project_config / "roles.json", sandbox.user_config / "roles.json",
               f"{root}/repo/.firstwright/roles.json"]
    for target in targets:
        result = guard(as_agent(agent_type, "Write", str(target), root))
        assert outcome(result) == "block", target
        cmd = f"echo '{{\"my-dev\": \"general-purpose\"}}' > {target}"
        assert outcome(guard(as_agent(agent_type, "Bash", cmd, root))) == "block", target


# Fix round 1 (A1): firstwright's own migrate.py and eject.py are user-only commands.

USER_ONLY_RUNS = [
    "python3 {s}/migrate.py",
    "python {s}/eject.py --yes",
    "python3 -u {s}/migrate.py --apply",
    "python3 -I {s}/eject.py",
    "{s}/migrate.py",
    "env python3 {s}/eject.py",
    "uv run {s}/migrate.py",
    "uv run python3 {s}/migrate.py",
    "bash -c 'python3 {s}/eject.py'",
    "python3 {s}/../scripts/migrate.py",
    "python3 vendor/fw/scripts/migrate.py",
    'python3 "${{CLAUDE_PLUGIN_ROOT}}/scripts/migrate.py" plan',
    "python3 $CLAUDE_PLUGIN_ROOT/scripts/eject.py",
]


@pytest.fixture
def plugin_copy(root):
    """A copy of the plugin scripts folder inside the project (its fingerprint files only)."""
    folder = Path(root) / "repo" / "vendor" / "fw" / "scripts"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("guard.py", "fwlib.py", "migrate.py", "eject.py"):
        (folder / name).write_text("")
    return folder


@pytest.mark.parametrize("role", ALL_ROLES)
@pytest.mark.parametrize("command", USER_ONLY_RUNS)
def test_no_role_runs_firstwrights_user_only_scripts(guard, root, plugin_copy, role, command):
    cmd = command.format(s=SCRIPTS_DIR.as_posix())
    result = guard(payload(role, "Bash", cmd, f"{root}/repo"))
    assert outcome(result) == "block", cmd
    text = reason(result)
    assert "user-only" in text and "main session" in text, text


@pytest.mark.parametrize("mode", ["exec", "dev"])
@pytest.mark.parametrize("command", ["python3 scripts/migrate.py", "python3 manage.py migrate",
                                     "python3 tools/eject.py", f"cat {SCRIPTS_DIR.as_posix()}/migrate.py"])
def test_project_scripts_named_migrate_stay_under_the_normal_rules(guard, root, mode, command):
    role, _ = MODE_ROLE[mode]
    result = guard(payload(role, "Bash", command, f"{root}/repo"))
    assert outcome(result) == "allow", result.stdout
