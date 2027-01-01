## Claude Code

| Role | Agent (model) | Does | Edits | Turn cap |
|---|---|---|---|---|
{{roles}}

- Scoped subagents only (no Agent Teams); core skills: `firstwright:<skill>` (e.g. `firstwright:merge-worktree`).
- Use `AskUserQuestion` (2-4 options, recommended first) for approvals, PR merge, `worktrees: ask`, retro, setup, `taste.md`.
- Worktrees: `isolation: "worktree"` (then `worktree_setup.py bootstrap <wt>`) or `worktree_setup.py create .firstwright/worktrees/<ref> -b fw/<ref>`.
- Before a milestone report: `test_gate.py check REF`; only the user skips it.
- Absolute paths for git-ignored instructions; max one Playwright MCP tester at a time.
- Stuck agents never report: while any run, wake every 15 min (background timer); no new output -> message, or stop and split.
- Before saying nothing runs, check agents and background commands; stop only yours, by task id, not `pkill`.
- Context: 60%-75% mid-milestone -> `/compact`; 75%+ or after the handoff note -> `/clear`.
