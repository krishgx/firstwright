---
name: handoff
description: Write or update the project's handoff note so a fresh session can pick up the work.
argument-hint: "What will the next session be used for?"
---

Write a handoff note that sums up the current session so a fresh agent can continue the work.

Save it in the project's private notes folder: the project's `notes/` folder when it exists, as `notes/<topic>-handoff.md`.
When the project has no such folder, ask the user once where private notes go and suggest a git-ignored folder.
When a handoff note for the same topic exists, update it instead of making a new one.
Keep it out of temporary folders and out of any public folder (such as a public `docs/`).

Use these sections: State, Decisions, Open findings, Next step, Suggested skills.

State records each check as the exact rerunnable command, as it was run, with no extra flags, followed by its result.
The next agent pastes it to rerun the check and compares the result.

Approvals do not carry into a new session: Next step names each confirmation the next session must ask for again (worktrees, commits, gated steps) and starts with that question.

Suggested skills lists the skills the next agent should call the Skill tool for, one line each, condition first: "When <condition>: `<skill>`".
Use full scoped names, such as "When the spec is approved: `firstwright:make-tickets`".

Reference other artifacts (specs, plans, decision notes, tickets, commits, diffs) by path or URL instead of copying them.
Redact secrets and personal data, such as API keys, passwords and personal details.
If the user passed an argument, treat it as what the next session will focus on and tailor the note to it.

Adapted from Matt Pocock's handoff skill (MIT, see LICENSE).
