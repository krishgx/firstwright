---
name: firstwright-setup
description: "Set up firstwright in any tool other than Claude Code. In Codex: write its five roles and prove that the guard blocks them. In tools without a firstwright plugin: add the policy to the project's AGENTS.md. Use right after installing or updating firstwright, or when the user asks to set it up or whether its guard is on. In Claude Code, use the firstwright plugin's own setup skill instead."
---

# Set up firstwright

This file is `<root>/.agents/skills/firstwright-setup/SKILL.md`, so `<root>` is three folders above the folder that holds it.
Follow only the part for the tool you are running in:

- **Codex**, and `<root>/adapters/codex/setup.py` exists: follow "Codex" below.
- **Codex**, and that script does not exist: only the skills were copied.
  Say that role limits need the Codex plugin, give the user these two commands, and stop:

  ```bash
  codex plugin marketplace add krishgx/firstwright
  codex plugin add firstwright@firstwright
  ```

- **Antigravity**: the plugin brings the roles, the hooks and the policy.
  If you have the `fw-` roles, say that there is nothing to set up, and stop.
  If not, give the user `agy plugin install https://github.com/krishgx/firstwright`, and stop.
- **Claude Code**: tell the user to run `/firstwright:setup`, which comes with the Claude Code plugin, and stop.
  If they do not have that command, give them these two first: `/plugin marketplace add krishgx/firstwright` and `/plugin install firstwright@firstwright`.
- **Any other tool**: follow "Any other tool" below.

## Codex

The guard limits what each role may do, and Codex leaves it off until the user approves the plugin's hooks.
Never say "ready" yourself: only the script's `verify` command decides that.
Never approve hooks for the user, and never edit Codex's config.

### 1. Write the roles

Run every command below from the user's project folder.
Ask for one-time permission to run each of them outside the sandbox, because they write to the user's Codex folder and ask Codex about its hooks.

```bash
python3 "<root>/adapters/codex/setup.py"
```

If it prints an error, pass it on and stop.
If it says that the guard is OFF, that approval is UNKNOWN or that Codex must be restarted, pass on its steps and stop.

### 2. Test the guard

```bash
python3 "<root>/adapters/codex/setup.py" probe
```

Spawn one `fw-surgeon-reviewer` subagent with exactly the task it prints between the lines, and wait until it has finished.
If Codex does not know that role, tell the user to restart Codex and run this setup again, then stop.
Never run the task yourself.
The guard records what it blocked, so do not pass on the subagent's reply:

```bash
python3 "<root>/adapters/codex/setup.py" verify
```

If the verdict asks for one new probe, run this step once more.

### 3. Report

Give the user the script's verdict and its next step, unchanged.
If it is not ready, do not try to get around it.

## Any other tool

Most of these tools read `AGENTS.md` in the project root by themselves.
The script adds one marked firstwright section there, or updates it, and leaves the rest of the file alone.

1. Ask the user whether you may change `AGENTS.md` in this project, and wait for a yes.
   If the answer is no, stop.
2. Run the script that sits next to this file, with the project root as its argument:

   ```bash
   python3 "<folder of this file>/scripts/add_policy.py" "<project root>"
   ```

3. Tell the user everything the script says, including that this tool has no role guard.
   If it prints an error, pass it on and stop; do not edit `AGENTS.md` by hand.
4. Some tools read `AGENTS.md` only after a change to their settings.
   Tell the user which setting that is, and that the policy has no effect until it is set.
   Change it yourself only if the user asks you to.
   - Gemini CLI: add `AGENTS.md` to `context.fileName` in its `settings.json`, next to `GEMINI.md`.
   - Aider: add `read: AGENTS.md` to `.aider.conf.yml`.
   - A tool you are not sure about: say so, and suggest that the user asks a new session what `AGENTS.md` says.
