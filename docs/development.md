# Development

The check commands are in the [README](../README.md#development).

## Try local changes

To try a change without installing it, start Claude Code with `--plugin-dir plugins/firstwright`.

If you install a local folder as a Claude Code marketplace, Claude runs it in place, from whatever branch and working tree are checked out there.
Keep a separate clone for the marketplace you use every day, so that editing this repository does not break your live sessions.

Codex copies a local plugin folder whole, including git-ignored files such as `.env`.
Install from a clean export of the tracked files instead.

## Guard changes

`python3 scripts/compare_guard.py` compares the guard with the version on `origin/main` and fails when a refused command is allowed now.
It covers `guard_core.py`, not the adapters.
If it fails, fix the guard so that it refuses the printed cases again.
When a case is allowed on purpose, list it with a reason in `scripts/guard_intended.json`; `--help` shows the format.
A new rule in the guard needs a case in `scripts/guard_cases.py`.

## Generated files

Edit the sources in `plugins/firstwright/` and `adapters/`, then run the script that generates the copies:

| Script | Generates |
|---|---|
| `python3 scripts/sync_advisory.py` | `AGENTS.md` and `.agents/skills/` |
| `python3 scripts/sync_plugins.py` | The Codex and Antigravity plugin files at the top level, `adapters/codex/hooks.json`, and the `conffile.py` in each tracker add-on |

Both take `--check` to report differences without writing.
The [decision records](adr/) explain why the repository root is a plugin.

## Design sources

`python3 scripts/check_sources.py` asks every site in the design-research source list whether it still opens, and names the ones that moved, vanished or refuse scripts.
Run it before a release, then fix the list by hand.
It needs a connection and a Python with HTTPS support, and it refuses to run in CI.

## Releases

Bump `version` in a plugin's `plugin.json` for every change that users should get.
Claude Code updates a plugin only when its version changes.

## Commands by name

At session start, `plugins/firstwright/scripts/named/` goes on the path of the session's shell.
A script that the policy or an agent names without a folder, such as `check_port.py`, needs a file there; copy one of the others.
A `bin/` folder would do the same without a hook, but claude.ai refuses plugins that have one.

## Folders

| Folder | Holds |
|---|---|
| `plugins/firstwright` | The core: policy, agents, skills, hooks and scripts |
| `plugins/firstwright-mintask` | The mintask tracker add-on |
| `plugins/firstwright-github` | The GitHub Issues tracker add-on |
| `plugins/firstwright-panel` | The `/firstwright` pane |
| `adapters/codex`, `adapters/antigravity` | What connects the core to each tool |
| `adapters/skills` | The source of the `firstwright-setup` skill |
| `tests`, `scripts`, `tools` | The tests, the generators and smoke runner, and a terminal driver for panel screenshots |
