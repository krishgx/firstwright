"""Add the firstwright policy to a project's AGENTS.md, or update it there.

Usage: python3 add_policy.py [project folder]   (default: the current folder)

Only the marked firstwright section changes. This runs from a copied skill folder:
scripts/sync_advisory.py puts ../policy.md and the core modules imported below next to it.
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True  # leave the user's copy of the skill as it was installed
if str(HERE) not in sys.path:  # `python3 -I` does not add it
    sys.path.insert(0, str(HERE))

import shared_files  # noqa: E402

NO_GUARD = (
    "This tool has no role guard: the limits on what each role may do are instructions only,"
    " and nothing blocks a role that ignores them."
)


def add_policy(project):
    """Bring the policy section in project's AGENTS.md up to date and say what was done."""
    if not project.is_dir():
        raise ValueError(f"{project} is not a folder; nothing was changed.")
    path = project / "AGENTS.md"
    text = shared_files.with_section(path, (HERE.parent / "policy.md").read_text(encoding="utf-8"))
    before = path.read_bytes().decode("utf-8") if path.exists() else None
    if text == before:
        return f"Already current: the firstwright policy in {path}. Nothing was written."
    shared_files.write_through(path, text)
    if before is None:
        return f"Created {path} with the firstwright policy."
    if text.startswith(before):
        return f"Added the firstwright policy to {path}. Your own text is unchanged."
    return f"Updated the firstwright policy in {path}. Text outside the firstwright section is unchanged."


def main():
    parser = argparse.ArgumentParser(description="Add or update the firstwright policy in a project's AGENTS.md.")
    parser.add_argument("project", nargs="?", type=Path, default=Path(), help="project folder (default: current)")
    args = parser.parse_args()
    try:
        done = add_policy(args.project.resolve())
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(done)
    print(NO_GUARD)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
