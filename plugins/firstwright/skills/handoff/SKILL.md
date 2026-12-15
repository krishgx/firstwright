---
name: handoff
description: Write or update the project's fixed handoff note at .firstwright/handoff.md so a fresh session can pick up the work.
argument-hint: "What will the next session be used for?"
---

Write a handoff note that sums up the current session so a fresh agent can continue the work without guessing paths.

Always save the active handoff note at `.firstwright/handoff.md` in the project root (never invent custom file names or save it in temporary or public `docs/` folders).
If `.firstwright/handoff.md` already exists from an earlier milestone or session, archive the previous copy first to `.firstwright/handoffs/YYYY-MM-DD-<milestone>.md` (use `session` if no milestone applies; append `-2`, `-3`, etc. if that archive file already exists), then write the fresh `.firstwright/handoff.md`.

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
