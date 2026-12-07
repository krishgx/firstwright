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
from pathlib import Path

import pytest

from conftest import PLUGIN_ROOT

HOOKS = json.loads((PLUGIN_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
LAUNCHER = PLUGIN_ROOT / "scripts" / "launch.sh"
REAL_PYTHON = sys.executable.replace("\\", "/")
FAIL_CLOSED = {"guard.py", "agent_model.py"}


def find_sh():
    """`sh` on the PATH, else on Windows Git Bash's own sh found from `git --exec-path`."""
    found = shutil.which("sh")
    git = shutil.which("git")
    if found or os.name != "nt" or not git:
        return found
    try:
        exec_path = subprocess.run([git, "--exec-path"], capture_output=True, text=True, timeout=30,
                                   check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    for folder in Path(exec_path).parents:  # e.g. <Git>/mingw64/libexec/git-core
        for rel in ("bin/sh.exe", "usr/bin/sh.exe"):
            if (folder / rel).is_file():
                return str(folder / rel)
    return None


SH = find_sh()
# On Windows and in CI a missing sh is a failure, never a silent skip.
SH_REQUIRED = os.name == "nt" or bool(os.environ.get("CI"))

pytestmark = pytest.mark.skipif(SH is None and not SH_REQUIRED, reason="needs a POSIX sh (Git Bash on Windows)")

AGENT_PAYLOAD = json.dumps({
    "session_id": "s1", "hook_event_name": "PreToolUse", "agent_id": "a1",
    "agent_type": "firstwright:fullstack-developer", "tool_name": "Bash",
    "tool_input": {"command": "echo hi"},
}, indent=1)  # indented: the match must not depend on one-line JSON
EJECTED_AGENT_PAYLOAD = json.dumps({
    "session_id": "s1", "hook_event_name": "PreToolUse", "agent_type": "my-dev", "tool_name": "Bash",
    "tool_input": {"command": "echo hi"},
})
OTHER_AGENT_PAYLOAD = json.dumps({
    "session_id": "s1", "agent_type": "Explore", "tool_name": "Bash",
    "tool_input": {"command": "echo '\"agent_type\": \"firstwright:x\"'"},
})
MAIN_PAYLOAD = json.dumps({
    "session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": "Bash",
    "tool_input": {"command": "echo '\"agent_type\": \"firstwright:x\"' agent_type"},
})
EMPTY_AGENT_PAYLOAD = json.dumps({"session_id": "s1", "agent_type": "", "tool_name": "Bash"})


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


STORE_STUB_ANSWER = (
    'echo "Python was not found; run without arguments to install from the Microsoft Store, or'
    ' disable this shortcut from Settings > Apps > Advanced app settings > App execution aliases."\n'
    "exit 9009\n"
)


def fake(directory, name, version, label=None, answer=None):
    """A fake interpreter: answers `--version` like Python (or with `answer`), logging each
    probe to probes.log beside its folder, else runs the real one."""
    directory.mkdir(parents=True, exist_ok=True)
    py_flag = (
        'if [ "$1" != "-3" ]; then echo "py without -3" >&2; exit 97; fi\nshift\n' if name == "py" else ""
    )
    log = (directory.parent / "probes.log").as_posix()
    path = directory / name
    path.write_text(
        "#!/bin/sh\n"
        + py_flag
        + f'if [ "$1" = "--version" ]; then echo "{label or name}" >> "{log}"\n'
        + (answer or f'echo "Python {version}"; exit 0\n')
        + "fi\n"
        + f'echo "fake:{label or name}" >&2\n'
        + f'exec "{REAL_PYTHON}" "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    path.chmod(0o755)
    return directory


def probes(tmp_path):
    """The probes logged so far by fakes directly under tmp_path, then clear the log."""
    log = tmp_path / "probes.log"
    found = log.read_text(encoding="utf-8").split() if log.exists() else []
    log.unlink(missing_ok=True)
    return found


@pytest.fixture(autouse=True)
def sh_only(tmp_path):
    """A PATH dir holding only `sh`, for the command's own `sh`: the system dirs that
    have it may also have a real python3 (/usr/bin on macOS and Linux)."""
    if SH is None:
        pytest.fail("no POSIX sh found (on Windows: Git for Windows' sh, from the PATH or `git --exec-path`)")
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


def run(command, root, dirs, stdin="", data=None, cwd=None):
    env = base_env(root.parent / "sh-only")
    env["PATH"] = os.pathsep.join([env["PATH"], *(str(d) for d in dirs)])
    if data is not None:
        env["CLAUDE_PLUGIN_DATA"] = str(data)
    return subprocess.run(
        [SH, "-c", command.replace("${CLAUDE_PLUGIN_ROOT}", root.as_posix())],
        input=stdin, capture_output=True, encoding="utf-8", env=env, timeout=60, check=False, cwd=cwd,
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
    windows_apps = tmp_path / "AppData" / "Local" / "Microsoft" / "WindowsApps"
    store = fake(windows_apps, "python3", None, "store", answer=STORE_STUB_ANSWER)
    old = fake(tmp_path / "old", "python", "3.9.18")
    good = fake(tmp_path / "good", "py", "3.11.4")
    proc = run(command_for("agent_model.py"), root, [store, old, good], stdin="{}")
    assert (proc.returncode, proc.stderr) == (3, "fake:py\nstub-err\n")
    assert probes(windows_apps.parent) == ["store"]  # skipped for its exit code, not its folder


def test_a_working_python_in_a_windowsapps_folder_is_chosen(root, tmp_path):
    store_python = fake(tmp_path / "Microsoft" / "WindowsApps", "python3", "3.12.4", "store-python")
    proc = run(command_for("guard.py"), root, [store_python], stdin="{}")
    assert (proc.returncode, proc.stderr) == (3, "fake:store-python\nstub-err\n")


VERSION_ANSWERS = {  # what `--version` prints -> whether the launcher (and doctor) accept it
    "Python 3.12.1": True, "Python 3.12": True, "Python 3.13.0rc1": True, "Python 4.0.0": True,
    "Python 3.12.1\r": True, "Python 3.10.0 (extra)": True,
    "3.12.1": False, "python 3.12.1": False, "Python 3": False, "Python 310": False,
    "Python 3.12rc1": False, "Python 3.9.18": False, "PyPy Python 3.12.1": False, "": False,
}


@pytest.mark.parametrize("answer,accepted", VERSION_ANSWERS.items())
def test_version_answer_must_start_with_python_and_a_new_enough_version(root, tmp_path, answer, accepted):
    shell_answer = "printf '%s\\n' '" + answer.replace("\r", "'\"$(printf '\\r')\"'") + "'; exit 0\n"
    bindir = fake(tmp_path / "bin", "python3", None, answer=shell_answer)
    proc = run(command_for("policy.py"), root, [bindir], stdin="{}")
    assert proc.returncode == (3 if accepted else 0), proc.stderr


# --- the choice is cached per PATH --------------------------------------------------------


def test_a_cached_choice_runs_with_no_probe(root, tmp_path):
    data = tmp_path / "data" / "not yet made"
    bindir = fake(tmp_path / "bin", "python3", "3.12.1")
    first = run(command_for("guard.py"), root, [bindir], stdin="{}", data=data)
    assert (first.returncode, first.stderr) == (3, "fake:python3\nstub-err\n")
    assert probes(tmp_path) == ["python3"]
    assert (data / "python-choice").read_text(encoding="utf-8").splitlines()[2] == "python3"
    again = run(command_for("guard.py"), root, [bindir], stdin="x\ny", data=data)
    assert (again.returncode, again.stdout, again.stderr) == (
        3, "stub guard.py args=\nstdin=x\ny\n", "fake:python3\nstub-err\n")
    assert probes(tmp_path) == []


def test_a_path_change_probes_again(root, tmp_path):
    data = tmp_path / "data"
    old = fake(tmp_path / "bin", "python3", "3.12.1")
    run(command_for("guard.py"), root, [old], stdin="{}", data=data)
    assert probes(tmp_path) == ["python3"]
    new = fake(tmp_path / "new", "python3", "3.13.0", "new")
    proc = run(command_for("guard.py"), root, [new, old], stdin="{}", data=data)
    assert (proc.returncode, proc.stderr) == (3, "fake:new\nstub-err\n")
    assert probes(tmp_path) == ["new"]


def test_a_cache_written_in_one_folder_is_not_used_in_another(root, tmp_path):
    # Shim managers (pyenv, asdf, mise) pick the Python per folder while PATH stays the same.
    data = tmp_path / "data"
    bindir = fake(tmp_path / "bin", "python3", "3.12.1")
    folder_a, folder_b = tmp_path / "a", tmp_path / "b"
    folder_a.mkdir()
    folder_b.mkdir()
    run(command_for("guard.py"), root, [bindir], stdin="{}", data=data, cwd=folder_a)
    assert probes(tmp_path) == ["python3"]
    run(command_for("guard.py"), root, [bindir], stdin="{}", data=data, cwd=folder_a)
    assert probes(tmp_path) == []
    proc = run(command_for("guard.py"), root, [bindir], stdin="{}", data=data, cwd=folder_b)
    assert (proc.returncode, proc.stderr) == (3, "fake:python3\nstub-err\n")
    assert probes(tmp_path) == ["python3"]


def test_a_non_ascii_path_still_hits_the_cache(root, tmp_path):
    data = tmp_path / "data"
    bindir = fake(tmp_path / "bïn ü", "python3", "3.12.1")
    # On POSIX also a byte that is not UTF-8 (PATH is bytes there); the folder need not exist.
    extra = [] if os.name == "nt" else [os.fsdecode(os.fsencode(str(tmp_path)) + b"/raw\xff")]
    for expected in (["python3"], []):
        proc = run(command_for("guard.py"), root, [bindir, *extra], stdin="{}", data=data)
        assert (proc.returncode, proc.stderr) == (3, "fake:python3\nstub-err\n")
        assert probes(tmp_path) == expected


def test_a_cached_command_gone_from_the_path_probes_again(root, tmp_path):
    data = tmp_path / "data"
    bindir = fake(tmp_path / "bin", "python3", "3.12.1")
    run(command_for("guard.py"), root, [bindir], stdin="{}", data=data)
    (bindir / "python3").unlink()
    fake(bindir, "python", "3.12.1")
    probes(tmp_path)
    proc = run(command_for("guard.py"), root, [bindir], stdin="{}", data=data)
    assert (proc.returncode, proc.stderr) == (3, "fake:python\nstub-err\n")
    assert probes(tmp_path) == ["python"]


@pytest.mark.parametrize("tampered", ["rm -rf /", "python3; rm x", "python3 -c pass", "py  -3", "python3 ", "py"])
def test_a_tampered_cache_value_is_ignored(root, tmp_path, tampered):
    data = tmp_path / "data"
    bindir = fake(tmp_path / "bin", "python3", "3.12.1")
    canary = bindir / "rm"  # would show up if the tampered value ran
    canary.write_text("#!/bin/sh\necho pwned >&2\n", encoding="utf-8", newline="\n")
    canary.chmod(0o755)
    run(command_for("guard.py"), root, [bindir], stdin="{}", data=data)
    cache = data / "python-choice"
    path_line, folder_line, _ = cache.read_text(encoding="utf-8").splitlines()
    cache.write_text(f"{path_line}\n{folder_line}\n{tampered}\n", encoding="utf-8", newline="\n")
    probes(tmp_path)
    proc = run(command_for("guard.py"), root, [bindir], stdin="{}", data=data)
    assert (proc.returncode, proc.stderr) == (3, "fake:python3\nstub-err\n")
    assert probes(tmp_path) == ["python3"]
    assert cache.read_text(encoding="utf-8").splitlines() == [path_line, folder_line, "python3"]


def test_without_a_data_folder_every_call_probes(root, tmp_path):
    bindir = fake(tmp_path / "bin", "python3", "3.12.1")
    for _ in range(2):
        proc = run(command_for("guard.py"), root, [bindir], stdin="{}")
        assert (proc.returncode, proc.stderr) == (3, "fake:python3\nstub-err\n")
        assert probes(tmp_path) == ["python3"]


def test_no_python_is_never_cached(root, tmp_path):
    data = tmp_path / "data"
    proc = run(command_for("policy.py"), root, [tmp_path / "empty"], stdin="{}", data=data)
    assert proc.returncode == 0
    assert not (data / "python-choice").exists()


# --- no usable Python -------------------------------------------------------------------


@pytest.mark.parametrize("payload", [AGENT_PAYLOAD, EJECTED_AGENT_PAYLOAD, OTHER_AGENT_PAYLOAD])
@pytest.mark.parametrize("script", sorted(FAIL_CLOSED))
def test_no_python_blocks_any_agent_with_the_fix(root, tmp_path, script, payload):
    old = fake(tmp_path / "old", "python3", "3.9.18")
    proc = run(command_for(script), root, [old, tmp_path / "empty"], stdin=payload)
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert len(proc.stderr.strip().splitlines()) == 1
    assert "Python 3.10" in proc.stderr and "/firstwright:doctor" in proc.stderr


@pytest.mark.parametrize("payload", [MAIN_PAYLOAD, EMPTY_AGENT_PAYLOAD, ""])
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
