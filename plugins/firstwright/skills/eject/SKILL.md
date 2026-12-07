---
name: eject
description: Copy a firstwright agent into the project's or the user's agents folder under a new name, so the user can own and edit it while it keeps its guard role, skill slots and addenda. Use when the user wants to customise, fork or eject a firstwright agent, or runs /firstwright:eject.
---

# Eject a firstwright agent

Usage: `/firstwright:eject <agent> <new-name> [--user]`.
`<agent>` is a firstwright agent such as `firstwright:fullstack-developer` (the prefix is optional).
`<new-name>` uses letters, digits, `-` and `_`, and must not start with `firstwright:`.
The copy goes to `.claude/agents/<new-name>.md` in the project, or to `~/.claude/agents/` with `--user`.
Never copy or register an agent by hand; always use the script below.

## Steps

1. If the user did not give both names, ask for them.
   Ask whether the copy is for this project or for them everywhere (`--user`) unless they said so.
2. Show the plan first and report every listed write to the user:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/eject.py" <agent> <new-name> [--user] --dry-run
   ```

3. When the user confirms, run the same command without `--dry-run` and report its output as it is.

On failure the script prints the reason and writes nothing; report it and stop.
It refuses to overwrite an existing agent file and to reuse a name the role map gives another role.

## What it does

- Copies the agent file with its `name` set to the new name.
- Adds the new name to the role map (`roles.json` in `.firstwright/`, or `~/.config/firstwright/` with `--user`), so the guard, skill slots and per-role addenda apply to the copy.
- Records the source agent's hash and the plugin version in `ejected.json` in the same folder, so `/firstwright:doctor` can report when firstwright's original changes.
- Adds one line to `policy.md` in the same folder telling the orchestrator to use the new name instead of the firstwright agent.

From then on, delegate to the new name instead of `firstwright:<agent>`.
The copy applies to agents started after the eject; a new Claude Code session picks up the agents folder change.
Add `--json` for a machine-readable result.
