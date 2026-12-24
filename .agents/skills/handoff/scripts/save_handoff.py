"""File the handoff note that the session just wrote, and archive the branch's earlier one.

Run from the project, without arguments. The session writes `.firstwright/handoff-draft.md`; this
moves it to `.firstwright/handoffs/branches/<branch>.md` in the main checkout, where it outlives the
worktree. When that place cannot be written, the note becomes `.firstwright/handoff.md` right here.

Exit codes: 0 the note is saved (read the output: it can be the copy right here); 1 it is still the draft.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True  # a skill folder stays as it was installed

import fwlib  # noqa: E402

DRAFT = "handoff-draft.md"


def archive(note, folder, label):
    """Copy an earlier note to `<date>-<label>.md` in folder, under a free name, and delete it. A missing or empty one is skipped."""
    text = fwlib._read_text(note)
    if not text:
        return
    stem = f"{time.strftime('%Y-%m-%d', time.localtime(note.stat().st_mtime))}-{label.replace('/', '-')}"
    target, count = folder / f"{stem}.md", 2
    while target.exists():
        target, count = folder / f"{stem}-{count}.md", count + 1
    fwlib.write_atomic(target, text + "\n")
    note.unlink()
    print(f"archived the earlier note: {target}")


def main():
    here = Path.cwd()
    root = fwlib.git_root(here / "_")
    folder = next((f for f in (here / ".firstwright", Path(root or here) / ".firstwright") if (f / DRAFT).is_file()), None)
    text = fwlib._read_text(folder / DRAFT) if folder else ""
    if not text:
        print(f"error: write the note to {here / '.firstwright' / DRAFT} first", file=sys.stderr)
        return 1
    old = folder / fwlib.HANDOFF_FILE
    place = fwlib.handoff_place(root) if root else None
    label = place[1] if place else "session"
    try:
        if place:
            notes = place[0] / ".firstwright"
            target = notes / fwlib.HANDOFF_NOTES / f"{label}.md"
            try:
                archive(target, notes / "handoffs", label)
                fwlib.write_atomic(target, text + "\n")
            except OSError as exc:
                print(f"warning: cannot write to the main checkout ({exc})")
                place = None
            else:
                print(f"saved: {target}")
        if place:
            archive(old, notes / "handoffs", label)
        else:
            archive(old, folder / "handoffs", label)
            fwlib.write_atomic(old, text + "\n")
            print(f"saved: {old}")
            if root and os.path.isfile(os.path.join(root, ".git")):
                print("warning: this copy is lost when this worktree is deleted")
        (folder / DRAFT).unlink()
    except OSError as exc:
        print(f"error: {exc}; the note is still in {folder / DRAFT}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
