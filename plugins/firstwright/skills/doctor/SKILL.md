---
name: doctor
description: "For Claude Code only: check that firstwright is installed and working across 5 core checks: Claude Code version, Python 3.9+ for hooks, hook heartbeats, policy/addenda/taste/tracker/slot health, and active options. Use when the user runs /firstwright:doctor, after setup, or when firstwright seems not to apply its policy, guard or agents there. In any other tool, use firstwright-setup instead."
---

# firstwright doctor

The doctor only reads; it changes nothing.

## Run it

Run this and show the user the output as it is:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/doctor.py" --session "${CLAUDE_SESSION_ID}" --data-dir "${CLAUDE_PLUGIN_DATA}"
```

`--session` defaults automatically to `CLAUDE_CODE_SESSION_ID` when omitted.
If the report says the Claude Code version is unknown, run `claude --version` and re-run with `--claude-version "<that output>"`.
Add `--json` for machine-readable output (`plugin_version` plus `checks`, each with `id`, `status`, and `lines`).

## Explain the result

Add a short plain summary naming only what needs action:
- **Claude Code older than minimum**: update Claude Code.
- **Python for hooks warning**: install Python 3.9 or newer as `python3` (on Windows, use WSL2); hooks invoke `python3` directly.
- **SessionStart hook did not fire this session**: restart Claude Code so the plugin hooks load.
- **Policy, addenda, or taste over cap**: shorten `.firstwright/policy.md`, `~/.config/firstwright/policy.md`, or `taste.md` (1,500-char cap).
- **Tracker or skill slot warning**: install the missing add-on/skill or change the slot with `/firstwright:skills`.
- **Mistake in `firstwright.conf` or `fleet.conf`**: fix the line that the warning names.
- **Invalid option value, or settings in the older places**: run `/firstwright:setup`, which moves them into `firstwright.conf`.

If all 5 checks are clear, say so in one line.
