# Tool support

- **Full**: the guard blocks shell commands and edits before they run, knows which role is acting, and the policy loads each session.
- **Partial**: parts of that are missing in this setup.
- **Advisory**: the workflow and the skills only. **There is no guard.**

## Claude Code

Needs version 2.1.334 or newer.

| Where you run it | Level | Good to know |
|---|---|---|
| CLI, tmux, JetBrains, VS Code, Desktop (local), Agent SDK | **Full** | Agent SDK hosts that pass `settingSources: []` skip plugins. |
| Web (`claude.ai/code`) and cloud | **Full**, after a manual upload | Add the marketplace at `claude.ai/customize/plugins`. User `SessionStart` hooks do not run. |
| Headless (`claude -p`) and CI | **Full** | Do not use `--bare`: it skips all hooks, and with them the guard. Not for an [autopilot](autopilot.md) night: it asks you questions first. |
| Desktop over SSH | **Partial** | Plugin hooks are sometimes missing. Use the CLI inside SSH instead. |
| Desktop with WSL | **None** | Plugins do not load. Use the CLI inside WSL2 instead. |

## Other tools

| Tool | Level | Good to know |
|---|---|---|
| OpenAI Codex | **Full**, once you approve the hooks | Checked live on `codex-cli 0.179.0`. Roles cannot open interactive shells, because Codex does not run hooks for text typed into them. See the [Codex adapter](../adapters/codex/README.md). |
| Google Antigravity | **Full** | Checked live on `agy 1.6.4`. Plugin hooks in the IDE are not verified. See the [Antigravity adapter](../adapters/antigravity/README.md). |
| OpenCode, Grok Build, Copilot CLI | **Advisory** | They read `AGENTS.md` and `.agents/skills/`. |
| Gemini CLI, Aider | **Advisory** | They read `AGENTS.md` only after you change a setting; setup tells you which. |
| Windsurf, Cline, Roo Code, Kiro, Goose and others | **Advisory** | Install with `npx skills add krishgx/firstwright`, then run the setup skill. |

## Mixed teams

A Claude Code session can run single roles in Codex or Antigravity, through a [fleet preset](configuration.md#fleet-presets).
Checked live with `codex-cli 0.179.0` and `agy 1.6.4` on macOS.
It works in this direction only: a main session in Codex or Antigravity runs its roles in its own tool.
firstwright must be installed in the other tool, with its guard on.
The tester and the designer may miss their browser tools there.

## Autopilot

[Autopilot](autopilot.md) works in Claude Code only.
Its long test runs were on macOS.
On Linux it cannot keep the computer awake.

## Operating systems and trackers

macOS (with its stock Python 3.9) and Linux are supported.
WSL2 should work like Linux, but it is not tested yet.
Native Windows shells are not.

Tickets in Markdown files work in every tool.
The mintask and GitHub trackers are add-ons for Claude Code only.
The mintask add-on needs the `mt` command, and the GitHub add-on needs `gh`, each installed and logged in.

## Codex updates and removal

An update that changes firstwright's files switches its hooks off until you approve them again, and the roles have no limits until then.
Codex shows "Hooks need review" at the next start.
After you approve, the roles update themselves.
A role you edited is kept, and you are told that a new version exists.

When you uninstall, let setup remove the roles first, because without the plugin they run with no guard.
If the plugin is already gone, delete firstwright's `fw-*.toml` files in `~/.codex/agents` (or `$CODEX_HOME/agents`).

## Older script installs

If you installed firstwright in Codex or Antigravity with the scripts before, install the plugin and then run the `firstwright-setup` skill.
It finds what the scripts left behind and offers to remove it.
Do not keep both: every hook would run twice.

The old `agentfw` migration script is archived at git tag `v0.3.6`.
