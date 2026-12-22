---
name: firstwright-setup
description: "Set up firstwright in Codex: write its five roles and prove that the guard blocks them. Use right after installing or updating the firstwright plugin, or when the user asks to set up firstwright or whether its guard is on."
---

# Set up firstwright

The guard limits what each role may do, and Codex leaves it off until the user approves the plugin's hooks.
Never say "ready" yourself: only the script's `verify` command decides that.
Never approve hooks for the user, and never edit Codex's config.

## 1. Find the plugin

This file is `<root>/.agents/skills/firstwright-setup/SKILL.md`, so `<root>` is three folders above the folder that holds it.
Check that you are running in Codex and that `<root>/adapters/codex/setup.py` exists.
If either is not true, say that this setup covers only the Codex plugin so far, and stop.

## 2. Write the roles

Run every command below from the user's project folder.
Ask for one-time permission to run each of them outside the sandbox, because they write to the user's Codex folder and ask Codex about its hooks.

```bash
python3 "<root>/adapters/codex/setup.py"
```

If it prints an error, pass it on and stop.
If it says that the guard is OFF, that approval is UNKNOWN or that Codex must be restarted, pass on its steps and stop.

## 3. Test the guard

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

## 4. Report

Give the user the script's verdict and its next step, unchanged.
If it is not ready, do not try to get around it.
