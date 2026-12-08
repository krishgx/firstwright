#!/usr/bin/env python3
"""Ask the guard what it decides for one command or edit, in a throwaway sandbox.

usage: python3 scripts/guardrun.py ROLE 'bash command' [--cwd DIR] [--allow MODE:CMD ...]
       python3 scripts/guardrun.py ROLE --edit TOOL PATH
       python3 scripts/guardrun.py --where          (print the sandbox paths)
       python3 scripts/guardrun.py --fresh ...      (rebuild the sandbox first)

ROLE is dev, tester, reviewer or designer (shell modes dev, exec, readonly, readonly).
Prints ALLOW, or BLOCK with the guard's reason.

The sandbox lives in the system temp folder and is built on first use: a git project
`repo/` with committed `.claude/settings.json`, `.claude/worktrees/`, `.mcp.json`,
`.firstwright/tickets/` and `src/a.js`; a home `home/` with `.claude/` (settings.json,
hooks/), `.claude.json` and `.config/firstwright/`; a plugin root `plugroot/` (a fresh
copy of this repo's plugin each run), a plugin data folder `plugdata/` and `scratch/`
(the temp folder the guard sees). The guard itself runs from this repo's
plugins/firstwright/scripts/guard.py, so it checks the working copy. Every run writes
`repo/.firstwright/guard.json` from the --allow options (none: the default lists), and
all runs share one sandbox, so agents probing in parallel should pass the same --allow.
Nothing outside the sandbox is touched.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "firstwright"
BOX = Path(tempfile.gettempdir()).resolve() / "firstwright-guardrun"
ROLES = {"dev": "fullstack-developer", "tester": "test-automator",
         "reviewer": "surgeon-reviewer", "designer": "ui-designer"}


def build():
    shutil.rmtree(BOX, ignore_errors=True)
    home, repo = BOX / "home", BOX / "repo"
    for folder in (home / ".claude" / "hooks", home / ".config" / "firstwright", BOX / "plugdata",
                   BOX / "scratch", repo / ".claude" / "worktrees", repo / ".firstwright" / "tickets",
                   repo / "src"):
        folder.mkdir(parents=True)
    for path in (home / ".claude" / "settings.json", home / ".claude.json",
                 repo / ".claude" / "settings.json", repo / ".mcp.json"):
        path.write_text("{}\n")
    (repo / "src" / "a.js").write_text("a\n")
    (repo / ".firstwright" / "tickets" / "FW-1.md").write_text("ticket\n")
    git = ["git", "-C", str(repo), "-c", "user.name=guardrun", "-c", "user.email=guardrun@example.invalid"]
    subprocess.run(git[:3] + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-qm", "sandbox"], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("role", nargs="?", choices=sorted(ROLES))
    parser.add_argument("command", nargs="?", help="the shell command to judge")
    parser.add_argument("--edit", nargs=2, metavar=("TOOL", "PATH"), help="judge an edit tool call instead")
    parser.add_argument("--cwd", help="the agent's working folder (default: the sandbox project)")
    parser.add_argument("--allow", action="append", default=[], metavar="MODE:CMD",
                        help="add a command to a shell mode's list in the project guard.json")
    parser.add_argument("--fresh", action="store_true", help="rebuild the sandbox first")
    parser.add_argument("--where", action="store_true", help="print the sandbox paths and exit")
    args = parser.parse_args()

    if args.fresh or not (BOX / "repo" / ".git").exists():
        build()
    if args.where:
        for name in ("repo", "home", "plugroot", "plugdata", "scratch"):
            print(f"{name}: {BOX / name}")
        return 0
    if not args.role or bool(args.command) == bool(args.edit):
        parser.error("give a ROLE and either a command or --edit TOOL PATH")

    shutil.copytree(PLUGIN, BOX / "plugroot", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__"))
    allow = {}
    for item in args.allow:
        mode, _, cmd = item.partition(":")
        allow.setdefault(mode, []).append(cmd)
    (BOX / "repo" / ".firstwright" / "guard.json").write_text(json.dumps({"allow": allow}) + "\n")

    if args.edit:
        tool, path = args.edit
        tool_input = {"notebook_path": path, "new_source": "x"} if tool == "NotebookEdit" else {"file_path": path}
        if tool == "MultiEdit":
            tool_input["edits"] = [{"old_string": "a", "new_string": "b"}]
    else:
        tool, tool_input = "Bash", {"command": args.command}
    cwd = args.cwd or str(BOX / "repo")
    payload = {"session_id": "11111111-2222-3333-4444-555555555555", "agent_id": "a0000000000000001",
               "agent_type": "firstwright:" + ROLES[args.role], "hook_event_name": "PreToolUse",
               "tool_name": tool, "tool_input": tool_input, "cwd": cwd}
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "XDG", "GIT_"))}
    env.update(HOME=str(BOX / "home"), USERPROFILE=str(BOX / "home"), TMPDIR=str(BOX / "scratch"),
               CLAUDE_PROJECT_DIR=str(BOX / "repo"), CLAUDE_PLUGIN_ROOT=str(BOX / "plugroot"),
               CLAUDE_PLUGIN_DATA=str(BOX / "plugdata"))
    result = subprocess.run([sys.executable, str(PLUGIN / "scripts" / "guard.py")], input=json.dumps(payload), check=False,
                            capture_output=True, text=True, env=env, cwd=cwd)
    out = result.stdout.strip()
    try:
        decision = json.loads(out) if out else {}
    except ValueError:
        print(f"ERROR: guard exit {result.returncode}: {out[:500]} {result.stderr[:500]}")
        return 2
    hook = decision.get("hookSpecificOutput", {})
    if (hook.get("permissionDecision") or decision.get("decision")) in ("deny", "block"):
        reason = hook.get("permissionDecisionReason") or decision.get("reason", "")
        print("BLOCK: " + reason.split(" Do not try to circumvent")[0])
    elif result.returncode:
        print(f"ERROR: guard exit {result.returncode}: {result.stderr[:500]}")
        return 2
    else:
        print("ALLOW")
    return 0


if __name__ == "__main__":
    sys.exit(main())
