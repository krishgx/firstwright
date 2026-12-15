## Claude Code

| Role | Agent (model) | Does | Edits | Turn cap |
|---|---|---|---|---|
{{roles}}

- Scoped subagents only (no Agent Teams); core skills use `firstwright:<skill>` (e.g. `firstwright:merge-worktree`).
- Use `AskUserQuestion` (2-4 options, recommended first) for approvals, PR merge, `worktrees: ask`, retro, setup, `taste.md`.
- Worktrees: `isolation: "worktree"`; fallback `git worktree add .firstwright/worktrees/<ref> -b fw/<ref>`.
- Absolute paths for git-ignored instructions; max one Playwright MCP tester at a time.
- Context: 60%-75% mid-milestone with state -> `/compact`; 75%+ or after `.firstwright/handoff.md` -> `/clear`.
