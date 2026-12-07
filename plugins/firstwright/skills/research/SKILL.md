---
name: research
description: Gather plain facts against primary sources (docs, source code, specs, APIs) and save the findings as a cited Markdown note. Use when a topic needs researching or reading legwork delegated. When the research ends in choosing a tool, vendor or approach, use firstwright:founder-research instead.
---

# Research

Run the research in a **background agent** with a fresh context, so the main session keeps working while it reads.
Give it a self-contained brief: the question, what is already known, and where to save the note.

The agent's job:

1. Investigate the question against **primary sources**: official docs, source code, specs and first-party APIs, not a secondary write-up of them.
   Follow every claim back to the source that owns it.
2. Write the findings to one Markdown note, citing the source of each claim.
3. Save the note in the project's private notes folder: `notes/research/<topic>.md` when `notes/` exists.
   When the project already keeps private research notes elsewhere, save there instead and match their naming and style.
   With neither, ask the user once where private notes go and suggest a git-ignored folder.
   The note never goes in a public docs folder.

When the agent reports back, tell the user where the note is and the two or three facts that matter most.

If the question turns into a choice between tools, vendors or approaches, switch to `firstwright:founder-research`.

Adapted from the research skill by Matt Pocock (MIT, see LICENSE).
