"""Shared stdlib helper for every firstwright hook script.

Scripts live next to this file, so `import fwlib` works without path setup
(Python puts the running script's folder on sys.path).
"""

import functools
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

cache = functools.cache

PLUGIN_PREFIX = "firstwright:"
CONFIG_FILE = "config.json"
PROJECT_MEMORY_FILE = "project.md"
TEST_FACTS_FILE = "testing.md"
TEST_FACTS_CAP = 1_500
PROJECT_MEMORY_CAP = 2_000
TASTE_FILE = "taste.md"
TASTE_CAP = 1_500
HANDOFF_FILE = "handoff.md"
HANDOFF_NOTES = "handoffs/branches"  # in the main checkout's .firstwright/, as <branch>.md

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


# --- locations ---------------------------------------------------------------


def plugin_root():
    """The plugin folder: CLAUDE_PLUGIN_ROOT, else derived from this file."""
    env = os.environ.get("CLAUDE_PLUGIN_ROOT")
    return Path(env) if env else Path(__file__).resolve().parent.parent


def data_dir():
    """The plugin's persistent data folder (CLAUDE_PLUGIN_DATA), or None when unset."""
    env = os.environ.get("CLAUDE_PLUGIN_DATA")
    return Path(env) if env else None


def project_dir():
    """The project folder: CLAUDE_PROJECT_DIR, else the current directory."""
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    return Path(env) if env else Path.cwd()


def user_config_dir():
    """The user's firstwright config folder, honouring XDG_CONFIG_HOME."""
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "firstwright"


def project_folder():
    """The project's firstwright folder (`.firstwright/`)."""
    return project_dir() / ".firstwright"


# --- role table and options --------------------------------------------------


@cache
def load_roles():
    """The role table (roles.json), the single source of truth for roles and option defaults."""
    return json.loads((plugin_root() / "roles.json").read_text(encoding="utf-8"))


def _parse_option(raw, spec):
    kind = spec.get("type", "string")
    value = raw.strip()
    if kind == "boolean":
        lowered = value.lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        raise ValueError(raw)
    if kind == "number":
        number = float(value)
        number = int(number) if number.is_integer() else number
        if "min" in spec and number < spec["min"]:
            raise ValueError(raw)
        return number
    if "choices" in spec and value not in spec["choices"]:
        raise ValueError(raw)
    return value


def _settings():
    """The module that reads firstwright.conf, or None in a portable skill, which carries only this file.

    It is imported here and not at the top, because it needs this module itself.
    """
    if not Path(__file__).with_name("settings.py").is_file():
        return None
    import settings

    return settings


def option(key):
    """An option from firstwright.conf, else from CLAUDE_PLUGIN_OPTION_<KEY>, else the role-table default.

    Claude Code exports an option only when a value is saved, so the default always
    comes from roles.json. Invalid values fall back to the default (and are reported
    by `option_warnings`).
    """
    spec = load_roles()["options"][key]
    conf = _settings()
    if conf and (value := conf.option(key)) is not None:
        return value
    raw = os.environ.get(f"CLAUDE_PLUGIN_OPTION_{key.upper()}")
    if raw is None:
        return spec["default"]
    try:
        return _parse_option(raw, spec)
    except ValueError:
        return spec["default"]


def _expected(spec):
    kind = spec.get("type", "string")
    if kind == "boolean":
        return "true or false"
    if kind == "number":
        return f"a number of at least {spec['min']}" if "min" in spec else "a number"
    return "one of " + ", ".join(spec["choices"]) if "choices" in spec else "text"


def _shown(value):
    return str(value).lower() if isinstance(value, bool) else str(value)


def option_warnings():
    """One line per saved option value that is invalid and so falls back to its default."""
    lines, conf = [], _settings()
    for key, spec in load_roles()["options"].items():
        raw = os.environ.get(f"CLAUDE_PLUGIN_OPTION_{key.upper()}")
        if raw is None:
            continue
        try:
            _parse_option(raw, spec)
        except ValueError:
            if conf and conf.option(key) is not None:
                continue  # firstwright.conf wins, so the option does not matter
            lines.append(
                f"firstwright: option '{key}' has the invalid value '{' '.join(raw.split())}' (expected"
                f" {_expected(spec)}), so '{_shown(spec['default'])}' is used."
                " Run /firstwright:setup to fix it."
            )
    return lines


def is_main_session(payload):
    """True when the hook input comes from the main session (no `agent_type` key)."""
    return isinstance(payload, dict) and "agent_type" not in payload


