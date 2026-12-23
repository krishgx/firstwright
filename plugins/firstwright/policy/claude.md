## Claude Code

| Role | Agent (model) | Does | Edits | Turn cap |
|---|---|---|---|---|
{{roles}}

- Scoped subagents only (no Agent Teams); core skills use `firstwright:<skill>` (e.g. `firstwright:merge-worktree`).
- Use `AskUserQuestion` (2-4 options, recommended first) for approvals, PR merge, `worktrees: ask`, retro, setup, `taste.md`.
- Worktrees: `isolation: "worktree"` (then run `worktree_setup.py bootstrap <wt>` if `.worktreeinclude` or `worktree_setup` is set) or `worktree_setup.py create .firstwright/worktrees/<ref> -b fw/<ref>`.
- Absolute paths for git-ignored instructions; max one Playwright MCP tester at a time.
- Stuck agents never report: while any run, wake every 15 min (background timer); no new edits or output -> message, or stop and split the rest.
- Before saying nothing runs, check agents and background commands; stop your own leftovers.
- Context: 60%-75% mid-milestone with state -> `/compact`; 75%+ or after `.firstwright/handoff.md` -> `/clear`.
