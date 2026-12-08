"""The /firstwright:doctor report: is firstwright installed and working?

    doctor.py [--session ID] [--transcript PATH] [--claude-version TEXT] [--data-dir PATH]

Reports the Claude Code version against the minimum, which Python 3.10+ the hook
launcher (scripts/launch.sh) picks and what it skipped, which hooks fired this session,
the assembled policy size, guard command additions, skill slots and missing skills, the
active options, and what cleanup would delete. It only reads; it always exits 0, also on a fresh machine.

Skill commands do not get the plugin's option variables, so when none are set the
options come from the newest hook heartbeat (hooks do get them).
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import fwlib

_VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
OK, WARN, INFO = "ok", "warn", "info"  # also the `status` of each check in --json


def _manifest(root=None):
    try:
        path = Path(root or fwlib.plugin_root()) / ".claude-plugin" / "plugin.json"
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _marketplace(root, config, name):
    """The marketplace this plugin root was installed from; `inline` for a --plugin-dir load."""
    try:
        parts = root.relative_to((config / "plugins" / "cache").resolve()).parts
    except ValueError:
        parts = ()
    if len(parts) >= 2 and parts[1] == name:  # cache/<marketplace>/<plugin>/<version>
        return parts[0]
    try:
        installed = json.loads((config / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
        plugins = installed.get("plugins") if isinstance(installed, dict) else None
    except (OSError, ValueError):
        plugins = None
    for plugin_id, entries in (plugins if isinstance(plugins, dict) else {}).items():
        if not (isinstance(plugin_id, str) and plugin_id.startswith(f"{name}@") and isinstance(entries, list)):
            continue
        for entry in entries:
            path = entry.get("installPath") if isinstance(entry, dict) else None
            if isinstance(path, str) and path and Path(path).resolve() == root:
                return plugin_id.split("@", 1)[1]
    return "inline"


def default_data_dir(root=None, config=None):
    """Claude Code's data folder for this install, `<config>/plugins/data/<id>/`, or None when absent.

    The id is `plugin@marketplace` with every character other than letters, digits, `_`
    and `-` turned into `-`. Reads only files; never runs `claude`.
    """
    root = Path(root or fwlib.plugin_root()).resolve()
    if config:
        config = Path(config)
    else:
        import slotlib

        config = slotlib.claude_config_dir()
    name = _manifest(root).get("name") or "firstwright"
    plugin_id = f"{name}@{_marketplace(root, config, name)}"
    folder = config / "plugins" / "data" / re.sub(r"[^A-Za-z0-9_-]", "-", plugin_id)
    return folder if folder.is_dir() else None


def _when(epoch):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(epoch)))
    except (TypeError, ValueError, OverflowError, OSError):
        return "unknown time"


# --- sections ----------------------------------------------------------------


def claude_version_text(given):
    if given:
        return given
    exe = shutil.which("claude")
    if not exe:
        return None
    try:
        proc = subprocess.run(
            [exe, "--version"],
            capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() or None


def section_version(given):
    engine = str(_manifest().get("engines", {}).get("claude-code", ""))
    minimum = _VERSION.search(engine)
    text = claude_version_text(given)
    found = _VERSION.search(text or "")
    floor = minimum.group(0) if minimum else "unknown"
    if not found:
        return [f"Claude Code: version unknown (could not run `claude --version`); minimum {floor}."]
    have = tuple(int(n) for n in found.groups())
    need = tuple(int(n) for n in minimum.groups()) if minimum else (0, 0, 0)
    status = OK if have >= need else "too old, please update"
    return [f"Claude Code: {found.group(0)}, minimum {floor}: {status}."]


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _in_place(market_dir, name):
    """Where a folder marketplace's plugin runs from: in place, at its `source` in the listing."""
    listing = _read_json(market_dir / ".claude-plugin" / "marketplace.json")
    for entry in listing.get("plugins") or []:
        source = entry.get("source") if isinstance(entry, dict) else None
        if entry.get("name") == name and isinstance(source, str):
            return (market_dir / source).resolve()
    return None


