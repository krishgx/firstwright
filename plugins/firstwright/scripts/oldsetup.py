"""The hand-installed setup firstwright replaces: what each piece is, how to find it, how to remove it.

Doctor reports the pieces; migrate removes them. This module only reads: `find()` returns
each piece found with a data description of its removal (`remove`), and never changes a file.

Removal actions (the `remove` dict, always with `action` and `path`):
- `delete_file`: delete the file.
- `delete_tree`: delete the folder and everything in it.
- `unlink`: delete the symlink only; its target is never touched.
- `drop_lines`: remove exactly these `lines`, at these 0-based `indexes`, from the text file,
  keeping every other line.
- `drop_json_keys`: remove each key path in `keys` from the JSON file, keeping all other content.
- `drop_hook_commands`: remove from the settings file's `hooks` every hook whose command is
  listed in `commands` (then any matcher entry or event left empty).
- `launchd_unload_then_delete`: unload the launchd job `label`, then delete the plist file.

Paths under the Claude config folder honour CLAUDE_CONFIG_DIR; `~/.local/bin` and
`~/Library/LaunchAgents` come from HOME.
"""

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import slotlib

AGENTS = ("fullstack-developer", "security-reviewer", "surgeon-reviewer", "test-automator", "ui-designer")
# A bare-named agent counts only when its text carries one of these (the old framework's wording).
AGENT_MARKERS = ("orchestrator", "agentfw", "agent-guards")
SKILL_COPIES = ("grill", "grill-docs", "make-spec", "handoff", "retro", "test-first", "wayfinder",
                "research", "founder-research")
POLICY_MARKER = "<!-- agentfw:policy"
POLICY_IMPORT = re.compile(r"^@\S*orchestration/POLICY\.md\s*$")
HOOK_MATCH = ("agent-guards/", "agentfw")
LAUNCHD_LABEL = "local.agentfw.cleanup"
PANEL_PLUGIN = "agentfw@krish-mods"
PANEL_MARKET = "krish-mods"


@dataclass(frozen=True)
class Piece:
    id: str
    label: str
    kind: str  # agent, dir, market, file, lines, json_keys, hooks, launchd, skill_copy, skill_link
    base: str  # "config" (Claude config folder) or "home"
    rel: str
    keys: tuple = field(default=())
    removal: str = ""
    # Keys reported only when the old marketplace lists the old panel and no other plugin.
    gated: tuple = field(default=())


def _pieces():
    p = []
    for name in AGENTS:
        p.append(Piece(f"agent:{name}", f"old `{name}` agent", "agent", "config", f"agents/{name}.md",
                       removal="deletes the agent file"))
    p += [
        Piece("agents-disabled", "old disabled-agents folder", "dir", "config", "agents-disabled",
              removal="deletes the folder"),
        Piece("agents-trash", "old agent trash folder", "dir", "config", "agents-trash",
              removal="deletes the folder"),
        Piece("claude-md-policy-import", "old policy import in the user CLAUDE.md", "lines", "config",
              "CLAUDE.md", removal="removes the marker comment and the import line, keeps the rest"),
        Piece("orchestration-policy", "old orchestration policy folder", "dir", "config", "orchestration",
              removal="deletes the folder"),
        Piece("guard-hook-folder", "old guard hook folder", "dir", "config", "hooks/agent-guards",
              removal="deletes the folder"),
        Piece("guard-hook-settings", "old hook entries in settings.json", "hooks", "config", "settings.json",
              removal="removes only the old framework's hook commands, keeps other hooks"),
        Piece("cleanup-script", "old transcript cleanup script", "file", "config", "hooks/agentfw-cleanup.py",
              removal="deletes the script"),
        Piece("cleanup-log", "old cleanup log", "file", "config", "agentfw-cleanup.log",
              removal="deletes the log"),
        Piece("cleanup-err-log", "old cleanup error log", "file", "config", "agentfw-cleanup.err.log",
              removal="deletes the log"),
        Piece("cleanup-backups", "old framework backups folder", "dir", "config", "agentfw-backups",
              removal="deletes the folder"),
        Piece("launchd-job", "old daily cleanup job (launchd)", "launchd", "home",
              f"Library/LaunchAgents/{LAUNCHD_LABEL}.plist", keys=(LAUNCHD_LABEL,),
              removal="unloads the job, then deletes its plist"),
        Piece("agentfw-cli", "old `agentfw` command", "file", "home", ".local/bin/agentfw",
              removal="deletes the command"),
        Piece("agentfw-cli-skill", "old `agentfw-cli` skill", "skill_copy", "config", "skills/agentfw-cli",
              removal="deletes the skill folder"),
        Piece("panel-settings", "old panel in settings.json", "json_keys", "config", "settings.json",
              keys=(("enabledPlugins", PANEL_PLUGIN), ("extraKnownMarketplaces", PANEL_MARKET)),
              gated=(("extraKnownMarketplaces", PANEL_MARKET),),
              removal="removes only the old panel's plugin and marketplace keys"),
        Piece("panel-installed-plugin", "old panel plugin entry", "json_keys", "config",
              "plugins/installed_plugins.json", keys=(("plugins", PANEL_PLUGIN),),
              removal="removes only the old panel's entry"),
        Piece("panel-known-marketplace", "old panel marketplace registration", "json_keys", "config",
              "plugins/known_marketplaces.json", keys=((PANEL_MARKET,),), gated=((PANEL_MARKET,),),
              removal="removes only the old marketplace's entry"),
        Piece("panel-mod-folder", "old panel mod folder", "dir", "config", "mods/agentfw",
              removal="deletes the folder"),
        Piece("panel-marketplace-manifest", "old panel marketplace manifest", "market", "config",
              "mods/.claude-plugin", removal="deletes the folder"),
        Piece("panel-dev-tools", "old panel dev tools", "dir", "config", "mods/dev-tools",
              removal="deletes the folder"),
    ]
    for name in SKILL_COPIES:
        p.append(Piece(f"skill:{name}", f"personal copy of the `{name}` skill", "skill_copy", "config",
                       f"skills/{name}", removal="deletes the copy; firstwright ships its own"))
    p.append(Piece("skill-link:make-tickets", "personal `make-tickets` skill link", "skill_link", "config",
                   "skills/make-tickets", removal="deletes the link only; its target is never touched"))
    return tuple(p)


