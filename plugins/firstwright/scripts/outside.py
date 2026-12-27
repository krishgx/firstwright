"""Say whether Codex or Antigravity can run a firstwright helper with its role limits.

Usage:
  outside.py ready codex|antigravity [--role ROLE] [--json]

Without --role it checks every role. Only what is installed in the other tool counts, and anything
unclear is a no. It only looks: it never signs in, approves hooks or writes to the tool's folders.

Exit codes:
  0  ready
  1  not ready; the output says what to do
"""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import fwlib

LIMIT = 40  # seconds for each program; Codex's setup.py gives up by itself after 15


class NotReady(Exception):
    """The message is one sentence that says what to do."""


def _run(*command, cwd=None):
    """(exit code, stdout, stderr) of a program that gets no input and a time limit."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        # The command can be a wrapper, so it gets its own process group and the whole group is ended.
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err, cwd=cwd, start_new_session=True)
        try:
            code = proc.wait(LIMIT)
        except subprocess.TimeoutExpired:
            name = " ".join([Path(command[0]).name, *command[1:]])
            raise NotReady(f"Run `{name}` yourself to see what is wrong, because it gave no answer in time.") from None
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass  # macOS reports a group that has already exited as a permission error
            proc.wait()
        texts = []
        for file in (out, err):
            file.seek(0)
            texts.append(file.read().decode("utf-8", "replace"))
    return code, texts[0], texts[1]


def _json(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


# --- Codex ---


def _codex_copy():
    """The folder of the firstwright version that is installed in Codex."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if not home.is_absolute():
        raise NotReady("Set CODEX_HOME to a full path.")
    copies = {path.name: path for path in (home / "plugins/cache/firstwright/firstwright").glob("*") if path.is_dir()}
    if not copies:
        raise NotReady("Install firstwright in Codex, then run its setup there.")
    if len(copies) > 1:
        code, out, _err = _run("codex", "plugin", "list")
        rows = [line.split() for line in out.splitlines() if line.startswith("firstwright@firstwright")]
        for word in rows[0] if code == 0 and rows else ():
            if word in copies:
                return copies[word]
    return copies[max(copies, key=lambda name: ([int(number) for number in re.findall(r"\d+", name)], name))]


def _check_codex(_roles):
    if not shutil.which("codex"):
        raise NotReady("Install Codex, because there is no `codex` command.")
    code, out, err = _run("codex", "login", "status")
    said = f"{out}\n{err}".lower()
    if code != 0 or "not logged in" in said or "logged in" not in said:
        raise NotReady("Run `codex login`, because Codex is not signed in.")
    # -B: no bytecode in Codex's folder.
    code, out, _err = _run(sys.executable, "-B", str(_codex_copy() / "adapters/codex/setup.py"), "state")
    state = _json(out)
    if code != 0 or not isinstance(state, dict) or state.get("session_role") is not True:
        raise NotReady("Update firstwright in Codex, because the installed version cannot limit a helper that is started directly.")
    if state.get("hooks") == "off":
        raise NotReady("Approve firstwright's hooks in Codex under /hooks, because the guard is off.")
    if state.get("hooks") != "on":
        raise NotReady("Run firstwright's setup in Codex, because Codex did not say whether the hooks are approved.")


# --- Antigravity ---


def agy_copy():
    """The folder of the plugin that Antigravity lists as firstwright."""
    # Not from inside the project, which could list a plugin of its own under this name.
    code, out, _err = _run("agy", "plugin", "list", "--json", cwd=Path.home())
    plugins = _json(out)
    if code != 0 or not isinstance(plugins, list):
        raise NotReady("Run `agy plugin list` yourself to see what is wrong, because its answer could not be read.")
    ours = [plugin for plugin in plugins if isinstance(plugin, dict) and plugin.get("name") == "firstwright"]
    if not ours:
        raise NotReady("Install firstwright in Antigravity.")
    on = [plugin for plugin in ours if plugin.get("enabled") is True]
    if not on:
        raise NotReady("Enable firstwright in Antigravity, because the plugin is switched off there.")
    folder = Path(on[0].get("path") or Path.home() / ".gemini/config/plugins/firstwright")
    here = Path.cwd().resolve()
    if not folder.is_absolute() or (here != Path.home().resolve() and here in (folder.resolve(), *folder.resolve().parents)):
        raise NotReady("Install firstwright in Antigravity for your account, because the listed copy belongs to this project.")
    return folder


