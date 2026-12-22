---
status: accepted
---

# The repository root is the Codex and Antigravity plugin

Codex and Antigravity install the whole repository as one plugin, using generated files at its top level: each tool's manifest, the Antigravity roles and hooks, and the shared skills.
The files are generated from `plugins/firstwright/`, committed, checked for drift in CI, and never edited by hand.
Claude Code keeps its own hand-edited package in `plugins/firstwright/`.

An installed plugin cannot reach files outside its own folder, and Antigravity's loader rejects roles written in Claude Code's format, so the Claude Code package cannot serve every tool.
Installing the root keeps the core inside the plugin without copying it.

## Considered options

- **A separate folder per tool**: a cleaner top level, but it needs committed copies of the core scripts, and Antigravity's short repository link then installs the Claude Code package and reports success with no working roles (checked on `agy` 1.6.2).

## Consequences

- The top level of the repository holds generated folders that look hand-written.
- Users of these two tools download the whole repository, tests included.