def installed_folders(config, name):
    """The folders the installed copies run from: in place for a folder marketplace, else the cache."""
    plugins = _read_json(config / "plugins" / "installed_plugins.json").get("plugins")
    markets = _read_json(config / "plugins" / "known_marketplaces.json")
    found = set()
    for plugin_id, entries in (plugins if isinstance(plugins, dict) else {}).items():
        if not (isinstance(plugin_id, str) and plugin_id.startswith(f"{name}@") and isinstance(entries, list)):
            continue
        market = markets.get(plugin_id.split("@", 1)[1])
        source = market.get("source") if isinstance(market, dict) else None
        if isinstance(source, dict) and source.get("source") == "directory" and isinstance(source.get("path"), str):
            folder = _in_place(Path(source["path"]), name)
            if folder:
                found.add(folder)
                continue
        for entry in entries:
            path = entry.get("installPath") if isinstance(entry, dict) else None
            if isinstance(path, str) and path:
                found.add(Path(path).resolve())
    return found


def section_plugin_folder(root=None, config=None, data_dir=None):
    """Whether this session runs the installed copy: (lines, status).

    A session keeps the plugin folder it started with, so one started before the install
    moved (another marketplace, a new version) still runs, and the guard still protects,
    the old folder."""
    import slotlib

    root = Path(root or fwlib.plugin_root()).resolve()
    config = Path(config) if config else slotlib.claude_config_dir()
    name = _manifest(root).get("name") or "firstwright"
    if Path(data_dir or os.environ.get("CLAUDE_PLUGIN_DATA") or "").name == f"{name}-inline":
        return [f"Plugin folder: {root}, loaded with --plugin-dir; agents may not edit it."], INFO
    folders = installed_folders(config, name)
    if not folders:
        return [f"Plugin folder: {root}; no installed copy found."], INFO
    if root in folders:
        return [f"Plugin folder: {root}, the installed copy: ok."], OK
    installed = ", ".join(sorted(str(f) for f in folders))
    return [
        f"Plugin folder: this session runs firstwright from {root}, but the installed copy is {installed}.",
        "  The session started before the install changed; restart Claude Code to load the installed copy.",
        f"  Until then the guard keeps agents out of {root}.",
    ], WARN


PYTHON_MIN = (3, 10)
# What scripts/launch.sh tries, in order; keep the two in step.
PYTHON_CANDIDATES = (("python3",), ("python",), ("py", "-3"))
# The launcher's rule: the output starts with `Python <major>.<minor>`, the minor followed
# by `.` or the end (patch shown when present).
_PY_VERSION = re.compile(r"Python (\d+)\.(\d+)(?:\Z|\.(\d+)?)")
PYTHON_FIX = [
    (
        "  Fix: install Python 3.10 or newer (python.org, or your package manager on macOS and Linux)"
        " so that `python3`, `python` or `py -3` runs it, then restart Claude Code."
    ),
    "  Windows: hooks run in Git Bash, so install Git for Windows too.",
]


