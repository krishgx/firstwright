## Claude Code

| Role | Agent (model) | Does | Edits | Turn cap |
|---|---|---|---|---|
{{roles}}

- Start agents by the scoped names above, as subagents, not Agent Teams.
- Give each parallel piece outside the main checkout `isolation: "worktree"`; if that fails, run `git worktree add` yourself.
- The shared exploration notes come from one `Explore` agent, in one file in the session scratchpad.
- Briefs give absolute paths to git-ignored instruction files.
- Scratchpad scripts cannot import project packages; run them from the project folder.
- Playwright MCP is one browser for the whole session: run at most one MCP tester at a time; command-only testers can run beside it.
- A fresh session means `/clear`; past about 200k tokens mid-milestone, write the handoff note at the next clean point and ask for one.
