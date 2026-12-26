---
name: skills
description: "For Claude Code only: list and change which skills each firstwright agent loads for its slots (for example the designer's design skill), at user or project level. Use when the user asks which skills the agents use, wants an agent to use a different skill, or runs /firstwright:skills."
---

# firstwright skill slots

Each firstwright agent has named slots (for example `firstwright:ui-designer` has `design`).
A slot holds one skill to load first, plus optional extras.
`builtin` means the agent follows the guidance in its own agent file.
Choices live in the skills section of `firstwright.conf`, in the user folder (`~/.config/firstwright/`) and the project folder (`.firstwright/`); the project choice wins per slot.
The user may edit the file by hand; you use the script below, which checks the names.

## Show the slots

Run this and show the user the result as it is:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/skills_cmd.py" list --session "${CLAUDE_SESSION_ID}"
```

It prints each agent's slots, the skill in effect, where that choice comes from (default, user or project), the candidate installed skills, and a warning for any chosen skill that is not installed.
Add `--all` to print every installed skill.

## Change a slot

When the user names an agent, a slot and a skill, ask whether the choice is for them everywhere (`user`) or for this project only (`project`) unless they said so, then run:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/skills_cmd.py" set <agent> <slot> <skill> --scope user|project --session "${CLAUDE_SESSION_ID}"
```

Add `--extras a,b` to set extra skills for the slot (an empty value clears them).
To drop a choice and go back to the next level, run the same script with `reset <agent> <slot> --scope user|project`.
The script checks the agent and slot names and prints the choice now in effect; report that line to the user.
The change applies to agents started after it.