PIECES = _pieces()
_BY_ID = {p.id: p for p in PIECES}
ACTIONS = {"agent": "delete_file", "file": "delete_file", "dir": "delete_tree", "market": "delete_tree",
           "skill_copy": "delete_tree", "skill_link": "unlink", "launchd": "launchd_unload_then_delete",
           "lines": "drop_lines", "json_keys": "drop_json_keys", "hooks": "drop_hook_commands"}
MARKER_SPAN = 3  # most lines one old marker comment may span


# --- detection (pure reads) --------------------------------------------------


def _read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _read_json(path):
    text = _read_text(path)
    try:
        return json.loads(text) if text is not None else None
    except ValueError:
        return None


def _is_dir(path):
    return path.is_dir() and not path.is_symlink()


def _frontmatter_name(text):
    if not text.startswith("---"):
        return None
    head = text.split("\n---", 1)[0]
    found = re.search(r"^name:\s*['\"]?([^'\"\n]+?)['\"]?\s*$", head, re.MULTILINE)
    return found.group(1) if found else None


def _agent(piece, path, skip):
    if not path.is_file() or path.is_symlink() or str(path) in skip:
        return None
    text = _read_text(path) or ""
    name = piece.id.split(":", 1)[1]
    if _frontmatter_name(text) != name or not any(m in text for m in AGENT_MARKERS):
        return None
    return {"action": "delete_file", "path": str(path)}


def _policy_lines(path):
    """[(index, line)] of the old marker comment and import lines.

    A marker comment spans at most MARKER_SPAN lines and never a blank line; when it does
    not close within that, only the marker line itself is taken.
    """
    text = _read_text(path)
    if text is None:
        return []
    lines, found, i = text.splitlines(), [], 0
    while i < len(lines):
        if lines[i].startswith(POLICY_MARKER):
            end = i
            while ("-->" not in lines[end] and end - i < MARKER_SPAN - 1
                   and end + 1 < len(lines) and lines[end + 1].strip()):
                end += 1
            if "-->" not in lines[end]:
                end = i
            found += [(k, lines[k]) for k in range(i, end + 1)]
            i = end + 1
            continue
        if POLICY_IMPORT.match(lines[i]):
            found.append((i, lines[i]))
        i += 1
    return found


def _json_keys(path, keys):
    data, present = _read_json(path), []
    for key in keys:
        node = data
        for part in key:
            node = node.get(part, _MISSING) if isinstance(node, dict) else _MISSING
        if node is not _MISSING:
            present.append(list(key))
    return present


_MISSING = object()


