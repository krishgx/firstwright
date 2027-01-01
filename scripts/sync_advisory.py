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
# Core files that a skill needs. `npx skills add` copies skill folders only, so each skill carries its own
# copies, at the same relative paths as in the core plugin.
BUNDLES = {
    "firstwright-setup": ("scripts/shared_files.py", "scripts/fwlib.py"),
    "handoff": ("scripts/save_handoff.py", "scripts/fwlib.py"),
    "make-tickets": ("scripts/tracker_none.py", "scripts/fwlib.py", "trackers/contract.md", "trackers/none.md"),
    # After a merge, tracker_sync.py moves the ticket through tracker_none.py, and reads its default from roles.json.
    "merge-worktree": (
        "scripts/merge_worktree.py",
        "scripts/tracker_sync.py",
        "scripts/slotlib.py",
        "scripts/tracker_none.py",
        "scripts/fwlib.py",
        "roles.json",
    ),
}
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import policy  # noqa: E402
from portable import PORTABLE_SKILLS, portable_skill_names, replace_each  # noqa: E402

FOLDER_NOTE = "In the commands and paths below, `<folder of this file>` is the full path of the folder that holds this `SKILL.md`.\n"

# What a file says differently outside Claude Code, where the tracker is always `none`.
PORTABLE_EDITS = {
    "handoff/SKILL.md": (
        ('allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/save_handoff.py")\n', ""),
        ("## Save it\n\n", f"## Save it\n\n{FOLDER_NOTE}\n"),
        ("The branch's earlier note is the one loaded at session start; carry over", "Read the branch's earlier note first; carry over"),
    ),
    "make-tickets/SKILL.md": (
        (
            ("**The active tracker is the one that the `tracker:` line of this command names:**\n\n"
            '```bash\npython3 "${CLAUDE_PLUGIN_ROOT}/scripts/settings.py" show --data-dir "${CLAUDE_PLUGIN_DATA}"\n```\n\n'
            "Run it once, before step 1, and use that tracker for every step below.\n"
            "If the command fails, the tracker is `none`.\n"),
            "**The tracker is `none`.**\n"
            "It needs no other tool and no account, and everything it uses is in this skill's own folder.\n" + FOLDER_NOTE,
        ),
        (
            ("- **Any other tracker** (like `mintask`) comes from an add-on plugin.\n"
            "  Before step 1, load the skill `firstwright-<tracker>:tracker` by name (for `mintask`,"
            " `firstwright-mintask:tracker`) and run every operation the way it says; it names the add-on's own commands.\n"
            "  Never look for the add-on's files by path.\n"
            "  If that skill cannot be loaded, tell the user in one line that the add-on is missing and use `none`.\n"),
            "",
        ),
        ("   With an add-on tracker: its create dry run, as its tracker skill says.\n", ""),
        (
            "- Right before a milestone's branch is merged, run `test_gate.py check REF`: after the merge, a late fix can look like the work of others.\n",
            "",
        ),
        ("   With an add-on tracker: its create operation, as its tracker skill says.\n", ""),
        (
            "(with `none`, the milestone file it printed; with an add-on, where it says it stored them)",
            "(the milestone file it printed)",
        ),
    ),
    "make-tickets/trackers/contract.md": (
        (
            ("Each tracker is an adapter that implements them.\n"
            "The `none` tracker ships with firstwright (see `none.md`); other trackers come from add-on plugins.\n"),
            "The tracker is `none`; see `none.md` for its commands.\n",
        ),
        (", the same shape `mt import` takes, so an adapter for mintask is a thin mapping", ""),
        (
            ("\n## Writing an adapter\n\n"
            "An adapter maps the six operations onto its tracker's own commands or API and keeps the ticket shape above.\n"
            "It tells `firstwright:make-tickets` how to run each operation, and it may add read-only helpers"
            " (the `none` tracker adds `show`).\n"),
            "",
        ),
    ),
    "retro/SKILL.md": (
        (" When override files changed, suggest `/firstwright:doctor`.", ""),
        ("taste.md, firstwright.conf, skill slots", "taste.md, config.json, skill slots"),
        (
            "`firstwright.conf` (deterministic switches: `create` and `keep_main_clean` under `[worktrees]`, `max_fix_rounds` and `offer_retro` under `[workflow]`)",
            "`config.json` (deterministic switches like `worktrees`, `keep_main_clean`)",
        ),
        ("- **Slot choices**: also in `firstwright.conf` (change via `/firstwright:skills`).\n", ""),
        ("auto-loaded into orchestrator and all subagents", "read at session start"),
        ("auto-loaded into orchestrator and subagents", "read at session start"),
    ),
    "merge-worktree/SKILL.md": (("## Run it\n\n", f"## Run it\n\n{FOLDER_NOTE}\n"),),
}


def _is_cache(path: Path) -> bool:
    """Files that Python or Finder leaves and git ignores. They are not ours to report or delete."""
    return "__pycache__" in path.parts or path.name == ".DS_Store"


def render_agents_md() -> str:
    return policy.assemble_advisory()


def _portable_text(rel_path: Path, raw: str) -> str:
    if rel_path.suffix != ".md":
        return raw
    text = replace_each(raw, PORTABLE_EDITS.get(rel_path.as_posix(), ()))
    folder = "<folder of this file>" if rel_path.name == "SKILL.md" else "<folder of SKILL.md>"
    return portable_skill_names(text).replace("${CLAUDE_PLUGIN_ROOT}", folder)


def expected_skill_files() -> dict[Path, bytes]:
    """Map relative paths under .agents/skills/ to their expected bytes."""
    sources: dict[Path, Path] = {}
    folders = [PLUGIN_ROOT / "skills" / name for name in PORTABLE_SKILLS]
    folders += [ADAPTER_SKILLS / name for name in ADAPTER_ONLY_SKILLS]
    for folder in folders:
        sources.update({path.relative_to(folder.parent): path for path in folder.rglob("*") if path.is_file() and not _is_cache(path)})
    for skill, names in BUNDLES.items():
        sources.update({Path(skill) / name: PLUGIN_ROOT / name for name in names})

    out = {Path("firstwright-setup") / "policy.md": render_agents_md().encode("utf-8")}
    for rel, path in sources.items():
        data = path.read_bytes()
        try:
            out[rel] = _portable_text(rel, data.decode("utf-8")).encode("utf-8")
        except UnicodeDecodeError:
            out[rel] = data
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
        {p.relative_to(dest_root) for p in dest_root.rglob("*") if p.is_file() and not _is_cache(p)}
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