def _python_version(command):
    """The version `command --version` reports, read exactly as scripts/launch.sh reads it
    (stdout and stderr together, trailing newlines and then one control character such as
    a CR dropped), or None."""
    try:
        proc = subprocess.run(
            [*command, "--version"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=15,
            stdin=subprocess.DEVNULL, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = re.sub(r"[\x00-\x1f\x7f]\Z", "", (proc.stdout or "").rstrip("\n"))
    found = _PY_VERSION.match(text)
    return found if proc.returncode == 0 and found else None


def python_choice():
    """What scripts/launch.sh does: (chosen (label, version, path) or None, [skipped (label, why)])."""
    skipped = []
    for command in PYTHON_CANDIDATES:
        label = f"`{' '.join(command)}`"
        exe = shutil.which(command[0])
        if not exe:
            skipped.append((label, "not on the PATH"))
            continue
        found = _python_version([exe, *command[1:]])
        if found is None:
            skipped.append((label, f"did not run at {exe}"))
            continue
        have = ".".join(n for n in found.groups() if n is not None)
        if (int(found.group(1)), int(found.group(2))) < PYTHON_MIN:
            skipped.append((label, f"Python {have} at {exe}; needs 3.10 or newer"))
            continue
        return (label, have, exe), skipped
    return None, skipped


def cached_choice_lines(chosen):
    """Report the launcher's cached choice ("$CLAUDE_PLUGIN_DATA/python-choice": PATH, folder,
    candidate), and delete it when this check's fresh probe picks something else."""
    data = fwlib.data_dir()
    if data is None:
        return []
    cache = data / "python-choice"
    hint = (
        f"  If hooks block every call, delete {cache} from your own terminal (not through Claude Code),"
        " then try again."
    )
    try:
        lines = cache.read_bytes().decode("utf-8", "replace").splitlines()
    except FileNotFoundError:
        return ["  Cached choice: none.", hint]
    except OSError as err:
        return [f"  Cached choice: could not read {cache} ({err.strerror}).", hint]
    candidate = lines[2] if len(lines) >= 3 else ""
    where = f" (saved in {lines[1]})" if len(lines) >= 3 else ""
    said = f"`{candidate}`{where}" if candidate else f"not readable ({cache})"
    fresh = chosen[0] if chosen else None
    if fresh == f"`{candidate}`":
        return [f"  Cached choice: {said}: agrees.", hint]
    picks = f"this check picks {fresh}" if fresh else "this check finds no usable Python"
    try:
        cache.unlink()
        done = "deleted it, so the next hook call looks again"
    except FileNotFoundError:
        done = "it is already gone"
    except OSError as err:
        done = f"could not delete it ({err.strerror})"
    return [f"  Cached choice: {said}, but {picks}: {done}.", hint]


def section_python(beats):
    """Every hook starts through scripts/launch.sh: report the Python it picks and what it skipped,
    and the choice it has cached."""
    chosen, skipped = python_choice()
    tried = ", ".join(f"{label} ({why})" for label, why in skipped)
    if chosen:
        label, have, exe = chosen
        lines = [f"Python for hooks: the launcher picks {label}, Python {have} at {exe}: {OK}."]
        return lines + ([f"  Skipped: {tried}."] if skipped else []) + cached_choice_lines(chosen)
    lines = [
        (
            "Python for hooks: WARNING: no Python 3.10 or newer found, so no firstwright hook can run"
            " (firstwright agents are blocked; no policy, agent setup or cleanup)."
        ),
        f"  Tried: {tried}.",
        *PYTHON_FIX,
    ]
    if beats:
        latest = max((b.get("time") or 0) for b in beats.values())
        lines.append(
            f"  Note: hooks did run (last at {_when(latest)}), so Claude Code may see a different"
            " PATH than this shell."
        )
    return lines + cached_choice_lines(None)


def _hooks():
    """[(event, matcher, script)] from hooks.json, in order."""
    try:
        path = fwlib.plugin_root() / "hooks" / "hooks.json"
        config = json.loads(path.read_text(encoding="utf-8")).get("hooks", {})
    except (OSError, ValueError, AttributeError):
        return []
    found = []
    for event, entries in config.items():
        for entry in entries if isinstance(entries, list) else []:
            for hook in entry.get("hooks", []) if isinstance(entry, dict) else []:
                if not isinstance(hook, dict):
                    continue
                # Shell form `sh ".../launch.sh" <script>.py`; exec form puts it in args.
                words = str(hook.get("command") or "").split() + [str(a) for a in hook.get("args") or []]
                script = next((w.strip("\"'") for w in words if w.strip("\"'").endswith(".py")), None)
                if script:
                    name = re.split(r"[\\/]", str(script))[-1][:-3]
                    found.append((event, entry.get("matcher"), name))
    return found


def section_hooks(session, beats):
    lines = ["Hooks:"]
    if fwlib.data_dir() is None:
        lines.append("  unknown: the plugin data folder is not set, so hook activity cannot be read.")
        return lines
    if not session:
        lines.append("  (no session id given; showing when each hook last ran)")
    for event, matcher, name in _hooks():
        label = f"{event} {matcher}" if matcher else event
        beat = beats.get(name)
        if beat and session and beat.get("session_id") == session:
            state = f"{OK}, fired this session"
        elif beat:
            state = f"last ran {_when(beat.get('time'))}" + (", not yet this session" if session else "")
        else:
            state = "never ran"
        lines.append(f"  {name} ({label}): {state}")
    lines.append(
        "  SessionStart hooks fire at every start; the others fire only when their event happens"
        " (an agent starts, a matching tool is used)."
    )
    return lines


def section_policy():
    import addenda
    import policy

    lines = []
    try:
        size = len(policy.assemble())
        status = OK if size <= policy.HOOK_LIMIT else "too long, it will not be injected"
        lines.append(f"Policy: {size:,} characters, hook limit {policy.HOOK_LIMIT:,}: {status}.")
    except Exception as exc:  # noqa: BLE001 - report, do not crash
        lines.append(f"Policy: could not be assembled ({exc}).")
    sizes = []
    for scope, folder in (("user", fwlib.user_config_dir()), ("project", fwlib.project_folder())):
        text = addenda._read(folder / addenda.FILENAME)
        if text:
            sizes.append((scope, len(text)))
    if sizes:
        total = sum(n for _, n in sizes)
        parts = ", ".join(f"{scope} {n:,}" for scope, n in sizes)
        status = OK if total <= addenda.ADDENDA_CAP else "over the cap, one is skipped"
        lines.append(f"Addenda: {parts} characters, cap {addenda.ADDENDA_CAP:,}: {status}.")
    else:
        lines.append("Addenda: none.")
    return lines


def section_guard():
    import guard

    parts, ignored = [], ""
    for scope, _, additions, problem in guard.config_additions():
        if problem:
            ignored += f" Ignored {problem}."
        elif any(additions.values()):
            modes = "; ".join(f"{mode}: {', '.join(sorted(additions[mode]))}"
                              for mode in guard.BASH_MODES if additions.get(mode))
            parts.append(f"{scope} ({modes})")
    return [f"Guard command additions: {', '.join(parts) or 'none'}.{ignored}"]


def section_role_maps():
    """One line per project role map entry ignored because the user role map lists the name."""
    return [
        f"Role map: ignored the project entry {agent} -> {role}; the user role map lists {agent},"
        " and a project map may only add names."
        for agent, role in sorted(fwlib.ignored_project_role_entries().items())
    ]


def installed_skills(session, transcript):
    import skills_cmd
    import slotlib

    args = argparse.Namespace(session=session, transcript=transcript)
    return slotlib.Installed(skills_cmd.find_transcript(args))


def section_slots(installed):
    import skills_cmd
    import slotlib

    lines = ["Skill slots:"]
    any_slot = False
    for role in fwlib.load_roles()["roles"]:
        if not slotlib.role_enabled(role):
            continue
        for slot in slotlib.resolve(role, installed):
            any_slot = True
            lines.append(f"  {role} {slot['slot']}: {slot['skill']} ({skills_cmd.describe_source(slot)})")
            for warning in slot["warnings"]:
                lines.append(f"    warning: {warning}")
    if not any_slot:
        lines.append("  none")
    if installed.source != "transcript":
        lines.append("  (installed skills read from skill folders; pass the session id for the exact list)")
    return lines


def load_options(beats, session):
    """Copy option values from a heartbeat into the environment when none are set.

    Returns a note on where the values came from.
    """
    if any(k.startswith(fwlib.OPTION_ENV_PREFIX) for k in os.environ):
        return "from this process's environment"
    if not beats:
        return "no hook has run yet, so saved values are not visible; showing defaults"
    ranked = sorted(
        beats.values(),
        key=lambda b: (b.get("session_id") == session, b.get("time") or 0),
        reverse=True,
    )
    beat = ranked[0]
    options = beat.get("options") if isinstance(beat.get("options"), dict) else {}
    for key, value in options.items():
        if isinstance(key, str) and isinstance(value, str):
            os.environ[f"{fwlib.OPTION_ENV_PREFIX}{key.upper()}"] = value
    return f"as hooks saw them at {_when(beat.get('time'))}"


def section_options(note):
    lines = [f"Options ({note}):"]
    for key, spec in fwlib.load_roles()["options"].items():
        value = fwlib.option(key)
        raw = os.environ.get(f"{fwlib.OPTION_ENV_PREFIX}{key.upper()}")
        mark = ""
        if raw is None:
            mark = " (default)"
        else:
            try:
                fwlib._parse_option(raw, spec)
            except ValueError:
                mark = f" (default; the saved value '{raw}' is not valid)"
        shown = str(value).lower() if isinstance(value, bool) else value
        lines.append(f"  {key}: {shown}{mark}")
    lines.extend(f"  {warning}" for warning in fwlib.option_warnings())
    lines.append(f"  {OPTIONS_HOW}")
    return lines


OPTIONS_HOW = (
    "Change them with /plugin, Installed tab, firstwright, Configure"
    " (or /plugin configure firstwright@firstwright); they also appear in /config."
)


def section_tracker(installed):
    """The tracker add-on check: (lines, status, data)."""
    import policy

    tracker = fwlib.option("tracker")
    warning = policy.tracker_warning(installed)
    data = {"tracker": tracker, "addon_missing": bool(warning)}
    if not warning:
        return [f"Tracker: {tracker}: {OK}."], OK, data
    lines = [
        warning,
        (
            f"  Next step: install and enable the firstwright-{tracker} plugin, or set the tracker"
            " option to none in /plugin, firstwright settings."
        ),
    ]
    return lines, WARN, data


def _sha256(path):
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def section_drift():
    """Ejected agents whose source agent changed in the installed plugin: (lines, status, data)."""
    import eject

    current = _manifest().get("version")
    agents = []
    for scope, folder in (("user", fwlib.user_config_dir()), ("project", fwlib.project_folder())):
        try:
            entries = json.loads((folder / eject.EJECTED_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for name, entry in sorted(entries.items() if isinstance(entries, dict) else []):
            if not isinstance(entry, dict) or not isinstance(entry.get("agent"), str):
                continue
            source = fwlib.plugin_root() / "agents" / f"{entry['agent']}.md"
            agents.append({
                "name": name, "agent": entry["agent"], "scope": scope,
                "recorded_version": entry.get("plugin_version"), "current_version": current,
                "drifted": _sha256(source) != entry.get("sha256"), "path": entry.get("path"),
            })
    drifted = [a for a in agents if a["drifted"]]
    if not agents:
        return ["Ejected agents: none."], OK, {"agents": agents}
    if not drifted:
        return [f"Ejected agents: {len(agents)}, all match the plugin's agents: {OK}."], OK, {"agents": agents}
    lines = [f"Ejected agents: {len(drifted)} of {len(agents)} changed upstream since they were ejected:"]
    for a in drifted:
        lines.append(
            f"  '{a['name']}' ({a['scope']}, from {a['agent']} in plugin {a['recorded_version']}):"
            f" the plugin's {a['agent']} agent changed (now {a['current_version']}). Next step: compare"
            f" {a['path']} with the plugin's agent and carry over the changes you want."
        )
    return lines, WARN, {"agents": agents}


CI_FILES = (".gitlab-ci.yml", ".circleci/config.yml", "azure-pipelines.yml", "bitbucket-pipelines.yml",
            ".travis.yml", "Jenkinsfile", ".drone.yml", ".woodpecker.yml", ".buildkite/pipeline.yml")
HOOK_FILES = ("lefthook.yml", "lefthook.yaml", ".lefthook.yml", ".lefthook.yaml", ".pre-commit-config.yaml")
HOOK_FOLDERS = (".git/hooks", ".husky", ".githooks")
CHECK_WORDS = re.compile(
    r"(?<![\w-])(lint|eslint|biome|ruff|flake8|pylint|clippy|golangci-lint|typecheck|type-check|tsc|mypy"
    r"|pyright|test|tests|pytest|jest|vitest|mocha|tox|nox)(?![\w-])"
)


def _automation_files(project):
    """Candidate CI and git hook files, as paths relative to the project, in report order."""
    workflows = project / ".github" / "workflows"
    found = sorted(
        p for p in (workflows.iterdir() if workflows.is_dir() else []) if p.suffix in (".yml", ".yaml")
    )
    found += [project / rel for rel in CI_FILES]
    for rel in HOOK_FOLDERS:
        folder = project / rel
        if folder.is_dir():
            found += sorted(p for p in folder.iterdir()
                            if p.is_file() and not p.name.endswith(".sample") and not p.name.startswith("_"))
    found += [project / rel for rel in HOOK_FILES]
    return found


def section_automatic_checks():
    """Does a CI workflow or git hook run lint, typecheck or tests? (lines, status, data)."""
    project = fwlib.project_dir()
    found = []
    for path in _automation_files(project):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if CHECK_WORDS.search(text):
            found.append(path.relative_to(project).as_posix())
    if found:
        return [f"Automatic checks: {', '.join(found)}: {OK}."], OK, {"found": found}
    lines = [
        "Automatic checks: WARNING: no CI workflow or git hook in this project runs lint, typecheck or tests.",
        (
            "  Next step: add a CI workflow (for example .github/workflows/ci.yml) or a pre-commit hook"
            " that runs them, so mistakes are caught without anyone asking."
        ),
    ]
    return lines, WARN, {"found": found}


def section_old_setup():
    """Pieces of the old hand-installed setup still on disk: (lines, status, data)."""
    import oldsetup

    pieces = oldsetup.find()
    if not pieces:
        return ["Hand-installed setup: none found."], OK, {"pieces": pieces}
    lines = [(
        f"Hand-installed setup: {len(pieces)} pieces of the old setup found. Next step: run"
        " /firstwright:migrate to back them up and remove them, one confirmed piece at a time."
    )]
    lines += [f"  - {p['label']}: {p['path']} (migrate {p['removal']})" for p in pieces]
    return lines, WARN, {"pieces": pieces}


def section_cleanup():
    import cleanup

    days = fwlib.option("cleanup_days")
    state = "on" if fwlib.option("cleanup") else "off"
    try:
        targets = cleanup.find_targets(days)
    except Exception as exc:  # noqa: BLE001
        return [f"Cleanup: {state}; could not scan transcripts ({exc})."]
    files = sum(len(group) for _, group in targets)
    verb = "would delete at its next daily run" if state == "on" else "would delete if turned on"
    lines = [
        (
            f"Cleanup: {state}; {verb}: {len(targets)} finished firstwright agent transcripts"
            f" ({files} files) older than {days} days."
        )
    ]
    for _, group in targets[:5]:
        lines.append(f"  {group[0].parent}{os.sep}{group[0].name.split('.')[0]}.*")
    if len(targets) > 5:
        lines.append(f"  ... and {len(targets) - 5} more")
    return lines


# --- main --------------------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(prog="doctor.py", description="Check the firstwright install.")
    parser.add_argument("--session", help="This session's id, to tell which hooks fired in it.")
    parser.add_argument("--transcript", help="This session's transcript, for the installed skills.")
    parser.add_argument("--claude-version", help="Output of `claude --version` (run it when omitted).")
    parser.add_argument("--data-dir", help="The plugin data folder (CLAUDE_PLUGIN_DATA).")
    parser.add_argument("--json", action="store_true", help="Print every check as JSON.")
    args = parser.parse_args(argv)
    session = args.session if args.session and "$" not in args.session else None
    if args.data_dir and "$" not in args.data_dir:
        os.environ["CLAUDE_PLUGIN_DATA"] = args.data_dir
    elif not os.environ.get("CLAUDE_PLUGIN_DATA") or "$" in os.environ["CLAUDE_PLUGIN_DATA"]:
        found = default_data_dir()
        if found:
            os.environ["CLAUDE_PLUGIN_DATA"] = str(found)

    beats = fwlib.read_heartbeats()
    note = load_options(beats, session)
    installed = installed_skills(session, args.transcript)
    version = _manifest().get("version", "unknown")

    def plain(check_id, lines, status=INFO):
        return {"id": check_id, "status": status, "lines": lines}

    def flagged(check_id, lines, *bad):
        return plain(check_id, lines, WARN if any(b in line for line in lines for b in bad) else OK)

    def full(check_id, result):
        lines, status, data = result
        return {"id": check_id, "status": status, "lines": lines, **data}

    checks = [
        flagged("claude_version", section_version(args.claude_version), "unknown", "too old"),
        plain("plugin_folder", *section_plugin_folder(data_dir=os.environ.get("CLAUDE_PLUGIN_DATA"))),
        flagged("python", section_python(beats), "WARNING"),
        plain("hooks", section_hooks(session, beats)),
        flagged("policy", section_policy() + section_guard() + section_role_maps(),
                "too long", "over the cap", "could not", "Ignored", "Role map:"),
        flagged("slots", section_slots(installed), "warning:"),
        flagged("options", section_options(note), "invalid value"),
        full("tracker", section_tracker(installed)),
        full("eject_drift", section_drift()),
        full("automatic_checks", section_automatic_checks()),
        full("old_setup", section_old_setup()),
        plain("cleanup", section_cleanup()),
    ]
    if args.json:
        print(json.dumps({"plugin_version": version, "checks": checks}, indent=2))
    else:
        blocks = [[f"firstwright doctor (plugin {version})"]] + [c["lines"] for c in checks]
        print("\n\n".join("\n".join(lines) for lines in blocks))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - doctor must exit cleanly
        if "--json" in sys.argv:
            print(json.dumps({"error": f"firstwright doctor hit an error: {exc}", "checks": []}))
        else:
            print(f"firstwright doctor hit an error: {exc}")
        sys.exit(0)
