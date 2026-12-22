---
name: firstwright-setup
description: "Set up firstwright in any tool other than Claude Code. In Codex: write its five roles and prove that the guard blocks them. In tools without a firstwright plugin: add the policy to the project's AGENTS.md. Use right after installing or updating firstwright, or when the user asks to set it up, to remove it, or whether its guard is on. In Claude Code, use the firstwright plugin's own setup skill instead."
---

# Set up firstwright

`<root>` is the nearest folder above this file that contains `adapters/codex/setup.py`.
If there is none, only the skills were copied.
If the user wants to remove firstwright, follow only "Remove firstwright" at the end.
Otherwise follow only the part for the tool you are running in:

- **Codex**, and `<root>` exists: follow "Codex" below.
- **Codex**, and there is no `<root>`:
  say that role limits need the Codex plugin, give the user these two commands, and stop:

  ```bash
  codex plugin marketplace add krishgx/firstwright
  codex plugin add firstwright@firstwright
  ```

- **Antigravity**, and `<root>` exists: follow "Antigravity" below.
- **Antigravity**, and there is no `<root>`: give the user `agy plugin install https://github.com/krishgx/firstwright`, and stop.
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

### 2. Offer to remove an old script install

Do this only after setup said that the hooks are approved.
Until then, the old hooks are the only guard.

```bash
python3 "<root>/adapters/remove_old_install.py" codex
```

If it prints an error, pass it on and stop.
If it would remove something, show the user the whole list, ask whether to remove it, and wait for the answer.

- Yes: run the same command with `--remove`.
  If it refuses or prints an error, pass that on and stop.
  Otherwise pass on what it says, tell the user to restart Codex and run this setup again, and stop.
- No: go on.

If it would remove nothing, tell the user about anything it keeps, and go on.

### 3. Test the guard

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

### 4. Report

Give the user the script's verdict and its next step, unchanged.
If it is not ready, do not try to get around it.

## Antigravity

An installed plugin brings the roles, the hooks and the policy, so only an old script install can need work.
That `<root>` exists does not show that the plugin is installed: a clone of firstwright has one too.
Run this from the user's project folder:

```bash
python3 "<root>/adapters/remove_old_install.py" antigravity
```

If it prints an error, pass it on and stop.
If it would remove something, show the user the whole list, ask whether to remove it, and wait for the answer.

- Yes: run the same command with `--remove`.
  If it refuses or prints an error, pass that on and stop: without the plugin, the old hooks are the only guard.
  Otherwise pass on what it says, and tell the user to start a new session.
- No: say that with the plugin installed, firstwright's hooks run more than once until the old install is gone.

If it would remove nothing, tell the user about anything it keeps.
Say that an installed plugin needs no other setup, and that `agy plugin list` shows whether it is installed and enabled.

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

## Remove firstwright

Follow only the line for the tool you are running in, and never remove the plugin yourself.

- **Codex**, and `<root>` exists: removing the plugin leaves its role files behind, without a guard, so they go first.
  Tell the user that this removes firstwright's role files and setup records from their Codex folder, ask whether to go on, and wait for a yes.
  Then ask for one-time permission to run this outside the sandbox:

  ```bash
  python3 "<root>/adapters/codex/setup.py" remove
  ```

  Pass on everything it says, including the files it kept and the next step, which the user runs.
- **Codex**, and there is no `<root>`: say that `fw-*.toml` files in the `agents` folder of their Codex folder have no guard without the plugin, and that the user should delete the ones from firstwright.
- **Antigravity**: tell the user to run `agy plugin uninstall firstwright`.
- **Claude Code**: tell the user to run `/plugin uninstall firstwright@firstwright`.
- **Any other tool**: ask whether you may delete the firstwright section from `AGENTS.md` in this project, and wait for a yes.
  Then delete the line that starts with `<!-- firstwright:begin`, the line `<!-- firstwright:end -->` and everything between them, and nothing else.
  If those two lines are not there, change nothing and say so.
