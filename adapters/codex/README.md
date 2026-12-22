# firstwright Codex adapter (Full support)

Thin OpenAI Codex runtime adapter backed by firstwright's neutral `guard_core.py` and `tracker_sync.py`.

## Why an installer script?

Codex plugins cannot ship custom agent definitions, so this adapter generates `.codex/agents/fw-*.toml` directly from `plugins/firstwright/roles.json` and writes `.codex/hooks.json`.

## Install

In a project repository:

```bash
python3 /path/to/firstwright/adapters/codex/install.py --target . --with-agents-md
```

Or globally into `~/.codex/`:

```bash
python3 /path/to/firstwright/adapters/codex/install.py --scope user
```

Then install the portable workflow skills:

```bash
npx skills add krishgx/firstwright
```

## Hook trust and caveats

- **Hook trust**: Codex requires reviewing and trusting project/user hooks via `/hooks` after install or updates (in trusted CI/automation, pass `--dangerously-bypass-hook-trust`).
- **Role identity**: Live-verified on `codex-cli 0.170.0`: Codex sends `agent_id` and `agent_type` matching the custom TOML `name` (`fw-fullstack-developer`, `fw-surgeon-reviewer`, `fw-test-automator`, `fw-ui-designer`, `fw-security-reviewer`) inside subagent `PreToolUse` hooks.
- **Fail-closed wrapper**: Because Codex fails open on non-zero hook exits, `codex_guard.py` catches malformed input and unexpected errors for subagents and emits explicit `permissionDecision: "deny"` with exit code `0`.
- **Interactive shells**: Because `write_stdin` skips `PreToolUse`, `codex_guard.py` blocks launching bare interactive shells/REPLs inside subagents.
- **Installing the plugin from a local folder**: Codex copies the whole folder into its plugin cache, including git-ignored files such as `.env` and private notes. Use a local folder only for development, and install from a clean export of the tracked files.
- **Not a sandbox**: Use Codex's native `--sandbox` for untrusted repositories.