def _hook_commands(path):
    data = _read_json(path)
    hooks = data.get("hooks") if isinstance(data, dict) else None
    found = []
    for entries in hooks.values() if isinstance(hooks, dict) else []:
        for entry in entries if isinstance(entries, list) else []:
            for hook in entry.get("hooks", []) if isinstance(entry, dict) else []:
                command = hook.get("command") if isinstance(hook, dict) else None
                if isinstance(command, str) and any(m in command for m in HOOK_MATCH):
                    found.append(command)
    return found


def _lists_only_old_panel(path):
    """True when the marketplace manifest lists the old panel and no other plugin."""
    data = _read_json(path)
    plugins = data.get("plugins") if isinstance(data, dict) else None
    if not isinstance(plugins, list):
        return False
    names = [p.get("name") if isinstance(p, dict) else None for p in plugins]
    return names == [PANEL_PLUGIN.split("@", 1)[0]]


def _detect(piece, path, skip, only_panel):
    """The removal data for `piece` at `path`, or None when it is not there.

    `only_panel`: the old marketplace lists the old panel and nothing else, so its
    registrations (the piece's `gated` keys) may go too.
    """
    kind = piece.kind
    if kind == "agent":
        return _agent(piece, path, skip)
    if kind == "dir" and _is_dir(path):
        return {"action": "delete_tree", "path": str(path)}
    if kind == "market" and _is_dir(path) and _lists_only_old_panel(path / "marketplace.json"):
        return {"action": "delete_tree", "path": str(path)}
    if kind == "skill_copy" and _is_dir(path) and (path / "SKILL.md").is_file():
        return {"action": "delete_tree", "path": str(path)}
    if kind == "skill_link" and path.is_symlink():
        return {"action": "unlink", "path": str(path)}
    if kind == "file" and path.is_file() and not path.is_symlink():
        return {"action": "delete_file", "path": str(path)}
    if kind == "launchd" and path.is_file():
        return {"action": "launchd_unload_then_delete", "label": piece.keys[0], "path": str(path)}
    if kind == "lines":
        found = _policy_lines(path)
        return {"action": "drop_lines", "path": str(path), "lines": [line for _, line in found],
                "indexes": [index for index, _ in found]} if found else None
    if kind == "json_keys":
        keys = _json_keys(path, [k for k in piece.keys if only_panel or k not in piece.gated])
        return {"action": "drop_json_keys", "path": str(path), "keys": keys} if keys else None
    if kind == "hooks":
        commands = _hook_commands(path)
        return {"action": "drop_hook_commands", "path": str(path), "commands": commands} if commands else None
    return None


def piece_path(piece, home=None, config=None):
    """Where `piece` lives for this HOME and Claude config folder."""
    home = Path(home) if home else Path.home()
    config = Path(config) if config else slotlib.claude_config_dir()
    return (config if piece.base == "config" else home) / piece.rel


def resolve(piece_id):
    """(path, removal action) of a known piece id for the current HOME and config folder, else None."""
    piece = _BY_ID.get(piece_id) if isinstance(piece_id, str) else None
    return (piece_path(piece), ACTIONS[piece.kind]) if piece else None


def _ejected_paths():
    """Agent files firstwright's own eject wrote at user level; never treated as old pieces."""
    import fwlib

    data = _read_json(fwlib.user_config_dir() / "ejected.json")
    return {str(Path(e["path"])) for e in (data or {}).values() if isinstance(e, dict) and e.get("path")}


def find(home=None, config=None):
    """Every hand-installed piece present, in PIECES order.

    Each item: {"id", "label", "path", "removal" (plain words), "remove" (action data)}.
    `home` defaults to the HOME folder, `config` to the Claude config folder (CLAUDE_CONFIG_DIR).
    """
    skip = _ejected_paths()
    market = _BY_ID["panel-marketplace-manifest"]
    # The old marketplace's registrations may go when it lists only the old panel, or
    # when its manifest is already gone (an earlier migrate step removed it), since
    # it then serves no plugin at all.
    manifest = piece_path(market, home, config) / "marketplace.json"
    only_panel = not os.path.lexists(manifest) or _lists_only_old_panel(manifest)
    found = []
    for piece in PIECES:
        path = piece_path(piece, home, config)
        remove = _detect(piece, path, skip, only_panel)
        if remove:
            found.append({"id": piece.id, "label": piece.label, "path": str(path),
                          "removal": piece.removal, "remove": remove})
    return found
