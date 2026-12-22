#!/usr/bin/env python3
"""Generate Codex agent TOML files from roles.json and install Codex hooks.json.

Usage:
  python3 adapters/codex/install.py --target /path/to/repo
  python3 adapters/codex/install.py --scope user   # writes to ~/.codex/
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parent
REPO_ROOT = ADAPTER_DIR.parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "firstwright"
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import policy  # noqa: E402
import portable  # noqa: E402
import shared_files  # noqa: E402

CODEX_ROLE_PREFIX = "fw-"

_FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n?", re.DOTALL)
_DESC_LINE = re.compile(r'^description:\s*"?(.*?)"?\s*$', re.MULTILINE)


def _load_roles() -> dict[str, dict]:
    return json.loads((PLUGIN_ROOT / "roles.json").read_text(encoding="utf-8"))["roles"]


def _toml_basic(text: str) -> str:
    return json.dumps(text)


def _toml_multiline(text: str) -> str:
    safe = text.replace('"""', '\\"\\"\\"')
    return f'"""\n{safe.strip()}\n"""'


def parse_agent_markdown(path: Path) -> tuple[str, str]:
    raw = path.read_text(encoding="utf-8")
    desc = ""
    body = raw
    m = _FRONTMATTER.match(raw)
    if m:
        fm = m.group(1)
        body = raw[m.end():].strip()
        dm = _DESC_LINE.search(fm)
        if dm:
            desc = dm.group(1).strip()
    return desc, body


def render_agent_toml(role_key: str, role_spec: dict, agents_dir: Path) -> str:
    agent_md = agents_dir / f"{role_key}.md"
    roles = _load_roles()
    desc, body = (
        portable.portable_names(text, roles, CODEX_ROLE_PREFIX) for text in parse_agent_markdown(agent_md)
    )
    name = f"{CODEX_ROLE_PREFIX}{role_key}"
    desc = desc or f"firstwright {role_key} role"
    guard_spec = role_spec.get("guard") or {}
    boundary_note = (
        f"\n\nCodex role guard: this agent runs as `{name}` "
        f"(shell={guard_spec.get('Bash', 'readonly')}, edit={guard_spec.get('Edit', 'deny')}). "
        "Do not attempt git commits, pushes, PR mutations, or out-of-role edits."
    )
    instructions = body + boundary_note
    return (
        f"name = {_toml_basic(name)}\n"
        f"description = {_toml_basic(desc)}\n"
        f"developer_instructions = {_toml_multiline(instructions)}\n"
    )


def build_hooks_json(adapter_dir: Path | str = ADAPTER_DIR, env: str = "") -> dict:
    """Codex hooks. adapter_dir and env (shell assignments) go into the commands as given."""
    python = f"{env} python3" if env else "python3"
    guard_cmd = f'{python} "{os.path.join(adapter_dir, "codex_guard.py")}"'
    hooks_cmd = f'{python} "{os.path.join(adapter_dir, "codex_hooks.py")}"'
    return {
        "hooks": {
            "SessionStart": [
                {
                    "hooks": [
                        {"type": "command", "command": f"{hooks_cmd} session-start", "timeout": 15}
                    ]
                }
            ],
            "PreToolUse": [
                {
                    "matcher": ".*",
                    "hooks": [
                        {"type": "command", "command": guard_cmd, "timeout": 10}
                    ],
                }
            ],
            "SubagentStart": [
                {
                    "hooks": [
                        {"type": "command", "command": f"{hooks_cmd} subagent-start", "timeout": 10}
                    ]
                }
            ],
            "SubagentStop": [
                {
                    "hooks": [
                        {"type": "command", "command": f"{hooks_cmd} subagent-stop", "timeout": 10}
                    ]
                }
            ],
        }
    }


def install(
    codex_dir: Path,
    *,
    include_designer: bool = True,
    include_security: bool = True,
    write_agents_md: bool = False,
) -> list[Path]:
    roles_data = _load_roles()

    # Read and check the files the user also writes before writing anything.
    hooks_path = codex_dir / "hooks.json"
    shared = {hooks_path: shared_files.with_codex_hooks(hooks_path, build_hooks_json())}
    if write_agents_md:
        agents_md = codex_dir.parent / "AGENTS.md"
        shared[agents_md] = shared_files.with_section(agents_md, policy.assemble_advisory())

    agents_out = codex_dir / "agents"
    agents_out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    for role_key, spec in roles_data.items():
        opt = spec.get("optional")
        if opt == "designer" and not include_designer:
            continue
        if opt == "security_reviewer" and not include_security:
            continue
        toml_path = agents_out / f"{CODEX_ROLE_PREFIX}{role_key}.toml"
        toml_path.write_text(render_agent_toml(role_key, spec, PLUGIN_ROOT / "agents"), encoding="utf-8")
        written.append(toml_path)

    for path, text in shared.items():
        shared_files.write_through(path, text)
        written.append(path)

    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install firstwright's OpenAI Codex Full adapter.")
    parser.add_argument("--target", help="Project directory (writes into <target>/.codex/). Defaults to cwd.")
    parser.add_argument("--scope", choices=("project", "user"), default="project", help="Install in project .codex/ or ~/.codex/.")
    parser.add_argument("--no-designer", action="store_true", help="Omit fw-ui-designer.toml.")
    parser.add_argument("--no-security", action="store_true", help="Omit fw-security-reviewer.toml.")
    parser.add_argument("--with-agents-md", action="store_true", help="Also add the policy to AGENTS.md in the target project root.")
    args = parser.parse_args(argv)

    codex_dir = (Path.home() / ".codex") if args.scope == "user" else (Path(args.target or ".").resolve() / ".codex")
    try:
        written = install(
            codex_dir,
            include_designer=not args.no_designer,
            include_security=not args.no_security,
            write_agents_md=args.with_agents_md and args.scope == "project",
        )
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(f"Installed firstwright Codex adapter into {codex_dir} ({len(written)} files):")
    for p in written:
        print(f"  - {p}")
    print("Note: review and trust the hooks in Codex via `/hooks` (or pass `--dangerously-bypass-hook-trust` in automation).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
