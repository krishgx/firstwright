---
name: merge-worktree
description: Merge a finished agent worktree into the checkout you are working in, prove every change landed, then remove the worktree and its branch. Use after an agent that ran in its own git worktree reports done, before reporting the milestone done.
---

# Merge an agent worktree

Use this after an agent that worked in its own git worktree has finished and its work has been checked.
It carries the agent's committed edits, uncommitted edits, deletions and new files into the target checkout, then removes the worktree and its branch.
No agent worktree should be left over when a milestone is reported done.

## Run it

In the commands and paths below, `<folder of this file>` is the full path of the folder that holds this `SKILL.md`.

First do a dry run (pass one or more worktree paths to preflight cross-worktree overlaps too), which checks everything and changes nothing:

```bash
python3 "<folder of this file>/scripts/merge_worktree.py" --dry-run <worktree-path> [<worktree-path-2> ...]
```

If it reports a clean merge, run it for real:

```bash
python3 "<folder of this file>/scripts/merge_worktree.py" <worktree-path> [<worktree-path-2> ...]
```

**The target is the checkout you run it from.**
Run it from the checkout that you work in, also when that is itself a worktree.
From inside the agent's worktree or from outside the repository, the target is the main checkout.
The dry run names the target: check it before the real run.

To merge into another checkout of the same repository, add `--into <checkout>`.
The diff is taken from the merge base with the target.
It refuses with exit code `2` when `<checkout>` is not a checkout of the same repository or is the worktree itself.

A worktree Claude Code left locked is merged as usual and unlocked just before removal; a dry run leaves the lock in place.
If its agent is still writing, the check in step 3 catches the change and rolls back.

The script works in a fixed order.
1. It checks everything before touching the target checkout.
2. It applies the edits and copies the new files.
3. It proves the worktree did not change meanwhile and every edit and every new file landed.
   If step 2 or 3 fails, it rolls back its edits and copies.
4. It removes the worktree, deletes its branch, and runs `git worktree prune`.

## What the exit code means

- `0`: merged and removed, or a clean dry run.
- `1`: refused; nothing was applied and the worktree is kept.
- `2`: usage error, or the path to merge is the main checkout or not a git worktree.
- `3`: applying or verifying failed part way; the worktree is kept and the message says whether the rollback left the target checkout as before.
  If it says the rollback is incomplete, inspect the target checkout with `git status` and `git diff`.
  If it says the worktree changed during the merge, its agent may still be running; wait for it to finish, then rerun.

## When it refuses

It refuses, applies nothing, and keeps the worktree when any of these is true:
- its branch is not at the worktree's HEAD, so deleting the branch could lose commits;
- a path the agent changed also has uncommitted changes in the target checkout (it lists them and never touches that work);
- an edit conflicts with the target checkout, even after a three-way merge onto its newer commits (it lists the conflicted files);
- a new file already exists in the target checkout with different content;
- the worktree holds a git-ignored path, such as private notes, that the diff cannot carry.

Unrelated uncommitted changes in the target checkout do not block the merge.
An edit whose context moved is merged three-way when that leaves no conflict, and it lands unstaged like any other edit.
Expected build output (`node_modules`, `.venv`, `venv`, `.direnv`, `.next`, `.output`, `.temp`, `.wxt`, `dist`, `build`, `__pycache__`, `.ruff_cache`, `next-env.d.ts`, `*.log` and similar, at any depth) is fine to lose.
A git-ignored file identical to the one in the target checkout, such as `.env.local`, is skipped and reported.
A git-ignored `AGENTS.md` or `CLAUDE.md` that holds only the block Next.js generates is skipped and reported; any other ignored instruction file refuses.
Symlinked new files are refused (never silently deleted) so you can recreate or remove them by hand before rerunning.

To resolve a refusal by hand:
1. Read each reported item and bring that change into the target checkout yourself, or delete it from the worktree if it is not needed.
2. Rerun the script; if it now merges cleanly, you are done.
3. If you instead finish the merge by hand, confirm nothing in the worktree is missing from the target checkout (compare `git -C <worktree-path> status`, `git -C <worktree-path> diff <base>` and any ignored files against the target checkout).
4. Only then remove the worktree and its branch from the target checkout:

```bash
git worktree remove --force <worktree-path>
git branch -D <branch>
```