def agent_role(agent_type):
    """The firstwright role name for an agent name (`agent_type`), or None."""
    if not isinstance(agent_type, str) or not agent_type.startswith(PLUGIN_PREFIX):
        return None
    name = agent_type[len(PLUGIN_PREFIX):]
    return name if name in load_roles()["roles"] else None


def role_for(payload):
    """The firstwright role for the hook input, with its `name`, or None.

    None means the main session or an agent firstwright does not own.
    """
    if not isinstance(payload, dict):
        return None
    name = agent_role(payload.get("agent_type"))
    return dict(load_roles()["roles"][name], name=name) if name else None


# --- config ------------------------------------------------------------------


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _merge(base, override):
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def scope_config(scope, name=CONFIG_FILE):
    """One scope's JSON file with the values of its firstwright.conf over it; missing or malformed files count as empty."""
    data = _read_json((user_config_dir() if scope == "user" else project_folder()) / name)
    conf = _settings()
    return _merge(data, conf.overlay(scope, name)) if conf else data


def load_config(name=CONFIG_FILE):
    """User config merged with project config (project wins)."""
    return _merge(scope_config("user", name), scope_config("project", name))


def _read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def collect_project_memory(project_dir_override=None, *, truncate=False):
    """Return (context_text, warnings) for `.firstwright/project.md`."""
    folder = (Path(project_dir_override) / ".firstwright") if project_dir_override else project_folder()
    body = _read_text(folder / PROJECT_MEMORY_FILE)
    if not body:
        return "", []
    if len(body) > PROJECT_MEMORY_CAP:
        if truncate:
            suffix = "\n...(truncated to cap)"
            trimmed = body[: max(0, PROJECT_MEMORY_CAP - len(suffix))].rstrip() + suffix
            return f"# firstwright project memory (`.firstwright/project.md`)\n\n{trimmed}", []
        return "", [
            f"firstwright: project.md ({len(body):,} chars) exceeds the {PROJECT_MEMORY_CAP:,}-char cap and was skipped."
        ]
    return f"# firstwright project memory (`.firstwright/project.md`)\n\n{body}", []


def collect_test_facts():
    """Return (context_text, warnings) for `.firstwright/testing.md`. A worktree without one uses that of the main checkout."""
    trees = worktrees(project_dir())
    places = [project_folder(), *(Path(path) / ".firstwright" for path, _ in trees[:1])]
    body = next(filter(None, (_read_text(folder / TEST_FACTS_FILE) for folder in places)), "")
    if len(body) > TEST_FACTS_CAP:
        return "", [f"firstwright: testing.md ({len(body):,} chars) exceeds the {TEST_FACTS_CAP:,}-char cap and was skipped."]
    return (f"# Test facts of this project (`.firstwright/testing.md`)\n\n{body}" if body else ""), []


def collect_taste(project_dir_override=None):
    """Return (context_text, warnings) for user + project taste.md (project wins)."""
    user = _read_text(user_config_dir() / TASTE_FILE)
    folder = (Path(project_dir_override) / ".firstwright") if project_dir_override else project_folder()
    project = _read_text(folder / TASTE_FILE)
    if not user and not project:
        return "", []
    kept, warns, room = {}, [], TASTE_CAP
    for name, body in (("project", project), ("user", user)):
        if not body:
            continue
        if len(body) <= room:
            kept[name] = body
            room -= len(body)
        else:
            warns.append(
                f"firstwright: {name} taste.md ({len(body):,} chars) exceeds the {TASTE_CAP:,}-char cap and was skipped."
            )
    if not kept:
        return "", warns
    lines = ["# firstwright taste (learned preferences; project wins over user)"]
    if "user" in kept:
        lines += ["", "## User taste", kept["user"]]
    if "project" in kept:
        lines += ["", "## Project taste", kept["project"]]
    return "\n".join(lines), warns


