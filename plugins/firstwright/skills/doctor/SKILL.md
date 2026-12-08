---
name: doctor
description: Check that firstwright is installed and working, covering the Claude Code version, which plugin folder this session runs, which hooks ran this session, the policy size, skill slots and missing skills, the active options, the tracker add-on, ejected-agent drift, the project's automatic checks, leftovers of an old hand-installed setup, and what transcript cleanup would delete. Use when the user runs /firstwright:doctor, after setup, or when firstwright seems not to apply its policy, guard or agents.
---

# firstwright doctor

The doctor only reads; it changes nothing.

## Run it

Run this and show the user the output as it is:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/doctor.py" --session "${CLAUDE_SESSION_ID}" --data-dir "${CLAUDE_PLUGIN_DATA}"
```

On Windows, use `python` or `py` to run the doctor if `python3` is not on the path.
Hooks start through a launcher that tries `python3`, `python` and `py -3`; the report's "Python for hooks" line says which one it picks.
If the report says the Claude Code version is unknown, run `claude --version` and run the doctor again with `--claude-version "<that output>"` added.
Add `--json` for machine-readable output (every check with its `id`, `status` of ok, warn or info, and `lines`); tools use it, people read the plain report.

## Explain the result

Then add a short plain summary with only what needs action:
- Claude Code older than the minimum: the user should update Claude Code.
- A plugin folder warning: this session started before firstwright was installed from another folder or updated, so it still runs the old copy, and the guard keeps agents out of that folder; suggest restarting Claude Code.
- A "Python for hooks" warning: lead with it, because no hook runs until it is fixed.
  Pass on the fix from the report: install Python 3.10 or newer, and on Windows also Git for Windows, since hooks run in Git Bash there.
- A SessionStart hook that did not fire this session: the plugin may be disabled or was enabled mid-session, so suggest restarting Claude Code.
  The other hooks fire only when their event happens, so "not yet this session" is normal for them.
- Policy over the hook limit or addenda over their cap: the policy or an addendum is not injected; suggest shortening the user's or the project's `policy.md`.
- A slot warning: the chosen skill is not installed; suggest installing it or changing the slot with `/firstwright:skills`.
- An option marked as not valid: suggest fixing it with `/plugin`, Installed tab, firstwright, Configure (or `/plugin configure firstwright@firstwright`); options also appear in `/config`.
- A role map line: the project's role map names an agent the user's role map already lists, so that project entry is ignored; a project map may only add names.
- A tracker warning: the chosen tracker's add-on is not installed, so tickets use `none`; pass on the report's next step.
- An ejected agent that changed upstream: the plugin's original agent was updated after the user's copy was made; suggest comparing the two files and carrying over the changes they want.
- No automatic checks: the project has no CI workflow or git hook that runs lint, typecheck or tests; suggest adding one.
- Hand-installed setup found: pieces of an older hand-installed setup are still on disk and may double the policy or clash with firstwright's agents; suggest `/firstwright:migrate`, which backs each piece up and removes it only after the user confirms.
- Cleanup: say how many transcripts it would delete; it only runs when the `cleanup` option is on.

If everything is fine, say so in one line.
