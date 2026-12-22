firstwright: public plugin set that turns one coding-agent session into an orchestrator plus five guarded specialist roles.
Claude Code is the reference runtime; Codex and Antigravity install the repo root as a plugin; other tools get skills only.

## Architecture
- `plugins/firstwright/`: the core (policy, agents, skills, hooks, scripts). `roles.json` is the role table.
- `scripts/guard_core.py` there decides every guard verdict; `guard.py` and `adapters/*/` only translate host payloads.
- `firstwright-{mintask,github,panel}` are add-ons; the panel holds no logic, core scripts supply every value.

## Invariants
- Shipped Python is stdlib-only and runs on 3.9; the core makes no network calls.
- The guard is a seatbelt against honest mistakes, not a sandbox. It fails closed for firstwright roles and never touches the main session or other agents.
- `AGENTS.md` and `.agents/skills/` are generated: edit `plugins/firstwright/` or `adapters/skills/`, then run `python3 scripts/sync_advisory.py`.
- The root is the Codex and Antigravity plugin. `python3 scripts/sync_plugins.py` generates `agents/`, `hooks.json`, `skills`, `.antigravity-plugin/`, `.codex-plugin/`, `.agents/plugins/`, `adapters/codex/hooks.json`.
- Default policy stays within 5,500 characters. Session start is capped at 9,500: a file that does not fit becomes a pointer (`policy.md` gets room first), so keep injected text short.
- Core skills, agents, policy and tracker Markdown has no personal paths or names and no em-dashes. `policy/core.md` stays tool-neutral; the rest write `firstwright:<name>`.
- Trackers implement all six operations in `trackers/contract.md`.

## Checks
`python3 -m pytest -q -n auto`, `ruff check .`, `claude plugin validate --strict .` (and each `plugins/*`), `claude plugin test plugins/firstwright-panel`.
`scripts/smoke.py` runs real Claude sessions: on demand only.

## Docs
`README.md` (options, support matrix), `adapters/*/README.md`, `plugins/firstwright/trackers/contract.md`.
