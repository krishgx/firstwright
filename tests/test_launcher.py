"""Hook launcher seam: every hooks.json command run through `sh -c` exactly as written.

Each command is `sh "${CLAUDE_PLUGIN_ROOT}/scripts/launch.sh" <script>.py`. The tests put a
copy of the launcher next to stub hook scripts under a root whose path has a space, and
control PATH with fake interpreters, so they check which Python the launcher picks, that
stdin, stdout, stderr and the exit code pass through, and what happens with no Python.

The fakes are `#!/bin/sh` scripts without an extension. That works on Windows too: Git
Bash (MSYS) treats a file starting with `#!` as executable, finds it by its bare name in
command lookup, and runs it through the shebang; `/bin/sh` is Git Bash's own sh there. The
real interpreter they forward to is written with forward slashes (`C:/...`), which Git
Bash accepts. PATH holds only the fake dirs, so the launcher may use shell builtins only.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest

from conftest import PLUGIN_ROOT

HOOKS = json.loads((PLUGIN_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
LAUNCHER = PLUGIN_ROOT / "scripts" / "launch.sh"
SH = shutil.which("sh")
REAL_PYTHON = sys.executable.replace("\\", "/")
FAIL_CLOSED = {"guard.py", "agent_model.py"}

pytestmark = pytest.mark.skipif(SH is None, reason="needs a POSIX sh (Git Bash on Windows)")

AGENT_PAYLOAD = json.dumps({
    "session_id": "s1", "hook_event_name": "PreToolUse", "agent_id": "a1",
    "agent_type": "firstwright:fullstack-developer", "tool_name": "Bash",
    "tool_input": {"command": "echo hi"},
}, indent=1)  # indented: the match must not depend on one-line JSON
MAIN_PAYLOAD = json.dumps({
    "session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
    "tool_input": {"command": "echo agent_type firstwright:x"},
})
OTHER_AGENT_PAYLOAD = json.dumps({
    "session_id": "s1", "agent_type": "Explore", "tool_name": "Bash",
    "tool_input": {"command": "echo '\"agent_type\": \"firstwright:x\"'"},
})


def hook_commands():
    """[(event, script file name, command)] from hooks.json."""
    found = []
    for event, groups in HOOKS.items():
        for group in groups:
            for hook in group["hooks"]:
                found.append((event, hook["command"].rsplit(" ", 1)[-1], hook["command"]))
    return found


def command_for(script):
    return next(cmd for _, name, cmd in hook_commands() if name == script)


# A stub hook: echoes argv and stdin to stdout, writes to stderr, exits 3.
STUB = (
    "import sys\n"
    "data = sys.stdin.read()\n"
    "print('stub ' + __file__.replace('\\\\', '/').rsplit('/', 1)[-1] + ' args=' + ','.join(sys.argv[1:]))\n"
    "print('stdin=' + data)\n"
    "sys.stderr.write('stub-err\\n')\n"
    "sys.exit(3)\n"
)


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "plugin root"
    scripts = root / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(LAUNCHER, scripts / "launch.sh")
    for _, name, _ in hook_commands():
        (scripts / name).write_text(STUB, encoding="utf-8")
    return root


def fake(directory, name, version, label=None):
    """A fake interpreter: answers `--version` like Python, else runs the real one."""
    directory.mkdir(parents=True, exist_ok=True)
    py_flag = (
        'if [ "$1" != "-3" ]; then echo "py without -3" >&2; exit 97; fi\nshift\n' if name == "py" else ""
    )
    path = directory / name
    path.write_text(
        "#!/bin/sh\n"
        + py_flag
        + f'if [ "$1" = "--version" ]; then echo "Python {version}"; exit 0; fi\n'
        + f'echo "fake:{label or name}" >&2\n'
        + f'exec "{REAL_PYTHON}" "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    path.chmod(0o755)
    return directory


@pytest.fixture(autouse=True)
def sh_only(tmp_path):
    """A PATH dir holding only `sh`, for the command's own `sh`: the system dirs that
    have it may also have a real python3 (/usr/bin on macOS and Linux)."""
    tools = tmp_path / "sh-only"
    tools.mkdir()
    wrapper = tools / "sh"
    wrapper.write_text(f'#!/bin/sh\nexec "{SH.replace(chr(92), "/")}" "$@"\n', encoding="utf-8", newline="\n")
    wrapper.chmod(0o755)
    return tools


def base_env(sh_only):
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP", "TMPDIR") if k in os.environ}
    env["PATH"] = str(sh_only)
    return env


def run(command, root, dirs, stdin=""):
    env = base_env(root.parent / "sh-only")
    env["PATH"] = os.pathsep.join([env["PATH"], *(str(d) for d in dirs)])
    return subprocess.run(
        [SH, "-c", command.replace("${CLAUDE_PLUGIN_ROOT}", root.as_posix())],
        input=stdin, capture_output=True, encoding="utf-8", env=env, timeout=60, check=False,
    )


# --- hooks.json shape (acceptance 4) ---------------------------------------------


@pytest.mark.parametrize("event,script,command", hook_commands())
def test_every_hook_starts_through_the_launcher_in_shell_form(event, script, command):
    assert command == f'sh "${{CLAUDE_PLUGIN_ROOT}}/scripts/launch.sh" {script}'
    assert (PLUGIN_ROOT / "scripts" / script).is_file()


def test_only_the_guard_blocks_when_its_hook_cannot_start():
    blocking = [
        hook["command"] for groups in HOOKS.values() for group in groups for hook in group["hooks"]
        if hook.get("onFailure") == "block"
    ]
    assert blocking == [command_for("guard.py")]


# --- interpreter choice -------------------------------------------------------------


def test_python3_is_preferred_and_everything_passes_through(root, tmp_path):
    bindir = tmp_path / "bin"
    fake(bindir, "python3", "3.12.1")
    fake(bindir, "python", "3.12.1")
    fake(bindir, "py", "3.12.1")
    proc = run(command_for("guard.py"), root, [bindir], stdin="héllo\nwörld")
    assert proc.returncode == 3
    assert proc.stdout == "stub guard.py args=\nstdin=héllo\nwörld\n"
    assert proc.stderr == "fake:python3\nstub-err\n"


def test_python_is_used_when_python3_is_missing(root, tmp_path):
    proc = run(command_for("policy.py"), root, [fake(tmp_path / "bin", "python", "3.10.0")], stdin="x")
    assert (proc.returncode, proc.stderr) == (3, "fake:python\nstub-err\n")
    assert proc.stdout.startswith("stub policy.py args=\n")


def test_py_launcher_is_started_with_dash_3(root, tmp_path):
    proc = run(command_for("slots.py"), root, [fake(tmp_path / "bin", "py", "3.13.0")])
    assert (proc.returncode, proc.stderr) == (3, "fake:py\nstub-err\n")


def test_windows_store_stub_and_old_pythons_are_skipped(root, tmp_path):
    store = fake(tmp_path / "AppData" / "Local" / "Microsoft" / "WindowsApps", "python3", "3.12.0", "store")
    old = fake(tmp_path / "old", "python", "3.9.18")
    good = fake(tmp_path / "good", "py", "3.11.4")
    proc = run(command_for("agent_model.py"), root, [store, old, good], stdin="{}")
    assert (proc.returncode, proc.stderr) == (3, "fake:py\nstub-err\n")


# --- no usable Python -------------------------------------------------------------------


@pytest.mark.parametrize("script", sorted(FAIL_CLOSED))
def test_no_python_blocks_a_firstwright_agent_with_the_fix(root, tmp_path, script):
    old = fake(tmp_path / "old", "python3", "3.9.18")
    proc = run(command_for(script), root, [old, tmp_path / "empty"], stdin=AGENT_PAYLOAD)
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert len(proc.stderr.strip().splitlines()) == 1
    assert "Python 3.10" in proc.stderr and "/firstwright:doctor" in proc.stderr


@pytest.mark.parametrize("payload", [MAIN_PAYLOAD, OTHER_AGENT_PAYLOAD, ""])
@pytest.mark.parametrize("script", sorted(FAIL_CLOSED))
def test_no_python_lets_the_main_session_and_other_agents_through(root, tmp_path, script, payload):
    proc = run(command_for(script), root, [tmp_path / "empty"], stdin=payload)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")


@pytest.mark.parametrize("script", ["policy.py", "addenda.py", "first_run.py", "cleanup.py", "slots.py"])
def test_no_python_context_hooks_fail_open_with_a_note(root, tmp_path, script):
    proc = run(command_for(script), root, [tmp_path / "empty"], stdin=AGENT_PAYLOAD)
    assert (proc.returncode, proc.stdout) == (0, "")
    assert "Python 3.10" in proc.stderr and "/firstwright:doctor" in proc.stderr


# --- the real scripts ---------------------------------------------------------------------


@pytest.mark.parametrize("event,script,command", hook_commands())
def test_real_hook_scripts_run_through_the_launcher(tmp_path, sh_only, event, script, command):
    home = tmp_path / "home"
    home.mkdir()
    bindir = fake(tmp_path / "bin", "python3", "3.12.0")
    env = base_env(sh_only)
    env.update(PATH=os.pathsep.join([str(sh_only), str(bindir)]), HOME=str(home), USERPROFILE=str(home),
               CLAUDE_PLUGIN_ROOT=str(PLUGIN_ROOT), CLAUDE_PLUGIN_DATA=str(tmp_path / "data"),
               CLAUDE_PROJECT_DIR=str(tmp_path))
    payload = {"session_id": "s1", "hook_event_name": event, "source": "startup"}
    if event == "PreToolUse":
        payload.update(tool_name="Bash", tool_input={"command": "echo hi"})
    proc = subprocess.run(
        [SH, "-c", command.replace("${CLAUDE_PLUGIN_ROOT}", PLUGIN_ROOT.as_posix())],
        input=json.dumps(payload), capture_output=True, encoding="utf-8", env=env, cwd=tmp_path,
        timeout=60, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stderr == "fake:python3\n"
