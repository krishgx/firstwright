# firstwright Codex adapter (Full support)

Thin OpenAI Codex runtime adapter backed by firstwright's neutral `guard_core.py` and `tracker_sync.py`.

## Install

Most people should install the plugin, as the [main README](../../README.md#install) shows.
The repository root is the plugin: it brings the skills and the hooks, and the `firstwright-setup` skill writes the roles, because a Codex plugin cannot carry them.

| Script | What it does |
|---|---|
| `setup.py` | Writes the roles, shows whether the hooks are approved, and tests the guard. The setup skill runs it. |
| `../remove_old_install.py codex` | Lists what the script route below left behind. `--remove` removes it once the plugin's guard is on. |

## Advanced: install with the script

Use the script when you want firstwright in one project only, or without the optional roles.
It needs a clone that stays in place, because the hooks run from there.
Do not combine it with the plugin: every hook would run twice.

In one project (writes `.codex/agents/fw-*.toml` and `.codex/hooks.json`):

```bash
python3 /path/to/firstwright/adapters/codex/install.py --target . --with-agents-md
```

For your whole user account (writes to `$CODEX_HOME`, or `~/.codex/`):

```bash
python3 /path/to/firstwright/adapters/codex/install.py --scope user
```

`--no-designer` and `--no-security` leave out the optional roles.
The script keeps your own hooks and the rest of your `AGENTS.md`.
Then install the skills with `npx skills add krishgx/firstwright`.

## Hook trust and caveats

- **Hook trust**: Codex runs no hook until you have reviewed and trusted it, at "Hooks need review" when it starts or in `/hooks`.
  Until then the roles have no limits.
  This is needed again after every update that changes firstwright's files.
  In trusted automation, `--dangerously-bypass-hook-trust` runs them for one session.
- **Role updates**: the plugin's session-start hook brings the role files that setup wrote up to date, except the ones you edited.
- **Role identity**: Live-verified on `codex-cli 0.179.0`: Codex sends `agent_id` and `agent_type` matching the custom TOML `name` (`fw-fullstack-developer`, `fw-surgeon-reviewer`, `fw-test-automator`, `fw-ui-designer`, `fw-security-reviewer`) inside subagent `PreToolUse` hooks.
- **A whole session as one role**: With `FIRSTWRIGHT_ROLE=surgeon-reviewer` in its environment, `codex exec` has that role's limits in every call.
  The hooks must be approved for this too.
  A subagent inside such a session keeps the limits of the session, and a firstwright subagent has its own limits besides.
- **Fail-closed wrapper**: Because Codex fails open on non-zero hook exits, `codex_guard.py` catches malformed input and unexpected errors for subagents and role sessions and emits explicit `permissionDecision: "deny"` with exit code `0`.
- **Interactive shells**: Because `write_stdin` skips `PreToolUse`, `codex_guard.py` blocks launching bare interactive shells/REPLs for every firstwright role.
- **Installing the plugin from a local folder**: Codex copies the whole folder into its plugin cache, including git-ignored files such as `.env` and private notes. Use a local folder only for development, and install from a clean export of the tracked files.
- **Not a sandbox**: Use Codex's native `--sandbox` for untrusted repositories.
