# firstwright Antigravity adapter (Full support)

Thin Google Antigravity runtime adapter backed by firstwright's neutral `guard_core.py` and `tracker_sync.py`.

## How it works

The installer generates per-role custom subagent Markdown definitions (`agents/fw-*.md`) from `plugins/firstwright/roles.json`, pairing each role with:

- A strict `tools:` allowlist (read-only roles `fw-surgeon-reviewer` and `fw-security-reviewer` omit `edit_file` and `write_file`).
- A per-agent hook file (`agents/hooks/fw-<role>.hooks.json`) wired via frontmatter `hooks:` to run `agy_guard.py --role <role>` on `PreToolUse` and `agy_hooks.py subagent-stop --role <role>` on `Stop`.
- A root `hooks.json` entry (`"firstwright"`) that runs `agy_hooks.py session-start` on `SessionStart` and `agy_hooks.py subagent-start` on `PreToolUse` (`invoke_subagent`), preserving any pre-existing hook groups in `hooks.json`.

## Install

In a project repository (writes into `<target>/.agents/` and optionally `AGENTS.md`):

```bash
python3 /path/to/firstwright/adapters/antigravity/install.py --target . --with-agents-md
```

Or globally into `~/.gemini/config/` (or `$FIRSTWRIGHT_AGY_USER_DIR`):

```bash
python3 /path/to/firstwright/adapters/antigravity/install.py --scope user
```

Optional roles can be excluded with `--no-designer` and `--no-security`.

Then install the portable workflow skills:

```bash
npx skills add krishgx/firstwright
```

## Model tier customization

Antigravity only accepts four `model` tier values in subagent frontmatter: `inherit`, `flash_lite`, `flash`, and `pro` (any other value causes Antigravity to skip the agent, so `install.py` rejects invalid values up front).

You can configure tiers with CLI flags or persistent config files:

- **Preset flag**: `--model inherit` (default; all roles inherit the parent model) or `--model tiers` (maps `roles.json` `opus` -> `pro`, `sonnet` -> `flash`).
- **Per-role flag** (repeatable, accepts role keys with or without `fw-`, or `default`):

```bash
python3 /path/to/firstwright/adapters/antigravity/install.py \
  --target . \
  --model tiers \
  --role-model fullstack-developer=pro \
  --role-model test-automator=flash
```

- **Persistent config** in `<project>/.firstwright/config.json` or `~/.config/firstwright/config.json` (respecting `XDG_CONFIG_HOME`):

```json
{
  "antigravity": {
    "models": {
      "default": "inherit",
      "fullstack-developer": "pro",
      "surgeon-reviewer": "pro",
      "test-automator": "flash"
    }
  }
}
```

Precedence (highest to lowest):

1. CLI `--role-model <role>=<tier>` (or `default=<tier>`)
2. Project `<target>/.firstwright/config.json` -> `antigravity.models.<role>` (or `antigravity.models.default`)
3. User `~/.config/firstwright/config.json` -> `antigravity.models.<role>` (or `antigravity.models.default`)
4. `--model` preset (`inherit` or `tiers`)

## Caveats

- **Fail-closed wrapper**: Because Antigravity fails open on non-zero hook exits, `agy_guard.py` catches malformed hook payloads and unexpected errors whenever a role or subagent is active and emits explicit `{"decision": "deny", "reason": "..."}` with exit code `0`.
- **`FIRSTWRIGHT_ROLE` environment variable**: Per-agent hooks pass `--role <role>` explicitly; `agy_guard.py` also honors `FIRSTWRIGHT_ROLE` (and payload `agentType`/`agent_type`) as fallbacks when invoked outside a per-agent hook.
- **IDE/App parity**: Antigravity CLI (`agy`) loads `.agents/` and `~/.gemini/config/` agents and hooks natively; Antigravity IDE/App builds may lag CLI parity for per-agent `hooks:` frontmatter or `SessionStart` injection, so verify with `agy plugin validate` or CLI runs if an IDE build ignores a hook.
- **Not a security sandbox**: Role guards enforce workflow boundaries, not OS isolation. Use Antigravity's native `--sandbox` for untrusted repositories.