@cache
def worktrees(folder):
    """[(path, branch), ...] of the repository at folder, the main checkout first; a detached one has branch "". [] without git."""
    try:
        res = subprocess.run(
            ["git", "-C", str(folder), "worktree", "list", "--porcelain"],
            capture_output=True, encoding="utf-8", errors="replace", timeout=3, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in res.stdout.splitlines() if res.returncode == 0 else ():
        if line.startswith("worktree "):
            found.append((line[9:].strip(), ""))
        elif line.startswith("branch refs/heads/"):
            found[-1] = (found[-1][0], line[18:].strip())
    return found


def handoff_place(root):
    """(folder that holds the project's notes, this branch) of the checkout at root (links resolved), or None without git.

    The folder is the first one git lists, which all worktrees share: the main checkout, or the
    repository itself when it is bare or a submodule. A submodule's own checkout is not in the list.
    """
    trees = worktrees(root)
    if not trees:
        return None
    branch = {os.path.realpath(path): b for path, b in trees}.get(root, trees[0][1])
    # Detached worktrees can have the same folder name, so the full path tells them apart.
    return Path(trees[0][0]), branch or f"detached-{os.path.basename(root)}-{zlib.crc32(os.fsencode(root)):08x}"


def _age(path):
    """When a note was written; 0 for a missing or empty one."""
    try:
        info = path.stat()
    except OSError:
        return 0
    return info.st_mtime if info.st_size else 0


def _find_handoff(base):
    """(this checkout's note or None, a newer or the only other note or None, where that one is from, this branch).

    Notes live in the main checkout, one per branch, so they outlive the worktree that wrote them.
    `.firstwright/handoff.md` is the place from before that. It still counts for its own checkout.
    """
    old = base / ".firstwright" / HANDOFF_FILE
    root = git_root(base / "_")
    place = handoff_place(root) if root else None
    if not place:
        return old if _age(old) else None, None, "", ""
    main, branch = place
    folder = main / ".firstwright" / HANDOFF_NOTES
    mine = max(folder / f"{branch}.md", old, key=_age)
    newest = max([*folder.rglob("*.md"), main / ".firstwright" / HANDOFF_FILE], key=_age)
    # Worktrees that run side by side need no word about each other. The main checkout does: work ends up there.
    if _age(newest) <= _age(mine) or (_age(mine) and os.path.realpath(main) != root):
        return mine if _age(mine) else None, None, "", branch
    origin = f"branch `{newest.relative_to(folder).with_suffix('').as_posix()}`" if folder in newest.parents else "the main checkout"
    day = time.strftime("%Y-%m-%d", time.localtime(_age(newest)))
    return mine if _age(mine) else None, newest, f"{origin}, {day}", branch


def collect_handoff(heading, cap, project_dir_override=None):
    """Return (whole_note, pointer) for the handoff note, each under `heading`.

    A handoff note is never cut: callers load `whole_note` when it fits and `pointer` otherwise.
    `whole_note` is "" when the note is over `cap`; both are "" with no note. Without a note of its own,
    a session gets the newest one of another branch: reading it there itself can need the user's permission.
    """
    path, other, origin, branch = _find_handoff(Path(project_dir_override) if project_dir_override else project_dir())
    if path and other:
        heading += f"\nThis project has a newer note, from {origin}: `{other}`. Read it too before you continue earlier work."
    elif other:
        path = other
        heading += f"\nThis branch (`{branch}`) has no note. This is the project's newest one, from {origin}. Use it only to continue that work."
    body = _read_text(path) if path else ""
    if not body:
        return "", ""
    pointer = (
        f"{heading}\nNot loaded here: the note ({len(body):,} chars) is too long to load at session start. "
        f"{'To continue it' if path == other else 'Before any other work'}, read the whole file and catch up from it: `{path}`"
    )
    return (f"{heading}\n{body}" if len(body) <= cap else ""), pointer


# --- scratch paths -----------------------------------------------------------


def _within(path, root):
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # different drives on Windows
        return False


@cache
def scratch_roots():
    """System temp folders, as given and with links resolved.

    These are the folders Python's tempfile searches: TMPDIR/TEMP/TMP, then the OS's
    standard temp folders. So the shared POSIX temp folder counts even when TMPDIR
    points elsewhere (macOS), and so do the Windows temp folders. The current folder,
    which tempfile tries last, never counts; neither do filesystem roots (a TEMP of `/`)
    or folders that do not exist.
    """
    temp = tempfile.gettempdir()
    found = [temp]
    candidates = getattr(tempfile, "_candidate_tempdir_list", None)
    if candidates is not None:
        try:
            found += candidates()
        except (OSError, TypeError):
            pass
    try:
        cwd = os.path.realpath(os.getcwd())
    except OSError:
        cwd = None
    roots = set()
    for folder in found:
        if not folder or not os.path.isabs(folder) or not os.path.isdir(folder):
            continue
        real = os.path.realpath(folder)
        if os.path.dirname(real) == real or (folder != temp and real == cwd):
            continue
        roots.update({os.path.abspath(folder), os.path.realpath(folder)})
    return sorted(roots)


_SEPARATORS = re.compile(r"[\\/]+")
_SCRATCHPAD_ID = re.compile(r"[0-9]{12}")


def _is_claude_dir(name):
    return name == "claude" or name.startswith("claude-")


def _parts(path):
    parts = [p for p in _SEPARATORS.split(str(path)) if p]
    return [p.lower() for p in parts] if os.name == "nt" else parts


def is_session_scratchpad(path, session_id, roots=None):
    """True when the path is inside a Claude Code session scratchpad.

    Two layouts exist, whatever the temp root is on this OS:
    - `claude-<uid>/<project>/<session_id>/scratchpad` (or `claude/...`): only this session's;
    - `claude/s/<12 digits>/scratchpad` (or `claude-<uid>/...`): carries no session id,
      so any such scratchpad counts.
    The `claude` folder must sit directly in a scratch root (`roots`, default
    `scratch_roots()`), so a look-alike folder elsewhere never counts.
    Both `/` and `\\` separate parts, so Windows-style paths match on every OS.
    """
    parts = _parts(path)
    anchors = [_parts(root) for root in (scratch_roots() if roots is None else roots)]
    for i in range(2, len(parts) - 1):
        if parts[i + 1] != "scratchpad" or not _is_claude_dir(parts[i - 2]):
            continue
        if parts[: i - 2] not in anchors:
            continue
        if session_id and parts[i] == session_id:
            return True
        if parts[i - 1] == "s" and _SCRATCHPAD_ID.fullmatch(parts[i]):
            return True
    return False


def is_scratch_path(path, payload=None):
    """True when the path is under the system temp folder or this session's scratchpad.

    Both the given path and its link-resolved path must be scratch, so a link inside
    scratch that points elsewhere never counts.
    """
    expanded = os.path.expanduser(str(path))
    candidates = {os.path.abspath(expanded), os.path.realpath(expanded)}
    session_id = payload.get("session_id") if isinstance(payload, dict) else None
    return all(
        is_session_scratchpad(p, session_id) or any(_within(p, r) for r in scratch_roots())
        for p in candidates
    )


# Git Bash's first path part for a drive letter (`/c`) or its temp folder.
_GIT_BASH_TOP = re.compile(r"/(?:([A-Za-z])|tmp)(?=/|$)")


def native_path(path):
    """A path written in a shell command, in this OS's own form.

    On Windows the Bash tool runs Git Bash, which writes `C:\\x` as `/c/x` and maps
    `/tmp` to the user's temp folder; those become native paths. Any other path, and
    every path on other systems, is returned unchanged.
    """
    if os.path.sep != "\\" or not path.startswith("/") or path.startswith("//"):
        return path
    m = _GIT_BASH_TOP.match(path)
    if m is None:
        return path
    rest = path[m.end():].replace("/", "\\")
    if m.group(1):
        return m.group(1).upper() + ":\\" + rest.lstrip("\\")
    return tempfile.gettempdir() + rest


def git_root(path):
    """The nearest folder above the path (links resolved) that holds `.git`, or None."""
    folder = os.path.dirname(os.path.realpath(os.path.expanduser(str(path))))
    while True:
        if os.path.exists(os.path.join(folder, ".git")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def is_loose_scratch(path, payload=None):
    """True for an absolute scratch path that is not inside a git work tree.

    A git repo inside a temp folder or scratchpad is a real work tree, so it does not
    count. Relative paths never count: a hook cannot know the shell's current folder.
    """
    expanded = os.path.expanduser(str(path))
    return (
        os.path.isabs(expanded)
        and is_scratch_path(expanded, payload)
        and git_root(expanded) is None
    )


# --- hook I/O ----------------------------------------------------------------


def read_input(stream=None):
    """The hook input as a dict, or None when stdin is empty, malformed or not an object.

    A hook input also records this script's heartbeat (see `heartbeat`). Stdin is read
    as UTF-8 bytes, whatever the console encoding (Windows uses a code page).
    """
    try:
        if stream is not None:
            text = stream.read()
        else:
            text = sys.stdin.buffer.read().decode("utf-8", "replace")
        data = json.loads(text)
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(data, dict):
        return None
    heartbeat(data)
    record_session_model(data)
    return data


# --- session model -----------------------------------------------------------

SESSIONS_DIR = "sessions"
SESSION_TTL = 30 * 24 * 3600
_SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _session_file(session_id):
    folder = data_dir()
    if folder is None or not isinstance(session_id, str) or not _SESSION_ID.fullmatch(session_id):
        return None
    return folder / SESSIONS_DIR / f"{session_id}.json"


def record_session_model(payload):
    """At SessionStart, save the input's `model` as `<data dir>/sessions/<session id>.json`.

    Hooks that need the session model before the transcript names one (the first Agent
    call of a session) read it back with `session_model`. An input without a model
    (e.g. some resumes) keeps the earlier record. Records older than SESSION_TTL are
    pruned on write. Silent when there is no data dir; never raises.
    """
    try:
        if not isinstance(payload, dict) or payload.get("hook_event_name") != "SessionStart":
            return
        model = payload.get("model")
        path = _session_file(payload.get("session_id"))
        if not isinstance(model, str) or not model or path is None:
            return
        write_atomic(path, json.dumps({"model": model, "time": time.time()}))
        cutoff = time.time() - SESSION_TTL
        for entry in os.scandir(path.parent):
            try:
                if entry.name.endswith(".json") and entry.stat().st_mtime < cutoff:
                    os.unlink(entry.path)
            except OSError:
                pass
    except Exception:  # noqa: BLE001, S110 - recording must never break a hook
        pass


def session_model(session_id):
    """The model recorded at this session's SessionStart, or None."""
    path = _session_file(session_id)
    record = _read_json(path) if path is not None else None
    model = record.get("model") if isinstance(record, dict) else None
    return model if isinstance(model, str) and model else None


# --- heartbeat ---------------------------------------------------------------

HEARTBEAT_DIR = "heartbeat"
OPTION_ENV_PREFIX = "CLAUDE_PLUGIN_OPTION_"
_SCRIPT_NAME = re.compile(r"[A-Za-z0-9_-]+")


def heartbeat(payload, script=None):
    """Record that this hook script ran: `<data dir>/heartbeat/<script>.json`.

    One small file per script, replaced atomically, so hooks never contend. It holds
    the session id, the event, the time and the option values Claude Code exported
    (doctor reads them, since skill commands do not get them). Only hook inputs (with
    `hook_event_name`) count. Silent when there is no data dir; never raises.
    """
    try:
        folder = data_dir()
        if folder is None or not isinstance(payload, dict) or "hook_event_name" not in payload:
            return
        name = script or Path(sys.argv[0]).stem
        if not _SCRIPT_NAME.fullmatch(name or ""):
            return
        record = {
            "script": name,
            "event": payload.get("hook_event_name"),
            "session_id": payload.get("session_id"),
            "time": time.time(),
            "options": {
                key[len(OPTION_ENV_PREFIX):].lower(): value
                for key, value in os.environ.items()
                if key.startswith(OPTION_ENV_PREFIX)
            },
        }
        write_atomic(folder / HEARTBEAT_DIR / f"{name}.json", json.dumps(record))
    except Exception:  # noqa: BLE001, S110 - a heartbeat must never break a hook
        pass


def save_state(state):
    """Write the project's state.json, or nothing when it cannot be written or a link leads it out of the project.

    This runs by itself at session start, and a downloaded project brings its own links.
    """
    path, root = project_folder() / "state.json", os.path.realpath(project_dir())
    if os.path.commonpath([root, os.path.realpath(path)]) != root:
        return
    try:
        write_atomic(path, json.dumps(state, indent=2) + "\n")
    except OSError:
        pass


def write_atomic(path, text):
    """Write text to path through a temp file in the same folder and an atomic replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_heartbeats():
    """{script: record} from the heartbeat folder; empty when unset or unreadable."""
    folder = data_dir()
    found = {}
    if folder is None:
        return found
    try:
        paths = sorted((folder / HEARTBEAT_DIR).glob("*.json"))
    except OSError:
        return found
    for path in paths:
        record = _read_json(path)
        if record:
            found[path.stem] = record
    return found


def emit(obj):
    """Write one JSON object to stdout for Claude Code."""
    sys.stdout.write(json.dumps(obj))
    sys.stdout.flush()


def emit_context(event, text):
    """Add text to the model's context for SessionStart, SubagentStart and similar events."""
    emit({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}})


def emit_decision(decision, reason):
    """A PreToolUse permission decision: "allow", "deny" or "ask"."""
    emit(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        }
    )


def emit_updated_input(updated, message=""):
    """A PreToolUse rewrite of the tool input, with no permission decision; the message goes to the user."""
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": updated}}
    emit(dict(out, systemMessage=message) if message else out)
