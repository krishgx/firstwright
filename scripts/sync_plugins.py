#!/usr/bin/env python3
"""Generate or check the root files that make this repository an installable plugin.

Run from the repository root:
  python3 scripts/sync_plugins.py          # write the files
  python3 scripts/sync_plugins.py --check  # exit 1 and name each file that is out of sync

Never reads user or project config: the files must be the same on every machine.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO_ROOT / "plugins" / "firstwright"

# Folders that hold only generated files, so anything else in them is reported as extra.
# .agents/plugins is not listed: a project can keep its own plugins there.
GENERATED_DIRS = (".antigravity-plugin", ".codex-plugin", "agents")
# Relative links, by path. Antigravity copies a linked folder into the installed plugin as a real one.
LINKS = {"skills": ".agents/skills"}

# Antigravity runs role hooks from agents/hooks/ and root hooks from the plugin root. It
# ignores a hook that exits non-zero, so a wrong path here silently turns the guard off.
AGY_FROM_ROLE_HOOKS = "../../adapters/antigravity"
AGY_FROM_ROOT = "./adapters/antigravity"

# Codex runs hooks through a shell with PLUGIN_ROOT and CLAUDE_PLUGIN_ROOT both set to this
# repository's root. The core reads CLAUDE_PLUGIN_ROOT as its own folder, so each command resets it.
CODEX_ADAPTER = "${PLUGIN_ROOT}/adapters/codex"
CODEX_HOOK_ENV = 'CLAUDE_PLUGIN_ROOT="${PLUGIN_ROOT}/plugins/firstwright"'


def _load_adapter(tool: str) -> ModuleType:
    """Load adapters/<tool>/install.py; every adapter uses that file name, so not by import."""
    path = REPO_ROOT / "adapters" / tool / "install.py"
    spec = importlib.util.spec_from_file_location(f"{tool}_install", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _json(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _manifest(tool: str) -> dict[str, str]:
    """The manifest fields every tool shares, with name and version from the core plugin."""
    core = json.loads((PLUGIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    return {
        "name": core["name"],
        "version": core["version"],
        "description": (
            f"Orchestrated multi-agent workflow for {tool}: a developer, reviewers, "
            "a tester and a designer with a shared policy and a tool guard."
        ),
    }


def codex_files() -> dict[str, str]:
    codex = _load_adapter("codex")
    hooks = "adapters/codex/hooks.json"
    # Name both paths. Codex leaves links out of the installed plugin, so ./skills would be missing,
    # and the root hooks.json is Antigravity's.
    manifest = {**_manifest("Codex"), "skills": "./.agents/skills/", "hooks": f"./{hooks}"}
    marketplace = {
        "name": manifest["name"],
        "interface": {"displayName": manifest["name"]},
        "plugins": [
            {
                "name": manifest["name"],
                "source": {"source": "local", "path": "./"},
                "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
                "category": "Productivity",
            }
        ],
    }
    return {
        ".codex-plugin/plugin.json": _json(manifest),
        ".agents/plugins/marketplace.json": _json(marketplace),
        hooks: _json(codex.build_hooks_json(CODEX_ADAPTER, CODEX_HOOK_ENV)),
    }


def antigravity_files() -> dict[str, str]:
    agy = _load_adapter("antigravity")
    roles = json.loads((PLUGIN_ROOT / "roles.json").read_text(encoding="utf-8"))["roles"]
    manifest = _manifest("Antigravity")
    files = {
        ".antigravity-plugin/plugin.json": _json(manifest),
        "hooks.json": _json({"firstwright": agy.build_root_firstwright_hooks(AGY_FROM_ROOT)}),
    }
    for role, spec in roles.items():
        name = f"{agy.AGY_ROLE_PREFIX}{role}"
        files[f"agents/{name}.md"] = agy.render_agent_markdown(role, spec, PLUGIN_ROOT / "agents")
        files[f"agents/hooks/{name}.hooks.json"] = _json(agy.build_role_hooks_json(role, AGY_FROM_ROLE_HOOKS))
    return files


def expected_files() -> dict[str, str]:
    """Every generated file as path to text. A new tool adds its files here."""
    return {**antigravity_files(), **codex_files()}


def sync(check: bool = False) -> list[str]:
    """Return the files that were out of sync, and repair them unless check is set."""
    diffs: list[str] = []
    want = expected_files()

    for folder in GENERATED_DIRS:
        for path in sorted((REPO_ROOT / folder).rglob("*")):
            rel = path.relative_to(REPO_ROOT).as_posix()
            if rel not in want and not path.is_dir() and path.name != ".DS_Store":
                diffs.append(f"{rel} (extra)")
                if not check:
                    path.unlink()

    for rel, text in sorted(want.items()):
        path = REPO_ROOT / rel
        content = text.encode("utf-8")
        if path.is_file() and path.read_bytes() == content:
            continue
        diffs.append(f"{rel} ({'different' if path.is_file() else 'missing'})")
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    for rel, target in LINKS.items():
        path = REPO_ROOT / rel
        if path.is_symlink() and os.readlink(path) == target:
            continue
        exists = os.path.lexists(path)
        diffs.append(f"{rel} ({'different' if exists else 'missing'}; must be a link to {target})")
        if not check:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            elif exists:
                path.unlink()
            path.symlink_to(target)

    return diffs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync the root plugin files from plugins/firstwright.")
    parser.add_argument("--check", action="store_true", help="Exit 1 if any generated file is out of date.")
    args = parser.parse_args(argv)
    diffs = sync(check=args.check)
    if args.check and diffs:
        print("Plugin files out of sync (run `python3 scripts/sync_plugins.py`):", file=sys.stderr)
        for d in diffs:
            print(f"  - {d}", file=sys.stderr)
        return 1
    if args.check:
        print("Plugin files are in sync.")
    elif diffs:
        print(f"Updated {len(diffs)} plugin file(s).")
    else:
        print("Plugin files already up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
