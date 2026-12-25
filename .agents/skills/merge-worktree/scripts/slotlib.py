"""Skill slot resolution: role-table defaults, user and project choices, installed skills.

Used by the SubagentStart hook (slots.py), the `skills` command (skills_cmd.py) and,
through `warnings()`, by session-start and doctor checks.

A slot value of "builtin" means "follow the guidance in your own agent file".
"""

import hashlib
import json
import os
import re
import time
from pathlib import Path

import fwlib

BUILTIN = "builtin"
SKILLS_FILE = "skills.json"


# --- choices -----------------------------------------------------------------


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_choices():
    """{"user": {...}, "project": {...}} from firstwright.conf and skills.json; malformed files count as empty."""
    return {scope: fwlib.scope_config(scope, SKILLS_FILE) for scope in ("user", "project")}


def _entry(choices, scope, role, slot):
    entry = choices.get(scope, {}).get(role, {})
    entry = entry.get(slot) if isinstance(entry, dict) else None
    return entry if isinstance(entry, dict) else {}


def extras_for(choices, role, slot, scope="project"):
    """(the extra skills that count for a choice in this scope, where they come from).

    A choice without extras of its own takes over those of the user, else the slot's own.
    """
    for source in ("project", "user") if scope == "project" else ("user",):
        extras = _entry(choices, source, role, slot).get("extras")
        if isinstance(extras, list):
            return [e for e in extras if isinstance(e, str)], source
    return next(list(s.get("extras", [])) for s in role_slots(role) if s["name"] == slot), "default"


# --- installed skills --------------------------------------------------------


def claude_config_dir():
    """The Claude config folder: CLAUDE_CONFIG_DIR (`~` expanded, made absolute), else
    `~/.claude`."""
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(os.path.abspath(os.path.expanduser(env))) if env else Path.home() / ".claude"


LISTING_MARK = b'"skill_listing"'
LISTING_CACHE = "listing-cache"
_CHUNK = 8 << 20
_PRINT = 4096


def _fold(names, line):
    """Fold one transcript line (bytes) into the name set; returns the new set."""
    try:
        record = json.loads(line.decode("utf-8", errors="replace"))
    except ValueError:
        return names
    if not isinstance(record, dict) or record.get("isSidechain"):
        return names
    listing = record.get("attachment")
    if not isinstance(listing, dict) or listing.get("type") != "skill_listing":
        return names
    if listing.get("isInitial") or names is None:
        names = set()
    names.update(n for n in listing.get("names") or [] if isinstance(n, str))
    for key in ("removedNames", "removed"):
        names.difference_update(listing.get(key) or [])
    return names


def _scan(handle, offset, names):
    """Fold complete lines from offset on; returns (names, offset after the last newline, rest).

    Raw bytes are searched for the listing mark in large chunks, so only the few
    matching lines are decoded.
    """
    handle.seek(offset)
    carry = b""
    while True:
        chunk = handle.read(_CHUNK)
        if not chunk:
            return names, offset, carry
        data = carry + chunk if carry else chunk
        end = data.rfind(b"\n") + 1
        hit = data.find(LISTING_MARK, 0, end)
        while hit != -1:
            start = data.rfind(b"\n", 0, hit) + 1
            stop = data.find(b"\n", hit, end)
            names = _fold(names, data[start:stop])
            hit = data.find(LISTING_MARK, stop, end)
        carry = data[end:]
        offset += end


def _fingerprint(handle, offset):
    """Hash of the bytes at the start and just before offset, to spot a rewritten file."""
    handle.seek(0)
    head = handle.read(min(offset, _PRINT))
    handle.seek(max(offset - _PRINT, 0))
    tail = handle.read(offset - max(offset - _PRINT, 0))
    return hashlib.sha256(head + b"\0" + tail).hexdigest()


def _listing_cache_file(transcript_path):
    folder = fwlib.data_dir()
    if folder is None:
        return None
    key = hashlib.sha256(os.fsencode(os.path.abspath(transcript_path))).hexdigest()[:32]
    return folder / LISTING_CACHE / f"{key}.json"


CACHE_TTL = 30 * 24 * 3600  # same policy as fwlib's session records
TMP_TTL = 3600
PRUNE_EVERY = 24 * 3600
PRUNE_STAMP = ".last-prune"