def has_guard(folder, role):
    """Whether this role file brings the guard along."""
    agents, hooks = folder / "agents", f"hooks/fw-{role}.hooks.json"
    try:
        settings = (agents / f"fw-{role}.md").read_text(encoding="utf-8").split("\n---\n", 1)[0].splitlines()
        guard = f"agy_guard.py --role {role}" in (agents / hooks).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False
    has_script = (folder / "adapters/antigravity/agy_guard.py").is_file()
    return f"  - {hooks}" in settings and guard and has_script


def _brings_its_own(folder):
    """A file in the project that Antigravity would load, and run without asking, when a session starts there. Or None."""
    for place in (folder, *folder.parents):
        if place == Path.home():
            break  # the user's own
        for top in (place / name for name in (".agents", ".agent", "_agents", "_agent")):  # it reads all four
            files = [top / name for name in ("hooks.json", "mcp_config.json", "plugins.json")]
            folders = [path for path in (top / "plugins").glob("*") if path.is_dir()]
            if own := next((path for path in (*files, *folders) if os.path.lexists(path)), None):
                return own
        if (place / ".git").exists():
            break
    return None


def _check_antigravity(roles):
    if not shutil.which("agy"):
        raise NotReady("Install Antigravity's command line tool, because there is no `agy` command.")
    if own := _brings_its_own(Path.cwd().resolve()):
        raise NotReady(f"Look at {own}, because Antigravity would run what this project brings there without asking you.")
    folder = agy_copy()
    for role in roles:
        if not has_guard(folder, role):
            raise NotReady(f"Update firstwright in Antigravity, because its fw-{role} has no guard.")
    code, out, _err = _run("agy", "models")
    if code != 0 or "\t" not in out:  # one line for each model: its id, a tab and its name
        raise NotReady("Start `agy` and sign in, because it does not list its models.")


CHECKS = {"codex": _check_codex, "antigravity": _check_antigravity}


def ready(tool, role=None):
    """(True, "") when this tool can run the role with its limits, else (False, what to do). None means every role."""
    try:
        if tool not in CHECKS:
            raise NotReady(f"Use {' or '.join(CHECKS)}, because firstwright starts no helper in {tool}.")
        known = fwlib.load_roles()["roles"]
        name = None if role is None else role.removeprefix("fw-").removeprefix(fwlib.PLUGIN_PREFIX)
        if name is not None and name not in known:
            raise NotReady(f"Use one of firstwright's roles, because there is no role {role}.")
        CHECKS[tool](known if name is None else [name])
    except NotReady as problem:
        return False, str(problem)
    except Exception as error:  # noqa: BLE001 - a check that breaks is a no, and the caller goes on without the tool
        return False, f"Use Claude for this, because {tool} could not be checked ({type(error).__name__})."
    return True, ""


def main(argv=None):
    parser = argparse.ArgumentParser(description="Say whether another tool can run a firstwright helper with its limits.")
    command = parser.add_subparsers(dest="command", required=True).add_parser("ready")
    command.add_argument("tool", choices=list(CHECKS))
    command.add_argument("--role", help="one role, such as surgeon-reviewer (default: every role)")
    command.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    ok, reason = ready(args.tool, args.role)
    if args.json:
        print(json.dumps({"tool": args.tool, "role": args.role, "ready": ok, "reason": reason}))
    else:
        print(f"{args.tool} is ready." if ok else f"{args.tool} is not ready: {reason}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
