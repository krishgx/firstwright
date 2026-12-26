"""Read and edit the workflow defaults: `create`, `keep_main_clean` and `setup_command` under [worktrees] in firstwright.conf.

The keys here are the older names from config.json, because the panel and the setup skill use them.

Usage:
    config_cmd.py get [--json]
    config_cmd.py set <worktrees|keep_main_clean|worktree_setup> <value> [--scope project|user] [--json]
"""

from __future__ import annotations

import argparse
import json
import sys

import fwlib
import settings

DEFAULTS = {"worktrees": "ask", "keep_main_clean": False, "worktree_setup": ""}


def _effective():
    cfg = fwlib.load_config()
    wt = cfg.get("worktrees") if cfg.get("worktrees") in ("auto", "ask") else DEFAULTS["worktrees"]
    kmc = cfg.get("keep_main_clean") if isinstance(cfg.get("keep_main_clean"), bool) else DEFAULTS["keep_main_clean"]
    raw_setup = cfg.get("worktree_setup")
    ws = raw_setup.strip() if isinstance(raw_setup, str) and raw_setup.strip() else DEFAULTS["worktree_setup"]
    return {
        "ok": True,
        "worktrees": wt,
        "keep_main_clean": kmc,
        "worktree_setup": ws,
        "files": {scope: str(settings.path_for(scope)) for scope in ("user", "project")},
    }


def _parse_value(key, raw):
    if key == "worktrees":
        if raw in ("auto", "ask"):
            return raw
        raise ValueError("worktrees must be 'auto' or 'ask'")
    if key == "keep_main_clean":
        low = raw.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
        raise ValueError("keep_main_clean must be 'true' or 'false'")
    if key == "worktree_setup":
        cleaned = raw.strip()
        if "\n" in cleaned or "\r" in cleaned:
            raise ValueError("worktree_setup must be a single-line command")
        return cleaned
    raise ValueError(f"unsupported key: {key}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="config_cmd.py", description="Read or update firstwright workflow defaults.")
    sub = p.add_subparsers(dest="cmd", required=True)
    p_get = sub.add_parser("get")
    p_get.add_argument("--json", action="store_true")
    p_set = sub.add_parser("set")
    p_set.add_argument("key", choices=("worktrees", "keep_main_clean", "worktree_setup"))
    p_set.add_argument("value")
    p_set.add_argument("--scope", choices=("project", "user"), default="project")
    p_set.add_argument("--json", action="store_true")
    args = p.parse_args(argv)

    if args.cmd == "get":
        data = _effective()
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            lines = [
                f"worktrees: {data['worktrees']}",
                f"keep_main_clean: {str(data['keep_main_clean']).lower()}",
                f"worktree_setup: {data['worktree_setup'] or '(none)'}",
            ]
            print("\n".join(lines))
        return 0

    try:
        val = _parse_value(args.key, args.value)
        setting = settings.find(fwlib.CONFIG_FILE, args.key)
        settings.save(args.scope, setting, settings.text_of(setting, val))
    except (OSError, ValueError) as exc:
        if args.json:
            print(json.dumps({"ok": False, "errors": [str(exc)]}))
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 1

    data = _effective()
    data["scope"] = args.scope
    print(json.dumps(data, indent=2) if args.json else f"Saved {args.key}={val} ({args.scope})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
