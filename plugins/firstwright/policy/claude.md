## Claude Code

| Role | Agent (model) | Does | Edits | Turn cap |
|---|---|---|---|---|
{{roles}}

- Start agents by the scoped names above, as subagents, not Agent Teams.
- Give each parallel piece outside the main checkout `isolation: "worktree"`.
- The shared exploration notes come from one `Explore` agent and live in one file in the session scratchpad.
- Playwright MCP is one browser shared by the whole session: run at most one MCP tester at a time; command-only testers can run beside it.
- A fresh session means `/clear`.
  If context passes about 200k tokens mid-milestone, write the handoff note at the next clean point and ask the user to `/clear` and resume.
