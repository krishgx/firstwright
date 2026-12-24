---
name: handoff
description: Write or update the handoff note of the current branch in the project's main checkout, so a fresh session can pick up the work, also after the worktree is deleted.
argument-hint: "What will the next session be used for?"
---

Write a handoff note that sums up the current session so a fresh agent can continue the work without guessing paths.

## Save it

In the commands and paths below, `<folder of this file>` is the full path of the folder that holds this `SKILL.md`.

1. Write the note to `.firstwright/handoff-draft.md` in the current project.
2. File it with exactly this command, from the project folder:

   ```
   python3 "<folder of this file>/scripts/save_handoff.py"
   ```

   It moves the note to `.firstwright/handoffs/branches/<branch>.md` in the main checkout, where the next session finds it even after this worktree is deleted, and archives the branch's earlier note.
3. Tell the user the path it printed, and any warning.
   When the command cannot run, move an existing `.firstwright/handoff.md` to `.firstwright/handoffs/`, rename the draft to `.firstwright/handoff.md`, and tell the user that in a worktree this copy is lost when the worktree is deleted.

Read the branch's earlier note first; carry over what is still open.

## What it says

Use these sections: State, Decisions, Open findings, Next step, Suggested skills.

State records each check as the exact rerunnable command, as it was run, with no extra flags, followed by its result.
The next agent pastes it to rerun the check and compares the result.

Approvals do not carry into a new session: Next step names each confirmation the next session must ask for again (worktrees, commits, gated steps) and starts with that question.

Suggested skills lists the skills the next agent should call the Skill tool for, one line each, condition first: "When <condition>: `<skill>`".
Use full scoped names, such as "When the spec is approved: `make-tickets`".

Reference other artifacts (specs, plans, decision notes, tickets, commits, diffs) by path or URL instead of copying them.
Redact secrets and personal data, such as API keys, passwords and personal details.
If the user passed an argument, treat it as what the next session will focus on and tailor the note to it.

Adapted from Matt Pocock's handoff skill (MIT, see LICENSE).