def _prune_listing_cache(folder):
    """At most once a day, drop cache entries older than CACHE_TTL and temp files left
    by a killed atomic write older than TMP_TTL. Only regular files directly in the
    cache folder are touched; symlinks are skipped. Never raises.
    """
    try:
        now = time.time()
        stamp = Path(folder) / PRUNE_STAMP
        try:
            if now - stamp.stat().st_mtime < PRUNE_EVERY:
                return
        except FileNotFoundError:
            pass
        stamp.touch()
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.endswith(".json"):
                    ttl = CACHE_TTL
                elif entry.name.startswith(".") and entry.name.endswith(".tmp"):
                    ttl = TMP_TTL
                else:
                    continue
                try:
                    if (
                        entry.is_file(follow_symlinks=False)
                        and now - entry.stat(follow_symlinks=False).st_mtime > ttl
                    ):
                        os.unlink(entry.path)
                except OSError:
                    pass
    except Exception:  # noqa: BLE001, S110 - pruning must never break a read
        pass


def read_listing(transcript_path):
    """Skill names from the transcript's `skill_listing` attachments, folded in order.

    An `isInitial` listing replaces the set; later ones add (and may remove) names.
    Returns None when the transcript is missing or holds no listing yet.

    The folded result and the byte offset reached are cached per transcript in the
    plugin data folder; when the transcript only grew, reading resumes from there.
    """
    if not transcript_path:
        return None
    cache_file = _listing_cache_file(transcript_path)
    cached = _read_json(cache_file) if cache_file else {}
    names, offset = None, 0
    try:
        with open(transcript_path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            start = cached.get("offset")
            if (
                isinstance(start, int)
                and 0 < start <= size
                and cached.get("fingerprint") == _fingerprint(handle, start)
            ):
                saved = cached.get("names")
                names = {n for n in saved if isinstance(n, str)} if isinstance(saved, list) else None
                offset = start
            names, reached, rest = _scan(handle, offset, names)
            if cache_file and reached != offset:
                record = {
                    "offset": reached,
                    "fingerprint": _fingerprint(handle, reached),
                    "names": None if names is None else sorted(names),
                }
    except OSError:
        return None
    if cache_file and reached != offset:
        try:
            fwlib.write_atomic(cache_file, json.dumps(record))
        except OSError:
            pass  # the cache only saves time
        else:
            _prune_listing_cache(cache_file.parent)
    if LISTING_MARK in rest:  # a last line without its newline yet: use it, do not cache it
        names = _fold(names, rest)
    return names


def _frontmatter_name(skill_md):
    try:
        text = skill_md.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.match(r"---\s*\n(.*?)\n---", text, re.DOTALL)
    if not match:
        return None
    found = re.search(r"^name:\s*['\"]?([^'\"\n]+?)['\"]?\s*$", match.group(1), re.MULTILINE)
    return found.group(1) if found else None


def _skills_in(folder):
    """Skill names (folder name and frontmatter name) under a skills folder."""
    names = set()
    try:
        entries = list(Path(folder).iterdir())
    except OSError:
        return names
    for entry in entries:
        skill_md = entry / "SKILL.md"
        if skill_md.is_file():
            names.add(entry.name)
            front = _frontmatter_name(skill_md)
            if front:
                names.add(front)
    return names


def _plugin_skill_folders(install_path):
    root = Path(install_path)
    manifest = _read_json(root / ".claude-plugin" / "plugin.json")
    declared = manifest.get("skills")
    if isinstance(declared, str):
        declared = [declared]
    if isinstance(declared, list) and declared:
        return [root / p for p in declared if isinstance(p, str)]
    return [root / "skills"]


def _same_path(a, b):
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except (TypeError, ValueError):
        return False


def _static_plugins():
    """{plugin name: {"enabled": bool, "skills": set}} from the static Claude Code files."""
    config = claude_config_dir()
    project = fwlib.project_dir()
    enabled = {}
    for settings in (
        config / "settings.json",
        project / ".claude" / "settings.json",
        project / ".claude" / "settings.local.json",
    ):
        value = _read_json(settings).get("enabledPlugins")
        if isinstance(value, dict):
            enabled.update(value)
    installed = _read_json(config / "plugins" / "installed_plugins.json").get("plugins")
    plugins = {}
    for key, entries in (installed or {}).items() if isinstance(installed, dict) else ():
        name = key.split("@", 1)[0]
        info = plugins.setdefault(name, {"enabled": False, "skills": set()})
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            if entry.get("scope") in ("project", "local") and not _same_path(
                entry.get("projectPath", ""), project
            ):
                continue
            if enabled.get(key) is True:
                info["enabled"] = True
                for folder in _plugin_skill_folders(entry.get("installPath", "")):
                    info["skills"].update(_skills_in(folder))
    return plugins


class Installed:
    """Which skills this session can load.

    `status(name)` is True (installed), False (positively missing) or None (cannot tell).
    """

    def __init__(self, transcript_path=None):
        self.listing = read_listing(transcript_path)
        self.source = "transcript" if self.listing is not None else "static"
        if self.listing is None:
            config = claude_config_dir()
            self.local = _skills_in(config / "skills") | _skills_in(
                fwlib.project_dir() / ".claude" / "skills"
            )
            self.plugins = _static_plugins()
            self.own = _skills_in(fwlib.plugin_root() / "skills")

    def status(self, name):
        if name == BUILTIN:
            return True
        if self.listing is not None:
            return name in self.listing
        if name in self.local:
            return True
        plugin, sep, skill = name.partition(":")
        if not sep:
            return None  # bundled or unknown unscoped skill
        if plugin == fwlib.PLUGIN_PREFIX[:-1]:
            return skill in self.own
        info = self.plugins.get(plugin)
        if info is None:
            return None  # unknown plugin, possibly loaded with --plugin-dir
        if not info["enabled"]:
            return False
        return skill in info["skills"]

    def names(self):
        """Every skill name known to be installed (static mode misses bundled and --plugin-dir skills)."""
        if self.listing is not None:
            return set(self.listing)
        names = set(self.local)
        names.update(f"{fwlib.PLUGIN_PREFIX}{s}" for s in self.own)
        for plugin, info in self.plugins.items():
            if info["enabled"]:
                names.update(f"{plugin}:{s}" for s in info["skills"])
        return names


def at_session_start(payload):
    """Installed for a SessionStart hook with input `payload`.

    On `resume` Claude Code runs SessionStart hooks before it writes this run's skill
    listing, so the transcript's last listing is the previous run's and can predate a
    plugin install or removal; the static files are read instead.
    """
    if payload.get("source") == "resume":
        return Installed()
    return Installed(payload.get("transcript_path"))


# --- resolution --------------------------------------------------------------


def role_slots(role):
    return fwlib.load_roles()["roles"][role].get("slots", [])


def role_enabled(role):
    flag = fwlib.load_roles()["roles"][role].get("optional")
    return True if not flag else bool(fwlib.option(flag))


def resolve(role, installed, choices=None):
    """Resolved slots for a role: dicts with slot, skill, source, chosen, extras, warnings.

    The chosen skill comes from project, then user, then the role-table default.
    A chosen skill that is positively missing falls back to the default, then to the
    slot's `fallback`, then to builtin; only a missing user or project choice warns.
    """
    choices = load_choices() if choices is None else choices
    resolved = []
    for slot in role_slots(role):
        name = slot["name"]
        project, user = _entry(choices, "project", role, name), _entry(choices, "user", role, name)
        chosen, source = slot["default"], "default"
        for scope, entry in (("project", project), ("user", user)):
            if isinstance(entry.get("skill"), str) and entry["skill"].strip():
                chosen, source = entry["skill"].strip(), scope
                break
        extras, extras_source = extras_for(choices, role, name)

        warnings = []
        skill, final_source = chosen, source
        if installed.status(chosen) is False:
            if source != "default":
                warnings.append(
                    f"firstwright: {role} slot '{name}' is set to '{chosen}' in the {source} "
                    f"settings, but that skill is not installed; using the default instead."
                )
            skill, final_source = BUILTIN, "builtin"
            for candidate, label in (
                (slot["default"], "default"),
                (slot.get("fallback"), "fallback"),
            ):
                if candidate and candidate != chosen and installed.status(candidate) is not False:
                    skill, final_source = candidate, label
                    break

        kept = []
        for extra in extras:
            if installed.status(extra) is False:
                if extras_source != "default":
                    warnings.append(
                        f"firstwright: {role} slot '{name}' extra '{extra}' from the "
                        f"{extras_source} settings is not installed; skipping it."
                    )
            else:
                kept.append(extra)

        resolved.append(
            {
                "slot": name,
                "skill": skill,
                "source": final_source,
                "chosen": chosen,
                "chosen_source": source,
                "extras": kept,
                "warnings": warnings,
            }
        )
    return resolved


def warnings(installed, choices=None):
    """One-line warnings for every enabled role (for session start and doctor)."""
    choices = load_choices() if choices is None else choices
    lines = []
    for role in fwlib.load_roles()["roles"]:
        if role_enabled(role):
            for slot in resolve(role, installed, choices):
                lines.extend(slot["warnings"])
    return lines


# --- addenda -----------------------------------------------------------------


def role_addenda(role):
    """[(scope, text)] from the user then project `roles/<role>.md`, skipping empty files."""
    found = []
    for scope, folder in (("user", fwlib.user_config_dir()), ("project", fwlib.project_folder())):
        try:
            text = (folder / "roles" / f"{role}.md").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            found.append((scope, text))
    return found
