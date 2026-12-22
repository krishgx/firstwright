---
status: accepted
---

# Install through each tool's own plugin system

firstwright installs into Claude Code, Codex and Antigravity through each tool's own plugin system, straight from this GitHub repository.
We do not publish an `npx` or `pip` installer: the tool then owns the files, updates and removal, and we have no package to release and no update logic to maintain.

## Considered options

- **`npx firstwright install`**: one command for every tool, but it adds Node as a requirement, npm releases, and our own update and uninstall code.
- **Clone and run the adapter scripts** (the approach before this decision): hooks point at the user's clone, so moving or deleting the clone breaks the guard.

## Consequences

- Codex plugins cannot carry agent definitions (checked on `codex-cli` 0.178.0), so Codex needs one extra step to add the five roles.
- Tools without a plugin system stay on the Advisory tier, installed with `npx skills add`.
