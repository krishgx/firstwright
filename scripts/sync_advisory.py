#!/usr/bin/env python3
"""Generate or check universal Advisory tier files: AGENTS.md and .agents/skills/.

Run from the repository root:
  python3 scripts/sync_advisory.py          # write AGENTS.md and .agents/skills/
  python3 scripts/sync_advisory.py --check  # exit 1 if out of sync
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO_ROOT / "plugins" / "firstwright"
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
# Skills for the other tools only. They stay out of the core plugin, so Claude Code never loads them.
ADAPTER_SKILLS = REPO_ROOT / "adapters" / "skills"
ADAPTER_ONLY_SKILLS = ("firstwright-setup",)
# shared_files.py and the one core module it imports.
SETUP_CORE_MODULES = ("shared_files.py", "fwlib.py")
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import policy  # noqa: E402
from portable import PORTABLE_SKILLS, portable_skill_names  # noqa: E402


def render_agents_md() -> str:
    return policy.assemble_advisory()


def _portable_text(rel_path: Path, raw: str) -> str:
    if rel_path.name != "SKILL.md":
        return raw
    return portable_skill_names(raw)


def expected_skill_files() -> dict[Path, bytes]:
    """Map relative paths under .agents/skills/ to their expected bytes."""
    out: dict[Path, bytes] = {}
    sources = [PLUGIN_ROOT / "skills" / name for name in PORTABLE_SKILLS]
    sources += [ADAPTER_SKILLS / name for name in ADAPTER_ONLY_SKILLS]
    for skill_dir in sources:
        for path in sorted(skill_dir.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(skill_dir.parent)
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                out[rel] = path.read_bytes()
            else:
                out[rel] = _portable_text(rel, text).encode("utf-8")
    # `npx skills add` copies skill folders only, so the setup skill carries what its script needs.
    setup = Path("firstwright-setup")
    out[setup / "policy.md"] = render_agents_md().encode("utf-8")
    for name in SETUP_CORE_MODULES:
        out[setup / "scripts" / name] = (SCRIPTS_DIR / name).read_bytes()
    return out


def sync(check: bool = False) -> list[str]:
    diffs: list[str] = []
    agents_path = REPO_ROOT / "AGENTS.md"
    want_agents = render_agents_md()
    have_agents = agents_path.read_text(encoding="utf-8") if agents_path.is_file() else None
    if have_agents != want_agents:
        diffs.append("AGENTS.md")
        if not check:
            agents_path.write_text(want_agents, encoding="utf-8")

    dest_root = REPO_ROOT / ".agents" / "skills"
    want_files = expected_skill_files()
    existing_files = (
        {p.relative_to(dest_root) for p in dest_root.rglob("*") if p.is_file()}
        if dest_root.is_dir()
        else set()
    )

    for extra in sorted(existing_files - set(want_files)):
        diffs.append(f".agents/skills/{extra} (extra)")
        if not check:
            (dest_root / extra).unlink()

    for rel, content in sorted(want_files.items()):
        target = dest_root / rel
        if not target.is_file() or target.read_bytes() != content:
            diffs.append(f".agents/skills/{rel}")
            if not check:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)

    if not check and dest_root.is_dir():
        for d in sorted(dest_root.iterdir()):
            if d.is_dir() and d.name not in (*PORTABLE_SKILLS, *ADAPTER_ONLY_SKILLS):
                shutil.rmtree(d)

    return diffs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync AGENTS.md and .agents/skills/ from plugins/firstwright.")
    parser.add_argument("--check", action="store_true", help="Exit 1 if any advisory file is out of date.")
    args = parser.parse_args(argv)
    diffs = sync(check=args.check)
    if args.check:
        if diffs:
            print("Advisory files out of sync (run `python3 scripts/sync_advisory.py`):", file=sys.stderr)
            for d in diffs:
                print(f"  - {d}", file=sys.stderr)
            return 1
        print("Advisory files are in sync.")
        return 0
    if diffs:
        print(f"Updated {len(diffs)} advisory file(s).")
    else:
        print("Advisory files already up to date.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
