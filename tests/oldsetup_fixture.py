"""Plant a fake hand-installed (pre-plugin) setup in a throwaway HOME.

Shared by the doctor and migrate tests. The shapes mirror the hand-installed setup the
plugin replaces; nothing here ever touches a real HOME.
"""

import json
import os
from pathlib import Path

OLD_AGENTS = ("fullstack-developer", "security-reviewer", "surgeon-reviewer", "test-automator", "ui-designer")
OLD_SKILLS = ("grill", "grill-docs", "make-spec", "handoff", "retro", "test-first", "wayfinder",
              "research", "founder-research")

# Every piece id the doctor should list on a fully planted HOME.
ALL_PIECE_IDS = (
    *(f"agent:{name}" for name in OLD_AGENTS),
    "agents-disabled", "agents-trash",
    "claude-md-policy-import", "orchestration-policy",
    "guard-hook-folder", "guard-hook-settings",
    "cleanup-script", "cleanup-log", "cleanup-err-log", "cleanup-backups",
    "launchd-job", "agentfw-cli", "agentfw-cli-skill",
    "panel-settings", "panel-installed-plugin", "panel-known-marketplace",
    "panel-mod-folder", "panel-marketplace-manifest", "panel-dev-tools",
    *(f"skill:{name}" for name in OLD_SKILLS),
    "skill-link:make-tickets",
)

USER_CLAUDE_MD_OWN = "## Reporting\n- Open with one plain sentence on the outcome.\n"


def _write(path, text, mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if mode is not None:
        path.chmod(mode)
    return path


def _json(path, data):
    return _write(path, json.dumps(data, indent=2) + "\n")


def _skill(folder, name, body="Personal copy.\n"):
    return _write(folder / name / "SKILL.md", f"---\nname: {name}\ndescription: {name}\n---\n\n{body}")


def plant_leave_alone(home, config=None):
    """Things that look related but belong to the user or other tools; never reported or removed."""
    config = Path(config) if config else home / ".claude"
    sources = home / ".claude" / "skill-sources" / "mattpocock-skills"
    for name in ("prototype", "domain-modeling", "writing-for-agents"):
        _skill(sources, name, "Shared skill.\n")
        link = config / "skills" / name
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(sources / name, link)
    for name in ("stageshow", "mintask-setup"):
        _skill(config / "skills", name)
    _write(config / "skills" / "synced" / "notes.md", "synced\n")
    _write(config / "agents" / "my-helper.md",
           "---\nname: my-helper\n---\nYou help the orchestrator with agentfw chores.\n")
    _write(config / "agents" / "docs-writer.md", "---\nname: docs-writer\n---\nWrite docs.\n")
    _write(config / "hooks" / "caveman-mode.py", "print('caveman')\n")
    _write(config / "CLAUDE.md", USER_CLAUDE_MD_OWN)
    _json(config / "settings.json", {
        "enabledPlugins": {"impeccable@impeccable": True},
        "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mt hook stop"}]}]},
    })


def plant_old_setup(home, config=None):
    """Plant every hand-installed piece (plus the leave-alone items) under `home`.

    `config` is the Claude config folder (default `home/.claude`, as with CLAUDE_CONFIG_DIR unset).
    Returns the make-tickets link target, which must never be touched.
    """
    home = Path(home)
    config = Path(config) if config else home / ".claude"
    plant_leave_alone(home, config)

    for name in OLD_AGENTS:
        _write(config / "agents" / f"{name}.md",
               f"---\nname: {name}\nmodel: opus\n---\n\nYou are one specialist in an orchestrated"
               " team: the main session (orchestrator) plans and assigns work.\n")
    (config / "agents-disabled").mkdir(parents=True)
    (config / "agents-trash").mkdir(parents=True)

    _write(config / "CLAUDE.md",
           "<!-- agentfw:policy import, managed by agentfw -->\n@~/.claude/orchestration/POLICY.md\n\n"
           + USER_CLAUDE_MD_OWN)
    _write(config / "orchestration" / "POLICY.md", "# Orchestration policy (global)\n")

    _write(config / "hooks" / "agent-guards" / "guard.py", "print('guard')\n")
    _write(config / "hooks" / "agent-guards" / "test_guard.sh", "#!/bin/sh\n", 0o755)
    _write(config / "hooks" / "agentfw-cleanup.py", "print('cleanup')\n")
    _write(config / "agentfw-cleanup.log", "ran\n")
    _write(config / "agentfw-cleanup.err.log", "")
    _write(config / "agentfw-backups" / "2026-11-08" / "POLICY.md", "old\n")

    _write(home / "Library" / "LaunchAgents" / "local.agentfw.cleanup.plist",
           '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict>'
           "<key>Label</key><string>local.agentfw.cleanup</string></dict></plist>\n")
    _write(home / ".local" / "bin" / "agentfw", "#!/bin/sh\necho agentfw\n", 0o755)
    _skill(config / "skills", "agentfw-cli")

    settings = json.loads((config / "settings.json").read_text())
    settings["enabledPlugins"]["agentfw@krish-mods"] = True
    settings["extraKnownMarketplaces"] = {
        "krish-mods": {"source": {"source": "directory", "path": str(config / "mods")}},
    }
    settings["hooks"]["PreToolUse"] = [{"matcher": "Bash", "hooks": [
        {"type": "command", "command": f"python3 {config}/hooks/agent-guards/guard.py"}]}]
    _json(config / "settings.json", settings)
    _json(config / "plugins" / "installed_plugins.json", {"version": 2, "plugins": {
        "agentfw@krish-mods": [{"scope": "user", "installPath": str(config / "mods" / "agentfw")}],
        "impeccable@impeccable": [{"scope": "user", "installPath": str(home / "impeccable")}],
    }})
    _json(config / "plugins" / "known_marketplaces.json", {
        "krish-mods": {"source": {"source": "directory", "path": str(config / "mods")}},
        "impeccable": {"source": {"source": "github", "repo": "x/impeccable"}},
    })
    _json(config / "mods" / "agentfw" / ".claude-plugin" / "plugin.json", {"name": "agentfw"})
    _json(config / "mods" / ".claude-plugin" / "marketplace.json", {
        "name": "krish-mods", "plugins": [{"name": "agentfw", "source": "./agentfw"}]})
    _write(config / "mods" / "dev-tools" / "drive.py", "print('drive')\n")

    for name in OLD_SKILLS:
        _skill(config / "skills", name)
    target = _skill(home / "Developer" / "mintask" / "skills", "make-tickets").parent
    os.symlink(target, config / "skills" / "make-tickets")
    return target
